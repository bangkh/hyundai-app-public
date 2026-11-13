import pytest

from seatmate.radio.script import ScriptLine, check_script, check_story_frame, parse_script, situation_for_script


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
        ("운전자분들 오늘도 수고하셨어요. 천천히 가요. " * 3, "연애", "한 사람", False),
        ("우리 팀 기쁨조 역할을 맡았대요. 웃기죠. " * 3, "직장", "비하", True),
        ("그건 개나 줘 버려요. 퇴근이 먼저예요. " * 3, "직장", "비하", True),
        ("오늘도 소리 질러! 퇴근길 라디오 시작합니다. " * 3, "직장", "상투어", False),
        ("그게 바로 소중한 추억이 되는 거죠. 오늘도 고마워요. " * 3, "연애", "상투어", False),
        ("(웃음) 그 마음 알아요. 오늘도 수고했어요. " * 3, "연애", "괄호", False),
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


def test_story_frame_accepts_long_title_and_natural_duo_without_weakening_regular_talk():
    intro = "오늘의 이야기 제목은 " + "긴 제목과 " * 38 + "마지막 이야기예요."
    reaction = [
        ScriptLine("A", "나는 그런 날엔 괜히 자세부터 바르게 되더라."),
        ScriptLine("B", "너는 문 앞에만 가도 인사를 세 번 하잖아."),
        ScriptLine("A", "맞아. 문이 열리기 전에 먼저 인사할 때도 있어."),
    ]
    text = " ".join([intro, *(line.text for line in reaction)])
    assert len(text) > 320  # 긴 제목을 빼고도 자연스러운 대화 분량을 남긴다
    assert check_story_frame(intro, reaction, fiction=True, topic="직장", target_chars=100) is None
    regular = check_script([ScriptLine("A", text)], topic="직장", target_chars=100, has_facts=False)
    assert regular is not None and "너무 길다" in regular.message


def test_story_frame_still_rejects_excessive_length_and_unsafe_content():
    intro = "오늘의 이야기 제목은 사무실 앞에서 만난 인사예요."
    long_reaction = "괜히 문 앞에서 머뭇거릴 때가 있어요. " * 30
    problem = check_story_frame(intro, long_reaction, fiction=True, topic="직장", target_chars=100)
    assert problem is not None and "너무 길다" in problem.message
    unsafe = check_story_frame(intro, "다음 교차로에서 좌회전하세요.", fiction=True, topic="직장", target_chars=100)
    assert unsafe is not None and unsafe.severe and "길 안내" in unsafe.message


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


def test_speech_tags_are_allowed_and_not_counted():
    from seatmate.radio.script import plain_text

    text = "아니 팀장님이 맞팔을 왜 걸어. <laugh> 받으면 주말 피드를 다 보시는 거잖아. <short pause> 망했다."
    assert plain_text(text) == "아니 팀장님이 맞팔을 왜 걸어. 받으면 주말 피드를 다 보시는 거잖아. 망했다."
    # 영어 단어 검사와 글자 수에서 표시는 빼고 센다
    assert check_script(lines(text), topic="직장", target_chars=len(plain_text(text)), has_facts=False) is None


def test_next_song_title_must_be_in_the_script():
    text = "오늘 하루도 수고 많으셨어요. 이제 노래 한 곡 들으면서 가요."
    problem = check_script(lines(text), topic="일상", target_chars=30, has_facts=False, next_song="창밖의 비")
    assert problem is not None and "창밖의 비" in problem.message and problem.severe is False
    ok = text + " 다음 곡은 창밖의 비예요."
    assert check_script(lines(ok), topic="일상", target_chars=40, has_facts=False, next_song="창밖의 비") is None


