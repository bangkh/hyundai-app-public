"""LLM이 "기억할 것"으로 뽑은 항목. 저장 전에 서버가 다시 거른다.

- "오늘", "내일"처럼 상대 날짜가 들어간 항목은 버린다. 다음 운행에서 날짜가 틀어지기 때문이다.
- 전화번호·이메일·주민등록번호·카드번호처럼 보이는 값이 들어간 항목은 버린다.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Literal

from ..validate import has_exact_keys, is_integer_in_range, is_one_of, is_plain_object, is_usable_text

MEMORY_CATEGORIES = ("event", "interest", "preference")
MemoryCategory = Literal["event", "interest", "preference"]
MAX_MEMORY_SUMMARY_LENGTH = 80
MAX_EXPIRES_IN_DAYS = 365


@dataclass(frozen=True)
class MemoryCandidate:
    category: MemoryCategory
    # 한 줄 요약. 날짜는 "11월 4일"처럼 실제 날짜로 쓴다.
    summary: str
    expires_in_days: int


MEMORY_CANDIDATE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "category": {
            "type": "string",
            "enum": list(MEMORY_CATEGORIES),
            "description": "event: 날짜가 있는 일정, interest: 관심사, preference: 취향",
        },
        "summary": {
            "type": "string",
            "minLength": 1,
            "maxLength": MAX_MEMORY_SUMMARY_LENGTH,
            "description": "한국어 한 줄 요약. 오늘·내일 같은 말 대신 currentDate를 기준으로 '11월 4일 오후'처럼 실제 날짜를 쓴다.",
        },
        "expiresInDays": {
            "type": "integer",
            "minimum": 1,
            "maximum": MAX_EXPIRES_IN_DAYS,
            "description": "며칠 뒤에 잊어도 되는지. 일정은 그 날짜 다음 날까지, 취향은 길게.",
        },
    },
    "required": ["category", "summary", "expiresInDays"],
}

_RELATIVE_DATE = re.compile(
    r"오늘|내일|모레|어제|그제|그저께|이번\s?주|다음\s?주|지난\s?주|이번\s?달|다음\s?달|지난\s?달|방금|아까"
)
_SENSITIVE_VALUE = [
    re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+"),  # 이메일
    re.compile(r"01[016789][-\s.]?\d{3,4}[-\s.]?\d{4}"),  # 휴대전화
    re.compile(r"\d{6}[-\s]?[1-4]\d{6}"),  # 주민등록번호
    re.compile(r"\d{4}[-\s]?\d{4}[-\s]?\d{4}[-\s]?\d{4}"),  # 카드번호
]


def is_storable_summary(summary: str) -> bool:
    return not _RELATIVE_DATE.search(summary) and not any(pattern.search(summary) for pattern in _SENSITIVE_VALUE)


def parse_memory_candidates(value: Any, max_items: int) -> list[MemoryCandidate] | None:
    """배열이 아니면 None(응답 구조가 틀림). 잘못된 항목은 그 항목만 버리고, 최대 개수까지만 남긴다."""
    if not isinstance(value, list):
        return None
    kept: list[MemoryCandidate] = []
    for item in value:
        if len(kept) >= max_items:
            break
        if (
            is_plain_object(item)
            and has_exact_keys(item, ["category", "summary", "expiresInDays"])
            and is_one_of(item["category"], MEMORY_CATEGORIES)
            and is_usable_text(item["summary"], max_length=MAX_MEMORY_SUMMARY_LENGTH)
            and is_integer_in_range(item["expiresInDays"], 1, MAX_EXPIRES_IN_DAYS)
            and is_storable_summary(item["summary"])
        ):
            kept.append(MemoryCandidate(item["category"], item["summary"].strip(), item["expiresInDays"]))
    return kept
