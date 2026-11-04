"""LLM 응답과 앱 요청을 검사하는 도구. llmgame(AI피셜)의 응답 검증 방식을 옮겨 왔다."""

from __future__ import annotations

import re
from collections.abc import Iterable
from typing import Any, TypeGuard

_CONTROL_CHARACTERS = re.compile(r"[\x00-\x1f\x7f]")


def is_plain_object(value: Any) -> TypeGuard[dict[str, Any]]:
    return isinstance(value, dict)


def has_exact_keys(value: dict[str, Any], keys: Iterable[str]) -> bool:
    """정해진 키만 정확히 있는지 확인한다. 모르는 키가 섞이면 False."""
    return set(value.keys()) == set(keys)


def is_usable_text(value: Any, *, max_length: int, min_length: int = 1) -> TypeGuard[str]:
    """음성으로 읽거나 저장해도 되는 한 줄 텍스트인지 확인한다. 길이는 글자 수 기준."""
    if not isinstance(value, str):
        return False
    return min_length <= len(value.strip()) and len(value) <= max_length and not _CONTROL_CHARACTERS.search(value)


def is_integer_in_range(value: Any, minimum: int, maximum: int) -> TypeGuard[int]:
    # bool은 int의 하위 타입이라 따로 막는다. JSON의 1.0도 정수로 보지 않는다.
    return isinstance(value, int) and not isinstance(value, bool) and minimum <= value <= maximum


def is_number(value: Any) -> TypeGuard[float]:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def is_one_of(value: Any, allowed: Iterable[str]) -> TypeGuard[str]:
    return isinstance(value, str) and value in tuple(allowed)
