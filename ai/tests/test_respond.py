from seatmate.agent.respond import (
    PROACTIVE_COOLDOWN_MS,
    REPLY_FALLBACK,
    RespondOptions,
    SayEvent,
    TurnInput,
    prepare_proactive,
    respond,
    respond_stream,
)
from seatmate.session import SessionStore

from .scripted_llm import ScriptedLlm

T0 = 1_793_782_800_000  # 2026-11-04 18:00 KST
MINUTE = 60_000


def options(llm, sessions):
    return RespondOptions(llm=llm, sessions=sessions)


async def collect(turn_input, opts):
    return [event async for event in respond_stream(turn_input, opts)]


def reply(text, now=T0, can_speak=True):
    return TurnInput(session_id="s1", now=now, can_speak=can_speak, driver_said=text)


def proactive(now=T0, can_speak=True):
    return TurnInput(session_id="s1", now=now, can_speak=can_speak)


# ---------- 대답 ----------


async def test_reply_streams_each_sentence_then_ends():
    sessions = SessionStore()
    llm = ScriptedLlm(streams=[(["고생 많았어", "요. 홀가분하", "시겠어요."], None)])
    events = await collect(reply("발표 잘 끝났어"), options(llm, sessions))

    assert [e.text if isinstance(e, SayEvent) else "END" for e in events] == ["고생 많았어요.", "홀가분하시겠어요.", "END"]
    decision = events[-1].decision
    assert (decision.action, decision.utterance, decision.reason, decision.expect_reply) == (
        "speak",
        "고생 많았어요. 홀가분하시겠어요.",
        "llm",
        False,
    )
    data = llm.last_stream_data()
    assert data["driverSaid"] == "발표 잘 끝났어" and data["answeringQuestion"] is False and data["recentTurns"] == []


async def test_stops_reading_after_two_sentences():
    llm = ScriptedLlm(streams=[(["하나예요. ", "둘이에요. ", "셋이에요. ", "넷이에요."], None)])
    decision = await respond(reply("안녕"), options(llm, SessionStore()))
    assert decision.utterance == "하나예요. 둘이에요."
    assert llm.closed_early


async def test_stops_at_offer_the_app_cannot_do():
    llm = ScriptedLlm(streams=[(["좋네요. ", "노래 틀어 드릴까요? ", "다른 말"], None)])
    decision = await respond(reply("심심해"), options(llm, SessionStore()))
    assert decision.utterance == "좋네요."

    only_offer = ScriptedLlm(streams=[(["라디오 켜 드릴게요."], None)])
    assert (await respond(reply("심심해"), options(only_offer, SessionStore()))).reason == "fallback"


async def test_failed_reply_falls_back_to_short_answer():
    llm = ScriptedLlm(streams=[([], "TIMEOUT")])
    events = await collect(reply("오늘 힘들었어"), options(llm, SessionStore()))
    assert events[0] == SayEvent(REPLY_FALLBACK)
    decision = events[-1].decision
    assert (decision.reason, decision.error, decision.utterance) == ("fallback", "TIMEOUT", REPLY_FALLBACK)


async def test_safety_block_stays_silent():
    llm = ScriptedLlm(streams=[([], "SAFETY_BLOCK")])
    decision = await respond(reply("이상한 말"), options(llm, SessionStore()))
    assert (decision.action, decision.reason, decision.error) == ("silent", "llm_failed", "SAFETY_BLOCK")


async def test_question_waits_for_answer_and_answer_is_wrapped_up():
    sessions = SessionStore()
    llm = ScriptedLlm(streams=[(["주말에 뭐 하세요? "], None), (["캠핑 좋죠. 어디로 가요? "], None)])
    first = await respond(reply("주말이다"), options(llm, sessions))
    assert first.expect_reply is True

    second = await respond(reply("캠핑 가", now=T0 + MINUTE), options(llm, sessions))
    assert llm.last_stream_data()["answeringQuestion"] is True
    assert second.expect_reply is False  # 내 질문에 대답한 차례에는 꼬리 질문을 기다리지 않는다
    assert [t["text"] for t in llm.last_stream_data()["recentTurns"]] == ["주말이다", "주말에 뭐 하세요?"]


