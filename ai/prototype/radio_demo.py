"""개인화 라디오 시제품: 설정과 운행 정보로 방송 한 편(WAV)을 만든다.

편성표(코드) → 대본(Gemini, JSON) → DJ 음성(Gemini TTS) → 임시 음악과 이어 붙이기.
실제 서비스에서는 조각을 하나씩 미리 만들어 앱이 차례로 재생하지만, 여기서는 한 파일로 이어 붙여
대본 품질·목소리·분량 맞추기를 귀로 확인하는 것이 목적이다.

사용: .venv/bin/python prototype/radio_demo.py <출력 폴더>   (ai/.env의 GEMINI_API_KEY 사용, 키는 출력하지 않음)
"""

from __future__ import annotations

import array
import asyncio
import base64
import io
import json
import math
import os
import sys
import time
import wave
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from seatmate.api.server import load_env_file  # noqa: E402
from seatmate.llm import LlmRequest, create_llm_client, read_llm_config  # noqa: E402
from seatmate.llm.validate import is_plain_object  # noqa: E402
from seatmate.time_utils import seoul_date_time  # noqa: E402

RATE = 24_000  # Gemini TTS 기본 출력: 24 kHz, mono, 16-bit PCM
TTS_MODEL = "gemini-3.8-flash-tts"
TTS_URL = "https://generativelanguage.googleapis.com/v1beta/interactions"
CHARS_PER_SECOND = 5  # 한국어 음성 합성 대략 1분에 300자

# ---------- 설정 ----------

DJ_TYPES = {
    "warm_counsel": {
        "name": "다정한 상담 DJ",
        "voice": "Sulafat",
        "style": "warm, gentle late-night Korean radio host, slow and calm",
        "persona": "낮고 차분한 목소리로 천천히 말한다. 청취자의 고민을 판단하지 않고 들어 주며, 짧은 문장으로 위로한다. 과장된 감탄사는 쓰지 않는다.",
    },
    "late_night": {
        "name": "심야 감성 DJ",
        "voice": "Gacrux",
        "style": "mature, unhurried Korean night radio host, nostalgic",
        "persona": "담담하게 음악과 지난 이야기를 들려준다. 말수가 적고 여운을 남긴다.",
    },
    "quick_brief": {
        "name": "시원한 정리 DJ",
        "voice": "Charon",
        "style": "clear, brisk Korean radio host, confident",
        "persona": "핵심을 빠르고 시원하게 정리한다. 군더더기 없이 말하고, 끝에 한 줄로 요약한다.",
    },
}

TOPICS = {
    "stock": "주식과 투자. 투자 습관, 경제 상식, 투자자의 마음가짐. 특정 종목 추천, 매수·매도 조언, 주가 숫자는 말하지 않는다.",
    "love": "연애와 관계. 설렘, 다툼, 거리 두기 같은 누구나 겪는 이야기. 특정 실존 인물은 등장하지 않는다.",
    "idol": "아이돌을 좋아하는 팬의 이야기. 덕질, 티켓팅, 팬 사이의 우정. 실존 아이돌의 이름이나 지어낸 일화는 쓰지 않는다.",
    "society": "사회·생활 이슈. 물가, 집값, 출퇴근, 세대 차이처럼 누구나 겪는 문제. 정당·정치인·선거는 다루지 않고 한쪽 편을 들지 않는다.",
}

# ---------- 편성표 ----------


@dataclass(frozen=True)
class Slot:
    kind: str  # opening | story | talk | closing | song
    seconds: int


def plan_show(song_seconds: int) -> list[Slot]:
    """10분 운행 기준 큐시트. 시제품이라 노래는 짧게 줄인다."""
    return [
        Slot("opening", 30),
        Slot("song", song_seconds),
        Slot("story", 80),
        Slot("song", song_seconds),
        Slot("talk", 45),
        Slot("closing", 20),
    ]


SCRIPT_SYSTEM = """너는 한국 라디오 방송의 대본 작가다. 한 명의 운전자만을 위한 개인 라디오 대본을 쓴다.

지킬 것
- DJ의 말투와 성격을 끝까지 유지한다. 실존 방송인의 이름, 유행어, 말버릇은 쓰지 않는다.
- 해요체로 쓴다. 귀로 듣는 대본이라 문장은 짧게, 괄호·목록·이모지는 쓰지 않는다.
- 각 코너는 정해진 글자 수(chars)에 맞춘다. 많아도 10%를 넘기지 않는다.
- 이야기(story)는 지어낸 이야기다. 실제 청취자가 보낸 사연이라고 말하지 않는다. "오늘의 이야기 한 편 들려드릴게요"처럼 소개한다.
- 주제 규칙을 지킨다. 투자 조언, 정치적 편들기, 실존 인물에 대한 지어낸 이야기는 쓰지 않는다.
- 상황(situation)을 자연스럽게 녹인다. 비가 오면 비 이야기를, 도착이 가까우면 마무리 인사를. 길 안내는 하지 않는다.
- 노래 앞 코너는 다음 곡으로 넘어가는 한마디로 끝낸다. 곡 제목이나 가수 이름은 지어내지 않는다.
- 사실을 지어내지 않는다. 날짜, 숫자, 뉴스는 데이터에 있는 것만 쓴다."""

