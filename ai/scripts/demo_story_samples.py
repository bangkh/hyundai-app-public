"""같은 온에어 사연과 운행 상황으로 1인·2인 DJ 사연 코너를 생성한다.

결과는 콘텐츠 청취 샘플이다. D의 재생 정책이나 앱 플레이어를 시연·검증하지 않는다.
사용: .venv/bin/python scripts/demo_story_samples.py --onair-url http://127.0.0.1:18731 --out prototype/out/demo-story
      [--topic 직장] [--story-id script-s05]
기존 설정 로더로 ai/.env의 Gemini 설정을 사용한다. 키와 원본 환경변수 값은 출력하지 않는다.
"""

from __future__ import annotations

import argparse
import asyncio
import io
import json
import os
import sys
import wave
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx

AI_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(AI_DIR))

from seatmate.api.server import load_env_file  # noqa: E402
from seatmate.llm import GeminiClient, LlmConfigError, read_llm_config  # noqa: E402
from seatmate.radio.catalog import DJ_TYPES, TOPICS  # noqa: E402
from seatmate.radio.producers import GeminiProducer, ScriptRequest  # noqa: E402
from seatmate.radio.stories import parse_story  # noqa: E402
from seatmate.radio.tts import GeminiTts  # noqa: E402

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
WHEN = datetime(2026, 11, 6, 18, 40, tzinfo=ZoneInfo("Asia/Seoul"))


class TrackedProducer(GeminiProducer):
    """모델 호출이 전부 실패한 뒤 고정 소개로 대체된 경우 성공으로 기록하지 않는다."""

    generation_ok = False

    async def _generate(self, request):
        result = await super()._generate(request)
        self.generation_ok |= result.ok
        return result


def join_wavs(clips: list[bytes]) -> tuple[bytes, float]:
    """유효한 유성 WAV를 순서대로 붙인다. 누락·무음·불일치는 실패로 처리한다."""
    if not clips:
        raise ValueError("음성이 없습니다")
    frames = []
    rate = None
    for clip in clips:
        with wave.open(io.BytesIO(clip), "rb") as sound:
            if sound.getnchannels() != 1 or sound.getsampwidth() != 2 or sound.getcomptype() != "NONE":
                raise ValueError("지원하지 않는 음성 형식")
            if rate is not None and sound.getframerate() != rate:
                raise ValueError("음성 샘플레이트 불일치")
            rate = sound.getframerate()
            data = sound.readframes(sound.getnframes())
            if not data or not any(data):
                raise ValueError("빈 음성 또는 무음")
            frames.append(data)
    assert rate is not None
    # 각 합성 덩어리 사이에 0.25초를 넣는다.
    joined = (bytes(int(rate * 0.25) * 2)).join(frames)
    output = io.BytesIO()
    with wave.open(output, "wb") as sound:
        sound.setnchannels(1)
        sound.setsampwidth(2)
        sound.setframerate(rate)
        sound.writeframes(joined)
    return output.getvalue(), len(joined) / (2 * rate)


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--onair-url", required=True)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--topic", choices=TOPICS, default="직장")
    parser.add_argument("--story-id", help="온에어 추천 목록에서 같은 사연을 지정한다")
    args = parser.parse_args()

    # ai/.env는 기존 앱과 같은 로더로만 사용하며 그 값은 표시하거나 저장하지 않는다.
    load_env_file(AI_DIR / ".env")
    env = {**os.environ, "LLM_PROVIDER": "gemini", "LLM_HEDGE_MS_SUMMARY": "0", "LLM_HEDGE_MS_REALTIME": "0"}
    try:
        config = read_llm_config(env)
    except LlmConfigError:
        raise SystemExit("Gemini 설정을 확인해 주세요.") from None
    key = config.gemini_api_key
    if not key:
        raise SystemExit("Gemini 키가 설정되지 않았습니다.")
    spare = os.environ.get("GEMINI_API_KEY_2") or os.environ.get("GEMINI_API_KEY2")
    keys = (key, spare) if spare and spare != key else (key,)

    async with httpx.AsyncClient(timeout=180) as http:
        try:
            response = await http.get(args.onair_url.rstrip("/") + "/api/posts", params={"offset": 0, "limit": 150})
            response.raise_for_status()
            items = response.json().get("items", [])
        except (httpx.HTTPError, ValueError):
            raise SystemExit("온에어 사연 목록을 가져오지 못했습니다.") from None
        stories = [s for item in items if (s := parse_story(item)) and args.topic in s.tags]
        story = next((s for s in stories if not args.story_id or s.id == args.story_id), None)
        if story is None:
            raise SystemExit("온에어 추천 목록에서 지정된 주제·사연을 찾지 못했습니다.")

        llm = GeminiClient(api_key=key, tasks=config.tasks, http=http)
        spare_llm = GeminiClient(api_key=spare, tasks=config.tasks, http=http) if spare and spare != key else None
        tts = GeminiTts(keys, http=http, max_concurrency=1, retries=1)
        producer = TrackedProducer(lambda: llm, tts, spare_llm=(lambda: spare_llm) if spare_llm else None)
        run_dir = args.out / f"demo-story-{datetime.now():%Y%m%d-%H%M%S-%f}"
        run_dir.mkdir(parents=True, exist_ok=False)
        print(f"콘텐츠 샘플: {story.id}, 주제 {args.topic}. 앱 재생 정책 시연은 포함하지 않습니다.", flush=True)
        for dj in ("warm_counsel", "cheerful_duo"):
            request = ScriptRequest(
                kind="story",
                target_sec=120,
                topic=args.topic,
                dj=dj,
                now_ms=int(WHEN.timestamp() * 1000),
                vehicle=VEHICLE,
                story=story,
                topics=(args.topic,),
            )
            record = {
                "status": "failed",
                "type": "content_sample",
                "policyEvaluated": False,
                "dj": dj,
                "voices": DJ_TYPES[dj]["voices"],
                "story": {"id": story.id, "title": story.title, "contentKind": story.content_kind, "fiction": story.fiction},
                "topic": args.topic,
                "vehicle": VEHICLE,
                "clockStart": WHEN.isoformat(),
                "targetSec": 120,
            }
            print(f"{dj} 생성 중", flush=True)
            try:
                producer.generation_ok = False
                spoken = await producer.speak(request)
                if not producer.generation_ok:
                    raise ValueError("대본 생성 실패")
                if not spoken or any(line.audio is None for line in spoken):
                    raise ValueError("음성 합성 실패")
                audio, seconds = join_wavs([line.audio for line in spoken if line.audio is not None])
                text = "\n".join(
                    "\n".join(f"{speaker}: {line}" for speaker, line in part.turns) if part.turns else part.text
                    for part in spoken
                )
                (run_dir / f"{dj}.wav").write_bytes(audio)
                (run_dir / f"{dj}.txt").write_text(text + "\n", encoding="utf-8")
                record.update(status="ok", durationSec=round(seconds, 2), chunks=len(spoken))
                print(f"완성: {run_dir / (dj + '.wav')} ({seconds:.1f}초)", flush=True)
            except Exception as error:
                record["errorType"] = type(error).__name__
                (run_dir / f"{dj}.json").write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
                raise SystemExit(f"{dj} 생성 실패: 음성 또는 대본을 확인해 주세요. 상태는 {run_dir}에 저장했습니다.") from None
            (run_dir / f"{dj}.json").write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    asyncio.run(main())
