"""LLM 연결 계층. LLM_PROVIDER로 Mock과 Gemini를 바꾼다."""

from __future__ import annotations

from .config import LlmConfig, LlmConfigError, read_llm_config
from .gemini import GeminiClient
from .mock import MockLlmClient
from .types import (
    LlmClient,
    LlmErrorCode,
    LlmFail,
    LlmOk,
    LlmRequest,
    LlmResult,
    LlmStreamEvent,
    LlmTask,
    LlmTextRequest,
    StreamDelta,
    StreamDone,
)

__all__ = [
    "GeminiClient",
    "LlmClient",
    "LlmConfig",
    "LlmConfigError",
    "LlmErrorCode",
    "LlmFail",
    "LlmOk",
    "LlmRequest",
    "LlmResult",
    "LlmStreamEvent",
    "LlmTask",
    "LlmTextRequest",
    "MockLlmClient",
    "StreamDelta",
    "StreamDone",
    "create_llm_client",
    "read_llm_config",
]


def create_llm_client(config: LlmConfig) -> LlmClient:
    if config.provider == "gemini":
        assert config.gemini_api_key is not None
        return GeminiClient(api_key=config.gemini_api_key, tasks=config.tasks)
    return MockLlmClient(config.mock)
