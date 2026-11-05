"""WAV를 만들고 저장하는 도구. 표준 라이브러리만 쓴다(서버에 ffmpeg·numpy가 없어도 된다).

DJ 음성 파일과 곡 파일은 AudioStore 폴더에 두고 /radio/audio/{이름}으로 내준다.
방송마다 만든 파일은 방송이 끝나면 지우고, 곡 파일(track-*)은 남겨 둔다.
"""

from __future__ import annotations

import array
import io
import math
import re
import secrets
import tempfile
import wave
from pathlib import Path

MOCK_RATE = 16_000  # Mock 음성·곡. 크기를 줄이려고 Gemini(24 kHz)보다 낮게 둔다
_NAME = re.compile(r"[A-Za-z0-9_-]{1,64}\.wav")


def wav_bytes(samples: array.array, rate: int) -> bytes:
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(samples.tobytes())
    return buffer.getvalue()


def wav_seconds(data: bytes) -> float:
    with wave.open(io.BytesIO(data)) as w:
        return w.getnframes() / w.getframerate()


def tone_voice(seconds: float, rate: int = MOCK_RATE) -> array.array:
    """Mock DJ 음성: 말하는 리듬처럼 짧게 끊어지는 낮은 소리. 진짜 목소리는 아니다."""
    samples = array.array("h")
    total = int(rate * seconds)
    syllable = int(rate * 0.18)
    for n in range(total):
        pos = (n % syllable) / syllable
        envelope = math.sin(math.pi * pos) if (n // syllable) % 5 != 4 else 0.0  # 다섯 번에 한 번 쉰다
        pitch = 180 + 30 * math.sin(2 * math.pi * n / (rate * 1.3))
        samples.append(int(math.sin(2 * math.pi * pitch * n / rate) * envelope * 5000))
    return samples


def chord_music(seconds: float, root_hz: float, rate: int = MOCK_RATE) -> array.array:
    """저작권 걱정 없는 임시 음악: 부드러운 화음 네 개를 천천히 돈다."""
    progression = [(1, 5 / 4, 3 / 2), (5 / 6, 1, 5 / 4), (2 / 3, 5 / 6, 1), (3 / 4, 15 / 16, 9 / 8)]
    samples = array.array("h")
    chord_len = int(rate * 2.5)
    total = int(rate * seconds)
    for n in range(total):
        chord = progression[(n // chord_len) % len(progression)]
        t = n / rate
        pos = (n % chord_len) / chord_len
        envelope = min(1.0, pos * 6) * min(1.0, (1 - pos) * 4)
        value = sum(math.sin(2 * math.pi * root_hz * ratio * t) for ratio in chord) / len(chord)
        value += 0.3 * math.sin(2 * math.pi * root_hz * chord[0] / 2 * t)
        fade = min(1.0, n / (rate * 1.0), (total - n) / (rate * 1.0))
        samples.append(int(value * envelope * fade * 6000))
    return samples


class AudioStore:
    """음성·곡 파일 폴더. 이름은 영문·숫자·-·_ + .wav만 받는다(경로 조작 방지)."""

    def __init__(self, directory: Path | None = None) -> None:
        self.directory = directory or Path(tempfile.gettempdir()) / "seatmate-radio"
        self.directory.mkdir(parents=True, exist_ok=True)

    def put(self, data: bytes, prefix: str = "seg") -> str:
        name = f"{prefix}-{secrets.token_hex(8)}.wav"
        (self.directory / name).write_bytes(data)
        return name

    def put_named(self, name: str, data: bytes) -> str:
        if not _NAME.fullmatch(name):
            raise ValueError(f"파일 이름이 올바르지 않음: {name}")
        path = self.directory / name
        if not path.exists():
            path.write_bytes(data)
        return name

    def path(self, name: str) -> Path | None:
        if not _NAME.fullmatch(name):
            return None
        path = self.directory / name
        return path if path.is_file() else None

    def delete(self, names: list[str]) -> None:
        for name in names:
            path = self.path(name)
            if path is not None:
                path.unlink(missing_ok=True)
