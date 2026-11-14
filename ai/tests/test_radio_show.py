import asyncio

import pytest

from seatmate.radio.audio import AudioStore
from seatmate.radio.music import MusicLibrary
from seatmate.radio.producers import MockProducer, ieyo
from seatmate.radio.show import RadioService, UnknownSegment

T0 = 1_793_782_800_000  # 2026-11-04 18:00 KST


@pytest.fixture
def radio(tmp_path):
    store = AudioStore(tmp_path)
    service = RadioService(MockProducer(time_scale=0.05), store, MusicLibrary.placeholder(store, seconds=0.5), now=lambda: T0)
    yield service
    service.end_all()


async def settle(show):
    for _ in range(200):
        if show.task is None or show.task.done():
            return
        await asyncio.sleep(0.005)
    raise AssertionError("조각 만들기가 끝나지 않음")


def caught_up(show):
    """받은 조각을 다 들은 앱의 재생 위치(앱이 positionSec으로 알려 준다)."""
    return sum(segment.duration_sec for segment in show.produced[: show.cursor + 1])


async def play_all(radio, show):
    """앱처럼 끝날 때까지 조각을 가져온다. 받은 조각은 바로 다 들었다고 재생 위치를 알려 준다."""
    seen, after = [], None
    for _ in range(100):
        await settle(show)
        result = radio.segments(show, after, caught_up(show))
        seen += result.segments
        if result.done:
            return seen
        if result.segments:
            after = result.segments[-1].id
    raise AssertionError("방송이 끝나지 않음")


async def play_all_until(radio, show, enough):
    seen, after = list(show.produced[: show.cursor + 1]), (show.produced[show.cursor].id if show.cursor >= 0 else None)
    for _ in range(100):
        await settle(show)
        result = radio.segments(show, after, caught_up(show))
        seen += result.segments
        if enough(seen) or result.done:
            return seen
        if result.segments:
            after = result.segments[-1].id
    raise AssertionError("원하는 조각이 나오지 않음")


async def test_start_prepares_two_segments_ahead(radio):
    show = radio.start("trip-1", ("직장",), "warm_counsel", {"destination": "집", "remainingMin": 20})
    await settle(show)
    assert [s.kind for s in show.produced] == ["song", "opening"]
    assert show.produced[0].payload()["reason"] == "signal"
    opening = show.produced[1].payload()
    assert opening["text"].startswith("안녕하세요, 다정한 상담 DJ입니다.")
    assert "집까지 20분" in opening["text"]
    assert all(radio.store.path(s["audioUrl"].rsplit("/", 1)[1]) for s in opening["sentences"])
    assert opening["bgm"]["audioUrl"].startswith("/radio/audio/track-")
    # 앱이 가져가면 그만큼 더 만든다. 오프닝 끝에서 소개한 곡이 바로 다음 노래로 나간다.
    radio.segments(show, None)
    await settle(show)
    assert [s.kind for s in show.produced][:4] == ["song", "opening", "song", "story"]
    song = show.produced[2].payload()["song"]
    assert opening["text"].endswith(f"다음 곡은 {ieyo(song['title'])}.")


async def test_whole_short_show_runs_to_closing(radio):
    show = radio.start("trip-1", ("연애",), "cheerful_duo", {"destination": "회사", "remainingMin": 3})
    segments = await play_all(radio, show)
    assert [s.kind for s in segments] == ["song", "opening", "talk", "closing"]
    assert "곧 회사에 도착이에요" in segments[-1].payload()["text"]


async def test_waiting_and_unknown_cursor(radio):
    show = radio.start("trip-1", ("게임",), "warm_counsel", None)
    first = radio.segments(show, None)
    assert first.segments == [] and first.done is False and first.retry_after_sec == 2  # 아직 만드는 중
    with pytest.raises(UnknownSegment):
        radio.segments(show, "seg-9999")


async def test_rain_picks_rain_music_and_mentions_it(radio):
    show = radio.start("trip-1", ("일상",), "warm_counsel", {"wiperOn": True, "remainingMin": 20})
    await settle(show)
    assert show.produced[0].track.id == "signal-01"  # 방송은 짧은 시그널로 연다
    assert "비가 오네요" in show.produced[1].payload()["text"]
    radio.segments(show, show.produced[1].id)
    await settle(show)
    assert "rain" in show.produced[2].track.tags  # 첫 곡부터 비 분위기


