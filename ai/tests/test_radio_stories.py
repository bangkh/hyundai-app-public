import asyncio
from dataclasses import replace

import httpx
import pytest

from seatmate.radio.audio import AudioStore
from seatmate.radio.music import MusicLibrary
from seatmate.radio.producers import GeminiProducer, MockProducer, ScriptRequest, ieyo, mock_story_frame
from seatmate.radio.show import RadioService
from seatmate.radio.stories import OnAirStories, Story, choose, parse_story

from .test_radio_gemini import FakeTts, ScriptLlm

T0 = 1_793_782_800_000

# 온에어 GET /api/posts 응답의 항목(PostView) 모양 그대로
POST = {
    "id": "demo-001",
    "title": "알람과의 협상 · 퇴근 후",
    "body": "알람을 다섯 개 맞춰 놓고도 마지막 알람만 듣는다는 걸 발견했다. 결국 네 개를 다시 추가했다.",
    "tags": ["일상"],
    "source": "original-fiction",
    "source_url": None,
    "source_author_display": "Community Radio 가상 사연",
    "rights_status": "owned_sample",
    "rights_reference": "직접 생성한 개발용 가상 사연",
    "severity": {"profanity": 0, "sexual": 0, "violence": 0, "dark_humor": 0},
    "safety_status": "allow",
    "classification_confidence": 0.8,
    "score": 70.0,
    "score_parts": {},
    "softened": False,
    "duplicate_cluster_id": "story-00",
}


def post(**changes):
    return {**POST, **changes}


def story(id="s1", tags=("일상",), cluster=None, fiction=True, author=None, body="사연 본문이에요. 정말 있었던 일 같아요."):
    return Story(id, f"제목 {id}", body, tuple(tags), cluster, fiction, author)


def test_parse_story_from_onair_post():
    parsed = parse_story(POST)
    assert (parsed.id, parsed.cluster, parsed.fiction, parsed.author) == ("demo-001", "story-00", True, None)
    real = parse_story(post(source="community", rights_status="licensed", source_author_display="퇴근길 직장인"))
    assert real.fiction is False and real.author == "퇴근길 직장인"
    assert parse_story(post(safety_status="review")) is None
    assert parse_story(post(body="가" * 801)) is None
    assert parse_story(post(title=None)) is None
    # 온에어 필터 표시가 남은 사연은 읽지 않는다(본문을 고치지 않고 건너뛴다)
    assert parse_story(post(body="우산을 네 개 들고 걸었다. [순화], 그래도 웃고 넘겼다.")) is None
    assert parse_story(post(title="[순화] 퇴근길")) is None



@pytest.mark.parametrize(
    "changes",
    [
        {"safety_status": None},
        {"rights_status": "prohibited"},
        {"rights_status": "unknown"},
        {"source_deleted_at": "2026-11-13T12:00:00Z"},
    ],
)
def test_parse_story_fails_closed_if_rights_or_moderation_are_not_approved(changes):
    assert parse_story(post(**changes)) is None


@pytest.mark.parametrize("payload", [None, [], {"items": None}, {"items": {}}, {"items": "not a list"}])
async def test_onair_client_handles_malformed_successful_responses(payload):
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda request: httpx.Response(200, json=payload))
    ) as http:
        source = OnAirStories("http://127.0.0.1:8001", http=http)
        assert await source.pick(("일상",), set(), set()) is None


async def test_onair_client_handles_non_json_success_response():
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda request: httpx.Response(200, text="{broken"))
    ) as http:
        source = OnAirStories("http://127.0.0.1:8001", http=http)
        assert await source.pick(("일상",), set(), set()) is None


