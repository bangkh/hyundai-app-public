"""고정 대본으로 약 2분짜리 DJ 목소리를 미리 듣는다. 서버를 켤 필요는 없다.

사용: .venv/bin/python scripts/voice_preview.py
      .venv/bin/python scripts/voice_preview.py --dry-run
기본 DJ는 청취 후 선택한 차분한 1인 warm_counsel(Sulafat)이다.
같은 대본에서 --voice-a, --voice-b, --style을 바꿔 톤을 비교한다.
실행 시 .env는 기존 설정 로더로만 읽고 키는 출력하지 않는다. --dry-run은 키 없이 대본만 저장한다.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from datetime import datetime
from pathlib import Path

import httpx

AI_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(AI_DIR))

from seatmate.api.server import load_env_file  # noqa: E402
from seatmate.radio.audio import wav_seconds  # noqa: E402
from seatmate.radio.catalog import DJ_TYPES  # noqa: E402
from seatmate.radio.tts import GeminiTts, TtsError  # noqa: E402


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dj", choices=DJ_TYPES, default="warm_counsel")
    parser.add_argument("--script", type=Path, default=Path(__file__).with_name("scenarios") / "voice-tone.json")
    parser.add_argument("--out", type=Path, default=AI_DIR / "prototype" / "out" / "voice-tone")
    parser.add_argument("--voice-a")
    parser.add_argument("--voice-b")
    parser.add_argument("--style", help="모든 화자에게 적용할 영어 음성 스타일. 생략하면 현재 DJ 설정")
    parser.add_argument("--dry-run", action="store_true", help="외부 호출 없이 대본과 설정만 저장")
    args = parser.parse_args()

    dj = DJ_TYPES[args.dj]
    voices = dict(dj["voices"])
    if args.voice_b and "B" not in voices:
        parser.error("--voice-b는 2인 DJ에서만 사용할 수 있습니다")
    for speaker, voice in (("A", args.voice_a), ("B", args.voice_b)):
        if voice:
            voices[speaker] = voice
    styles = {s: args.style or dj.get("styles", {}).get(s, dj["style"]) for s in voices}
    script = json.loads(args.script.read_text(encoding="utf-8"))
    turns = [(row["speaker"], row["text"]) for row in script["duo" if len(voices) == 2 else "solo"]]
    if not turns or any(s not in voices or not isinstance(t, str) or not t.strip() for s, t in turns):
        parser.error("대본의 화자와 내용을 확인해 주세요")

    args.out.mkdir(parents=True, exist_ok=True)
    name = f"{datetime.now():%Y%m%d-%H%M%S-%f}-{args.dj}"
    output = args.out / name
    output.with_suffix(".txt").write_text("\n\n".join(f"{s}: {t}" for s, t in turns), encoding="utf-8")
    record = {"dj": args.dj, "voices": voices, "styles": styles, "turns": turns, "targetSec": 120, "dryRun": args.dry_run}
    metadata = output.with_suffix(".json")
    metadata.write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"DJ: {args.dj}, 대본 {sum(len(t) for _, t in turns)}자, 목소리: {voices}", flush=True)
    if args.dry_run:
        print(f"대본 확인: {output.with_suffix('.txt')}")
        return

    load_env_file(AI_DIR / ".env")
    keys = tuple(
        dict.fromkeys(
            k
            for k in (
                os.environ.get("GEMINI_API_KEY"),
                os.environ.get("GEMINI_API_KEY_2") or os.environ.get("GEMINI_API_KEY2"),
            )
            if k
        )
    )
    if not keys:
        raise SystemExit("Gemini 키가 설정되지 않았습니다. 대본은 저장했습니다.")
    # 같은 대본을 한 요청으로 합성한다. 실패 시 기존 TTS의 모델·키 대체만 사용한다.
    async with httpx.AsyncClient(timeout=180) as http:
        tts = GeminiTts(keys, http=http, retries=1)
        try:
            if len(voices) == 2:
                audio = await tts.synthesize_dialogue(turns, voices, styles)
            else:
                audio = await tts.synthesize("\n\n".join(t for _, t in turns), voices["A"], styles["A"])
        except TtsError:
            raise SystemExit("음성 합성에 실패했습니다. 대본은 저장했고, 키나 원본 응답은 출력하지 않습니다.") from None
    duration = wav_seconds(audio)
    output.with_suffix(".wav").write_bytes(audio)
    record.update(durationSec=round(duration, 2), dryRun=False)
    metadata.write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"미리듣기: {output.with_suffix('.wav')} ({duration:.1f}초)")
    print("목표는 약 2분이며, 합성된 길이 그대로 저장합니다.")


if __name__ == "__main__":
    asyncio.run(main())
