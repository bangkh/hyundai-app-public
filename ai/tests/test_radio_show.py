import asyncio

import pytest

from seatmate.radio.audio import AudioStore
from seatmate.radio.music import MusicLibrary
from seatmate.radio.producers import MockProducer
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


async def play_all(radio, show):
    """앱처럼 끝날 때까지 조각을 가져온다."""
    seen, after = [], None
    for _ in range(100):
        await settle(show)
        result = radio.segments(show, after)
        seen += result.segments
        if result.done:
            return seen
        if result.segments:
            after = result.segments[-1].id
    raise AssertionError("방송이 끝나지 않음")


async def test_start_prepares_two_segments_ahead(radio):
    show = radio.start("trip-1", "stock", "warm_counsel", {"destination": "집", "remainingMin": 20})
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
    assert opening["text"].endswith(f"다음 곡은 {song['title']}이에요.")


async def test_whole_short_show_runs_to_closing(radio):
    show = radio.start("trip-1", "love", "late_night", {"destination": "회사", "remainingMin": 3})
    segments = await play_all(radio, show)
    assert [s.kind for s in segments] == ["song", "opening", "talk", "closing"]
    assert "곧 회사에 도착이에요" in segments[-1].payload()["text"]


async def test_waiting_and_unknown_cursor(radio):
    show = radio.start("trip-1", "idol", "quick_brief", None)
    first = radio.segments(show, None)
    assert first.segments == [] and first.done is False and first.retry_after_sec == 2  # 아직 만드는 중
    with pytest.raises(UnknownSegment):
        radio.segments(show, "seg-9999")


async def test_rain_picks_rain_music_and_mentions_it(radio):
    show = radio.start("trip-1", "society", "warm_counsel", {"wiperOn": True, "remainingMin": 20})
    await settle(show)
    assert "rain" in show.produced[0].track.tags  # 시그널 음악부터 비 분위기
    assert "비가 오네요" in show.produced[1].payload()["text"]


async def test_events_change_what_comes_next(radio):
    show = radio.start("trip-1", "stock", "warm_counsel", {"remainingMin": 30})
    await settle(show)
    assert radio.event(show, "RAIN_STARTED", None).change == "notice"
    assert show.pending[0].reason == "rain_started"
    assert radio.event(show, "RAIN_STARTED", None).change == "ignored"  # 10분 안에 같은 안내는 다시 넣지 않는다
    assert radio.event(show, "QUIET_REQUIRED", None).change == "ignored"  # 조용히 하는 건 앱이 한다

    assert radio.event(show, "ROUTE_STARTED", {"remainingMin": 8}).change == "replanned"
    assert show.pending[0].reason == "rain_started" and show.pending[-1].kind == "closing"

    assert radio.event(show, "LONG_DRIVE", None).change == "notice"
    assert radio.event(show, "BRANCH_AHEAD", None).change == "ignored"  # 같은 휴식 안내가 이미 있음

    assert radio.event(show, "ARRIVING_SOON", None).change == "closing"
    assert [s.kind for s in show.pending] == ["closing"]
    segments = await play_all(radio, show)
    assert segments[-1].kind == "closing"
    assert radio.event(show, "TRAFFIC_AHEAD", {"remainingMin": 20}).change == "ignored"  # 클로징 뒤에는 바꾸지 않는다


async def test_end_removes_show_and_its_voice_files(radio):
    show = radio.start("trip-1", "stock", "warm_counsel", None)
    await settle(show)
    files = list(show.files)
    assert files and all(radio.store.path(f) for f in files)
    assert radio.end("trip-1") is True
    assert radio.get("trip-1") is None
    assert not any(radio.store.path(f) for f in files)
    assert radio.store.path(show.produced[0].track.file) is not None  # 곡 파일은 남는다
    assert radio.end("trip-1") is False


async def test_restart_with_same_trip_replaces_show(radio):
    first = radio.start("trip-1", "stock", "warm_counsel", None)
    second = radio.start("trip-1", "love", "late_night", None)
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
    show = service.start("trip-1", "love", "warm_counsel", None)
    await settle(show)
    opening = show.produced[1].payload()
    assert opening["sentences"] == [{"text": "음성 없이 글자만 가요.", "audioUrl": None, "durationSec": 2.17}]  # 13자 ÷ 초당 6자
    service.end_all()
