"""대화 한 턴을 처리한다. 운전자가 기다리지 않도록 두 가지 방식으로 응답 시간을 줄인다.

- 대답할 때(reply): LLM을 스트리밍으로 받아 문장이 완성될 때마다 바로 SayEvent로 내보낸다.
- 먼저 말을 걸 때(proactive): 미리 만들어 둔 말을 기다림 없이 쓴다. 없으면 이번엔 말하지 않고 만들기 시작한다.
앱과 주고받는 형식(JSON·SSE)은 seatmate.api가 맡고, 여기서는 내부 입력(TurnInput)을 받는다.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
from collections.abc import AsyncGenerator
from dataclasses import dataclass
from typing import Any, Literal

from ..llm import LlmClient, LlmErrorCode, LlmRequest, LlmTextRequest, StreamDelta
from ..llm.schemas.agent_turn import AGENT_TURN_SCHEMA, MAX_UTTERANCE_LENGTH, AgentAction, parse_agent_turn
from ..session import ConversationTurn, PreparedLine, PreparedNothing, Session, SessionStore
from ..time_utils import date_hints, seoul_date, seoul_date_time
from .driver_rules import DRIVER_RULE_RESPONSES, match_driver_rule
from .prompts import PROACTIVE_SYSTEM_PROMPT, REPLY_SYSTEM_PROMPT
from .sentences import SentenceSplitter, offers_unavailable_action

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class TurnInput:
    session_id: str
    now: int
    # 정책 엔진이 지금 말해도 된다고 판단했는지. False면 LLM을 부르지 않고 silent.
    can_speak: bool
    # 운전자가 한 말(음성 인식 결과). 없으면 "먼저 말을 걸어도 되는지" 물어본 것이다.
    driver_said: str | None = None
    # 지금 상황(차량 상태 등). 그대로 LLM에 넘긴다.
    situation: Any = None
    # 장기 기억에서 꺼낸 내용. 예: "11월 4일 오후 회사 발표"
    memories: tuple[str, ...] = ()


DecisionReason = Literal[
    "llm",  # LLM 스트리밍으로 대답함
    "fallback",  # 대답 LLM이 실패해 짧은 맞장구로 대신함
    "prepared",  # 미리 만들어 둔 말로 먼저 말을 걺
    "preparing",  # 미리 만든 말이 없어 이번엔 말하지 않고 만들기 시작함
    "nothing_to_say",  # 미리 만들어 보니 지금은 할 말이 없음
    "llm_failed",  # LLM 실패(안전 차단 등) → silent
    "policy_blocked",  # 정책 엔진이 말하지 말라고 함
    "quiet_mode",  # 조용히 하는 중
    "proactive_cooldown",  # 먼저 말을 건 지 얼마 안 됨
    "no_reply_backoff",  # 질문했는데 대답이 없었음 → 재촉하지 않고 쉼
    "rule_drowsy",  # 졸음 호소 → 휴식 권고
    "rule_quiet",  # "조용히 해" → 알겠다고 하고 조용히
]


@dataclass(frozen=True)
class TurnDecision:
    action: AgentAction
    utterance: str
    expect_reply: bool
    reason: DecisionReason
    # 턴이 끝날 때까지 걸린 시간
    latency_ms: int
    # 첫 문장을 내보낼 때까지 걸린 시간. 말하지 않았으면 None.
    first_say_ms: int | None
    # LLM이 실패했으면 그 원인. 일부 문장을 말한 뒤 끊긴 경우에도 남는다.
    error: LlmErrorCode | None = None


@dataclass(frozen=True)
class SayEvent:
    """이 문장을 바로 읽는다."""

    text: str


@dataclass(frozen=True)
class EndEvent:
    """턴이 끝났다. decision.utterance는 말한 문장 전체."""

    decision: TurnDecision


TurnEvent = SayEvent | EndEvent

PROACTIVE_COOLDOWN_MS = 10 * 60 * 1000
NO_REPLY_BACKOFF_MS = 15 * 60 * 1000
PREPARED_MAX_AGE_MS = 15 * 60 * 1000
MAX_SENTENCES = 2
RECENT_TURNS_FOR_PROMPT = 8
MAX_DRIVER_TEXT_LENGTH = 300
MAX_MEMORIES_FOR_PROMPT = 5

MOCK_REPLY = "그랬군요. 이야기해 줘서 고마워요."
# 운전자가 말했는데 대답 LLM이 실패했을 때. 아무 말도 안 하는 것보다 자연스럽다. 안전 차단일 때는 쓰지 않는다.
REPLY_FALLBACK = "아, 그렇군요."
MOCK_PROACTIVE = {"action": "speak", "utterance": "운전한 지 꽤 됐네요. 오늘 하루는 어땠어요?", "expectReply": True}


@dataclass(frozen=True)
class RespondOptions:
    llm: LlmClient
    sessions: SessionStore
    # 먼저 말을 거는 최소 간격
    proactive_cooldown_ms: int = PROACTIVE_COOLDOWN_MS
    # 질문했는데 대답이 없었을 때 먼저 말을 걸지 않는 시간
    no_reply_backoff_ms: int = NO_REPLY_BACKOFF_MS
    # 미리 만든 말을 쓸 수 있는 시간
    prepared_max_age_ms: int = PREPARED_MAX_AGE_MS


def _silent(reason: DecisionReason, latency_ms: int = 0, error: LlmErrorCode | None = None) -> TurnDecision:
    return TurnDecision("silent", "", False, reason, latency_ms, None, error)


def _context_data(session: Session, turn_input: TurnInput, *, exclude_last_turn: bool) -> dict[str, Any]:
    turns = session.turns[:-1] if exclude_last_turn else session.turns
    return {
        "currentDate": seoul_date(turn_input.now),
        "currentTime": seoul_date_time(turn_input.now),
        "dateHints": date_hints(turn_input.now).as_dict(),
        "recentTurns": [{"speaker": t.speaker, "text": t.text} for t in turns[-RECENT_TURNS_FOR_PROMPT:]],
        "situation": turn_input.situation,
        "memories": list(turn_input.memories[:MAX_MEMORIES_FOR_PROMPT]),
    }


def _record_agent(sessions: SessionStore, session: Session, decision: TurnDecision, now: int, *, is_reply: bool) -> None:
    if decision.action == "silent":
        session.awaiting_reply = False
        return
    sessions.add_turn(session, ConversationTurn("agent", decision.utterance, now))
    session.awaiting_reply = decision.expect_reply
    if not is_reply:
        session.last_proactive_at = now


def _elapsed_ms(started: float) -> int:
    return round((time.perf_counter() - started) * 1000)


# ---------- 먼저 말 걸기: 미리 만들기 ----------

# 백그라운드 작업이 끝나기 전에 가비지 컬렉션되지 않도록 잡아 둔다.
_background: set[asyncio.Task[None]] = set()


async def _prepare(session: Session, turn_input: TurnInput, options: RespondOptions) -> None:
    turn_count = len(session.turns)
    result = await options.llm.generate(
        LlmRequest(
            task="realtime",
            system=PROACTIVE_SYSTEM_PROMPT,
            data=_context_data(session, turn_input, exclude_last_turn=False),
            response_schema=AGENT_TURN_SCHEMA,
            parse=parse_agent_turn,
            mock=lambda: MOCK_PROACTIVE,
        )
    )
    if not result.ok:
        session.prepared = None
        return
    turn = result.value  # type: ignore[union-attr]
    if turn.action == "silent":
        session.prepared = PreparedNothing(turn_input.now, turn_count)
    else:
        session.prepared = PreparedLine(
            turn.action, turn.utterance, turn.expect_reply and "?" in turn.utterance, turn_input.now, turn_count
        )


def prepare_proactive(turn_input: TurnInput, options: RespondOptions) -> asyncio.Task[None]:
    """먼저 말을 걸 말을 미리 만든다. 이미 만드는 중이면 그 작업을 돌려준다. 운행을 시작할 때 불러 두면 좋다."""
    session = options.sessions.get_or_create(turn_input.session_id, turn_input.now)
    if session.preparation is None:
        task = asyncio.create_task(_prepare(session, turn_input, options))
        session.preparation = task
        _background.add(task)

        def finished(done: asyncio.Task[None]) -> None:
            _background.discard(done)
            if session.preparation is done:
                session.preparation = None
            if not done.cancelled() and done.exception() is not None:
                logger.warning("먼저 걸 말 준비 실패: %r", done.exception())

        task.add_done_callback(finished)
    return session.preparation


def _is_fresh(session: Session, now: int, options: RespondOptions) -> bool:
    prepared = session.prepared
    if prepared is None:
        return False
    return prepared.turn_count == len(session.turns) and now - prepared.prepared_at <= options.prepared_max_age_ms


async def _proactive_turn(
    session: Session, turn_input: TurnInput, was_awaiting_reply: bool, options: RespondOptions
) -> AsyncGenerator[TurnEvent, None]:
    now = turn_input.now
    if was_awaiting_reply:
        # 질문했는데 대답 없이 다음 차례가 왔다. 재촉하지 않고 한동안 쉰다.
        session.awaiting_reply = False
        session.quiet_until = now + options.no_reply_backoff_ms
        yield EndEvent(_silent("no_reply_backoff"))
        return
    if session.quiet_until is not None and now < session.quiet_until:
        yield EndEvent(_silent("quiet_mode"))
        return
    if session.last_proactive_at is not None and now - session.last_proactive_at < options.proactive_cooldown_ms:
        yield EndEvent(_silent("proactive_cooldown"))
        return

    prepared = session.prepared if _is_fresh(session, now, options) else None
    if isinstance(prepared, PreparedNothing):
        yield EndEvent(_silent("nothing_to_say"))
        return
    if isinstance(prepared, PreparedLine):
        session.prepared = None
        decision = TurnDecision(prepared.action, prepared.utterance, prepared.expect_reply, "prepared", 0, 0)
        _record_agent(options.sessions, session, decision, now, is_reply=False)
        yield SayEvent(decision.utterance)
        yield EndEvent(decision)
        return

    prepare_proactive(turn_input, options)
    yield EndEvent(_silent("preparing"))


# ---------- 대답하기: 스트리밍 ----------


async def _reply_turn(
    session: Session, turn_input: TurnInput, driver_said: str, was_awaiting_reply: bool, options: RespondOptions
) -> AsyncGenerator[TurnEvent, None]:
    now = turn_input.now
    rule = match_driver_rule(driver_said)
    if rule is not None:
        fixed = DRIVER_RULE_RESPONSES[rule]
        decision = TurnDecision("speak", fixed.utterance, False, "rule_drowsy" if rule == "drowsy" else "rule_quiet", 0, 0)
        _record_agent(options.sessions, session, decision, now, is_reply=True)
        session.quiet_until = now + fixed.quiet_ms
        yield SayEvent(fixed.utterance)
        yield EndEvent(decision)
        return

    started = time.perf_counter()
    splitter = SentenceSplitter()
    said: list[str] = []
    length = 0
    first_say_ms: int | None = None
    failure: LlmErrorCode | None = None
    full = False

    def accept(sentence: str) -> bool:
        """문장 수와 길이 제한 안이고 할 수 없는 일을 제안하지 않으면 받아들인다. 아니면 거기서 멈춘다."""
        nonlocal length, first_say_ms
        if len(said) >= MAX_SENTENCES or length + len(sentence) > MAX_UTTERANCE_LENGTH:
            return False
        if offers_unavailable_action(sentence):
            return False
        said.append(sentence)
        length += len(sentence) + 1
        if first_say_ms is None:
            first_say_ms = _elapsed_ms(started)
        return True

    request = LlmTextRequest(
        task="realtime",
        system=REPLY_SYSTEM_PROMPT,
        data={
            **_context_data(session, turn_input, exclude_last_turn=True),
            "driverSaid": driver_said,
            "answeringQuestion": was_awaiting_reply,
        },
        mock=lambda: MOCK_REPLY,
    )
    # 중간에 그만 읽으면 aclosing이 스트림을 닫고, 스트림이 닫히면 LLM 요청도 취소된다.
    async with contextlib.aclosing(options.llm.stream_text(request)) as stream:  # type: ignore[type-var]
        async for event in stream:
            if isinstance(event, StreamDelta):
                for sentence in splitter.push(event.text):
                    if not accept(sentence):
                        full = True
                        break
                    yield SayEvent(sentence)
                if full:
                    break
            elif not event.ok:
                failure = event.error
    if not full:
        for sentence in splitter.flush():
            if not accept(sentence):
                break
            yield SayEvent(sentence)

    latency_ms = _elapsed_ms(started)
    if not said:
        error: LlmErrorCode = failure or "RESPONSE_EMPTY"
        if error == "SAFETY_BLOCK":
            session.awaiting_reply = False
            yield EndEvent(_silent("llm_failed", latency_ms, error))
            return
        decision = TurnDecision("speak", REPLY_FALLBACK, False, "fallback", latency_ms, latency_ms, error)
        _record_agent(options.sessions, session, decision, now, is_reply=True)
        yield SayEvent(REPLY_FALLBACK)
        yield EndEvent(decision)
        return

    utterance = " ".join(said)
    decision = TurnDecision(
        "speak",
        utterance,
        # 질문일 때만 대답을 기다린다. 운전자가 내 질문에 대답한 차례라면 마무리한다(꼬리 질문 금지).
        "?" in utterance and not was_awaiting_reply,
        "llm",
        latency_ms,
        first_say_ms,
        failure,
    )
    _record_agent(options.sessions, session, decision, now, is_reply=True)
    yield EndEvent(decision)


# ---------- 진입점 ----------


async def respond_stream(turn_input: TurnInput, options: RespondOptions) -> AsyncGenerator[TurnEvent, None]:
    """대화 한 턴을 이벤트로 흘려보낸다. API에서는 이벤트를 그대로 앱에 스트리밍하면 된다."""
    session = options.sessions.get_or_create(turn_input.session_id, turn_input.now)
    driver_said = (turn_input.driver_said or "").strip()[:MAX_DRIVER_TEXT_LENGTH]
    is_reply = driver_said != ""
    was_awaiting_reply = session.awaiting_reply

    if is_reply:
        options.sessions.add_turn(session, ConversationTurn("driver", driver_said, turn_input.now))
        # 운전자가 먼저 말을 걸었다면 조용히 하던 상태를 풀고, 미리 만든 말은 대화가 바뀌었으니 버린다.
        session.quiet_until = None
        session.prepared = None

    if not turn_input.can_speak:
        yield EndEvent(_silent("policy_blocked"))
        return
    inner = (
        _reply_turn(session, turn_input, driver_said, was_awaiting_reply, options)
        if is_reply
        else _proactive_turn(session, turn_input, was_awaiting_reply, options)
    )
    async with contextlib.aclosing(inner):
        async for event in inner:
            yield event


async def respond(turn_input: TurnInput, options: RespondOptions) -> TurnDecision:
    """respond_stream을 끝까지 받아 결과만 돌려준다. 스트리밍이 필요 없는 곳(테스트 등)에서 쓴다."""
    decision: TurnDecision | None = None
    async for event in respond_stream(turn_input, options):
        if isinstance(event, EndEvent):
            decision = event.decision
    assert decision is not None
    return decision
