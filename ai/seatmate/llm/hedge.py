"""제한 시간 안에서 "늦으면 한 번 더 보내기"를 처리한다. llmgame(AI피셜)의 hedge 방식을 단순하게 옮겼다.

- 전체 제한 시간은 첫 요청 시작부터 잰다. 두 번째 요청도 남은 시간 안에서만 기다린다.
- 첫 요청이 hedge_delay 안에 끝나면(성공이든 실패든) 두 번째 요청은 보내지 않는다.
- 먼저 성공한 쪽을 쓰고, 진 쪽은 취소한다. 안전 차단처럼 다시 보내도 같은 결과인 실패는 바로 끝낸다.
"""

from __future__ import annotations

import asyncio
import contextlib
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Generic, TypeVar

from .types import LlmErrorCode

T = TypeVar("T")


@dataclass(frozen=True)
class Attempt(Generic[T]):
    """시도 하나의 결과. value가 있으면 성공, error가 있으면 실패."""

    value: T | None = None
    error: LlmErrorCode | None = None

    @property
    def ok(self) -> bool:
        return self.error is None


async def _safe(start: Callable[[], Awaitable[Attempt[T]]]) -> Attempt[T]:
    try:
        return await start()
    except asyncio.CancelledError:
        raise
    except Exception:
        return Attempt(error="NETWORK")


async def _cancel(tasks: set[asyncio.Task[Attempt[T]]]) -> None:
    for task in tasks:
        task.cancel()
    for task in tasks:
        with contextlib.suppress(asyncio.CancelledError, Exception):
            await task


async def run_with_hedge(
    start: Callable[[], Awaitable[Attempt[T]]],
    *,
    timeout_ms: int,
    hedge_delay_ms: int | None,
    is_terminal: Callable[[LlmErrorCode], bool] = lambda _error: False,
) -> Attempt[T]:
    deadline = time.monotonic() + timeout_ms / 1000
    pending: set[asyncio.Task[Attempt[T]]] = {asyncio.create_task(_safe(start))}
    hedged = hedge_delay_ms is None
    last_failure: Attempt[T] = Attempt(error="TIMEOUT")
    try:
        while pending:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return last_failure
            wait = remaining if hedged else min(remaining, hedge_delay_ms / 1000)  # type: ignore[operator]
            done, pending = await asyncio.wait(pending, timeout=wait, return_when=asyncio.FIRST_COMPLETED)
            if not done:
                if hedged:
                    return last_failure
                hedged = True
                pending.add(asyncio.create_task(_safe(start)))
                continue
            for task in done:
                outcome = task.result()
                if outcome.ok or is_terminal(outcome.error):  # type: ignore[arg-type]
                    return outcome
                if outcome.error != "CANCELLED":
                    last_failure = outcome
            if not hedged:
                # 첫 요청이 늦기 전에 실패했다. 다시 보내지 않는다.
                return last_failure
        return last_failure
    finally:
        await _cancel(pending)
