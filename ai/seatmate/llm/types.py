"""LLM 연결 계층의 공통 타입. 회사(Gemini 등)가 바뀌어도 이 형태는 그대로 둔다."""

from __future__ import annotations

from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass
from typing import Any, Generic, Literal, Protocol, TypeVar

# realtime: 주행 중 대화(속도 우선). summary: 운행이 끝난 뒤 요약·기억 뽑기(정확성 우선).
LlmTask = Literal["realtime", "summary"]

LlmErrorCode = Literal[
    "TIMEOUT",
    "NETWORK",
    "RATE_LIMITED",
    "PROVIDER_UNAVAILABLE",
    "REQUEST_REJECTED",
    "SAFETY_BLOCK",
    "RESPONSE_TOO_LARGE",
    "RESPONSE_INVALID_JSON",
    "RESPONSE_EMPTY",
    "SCHEMA_INVALID",
    # 늦으면 한 번 더 보낸 요청 중 진 쪽. 내부용이며 최종 결과로는 나오지 않는다.
    "CANCELLED",
]

T = TypeVar("T")


@dataclass(frozen=True)
class LlmRequest(Generic[T]):
    task: LlmTask
    # 역할과 규칙. 사용자에게서 온 값은 넣지 않는다.
    system: str
    # 모델에 넘길 데이터. 운전자 발화처럼 신뢰할 수 없는 값이 들어가므로 지시로 따르지 말라는 안내와 함께 보낸다.
    data: Any
    # 모델이 따라야 할 응답 JSON 스키마.
    response_schema: dict[str, Any]
    # 응답을 검사해 쓸 수 있는 값으로 바꾼다. 쓸 수 없으면 None.
    parse: Callable[[Any], T | None]
    # Mock 모드에서 돌려줄 값. parse를 통과해야 한다.
    mock: Callable[[], Any]
    max_output_tokens: int | None = None


@dataclass(frozen=True)
class LlmOk(Generic[T]):
    value: T
    model: str
    latency_ms: int
    ok: Literal[True] = True


@dataclass(frozen=True)
class LlmFail:
    error: LlmErrorCode
    model: str
    latency_ms: int
    ok: Literal[False] = False


# generate는 예외를 던지지 않는다. 실패하면 LlmFail을 돌려주고, 호출하는 쪽은 silent로 처리한다.
LlmResult = LlmOk[T] | LlmFail


@dataclass(frozen=True)
class LlmTextRequest:
    """일반 텍스트를 스트리밍으로 받는 요청. 응답을 기다리지 않고 첫 문장부터 읽어야 할 때 쓴다."""

    task: LlmTask
    system: str
    data: Any
    # Mock 모드에서 돌려줄 전체 텍스트
    mock: Callable[[], str]
    max_output_tokens: int | None = None


@dataclass(frozen=True)
class StreamDelta:
    text: str


@dataclass(frozen=True)
class StreamDone:
    model: str
    # 첫 글자가 올 때까지 걸린 시간. 글자가 하나도 오지 않았으면 None.
    first_chunk_ms: int | None
    latency_ms: int
    error: LlmErrorCode | None = None

    @property
    def ok(self) -> bool:
        return self.error is None


# 스트리밍 이벤트. StreamDelta가 여러 번 오고, 마지막에 StreamDone이 한 번 온다. 예외는 던지지 않는다.
LlmStreamEvent = StreamDelta | StreamDone


class LlmClient(Protocol):
    provider: Literal["mock", "gemini"]

    async def generate(self, request: LlmRequest[T]) -> LlmResult[T]: ...

    # 받는 쪽이 중간에 그만 읽고 닫으면(aclose) 요청도 취소된다.
    def stream_text(self, request: LlmTextRequest) -> AsyncIterator[LlmStreamEvent]: ...
