from seatmate.radio.planner import CLOSING_LEAD_SEC, DEFAULT_SHOW_MIN, plan_show, replan


def kinds(slots):
    return [slot.kind for slot in slots]


def test_twenty_minute_show_fits_before_arrival():
    slots = plan_show(20)
    assert (slots[0].kind, slots[0].reason) == ("song", "signal")  # 시그널 음악으로 시작
    assert slots[1].kind == "opening" and slots[-1].kind == "closing"
    assert sum(slot.seconds for slot in slots) <= 20 * 60 - CLOSING_LEAD_SEC + slots[-1].seconds
    body = kinds(slots[2:-1])
    assert body[:4] == ["song", "story", "song", "talk"]
    assert all(not (a == b == "song") for a, b in zip(body, body[1:], strict=False))  # 노래가 연달아 나오지 않는다


def test_unknown_remaining_time_uses_default_length():
    assert plan_show(None) == plan_show(DEFAULT_SHOW_MIN)


def test_short_trips():
    assert kinds(plan_show(10)) == ["song", "opening", "song", "story", "closing"]
    assert kinds(plan_show(3)) == ["song", "opening", "talk", "closing"]  # 노래가 더 안 들어가면 짧은 토크만
    assert kinds(plan_show(0)) == ["song", "opening", "talk", "closing"]


def test_without_signal_song():
    assert kinds(plan_show(10, lead_song=False)) == ["opening", "song", "story", "song", "closing"]


def test_replan_alternates_after_last_segment():
    assert kinds(replan(5, queued_sec=100, last_kind="song")) == ["story", "closing"]
    assert kinds(replan(10, queued_sec=0, last_kind="story"))[:1] == ["song"]
    assert kinds(replan(1, queued_sec=200, last_kind="song")) == ["closing"]
