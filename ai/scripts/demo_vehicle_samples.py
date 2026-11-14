"""온에어 사연과 차량 상황을 반영한 1인·2인 시연용 라디오를 만든다.

실제 RadioService 편성과 이벤트를 쓰되, 조각을 빠르게 소비하는 모의 운행이다.
결과는 앱의 실시간 재생이나 D 정책이 검증된 영상이 아니다.

    .venv/bin/python scripts/demo_vehicle_samples.py --onair-url http://127.0.0.1:18731
    .venv/bin/python scripts/demo_vehicle_samples.py --mock --out /tmp/radio-mock

전체 WAV는 선곡·배경음을 보존하고, 발표용 WAV는 DJ 발화만 이어 붙인다.
발표용 대본에서 곡 소개를 생략하므로 기본 서비스와의 차이를 JSON에 기록한다.
실제 실행은 Gemini 요청을 사용한다. 환경 설정은 기존 로더로 읽고 비밀값은 출력하지 않는다.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import shutil
import sys
import tempfile
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx

AI_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(AI_DIR))

import array  # noqa: E402

from scripts.radio_preview import GAP_SEC, RATE, decode, mix_under, trim_song  # noqa: E402
from seatmate.api.radio_contract import parse_radio_event, parse_radio_start  # noqa: E402
from seatmate.api.server import load_env_file  # noqa: E402
from seatmate.llm import GeminiClient, read_llm_config  # noqa: E402
from seatmate.radio.audio import AudioStore, wav_bytes  # noqa: E402
from seatmate.radio.music import MusicLibrary, load_tracks  # noqa: E402
from seatmate.radio.planner import SIGNAL_SEC  # noqa: E402
from seatmate.radio.producers import GeminiProducer, MockProducer  # noqa: E402
from seatmate.radio.show import RadioService  # noqa: E402
from seatmate.radio.stories import Story, parse_story  # noqa: E402
from seatmate.radio.tts import GeminiTts  # noqa: E402

WHEN = datetime(2026, 11, 6, 18, 40, tzinfo=ZoneInfo("Asia/Seoul"))
VEHICLE = {
    "remainingMin": 10,
    "remainingKm": 5.6,
    "destination": "집",
    "region": "강남구 역삼동",
    "wiperOn": True,
    "outsideTempC": 11,
    "occupants": 1,
    "passengerSeated": False,
    "gear": "DRIVE",
    "source": "mock",
}
TRAFFIC = {**VEHICLE, "remainingMin": 17, "route": {"delayMin": 8, "jams": [{"level": "HEAVY", "roadName": "올림픽대로"}]}}
ARRIVAL = {**TRAFFIC, "remainingMin": 1, "remainingKm": 0.3, "route": {"delayMin": 0, "jams": []}}


class OneStory:
    """첫 사연을 고정하고, 후속 사연도 같은 목록에서 중복 없이 고른다."""

    def __init__(self, story: Story, alternatives: tuple[Story, ...] = ()) -> None:
        self.stories = (story, *alternatives)

    async def pick(self, topics, used_ids, used_clusters, avoid=frozenset()):
        return next(
            (
                story
                for story in self.stories
                if set(topics).intersection(story.tags)
                and story.id not in used_ids
                and (not story.cluster or story.cluster not in used_clusters)
                and not avoid.intersection(story.tags)
            ),
            None,
        )


class RecordingProducer:
    def __init__(self, producer) -> None:
        self.producer = producer
        self.requests = []

    async def speak(self, request):
        entry = {
            "kind": request.kind,
            "hints": list(request.hints),
            "vehicle": request.vehicle,
            "storyId": request.story.id if request.story else None,
            "storyOrigin": "onair" if request.story else ("generated_fiction" if request.kind == "story" else None),
            "serviceNextSong": request.next_track_title,
            "videoSuppressedSongIntro": request.next_track_title is not None,
            "templateFallback": False,
        }
        self.requests.append(entry)
        logger = logging.getLogger("seatmate.radio")
        handler = FallbackCapture()
        logger.addHandler(handler)
        try:
            return await self.producer.speak(replace(request, next_track_title=None, next_track_artist=None))
        finally:
            logger.removeHandler(handler)
            entry["templateFallback"] = handler.detected


class FallbackCapture(logging.Handler):
    """생성 대본이 거절·실패하여 고정 대본으로 대체되었으면 결과에 표시한다."""

    def __init__(self):
        super().__init__(logging.WARNING)
        self.detected = False

    def emit(self, record):
        if isinstance(record.msg, str) and (
            record.msg.startswith("대본을 쓰지 못해 고정 대본을 씀")
            or record.msg.startswith("사연 소개를 쓰지 못해 고정 문장을 씀")
        ):
            self.detected = True


async def get_stories(url: str, story_id: str) -> tuple[Story, tuple[Story, ...]]:
    async with httpx.AsyncClient(timeout=10) as http:
        response = await http.get(url.rstrip("/") + "/api/posts", params={"offset": 0, "limit": 150})
        response.raise_for_status()
        items = response.json().get("items", [])
    stories = [parsed for item in items if (parsed := parse_story(item)) and "일상" in parsed.tags]
    story = next((parsed for parsed in stories if parsed.id == story_id), None)
    if story is None or "일상" not in story.tags:
        raise ValueError("온에어 추천 목록에서 지정한 일상 사연을 찾지 못했습니다")
    return story, tuple(other for other in stories if other.id != story.id)


def validated_start(dj: str):
    result = parse_radio_start({"tripId": "demo-trip", "settings": {"topics": ["일상"], "dj": dj}, "vehicle": VEHICLE})
    if not result.ok:
        raise ValueError(f"시작 설정 오류: {result.message}")
    return result.value


def validated_event(kind: str, vehicle: dict):
    result = parse_radio_event({"type": kind, "vehicle": vehicle})
    if not result.ok:
        raise ValueError(f"차량 이벤트 오류: {result.message}")
    return result.value


def played_until(show, after: str | None) -> float:
    """after 조각까지 다 들은 앱의 재생 위치. 서버는 이 위치를 보고 다음 멘트를 나가기 직전에 만든다."""
    if after is None:
        return 0.0
    ids = [segment.id for segment in show.produced]
    return sum(segment.duration_sec for segment in show.produced[: ids.index(after) + 1])


async def next_segment(service: RadioService, show, after: str | None):
    """앱의 조각 조회와 동일한 커서로 한 조각을 받는다. 받은 조각까지 다 들었다고 재생 위치를 알려 준다."""
    for _ in range(50):
        result = service.segments(show, after, played_until(show, after))
        if result.segments:
            if len(result.segments) != 1:
                raise RuntimeError("예상과 다른 조각 수")
            return result.segments[0]
        if result.done:
            raise RuntimeError("필요한 조각 전에 방송이 끝남")
        if show.task is not None:
            await asyncio.wait_for(asyncio.shield(show.task), timeout=240)
        else:
            await asyncio.sleep(0)
    raise RuntimeError("조각 대기 횟수 초과")


def event_record(service: RadioService, show, event_type: str, vehicle: dict, after: str) -> dict:
    parsed = validated_event(event_type, vehicle)
    before = [slot.kind for slot in show.pending]
    result = service.event(show, parsed.type, parsed.vehicle)
    return {
        "type": event_type,
        "afterSegment": after,
        "change": result.change,
        "vehicle": parsed.vehicle,
        "pendingBefore": before,
        "pendingAfter": [slot.kind for slot in show.pending],
        "producedAtEvent": [segment.id for segment in show.produced],
    }


def segment_samples(store: AudioStore, segment, song_sec: float | None, *, bgm: bool = True):
    if segment.kind == "song":
        if segment.track is None or (path := store.path(segment.track.file)) is None:
            raise ValueError("곡 파일이 없습니다")
        audio = decode(path.read_bytes())
        # 시그널은 그대로. 일반 곡만 편집본에서 발췌한다.
        if segment.reason != "signal" and song_sec is not None:
            audio = trim_song(audio, song_sec)
    else:
        audio = array.array("h")
        if not segment.sentences:
            raise ValueError("멘트가 없습니다")
        for sentence in segment.sentences:
            if not sentence.file or (path := store.path(sentence.file)) is None:
                raise ValueError("음성 합성에 실패한 멘트가 있습니다")
            voice = decode(path.read_bytes())
            if not voice or not any(voice):
                raise ValueError("빈 음성 또는 무음입니다")
            audio.extend(voice)
            audio.extend(array.array("h", bytes(int(RATE * GAP_SEC) * 2)))
        if bgm and segment.bgm and (path := store.path(segment.bgm.file)) is not None:
            audio = mix_under(audio, decode(path.read_bytes()))
    if not audio:
        raise ValueError("빈 조각입니다")
    return audio


def save_recording(
    out_dir: Path, name: str, segments, store: AudioStore, events: list[dict], requests: list[dict], mock: bool
) -> dict:
    full_parts = [segment_samples(store, segment, None) for segment in segments]
    preview_parts = [
        array.array("h") if segment.kind == "song" else segment_samples(store, segment, None, bgm=False) for segment in segments
    ]
    source_dir = out_dir / f"{name}-source"
    source_dir.mkdir(exist_ok=False)
    full, preview = array.array("h"), array.array("h")
    records = []
    for segment, full_part, part in zip(segments, full_parts, preview_parts, strict=True):
        sources = []
        refs = [(f"voice-{n}", sentence.file) for n, sentence in enumerate(segment.sentences, 1)]
        if segment.track:
            refs.append(("song", segment.track.file))
        if segment.bgm:
            refs.append(("bgm", segment.bgm.file))
        for label, filename in refs:
            path = store.path(filename) if filename else None
            if path is None:
                raise ValueError("원본 조각 파일이 없습니다")
            saved = source_dir / f"{segment.id}-{label}{path.suffix}"
            shutil.copyfile(path, saved)
            sources.append(str(saved.relative_to(out_dir)))
        full_at = len(full) / RATE
        full.extend(full_part)
        preview_at = len(preview) / RATE if part else None
        if part:
            preview.extend(part)
        records.append(
            {
                **segment.payload(),
                "originalStartSec": round(full_at, 2),
                "originalAudioSec": round(len(full_part) / RATE, 2),
                "previewStartSec": round(preview_at, 2) if preview_at is not None else None,
                "previewAudioSec": round(len(part) / RATE, 2) if preview_at is not None else None,
                "songExcluded": bool(segment.kind == "song"),
                "storyOrigin": "onair" if segment.story else ("generated_fiction" if segment.kind == "story" else None),
                "voiced": all(s.file for s in segment.sentences) if segment.sentences else None,
                "sourceFiles": sources,
            }
        )
    (out_dir / f"{name}-full.wav").write_bytes(wav_bytes(full, RATE))
    (out_dir / f"{name}-preview.wav").write_bytes(wav_bytes(preview, RATE))
    (out_dir / f"{name}.txt").write_text(
        "\n\n".join(f"[{s.id} {s.kind}]\n" + " ".join(line.text for line in s.sentences) for s in segments), encoding="utf-8"
    )
    record = {
        "status": "ok",
        "mock": mock,
        "policyEvaluated": False,
        "simulation": "조각 조회를 가속하고 이벤트를 조각 경계에 주입한 모의 운행. 실시간 재생·D 정책 검증이 아님.",
        "scenario": "비 오는 10분 퇴근길. 정체로 8분 지연되어 남은 시간이 17분으로 늘어나는 가상 상황.",
        "videoSuppressesSongIntros": True,
        "previewContainsMusic": False,
        "originalContainsMusic": True,
        "previewNote": "곡·시그널·BGM을 제외한 DJ 발화 전체. 기본 서버와 달리 곡 소개 입력을 생략한다.",
        "lookahead": 1,
        "clockStart": WHEN.isoformat(),
        "story": next(s.payload()["story"] for s in segments if s.story is not None),
        "events": events,
        "requests": requests,
        "segments": records,
        "originalSec": round(len(full) / RATE, 2),
        "previewSec": round(len(preview) / RATE, 2),
        "previewTargetSec": 300,
        "previewOmitted": [segments[i].id for i, part in enumerate(preview_parts) if not part],
    }
    (out_dir / f"{name}.json").write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
    return record


async def generate_version(
    dj: str, story: Story, producer, store: AudioStore, library: MusicLibrary, out_dir: Path, *, mock: bool, alternatives=()
):
    tracker = RecordingProducer(producer)
    service = RadioService(
        tracker, store, library, now=lambda: int(WHEN.timestamp() * 1000), lookahead=1, stories=OneStory(story, alternatives)
    )
    settings = validated_start(dj)
    show = service.start(settings.trip_id, settings.topics, settings.dj, settings.vehicle, settings.mix)
    events = []
    try:
        signal = await next_segment(service, show, None)
        opening = await next_segment(service, show, signal.id)
        if signal.reason != "signal" or opening.kind != "opening":
            raise RuntimeError("시그널·오프닝 편성이 다릅니다")
        events.append(event_record(service, show, "TRAFFIC_AHEAD", TRAFFIC, opening.id))
        if events[-1]["change"] != "updated":
            raise RuntimeError("정체 이벤트가 차량 상황에 반영되지 않았습니다")
        song = await next_segment(service, show, opening.id)
        selected_story = await next_segment(service, show, song.id)
        if (
            song.kind != "song"
            or selected_story.kind != "story"
            or not selected_story.story
            or selected_story.story.id != story.id
        ):
            raise RuntimeError("선택한 사연을 방송하지 못했습니다")
        segments = [signal, opening, song, selected_story]
        after = selected_story.id
        # 약 5분의 발화가 부족하면 서비스가 원래 편성한 코너를 더 만든다.
        # 생성 호출이 무한정 늘지 않도록 클로징 전 멘트는 최대 5개로 제한한다.
        while sum(s.kind != "song" for s in segments) < 5 and sum(s.duration_sec for s in segments if s.kind != "song") < 270:
            segment = await next_segment(service, show, after)
            if segment.kind == "closing":
                raise RuntimeError("도착 이벤트 전에 클로징이 생성되었습니다")
            segments.append(segment)
            after = segment.id
        if not any(s.kind == "talk" for s in segments):
            raise RuntimeError("토크 코너가 없습니다")
        events.append(event_record(service, show, "ARRIVING_SOON", ARRIVAL, after))
        if events[-1]["change"] != "closing":
            raise RuntimeError("도착 이벤트로 마무리하지 않았습니다")
        closing = await next_segment(service, show, after)
        if closing.kind != "closing":
            raise RuntimeError("클로징이 없습니다")
        segments.append(closing)
        return save_recording(out_dir, dj, segments, store, events, tracker.requests, mock)
    finally:
        task = show.task
        service.end(show.trip_id)
        if task and not task.done():
            try:
                await task
            except asyncio.CancelledError:
                pass


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--onair-url", help="같은 PC에서 실행 중인 온에어 주소")
    parser.add_argument("--story-id", default="script-s11")
    parser.add_argument("--out", type=Path, default=AI_DIR / "prototype/out/demo-vehicle")
    parser.add_argument("--mock", action="store_true", help="외부 호출 없이 가상 사연과 가짜 음성으로 흐름 검증")
    args = parser.parse_args()
    if not args.mock and not args.onair_url:
        parser.error("실제 샘플은 --onair-url이 필요합니다")
    run_dir = args.out / f"demo-vehicle-{datetime.now():%Y%m%d-%H%M%S-%f}"
    run_dir.mkdir(parents=True, exist_ok=False)
    if args.mock:
        story = Story("mock-story", "가상의 우산", "퇴근할 때 우산을 두고 나온 창작 이야기예요.", ("일상",), "mock", True, None)
        alternatives = ()
    else:
        story, alternatives = await get_stories(args.onair_url, args.story_id)
        load_env_file(AI_DIR / ".env")

    async with httpx.AsyncClient(timeout=180) as http:
        if args.mock:
            producer = MockProducer(time_scale=0.05)
        else:
            env = {**os.environ, "LLM_PROVIDER": "gemini", "LLM_HEDGE_MS_SUMMARY": "0", "LLM_HEDGE_MS_REALTIME": "0"}
            config = read_llm_config(env)
            key = config.gemini_api_key
            if not key:
                raise SystemExit("Gemini 설정에 키가 없습니다")
            spare = os.environ.get("GEMINI_API_KEY_2") or os.environ.get("GEMINI_API_KEY2")
            keys = (key, spare) if spare and spare != key else (key,)
            llm = GeminiClient(api_key=key, tasks=config.tasks, http=http)
            other = GeminiClient(api_key=spare, tasks=config.tasks, http=http) if spare and spare != key else None
            producer = GeminiProducer(
                lambda: llm,
                GeminiTts(keys, http=http, max_concurrency=1, retries=1),
                spare_llm=(lambda: other) if other else None,
            )
        with tempfile.TemporaryDirectory(prefix="radio-vehicle-audio-") as temp_dir:
            music_dir = AI_DIR / "music"
            store = AudioStore(Path(temp_dir), library_dirs=(music_dir / "files",))
            library = MusicLibrary.placeholder(store, seconds=12, signal_seconds=SIGNAL_SEC)
            library = library.with_songs(load_tracks(music_dir / "tracks.json", music_dir / "files"))
            failed = False
            print(f"같은 사연 {story.id}, 비 오는 10분 운행. 조각 경계에 정체·도착 이벤트를 주입합니다.", flush=True)
            for dj in ("warm_counsel", "cheerful_duo"):
                print(f"{dj} 생성 중", flush=True)
                try:
                    record = await generate_version(
                        dj, story, producer, store, library, run_dir, mock=args.mock, alternatives=alternatives
                    )
                    print(f"완성: {run_dir / (dj + '-preview.wav')} ({record['previewSec']}초)", flush=True)
                except Exception as error:
                    failed = True
                    (run_dir / f"{dj}.json").write_text(
                        json.dumps(
                            {"status": "failed", "mock": args.mock, "errorType": type(error).__name__},
                            ensure_ascii=False,
                            indent=2,
                        ),
                        encoding="utf-8",
                    )
                    print(f"{dj} 생성 실패: {type(error).__name__}", flush=True)
            if failed:
                raise SystemExit("하나 이상의 샘플이 실패했습니다. 실패 결과를 완성 음성으로 사용하지 마세요.")


if __name__ == "__main__":
    asyncio.run(main())