async def test_drowsy_rule_answers_without_llm_and_keeps_quiet():
    sessions = SessionStore()
    llm = ScriptedLlm()
    events = await collect(reply("아 졸려"), options(llm, sessions))
    assert events[-1].decision.reason == "rule_drowsy"
    assert llm.stream_requests == []

    assert (await respond(proactive(now=T0 + 5 * MINUTE), options(llm, sessions))).reason == "quiet_mode"
    # 운전자가 먼저 말하면 조용히 하던 상태가 풀린다.
    llm.streams.append((["네, 말씀하세요. "], None))
    assert (await respond(reply("근데 있잖아", now=T0 + 6 * MINUTE), options(llm, sessions))).reason == "llm"


async def test_quiet_rule():
    decision = await respond(reply("좀 조용히 해"), options(ScriptedLlm(), SessionStore()))
    assert (decision.reason, decision.utterance) == ("rule_quiet", "알겠어요. 조용히 있을게요.")


async def test_policy_block_records_driver_but_stays_silent():
    sessions = SessionStore()
    decision = await respond(reply("안녕", can_speak=False), options(ScriptedLlm(), sessions))
    assert decision.reason == "policy_blocked"
    assert [t.text for t in sessions.get_or_create("s1", T0).turns] == ["안녕"]


# ---------- 먼저 말 걸기 ----------

LINE = {"action": "speak", "utterance": "아까 발표는 잘 끝났어요?", "expectReply": True}


async def test_first_proactive_turn_starts_preparing_then_speaks_instantly():
    sessions = SessionStore()
    llm = ScriptedLlm(json=[LINE])
    opts = options(llm, sessions)

    first = await respond(proactive(), opts)
    assert first.reason == "preparing"
    await sessions.get_or_create("s1", T0).preparation

    events = await collect(proactive(now=T0 + MINUTE), opts)
    assert events[0] == SayEvent("아까 발표는 잘 끝났어요?")
    decision = events[-1].decision
    assert (decision.reason, decision.first_say_ms, decision.expect_reply) == ("prepared", 0, True)


async def test_cooldown_after_speaking_first():
    sessions = SessionStore()
    llm = ScriptedLlm(json=[LINE])
    opts = options(llm, sessions)
    await prepare_proactive(proactive(), opts)
    await respond(proactive(), opts)
    await respond(reply("응 잘 끝났어", now=T0 + MINUTE), options(ScriptedLlm(streams=[(["다행이에요. "], None)]), sessions))
    assert (await respond(proactive(now=T0 + 2 * MINUTE), opts)).reason == "proactive_cooldown"
    assert (await respond(proactive(now=T0 + PROACTIVE_COOLDOWN_MS + MINUTE), opts)).reason == "preparing"


async def test_model_with_nothing_to_say():
    sessions = SessionStore()
    opts = options(ScriptedLlm(json=[{"action": "silent", "utterance": "", "expectReply": False}]), sessions)
    await prepare_proactive(proactive(), opts)
    assert (await respond(proactive(), opts)).reason == "nothing_to_say"


async def test_prepared_line_is_dropped_after_conversation_moves_on():
    sessions = SessionStore()
    opts = options(ScriptedLlm(json=[LINE], streams=[(["네. "], None)]), sessions)
    await prepare_proactive(proactive(), opts)
    await respond(reply("그냥 하는 말", now=T0 + MINUTE), opts)
    assert (await respond(proactive(now=T0 + 2 * MINUTE), opts)).reason == "preparing"


async def test_unanswered_question_backs_off():
    sessions = SessionStore()
    opts = options(ScriptedLlm(json=[LINE]), sessions)
    await prepare_proactive(proactive(), opts)
    await respond(proactive(), opts)  # 질문함
    assert (await respond(proactive(now=T0 + 11 * MINUTE), opts)).reason == "no_reply_backoff"
    assert (await respond(proactive(now=T0 + 12 * MINUTE), opts)).reason == "quiet_mode"


async def test_preparation_is_not_duplicated():
    sessions = SessionStore()
    llm = ScriptedLlm(json=[LINE, LINE])
    opts = options(llm, sessions)
    first = prepare_proactive(proactive(), opts)
    second = prepare_proactive(proactive(), opts)
    assert first is second
    await first
    assert len(llm.json_requests) == 1
