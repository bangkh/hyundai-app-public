"""방송 상태와 조각 미리 만들기.

- 방송마다 편성표(pending)와 만든 조각(produced)을 서버 메모리에 둔다(서버 프로세스는 하나만 띄운다).
- 앱에 넘긴 마지막 조각(cursor)보다 LOOKAHEAD개 앞까지 미리 만든다.
- 차량 이벤트가 오면 아직 만들지 않은 조각부터 바꾼다. 이미 만든 조각은 그대로 나간다.
  그래서 반영이 앱 대기열 길이만큼 늦을 수 있다(앱은 대기열에 두 조각 정도만 들고 있으면 된다).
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
from .music import MusicLibrary, Track
from .planner import Slot, plan_show, replan
from .producers import Producer, ScriptRequest

logger = logging.getLogger("seatmate.radio")

AUDIO_PATH = "/radio/audio/"
LOOKAHEAD = 2
IDLE_TTL_MS = 90 * 60 * 1000
NOTICE_COOLDOWN_MS = 10 * 60 * 1000
RETRY_AFTER_SEC = 2
ESTIMATED_CHARS_PER_SEC = 6  # 음성이 없을 때 길이 어림(앱이 Pleos TTS로 읽는 시간)

# A의 VehicleEventType 전체. 라디오가 쓰지 않는 것(조용히 해야 할 때 등)은 받고 무시한다.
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
_NOTICE_EVENTS = {
    "RAIN_STARTED": "rain_started",
    "RAIN_STOPPED": "rain_stopped",
    "LONG_DRIVE": "rest",
    "LOW_ENERGY": "low_energy",
    "PASSENGER_BOARDED": "passenger",
}


@dataclass(frozen=True)
class Sentence:
    """DJ 멘트 한 덩어리(Mock은 한 문장, 실제는 화자가 바뀔 때까지 묶음)."""

    text: str
    file: str | None  # None이면 음성이 없다. 앱이 Pleos TTS로 text를 읽는다
    duration_sec: float  # 음성이 없으면 글자 수로 어림한 길이


@dataclass(frozen=True)
class Segment:
    id: str
    kind: str
    duration_sec: float
    sentences: tuple[Sentence, ...] = ()
    track: Track | None = None
    bgm: Track | None = None
    reason: str | None = None

    def payload(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "kind": self.kind,
            "reason": self.reason,
            "text": " ".join(s.text for s in self.sentences) or None,
            "sentences": [
                {"text": s.text, "audioUrl": AUDIO_PATH + s.file if s.file else None, "durationSec": round(s.duration_sec, 2)}
                for s in self.sentences
            ],
            "song": _track_payload(self.track),
            "bgm": _track_payload(self.bgm),
            "durationSec": round(self.duration_sec, 2),
        }


def _track_payload(track: Track | None) -> dict[str, Any] | None:
    if track is None:
        return None
    return {
        "id": track.id,
        "title": track.title,
        "audioUrl": AUDIO_PATH + track.file,
        "durationSec": round(track.duration_sec, 2),
    }


@dataclass
class Show:
    trip_id: str
    topic: str
    dj: str
    started_at: int
    last_activity_at: int
    vehicle: dict[str, Any] | None = None
    pending: list[Slot] = field(default_factory=list)
    produced: list[Segment] = field(default_factory=list)
    cursor: int = -1  # 앱에 넘긴 마지막 조각의 순번
    task: asyncio.Task[None] | None = None
    files: list[str] = field(default_factory=list)
    played_tracks: set[str] = field(default_factory=set)
    next_track: Track | None = None  # 다음 노래(바로 앞 멘트에서 소개한 곡)
    notice_at: dict[str, int] = field(default_factory=dict)
    long_drive: bool = False

    @property
    def closing_made(self) -> bool:
        return any(segment.kind == "closing" for segment in self.produced)


@dataclass(frozen=True)
class SegmentsResult:
    segments: list[Segment]
    done: bool
    retry_after_sec: int | None


@dataclass(frozen=True)
class EventResult:
    change: str  # replanned | notice | closing | ignored


class UnknownSegment(ValueError):
    pass


class RadioService:
    def __init__(
        self,
        producer: Producer,
        store: AudioStore,
        library: MusicLibrary,
        now: Callable[[], int] = lambda: int(time.time() * 1000),
        lookahead: int = LOOKAHEAD,
    ) -> None:
        self.producer = producer
        self.store = store
        self.library = library
        self.now = now
        self.lookahead = lookahead
        self.shows: dict[str, Show] = {}

    # ---------- 방송 ----------

    def start(self, trip_id: str, topic: str, dj: str, vehicle: dict[str, Any] | None) -> Show:
        """같은 tripId로 다시 시작하면 이전 방송을 끝내고 새로 만든다."""
        now = self.now()
        self._sweep(now)
        self.end(trip_id)
        remaining = (vehicle or {}).get("remainingMin")
        show = Show(trip_id, topic, dj, now, now, vehicle=vehicle, pending=plan_show(remaining))
        self.shows[trip_id] = show
        self._kick(show)
        return show

    def get(self, trip_id: str) -> Show | None:
        return self.shows.get(trip_id)

    def segments(self, show: Show, after: str | None) -> SegmentsResult:
        index = -1
        if after is not None:
            index = next((i for i, segment in enumerate(show.produced) if segment.id == after), None)  # type: ignore[assignment]
            if index is None:
                raise UnknownSegment(after)
        new = show.produced[index + 1 :]
        # 이번에 돌려주는 조각까지 앱이 가졌다고 보고, 그보다 LOOKAHEAD개 앞까지 만든다.
        show.cursor = max(show.cursor, index + len(new))
        show.last_activity_at = self.now()
        self._kick(show)
        # 남은 편성이 없고 만드는 중도 아니면 끝이다(클로징을 만들다 실패해도 앱이 끝없이 기다리지 않게).
        done = not new and not show.pending and not self._busy(show)
        return SegmentsResult(new, done, None if new or done else RETRY_AFTER_SEC)

    def event(self, show: Show, event_type: str, vehicle: dict[str, Any] | None) -> EventResult:
        now = self.now()
        show.last_activity_at = now
        if vehicle is not None:
            show.vehicle = vehicle
        if show.closing_made:
            return EventResult("ignored")

        if event_type in ("ARRIVING_SOON", "ROUTE_ENDED"):
            show.pending = [slot for slot in show.pending if slot.kind == "closing"] or [Slot("closing", 20)]
            change = "closing"
        elif event_type in ("ROUTE_STARTED", "TRAFFIC_AHEAD"):
            change = "ignored"
            if event_type == "TRAFFIC_AHEAD" and self._add_notice(show, "traffic", now):
                change = "notice"
            remaining = (show.vehicle or {}).get("remainingMin")
            if remaining is not None:
                last_kind = show.produced[-1].kind if show.produced else None
                show.pending = replan(remaining, self._queued_sec(show), show.pending, last_kind)
                change = "replanned"
        elif event_type == "BRANCH_AHEAD":
            change = "notice" if show.long_drive and self._add_notice(show, "rest", now) else "ignored"
        elif event_type in _NOTICE_EVENTS:
            if event_type == "LONG_DRIVE":
                show.long_drive = True
            change = "notice" if self._add_notice(show, _NOTICE_EVENTS[event_type], now) else "ignored"
        else:
            change = "ignored"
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
        if not self._busy(show) and show.pending and self._ahead(show) < self.lookahead:
            show.task = asyncio.create_task(self._fill(show))

    def _ahead(self, show: Show) -> int:
        return len(show.produced) - 1 - show.cursor

    async def _fill(self, show: Show) -> None:
        while show.pending and self._ahead(show) < self.lookahead and self.shows.get(show.trip_id) is show:
            slot = show.pending.pop(0)
            try:
                segment = await self._make(show, slot)
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("조각 만들기 실패 %s %s", show.trip_id, slot.kind)
                continue  # 그 멘트는 건너뛰고 다음 조각으로 간다(침묵보다 낫다)
            show.produced.append(segment)

    async def _make(self, show: Show, slot: Slot) -> Segment:
        segment_id = f"seg-{len(show.produced) + 1:04d}"
        if slot.kind == "song":
            track = show.next_track or self.library.pick(self._wanted_tags(show), show.played_tracks)
            show.next_track = None
            show.played_tracks.add(track.id)
            return Segment(segment_id, "song", track.duration_sec, track=track, reason=slot.reason)

        next_slot = show.pending[0] if show.pending else None
        if next_slot is not None and next_slot.kind == "song":
            show.next_track = self.library.pick(self._wanted_tags(show), show.played_tracks)
        lines = await self.producer.speak(
            ScriptRequest(
                kind=slot.kind,
                target_sec=slot.seconds,
                topic=show.topic,
                dj=show.dj,
                now_ms=self.now(),
                vehicle=show.vehicle,
                reason=slot.reason,
                next_track_title=show.next_track.title if show.next_track else None,
                recent_texts=tuple(s.text for seg in show.produced[-4:] for s in seg.sentences),
            )
        )
        sentences = []
        for line in lines:
            if line.audio is None:
                sentences.append(Sentence(line.text, None, len(line.text) / ESTIMATED_CHARS_PER_SEC))
                continue
            name = self.store.put(line.audio)
            show.files.append(name)
            sentences.append(Sentence(line.text, name, wav_seconds(line.audio)))
        bgm = self.library.pick(("calm",), set())
        return Segment(
            segment_id, slot.kind, sum(s.duration_sec for s in sentences), tuple(sentences), bgm=bgm, reason=slot.reason
        )

    # ---------- 도움 ----------

    def _wanted_tags(self, show: Show) -> tuple[str, ...]:
        hour = datetime.fromtimestamp(self.now() / 1000, SEOUL).hour
        tags = ["morning" if 5 <= hour < 11 else "evening" if 17 <= hour < 22 else "night" if hour >= 22 or hour < 5 else "calm"]
        if (show.vehicle or {}).get("wiperOn"):
            tags.insert(0, "rain")
        if (show.vehicle or {}).get("drivingMode") == "SPORT":
            tags.append("bright")
        return tuple(tags)

    def _queued_sec(self, show: Show) -> float:
        """이미 만든 조각 중 아직 재생되지 않았을 길이. 앱이 마지막으로 가져간 조각부터 뒤를 더한 어림값."""
        return sum(segment.duration_sec for segment in show.produced[max(show.cursor, 0) :])

    def _add_notice(self, show: Show, reason: str, now: int) -> bool:
        if any(slot.reason == reason for slot in show.pending):
            return False
        last = show.notice_at.get(reason)
        if last is not None and now - last < NOTICE_COOLDOWN_MS:
            return False
        show.notice_at[reason] = now
        show.pending.insert(0, Slot("notice", 10, reason))  # 다음에 만들 조각으로
        return True

    def _sweep(self, now: int) -> None:
        for trip_id in [t for t, s in self.shows.items() if now - s.last_activity_at >= IDLE_TTL_MS]:
            self.end(trip_id)

    def end_all(self) -> None:
        for trip_id in list(self.shows):
            self.end(trip_id)
