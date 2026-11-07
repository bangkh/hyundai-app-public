"""떠 있는 서버에서 라디오 방송 한 편을 받아, 앱처럼 이어 붙인 WAV 한 파일과 대본으로 저장한다.

서버 결과를 귀로 확인하는 용도다. 앱이 하는 일(문장 음성을 차례로 잇고, 멘트 아래 배경음악을 작게 깔기)을 흉내 낸다.
조각마다 "방송을 시작한 뒤 몇 초 만에 준비됐는지"도 적어서, 재생이 끊기는 곳이 있는지 볼 수 있다.

사용: .venv/bin/python scripts/radio_preview.py [서버 주소] [출력 폴더]
설정: RADIO_TOPICS(쉼표로 여러 개. 일상·직장·연애·자동차·게임·IT·미스터리·반려동물), RADIO_DJ(warm_counsel·late_night·quick_brief·cheerful_duo),
      RADIO_REMAINING_MIN(기본 5), APP_TOKEN(토큰이 필요한 서버면). 토큰은 출력하지 않는다.
"""

from __future__ import annotations

import array
import asyncio
import io
import os
import sys
import time
import wave
from pathlib import Path

import httpx

RATE = 24_000
BGM_GAIN = 0.15
GAP_SEC = 0.25


def decode(data: bytes) -> array.array:
    """WAV를 24 kHz로 맞춘다(Mock 음성·임시 곡은 16 kHz). 선형 보간으로 간단히 바꾼다."""
    with wave.open(io.BytesIO(data)) as w:
        rate = w.getframerate()
        samples = array.array("h")
        samples.frombytes(w.readframes(w.getnframes()))
    if rate == RATE or not samples:
        return samples
    out = array.array("h")
    step = rate / RATE
    for i in range(int(len(samples) / step)):
        pos = i * step
        j = int(pos)
        k = min(j + 1, len(samples) - 1)
        out.append(int(samples[j] + (samples[k] - samples[j]) * (pos - j)))
    return out


def mix_under(voice: array.array, bed: array.array) -> array.array:
    out = array.array("h", voice)
    if not bed:
        return out
    for i in range(len(out)):
        out[i] = max(-32768, min(32767, out[i] + int(bed[i % len(bed)] * BGM_GAIN)))
    return out


async def main() -> None:
    base = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8000"
    out_dir = Path(sys.argv[2] if len(sys.argv) > 2 else "prototype/out")
    topics = [t.strip() for t in os.environ.get("RADIO_TOPICS", "일상,연애").split(",") if t.strip()]
    dj = os.environ.get("RADIO_DJ", "warm_counsel")
    remaining = int(os.environ.get("RADIO_REMAINING_MIN", "5"))
    headers = {"Authorization": f"Bearer {os.environ['APP_TOKEN']}"} if os.environ.get("APP_TOKEN") else {}
    trip_id = f"preview-{int(time.time())}"
    vehicle = {
        "remainingMin": remaining,
        "destination": "집",
        "region": "강남구 역삼동",
        "wiperOn": True,
        "gear": "DRIVE",
        "source": "mock",
    }

    async with httpx.AsyncClient(base_url=base, headers=headers, timeout=120) as client:
        started_at = time.perf_counter()
        start = await client.post(
            "/radio/start", json={"tripId": trip_id, "settings": {"topics": topics, "dj": dj}, "vehicle": vehicle}
        )
        start.raise_for_status()
        print(f"방송 시작: {'·'.join(topics)}, {dj}, 운행 {remaining}분, 편성 {start.json()['plannedSegments']}개")

        segments, arrived, after = [], [], None
        while True:
            params = {"after": after} if after else {}
            body = (await client.get(f"/radio/{trip_id}/segments", params=params)).json()
            for segment in body["segments"]:
                segments.append(segment)
                arrived.append(time.perf_counter() - started_at)
            if body["done"]:
                break
            if body["segments"]:
                after = body["segments"][-1]["id"]
            else:
                await asyncio.sleep(body["retryAfterSec"] or 1)

        timeline = array.array("h")
        lines = []
        text_only = 0  # 음성 없이 글자만 온 덩어리 수
        play_at = 0.0  # 앱이 이 조각을 재생하기 시작할 시각(앞 조각이 모두 끝난 뒤, 그리고 준비된 뒤)
        for number, (segment, ready) in enumerate(zip(segments, arrived, strict=True)):
            wait = max(0.0, ready - play_at)
            play_at = max(play_at, ready)
            if segment["kind"] == "song":
                audio = decode((await client.get(segment["song"]["audioUrl"])).content)
                label = f"[노래 · {segment['song']['title']}{' · 시그널' if segment['reason'] == 'signal' else ''}]"
            else:
                voice = array.array("h")
                for sentence in segment["sentences"]:
                    if sentence["audioUrl"] is None:
                        # 서버가 음성을 못 만든 덩어리. 앱은 Pleos TTS로 읽는다. 여기서는 그 길이만큼 비워 둔다.
                        voice.extend(array.array("h", bytes(int(RATE * sentence["durationSec"]) * 2)))
                        text_only += 1
                    else:
                        voice.extend(decode((await client.get(sentence["audioUrl"])).content))
                    voice.extend(array.array("h", bytes(int(RATE * GAP_SEC) * 2)))
                bed = decode((await client.get(segment["bgm"]["audioUrl"])).content) if segment["bgm"] else array.array("h")
                audio = mix_under(voice, bed)
                label = f"[{segment['kind']}{' · ' + segment['reason'] if segment['reason'] else ''}]\n{segment['text']}"
            seconds = len(audio) / RATE
            gap = wait > 0.5 and number > 0  # 첫 조각 전 기다림은 방송 시작 준비라 따로 세지 않는다
            note = f" · 준비 {ready:.1f}초" + (f" · ⚠ 앞 조각이 끝나고 {wait:.1f}초 기다림" if gap else "")
            lines.append(f"{label}\n  ({seconds:.0f}초{note})")
            print(
                f"  {segment['id']} {segment['kind']:8} {seconds:5.1f}초  준비 {ready:5.1f}초"
                + (f"  ⚠ {wait:.1f}초 대기" if gap else "")
            )
            timeline.extend(audio)
            play_at += seconds

        await client.post(f"/radio/{trip_id}/end")

    out_dir.mkdir(parents=True, exist_ok=True)
    name = f"server-{'-'.join(topics)}-{dj}"
    with wave.open(str(out_dir / f"{name}.wav"), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(timeline.tobytes())
    (out_dir / f"{name}.txt").write_text("\n\n".join(lines), encoding="utf-8")
    print(f"완성: {out_dir / name}.wav ({len(timeline) / RATE / 60:.1f}분), 대본: {name}.txt")
    if text_only:
        print(f"음성 없이 글자만 온 덩어리 {text_only}개(앱에서는 Pleos TTS로 읽음, 미리 듣기 파일에서는 무음)")


if __name__ == "__main__":
    asyncio.run(main())
