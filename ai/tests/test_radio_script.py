import pytest

from seatmate.radio.script import ScriptLine, check_script, parse_script, situation_for_script


def lines(text):
    return [ScriptLine("A", text)]


def test_parse_keeps_known_speakers_only():
    assert parse_script({"lines": [{"speaker": "A", "text": " 안녕하세요. "}]}, ["A"]) == [ScriptLine("A", "안녕하세요.")]
    assert parse_script({"lines": [{"speaker": "B", "text": "안녕"}]}, ["A"]) is None
    assert parse_script({"lines": [{"speaker": "A", "text": "줄\n바꿈"}]}, ["A"]) is None
    assert parse_script({"lines": []}, ["A"]) is None
    assert parse_script("안녕", ["A"]) is None


@pytest.mark.parametrize(
    ("text", "topic", "message", "severe"),
    [
        ("지금 반도체주를 사세요. " * 4, "직장", "투자 권유", True),
        ("대통령 이야기를 해 볼게요. " * 4, "일상", "정당", True),
        ("다음 교차로에서 좌회전하세요. " * 4, "연애", "길 안내", True),
        ("여러분 안녕하세요. 오늘도 수고하셨어요. " * 3, "연애", "한 사람", False),
        ("짧아요.", "연애", "너무 짧다", False),
        ("길어요. " * 100, "연애", "너무 길다", False),
    ],
)
def test_check_finds_problems(text, topic, message, severe):
    problem = check_script(lines(text), topic=topic, target_chars=60, has_facts=False)
    assert problem is not None and message in problem.message and problem.severe is severe


def test_check_passes_good_script_and_allows_trip_numbers():
    text = "집까지 12분 남았네요. 오늘 하루도 정말 수고 많으셨어요. 편하게 들으면서 가요."
    assert check_script(lines(text), topic="직장", target_chars=50, has_facts=False) is None


def test_market_numbers_only_matter_for_market_topics(monkeypatch):
    from seatmate.radio import script

    text = "오늘 코스피는 2500을 넘었어요. 요즘 주가가 3% 올랐대요. " * 2
    assert check_script(lines(text), topic="직장", target_chars=50, has_facts=False) is None  # 지금 주제에는 시세 주제가 없다
    monkeypatch.setattr(script, "MARKET_TOPICS", frozenset({"주식"}))
    problem = check_script(lines(text), topic="주식", target_chars=50, has_facts=False)
    assert problem is not None and "시세 데이터" in problem.message


def test_situation_keeps_only_safe_values():
    vehicle = {
        "destination": "집",
        "remainingMin": 12,
        "wiperOn": True,
        "speedKmh": 80,
        "nextTurnMeters": 300,
        "route": {
            "maneuvers": [{"kind": "LEFT", "description": "판교IC 방면", "distanceM": 80, "branch": False}],
            "jams": [{"level": "HEAVY", "roadName": "대왕판교로", "startM": 0, "lengthM": 1, "avgKmh": 9}],
            "delayMin": 7,
        },
        "places": [{"name": "회사", "kind": "OFFICE", "etaMin": 30}],
        "batteryPercent": 12,  # 안내 멘트로 이어지므로 넘기지 않는다
    }
    assert situation_for_script(vehicle) == {
        "destination": "집",
        "remainingMin": 12,
        "wiperOn": True,
        "trafficDelayMin": 7,
        "jams": [{"road": "대왕판교로", "level": "HEAVY"}],
    }
    assert situation_for_script(None) is None


def test_english_words_are_only_for_song_titles():
    from seatmate.radio.script import check_script

    talk = "적당한 Distance가 필요해요. " * 8
    problem = check_script([ScriptLine("A", talk)], topic="연애", target_chars=60, has_facts=False)
    assert problem is not None and "Distance" in problem.message and not problem.severe
    song = "오늘 저녁에 어울리는 곡을 골랐어요. 다음 곡으로 홀리즈나의 Going Home 들려드릴게요. IT 이야기도 해요. " * 2
    assert (
        check_script([ScriptLine("A", song)], topic="연애", target_chars=110, has_facts=False, allowed_latin="Going Home") is None
    )


def test_region_goes_to_the_script_as_where_the_car_is_now():
    from seatmate.radio.script import situation_for_script

    situation = situation_for_script({"region": "강남구 역삼동", "destination": "집"})
    assert situation == {"destination": "집", "currentArea": "강남구 역삼동"}
