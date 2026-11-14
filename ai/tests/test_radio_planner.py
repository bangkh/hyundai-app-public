from seatmate.radio.planner import (
    CLOSING_LEAD_SEC,
    DEFAULT_MIX,
    DEFAULT_SHOW_MIN,
    MIXES,
    SIGNAL_SEC,
    continue_at,
    plan_show,
    replan,
)


def kinds(slots):
    return [slot.kind for slot in slots]


def music_share(slots):
    return sum(s.seconds for s in slots if s.kind == "song") / sum(s.seconds for s in slots)


def test_twenty_minute_show_fits_before_arrival():
    slots = plan_show(20)
    assert (slots[0].kind, slots[0].reason, slots[0].seconds) == ("song", "signal", SIGNAL_SEC)  # 짧은 시그널로 시작
    assert slots[1].kind == "opening" and slots[-1].kind == "closing"
    assert sum(slot.seconds for slot in slots) <= 20 * 60 - CLOSING_LEAD_SEC + slots[-1].seconds
    body = kinds(slots[2:-1])
    assert body[:5] == ["song", "story", "talk", "story", "talk"]  # 기본은 토크 위주: 곡 하나 뒤 멘트 넷
    assert all(not (a == b == "song") for a, b in zip(body, body[1:], strict=False))  # 노래가 연달아 나오지 않는다


def test_mixes_order_by_how_much_music():
    assert DEFAULT_MIX == "talk"
    shares = {mix: music_share(plan_show(25, mix=mix)) for mix in MIXES}
    assert shares["talk"] < 0.33 < shares["balanced"] < 0.5 < shares["music"]
    assert kinds(plan_show(25, mix="balanced"))[2:5] == ["song", "story", "talk"]
    assert kinds(plan_show(25, mix="music"))[2:6] == ["song", "story", "song", "talk"]


def test_unknown_remaining_time_uses_default_length():
    assert plan_show(None) == plan_show(DEFAULT_SHOW_MIN)


def test_short_trips():
    assert kinds(plan_show(10)) == ["song", "opening", "song", "story", "talk", "closing"]
    assert kinds(plan_show(3)) == ["song", "opening", "talk", "closing"]  # 노래가 더 안 들어가면 토크만
    assert kinds(plan_show(0)) == ["song", "opening", "talk", "closing"]


def test_without_signal_song():
    assert kinds(plan_show(10, lead_song=False)) == ["opening", "song", "story", "talk", "closing"]


def test_replan_continues_the_running_order():
    talk = MIXES["talk"]
    assert continue_at(talk, ["song", "opening"]) == 0  # 오프닝 뒤는 곡
    assert continue_at(talk, ["song", "story", "talk"]) == 3  # 곡 뒤 두 번째 사연
    assert continue_at(talk, ["song", "story", "talk", "story", "talk"]) == 0  # 멘트 넷 뒤는 곡
    assert kinds(replan(6, queued_sec=100, recent=["song"])) == ["story", "closing"]
    assert kinds(replan(10, 0, ["song", "story"], mix="balanced"))[:1] == ["talk"]
    assert kinds(replan(10, 0, ["song", "story", "talk"], mix="balanced"))[:1] == ["song"]
    assert kinds(replan(1, queued_sec=200, recent=["song"])) == ["closing"]
