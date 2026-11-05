"""곡 목록과 곡 고르기.

실제 곡은 팀이 AI 음악으로 20~30곡을 만든 뒤 넣는다(radio-plan.md 6장). 그때까지는 코드로 만든 임시 음악을 쓴다.
DJ는 곡 목록에 있는 제목만 말한다.
"""

from __future__ import annotations

from dataclasses import dataclass

from .audio import AudioStore, chord_music, wav_bytes


@dataclass(frozen=True)
class Track:
    id: str
    title: str
    tags: tuple[str, ...]
    file: str
    duration_sec: float


# 임시 곡: (id, 제목, 태그, 바탕음 Hz)
_PLACEHOLDERS = [
    ("calm-01", "잔잔한 퇴근길", ("calm", "evening"), 196.0),
    ("calm-02", "늦은 오후", ("calm",), 220.0),
    ("rain-01", "창밖의 비", ("rain", "calm"), 174.6),
    ("rain-02", "빗길 드라이브", ("rain",), 207.7),
    ("bright-01", "아침 출근", ("bright", "morning"), 261.6),
    ("bright-02", "가벼운 발걸음", ("bright",), 246.9),
    ("night-01", "새벽 세 시", ("night", "calm"), 164.8),
]


class MusicLibrary:
    def __init__(self, tracks: list[Track]) -> None:
        if not tracks:
            raise ValueError("곡 목록이 비어 있음")
        self.tracks = tracks

    @classmethod
    def placeholder(cls, store: AudioStore, seconds: float = 12.0) -> MusicLibrary:
        """시연·개발용 임시 곡. 파일은 한 번만 만든다."""
        tracks = []
        for track_id, title, tags, root in _PLACEHOLDERS:
            name = f"track-{track_id}-{int(seconds * 10)}.wav"
            if store.path(name) is None:  # 만드는 데 시간이 걸려서 이미 있으면 다시 만들지 않는다
                store.put_named(name, wav_bytes(chord_music(seconds, root), 16_000))
            tracks.append(Track(track_id, title, tags, name, seconds))
        return cls(tracks)

    def pick(self, wanted: tuple[str, ...], played: set[str]) -> Track:
        """원하는 태그가 맞는 곡부터. wanted는 중요한 순서다(예: 비 > 시간대).

        이번 방송에서 이미 튼 곡은 다 돌기 전까지 다시 고르지 않는다.
        """
        weights = {tag: len(wanted) - i for i, tag in enumerate(wanted)}
        fresh = [t for t in self.tracks if t.id not in played] or self.tracks
        return max(fresh, key=lambda t: (sum(weights.get(tag, 0) for tag in t.tags), -fresh.index(t)))
