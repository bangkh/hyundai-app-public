"""스트리밍에서 첫 글자가 늦으면 같은 요청을 하나 더 열어, 먼저 글자를 보낸 쪽을 쓰고 다른 쪽은 취소한다.

- 첫 스트림이 hedge_delay 안에 무언가(글자든 실패든) 보내면 두 번째는 열지 않는다.
- 두 번째를 연 뒤에는 먼저 글자를 보낸 쪽이 이긴다. 한쪽이 글자 없이 실패하면 다른 쪽을 기다린다.
- 둘 다 글자 없이 끝나면 마지막 실패를 그대로 내보낸다.
"""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import AsyncGenerator, AsyncIterator, Callable
from dataclasses import dataclass, field

from .types import LlmStreamEvent, StreamDelta, StreamDone

_END = object()


async def _next(stream: AsyncIterator[LlmStreamEvent]) -> object:
    try:
        return await stream.__anext__()
    except StopAsyncIteration:
        return _END


@dataclass
class _Racer:
    stream: AsyncGenerator[LlmStreamEvent, None]
    pending: asyncio.Task[object] | None = field(default=None)


async def _close(racer: _Racer) -> None:
    """진행 중인 읽기를 취소하고 스트림을 닫는다. 스트림 안의 finally에서 HTTP 연결이 닫힌다."""
    if racer.pending is not None:
        racer.pending.cancel()
        with contextlib.suppress(asyncio.CancelledError, Exception):
            await racer.pending
        racer.pending = None
    with contextlib.suppress(Exception):
        await racer.stream.aclose()


async def hedge_first_chunk(
    start: Callable[[], AsyncGenerator[LlmStreamEvent, None]],
    hedge_delay_ms: int | None,
) -> AsyncGenerator[LlmStreamEvent, None]:
    first = _Racer(start())
    racers = [first]
    try:
        if hedge_delay_ms is None:
            async for event in first.stream:
                yield event
            return

        first.pending = asyncio.create_task(_next(first.stream))
        done, _ = await asyncio.wait({first.pending}, timeout=hedge_delay_ms / 1000)
        if done:
            early = first.pending.result()
            first.pending = None
            if early is _END:
                return
            yield early  # type: ignore[misc]
            if isinstance(early, StreamDelta):
                async for event in first.stream:
                    yield event
            return

        second = _Racer(start())
        second.pending = asyncio.create_task(_next(second.stream))
        racers.append(second)
        last_failure: StreamDone | None = None

        while any(racer.pending is not None for racer in racers):
            waiting = {racer.pending for racer in racers if racer.pending is not None}
            done, _ = await asyncio.wait(waiting, return_when=asyncio.FIRST_COMPLETED)
            winner: _Racer | None = None
            event: object = None
            for racer in racers:
                if racer.pending in done:
                    result = racer.pending.result()  # type: ignore[union-attr]
                    racer.pending = None
                    if result is _END:
                        continue
                    if isinstance(result, StreamDone):
                        # 글자 없이 끝났다. 다른 쪽이 남아 있으면 그쪽을 기다린다.
                        last_failure = result
                        continue
                    if winner is None:
                        winner, event = racer, result
            if winner is None:
                continue
            # 먼저 글자를 보냈다. 다른 쪽은 취소하고 이쪽을 끝까지 읽는다.
            for racer in racers:
                if racer is not winner:
                    await _close(racer)
            yield event  # type: ignore[misc]
            async for rest in winner.stream:
                yield rest
            return
        if last_failure is not None:
            yield last_failure
    finally:
        for racer in racers:
            await _close(racer)