@pytest.mark.parametrize(
    ("kind", "fiction", "notice"),
    [
        ("fiction", True, "창작 사연이에요."),
        ("adaptation", True, "커뮤니티 소재를 바탕으로 각색한 이야기예요."),
        ("anecdote", False, "사용자가 제공한 경험담을 각색했어요."),
        ("trivia", False, "사용자가 제공한 글에서 질문을 가져온 잡학 이야기예요."),
    ],
)
def test_licensed_onair_content_is_introduced_by_kind(kind, fiction, notice):
    parsed = parse_story(
        post(
            content_kind=kind, source="uploaded-scriptbook", rights_status="licensed", source_author_display="사용자 제공 대본집"
        )
    )
    assert parsed.content_kind == kind and parsed.fiction is fiction
    intro, _ = mock_story_frame(parsed)
    assert notice not in intro and intro.startswith("오늘의 이야기 한 편 들려드릴게요.")  # 분류 안내는 소리로 하지 않는다
    assert "보내 주신" not in intro  # 작성자 표기는 출처라 청취자가 보낸 것처럼 말하지 않는다
    assert parsed.body == POST["body"]


def test_choose_prefers_topic_tags_and_skips_used():
    stories = [story("a", ("게임",)), story("b", ("연애",), cluster="c1"), story("c", ("연애",))]
    assert choose(stories, ("연애",), set(), set()).id == "b"
    assert choose(stories, ("연애",), {"b"}, set()).id == "c"
    assert choose(stories, ("연애",), set(), {"c1"}).id == "c"
    assert choose(stories, ("미스터리",), set(), set()).id == "a"  # 맞는 분야가 없으면 온에어 순위대로
    assert choose(stories, ("연애",), {"a", "b", "c"}, set()) is None


def test_choose_skips_stories_with_avoided_tags():
    stories = [story("a", ("연애",)), story("b", ("연애", "직장")), story("c", ("직장",))]
    assert choose(stories, ("직장",), set(), set(), frozenset({"연애"})).id == "c"
    assert choose(stories, ("미스터리",), set(), set(), frozenset({"연애"})).id == "c"  # 순위대로 고를 때도 건너뛴다
    assert choose(stories[:2], ("직장",), set(), set(), frozenset({"연애"})) is None  # 그러면 이야기를 지어낸다


async def test_onair_client_reads_posts_and_survives_failures():
    seen = []

    def handler(request: httpx.Request):
        seen.append(request.url)
        return httpx.Response(
            200, json={"items": [post(id="x", tags=["연애"]), {"broken": True}], "total": 2, "sample_total": 120}
        )

    client = OnAirStories("http://127.0.0.1:8001/", http=httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    picked = await client.pick(("연애",), set(), set())
    assert picked.id == "x"
    assert str(seen[0]) == "http://127.0.0.1:8001/api/posts?offset=0&limit=50"

    def down(request):
        raise httpx.ConnectError("꺼져 있음")

    assert (
        await OnAirStories("http://127.0.0.1:8001", http=httpx.AsyncClient(transport=httpx.MockTransport(down))).pick(
            "love", set(), set()
        )
        is None
    )
    forbidden = OnAirStories(
        "http://127.0.0.1:8001", http=httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(403)))
    )
    assert await forbidden.pick(("연애",), set(), set()) is None


class FakeStories:
    def __init__(self, stories):
        self.stories = stories
        self.calls = 0

    async def pick(self, topics, used_ids, used_clusters, avoid=frozenset()):
        self.calls += 1
        self.avoided = avoid
        return choose(self.stories, topics, used_ids, used_clusters, avoid)


async def settle(show):
    for _ in range(200):
        if show.task is None or show.task.done():
            return
        await asyncio.sleep(0.005)


async def fetch_all(radio, show):
    segments, after = [], None
    for _ in range(100):
        await settle(show)
        # 받은 조각은 바로 다 들었다고 재생 위치를 알려 준다(멘트는 앞에 쌓인 소리가 적어질 때 만든다)
        played = sum(segment.duration_sec for segment in show.produced[: show.cursor + 1])
        result = radio.segments(show, after, played)
        segments += result.segments
        if result.done:
            return segments
        if result.segments:
            after = result.segments[-1].id
    raise AssertionError("방송이 끝나지 않음")


@pytest.fixture
def make_radio(tmp_path):
    services = []

    def make(stories):
        store = AudioStore(tmp_path)
        service = RadioService(
            MockProducer(time_scale=0.02), store, MusicLibrary.placeholder(store, seconds=0.2), now=lambda: T0, stories=stories
        )
        services.append(service)
        return service

    yield make
    for service in services:
        service.end_all()


