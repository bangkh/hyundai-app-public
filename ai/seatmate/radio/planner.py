"""편성표: 남은 시간에 맞춰 앞으로 나갈 조각 순서를 짠다. LLM이 아니라 규칙으로 짠다(길이 계산이 틀리지 않게).

기본 순서: 시그널 → opening → song → story → talk → song → story → talk → song → ... → closing
- 시그널: 방송 시작을 알리는 짧은 음악(25초 안팎). 첫 멘트의 대본·음성을 만드는 동안(약 20초) 조용하지 않게 한다.
- 곡 사이에는 멘트 두 개(사연과 토크, 각 2분 안팎)를 잇는다. 멘트마다 곡을 넣으면 운행 시간의 70% 넘게 음악이 된다.
  지금 길이로는 음악이 40% 안팎이다(25분 운행: 시그널과 곡 3개, 멘트 8개).
- 클로징은 도착 CLOSING_LEAD_SEC 전에 시작하도록 둔다.
"""

from __future__ import annotations

from dataclasses import dataclass

DEFAULT_SHOW_MIN = 20  # 경로가 없어 남은 시간을 모를 때
CLOSING_LEAD_SEC = 90
SIGNAL_SEC = 25  # 시그널 음악 길이
SONG_SEC = 180  # 편성할 때 노래 한 곡의 어림 길이
TALK_SEC = {"opening": 45, "story": 120, "talk": 120, "closing": 30}
SLACK_SEC = 30  # 마지막 조각이 이만큼 넘쳐도 넣는다(클로징이 조금 늦게 시작할 뿐이다)
_CYCLE = ("song", "story", "talk")  # 곡 하나 뒤에 사연과 토크
_NEXT_AFTER = {"song": 1, "story": 2, "talk": 0}  # 마지막 조각 다음에 올 _CYCLE 위치(오프닝·클로징 뒤는 곡부터)


@dataclass(frozen=True)
class Slot:
    kind: str  # opening | story | talk | song | closing
    seconds: int  # 목표 길이. 노래는 어림값
    reason: str | None = None  # 시그널 음악이면 signal


def slot_seconds(kind: str) -> int:
    return SONG_SEC if kind == "song" else TALK_SEC[kind]


def plan_body(budget_sec: int, *, start_index: int = 0) -> list[Slot]:
    """오프닝과 클로징 사이를 채운다. 다음 조각이 남은 시간에 안 들어가면 멈춘다."""
    slots: list[Slot] = []
    index = start_index
    while True:
        kind = _CYCLE[index % len(_CYCLE)]
        seconds = slot_seconds(kind)
        if seconds > budget_sec + SLACK_SEC:
            # 노래가 안 들어가면 토크라도 넣어 본다(바로 앞이 노래이거나 아무것도 없을 때만. 멘트가 셋 넘게 잇따르지 않게).
            if kind == "song" and TALK_SEC["talk"] <= budget_sec + SLACK_SEC and (not slots or slots[-1].kind == "song"):
                slots.append(Slot("talk", TALK_SEC["talk"]))
            break
        slots.append(Slot(kind, seconds))
        budget_sec -= seconds
        index += 1
    return slots


def plan_show(remaining_min: int | None, *, lead_song: bool = True) -> list[Slot]:
    total = (remaining_min if remaining_min is not None else DEFAULT_SHOW_MIN) * 60
    head = [Slot("song", SIGNAL_SEC, "signal")] if lead_song else []
    budget = total - CLOSING_LEAD_SEC - TALK_SEC["opening"] - TALK_SEC["closing"] - sum(s.seconds for s in head)
    body = plan_body(max(budget, 0))
    if not body:
        body = [Slot("talk", TALK_SEC["talk"])]  # 아주 짧은 운행: 인사, 짧은 토크, 마무리
    return [*head, Slot("opening", TALK_SEC["opening"]), *body, Slot("closing", TALK_SEC["closing"])]


def replan(remaining_min: int, queued_sec: float, last_kind: str | None) -> list[Slot]:
    """상황이 바뀌었을 때 아직 만들지 않은 조각을 다시 짠다.

    queued_sec: 이미 만든 조각 중 아직 재생되지 않았을 길이(지금부터 그만큼은 채워져 있다고 본다).
    last_kind 다음 순서부터 잇는다(노래 뒤는 사연, 사연 뒤는 토크, 토크 뒤는 노래).
    """
    budget = remaining_min * 60 - CLOSING_LEAD_SEC - queued_sec - TALK_SEC["closing"]
    start_index = _NEXT_AFTER.get(last_kind or "", 0)
    return [*plan_body(max(int(budget), 0), start_index=start_index), Slot("closing", TALK_SEC["closing"])]
