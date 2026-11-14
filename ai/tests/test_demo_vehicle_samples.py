"""시연 생성기가 실제 편성·이벤트 경로와 실패를 정확히 기록하는지 검증한다."""

import json
import logging
from dataclasses import replace
from pathlib import Path

import pytest

from scripts.demo_vehicle_samples import OneStory, RecordingProducer, generate_version, segment_samples
from seatmate.radio.audio import AudioStore
from seatmate.radio.music import MusicLibrary
from seatmate.radio.producers import MockProducer
from seatmate.radio.show import Segment, Sentence
from seatmate.radio.stories import Story

from .test_radio_stories import story_request


@pytest.mark.parametrize("dj", ["warm_counsel", "cheerful_duo"])
async def test_demo_uses_one_story_and_records_post_event_requests(tmp_path: Path, dj: str):
    store = AudioStore(tmp_path / "audio")
    library = MusicLibrary.placeholder(store, seconds=0.1, signal_seconds=0.1)
    story = Story("story-1", "우산", "가상의 우산 이야기를 들려드려요.", ("일상",), "group-1", True, None)
    source = OneStory(story)
    assert await source.pick(("일상",), {story.id}, set()) is None
    assert await source.pick(("일상",), set(), {"group-1"}) is None

    result = await generate_version(dj, story, MockProducer(time_scale=0.01), store, library, tmp_path, mock=True)
    assert result["status"] == "ok" and result["mock"] and not result["policyEvaluated"]
    assert result["videoSuppressesSongIntros"] and not result["previewContainsMusic"] and result["originalContainsMusic"]
    assert [s["kind"] for s in result["segments"]] == ["song", "opening", "song", "story", "talk", "story", "talk", "closing"]
    assert [e["change"] for e in result["events"]] == ["updated", "closing"]  # 편성은 다시 짜지 않고 상황만 바꾼다
    assert result["events"][0]["afterSegment"] == result["segments"][1]["id"]
    assert result["events"][1]["afterSegment"] == result["segments"][-2]["id"]
    arrival_vehicle = result["events"][1]["vehicle"]
    assert (arrival_vehicle["remainingMin"], arrival_vehicle["remainingKm"]) == (1, 0.3)
    assert arrival_vehicle["route"]["delayMin"] == 0 and not arrival_vehicle["route"].get("jams")
    stories = [s["story"] for s in result["segments"] if s["story"] is not None]
    assert len(stories) == 1 and stories[0]["id"] == story.id
    request = next(r for r in result["requests"] if r["kind"] == "story")
    assert "situation_changed" in request["hints"] and request["vehicle"]["route"]["delayMin"] == 8
    closing_request = next(r for r in result["requests"] if r["kind"] == "closing")
    assert closing_request["vehicle"]["remainingKm"] == 0.3
    assert closing_request["vehicle"]["route"]["delayMin"] == 0 and not closing_request["vehicle"]["route"].get("jams")
    assert all(s["previewStartSec"] is None for s in result["segments"] if s["kind"] == "song")
    assert all(s["previewStartSec"] is not None for s in result["segments"] if s["kind"] != "song")
    assert (
        next(s for s in result["segments"] if s["kind"] == "story" and s["story"] is None)["storyOrigin"] == "generated_fiction"
    )
    assert (tmp_path / f"{dj}-full.wav").stat().st_size > 44
    assert (tmp_path / f"{dj}-preview.wav").stat().st_size > 44
    assert json.loads((tmp_path / f"{dj}.json").read_text())["story"]["id"] == story.id
    assert all((tmp_path / path).is_file() for segment in result["segments"] for path in segment["sourceFiles"])


def test_failed_voice_does_not_become_successful_audio(tmp_path: Path):
    store = AudioStore(tmp_path)
    missing = Segment("seg-1", "talk", 1.0, sentences=(Sentence("음성이 없습니다", None, 1.0),))
    with pytest.raises(ValueError, match="음성 합성에 실패"):
        segment_samples(store, missing, None)


async def test_video_suppresses_song_intro_and_records_template_fallback():
    class Stub:
        async def speak(self, request):
            assert request.next_track_title is None and request.next_track_artist is None
            logging.getLogger("seatmate.radio").warning("사연 소개를 쓰지 못해 고정 문장을 씀")
            return []

    tracker = RecordingProducer(Stub())
    await tracker.speak(replace(story_request(), next_track_title="다음 노래", next_track_artist="가수"))
    assert tracker.requests[0]["serviceNextSong"] == "다음 노래"
    assert tracker.requests[0]["videoSuppressedSongIntro"]
    assert tracker.requests[0]["templateFallback"]