async def test_show_reads_onair_stories_without_repeating(make_radio):
    source = FakeStories([story("a", ("연애",)), story("b", ("연애",), body="두 번째 사연이에요. 이것도 재밌어요.")])
    radio = make_radio(source)
    show = radio.start("trip-1", ("연애",), "warm_counsel", {"remainingMin": 40})
    segments = await fetch_all(radio, show)
    stories = [s.payload() for s in segments if s.kind == "story"]
    assert len(stories) >= 2
    assert stories[0]["story"] == {"id": "a", "title": "제목 a", "fiction": True}
    assert f"오늘의 이야기 한 편 들려드릴게요. 제목은 {ieyo('제목 a')}." in stories[0]["text"]
    assert "사연 본문이에요." in stories[0]["text"]
    assert stories[1]["story"]["id"] == "b"
    assert all(s["story"] is None for s in stories[2:])  # 사연이 떨어지면 이야기를 지어낸다


async def test_with_a_passenger_private_stories_are_skipped(make_radio):
    source = FakeStories([story("love", ("연애",)), story("work", ("직장",))])
    radio = make_radio(source)
    show = radio.start("trip-1", ("연애", "직장"), "warm_counsel", {"occupants": 2, "remainingMin": 40})
    segments = await fetch_all(radio, show)
    picked = [s.payload()["story"] for s in segments if s.kind == "story"]
    assert picked[0]["id"] == "work"
    assert all(p is None or p["id"] != "love" for p in picked)
    assert source.avoided == frozenset({"연애"})


async def test_without_story_source_the_story_is_generated(make_radio):
    radio = make_radio(None)
    show = radio.start("trip-1", ("연애",), "warm_counsel", {"remainingMin": 10})
    segments = await fetch_all(radio, show)
    story_segment = next(s for s in segments if s.kind == "story")
    assert story_segment.payload()["story"] is None and "오늘의 이야기" in story_segment.payload()["text"]


# ---------- 실제 모드: 소개·반응만 LLM, 본문은 그대로 ----------


def story_request(dj="warm_counsel", fiction=True, author=None):
    return ScriptRequest(
        kind="story",
        target_sec=80,
        topic="연애",
        dj=dj,
        now_ms=T0,
        story=story(fiction=fiction, author=author),
        next_track_title="창밖의 비",
    )


FRAME = {
    "intro": "오늘의 이야기 한 편 들려드릴게요. 제목은 제목 s1이에요.",
    "reaction": "듣다 보니 웃음이 나네요. 누구나 그런 날이 있죠. 다음 곡은 창밖의 비예요.",
}


async def test_story_corner_keeps_body_verbatim_and_uses_one_call():
    llm, tts = ScriptLlm([FRAME]), FakeTts()
    spoken = await GeminiProducer(lambda: llm, tts).speak(story_request())
    assert [line.text for line in spoken] == [f"{FRAME['intro']} 사연 본문이에요. 정말 있었던 일 같아요. {FRAME['reaction']}"]
    assert len(tts.calls) == 1
    data = llm.requests[0].data
    assert data["story"]["body"] == "사연 본문이에요. 정말 있었던 일 같아요." and data["story"]["fiction"] is True
    assert data["targetChars"] == 100  # 소개와 반응은 짧게 요청하고 분량보다 자연스러움을 우선한다


@pytest.mark.parametrize("dj", ["warm_counsel", "cheerful_duo"])
async def test_story_planning_angle_is_not_spoken_and_uses_one_request(dj):
    angle = "비공개 제작 메모: 낯선 건물에 들어갈 때의 습관"
    reaction = (
        "저는 낯선 건물에 가면 괜히 자세부터 바르게 돼요."
        if dj == "warm_counsel"
        else [
            {"speaker": "A", "text": "난 낯선 건물만 가면 자세가 바르더라."},
            {"speaker": "B", "text": "문 앞에서부터 면접 자세야?"},
        ]
    )
    llm, tts = ScriptLlm([{"angle": angle, "intro": "오늘의 이야기 한 편 들려드릴게요.", "reaction": reaction}]), FakeTts()
    spoken = await GeminiProducer(lambda: llm, tts).speak(replace(story_request(dj=dj), next_track_title=None))
    assert len(llm.requests) == 1
    schema = llm.requests[0].response_schema
    assert list(schema["properties"])[0] == "angle" and "angle" in schema["required"]
    assert all(angle not in line.text for line in spoken)
    assert all(angle not in text for text, *_ in tts.calls)
    assert all(angle not in text for turns, *_ in tts.dialogues for _, text in turns)


