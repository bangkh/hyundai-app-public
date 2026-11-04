"""운행이 끝난 뒤 대화를 요약하고 기억할 항목을 뽑는 LLM 응답 형식(summary 작업)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from ..validate import has_exact_keys, is_plain_object, is_usable_text
from .memory_candidate import MEMORY_CANDIDATE_SCHEMA, MemoryCandidate, is_storable_summary, parse_memory_candidates

MAX_TRIP_SUMMARY_LENGTH = 200
MAX_REMEMBER_PER_TRIP = 5


@dataclass(frozen=True)
class TripSummary:
    # 1~2문장 요약. 남길 게 없으면 빈 문자열.
    summary: str = ""
    remember: list[MemoryCandidate] = field(default_factory=list)


TRIP_SUMMARY_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "summary": {
            "type": "string",
            "maxLength": MAX_TRIP_SUMMARY_LENGTH,
            "description": "이번 운행 대화를 1~2문장으로 요약한다. 날짜는 currentDate 기준 실제 날짜로 쓴다. 남길 게 없으면 빈 문자열.",
        },
        "remember": {
            "type": "array",
            "maxItems": MAX_REMEMBER_PER_TRIP,
            "items": MEMORY_CANDIDATE_SCHEMA,
            "description": "다음 운행에서도 기억할 일정·관심사·취향. 건강·정확한 위치 같은 민감한 정보는 넣지 않는다.",
        },
    },
    "required": ["summary", "remember"],
}


def parse_trip_summary(value: Any) -> TripSummary | None:
    """응답 구조가 틀리면 None.

    요약 문장에 상대 날짜나 민감한 값이 있으면 요약 문장만 비우고, 제대로 뽑힌 기억 항목은 살린다.
    """
    if not is_plain_object(value) or not has_exact_keys(value, ["summary", "remember"]):
        return None
    if not is_usable_text(value["summary"], min_length=0, max_length=MAX_TRIP_SUMMARY_LENGTH):
        return None
    remember = parse_memory_candidates(value["remember"], MAX_REMEMBER_PER_TRIP)
    if remember is None:
        return None
    summary = value["summary"].strip() if is_storable_summary(value["summary"]) else ""
    return TripSummary(summary, remember)
