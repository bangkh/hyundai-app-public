"""운행이 끝나면 이번 대화를 요약하고 기억할 항목을 뽑는다(summary 작업, 정확성 우선 모델).

저장은 장기 기억이 맡는다. 여기서는 결과만 돌려준다.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from ..llm import LlmClient, LlmErrorCode, LlmRequest
from ..llm.schemas.trip_summary import TRIP_SUMMARY_SCHEMA, TripSummary, parse_trip_summary
from ..llm.validate import is_plain_object
from ..session import Session
from ..time_utils import DateHints, date_hints, replace_relative_dates, seoul_date
from .prompts import SUMMARY_SYSTEM_PROMPT

MAX_TURNS_FOR_SUMMARY = 60


@dataclass(frozen=True)
class TripSummaryOutcome:
    value: TripSummary | None = None
    error: LlmErrorCode | None = None

    @property
    def ok(self) -> bool:
        return self.error is None


def _with_real_dates(value: Any, hints: DateHints) -> Any:
    """모델이 대화에 나온 "오늘", "이번 주말"을 그대로 베껴 쓰는 경우가 많아서, 검사 전에 서버가 실제 날짜로 바꾼다."""
    if not is_plain_object(value):
        return value

    def replace(text: Any) -> Any:
        return replace_relative_dates(text, hints) if isinstance(text, str) else text

    remember = value.get("remember")
    if isinstance(remember, list):
        remember = [{**item, "summary": replace(item.get("summary"))} if is_plain_object(item) else item for item in remember]
    return {**value, "summary": replace(value.get("summary")), "remember": remember}


async def summarize_trip(session: Session, llm: LlmClient, now: int) -> TripSummaryOutcome:
    """실패하면 error에 원인을 담는다. 운전자가 한 말이 없으면 LLM을 부르지 않고 빈 요약을 돌려준다."""
    if not any(turn.speaker == "driver" for turn in session.turns):
        return TripSummaryOutcome(value=TripSummary())
    hints = date_hints(now)
    result = await llm.generate(
        LlmRequest(
            task="summary",
            system=SUMMARY_SYSTEM_PROMPT,
            data={
                "currentDate": seoul_date(now),
                "dateHints": hints.as_dict(),
                "tripStartedAt": seoul_date(session.started_at),
                "conversation": [{"speaker": t.speaker, "text": t.text} for t in session.turns[-MAX_TURNS_FOR_SUMMARY:]],
            },
            response_schema=TRIP_SUMMARY_SCHEMA,
            parse=lambda value: parse_trip_summary(_with_real_dates(value, hints)),
            mock=lambda: {"summary": "", "remember": []},
        )
    )
    if result.ok:
        return TripSummaryOutcome(value=result.value)  # type: ignore[union-attr]
    return TripSummaryOutcome(error=result.error)  # type: ignore[union-attr]
