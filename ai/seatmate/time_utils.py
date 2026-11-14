"""날짜와 시각은 한국 시간 기준으로 LLM에 넘긴다. 서버가 어느 시간대에서 돌든 같은 결과가 나와야 한다.

한국은 서머타임이 없어 UTC+9로 고정한다. 시간대 데이터(tzdata)가 없는 서버에서도 동작한다.
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass
from datetime import date, datetime, timedelta, timezone

SEOUL = timezone(timedelta(hours=9))
_WEEKDAYS_SUN_FIRST = "일월화수목금토"


def _seoul(epoch_ms: int) -> datetime:
    return datetime.fromtimestamp(epoch_ms / 1000, SEOUL)


def _weekday(day: date) -> str:
    return _WEEKDAYS_SUN_FIRST[day.isoweekday() % 7]


def seoul_date(epoch_ms: int) -> str:
    """예: "2026-11-04" """
    return _seoul(epoch_ms).strftime("%Y-%m-%d")


def seoul_date_time(epoch_ms: int) -> str:
    """예: "2026-11-04 (수) 18:30" """
    moment = _seoul(epoch_ms)
    return f"{moment:%Y-%m-%d} ({_weekday(moment.date())}) {moment:%H:%M}"


@dataclass(frozen=True)
class DateHints:
    today: str
    yesterday: str
    tomorrow: str
    thisWeekend: str  # noqa: N815 - LLM에 그대로 넘기는 키 이름
    nextWeek: str  # noqa: N815
    nextWeekend: str  # noqa: N815

    def as_dict(self) -> dict[str, str]:
        return asdict(self)


def _label(day: date, with_month: bool = True) -> str:
    text = f"{day.day}일({_weekday(day)})"
    return f"{day.month}월 {text}" if with_month else text


def _range(start: date, end: date) -> str:
    return f"{_label(start)}~{_label(end, start.month != end.month)}"


def date_hints(epoch_ms: int) -> DateHints:
    """ "이번 주말", "다음 주" 같은 말을 실제 날짜로 바꿀 수 있게 날짜 표를 만든다.

    모델이 날짜를 계산하다 틀리지 않도록, 서버가 계산해서 그대로 베껴 쓰게 한다.
    예(11월 4일 수요일): 이번 주말 = "11월 7일(토)~8일(일)", 다음 주 = "11월 9일(월)~15일(일)"
    """
    today = _seoul(epoch_ms).date()
    weekday = today.isoweekday() % 7  # 일요일 = 0
    saturday = today - timedelta(days=1) if weekday == 0 else today + timedelta(days=6 - weekday)
    next_monday = today + timedelta(days=(8 - weekday) % 7 or 7)
    next_saturday = next_monday + timedelta(days=5)
    one = timedelta(days=1)
    return DateHints(
        today=_label(today),
        yesterday=_label(today - one),
        tomorrow=_label(today + one),
        thisWeekend=_range(saturday, saturday + one),
        nextWeek=_range(next_monday, next_monday + timedelta(days=6)),
        nextWeekend=_range(next_saturday, next_saturday + one),
    )


# 바꿀 수 있는 상대 날짜 표현. 긴 표현을 먼저 바꾼다("다음 주말"을 "다음 주"보다 먼저).
_REPLACEABLE = [
    (re.compile(r"다음\s?주말"), "nextWeekend"),
    (re.compile(r"이번\s?주말"), "thisWeekend"),
    (re.compile(r"다음\s?주(?!말)"), "nextWeek"),
    (re.compile(r"오늘"), "today"),
    (re.compile(r"어제"), "yesterday"),
    (re.compile(r"내일"), "tomorrow"),
]


def replace_relative_dates(text: str, hints: DateHints) -> str:
    """ "오늘", "이번 주말"처럼 날짜 표로 바꿀 수 있는 말을 실제 날짜로 바꾼다.

    바꿀 수 없는 말("지난주", "아까" 등)은 그대로 두며, 저장 전 검사에서 걸러진다.
    """
    labels = hints.as_dict()
    for pattern, key in _REPLACEABLE:
        text = pattern.sub(labels[key], text)
    # 모델이 "이번 주말 11월 7일(토)~8일(일)"처럼 날짜를 이미 같이 썼다면 같은 날짜가 두 번 나온다. 하나로 줄인다.
    for label in labels.values():
        text = text.replace(f"{label} {label}", label)
    return text
