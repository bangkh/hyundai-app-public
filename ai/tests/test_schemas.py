import pytest

from seatmate.llm.schemas.agent_turn import parse_agent_turn
from seatmate.llm.schemas.memory_candidate import is_storable_summary, parse_memory_candidates
from seatmate.llm.schemas.trip_summary import parse_trip_summary


def test_agent_turn_requires_exact_keys():
    assert parse_agent_turn({"action": "speak", "utterance": " 안녕하세요 ", "expectReply": False}).utterance == "안녕하세요"
    assert parse_agent_turn({"action": "speak", "utterance": "안녕", "expectReply": False, "extra": 1}) is None
    assert parse_agent_turn({"action": "shout", "utterance": "안녕", "expectReply": False}) is None
    assert parse_agent_turn({"action": "speak", "utterance": "", "expectReply": False}) is None
    assert parse_agent_turn({"action": "speak", "utterance": "가" * 121, "expectReply": False}) is None


def test_silent_turn_drops_text():
    turn = parse_agent_turn({"action": "silent", "utterance": "무시됨", "expectReply": True})
    assert (turn.action, turn.utterance, turn.expect_reply) == ("silent", "", False)


@pytest.mark.parametrize(
    "summary",
    [
        "오늘 오후 발표",
        "다음 주 회의",
        "방금 들은 노래",
        "연락처 010-1234-5678",
        "메일 a.b@example.com",
        "카드 1234-5678-1234-5678",
    ],
)
def test_unstorable_summaries(summary):
    assert not is_storable_summary(summary)


def test_memory_candidates_keep_only_valid_items():
    items = [
        {"category": "event", "summary": "11월 7일(토) 캠핑", "expiresInDays": 5},
        {"category": "event", "summary": "내일 캠핑", "expiresInDays": 5},  # 상대 날짜
        {"category": "mood", "summary": "기분 좋음", "expiresInDays": 1},  # 모르는 종류
        {"category": "interest", "summary": "등산", "expiresInDays": True},  # bool은 정수가 아니다
        {"category": "preference", "summary": "커피는 아메리카노", "expiresInDays": 365},
    ]
    kept = parse_memory_candidates(items, 5)
    assert [item.summary for item in kept] == ["11월 7일(토) 캠핑", "커피는 아메리카노"]
    assert parse_memory_candidates("not a list", 5) is None
    assert len(parse_memory_candidates(items, 1)) == 1


def test_trip_summary_blanks_bad_summary_but_keeps_memories():
    parsed = parse_trip_summary(
        {"summary": "오늘 발표를 마쳤다.", "remember": [{"category": "interest", "summary": "등산", "expiresInDays": 90}]}
    )
    assert parsed.summary == ""
    assert [m.summary for m in parsed.remember] == ["등산"]
    assert parse_trip_summary({"summary": "요약", "remember": "x"}) is None
    assert parse_trip_summary({"summary": "요약"}) is None
