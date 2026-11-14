"""Gemini 음성 합성(Interactions API). DJ 멘트를 WAV로 만든다.

요청 형식은 시제품(prototype/radio_demo.py)에서 확인한 것과 같다. 기본 출력은 24 kHz, mono, 16-bit WAV다.
- 바쁨(503)이나 분당 한도(429)면 잠깐 기다렸다가 다시 시도한다.
- **하루 한도(429, "per day")면 기다려도 소용없으니 그 모델은 한동안 쓰지 않고 바로 다음 모델로 넘어간다.**
  무료 등급은 모델마다 하루 10번이다(2026-11-05 오류 메시지로 확인). 한도는 키가 아니라 Google Cloud 프로젝트마다 매겨진다.
- 키를 여러 개 주면(다른 프로젝트의 키) 첫 키의 모델이 모두 한도에 걸린 뒤 다음 키로 넘어간다. 로그에는 키 순번만 남긴다.
"""

from __future__ import annotations

import array
import asyncio
import base64
import logging
import re
import time
from collections.abc import Callable

import httpx

from .audio import wav_bytes

logger = logging.getLogger("seatmate.radio.tts")

URL = "https://generativelanguage.googleapis.com/v1beta/interactions"
MODELS = ("gemini-3.8-flash-tts", "gemini-3.8-flash-lite-tts")
RATE = 24_000
_RETRY_STATUS = {429, 500, 502, 503, 504}
_RETRY_IN = re.compile(r"retry in (?:(\d+)h)?(?:(\d+)m)?(?:([\d.]+)s)?")
DAILY_LIMIT_PAUSE_SEC = 3600  # 하루 한도에 걸렸는데 다시 쓸 시각을 모를 때


class TtsError(RuntimeError):
    pass


class GeminiTts:
    def __init__(
        self,
        api_key: str | tuple[str, ...],
        *,
        models: tuple[str, ...] = MODELS,
        http: httpx.AsyncClient | None = None,
        max_concurrency: int = 3,
        retries: int = 3,
        backoff_sec: float = 2.0,
        timeout_sec: float = 60.0,
    ) -> None:
        self._keys = (api_key,) if isinstance(api_key, str) else tuple(api_key)
        self._models = models
        self._http = http or httpx.AsyncClient(timeout=timeout_sec)
        self._limit = asyncio.Semaphore(max_concurrency)
        self._retries = retries
        self._backoff = backoff_sec
        self._paused_until: dict[tuple[int, str], float] = {}  # 하루 한도에 걸린 (키 순번, 모델) → 다시 써 볼 시각(monotonic)

    async def synthesize(self, text: str, voice: str, style: str | None = None) -> bytes:
        return await self._run(lambda model: _body(model, text, voice, style))

    async def synthesize_dialogue(
        self, turns: list[tuple[str, str]], voices: dict[str, str], styles: dict[str, str] | None = None
    ) -> bytes:
        """두 사람이 주고받는 말을 요청 한 번으로 합성한다(최대 2명). 2인 토크가 차례마다 합성하면 한도가 금방 바닥난다."""
        speakers = sorted({speaker for speaker, _ in turns})
        if len(speakers) > 2:
            raise TtsError("한 번에 합성할 수 있는 화자는 2명까지")
        return await self._run(lambda model: _dialogue_body(model, turns, {s: voices[s] for s in speakers}, styles or {}))

    async def _run(self, body_for: Callable[[str], dict]) -> bytes:
        async with self._limit:
            for key_index, model in ((k, m) for k in range(len(self._keys)) for m in self._models):
                if time.monotonic() < self._paused_until.get((key_index, model), 0):
                    continue
                key = self._keys[key_index]
                for attempt in range(self._retries):
                    try:
                        response = await self._http.post(URL, headers={"x-goog-api-key": key}, json=body_for(model))
                    except httpx.HTTPError as error:
                        logger.warning("음성 합성 연결 실패(%s): %s", model, type(error).__name__)
                        await asyncio.sleep(self._backoff * (attempt + 1))
                        continue
                    if response.status_code == 200:
                        audio = _audio(response.json())
                        if audio is not None:
                            return audio
                        logger.warning("음성 합성 응답에 오디오가 없음(%s)", model)
                        break
                    if response.status_code == 429 and "per day" in response.text:
                        pause = _retry_in(response.text) or DAILY_LIMIT_PAUSE_SEC
                        self._paused_until[(key_index, model)] = time.monotonic() + pause
                        logger.warning(
                            "음성 합성 하루 한도(키 %d/%d, %s). %d분 동안 쓰지 않음",
                            key_index + 1,
                            len(self._keys),
                            model,
                            pause // 60,
                        )
                        break
                    if response.status_code not in _RETRY_STATUS:
                        logger.warning("음성 합성 거절 %s(%s)", response.status_code, model)
                        break
                    await asyncio.sleep(self._backoff * (attempt + 1))
        raise TtsError("음성 합성 실패")


def _body(model: str, text: str, voice: str, style: str | None) -> dict:
    content: dict = {"type": "text", "text": text}
    if style:
        content["annotations"] = [{"type": "speech_metadata", "style": style}]
    return {
        "model": model,
        "input": [{"type": "user_input", "content": [content]}],
        "response_format": {"type": "audio"},
        "generation_config": {"speech_config": [{"voice": voice}]},
    }


def _dialogue_body(model: str, turns: list[tuple[str, str]], voices: dict[str, str], styles: dict[str, str]) -> dict:
    """차례마다 content 하나, 화자는 annotations의 speaker로 적는다(본문에 "A:"를 붙이지 않는다)."""
    content = []
    for speaker, text in turns:
        note: dict = {"type": "speech_metadata", "speaker": speaker}
        if styles.get(speaker):
            note["style"] = styles[speaker]
        content.append({"type": "text", "text": text, "annotations": [note]})
    return {
        "model": model,
        "input": [{"type": "user_input", "content": content}],
        "response_format": {"type": "audio"},
        "generation_config": {"speech_config": {"speakers": [{"speaker": s, "voice": v} for s, v in voices.items()]}},
    }


def _audio(payload: dict) -> bytes | None:
    """steps[].content[]에서 마지막 오디오를 꺼낸다. 헤더 없는 PCM이 오면 WAV로 감싼다."""
    clips = [
        item
        for step in payload.get("steps", [])
        if step.get("type") == "model_output"
        for item in step.get("content", [])
        if item.get("type") == "audio" and item.get("data")
    ]
    if not clips:
        return None
    raw = base64.b64decode(clips[-1]["data"])
    if raw[:4] == b"RIFF":
        return raw
    samples = array.array("h")
    samples.frombytes(raw[: len(raw) // 2 * 2])
    return wav_bytes(samples, RATE)


def _retry_in(text: str) -> int | None:
    """오류 메시지의 "retry in 1h2m4s"를 초로 바꾼다."""
    match = _RETRY_IN.search(text)
    if not match or not any(match.groups()):
        return None
    hours, minutes, seconds = (float(part) if part else 0.0 for part in match.groups())
    return int(hours * 3600 + minutes * 60 + seconds)