async def test_events_update_content_instead_of_adding_notices(radio):
    show = radio.start("trip-1", ("직장",), "warm_counsel", {"remainingMin": 30})
    await settle(show)
    pending_before = [s.kind for s in show.pending]

    # 비·동승자 같은 이벤트는 안내 코너를 넣지 않고 차량 상황만 바꾼다.
    assert radio.event(show, "RAIN_STARTED", {"remainingMin": 30, "wiperOn": True}).change == "updated"
    assert show.vehicle["wiperOn"] is True
    assert [s.kind for s in show.pending] == pending_before
    assert radio.event(show, "QUIET_REQUIRED", None).change == "ignored"  # 멘트를 멈출지는 앱이 정한다. 서버 편성은 그대로

    # 경로가 바뀌어도 편성을 다시 짜지 않는다. 도착 예상 시각만 바꾸고, 자리를 채울 때 길이를 맞춘다.
    assert radio.event(show, "ROUTE_STARTED", {"remainingMin": 8, "wiperOn": True}).change == "updated"
    assert [s.kind for s in show.pending] == pending_before
    assert show.arrival_sec == pytest.approx(radio._played_sec(show) + 8 * 60)

    assert radio.event(show, "ARRIVING_SOON", None).change == "closing"
    assert [s.kind for s in show.pending] == ["closing"]
    segments = await play_all(radio, show)
    assert segments[-1].kind == "closing"
    assert all(s.kind != "notice" for s in show.produced)
    assert radio.event(show, "TRAFFIC_AHEAD", {"remainingMin": 20}).change == "ignored"  # 클로징 뒤에는 바꾸지 않는다


async def test_long_drive_goes_into_the_next_talk_and_brightens_music(radio):
    show = radio.start("trip-1", ("연애",), "warm_counsel", {"remainingMin": 60})
    await settle(show)
    assert radio.event(show, "LONG_DRIVE", None).change == "updated"  # vehicle 없이 와도 오래 운전했다는 표시는 남긴다
    assert show.long_drive is True
    segments = await play_all_until(radio, show, lambda segs: any(s.kind in ("story", "talk") for s in segs[2:]))
    later_talk = next(s for s in segments[2:] if s.kind in ("story", "talk"))
    assert "쉬어 가도 좋아요" in later_talk.payload()["text"]
    assert "bright" in radio._wanted_tags(show)


async def test_passenger_changes_the_opening_mood(radio):
    show = radio.start("trip-1", ("연애",), "warm_counsel", {"occupants": 2, "remainingMin": 20})
    await settle(show)
    assert "함께 듣고 계시네요" in show.produced[1].payload()["text"]


def test_shared_topics_drop_private_ones_only_with_a_passenger():
    from seatmate.radio.catalog import shared_topics

    assert shared_topics(("연애", "직장"), {"occupants": 1}) == ("연애", "직장")
    assert shared_topics(("연애", "직장"), {"occupants": 2}) == ("직장",)
    assert shared_topics(("연애", "직장"), {"passengerSeated": True}) == ("직장",)
    assert shared_topics(("연애",), {"occupants": 2}) == ("연애",)  # 연애만 골랐으면 그대로(대본에서 가볍게)
    assert shared_topics(("연애",), None) == ("연애",)


def recording_service(tmp_path, seen):
    class Recording(MockProducer):
        async def speak(self, request):
            seen.append((request.kind, request.topic, request.topics))
            return await super().speak(request)

    store = AudioStore(tmp_path)
    return RadioService(Recording(time_scale=0), store, MusicLibrary.placeholder(store, seconds=0.2), now=lambda: T0)


async def test_passenger_keeps_corners_off_private_topics(tmp_path):
    seen = []
    service = recording_service(tmp_path, seen)
    show = service.start("trip-1", ("연애", "직장"), "warm_counsel", {"occupants": 2, "remainingMin": 40})
    await play_all(service, show)
    corners = [(kind, topic) for kind, topic, _ in seen if kind in ("story", "talk")]
    assert len(corners) >= 3 and all(topic == "직장" for _, topic in corners)
    assert seen[0][0] == "opening" and seen[0][2] == ("직장",)  # 오프닝에서도 연애를 오늘의 주제로 소개하지 않는다
    service.end_all()


