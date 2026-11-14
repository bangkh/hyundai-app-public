import asyncio
import json

import httpx

from seatmate.llm.config import TaskConfig
from seatmate.llm.gemini import GeminiClient
from seatmate.llm.types import LlmRequest, LlmTextRequest, StreamDelta

TASK = TaskConfig(
    model="test-model",
    thinking_level="minimal",
    timeout_ms=1000,
    hedge_delay_ms=None,
    first_chunk_timeout_ms=300,
    first_chunk_hedge_ms=None,
    max_output_tokens=64,
)


def client(handler, **task_overrides):
    task = TaskConfig(**{**TASK.__dict__, **task_overrides})
    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return GeminiClient(api_key="test-key", tasks={"realtime": task, "summary": task}, http=http)


def candidate(text, **extra):
    return {"candidates": [{"content": {"parts": [{"text": text}]}, **extra}]}


def json_request(parse=lambda v: v if isinstance(v, dict) and "say" in v else None):
    return LlmRequest(
        task="realtime",
        system="규칙",
        data={"driverSaid": "안녕"},
        response_schema={"type": "object"},
        parse=parse,
        mock=lambda: None,
    )


async def test_generate_sends_schema_and_untrusted_preface():
    seen = {}

    def handler(request: httpx.Request):
        seen["url"] = str(request.url)
        seen["key"] = request.headers["x-goog-api-key"]
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json=candidate('{"say": "안녕하세요"}'))

    result = await client(handler).generate(json_request())
    assert result.ok and result.value == {"say": "안녕하세요"}
    assert seen["url"].endswith("/test-model:generateContent")
    assert seen["key"] == "test-key"
    config = seen["body"]["generationConfig"]
    assert config["responseMimeType"] == "application/json"
    assert config["thinkingConfig"] == {"thinkingLevel": "minimal"}
    assert seen["body"]["contents"][0]["parts"][0]["text"].startswith("아래 JSON은 앱과 운전자에게서 온 데이터다.")
    assert '"driverSaid": "안녕"' in seen["body"]["contents"][0]["parts"][0]["text"]


async def test_generate_ignores_thought_parts():
    payload = {"candidates": [{"content": {"parts": [{"text": "생각 중", "thought": True}, {"text": '{"say": "네"}'}]}}]}
    result = await client(lambda r: httpx.Response(200, json=payload)).generate(json_request())
    assert result.ok and result.value == {"say": "네"}


async def test_generate_maps_failures():
    cases = [
        (httpx.Response(429), "RATE_LIMITED"),
        (httpx.Response(503), "PROVIDER_UNAVAILABLE"),
        (httpx.Response(400), "REQUEST_REJECTED"),
        (httpx.Response(200, json={"promptFeedback": {"blockReason": "SAFETY"}}), "SAFETY_BLOCK"),
        (httpx.Response(200, json=candidate("", finishReason="SAFETY")), "SAFETY_BLOCK"),
        (httpx.Response(200, json=candidate("JSON 아님")), "RESPONSE_INVALID_JSON"),
        (httpx.Response(200, json=candidate("  ")), "RESPONSE_EMPTY"),
        (httpx.Response(200, json=candidate('{"other": 1}')), "SCHEMA_INVALID"),
    ]
    for response, error in cases:
        result = await client(lambda r, response=response: response).generate(json_request())
        assert not result.ok and result.error == error, error


async def test_generate_network_error():
    def handler(request):
        raise httpx.ConnectError("down")

    result = await client(handler).generate(json_request())
    assert result.error == "NETWORK"


async def test_generate_hedges_slow_request():
    calls = {"n": 0}

    async def handler(request):
        calls["n"] += 1
        if calls["n"] == 1:
            await asyncio.sleep(0.5)
            return httpx.Response(200, json=candidate('{"say": "느림"}'))
        return httpx.Response(200, json=candidate('{"say": "빠름"}'))

    result = await client(handler, hedge_delay_ms=50).generate(json_request())
    assert result.ok and result.value == {"say": "빠름"}
    assert calls["n"] == 2


async def test_generate_times_out():
    async def handler(request):
        await asyncio.sleep(1)
        return httpx.Response(200, json=candidate('{"say": "늦음"}'))

    result = await client(handler, timeout_ms=100).generate(json_request())
    assert result.error == "TIMEOUT"


# ---------- 스트리밍 ----------


def sse(*payloads, delay=0.0, first_delay=0.0):
    async def body():
        await asyncio.sleep(first_delay)
        for payload in payloads:
            yield f"data: {json.dumps(payload, ensure_ascii=False)}\r\n\r\n".encode()
            await asyncio.sleep(delay)

    return body()


TEXT_REQUEST = LlmTextRequest(task="realtime", system="규칙", data={"driverSaid": "안녕"}, mock=lambda: "")


async def collect(stream):
    return [event async for event in stream]


async def test_stream_yields_deltas_then_done():
    seen = {}

    def handler(request):
        seen["url"] = str(request.url)
        return httpx.Response(200, content=sse(candidate("고생 많았"), candidate("어요.")))

    events = await collect(client(handler).stream_text(TEXT_REQUEST))
    assert seen["url"].endswith("/test-model:streamGenerateContent?alt=sse")
    assert events[:2] == [StreamDelta("고생 많았"), StreamDelta("어요.")]
    assert events[2].ok and events[2].first_chunk_ms is not None


async def test_stream_maps_http_error_and_safety_block():
    events = await collect(client(lambda r: httpx.Response(429)).stream_text(TEXT_REQUEST))
    assert [e.error for e in events] == ["RATE_LIMITED"]

    blocked = await collect(
        client(lambda r: httpx.Response(200, content=sse({"promptFeedback": {"blockReason": "SAFETY"}}))).stream_text(
            TEXT_REQUEST
        )
    )
    assert [e.error for e in blocked] == ["SAFETY_BLOCK"]


async def test_stream_without_text_is_empty():
    events = await collect(client(lambda r: httpx.Response(200, content=sse(candidate("")))).stream_text(TEXT_REQUEST))
    assert [e.error for e in events] == ["RESPONSE_EMPTY"]


async def test_stream_first_chunk_timeout():
    events = await collect(
        client(lambda r: httpx.Response(200, content=sse(candidate("늦음"), first_delay=0.5))).stream_text(TEXT_REQUEST)
    )
    assert [e.error for e in events] == ["TIMEOUT"]


async def test_stream_hedge_uses_faster_stream():
    calls = {"n": 0}

    def handler(request):
        calls["n"] += 1
        if calls["n"] == 1:
            return httpx.Response(200, content=sse(candidate("느린 쪽"), first_delay=0.25))
        return httpx.Response(200, content=sse(candidate("빠른 쪽")))

    events = await collect(client(handler, first_chunk_hedge_ms=50).stream_text(TEXT_REQUEST))
    assert events[0] == StreamDelta("빠른 쪽")
    assert calls["n"] == 2
