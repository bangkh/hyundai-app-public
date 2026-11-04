"""운행 하나 동안의 대화 상태. 서버 메모리에만 두고, 운행이 끝나거나 오래 쓰지 않으면 지운다.

운행과 운행 사이의 기억은 여기가 아니라 장기 기억이 맡는다.
서버 프로세스를 하나만 띄워야 하는 이유가 이것이다(uvicorn --workers를 늘리지 않는다).
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from typing import Literal

SESSION_IDLE_TTL_MS = 30 * 60 * 1000
MAX_TURNS = 200


@dataclass(frozen=True)
class ConversationTurn:
    speaker: Literal["driver", "agent"]
    text: str
    at: int


@dataclass(frozen=True)
class PreparedLine:
    """먼저 말을 걸 때 쓸 말을 미리 만들어 둔 것. 말해도 되는 순간이 오면 기다리지 않고 바로 말한다.

    turn_count는 만든 시점의 대화 개수다. 그 뒤로 대화가 오갔으면 내용이 맞지 않으므로 버린다.
    """

    action: Literal["speak", "ask_permission"]
    utterance: str
    expect_reply: bool
    prepared_at: int
    turn_count: int


@dataclass(frozen=True)
class PreparedNothing:
    """모델이 "지금은 할 말이 없다"고 한 것. 같은 상황에서 다시 만들지 않으려고 남긴다."""

    prepared_at: int
    turn_count: int


@dataclass
class Session:
    id: str
    started_at: int
    last_activity_at: int
    # 운행 끝 요약에 쓰도록 이번 운행의 대화를 모두 남긴다(최대 MAX_TURNS개).
    turns: list[ConversationTurn] = field(default_factory=list)
    # 이 시각까지는 먼저 말을 걸지 않는다. "조용히 해", 졸음 호소, 대답 없음 뒤에 설정된다.
    quiet_until: int | None = None
    # 마지막으로 먼저 말을 건 시각. 너무 자주 말을 걸지 않기 위해 쓴다.
    last_proactive_at: int | None = None
    # 직전에 옆자리가 질문을 하고 대답을 기다리는 중인지.
    awaiting_reply: bool = False
    prepared: PreparedLine | PreparedNothing | None = None
    # 지금 미리 만드는 중이면 그 작업. 같은 세션에서 두 번 동시에 만들지 않는다.
    preparation: asyncio.Task[None] | None = None


class SessionStore:
    def __init__(self, idle_ttl_ms: int = SESSION_IDLE_TTL_MS) -> None:
        self._idle_ttl_ms = idle_ttl_ms
        self._sessions: dict[str, Session] = {}

    def get_or_create(self, session_id: str, now: int) -> Session:
        """세션을 찾는다. 오래 쓰지 않은 세션은 지우고 새로 만든다."""
        existing = self._sessions.get(session_id)
        if existing is not None and now - existing.last_activity_at < self._idle_ttl_ms:
            return existing
        created = Session(id=session_id, started_at=now, last_activity_at=now)
        self._sessions[session_id] = created
        return created

    def add_turn(self, session: Session, turn: ConversationTurn) -> None:
        session.turns.append(turn)
        if len(session.turns) > MAX_TURNS:
            del session.turns[: len(session.turns) - MAX_TURNS]
        session.last_activity_at = turn.at

    def end(self, session_id: str) -> Session | None:
        """운행을 끝낸다. 요약에 쓰도록 세션을 돌려주고 저장소에서는 지운다."""
        return self._sessions.pop(session_id, None)

    def sweep(self, now: int) -> None:
        """오래 쓰지 않은 세션을 정리한다."""
        for session_id in [sid for sid, s in self._sessions.items() if now - s.last_activity_at >= self._idle_ttl_ms]:
            del self._sessions[session_id]