async def test_passenger_boarding_mid_show_changes_the_next_corners(tmp_path):
    seen = []
    service = recording_service(tmp_path, seen)
    show = service.start("trip-1", ("연애", "직장"), "warm_counsel", {"occupants": 1, "remainingMin": 40})
    await settle(show)
    service.event(show, "PASSENGER_BOARDED", {"occupants": 2, "remainingMin": 38})
    before = len(seen)
    await play_all(service, show)
    later = [topic for kind, topic, _ in seen[before:] if kind in ("story", "talk")]
    assert later and "연애" not in later
    service.end_all()


async def test_scripts_get_the_remaining_time_at_air_time(tmp_path):
    """차량이 남은 시간을 다시 보내지 않아도, 뒤에 나가는 멘트일수록 남은 시간이 줄어든 값으로 대본에 넘긴다."""
    seen, recorded_vehicles = [], []

    class Recording(MockProducer):
        async def speak(self, request):
            seen.append((request.kind, (request.vehicle or {}).get("remainingMin")))
            recorded_vehicles.append(request.vehicle)
            return await super().speak(request)

    store = AudioStore(tmp_path)
    service = RadioService(Recording(time_scale=0), store, MusicLibrary.placeholder(store, seconds=0.2), now=lambda: T0)
    show = service.start("trip-1", ("직장",), "warm_counsel", {"remainingMin": 20, "remainingKm": 9.5, "destination": "집"})
    await play_all(service, show)
    minutes = [minute for _, minute in seen]
    assert seen[0] == ("opening", 20) and seen[-1][0] == "closing"
    assert "remainingKm" not in (recorded_vehicles[-1] or {})  # 다시 잰 남은 시간과 옛 남은 거리를 같이 넘기지 않는다
    assert minutes == sorted(minutes, reverse=True) and minutes[-1] < 20
    assert show.vehicle["remainingMin"] == 20  # 받은 차량 상황은 그대로 둔다
    service.end_all()


async def test_scripts_get_a_short_gist_of_earlier_corners(tmp_path):
    seen = []

    class Recording(MockProducer):
        async def speak(self, request):
            seen.append(request.recent_texts)
            return await super().speak(request)

    store = AudioStore(tmp_path)
    service = RadioService(Recording(time_scale=0), store, MusicLibrary.placeholder(store, seconds=0.2), now=lambda: T0)
    show = service.start("trip-1", ("직장",), "warm_counsel", {"remainingMin": 30})
    await play_all(service, show)
    last = seen[-1]
    assert 2 <= len(last) <= 6 and all(len(gist) <= 160 for gist in last)
    service.end_all()


def jit_service(tmp_path, seen, clock):
    """음성 길이는 0, 곡은 100초. 시계와 재생 위치를 테스트가 직접 움직인다."""

    class Recording(MockProducer):
        async def speak(self, request):
            seen.append((request.kind, request.hints, (request.vehicle or {}).get("route")))
            return await super().speak(request)

    store = AudioStore(tmp_path)
    library = MusicLibrary.placeholder(store, seconds=100, signal_seconds=2)
    return RadioService(Recording(time_scale=0), store, library, now=lambda: clock[0])


async def test_a_corner_is_written_just_before_it_airs(tmp_path):
    """자리는 미리 잡고 멘트는 나가기 직전에 만든다. 곡이 나가는 동안 온 정체 소식이 그 뒤 코너에 들어간다."""
    seen, clock = [], [T0]
    service = jit_service(tmp_path, seen, clock)
    show = service.start("trip-1", ("직장",), "warm_counsel", {"remainingMin": 30})
    await settle(show)
    taken = service.segments(show, None, 0).segments
    await settle(show)
    taken += service.segments(show, taken[-1].id, 0).segments
    await settle(show)
    assert [s.kind for s in taken] == ["song", "opening", "song"]  # 곡(100초)까지 채우고 기다린다
    assert show.pending[0].kind == "story" and len(show.produced) == 3
    song_end = sum(s.duration_sec for s in show.produced)

    # 곡이 나가는 동안 정체. 편성은 그대로 두고 상황만 바꾼다.
    before = [slot.kind for slot in show.pending]
    route = {"delayMin": 8, "jams": [{"roadName": "올림픽대로", "level": "HEAVY"}]}
    assert service.event(show, "TRAFFIC_AHEAD", {"remainingMin": 38, "route": route}).change == "updated"
    assert [slot.kind for slot in show.pending] == before

    service.segments(show, taken[-1].id, song_end - 95)  # 곡이 95초 남음: 아직 만들지 않는다
    await settle(show)
    assert len(show.produced) == 3
    service.segments(show, taken[-1].id, song_end - 85)  # 85초 남음(LEAD_SEC 90초 안): 지금 만든다
    await settle(show)
    assert show.produced[3].kind == "story"
    _, story_hints, story_route = next(entry for entry in seen if entry[0] == "story")
    assert "situation_changed" in story_hints and story_route["delayMin"] == 8
    service.end_all()


