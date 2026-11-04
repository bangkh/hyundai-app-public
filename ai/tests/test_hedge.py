import asyncio

from seatmate.llm.hedge import Attempt, run_with_hedge
from seatmate.llm.stream_hedge import hedge_first_chunk
from seatmate.llm.types import StreamDelta, StreamDone


def scripted_attempts(*plans):
    """plans: (지연 초, 결과) 목록. 호출될 때마다 다음 계획대로 끝난다."""
    calls = {"started": 0, "cancelled": 0}
    queue = list(plans)

    async def start():
        delay, outcome = queue.pop(0)
        calls["started"] += 1
        try:
            await asyncio.sleep(delay)
        except asyncio.CancelledError:
            calls["cancelled"] += 1
            raise
        return outcome

    return start, calls


async def test_first_attempt_in_time_needs_no_hedge():
    start, calls = scripted_attempts((0.01, Attempt(value="첫 번째")))
    outcome = await run_with_hedge(start, timeout_ms=1000, hedge_delay_ms=200)
    assert outcome.value == "첫 번째"
    assert calls["started"] == 1


async def test_slow_first_attempt_is_hedged_and_loser_cancelled():
    start, calls = scripted_attempts((0.5, Attempt(value="느린 쪽")), (0.01, Attempt(value="빠른 쪽")))
    outcome = await run_with_hedge(start, timeout_ms=1000, hedge_delay_ms=50)
    assert outcome.value == "빠른 쪽"
    assert calls == {"started": 2, "cancelled": 1}


async def test_early_failure_is_not_retried():
    start, calls = scripted_attempts((0.01, Attempt(error="RATE_LIMITED")))
    outcome = await run_with_hedge(start, timeout_ms=1000, hedge_delay_ms=200)
    assert outcome.error == "RATE_LIMITED"
    assert calls["started"] == 1


async def test_terminal_error_ends_immediately():
    start, calls = scripted_attempts((0.5, Attempt(value="늦은 성공")), (0.01, Attempt(error="SAFETY_BLOCK")))
    outcome = await run_with_hedge(start, timeout_ms=1000, hedge_delay_ms=50, is_terminal=lambda e: e == "SAFETY_BLOCK")
    assert outcome.error == "SAFETY_BLOCK"
    assert calls["cancelled"] == 1


async def test_times_out_when_nothing_finishes():
    start, calls = scripted_attempts((1.0, Attempt(value="너무 늦음")), (1.0, Attempt(value="너무 늦음")))
    outcome = await run_with_hedge(start, timeout_ms=120, hedge_delay_ms=40)
    assert outcome.error == "TIMEOUT"
    assert calls["cancelled"] == 2


async def test_exception_in_attempt_becomes_network_error():
    async def start():
        raise RuntimeError("boom")

    assert (await run_with_hedge(start, timeout_ms=100, hedge_delay_ms=None)).error == "NETWORK"


# ---------- 스트리밍 ----------


def scripted_streams(*plans):
    """plans: (첫 글자 전 지연 초, 이벤트 목록). 닫힌 스트림 번호를 기록한다."""
    log = {"started": 0, "closed": []}
    queue = list(plans)

    def start():
        number = log["started"]
        log["started"] += 1
        delay, events = queue.pop(0)

        async def stream():
            try:
                await asyncio.sleep(delay)
                for event in events:
                    yield event
            finally:
                log["closed"].append(number)

        return stream()

    return start, log


def done(error=None):
    return StreamDone(model="test", first_chunk_ms=None, latency_ms=0, error=error)


async def collect(stream):
    return [event async for event in stream]


async def test_fast_first_stream_is_used_alone():
    start, log = scripted_streams((0.0, [StreamDelta("안녕"), done()]))
    events = await collect(hedge_first_chunk(start, 100))
    assert events == [StreamDelta("안녕"), done()]
    assert log["started"] == 1


async def test_slow_first_chunk_opens_second_stream_and_faster_wins():
    start, log = scripted_streams((0.5, [StreamDelta("느림"), done()]), (0.01, [StreamDelta("빠름"), done()]))
    events = await collect(hedge_first_chunk(start, 50))
    assert events == [StreamDelta("빠름"), done()]
    assert log["started"] == 2
    assert 0 in log["closed"]  # 진 쪽은 닫힌다


async def test_failure_without_text_waits_for_the_other_stream():
    start, log = scripted_streams((0.1, [done("PROVIDER_UNAVAILABLE")]), (0.2, [StreamDelta("늦게 성공"), done()]))
    events = await collect(hedge_first_chunk(start, 50))
    assert events == [StreamDelta("늦게 성공"), done()]


async def test_both_failing_yields_last_failure():
    start, _ = scripted_streams((0.1, [done("TIMEOUT")]), (0.15, [done("RATE_LIMITED")]))
    events = await collect(hedge_first_chunk(start, 50))
    assert events == [done("RATE_LIMITED")]


async def test_closing_early_closes_underlying_stream():
    start, log = scripted_streams((0.0, [StreamDelta("하나"), StreamDelta("둘"), done()]))
    stream = hedge_first_chunk(start, 100)
    assert await anext(stream) == StreamDelta("하나")
    await stream.aclose()
    assert log["closed"] == [0]
