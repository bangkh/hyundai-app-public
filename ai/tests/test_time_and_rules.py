from datetime import UTC, datetime

import pytest

from seatmate.agent.driver_rules import match_driver_rule
from seatmate.agent.sentences import SentenceSplitter, clean_sentence, offers_unavailable_action
from seatmate.time_utils import date_hints, replace_relative_dates, seoul_date, seoul_date_time


def ms(text: str) -> int:
    return int(datetime.fromisoformat(text).replace(tzinfo=UTC).timestamp() * 1000)


def test_seoul_time_is_used_regardless_of_server_zone():
    assert seoul_date_time(ms("2026-11-04T09:30:00")) == "2026-11-04 (수) 18:30"
    assert seoul_date(ms("2026-11-04T16:00:00")) == "2026-11-05"  # 한국은 이미 다음 날


def test_date_hints_on_wednesday():
    hints = date_hints(ms("2026-11-04T03:00:00"))
    assert hints.as_dict() == {
        "today": "11월 4일(수)",
        "yesterday": "11월 3일(화)",
        "tomorrow": "11월 5일(목)",
        "thisWeekend": "11월 7일(토)~8일(일)",
        "nextWeek": "11월 9일(월)~15일(일)",
        "nextWeekend": "11월 14일(토)~15일(일)",
    }


def test_date_hints_on_sunday_and_across_months():
    sunday = date_hints(ms("2026-11-08T03:00:00"))
    assert sunday.thisWeekend == "11월 7일(토)~8일(일)"
    assert sunday.nextWeek == "11월 9일(월)~15일(일)"
    assert date_hints(ms("2026-10-30T03:00:00")).thisWeekend == "10월 31일(토)~11월 1일(일)"


def test_replace_relative_dates():
    hints = date_hints(ms("2026-11-04T03:00:00"))
    assert (
        replace_relative_dates("이번 주말에 캠핑, 다음 주말엔 집", hints)
        == "11월 7일(토)~8일(일)에 캠핑, 11월 14일(토)~15일(일)엔 집"
    )
    assert replace_relative_dates("오늘 오후 발표", hints) == "11월 4일(수) 오후 발표"
    assert replace_relative_dates("이번 주말 11월 7일(토)~8일(일) 캠핑", hints) == "11월 7일(토)~8일(일) 캠핑"
    assert replace_relative_dates("지난주 일", hints) == "지난주 일"


@pytest.mark.parametrize(
    ("said", "rule"),
    [
        ("아 졸려", "drowsy"),
        ("잠이 와요", "drowsy"),
        ("눈이 감겨", "drowsy"),
        ("좀 조용히 해", "quiet"),
        ("말 좀 걸지 마", "quiet"),
        ("배고파", None),
    ],
)
def test_driver_rules(said, rule):
    assert match_driver_rule(said) == rule


def test_sentence_splitter_waits_for_space_after_sentence_end():
    splitter = SentenceSplitter()
    assert splitter.push("고생 많았어요") == []
    assert splitter.push("! 홀가분") == ["고생 많았어요!"]
    assert splitter.push("하시겠어요.") == []
    assert splitter.flush() == ["홀가분하시겠어요."]


def test_sentence_splitter_handles_newlines_and_decimals():
    assert SentenceSplitter().push("정말요?\n어디로… 가요? ") == ["정말요?", "어디로…", "가요?"]
    assert SentenceSplitter().push("3.5km 남았어요. ") == ["3.5km 남았어요."]


@pytest.mark.parametrize("text", ["노래 틀어 드릴까요?", "라디오 좀 틀어볼까요?", "에어컨 켜 드릴게요.", "길 찾아 드릴까요?"])
def test_blocks_offers_the_app_cannot_do(text):
    assert offers_unavailable_action(text)


@pytest.mark.parametrize("text", ["노래 좋네요.", "주말에 뭐 할 거예요?", "푹 쉬세요."])
def test_allows_plain_conversation(text):
    assert not offers_unavailable_action(text)


def test_clean_sentence_removes_emoji_and_spaces():
    assert clean_sentence("  좋아요 😊\n정말   좋아요 ") == "좋아요 정말 좋아요"


def test_shifted_clock_starts_at_the_given_seoul_time_and_keeps_running():
    from seatmate.api.server import shifted_clock

    real = [1_000_000]
    clock = shifted_clock("2026-11-06T18:40", real_ms=lambda: real[0])
    assert seoul_date_time(clock()) == "2026-11-06 (금) 18:40"
    real[0] += 25 * 60_000
    assert seoul_date_time(clock()) == "2026-11-06 (금) 19:05"
