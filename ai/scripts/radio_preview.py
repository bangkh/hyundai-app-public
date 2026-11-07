"""떠 있는 서버에서 라디오 방송 한 편을 받아, 앱처럼 이어 붙인 WAV 한 파일과 대본으로 저장한다.

서버 결과를 귀로 확인하는 용도다. 앱이 하는 일(문장 음성을 차례로 잇고, 멘트 아래 배경음악을 작게 깔기)을 흉내 낸다.
조각마다 "방송을 시작한 뒤 몇 초 만에 준비됐는지"도 적어서, 재생이 끊기는 곳이 있는지 볼 수 있다.

사용: .venv/bin/python scripts/radio_preview.py [서버 주소] [출력 폴더]
설정: RADIO_TOPICS(쉼표로 여러 개. 일상·직장·연애·자동차·게임·IT·미스터리·반려동물), RADIO_DJ(warm_counsel·late_night·quick_brief·cheerful_duo),
      RADIO_REMAINING_MIN(기본 5), RADIO_MIX(talk·balanced·music), APP_TOKEN(토큰이 필요한 서버면). 토큰은 출력하지 않는다.
      RADIO_SCENARIO(시나리오 JSON 경로, 예: scripts/scenarios/rainy-friday-commute.json)를 주면 주제·DJ·차량 상태를 거기서 읽고,
      운행 중 이벤트(정체, 도착 임박 등)를 정해진 운행 시각에 서버로 보낸다.

운행 시각은 "실제 곡 길이로 틀었다면"을 기준으로 센다. 지금 임시 곡은 12초지만 편성은 곡을 3분으로 잡으므로,
곡 한 개를 SONG_NOMINAL_SEC로 세야 25분 운행에 맞는 시점에 이벤트가 간다.
"""

from __future__ import annotations

import array
import asyncio
import io
import json
import os
import sys
import time
import wave
from pathlib import Path

import httpx

RATE = 24_000
BGM_GAIN = 0.15
GAP_SEC = 0.25
SONG_NOMINAL_SEC = 180  # 편성이 잡는 곡 길이(planner.SONG_SEC)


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


def load_settings() -> dict:
    """시나리오 파일이 있으면 그것을, 없으면 환경변수로 정한 기본 설정을 쓴다."""
    path = os.environ.get("RADIO_SCENARIO")
    if path:
        scenario = json.loads(Path(path).read_text(encoding="utf-8"))
        scenario.setdefault("name", Path(path).stem)
        scenario.setdefault("events", [])
        return scenario
    topics = [t.strip() for t in os.environ.get("RADIO_TOPICS", "일상,연애").split(",") if t.strip()]
    dj = os.environ.get("RADIO_DJ", "warm_counsel")
    return {
        "name": f"server-{'-'.join(topics)}-{dj}",
        "topics": topics,
        "dj": dj,
        "mix": os.environ.get("RADIO_MIX"),
        "vehicle": {
            "remainingMin": int(os.environ.get("RADIO_REMAINING_MIN", "5")),
            "destination": "집",
            "region": "강남구 역삼동",
            "wiperOn": True,
            "gear": "DRIVE",
            "source": "mock",
        },
        "events": [],
    }


async def main() -> None:
    base = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8000"
    out_dir = Path(sys.argv[2] if len(sys.argv) > 2 else "prototype/out")
    settings = load_settings()
    topics, dj, vehicle = settings["topics"], settings["dj"], dict(settings["vehicle"])
    mix = {"mix": settings["mix"]} if settings.get("mix") else {}  # 편성 유형. 빼면 서버 기본(talk)
    events = sorted(settings["events"], key=lambda e: e["atMin"])
    headers = {"Authorization": f"Bearer {os.environ['APP_TOKEN']}"} if os.environ.get("APP_TOKEN") else {}
    trip_id = f"preview-{int(time.time())}"

    async with httpx.AsyncClient(base_url=base, headers=headers, timeout=120) as client:
        started_at = time.perf_counter()
        start = await client.post(
            "/radio/start", json={"tripId": trip_id, "settings": {"topics": topics, "dj": dj, **mix}, "vehicle": vehicle}
        )
        start.raise_for_status()
        print(
            f"방송 시작: {'·'.join(topics)}, {dj}, 운행 {vehicle.get('remainingMin')}분, 편성 {start.json()['plannedSegments']}개"
        )

        segments, arrived, drive_at, fired, after = [], [], [], [], None
        drive_sec = 0.0  # 실제 곡 길이로 틀었다면 지금 몇 초째 운행 중인지
        while True:
            params = {"after": after} if after else {}
            body = (await client.get(f"/radio/{trip_id}/segments", params=params)).json()
            for segment in body["segments"]:
                segments.append(segment)
                arrived.append(time.perf_counter() - started_at)
                drive_at.append(drive_sec)
                real_song = segment["kind"] == "song" and segment["reason"] != "signal"  # 시그널은 실제로도 짧다
                drive_sec += SONG_NOMINAL_SEC if real_song else segment["durationSec"]
                # 이 조각이 끝나는 시점까지 생긴 차량 이벤트를 보낸다(앱이 재생하는 동안 A가 보내는 것과 같다).
                while events and events[0]["atMin"] * 60 <= drive_sec:
                    event = events.pop(0)
                    vehicle = {**vehicle, **event.get("vehicle", {})}
                    reply = await client.post(f"/radio/{trip_id}/events", json={"type": event["type"], "vehicle": vehicle})
                    change = reply.json().get("change")
                    fired.append({**event, "afterSegment": segment["id"], "change": change})
                    print(f"  ▶ 운행 {event['atMin']}분 {event['type']} → {change}")
            if body["done"]:
                break
            if body["segments"]:
                after = body["segments"][-1]["id"]
            else:
                await asyncio.sleep(body["retryAfterSec"] or 1)

        timeline = array.array("h")
        lines, records = [], []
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
            records.append(
                {
                    "id": segment["id"],
                    "kind": segment["kind"],
                    "reason": segment["reason"],
                    "text": segment["text"],
                    "song": segment["song"]["title"] if segment["song"] else None,
                    "story": segment["story"],
                    "voiced": all(s["audioUrl"] for s in segment["sentences"]),
                    "fileStartSec": round(len(timeline) / RATE, 2),
                    "fileSec": round(seconds, 2),
                    "driveMin": round(drive_at[number] / 60, 1),
                    "readySec": round(ready, 1),
                }
            )
            timeline.extend(audio)
            play_at += seconds

        await client.post(f"/radio/{trip_id}/end")

    out_dir.mkdir(parents=True, exist_ok=True)
    name = settings["name"]
    with wave.open(str(out_dir / f"{name}.wav"), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(timeline.tobytes())
    (out_dir / f"{name}.txt").write_text("\n\n".join(lines), encoding="utf-8")
    summary = {"settings": settings, "events": fired, "segments": records, "unfiredEvents": events}
    (out_dir / f"{name}.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"완성: {out_dir / name}.wav ({len(timeline) / RATE / 60:.1f}분), 대본: {name}.txt, 기록: {name}.json")
    if text_only:
        print(f"음성 없이 글자만 온 덩어리 {text_only}개(앱에서는 Pleos TTS로 읽음, 미리 듣기 파일에서는 무음)")
    if events:
        print(f"보내지 못한 이벤트 {len(events)}개(방송이 먼저 끝남): {[e['type'] for e in events]}")


if __name__ == "__main__":
    asyncio.run(main())
