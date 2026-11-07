from seatmate.radio.planner import CLOSING_LEAD_SEC, DEFAULT_SHOW_MIN, SIGNAL_SEC, plan_show, replan


def kinds(slots):
    return [slot.kind for slot in slots]


def test_twenty_minute_show_fits_before_arrival():
    slots = plan_show(20)
    assert (slots[0].kind, slots[0].reason, slots[0].seconds) == ("song", "signal", SIGNAL_SEC)  # 짧은 시그널로 시작
    assert slots[1].kind == "opening" and slots[-1].kind == "closing"
    assert sum(slot.seconds for slot in slots) <= 20 * 60 - CLOSING_LEAD_SEC + slots[-1].seconds
    body = kinds(slots[2:-1])
    assert body[:3] == ["song", "story", "talk"]  # 곡 하나 뒤에 사연과 토크
    assert all(not (a == b == "song") for a, b in zip(body, body[1:], strict=False))  # 노래가 연달아 나오지 않는다


def test_music_is_under_half_of_a_commute():
    slots = plan_show(25)
    music = sum(s.seconds for s in slots if s.kind == "song")
    assert music / sum(s.seconds for s in slots) < 0.5
    talk_runs = "".join("s" if s.kind == "song" else "t" for s in slots).split("s")
    assert max(len(run) for run in talk_runs) <= 3  # 멘트는 길어도 셋까지 잇따른다(오프닝 뒤, 클로징 앞)


def test_unknown_remaining_time_uses_default_length():
    assert plan_show(None) == plan_show(DEFAULT_SHOW_MIN)


def test_short_trips():
    assert kinds(plan_show(10)) == ["song", "opening", "song", "story", "talk", "closing"]
    assert kinds(plan_show(3)) == ["song", "opening", "talk", "closing"]  # 노래가 더 안 들어가면 토크만
    assert kinds(plan_show(0)) == ["song", "opening", "talk", "closing"]


def test_without_signal_song():
    assert kinds(plan_show(10, lead_song=False)) == ["opening", "song", "story", "talk", "closing"]


def test_replan_continues_after_last_segment():
    assert kinds(replan(6, queued_sec=100, last_kind="song")) == ["story", "closing"]
    assert kinds(replan(10, queued_sec=0, last_kind="story"))[:1] == ["talk"]
    assert kinds(replan(10, queued_sec=0, last_kind="talk"))[:1] == ["song"]
    assert kinds(replan(1, queued_sec=200, last_kind="song")) == ["closing"]
