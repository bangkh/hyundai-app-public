"""환경변수에서 LLM 설정을 읽는다. 키와 모델은 ai/.env에 적는다(.env.example 참고).

값이 잘못되면 조용히 넘어가지 않고 오류를 낸다.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Literal, cast

from .types import LlmErrorCode, LlmTask

THINKING_LEVELS = ("minimal", "low", "medium", "high")
ThinkingLevel = Literal["minimal", "low", "medium", "high"]


@dataclass(frozen=True)
class TaskConfig:
    model: str
    thinking_level: ThinkingLevel
    # 첫 요청부터 응답까지 전체 제한 시간. 늦으면 한 번 더 보낸 요청도 이 안에서 끝나야 한다.
    timeout_ms: int
    # 첫 요청이 이 시간 안에 안 오면 같은 요청을 한 번 더 보낸다. None이면 보내지 않는다.
    hedge_delay_ms: int | None
    # 스트리밍에서 첫 글자가 이 시간 안에 안 오면 실패로 본다.
    first_chunk_timeout_ms: int
    # 스트리밍에서 첫 글자가 이 시간 안에 안 오면 같은 요청을 하나 더 열어 먼저 오는 쪽을 쓴다. None이면 열지 않는다.
    first_chunk_hedge_ms: int | None
    max_output_tokens: int


@dataclass(frozen=True)
class MockConfig:
    latency_ms: int = 0
    fail_with: LlmErrorCode | None = None


@dataclass(frozen=True)
class LlmConfig:
    provider: Literal["mock", "gemini"]
    gemini_api_key: str | None
    tasks: Mapping[LlmTask, TaskConfig]
    mock: MockConfig


# 2026-11 기준 Google 공식 모델 목록의 Stable 모델.
DEFAULT_TASKS: Mapping[LlmTask, TaskConfig] = {
    "realtime": TaskConfig(
        model="gemini-3.5-flash-lite",
        thinking_level="minimal",
        timeout_ms=6_000,
        hedge_delay_ms=2_000,
        # 스트리밍 측정에서 첫 글자는 0.6~1.4초에 왔다.
        first_chunk_timeout_ms=3_000,
        # 가끔 3초 가까이 걸린다. 1.2초에 하나 더 열어 느린 경우를 줄인다.
        first_chunk_hedge_ms=1_200,
        max_output_tokens=1_024,
    ),
    "summary": TaskConfig(
        model="gemini-3.6-flash",
        thinking_level="low",
        # 주차 뒤에 따로 처리하므로 오래 기다려도 된다. 응답 시간이 5~20초 이상으로 들쭉날쭉해서 넉넉히 잡는다.
        timeout_ms=45_000,
        hedge_delay_ms=15_000,
        first_chunk_timeout_ms=45_000,
        first_chunk_hedge_ms=None,
        max_output_tokens=2_048,
    ),
}

MOCK_FAIL_CODES = (
    "TIMEOUT",
    "NETWORK",
    "RATE_LIMITED",
    "PROVIDER_UNAVAILABLE",
    "REQUEST_REJECTED",
    "SAFETY_BLOCK",
    "SCHEMA_INVALID",
)


class LlmConfigError(ValueError):
    def __init__(self, message: str) -> None:
        super().__init__(f"LLM_CONFIG_INVALID: {message}")


def _text(env: Mapping[str, str], name: str) -> str | None:
    value = env.get(name, "").strip()
    return value or None


def _non_negative_int(env: Mapping[str, str], name: str, fallback: int) -> int:
    raw = _text(env, name)
    if raw is None:
        return fallback
    if not raw.isdigit():
        raise LlmConfigError(f"{name}={raw}")
    return int(raw)


def _task(env: Mapping[str, str], task: LlmTask, suffix: str) -> TaskConfig:
    base = DEFAULT_TASKS[task]
    thinking = _text(env, f"LLM_THINKING_{suffix}") or base.thinking_level
    if thinking not in THINKING_LEVELS:
        raise LlmConfigError(f"LLM_THINKING_{suffix}={thinking}")
    timeout = _non_negative_int(env, f"LLM_TIMEOUT_MS_{suffix}", base.timeout_ms)
    if timeout == 0:
        raise LlmConfigError(f"LLM_TIMEOUT_MS_{suffix}=0")
    hedge = _non_negative_int(env, f"LLM_HEDGE_MS_{suffix}", base.hedge_delay_ms or 0)
    first_chunk = _non_negative_int(env, f"LLM_FIRST_CHUNK_MS_{suffix}", base.first_chunk_timeout_ms)
    first_chunk_hedge = _non_negative_int(env, f"LLM_FIRST_CHUNK_HEDGE_MS_{suffix}", base.first_chunk_hedge_ms or 0)
    return TaskConfig(
        model=_text(env, f"LLM_MODEL_{suffix}") or base.model,
        thinking_level=cast(ThinkingLevel, thinking),
        timeout_ms=timeout,
        hedge_delay_ms=hedge if 0 < hedge < timeout else None,
        first_chunk_timeout_ms=min(max(first_chunk, 1), timeout),
        first_chunk_hedge_ms=first_chunk_hedge if 0 < first_chunk_hedge < first_chunk else None,
        max_output_tokens=base.max_output_tokens,
    )


def read_llm_config(env: Mapping[str, str]) -> LlmConfig:
    provider = _text(env, "LLM_PROVIDER") or "mock"
    if provider not in ("mock", "gemini"):
        raise LlmConfigError(f"LLM_PROVIDER={provider}")

    api_key = _text(env, "GEMINI_API_KEY")
    if provider == "gemini" and api_key is None:
        raise LlmConfigError("LLM_PROVIDER=gemini 인데 GEMINI_API_KEY가 없다")

    fail_with = _text(env, "LLM_MOCK_FAIL")
    if fail_with is not None and fail_with not in MOCK_FAIL_CODES:
        raise LlmConfigError(f"LLM_MOCK_FAIL={fail_with}")

    return LlmConfig(
        provider=cast(Literal["mock", "gemini"], provider),
        gemini_api_key=api_key,
        tasks={"realtime": _task(env, "realtime", "REALTIME"), "summary": _task(env, "summary", "SUMMARY")},
        mock=MockConfig(
            latency_ms=_non_negative_int(env, "LLM_MOCK_LATENCY_MS", 0),
            fail_with=cast(LlmErrorCode | None, fail_with),
        ),
    )