@pytest.mark.parametrize("dj", ["warm_counsel", "cheerful_duo"])
async def test_completed_story_is_read_once_and_dj_reacts_briefly(dj):
    # 본문에 마무리까지 있어도 DJ의 감상 자체를 없애지 않는다.
    body = "중고 의자를 사러 갔다가 회사 면접을 보고 왔어요. 의자는 잘못이 없어요."
    source = story(body=body)
    reaction = (
        "저는 회사 건물에 들어가면 괜히 자세가 바르게 돼요."
        if dj == "warm_counsel"
        else [
            {"speaker": "B", "text": "너 회사 건물만 가면 자세가 바르더라?"},
            {"speaker": "A", "text": "나도 모르게 인사부터 해."},
        ]
    )
    llm, tts = ScriptLlm([{"intro": "오늘의 이야기예요. 제목은 제목 s1이에요.", "reaction": reaction}]), FakeTts()
    spoken = await GeminiProducer(lambda: llm, tts).speak(
        replace(story_request(dj=dj), target_sec=120, story=source, next_track_title=None)
    )
    text = " ".join(line.text for line in spoken)
    assert text.count(body) == 1
    assert "자세" in text  # 이어지는 감상·대화는 남는다
    assert llm.requests[0].data["story"]["body"] == body
    assert llm.requests[0].data["targetChars"] == 100
    if dj == "cheerful_duo":
        assert llm.requests[0].data["turnsTarget"] == 3
        assert {speaker for speaker, _ in spoken[0].turns} == {"A", "B"}


@pytest.mark.parametrize("kind", ["fiction", "adaptation", "anecdote", "trivia"])
async def test_generated_intro_preserves_onair_disclosure_and_body(kind):
    parsed = parse_story(post(content_kind=kind, source="user-submitted", rights_status="licensed"))
    request = replace(story_request(), story=parsed)
    llm, tts = ScriptLlm([FRAME]), FakeTts()
    spoken = await GeminiProducer(lambda: llm, tts).speak(request)
    text = " ".join(line.text for line in spoken)
    assert parsed.disclosure not in text  # 분류 안내는 소리로 하지 않는다(앱 화면에 contentKind로)
    assert text.count(parsed.body) == 1
    assert len(tts.calls) == 1
    assert llm.requests[0].data["story"]["contentKind"] == kind
    assert "disclosure" not in llm.requests[0].data["story"]


async def test_show_returns_onair_content_kind_in_story_metadata(make_radio):
    parsed = parse_story(post(content_kind="adaptation", source="uploaded-scriptbook", rights_status="licensed"))
    radio = make_radio(FakeStories([parsed]))
    show = radio.start("trip-1", ("일상",), "warm_counsel", {"remainingMin": 10})
    segments = await fetch_all(radio, show)
    payload = next(s.payload() for s in segments if s.story is not None)
    assert payload["story"] == {"id": POST["id"], "title": POST["title"], "fiction": True, "contentKind": "adaptation"}
    assert parsed.disclosure not in payload["text"]


@pytest.mark.parametrize("kind", ["anecdote", "trivia"])
async def test_onair_source_label_is_not_claimed_as_a_direct_listener_submission(kind):
    parsed = parse_story(post(content_kind=kind, source="user-submitted", rights_status="licensed"))
    claimed = {**FRAME, "intro": "청취자님이 보내 주신 사연이에요. 제목은 알람과의 협상이에요."}
    llm = ScriptLlm([claimed, FRAME])
    spoken = await GeminiProducer(lambda: llm, FakeTts()).speak(replace(story_request(), story=parsed))
    assert all("보내 주신" not in line.text for line in spoken)
    assert "직접 보낸 청취자" in llm.requests[1].data["problem"]


