"""편성표: 남은 시간에 맞춰 앞으로 나갈 조각 순서를 짠다. LLM이 아니라 규칙으로 짠다(길이 계산이 틀리지 않게).

기본 순서: 시그널 → opening → song → (곡 사이 멘트들) → song → ... → closing
- 시그널: 방송 시작을 알리는 짧은 음악(25초 안팎). 첫 멘트의 대본·음성을 만드는 동안(약 20초) 조용하지 않게 한다.
- 곡 사이에 멘트를 몇 개 둘지는 편성 유형(MIXES)으로 정한다. 듣는 사람이 고르게 할 예정이고, 기본은 토크 위주다.
  실제 라디오(2026-11 조사): 토크 위주 방송은 2시간에 6~8곡(15~20분에 한 곡), 사연·음악 방송은 2시간에 20곡(6분에 한 곡).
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

# 편성 유형: 곡 하나와 그 뒤 멘트들을 한 바퀴로 돈다. 25분 운행 기준 음악 비중은 talk 27%, balanced 42%, music 55% 안팎.
MIXES: dict[str, tuple[str, ...]] = {
    "talk": ("song", "story", "talk", "story", "talk"),  # 토크 위주: 곡 사이 멘트 넷(10분 남짓)
    "balanced": ("song", "story", "talk"),  # 곡 사이 사연과 토크
    "music": ("song", "story", "song", "talk"),  # 음악 위주: 곡 사이 멘트 하나
}
DEFAULT_MIX = "talk"


@dataclass(frozen=True)
class Slot:
    kind: str  # opening | story | talk | song | closing
    seconds: int  # 목표 길이. 노래는 어림값
    reason: str | None = None  # 시그널 음악이면 signal


def slot_seconds(kind: str) -> int:
    return SONG_SEC if kind == "song" else TALK_SEC[kind]


def plan_body(budget_sec: int, cycle: tuple[str, ...], *, start_index: int = 0) -> list[Slot]:
    """오프닝과 클로징 사이를 채운다. 다음 조각이 남은 시간에 안 들어가면 멈춘다."""
    slots: list[Slot] = []
    index = start_index
    while True:
        kind = cycle[index % len(cycle)]
        seconds = slot_seconds(kind)
        if seconds > budget_sec + SLACK_SEC:
            # 노래가 안 들어가면 토크라도 넣어 본다(바로 앞이 노래이거나 아무것도 없을 때만).
            if kind == "song" and TALK_SEC["talk"] <= budget_sec + SLACK_SEC and (not slots or slots[-1].kind == "song"):
                slots.append(Slot("talk", TALK_SEC["talk"]))
            break
        slots.append(Slot(kind, seconds))
        budget_sec -= seconds
        index += 1
    return slots


def continue_at(cycle: tuple[str, ...], recent: list[str]) -> int:
    """이미 나간(또는 만들고 있는) 조각 순서 recent에 가장 길게 이어지는 cycle 위치. 오프닝 뒤는 곡부터."""
    best, best_match = 0, -1
    for start in range(len(cycle)):
        match = 0
        while match < min(len(recent), len(cycle)) and cycle[(start - match - 1) % len(cycle)] == recent[-1 - match]:
            match += 1
        if match > best_match:
            best, best_match = start, match
    return best


def plan_show(remaining_min: int | None, *, lead_song: bool = True, mix: str = DEFAULT_MIX) -> list[Slot]:
    total = (remaining_min if remaining_min is not None else DEFAULT_SHOW_MIN) * 60
    head = [Slot("song", SIGNAL_SEC, "signal")] if lead_song else []
    budget = total - CLOSING_LEAD_SEC - TALK_SEC["opening"] - TALK_SEC["closing"] - sum(s.seconds for s in head)
    body = plan_body(max(budget, 0), MIXES[mix])
    if not body:
        body = [Slot("talk", TALK_SEC["talk"])]  # 아주 짧은 운행: 인사, 짧은 토크, 마무리
    return [*head, Slot("opening", TALK_SEC["opening"]), *body, Slot("closing", TALK_SEC["closing"])]


def replan(remaining_min: int, queued_sec: float, recent: list[str], *, mix: str = DEFAULT_MIX) -> list[Slot]:
    """상황이 바뀌었을 때 아직 만들지 않은 조각을 다시 짠다.

    queued_sec: 이미 만든 조각 중 아직 재생되지 않았을 길이(지금부터 그만큼은 채워져 있다고 본다).
    recent: 지금까지 나간 조각 종류(만들고 있는 조각 포함). 그 순서를 이어서 짠다.
    """
    cycle = MIXES[mix]
    budget = remaining_min * 60 - CLOSING_LEAD_SEC - queued_sec - TALK_SEC["closing"]
    start_index = continue_at(cycle, recent[-len(cycle) :])
    return [*plan_body(max(int(budget), 0), cycle, start_index=start_index), Slot("closing", TALK_SEC["closing"])]