async def test_without_a_position_the_server_counts_time_since_the_start(tmp_path):
    seen, clock = [], [T0]
    service = jit_service(tmp_path, seen, clock)
    show = service.start("trip-1", ("직장",), "warm_counsel", {"remainingMin": 30})
    await settle(show)
    taken = service.segments(show, None).segments
    await settle(show)
    taken += service.segments(show, taken[-1].id).segments
    await settle(show)
    assert [s.kind for s in show.produced] == ["song", "opening", "song"]
    clock[0] += 5_000  # 5초 흐름: 곡이 끝나기 97초 전이라 아직
    service.segments(show, taken[-1].id)
    await settle(show)
    assert len(show.produced) == 3
    clock[0] += 10_000  # 15초 흐름: 곡이 끝나기 87초 전
    service.segments(show, taken[-1].id)
    await settle(show)
    assert show.produced[3].kind == "story"
    service.end_all()


async def test_a_shorter_drive_skips_to_the_closing_without_replanning(tmp_path):
    seen, clock = [], [T0]
    service = jit_service(tmp_path, seen, clock)
    show = service.start("trip-1", ("직장",), "warm_counsel", {"remainingMin": 30})
    await settle(show)
    taken = service.segments(show, None, 0).segments
    await settle(show)
    taken += service.segments(show, taken[-1].id, 0).segments
    await settle(show)
    assert service.event(show, "ROUTE_STARTED", {"remainingMin": 2}).change == "updated"
    assert any(slot.kind == "story" for slot in show.pending)  # 아직 그대로다(자리를 채울 때 맞춘다)
    service.segments(show, taken[-1].id, sum(s.duration_sec for s in show.produced))
    await settle(show)
    assert show.produced[-1].kind == "closing"  # 사연·토크 자리는 건너뛰고 바로 클로징
    service.end_all()


async def test_each_corner_gets_the_corner_right_before_it(tmp_path):
    """코너가 따로 놀지 않게 대본 모델에 바로 앞 코너를 넘긴다(곡이면 곡 받는 말, 사연이면 그 장면에서 이어 감)."""
    seen = []

    class Recording(MockProducer):
        async def speak(self, request):
            seen.append((request.kind, request.topic, request.previous))
            return await super().speak(request)

    store = AudioStore(tmp_path)
    service = RadioService(Recording(time_scale=0), store, MusicLibrary.placeholder(store, seconds=0.2), now=lambda: T0)
    show = service.start("trip-1", ("자동차", "연애"), "warm_counsel", {"remainingMin": 30})
    await play_all(service, show)
    kinds = [kind for kind, _, _ in seen]
    assert seen[0][2] is None  # 오프닝은 시그널 뒤라 이어 받지 않는다
    after_song = seen[kinds.index("story")]
    assert after_song[2]["kind"] == "song" and after_song[2]["song"]  # 곡 뒤 첫 사연은 곡을 받는다
    story_at = kinds.index("story")
    story_topic, talk = seen[story_at][1], seen[story_at + 1]
    assert talk[0] == "talk" and talk[2]["kind"] == "story" and talk[2]["lastLine"]
    assert talk[1] == story_topic  # 사연 바로 뒤 토크는 같은 주제
    service.end_all()


async def test_end_removes_show_and_its_voice_files(radio):
    show = radio.start("trip-1", ("직장",), "warm_counsel", None)
    await settle(show)
    files = list(show.files)
    assert files and all(radio.store.path(f) for f in files)
    assert radio.end("trip-1") is True
    assert radio.get("trip-1") is None
    assert not any(radio.store.path(f) for f in files)
    assert radio.store.path(show.produced[0].track.file) is not None  # 곡 파일은 남는다
    assert radio.end("trip-1") is False


async def test_restart_with_same_trip_replaces_show(radio):
    first = radio.start("trip-1", ("직장",), "warm_counsel", None)
    second = radio.start("trip-1", ("연애",), "cheerful_duo", None)
    assert radio.get("trip-1") is second and first is not second