async def test_duo_reacts_to_the_story_as_a_dialogue():
    banter = [{"speaker": "B", "text": "아니 센서등이 환영을 해요?"}, {"speaker": "A", "text": "그러니까. 다음 곡은 창밖의 비."}]
    llm, tts = ScriptLlm([{"intro": FRAME["intro"], "reaction": banter}]), FakeTts()
    spoken = await GeminiProducer(lambda: llm, tts).speak(story_request(dj="cheerful_duo"))
    schema = llm.requests[0].response_schema["properties"]["reaction"]
    assert schema["type"] == "array"  # 2인 토크면 반응을 대화로 받는다
    turns = tts.dialogues[0][0]
    assert [speaker for speaker, _ in turns] == ["A", "B", "A"]  # 소개와 본문은 A, 그 뒤 둘이 주고받는다
    assert spoken[0].turns[-1] == ("A", "그러니까. 다음 곡은 창밖의 비.")


async def test_solo_dj_story_reaction_stays_a_sentence():
    llm = ScriptLlm([FRAME])
    await GeminiProducer(lambda: llm, FakeTts()).speak(story_request())
    assert llm.requests[0].response_schema["properties"]["reaction"]["type"] == "string"


async def test_fiction_must_not_claim_a_real_sender():
    claimed = {**FRAME, "intro": "청취자님이 보내 주신 사연이에요. 제목은 제목 s1이에요."}
    llm = ScriptLlm([claimed, FRAME])
    spoken = await GeminiProducer(lambda: llm, FakeTts()).speak(story_request())
    assert spoken[0].text.startswith("오늘의 이야기")
    assert "누가 보냈다고 하지 말고" in llm.requests[1].data["problem"]


async def test_story_frame_falls_back_to_fixed_lines():
    llm = ScriptLlm(["FAIL", "FAIL", "FAIL"])
    spoken = await GeminiProducer(lambda: llm, FakeTts()).speak(story_request(fiction=False, author="퇴근길 직장인"))
    assert spoken[0].text.startswith("퇴근길 직장인님이 보내 주신 사연이에요.")
    assert spoken[0].text.endswith("다음 곡은 창밖의 비예요.")  # 받침 없는 말 뒤에는 "예요"


def test_ieyo_follows_the_last_syllable():
    assert ieyo("창밖의 비") == "창밖의 비예요"
    assert ieyo("잔잔한 퇴근길") == "잔잔한 퇴근길이에요"
    assert ieyo("주식") == "주식이에요" and ieyo("사회·생활") == "사회·생활이에요" and ieyo("IT") == "IT이에요"


def test_spoken_title_drops_the_onair_sample_suffix():
    story = Story("demo-022", "퇴근 인사의 타이밍 · 주말 아침", "본문", ("직장",), None, True, None)
    assert story.spoken_title == "퇴근 인사의 타이밍"
    assert Story("x", "우산", "본문", (), None, True, None).spoken_title == "우산"


async def test_body_copied_into_the_intro_is_removed_without_a_rewrite():
    body = "사연 본문이에요. 정말 있었던 일 같아요."
    spoiler = {"intro": f"오늘의 이야기 한 편 들려드릴게요. 제목은 제목 s1이에요. {body}", "reaction": FRAME["reaction"]}
    llm, tts = ScriptLlm([spoiler]), FakeTts()
    spoken = await GeminiProducer(lambda: llm, tts).speak(story_request())
    text = " ".join(line.text for line in spoken)
    assert all("본문" not in (r.data["problem"] or "") for r in llm.requests)  # 다시 쓰게 하지 않고 옮겨 적은 문장만 지운다
    assert text.count(body) == 1  # 본문은 한 번만 읽는다
    assert text.startswith("오늘의 이야기 한 편 들려드릴게요. 제목은 제목 s1이에요. 사연 본문이에요.")