def test_traffic_talk_needs_traffic_data():
    text = "퇴근길 차들이 줄지어 서 있어요. 오늘은 천천히 가요. 음악 들으면서요."
    problem = check_script(lines(text), topic="직장", target_chars=40, has_facts=False, traffic=False)
    assert problem is not None and "정체 정보" in problem.message
    assert check_script(lines(text), topic="직장", target_chars=40, has_facts=False, traffic=True) is None
    also = "창밖으로 비도 오고 차도 막히고 집에 가고 싶은 시간이에요. 천천히 가요."
    assert check_script(lines(also), topic="직장", target_chars=40, has_facts=False, traffic=False) is not None
    work = "오늘 일이 밀려서 정신없었죠. 그래도 퇴근했으니 됐어요. 음악 들으면서 가요."
    assert check_script(lines(work), topic="직장", target_chars=40, has_facts=False, traffic=False) is None


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("와이퍼 움직이는 속도 보니까 오늘 비 많이 오네요. 천천히 가요.", "와이퍼"),
        ("오늘 하루 당신도 참 수고 많았어요. 천천히 가요. 음악 들으면서요.", "당신"),
    ],
)
def test_signal_names_and_calling_you_are_rewritten(text, message):
    problem = check_script(lines(text), topic="일상", target_chars=len(text), has_facts=False)
    assert problem is not None and message in problem.message and problem.severe is False


def test_plain_text_leaves_no_space_before_punctuation():
    from seatmate.radio.script import plain_text

    assert plain_text("그 머쓱함이란 참 <laugh>.") == "그 머쓱함이란 참."


def test_slow_cars_count_as_traffic_talk():
    text = "창밖을 보니까 비가 내려서 차들이 천천히 움직이고 있어요. 오늘도 고생 많았죠."
    problem = check_script(lines(text), topic="직장", target_chars=40, has_facts=False, traffic=False)
    assert problem is not None and "정체 정보" in problem.message


def test_the_corner_right_after_a_jam_mentions_it():
    plain = "오늘의 이야기, 의자 하나 사러 갔다가 면접 봤습니다, 들려드릴게요."
    problem = check_script(lines(plain), topic="직장", target_chars=30, has_facts=False, mention_traffic=True)
    assert problem is not None and "길 상황" in problem.message
    told = "올림픽대로가 막히기 시작했네요. " + plain
    assert check_script(lines(told), topic="직장", target_chars=40, has_facts=False, mention_traffic=True) is None


def test_a_bridge_must_not_parrot_the_previous_last_line():
    last = "오늘 하루도 정말 수고 많았어요."
    text = f"{last} 이어서 오늘의 이야기 한 편 들려드릴게요. 팀장님께 사랑한다고 보냈습니다."
    problem = check_script(lines(text), topic="직장", target_chars=50, has_facts=False, echo=last)
    assert problem is not None and "따라 하지" in problem.message
    fresh = "회사 얘기가 나온 김에 하나 더 해 볼게요. 오늘의 이야기, 팀장님께 사랑한다고 보냈습니다."
    assert check_script(lines(fresh), topic="직장", target_chars=50, has_facts=False, echo=last) is None


def test_a_talk_must_not_retell_the_story_before_it():
    title = "의자 하나 사러 갔다가 면접 봤습니다"
    retold = "당근 거래하러 갔다가 면접까지 보고 오다니 정말 스펙터클한 저녁이었네요. 회사 다니다 보면 황당한 일이 많죠."
    problem = check_script(lines(retold), topic="직장", target_chars=50, has_facts=False, retold_story=title)
    assert problem is not None and "그 얘기 들으니까" in problem.message
    bridged = "그 얘기 들으니까 생각나는데요. 회사 다니다 보면 퇴근 직전에 꼭 일이 하나 더 생기죠."
    assert check_script(lines(bridged), topic="직장", target_chars=40, has_facts=False, retold_story=title) is None
    teamlead = "팀장님에게 사랑한다고 오타를 보내고도 웃으며 퇴근했다니 다행이에요."
    assert check_script(
        lines(teamlead), topic="직장", target_chars=30, has_facts=False, retold_story="팀장님께 사랑한다고 보냈습니다"
    )
