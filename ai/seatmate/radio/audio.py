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
_NAME = re.compile(r"[A-Za-z0-9_-]{1,64}\.(?:wav|mp3)")
MEDIA_TYPES = {".wav": "audio/wav", ".mp3": "audio/mpeg"}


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


# 장조 화음(으뜸음에서 몇 반음 위인지). 5도 위 화음부터는 한 옥타브 내려 음역을 좁게 둔다.
CHORDS = {
    "I": (0, 4, 7),
    "ii": (2, 5, 9),
    "iii": (4, 7, 11),
    "IV": (5, 9, 12),
    "V": (-5, -1, 2),
    "vi": (-3, 0, 4),
}
_ARPEGGIO = (0, 1, 2, 3, 2, 1, 3, 1)  # 화음 세 음과 맨 아래 음의 한 옥타브 위(3)를 8분음표로 오르내린다
_ACCENTS = (1.0, 0.7, 0.8, 0.75, 0.9, 0.7, 0.8, 0.7)


def placeholder_music(
    seconds: float,
    root_hz: float,
    *,
    bpm: float = 76,
    progression: tuple[str, ...] = ("I", "V", "vi", "IV"),
    decay_sec: float = 0.45,
    rate: int = MOCK_RATE,
) -> array.array:
    """저작권 걱정 없는 임시 음악: 장조 화음을 오르골처럼 짧게 튕기는 아르페지오와 부드러운 베이스.

    길게 끄는 화음(사인파를 계속 울리는 소리)은 어둡고 무섭게 들려서 쓰지 않는다. 음마다 바로 울리고 금방 잦아든다.
    한 바퀴(화음 수 × 8분음표 8개)만 만들고 이어 붙인다. 긴 곡도 금방 만들어진다.
    """
    total = int(rate * seconds)
    if total <= 0:
        return array.array("h")
    eighth = 60 / bpm / 2
    cycle = int(rate * eighth * 8 * len(progression))
    loops = total > cycle
    span = cycle if loops else total
    buffer = [0.0] * span

    def note(start: int, freq: float, amp: float, length_sec: float, decay: float, attack_sec: float, bright: float) -> None:
        step = 2 * math.pi * freq / rate
        fade = math.exp(-1 / (decay * rate))  # 한 샘플마다 줄어드는 비율
        fade2 = fade * fade  # 배음은 두 배 빨리 사라져 소리가 금방 부드러워진다
        attack = max(1, int(attack_sec * rate))
        env, env2 = amp, amp * bright
        for k in range(int(length_sec * rate)):
            index = start + k
            if index >= span:
                if not loops:
                    return
                index -= span  # 한 바퀴 끝을 넘친 울림은 앞으로 돌려 이어 붙인 곳이 매끄럽게
                if index >= span:
                    return
            rise = k / attack if k < attack else 1.0
            phase = step * k
            buffer[index] += rise * (env * math.sin(phase) + env2 * math.sin(2 * phase))
            env *= fade
            env2 *= fade2

    melody_hz = root_hz * 2
    for c, name in enumerate(progression):
        chord = CHORDS[name]
        tones = (*chord, chord[0] + 12)
        chord_start = int(rate * eighth * 8 * c)
        if chord_start >= span:
            break
        for beat in (0, 4):  # 베이스는 한 화음에 두 번
            bass_hz = root_hz / 2 * 2 ** ((chord[0] % 12) / 12)
            note(chord_start + int(rate * eighth * beat), bass_hz, 0.32, eighth * 4, 0.9, 0.015, 0.5)
        for i, tone in enumerate(_ARPEGGIO):
            freq = melody_hz * 2 ** (tones[tone] / 12)
            note(chord_start + int(rate * eighth * i), freq, 0.26 * _ACCENTS[i], decay_sec * 3.5, decay_sec, 0.004, 0.25)

    peak = max(1e-9, max(abs(v) for v in buffer))
    scale = 11_000 / peak
    fade_in, fade_out = int(rate * 0.6), int(rate * 1.5)
    samples = array.array("h")
    for n in range(total):
        edge = min(1.0, n / fade_in if fade_in else 1.0, (total - n) / fade_out if fade_out else 1.0)
        samples.append(int(buffer[n % span] * scale * edge))
    return samples


class AudioStore:
    """음성·곡 파일 폴더. 이름은 영문·숫자·-·_ + .wav/.mp3만 받는다(경로 조작 방지).

    library_dirs는 실제 곡 파일 폴더(music/files)다. 읽기만 하고 지우지 않는다.
    """

    def __init__(self, directory: Path | None = None, library_dirs: tuple[Path, ...] = ()) -> None:
        self.directory = directory or Path(tempfile.gettempdir()) / "seatmate-radio"
        self.directory.mkdir(parents=True, exist_ok=True)
        self.library_dirs = library_dirs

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
        for directory in (self.directory, *self.library_dirs):
            path = directory / name
            if path.is_file():
                return path
        return None

    def delete(self, names: list[str]) -> None:
        """방송이 만든 파일만 지운다(곡 폴더의 파일은 건드리지 않는다)."""
        for name in names:
            if _NAME.fullmatch(name):
                (self.directory / name).unlink(missing_ok=True)
