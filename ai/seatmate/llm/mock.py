"""키 없이 개발·통합 테스트를 하기 위한 Mock. 요청마다 정해 둔 값(request.mock)을 돌려준다.

LLM_MOCK_LATENCY_MS, LLM_MOCK_FAIL로 느린 응답과 실패를 흉내 낼 수 있어 앱 쪽이 시간 초과 처리를 시험할 수 있다.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncGenerator
from typing import Literal, TypeVar

from .config import MockConfig
from .types import LlmFail, LlmOk, LlmRequest, LlmResult, LlmStreamEvent, LlmTextRequest, StreamDelta, StreamDone

T = TypeVar("T")


class MockLlmClient:
    provider: Literal["mock"] = "mock"

    def __init__(self, config: MockConfig | None = None) -> None:
        self.config = config or MockConfig()

    async def _delay(self) -> None:
        if self.config.latency_ms > 0:
            await asyncio.sleep(self.config.latency_ms / 1000)

    async def generate(self, request: LlmRequest[T]) -> LlmResult[T]:
        await self._delay()
        latency = self.config.latency_ms
        if self.config.fail_with:
            return LlmFail(error=self.config.fail_with, model="mock", latency_ms=latency)
        # Mock 값도 실제 응답과 같은 검사를 거친다. 잘못된 Mock은 바로 드러난다.
        value = request.parse(request.mock())
        if value is None:
            return LlmFail(error="SCHEMA_INVALID", model="mock", latency_ms=latency)
        return LlmOk(value=value, model="mock", latency_ms=latency)

    async def stream_text(self, request: LlmTextRequest) -> AsyncGenerator[LlmStreamEvent, None]:
        """Mock 텍스트를 몇 글자씩 나눠 흘려보낸다. 지연은 첫 글자 전에 한 번 둔다."""
        await self._delay()
        latency = self.config.latency_ms
        if self.config.fail_with:
            yield StreamDone(model="mock", first_chunk_ms=None, latency_ms=latency, error=self.config.fail_with)
            return
        text = request.mock()
        for i in range(0, len(text), 8):
            yield StreamDelta(text[i : i + 8])
        if text == "":
            yield StreamDone(model="mock", first_chunk_ms=None, latency_ms=latency, error="RESPONSE_EMPTY")
        else:
            yield StreamDone(model="mock", first_chunk_ms=latency, latency_ms=latency)