SCRIPT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "segments": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"kind": {"type": "string"}, "text": {"type": "string"}},
                "required": ["kind", "text"],
            },
        }
    },
    "required": ["segments"],
}


def parse_script(value: Any) -> list[dict[str, str]] | None:
    if not is_plain_object(value) or not isinstance(value.get("segments"), list):
        return None
    segments = [s for s in value["segments"] if is_plain_object(s) and isinstance(s.get("text"), str) and s["text"].strip()]
    return segments or None


# ---------- 오디오 (표준 라이브러리만 사용) ----------


def silence(seconds: float) -> array.array:
    return array.array("h", bytes(int(RATE * seconds) * 2))


def placeholder_song(seconds: float, root_hz: float) -> array.array:
    """저작권 걱정 없는 임시 음악: 부드러운 화음 네 개를 천천히 돈다."""
    progression = [(1, 5 / 4, 3 / 2), (5 / 6 * 1.0, 1, 5 / 4), (2 / 3 * 1.0, 5 / 6, 1), (3 / 4, 15 / 16, 9 / 8)]
    samples = array.array("h")
    chord_len = int(RATE * 2.5)
    total = int(RATE * seconds)
    for n in range(total):
        chord = progression[(n // chord_len) % len(progression)]
        t = n / RATE
        pos = (n % chord_len) / chord_len
        envelope = min(1.0, pos * 6) * min(1.0, (1 - pos) * 4)
        value = sum(math.sin(2 * math.pi * root_hz * ratio * t) for ratio in chord) / len(chord)
        value += 0.3 * math.sin(2 * math.pi * root_hz * chord[0] / 2 * t)  # 낮은 음
        fade = min(1.0, n / (RATE * 1.5), (total - n) / (RATE * 1.5))
        samples.append(int(value * envelope * fade * 6000))
    return samples


def wav_to_samples(raw: bytes) -> array.array:
    with wave.open(io.BytesIO(raw)) as w:
        assert w.getframerate() == RATE and w.getnchannels() == 1 and w.getsampwidth() == 2, "예상과 다른 오디오 형식"
        data = array.array("h")
        data.frombytes(w.readframes(w.getnframes()))
        return data


def mix_under(voice: array.array, bed: array.array, bed_gain: float) -> array.array:
    """DJ 목소리 아래에 배경음악을 작게 깐다."""
    out = array.array("h", voice)
    for i in range(len(out)):
        mixed = out[i] + int(bed[i % len(bed)] * bed_gain)
        out[i] = max(-32768, min(32767, mixed))
    return out


# ---------- Gemini TTS ----------


async def synthesize(client: httpx.AsyncClient, key: str, text: str, voice: str, style: str) -> tuple[array.array, int]:
    body = {
        "model": TTS_MODEL,
        "input": [
            {
                "type": "user_input",
                "content": [{"type": "text", "text": text, "annotations": [{"type": "speech_metadata", "style": style}]}],
            }
        ],
        "response_format": {"type": "audio"},
        "generation_config": {"speech_config": [{"voice": voice}]},
    }
    started = time.perf_counter()
    # 무료 키는 503(바쁨)·429(한도)가 종종 난다. 잠깐 기다렸다가 몇 번 더 시도한다.
    for attempt in range(5):
        response = await client.post(TTS_URL, headers={"x-goog-api-key": key}, json=body, timeout=180)
        if response.status_code not in (429, 500, 502, 503, 504):
            break
        wait = 5 * (attempt + 1)
        print(f"    음성 합성 {response.status_code}, {wait}초 뒤 다시 시도")
        await asyncio.sleep(wait)
    response.raise_for_status()
    steps = response.json().get("steps", [])
    audio = [c for s in steps if s.get("type") == "model_output" for c in s.get("content", []) if c.get("type") == "audio"]
    return wav_to_samples(base64.b64decode(audio[-1]["data"])), round((time.perf_counter() - started) * 1000)


# ---------- 방송 만들기 ----------


async def write_script(
    dj: dict[str, str], topic: str, situation: dict[str, Any], slots: list[Slot], talk_slots: list[Slot], now_ms: int
) -> list[dict[str, str]]:
    """대본은 품질이 중요해서 정확성 우선 모델(summary)부터 쓰고, 서버가 바쁘면 빠른 모델(realtime)로 바꾼다."""
    env = {**os.environ, "LLM_TIMEOUT_MS_REALTIME": "60000", "LLM_FIRST_CHUNK_MS_REALTIME": "60000", "LLM_HEDGE_MS_REALTIME": "0"}
    llm = create_llm_client(read_llm_config(env))
    data = {
        "dj": {"name": dj["name"], "persona": dj["persona"]},
        "topic": TOPICS[topic],
        "now": seoul_date_time(now_ms),
        "situation": situation,
        "segments": [{"kind": s.kind, "chars": s.seconds * CHARS_PER_SECOND} for s in talk_slots],
        "flow": [s.kind for s in slots],
    }
    for task in ("summary", "summary", "realtime", "realtime"):
        started = time.perf_counter()
        result = await llm.generate(
            LlmRequest(
                task=task,  # type: ignore[arg-type]
                system=SCRIPT_SYSTEM,
                data=data,
                response_schema=SCRIPT_SCHEMA,
                parse=parse_script,
                mock=lambda: None,
                max_output_tokens=4096,
            )
        )
        took = round((time.perf_counter() - started) * 1000)
        if result.ok:
            print(f"대본 {took}ms ({result.model}), 코너 {len(result.value)}개 ({dj['name']}, {topic})")  # type: ignore[union-attr]
            return result.value  # type: ignore[union-attr,return-value]
        print(f"  대본 실패 {result.error} ({result.model}, {took}ms), 다시 시도")  # type: ignore[union-attr]
        await asyncio.sleep(5)
    raise SystemExit("대본 생성 실패: Gemini가 계속 응답하지 않음")


async def make_show(out_dir: Path, topic: str, dj_key: str, situation: dict[str, Any], song_seconds: int) -> None:
    dj = DJ_TYPES[dj_key]
    slots = plan_show(song_seconds)
    talk_slots = [s for s in slots if s.kind != "song"]
    now_ms = int(time.time() * 1000)

    name = f"radio-{topic}-{dj_key}"
    script_path = out_dir / f"{name}.script.json"
    out_dir.mkdir(parents=True, exist_ok=True)
    if script_path.exists() and os.environ.get("RADIO_NEW_SCRIPT") != "1":
        # 음성 합성만 다시 할 때 대본을 새로 만들지 않는다.
        script = json.loads(script_path.read_text(encoding="utf-8"))
        print(f"저장된 대본 사용: {script_path.name}")
    else:
        script = await write_script(dj, topic, situation, slots, talk_slots, now_ms)
        script_path.write_text(json.dumps(script, ensure_ascii=False, indent=2), encoding="utf-8")

    key = os.environ["GEMINI_API_KEY"]
    bed = placeholder_song(12, 196.0)
    timeline = [placeholder_song(4, 262.0)]  # 시그널 음악
    lines: list[str] = []
    async with httpx.AsyncClient() as client:
        talk_iter = iter(script)
        for slot in slots:
            if slot.kind == "song":
                timeline.append(silence(0.4))
                timeline.append(placeholder_song(slot.seconds, 220.0 if len(timeline) % 2 else 247.0))
                timeline.append(silence(0.4))
                lines.append(f"[노래 {slot.seconds}초 · 임시 음악]")
                continue
            segment = next(talk_iter, None)
            if segment is None:
                break
            voice, ms = await synthesize(client, key, segment["text"], dj["voice"], dj["style"])
            seconds = len(voice) / RATE
            timeline.append(mix_under(voice, bed, 0.18))
            lines.append(
                f"[{slot.kind} · 목표 {slot.seconds}초 · 실제 {seconds:.0f}초 · {len(segment['text'])}자 · 합성 {ms}ms]\n{segment['text']}"
            )
            print(f"  {slot.kind}: {len(segment['text'])}자 → {seconds:.0f}초 (합성 {ms}ms)")
    timeline.append(placeholder_song(4, 262.0))

    total = array.array("h")
    for part in timeline:
        total.extend(part)
    with wave.open(str(out_dir / f"{name}.wav"), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(total.tobytes())
    (out_dir / f"{name}.txt").write_text("\n\n".join(lines), encoding="utf-8")
    print(f"완성: {out_dir / name}.wav ({len(total) / RATE / 60:.1f}분), 대본: {name}.txt")


def main() -> None:
    load_env_file(Path(__file__).resolve().parents[1] / ".env")
    out_dir = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("prototype/out")
    topic = os.environ.get("RADIO_TOPIC", "stock")
    dj_key = os.environ.get("RADIO_DJ", "warm_counsel")
    situation = json.loads(
        os.environ.get(
            "RADIO_SITUATION",
            json.dumps(
                {"remainingMin": 10, "destination": "집", "region": "강남구 역삼동", "raining": True, "passengers": 1},
                ensure_ascii=False,
            ),
        )
    )
    asyncio.run(make_show(out_dir, topic, dj_key, situation, song_seconds=int(os.environ.get("RADIO_SONG_SECONDS", "15"))))


if __name__ == "__main__":
    main()