def test_music_pick_prefers_earlier_tags_and_skips_played(tmp_path):
    library = MusicLibrary.placeholder(AudioStore(tmp_path), seconds=0.2)
    assert "rain" in library.pick(("rain", "evening"), set()).tags
    first = library.pick(("rain",), set())
    second = library.pick(("rain",), {first.id})
    assert second.id != first.id and "rain" in second.tags
    assert library.pick(("rain",), {t.id for t in library.tracks}) in library.tracks  # 다 틀었으면 다시 처음부터


async def test_segment_without_voice_sends_text_for_on_device_tts(tmp_path):
    from seatmate.radio.producers import SpokenLine

    class TextOnly:
        async def speak(self, request):
            return [SpokenLine("음성 없이 글자만 가요.", None)]

    store = AudioStore(tmp_path)
    service = RadioService(TextOnly(), store, MusicLibrary.placeholder(store, seconds=0.2), now=lambda: T0)
    show = service.start("trip-1", ("연애",), "warm_counsel", None)
    await settle(show)
    opening = show.produced[1].payload()
    assert opening["sentences"] == [{"text": "음성 없이 글자만 가요.", "audioUrl": None, "durationSec": 2.17}]  # 13자 ÷ 초당 6자
    service.end_all()


async def test_opening_names_all_topics_and_a_talk_follows_its_story(radio):
    show = radio.start("trip-1", ("자동차", "연애", "IT"), "warm_counsel", {"remainingMin": 40})
    await settle(show)
    assert "오늘은 자동차, 연애, IT 이야기를 준비했어요." in show.produced[1].payload()["text"]
    radio.segments(show, None)
    for _ in range(6):
        await settle(show)
        result = radio.segments(show, show.produced[-1].id)
        if result.done:
            break
    corners = [s for s in show.produced if s.kind in ("story", "talk")]
    assert len(corners) >= 4
    texts = [c.payload()["text"] for c in corners[:4]]
    # 사연은 주제를 돌아가며 쓰고, 사연 바로 뒤 토크는 그 사연의 주제로 이어 간다(주제는 다음 사연에서 바꾼다).
    assert "중고차" in texts[0]  # 사연 1: 자동차
    assert "나만의 작은 방" in texts[1]  # 토크 1: 자동차(앞 사연에서 이어 감)
    assert "다툰 커플" in texts[2]  # 사연 2: 연애
    assert "작은 표현" in texts[3]  # 토크 2: 연애


async def test_two_topics_alternate_within_stories_and_within_talks(radio):
    show = radio.start("trip-1", ("직장", "연애"), "warm_counsel", {"remainingMin": 40})
    radio.segments(show, None)
    for _ in range(12):
        await settle(show)
        if radio.segments(show, show.produced[-1].id).done:
            break
    stories = [s for s in show.produced if s.kind == "story"]
    talks = [s for s in show.produced if s.kind == "talk"]
    assert len(stories) >= 2 and len(talks) >= 2
    assert stories[0].payload()["text"] != stories[1].payload()["text"]
    assert talks[0].payload()["text"] != talks[1].payload()["text"]


async def test_replan_counts_the_segment_being_made(tmp_path):
    """정체 알림이 멘트를 만드는 도중에 오면, 다시 짠 편성은 그 멘트 뒤에 곡부터 잇는다."""
    gate = asyncio.Event()

    class Slow(MockProducer):
        async def speak(self, request):
            if request.kind == "talk":
                await gate.wait()
            return await super().speak(request)

    store = AudioStore(tmp_path)
    service = RadioService(Slow(time_scale=0), store, MusicLibrary.placeholder(store, seconds=0.2), now=lambda: T0)
    show = service.start("trip-1", ("직장",), "warm_counsel", {"remainingMin": 30}, mix="balanced")
    service.segments(show, None)
    for _ in range(10):
        await asyncio.sleep(0.01)
        if show.making is not None and show.making.kind == "talk":
            break
        if show.produced:
            service.segments(show, show.produced[-1].id)
    assert show.making is not None and show.making.kind == "talk"
    service.event(show, "TRAFFIC_AHEAD", {"remainingMin": 30, "route": {"delayMin": 8}})
    assert show.pending[0].kind == "song"
    assert show.situation_changed
    gate.set()
    service.end_all()


