"""서버에서 실제로 쓰는 앱. 환경변수와 ai/.env에서 설정을 읽는다."""

from __future__ import annotations

import logging
import os
import time
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

from fastapi import FastAPI

from ..llm import LlmClient, create_llm_client, read_llm_config
from ..radio.audio import AudioStore
from ..radio.music import MusicLibrary, load_tracks
from ..radio.planner import SIGNAL_SEC
from ..radio.producers import GeminiProducer, MockProducer, Producer
from ..radio.show import RadioService
from ..radio.stories import OnAirStories
from ..radio.tts import GeminiTts
from ..session import SessionStore
from ..time_utils import SEOUL
from .app import AppDeps, create_app


def load_env_file(path: Path) -> None:
    """KEY=VALUE 줄만 읽는다. 이미 있는 환경변수는 덮어쓰지 않는다."""
    if not path.is_file():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        value = value.split(" #", 1)[0].strip().strip('"').strip("'")
        os.environ.setdefault(key.strip(), value)


def create_app_from_env(env_file: Path | None = None) -> FastAPI:
    if env_file is not None:
        load_env_file(env_file)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")

    shared: list[LlmClient] = []

    def llm() -> LlmClient:
        # 첫 요청 때 한 번 만든다. 설정이 잘못되면 매 요청 503으로 알려 준다.
        if not shared:
            shared.append(create_llm_client(read_llm_config(os.environ)))
        return shared[0]

    return create_app(
        AppDeps(
            radio=create_radio_from_env(llm),
            sessions=SessionStore(),
            llm=llm,
            app_token=os.environ.get("APP_TOKEN") or None,
            # 배포 서버(Docker)에서는 토큰이 없으면 요청을 받지 않는다. 노트북 개발 중에는 토큰 없이 쓸 수 있다.
            require_token=os.environ.get("SEATMATE_ENV") == "production",
        )
    )


def create_radio_from_env(llm: Callable[[], LlmClient]) -> RadioService:
    """RADIO_PRODUCER: gemini(실제 대본·음성) 또는 mock(키 없이 정해진 대본과 임시 소리).

    정하지 않으면 LLM_PROVIDER=gemini일 때 gemini, 아니면 mock이다. 키가 없는 PC에서는 자동으로 mock이 된다.
    """
    mode = os.environ.get("RADIO_PRODUCER") or ("gemini" if os.environ.get("LLM_PROVIDER") == "gemini" else "mock")
    producer: Producer
    if mode == "gemini":
        key = os.environ.get("GEMINI_API_KEY")
        if not key:
            raise ValueError("RADIO_PRODUCER=gemini 인데 GEMINI_API_KEY가 없다")
        # 다른 Google Cloud 프로젝트의 키(선택). 무료 한도는 프로젝트마다라, 첫 키가 한도에 걸리면 이 키로 넘어간다.
        spare = os.environ.get("GEMINI_API_KEY_2") or os.environ.get("GEMINI_API_KEY2") or None  # 밑줄 없이 적어도 받는다
        spare_llm = None
        if spare:
            spare_client = create_llm_client(read_llm_config({**os.environ, "GEMINI_API_KEY": spare}))
            spare_llm = lambda: spare_client  # noqa: E731
            logging.getLogger("seatmate.radio").info("Gemini 키 2개(두 번째는 한도에 걸렸을 때만)")
        producer = GeminiProducer(
            llm=llm,
            tts=GeminiTts((key, spare) if spare else key),
            chunk_chars=int(os.environ.get("RADIO_TTS_CHUNK_CHARS", "0")),
            spare_llm=spare_llm,
        )
    elif mode == "mock":
        producer = MockProducer(time_scale=float(os.environ.get("RADIO_MOCK_TIME_SCALE", "0.3")))
    else:
        raise ValueError(f"RADIO_PRODUCER={mode}: gemini 또는 mock")
    logging.getLogger("seatmate.radio").info("라디오 조각 만들기: %s", mode)
    audio_dir = os.environ.get("RADIO_AUDIO_DIR")
    music_dir = Path(os.environ.get("RADIO_MUSIC_DIR") or Path(__file__).resolve().parents[2] / "music")
    store = AudioStore(Path(audio_dir) if audio_dir else None, library_dirs=(music_dir / "files",))
    onair = os.environ.get("ONAIR_URL")  # 예: http://127.0.0.1:8001 (온에어 서버). 비우면 이야기를 지어낸다
    if onair:
        logging.getLogger("seatmate.radio").info("사연 공급원: 온에어 %s", onair)
    clock_start = os.environ.get("RADIO_CLOCK_START")
    if clock_start:
        logging.getLogger("seatmate.radio").info("라디오 시계: %s부터 흐름(시연 녹음용)", clock_start)
    library = MusicLibrary.placeholder(
        store, seconds=float(os.environ.get("RADIO_MOCK_SONG_SEC", "12")), signal_seconds=SIGNAL_SEC
    )
    songs = load_tracks(music_dir / "tracks.json", music_dir / "files")
    if songs:
        logging.getLogger("seatmate.radio").info("곡: %s의 실제 곡 %d개", music_dir, len(songs))
    else:
        logging.getLogger("seatmate.radio").info("곡: 임시 곡(실제 곡은 scripts/fetch_music.py로 받는다)")
    return RadioService(
        producer=producer,
        stories=OnAirStories(onair) if onair else None,
        store=store,
        library=library.with_songs(songs),
        # 앞에 쌓인 소리가 이보다 적어지면 다음 멘트를 만든다(멘트를 나가기 직전 상황으로 만들기 위해)
        lead_sec=float(os.environ.get("RADIO_LEAD_SEC", "90")),
        **({"now": shifted_clock(clock_start)} if clock_start else {}),
    )


def shifted_clock(start: str, real_ms: Callable[[], int] = lambda: int(time.time() * 1000)) -> Callable[[], int]:
    """RADIO_CLOCK_START(예: 2026-11-06T18:40, 한국 시간)부터 실제 시간과 같은 빠르기로 흐르는 시계.

    시연 녹음에서 "금요일 저녁 퇴근길"처럼 요일·시간대를 정해 두려고 쓴다. 비우면 실제 시각을 쓴다.
    """
    moment = datetime.fromisoformat(start)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=SEOUL)
    offset = int(moment.timestamp() * 1000) - real_ms()
    return lambda: real_ms() + offset
