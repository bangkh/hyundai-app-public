"""방송 상태와 조각 미리 만들기.

- 방송마다 편성표(pending)와 만든 조각(produced)을 서버 메모리에 둔다(서버 프로세스는 하나만 띄운다).
- 편성표는 자리(오프닝·사연·토크·곡·클로징의 순서와 길이)만 잡아 둔다. 멘트는 그 자리가 나가기 직전에 만든다
  (2026-11-13). 앞에 쌓인 소리가 LEAD_SEC보다 적어지면 다음 자리를 채운다. 곡은 만들 것이 없어 바로 채운다.
  그래서 곡이 끝나기 LEAD_SEC 전쯤 다음 멘트를 그때의 차량 상황으로 만든다. 예전에는 두 조각 앞까지 미리 만들어서
  3분짜리 곡 하나만큼 옛 상황이 멘트에 남았다.
- 재생 위치는 앱이 조각을 가져갈 때 알려 주는 positionSec을 쓰고, 없으면 방송을 시작한 뒤 흐른 시간으로 어림한다.
- 차량 데이터는 안내 멘트로 따로 말하지 않고, 방송 내용(대본·선곡·방송 길이)을 만드는 재료로만 쓴다.
  정체·경로 변경이 와도 편성을 다시 짜지 않는다. 도착 예상 시각만 바꾸고, 자리를 채울 때마다 길이를 맞춘다:
  다음 자리가 도착 전에 안 들어가면 클로징으로 넘어가고, 클로징만 남았는데 시간이 남으면 코너를 더 넣는다.
- 방향지시등·경고등·길 안내 등에서 재생을 멈출지는 앱 안의 D 규칙(d/radio-policy)이 정한다. 서버는 그 신호를 받아도 편성을 바꾸지 않는다.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from ..time_utils import SEOUL
from .audio import AudioStore, wav_seconds
from .catalog import shared_topics
from .music import MusicLibrary, Track
from .planner import (
    CLOSING_LEAD_SEC,
    DEFAULT_MIX,
    MIXES,
    SLACK_SEC,
    SONG_SEC,
    TALK_SEC,
    Slot,
    continue_at,
    plan_body,
    plan_show,
)
from .producers import Producer, ScriptRequest, split_sentences
from .stories import Story, StorySource

logger = logging.getLogger("seatmate.radio")

AUDIO_PATH = "/radio/audio/"
LOOKAHEAD = 2  # 많아도 앱이 가져간 조각보다 이만큼 앞까지만 만든다
# 앞에 쌓인 소리가 이보다 적어지면 다음 자리를 채운다. 녹음 기록에서 멘트 하나(대본+음성)가 18~46초, 요청 제한·다시 쓰기가
# 끼면 60초를 넘었다. 늦으면 곡이 끝난 뒤 조용해지므로 30초쯤 여유를 둔다.
LEAD_SEC = 90
IDLE_TTL_MS = 90 * 60 * 1000
RETRY_AFTER_SEC = 2
ESTIMATED_CHARS_PER_SEC = 6  # 음성이 없을 때 길이 어림(앱이 Pleos TTS로 읽는 시간)

# A의 VehicleEventType 전체. 재생 판단은 하지 않는다. 함께 받은 vehicle은 상태 갱신에 쓰일 수 있다.
EVENT_TYPES = (
    "PASSENGER_BOARDED",
    "PASSENGER_LEFT",
    "PASSENGER_DOOR_CYCLED",
    "DRIVING_STARTED",
    "STOPPED",
    "PARKED",
    "HARD_BRAKE",
    "QUIET_REQUIRED",
    "QUIET_CLEARED",
    "WARNING_ACTIVE",
    "WARNING_CLEARED",
    "GUIDANCE_IMMINENT",
    "GUIDANCE_CLEARED",
    "REGION_CHANGED",
    "ROUTE_STARTED",
    "ROUTE_ENDED",
    "ARRIVING_SOON",
    "TRAFFIC_AHEAD",
    "BRANCH_AHEAD",
    "LOW_ENERGY",
    "LONG_DRIVE",
    "RAIN_STARTED",
    "RAIN_STOPPED",
)


@dataclass(frozen=True)
class Sentence:
    """DJ 멘트 한 덩어리(Mock은 한 문장, 실제는 화자가 바뀔 때까지 묶음)."""

    text: str
    file: str | None  # None이면 음성이 없다. 앱이 Pleos TTS로 text를 읽는다
    duration_sec: float  # 음성이 없으면 글자 수로 어림한 길이
    turns: tuple[tuple[str, str], ...] = ()  # 2인 토크를 한 파일로 합성했으면 (화자, 말) 차례


@dataclass(frozen=True)
class Segment:
    id: str
    kind: str
    duration_sec: float
    sentences: tuple[Sentence, ...] = ()
    track: Track | None = None
    bgm: Track | None = None
    reason: str | None = None
    story: Story | None = None  # 사연 코너에서 읽은 온에어 사연
    topic: str | None = None  # 사연·토크 코너의 주제(사연 바로 뒤 토크가 이어 받는다)

    def payload(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "kind": self.kind,
            "reason": self.reason,
            "text": " ".join(s.text for s in self.sentences) or None,
            "sentences": [
                {
                    "text": s.text,
                    "audioUrl": AUDIO_PATH + s.file if s.file else None,
                    "durationSec": round(s.duration_sec, 2),
                    **({"turns": [{"speaker": speaker, "text": text} for speaker, text in s.turns]} if s.turns else {}),
                }
                for s in self.sentences
            ],
            "song": _track_payload(self.track),
            "bgm": _track_payload(self.bgm),
            "story": (
                {
                    "id": self.story.id,
                    "title": self.story.title,
                    "fiction": self.story.fiction,
                    **({"contentKind": self.story.content_kind} if self.story.content_kind is not None else {}),
                }
                if self.story
                else None
            ),
            "durationSec": round(self.duration_sec, 2),
        }


def _track_payload(track: Track | None) -> dict[str, Any] | None:
    if track is None:
        return None
    return {
        "id": track.id,
        "title": track.title,
        "artist": track.artist,  # 임시 곡이면 null
        "license": track.license,  # 예: CC0-1.0. 임시 곡이면 null
        "sourceUrl": track.source_url,
        "audioUrl": AUDIO_PATH + track.file,
        "durationSec": round(track.duration_sec, 2),
    }


@dataclass
class Show:
    trip_id: str
    topics: tuple[str, ...]  # 듣는 사람이 고른 주제(온에어 관심사와 같은 이름)
    dj: str
    started_at: int
    last_activity_at: int
    mix: str = DEFAULT_MIX  # 편성 유형(planner.MIXES): talk(토크 위주) | balanced | music(음악 위주)
    vehicle: dict[str, Any] | None = None
    pending: list[Slot] = field(default_factory=list)
    produced: list[Segment] = field(default_factory=list)
    cursor: int = -1  # 앱에 넘긴 마지막 조각의 순번
    task: asyncio.Task[None] | None = None
    files: list[str] = field(default_factory=list)
    played_tracks: set[str] = field(default_factory=set)
    next_track: Track | None = None  # 다음 노래(바로 앞 멘트에서 소개한 곡)
    long_drive: bool = False  # 오래 운전함(A의 LONG_DRIVE). 다음 멘트에서 쉬어 가기를 권하고 밝은 곡을 고른다
    used_story_ids: set[str] = field(default_factory=set)  # 이번 방송에서 읽은 사연(다시 읽지 않는다)
    used_story_clusters: set[str] = field(default_factory=set)
    stories_made: int = 0  # 사연·토크는 주제를 따로 돈다(번갈아 나오므로 한 번호로 돌면 종류마다 주제가 고정된다)
    talks_made: int = 0
    making: Slot | None = None  # 지금 만들고 있는 조각(편성을 다시 짤 때 이미 나갈 것으로 센다)
    situation_changed: bool = False  # 길 상황이 바뀜. 다음 멘트에서 한두 마디 녹인다
    arrival_sec: float | None = None  # 도착할 것으로 보는 재생 시각(방송 시작부터 초). 남은 시간을 모르면 None
    closing_forced: bool = False  # 도착 임박·경로 종료로 마무리하라고 했다(편성을 더 늘리지 않는다)
    position_sec: float | None = None  # 앱이 마지막으로 알려 준 재생 위치(방송 시작부터 초)
    position_at: int | None = None  # 그 위치를 받은 시각(ms)

    @property
    def closing_made(self) -> bool:
        """클로징을 만들었거나 지금 만들고 있다(만드는 중에 도착 임박이 와도 클로징을 하나 더 만들지 않는다)."""
        making = self.making is not None and self.making.kind == "closing"
        return making or any(segment.kind == "closing" for segment in self.produced)


@dataclass(frozen=True)
class SegmentsResult:
    segments: list[Segment]
    done: bool
    retry_after_sec: int | None


@dataclass(frozen=True)
class EventResult:
    change: str  # closing(마무리로) | updated(상황만 바꿈. 길이는 자리를 채울 때 맞춘다) | ignored


class UnknownSegment(ValueError):
    pass


def _length(segment: Segment) -> float:
    """편성 계산에 쓰는 조각 길이. 임시 곡(12초)은 실제 곡 자리라서 편성대로 3분으로 센다."""
    if segment.track is not None and segment.track.artist is None and segment.reason != "signal":
        return SONG_SEC
    return segment.duration_sec


class RadioService:
    def __init__(
        self,
        producer: Producer,
        store: AudioStore,
        library: MusicLibrary,
        now: Callable[[], int] = lambda: int(time.time() * 1000),
        lookahead: int = LOOKAHEAD,
        stories: StorySource | None = None,
        lead_sec: float = LEAD_SEC,
    ) -> None:
        self.producer = producer
        self.stories = stories
        self.store = store
        self.library = library
        self.now = now
        self.lookahead = lookahead
        self.lead_sec = lead_sec
        self.shows: dict[str, Show] = {}

    # ---------- 방송 ----------

    def start(
        self, trip_id: str, topics: tuple[str, ...], dj: str, vehicle: dict[str, Any] | None, mix: str = DEFAULT_MIX
    ) -> Show:
        """같은 tripId로 다시 시작하면 이전 방송을 끝내고 새로 만든다."""
        now = self.now()
        self._sweep(now)
        self.end(trip_id)
        remaining = (vehicle or {}).get("remainingMin")
        show = Show(trip_id, tuple(topics), dj, now, now, mix=mix, vehicle=vehicle, pending=plan_show(remaining, mix=mix))
        show.arrival_sec = remaining * 60 if remaining is not None else None
        self.shows[trip_id] = show
        self._kick(show)
        return show

    def get(self, trip_id: str) -> Show | None:
        # A single abandoned trip must expire even when the next request is not /start.
        self.cleanup_expired()
        return self.shows.get(trip_id)

    def note_position(self, show: Show, position_sec: float) -> None:
        """앱의 지금 재생 위치(방송 시작부터 초). 다음 멘트를 언제 만들지, 도착을 언제로 볼지 정하는 데 쓴다."""
        show.position_sec, show.position_at = position_sec, self.now()

    def segments(self, show: Show, after: str | None, position_sec: float | None = None) -> SegmentsResult:
        """after 다음 조각들. position_sec은 앱의 지금 재생 위치(선택)다."""
        if position_sec is not None:
            self.note_position(show, position_sec)
        index = -1
        if after is not None:
            index = next((i for i, segment in enumerate(show.produced) if segment.id == after), None)  # type: ignore[assignment]
            if index is None:
                raise UnknownSegment(after)
        new = show.produced[index + 1 :]
        # 이번에 돌려주는 조각까지 앱이 가졌다고 본다. 다음 자리는 앞에 쌓인 소리가 LEAD_SEC보다 적어지면 채운다.
        show.cursor = max(show.cursor, index + len(new))
        show.last_activity_at = self.now()
        self._kick(show)
        # 남은 편성이 없고 만드는 중도 아니면 끝이다(클로징을 만들다 실패해도 앱이 끝없이 기다리지 않게).
        done = not new and not show.pending and not self._busy(show)
        return SegmentsResult(new, done, None if new or done else RETRY_AFTER_SEC)

    def event(self, show: Show, event_type: str, vehicle: dict[str, Any] | None) -> EventResult:
        """차량 상황을 바꾸고, 방송 길이나 마무리가 달라지면 편성을 고친다. 안내 멘트는 따로 넣지 않는다."""
        show.last_activity_at = self.now()
        if vehicle is not None:
            show.vehicle = vehicle
        if show.closing_made:
            return EventResult("ignored")
        if vehicle is not None and vehicle.get("remainingMin") is not None:
            show.arrival_sec = self._played_sec(show) + vehicle["remainingMin"] * 60

        if event_type in ("ARRIVING_SOON", "ROUTE_ENDED"):
            show.pending = [slot for slot in show.pending if slot.kind == "closing"] or [Slot("closing", TALK_SEC["closing"])]
            show.closing_forced = True
            change = "closing"
        elif event_type in ("ROUTE_STARTED", "TRAFFIC_AHEAD"):
            # 편성은 다시 짜지 않는다. 위에서 바꾼 도착 예상 시각으로, 자리를 채울 때마다 길이를 맞춘다(_fit, _stretch).
            show.situation_changed = event_type == "TRAFFIC_AHEAD"
            change = "updated"
        elif event_type == "LONG_DRIVE":
            show.long_drive = True
            change = "updated"
        else:
            change = "updated" if vehicle is not None else "ignored"
        self._kick(show)
        return EventResult(change)

    def end(self, trip_id: str) -> bool:
        show = self.shows.pop(trip_id, None)
        if show is None:
            return False
        if show.task is not None:
            show.task.cancel()
        self.store.delete(show.files)
        return True

    # ---------- 미리 만들기 ----------

    def _busy(self, show: Show) -> bool:
        return show.task is not None and not show.task.done()

    def _kick(self, show: Show) -> None:
        if not self._busy(show) and show.pending and self._wants_next(show):
            show.task = asyncio.create_task(self._fill(show))

    def _ahead(self, show: Show) -> int:
        return len(show.produced) - 1 - show.cursor

    def _wants_next(self, show: Show) -> bool:
        """다음 자리를 지금 채울지. 앞에 쌓인 소리가 LEAD_SEC보다 적고, 앱이 가져간 것보다 너무 앞서지 않았을 때."""
        return self._ahead(show) < self.lookahead and self._buffered_sec(show) < self.lead_sec

    def _playback_sec(self, show: Show) -> float:
        """앱이 지금 재생하고 있을 위치(방송 시작부터 초). 앱이 알려 준 위치가 있으면 그 뒤로 흐른 시간을 더한다."""
        now = self.now()
        if show.position_sec is not None and show.position_at is not None:
            return show.position_sec + max(0, now - show.position_at) / 1000
        return max(0, now - show.started_at) / 1000

    def _buffered_sec(self, show: Show) -> float:
        """만들어 둔 소리 중 아직 재생되지 않았을 길이."""
        return sum(segment.duration_sec for segment in show.produced) - self._playback_sec(show)

    async def _fill(self, show: Show) -> None:
        while show.pending and self._wants_next(show) and self.shows.get(show.trip_id) is show:
            self._fit(show)
            if all(slot.kind == "closing" for slot in show.pending):
                self._stretch(show)
            slot = show.pending.pop(0)
            show.making = slot
            try:
                segment = await self._make(show, slot)
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("조각 만들기 실패 %s %s", show.trip_id, slot.kind)
                continue  # 그 멘트는 건너뛰고 다음 조각으로 간다(침묵보다 낫다)
            finally:
                show.making = None
            show.produced.append(segment)

    async def _make(self, show: Show, slot: Slot) -> Segment:
        segment_id = f"seg-{len(show.produced) + 1:04d}"
        if slot.kind == "song" and slot.reason == "signal" and self.library.signal is not None:
            return Segment(segment_id, "song", self.library.signal.duration_sec, track=self.library.signal, reason=slot.reason)
        if slot.kind == "song":
            track = show.next_track or self.library.pick(self._wanted_tags(show), show.played_tracks)
            show.next_track = None
            show.played_tracks.add(track.id)
            return Segment(segment_id, "song", track.duration_sec, track=track, reason=slot.reason)

        # 사연은 고른 주제를 돌아가며 쓴다. 사연 바로 뒤 토크는 그 사연의 주제로 이어 간다(주제는 다음 사연에서 바꾼다).
        # 예전에는 토크를 한 칸 밀어 다른 주제로 시작했는데, 녹음에서 사연("의자 사러 갔다가 면접") 바로 뒤에 갑자기
        # 연애 이야기가 나와 코너가 따로 노는 라디오처럼 들렸다(11/13).
        # 온에어 사연은 이 코너의 주제를 먼저 찾고, 없으면 다른 고른 주제, 그래도 없으면 온에어 순서대로 고른다.
        # 동승자가 있으면 사적인 주제(연애)는 돌림에서 빼고, 그 태그가 붙은 사연도 고르지 않는다(D 큐시트 요청).
        topics = shared_topics(show.topics, show.vehicle)
        avoid = frozenset(t for t in show.topics if t not in topics)
        previous = show.produced[-1] if show.produced else None
        topic = topics[0]
        if slot.kind == "story":
            topic = topics[show.stories_made % len(topics)]
            show.stories_made += 1
        elif slot.kind == "talk":
            after_story = previous is not None and previous.kind == "story" and previous.topic in topics
            topic = previous.topic if after_story else topics[(show.talks_made + 1) % len(topics)]  # type: ignore[union-attr,assignment]
            show.talks_made += 1
        story = None
        if slot.kind == "story" and self.stories is not None:
            preferred = (topic, *(t for t in topics if t != topic))
            story = await self.stories.pick(preferred, show.used_story_ids, show.used_story_clusters, avoid)
            if story is not None:
                show.used_story_ids.add(story.id)
                if story.cluster:
                    show.used_story_clusters.add(story.cluster)
                topic = next((tag for tag in story.tags if tag in topics), topic)
        next_slot = show.pending[0] if show.pending else None
        if next_slot is not None and next_slot.kind == "song":
            show.next_track = self.library.pick(self._wanted_tags(show), show.played_tracks)
        hints = (("long_drive",) if show.long_drive else ()) + (("situation_changed",) if show.situation_changed else ())
        show.situation_changed = False  # 바뀐 길 상황은 이 멘트에서 한 번만 말한다(만드는 중에 새로 바뀌면 다음 멘트로)
        lines = await self.producer.speak(
            ScriptRequest(
                kind=slot.kind,
                target_sec=slot.seconds,
                topic=topic,
                topics=topics,
                dj=show.dj,
                now_ms=self.now(),
                vehicle=self._vehicle_on_air(show),
                reason=slot.reason,
                hints=hints,
                story=story,
                previous=_previous_info(previous),
                next_track_title=show.next_track.title if show.next_track else None,
                next_track_artist=show.next_track.spoken_artist if show.next_track else None,
                # 앞 코너는 소재만 알면 된다. 코너마다 첫머리 두 문장(사연이면 제목)만 넘긴다(통째로 넘기면 호출당 1,100토큰).
                recent_texts=tuple(_gist(seg) for seg in show.produced[-8:] if seg.kind != "song"),
            )
        )
        sentences = []
        for line in lines:
            if line.audio is None:
                sentences.append(Sentence(line.text, None, len(line.text) / ESTIMATED_CHARS_PER_SEC))
                continue
            name = self.store.put(line.audio)
            show.files.append(name)
            sentences.append(Sentence(line.text, name, wav_seconds(line.audio), line.turns))
        bgm = self.library.bed or self.library.pick(("calm",), set())
        return Segment(
            segment_id,
            slot.kind,
            sum(s.duration_sec for s in sentences),
            tuple(sentences),
            bgm=bgm,
            reason=slot.reason,
            story=story,
            topic=topic,
        )

    # ---------- 도움 ----------

    def _wanted_tags(self, show: Show) -> tuple[str, ...]:
        hour = datetime.fromtimestamp(self.now() / 1000, SEOUL).hour
        tags = ["morning" if 5 <= hour < 11 else "evening" if 17 <= hour < 22 else "night" if hour >= 22 or hour < 5 else "calm"]
        if (show.vehicle or {}).get("wiperOn"):
            tags.insert(0, "rain")
        if (show.vehicle or {}).get("drivingMode") == "SPORT" or show.long_drive:
            tags.append("bright")
        return tuple(tags)

    def _vehicle_on_air(self, show: Show) -> dict[str, Any] | None:
        """이 조각이 나갈 때의 차량 상황. 남은 시간은 도착 예상 시각에서 앞 조각들의 길이를 빼서 다시 잰다.

        조각은 두 개 앞까지 미리 만들고, 차량은 남은 시간이 크게 바뀔 때만 이벤트를 보낸다. 받은 값을 그대로 넘기면
        출발할 때의 남은 시간을 클로징에서 말한다(2인 토크 맛보기에서 다 와 가는데 "십 분도 안 남았네요").
        """
        if show.vehicle is None or show.arrival_sec is None:
            return show.vehicle
        starts_at = sum(_length(segment) for segment in show.produced)
        remaining = max(0, round((show.arrival_sec - starts_at) / 60))
        if remaining == show.vehicle.get("remainingMin"):
            return show.vehicle
        # 남은 시간을 다시 잰 값이면 받은 남은 거리는 옛 값이다. 그대로 넘기면 "3분 뒤 도착, 남은 5.6킬로미터"처럼 어긋난다.
        return {**{k: v for k, v in show.vehicle.items() if k != "remainingKm"}, "remainingMin": remaining}

    def _played_sec(self, show: Show) -> float:
        """도착 시각을 잡을 때 쓰는 지금 재생 위치(편성 길이 단위, 방송 시작부터 초).

        앱이 positionSec을 알려 줬으면 그 위치를 쓴다. 안 알려 줬으면 앱이 마지막으로 가져간 조각 앞까지의 길이로 어림한다.
        (가져간 조각의 시작으로 보면 3분짜리 곡을 막 받은 앱을 곡 처음에 있다고 봐서 도착을 이르게 잡는다.)
        """
        if show.position_sec is None:
            return sum(_length(segment) for segment in show.produced[: max(show.cursor, 0)])
        # 실제 재생 길이를 편성 길이로 바꾼다(임시 곡은 실제 12초지만 편성에서는 3분으로 센다).
        position, planned = self._playback_sec(show), 0.0
        for segment in show.produced:
            if position <= 0:
                break
            if segment.duration_sec <= 0:
                planned += _length(segment)
                continue
            part = min(position, segment.duration_sec)
            planned += _length(segment) * part / segment.duration_sec
            position -= part
        return planned

    def _fit(self, show: Show) -> None:
        """다음 자리를 넣으면 도착 전에 클로징이 끝나지 않을 때 남은 코너를 건너뛰고 클로징으로 간다(편성을 다시 짜지 않는다).

        운행이 짧아졌을 때의 안전장치다. 클로징을 도착 몇 분 전에 시작하는 것은 앱이 보내는 도착 임박 이벤트가 맡는다.
        바로 앞 멘트에서 소개한 곡은 빼지 않는다(소개만 하고 곡이 안 나오면 이상하다). 그 곡 뒤에 클로징이 온다.
        """
        if show.arrival_sec is None or show.closing_forced or not show.pending or show.pending[0].kind == "closing":
            return
        closing = TALK_SEC["closing"]
        end = sum(_length(segment) for segment in show.produced)
        if end + show.pending[0].seconds + closing <= show.arrival_sec + SLACK_SEC:
            return
        keep = [show.pending[0]] if show.pending[0].kind == "song" and show.next_track is not None else []
        dropped = [slot.kind for slot in show.pending[len(keep) :] if slot.kind != "closing"]
        show.pending = [*keep, *([slot for slot in show.pending if slot.kind == "closing"] or [Slot("closing", closing)])]
        logger.info("도착이 가까워 코너를 건너뜀 %s: %s", show.trip_id, dropped)

    def _stretch(self, show: Show) -> None:
        """클로징만 남았는데 도착까지 시간이 남으면 코너를 더 넣는다.

        편성은 곡 3분·멘트 2분으로 어림해서 짜는데, 실제 곡과 멘트는 그보다 짧은 경우가 많다.
        그대로 두면 도착 몇 분 전이 아니라 한참 전에 방송이 끝난다(시나리오 녹음에서 33분 운행이 24분에 끝났다).
        """
        if show.arrival_sec is None or show.closing_forced:
            return
        closing = sum(slot.seconds for slot in show.pending)
        gap = show.arrival_sec - CLOSING_LEAD_SEC - closing - sum(_length(segment) for segment in show.produced)
        if gap <= 0:
            return
        cycle = MIXES[show.mix]
        extra = plan_body(int(gap), cycle, start_index=continue_at(cycle, [segment.kind for segment in show.produced[-8:]]))
        if extra:
            logger.info("도착까지 %.0f초 남아 편성을 늘림 %s: %s", gap, show.trip_id, [slot.kind for slot in extra])
            show.pending = extra + show.pending

    def cleanup_expired(self) -> None:
        """Remove idle sessions and their generated audio, including without new starts."""
        self._sweep(self.now())

    def _sweep(self, now: int) -> None:
        for trip_id in [t for t, s in self.shows.items() if now - s.last_activity_at >= IDLE_TTL_MS]:
            self.end(trip_id)

    def end_all(self) -> None:
        for trip_id in list(self.shows):
            self.end(trip_id)


def _previous_info(segment: Segment | None) -> dict[str, Any] | None:
    """바로 앞 코너. 대본의 첫 문장이 여기서 이어 받는다(곡이면 곡 받는 말, 사연이면 그 장면에서 한 걸음)."""
    if segment is None or segment.reason == "signal":
        return None
    if segment.kind == "song" and segment.track is not None:
        return {"kind": "song", "song": segment.track.title, "artist": segment.track.spoken_artist}
    sentences = split_sentences(" ".join(s.text for s in segment.sentences))
    info: dict[str, Any] = {"kind": segment.kind, "lastLine": sentences[-1] if sentences else None}
    if segment.story is not None:
        info["storyTitle"] = segment.story.spoken_title
    return info


def _gist(segment: Segment) -> str:
    """앞 코너가 무슨 이야기였는지. 대본 모델이 같은 소재를 다시 쓰지 않게 넘긴다."""
    if segment.story is not None:
        return f"사연 '{segment.story.spoken_title}'"
    return " ".join(split_sentences(" ".join(s.text for s in segment.sentences))[:2])