def test_topic_list_particles():
    from seatmate.radio.producers import topic_list

    assert topic_list(["일상"]) == "일상"
    assert topic_list(["일상", "연애"]) == "일상과 연애"
    assert topic_list(["자동차", "연애"]) == "자동차와 연애"
    assert topic_list(["게임", "IT", "반려동물"]) == "게임, IT, 반려동물"


async def test_changed_road_goes_into_the_next_talk_only_once(tmp_path):
    seen = []

    class Recording(MockProducer):
        async def speak(self, request):
            seen.append((request.kind, request.hints))
            return await super().speak(request)

    store = AudioStore(tmp_path)
    service = RadioService(Recording(time_scale=0), store, MusicLibrary.placeholder(store, seconds=0.2), now=lambda: T0)
    show = service.start("trip-1", ("직장",), "warm_counsel", {"remainingMin": 30})
    await settle(show)
    service.event(show, "TRAFFIC_AHEAD", {"remainingMin": 30, "route": {"delayMin": 8}})
    for _ in range(4):
        service.segments(show, show.produced[-1].id)
        await settle(show)
    flagged = [kind for kind, hints in seen if "situation_changed" in hints]
    assert len(flagged) == 1 and flagged[0] != "opening"
    service.end_all()


async def test_short_segments_get_more_corners_before_arrival(radio):
    """멘트가 편성보다 짧게 나와도 도착 90초 전쯤까지 채운 뒤 클로징한다."""
    from seatmate.radio.planner import plan_show
    from seatmate.radio.show import _length

    show = radio.start("trip-1", ("일상",), "warm_counsel", {"remainingMin": 15})
    await play_all(radio, show)
    planned_songs = sum(1 for slot in plan_show(15) if slot.kind == "song")
    assert sum(1 for s in show.produced if s.kind == "song") > planned_songs  # Mock 멘트는 1초 남짓이라 곡이 더 들어간다
    closing_at = sum(_length(s) for s in show.produced[:-1])
    assert 15 * 60 - 90 - 180 <= closing_at <= 15 * 60  # 도착 직전(늦어도 도착 전)에 클로징이 시작된다


async def test_arriving_soon_closes_without_stretching(radio):
    show = radio.start("trip-1", ("일상",), "warm_counsel", {"remainingMin": 30})
    await settle(show)
    radio.event(show, "ARRIVING_SOON", {"remainingMin": 5})
    await play_all(radio, show)
    assert show.produced[-1].kind == "closing" and len(show.produced) <= 4


async def test_vehicle_updates_move_the_expected_arrival(radio):
    show = radio.start("trip-1", ("일상",), "warm_counsel", {"remainingMin": 20})
    assert show.arrival_sec == 1200
    radio.event(show, "TRAFFIC_AHEAD", {"remainingMin": 28, "route": {"delayMin": 8}})
    assert show.arrival_sec == 28 * 60  # 아직 재생한 조각이 없으니 지금부터 28분


async def test_arriving_soon_while_the_closing_is_being_made_does_not_add_another(tmp_path):
    gate = asyncio.Event()

    class SlowClosing(MockProducer):
        async def speak(self, request):
            if request.kind == "closing":
                await gate.wait()
            return await super().speak(request)

    store = AudioStore(tmp_path)
    service = RadioService(SlowClosing(time_scale=0), store, MusicLibrary.placeholder(store, seconds=0.2), now=lambda: T0)
    show = service.start("trip-1", ("일상",), "warm_counsel", {"remainingMin": 3})
    for _ in range(50):
        service.segments(show, show.produced[-1].id if show.produced else None)
        await asyncio.sleep(0.01)
        if show.making is not None and show.making.kind == "closing":
            break
    assert show.closing_made
    assert service.event(show, "ARRIVING_SOON", {"remainingMin": 1}).change == "ignored"
    gate.set()
    await play_all(service, show)
    assert sum(1 for s in show.produced if s.kind == "closing") == 1


async def test_idle_trip_expires_without_another_start(tmp_path):
    from seatmate.radio.show import IDLE_TTL_MS

    clock = [T0]
    store = AudioStore(tmp_path)
    service = RadioService(
        MockProducer(time_scale=0.05), store, MusicLibrary.placeholder(store, seconds=0.2), now=lambda: clock[0]
    )
    show = service.start("abandoned", ("직장",), "warm_counsel", None)
    await settle(show)
    generated = list(show.files)
    assert generated
    clock[0] += IDLE_TTL_MS
    assert service.get("abandoned") is None
    assert not any(store.path(filename) for filename in generated)
    assert not service.shows
