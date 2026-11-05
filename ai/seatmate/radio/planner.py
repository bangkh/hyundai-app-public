"""편성표: 남은 시간에 맞춰 앞으로 나갈 조각 순서를 짠다. LLM이 아니라 규칙으로 짠다(길이 계산이 틀리지 않게).

기본 순서: (시그널 음악) → opening → song → story → song → talk → song → story → ... → closing
- 시그널 음악: 첫 멘트의 대본·음성을 만드는 동안(10~20초) 조용하지 않게 노래로 시작한다.
- 클로징은 도착 CLOSING_LEAD_SEC 전에 시작하도록 둔다.
"""

from __future__ import annotations

from dataclasses import dataclass

DEFAULT_SHOW_MIN = 20  # 경로가 없어 남은 시간을 모를 때
CLOSING_LEAD_SEC = 90
SONG_SEC = 180  # 편성할 때 노래 한 곡의 어림 길이
TALK_SEC = {"opening": 30, "story": 80, "talk": 45, "notice": 10, "closing": 20}
_CYCLE = ("song", "story", "song", "talk")


@dataclass(frozen=True)
class Slot:
    kind: str  # opening | story | talk | notice | song | closing
    seconds: int  # 목표 길이. 노래는 어림값
    reason: str | None = None  # notice일 때 이유(예: rain_started). 시그널 음악은 signal


def slot_seconds(kind: str) -> int:
    return SONG_SEC if kind == "song" else TALK_SEC[kind]


def plan_body(budget_sec: int, *, start_index: int = 0) -> list[Slot]:
    """오프닝과 클로징 사이를 채운다. 다음 조각이 남은 시간에 안 들어가면 멈춘다."""
    slots: list[Slot] = []
    index = start_index
    while True:
        kind = _CYCLE[index % len(_CYCLE)]
        seconds = slot_seconds(kind)
        if seconds > budget_sec:
            # 노래가 안 들어가면 짧은 토크라도 넣어 본다.
            if kind == "song" and TALK_SEC["talk"] <= budget_sec and (not slots or slots[-1].kind == "song"):
                slots.append(Slot("talk", TALK_SEC["talk"]))
            break
        slots.append(Slot(kind, seconds))
        budget_sec -= seconds
        index += 1
    return slots


def plan_show(remaining_min: int | None, *, lead_song: bool = True) -> list[Slot]:
    total = (remaining_min if remaining_min is not None else DEFAULT_SHOW_MIN) * 60
    head = [Slot("song", SONG_SEC, "signal")] if lead_song else []
    budget = total - CLOSING_LEAD_SEC - TALK_SEC["opening"] - TALK_SEC["closing"] - sum(s.seconds for s in head)
    body = plan_body(max(budget, 0))
    if not body:
        body = [Slot("talk", TALK_SEC["talk"])]  # 아주 짧은 운행: 인사, 짧은 토크, 마무리
    return [*head, Slot("opening", TALK_SEC["opening"]), *body, Slot("closing", TALK_SEC["closing"])]


def replan(remaining_min: int, queued_sec: float, pending: list[Slot], last_kind: str | None) -> list[Slot]:
    """상황이 바뀌었을 때 아직 만들지 않은 조각을 다시 짠다.

    queued_sec: 이미 만든 조각 중 아직 재생되지 않았을 길이(지금부터 그만큼은 채워져 있다고 본다).
    pending의 notice는 앞에 그대로 남긴다. last_kind가 노래면 멘트부터, 멘트면 노래부터 잇는다.
    """
    notices = [slot for slot in pending if slot.kind == "notice"]
    budget = remaining_min * 60 - CLOSING_LEAD_SEC - queued_sec - TALK_SEC["closing"] - sum(s.seconds for s in notices)
    start_index = 1 if last_kind == "song" else 0
    return [*notices, *plan_body(max(int(budget), 0), start_index=start_index), Slot("closing", TALK_SEC["closing"])]