async def test_body_sentences_copied_into_the_reaction_are_removed():
    body = "사연 본문이에요. 정말 있었던 일 같아요."
    copied = {"intro": FRAME["intro"], "reaction": f"{body} 듣다 보니 웃음이 나네요. 다음 곡은 창밖의 비예요."}
    spoken = await GeminiProducer(lambda: ScriptLlm([copied]), FakeTts()).speak(story_request())
    text = " ".join(line.text for line in spoken)
    assert text.count("정말 있었던 일 같아요.") == 1
    assert text.endswith("듣다 보니 웃음이 나네요. 다음 곡은 창밖의 비예요.")


async def test_duo_reaction_lines_that_only_copy_the_body_are_dropped():
    body = "사연 본문이에요. 정말 있었던 일 같아요."
    banter = [
        {"speaker": "B", "text": body},
        {"speaker": "A", "text": "아니 그게 진짜야? 다음 곡은 창밖의 비."},
    ]
    llm, tts = ScriptLlm([{"intro": FRAME["intro"], "reaction": banter}]), FakeTts()
    spoken = await GeminiProducer(lambda: llm, tts).speak(story_request(dj="cheerful_duo"))
    assert " ".join(line.text for line in spoken).count("정말 있었던 일 같아요.") == 1
    assert spoken[-1].text.endswith("아니 그게 진짜야? 다음 곡은 창밖의 비.")  # B 차례가 빠져 A 혼자 남으면 한 목소리로 합성


async def test_a_story_right_after_a_jam_is_rewritten_until_it_mentions_the_jam():
    plain = {"angle": "짧은 감상", "intro": FRAME["intro"], "reaction": FRAME["reaction"]}
    told = {**plain, "intro": "올림픽대로가 막히기 시작했네요. " + FRAME["intro"]}
    llm = ScriptLlm([plain, told])
    request = story_request()
    jam = {"route": {"delayMin": 8, "jams": [{"roadName": "올림픽대로", "level": "HEAVY"}]}}
    request = ScriptRequest(**{**request.__dict__, "vehicle": jam, "hints": ("situation_changed",)})
    spoken = await GeminiProducer(lambda: llm, FakeTts()).speak(request)
    assert "길 상황" in llm.requests[1].data["problem"]
    assert spoken[0].text.startswith("올림픽대로가 막히기 시작했네요.")


async def test_the_previous_corner_reaches_the_script_model():
    previous = {"kind": "story", "lastLine": "의자는 잘못이 없어요.", "storyTitle": "의자 하나"}
    llm = ScriptLlm([{"lines": [{"speaker": "A", "text": "의자 얘기 들으니 저도 생각나는 게 있어요. " * 3}]}])
    await GeminiProducer(lambda: llm, FakeTts()).speak(replace(story_request(), kind="talk", story=None, previous=previous))
    assert llm.requests[0].data["previous"] == previous
    assert "previous는 바로 앞 코너다" in llm.requests[0].system


async def test_a_story_breathes_around_its_body():
    """소개·본문·반응을 한 번에 합성하더라도 사이사이 짧게 쉰다. 화면 글자에는 멈춤 표시가 없다."""
    llm, tts = ScriptLlm([FRAME]), FakeTts()
    spoken = await GeminiProducer(lambda: llm, tts).speak(story_request())
    voiced = tts.calls[0][0]
    assert voiced.count("<short pause>") == 2 and voiced.index("<short pause>") < voiced.index("사연 본문이에요.")
    assert "<" not in " ".join(line.text for line in spoken)


async def test_a_story_after_a_song_gets_room_to_settle_in():
    after_song = replace(story_request(), previous={"kind": "song", "song": "Wetlands", "artist": "홀리즈나"})
    plain, settled = ScriptLlm([FRAME]), ScriptLlm([FRAME])
    await GeminiProducer(lambda: plain, FakeTts()).speak(story_request())
    await GeminiProducer(lambda: settled, FakeTts()).speak(after_song)
    assert settled.requests[0].data["targetChars"] == plain.requests[0].data["targetChars"] + 60
