"""곡 목록과 곡 고르기.

실제 곡은 music/tracks.json에 적은 CC0 곡(Free Music Archive)이다. 파일은 scripts/fetch_music.py로 music/files/에 받는다.
파일이 없으면 코드로 만든 임시 곡을 쓴다. 시그널과 멘트 밑 배경음은 늘 코드로 만든 소리를 쓴다(우리 것이라 권리 걱정이 없다).
DJ는 곡 목록에 있는 제목과 아티스트만 말한다.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from pathlib import Path

from .audio import _NAME, MOCK_RATE, AudioStore, placeholder_music, wav_bytes

logger = logging.getLogger("seatmate.radio.music")


@dataclass(frozen=True)
class Track:
    id: str
    title: str
    tags: tuple[str, ...]
    file: str
    duration_sec: float
    artist: str | None = None  # 앱 크레딧에 쓰는 이름
    spoken_artist: str | None = None  # DJ가 소개할 때 읽는 이름(예: HoliznaCC0 → 홀리즈나)
    license: str | None = None  # 예: CC0-1.0
    source_url: str | None = None


def load_tracks(manifest: Path, files_dir: Path) -> list[Track]:
    """곡 목록 파일에서 파일이 실제로 있는 곡만 읽는다. 형식이 틀린 곡은 건너뛴다."""
    try:
        items = json.loads(manifest.read_text(encoding="utf-8")).get("tracks", [])
    except (OSError, ValueError) as error:
        logger.warning("곡 목록을 읽지 못함 %s: %s", manifest, type(error).__name__)
        return []
    tracks = []
    for item in items if isinstance(items, list) else []:
        try:
            track = Track(
                id=str(item["id"]),
                title=str(item["title"]),
                tags=tuple(str(tag) for tag in item["tags"]),
                file=str(item["file"]),
                duration_sec=float(item["durationSec"]),
                artist=item.get("artist"),
                spoken_artist=item.get("spokenArtist") or item.get("artist"),
                license=item.get("license"),
                source_url=item.get("sourceUrl"),
            )
        except (KeyError, TypeError, ValueError):
            logger.warning("곡 목록 형식이 틀린 항목을 건너뜀: %r", item.get("id") if isinstance(item, dict) else item)
            continue
        if _NAME.fullmatch(track.file) and (files_dir / track.file).is_file():
            tracks.append(track)
    return tracks


# 임시 곡: (id, 제목, 태그, 으뜸음 Hz, 빠르기 BPM, 화음 진행, 음이 잦아드는 시간 초)
_PLACEHOLDERS = [
    ("calm-01", "잔잔한 퇴근길", ("calm", "evening"), 196.0, 76, ("I", "V", "vi", "IV"), 0.5),
    ("calm-02", "늦은 오후", ("calm",), 220.0, 72, ("I", "vi", "IV", "V"), 0.5),
    ("rain-01", "창밖의 비", ("rain", "calm"), 174.6, 68, ("vi", "IV", "I", "V"), 0.6),
    ("rain-02", "빗길 드라이브", ("rain",), 207.7, 80, ("I", "IV", "vi", "V"), 0.5),
    ("bright-01", "아침 출근", ("bright", "morning"), 261.6, 104, ("I", "V", "vi", "IV"), 0.35),
    ("bright-02", "가벼운 발걸음", ("bright",), 246.9, 96, ("I", "IV", "V", "IV"), 0.35),
    ("night-01", "새벽 세 시", ("night", "calm"), 164.8, 62, ("I", "iii", "IV", "I"), 0.6),
]
MUSIC_VERSION = "v2"  # 임시 곡 소리를 바꾸면 올린다(예전 파일을 다시 쓰지 않게)


class MusicLibrary:
    def __init__(self, tracks: list[Track], signal: Track | None = None, bed: Track | None = None) -> None:
        if not tracks:
            raise ValueError("곡 목록이 비어 있음")
        self.tracks = tracks
        self.signal = signal  # 방송을 여는 짧은 시그널 음악. 없으면 곡 목록에서 고른다
        self.bed = bed  # 멘트 밑에 작게 까는 배경음. 없으면 잔잔한 곡을 고른다

    def with_songs(self, songs: list[Track]) -> MusicLibrary:
        """곡만 바꾸고 시그널·배경음은 그대로 둔다(실제 곡을 넣을 때)."""
        return MusicLibrary(songs, self.signal, self.bed) if songs else self

    @classmethod
    def placeholder(cls, store: AudioStore, seconds: float = 12.0, signal_seconds: float | None = None) -> MusicLibrary:
        """시연·개발용 임시 곡과 시그널. 파일은 한 번만 만든다. signal_seconds를 비우면 곡과 같은 길이로 만든다."""
        signal_seconds = seconds if signal_seconds is None else signal_seconds
        signal_name = f"track-signal-01-{MUSIC_VERSION}-{int(signal_seconds * 10)}.wav"
        if store.path(signal_name) is None:
            jingle = placeholder_music(signal_seconds, 261.6, bpm=92, progression=("I", "IV", "V", "I"), decay_sec=0.4)
            store.put_named(signal_name, wav_bytes(jingle, MOCK_RATE))
        signal = Track("signal-01", "시그널", ("signal",), signal_name, signal_seconds)
        tracks = []
        for track_id, title, tags, root, bpm, progression, decay in _PLACEHOLDERS:
            name = f"track-{track_id}-{MUSIC_VERSION}-{int(seconds * 10)}.wav"
            if store.path(name) is None:  # 만드는 데 시간이 걸려서 이미 있으면 다시 만들지 않는다
                music = placeholder_music(seconds, root, bpm=bpm, progression=progression, decay_sec=decay, rate=MOCK_RATE)
                store.put_named(name, wav_bytes(music, MOCK_RATE))
            tracks.append(Track(track_id, title, tags, name, seconds))
        return cls(tracks, signal, bed=tracks[0])  # 배경음은 잔잔한 퇴근길(calm)

    def pick(self, wanted: tuple[str, ...], played: set[str]) -> Track:
        """원하는 태그가 맞는 곡부터. wanted는 중요한 순서다(예: 비 > 시간대).

        이번 방송에서 이미 튼 곡은 다 돌기 전까지 다시 고르지 않는다.
        """
        weights = {tag: len(wanted) - i for i, tag in enumerate(wanted)}
        fresh = [t for t in self.tracks if t.id not in played] or self.tracks
        return max(fresh, key=lambda t: (sum(weights.get(tag, 0) for tag in t.tags), -fresh.index(t)))
