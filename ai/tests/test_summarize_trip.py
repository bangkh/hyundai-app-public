from seatmate.agent.summarize_trip import summarize_trip
from seatmate.session import ConversationTurn, SessionStore

from .scripted_llm import ScriptedLlm

T0 = 1_793_782_800_000  # 2026-11-04 (수) 18:00 KST


def session_with(*turns):
    sessions = SessionStore()
    session = sessions.get_or_create("trip", T0)
    for speaker, text in turns:
        sessions.add_turn(session, ConversationTurn(speaker, text, T0))
    return session


async def test_no_driver_speech_skips_llm():
    llm = ScriptedLlm()
    outcome = await summarize_trip(session_with(("agent", "안녕하세요")), llm, T0)
    assert outcome.ok and outcome.value.summary == "" and outcome.value.remember == []
    assert llm.json_requests == []


async def test_relative_dates_are_replaced_before_checking():
    llm = ScriptedLlm(
        json=[
            {
                "summary": "운전자는 이번 주말에 캠핑을 간다.",
                "remember": [{"category": "event", "summary": "이번 주말 캠핑", "expiresInDays": 5}],
            }
        ]
    )
    outcome = await summarize_trip(session_with(("driver", "주말에 캠핑 가")), llm, T0)
    assert outcome.value.summary == "운전자는 11월 7일(토)~8일(일)에 캠핑을 간다."
    assert outcome.value.remember[0].summary == "11월 7일(토)~8일(일) 캠핑"
    data = llm.json_requests[0].data
    assert data["dateHints"]["thisWeekend"] == "11월 7일(토)~8일(일)"
    assert data["conversation"] == [{"speaker": "driver", "text": "주말에 캠핑 가"}]


async def test_failure_is_reported():
    outcome = await summarize_trip(session_with(("driver", "안녕")), ScriptedLlm(json=["FAIL"]), T0)
    assert not outcome.ok and outcome.error == "TIMEOUT"
