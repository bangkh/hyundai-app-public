"""떠 있는 AI 서버에 짧은 운행 시나리오를 보내 응답과 첫 문장까지 걸린 시간을 확인한다.

사용: .venv/bin/python scripts/live_check.py [서버 주소]   (기본 http://127.0.0.1:8000)
토큰이 필요한 서버면 APP_TOKEN 환경변수에 넣는다. 토큰은 출력하지 않는다.
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
import time

import httpx

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8000"
HEADERS = {"Authorization": f"Bearer {os.environ['APP_TOKEN']}"} if os.environ.get("APP_TOKEN") else {}
TRIP_ID = f"live-{int(time.time() * 1000)}"


async def turn(client: httpx.AsyncClient, **body: object) -> None:
    started = time.perf_counter()
    first_say: int | None = None
    says: list[str] = []
    end: dict[str, object] = {}
    async with client.stream(
        "POST", "/decide", json={"tripId": TRIP_ID, **body}, headers={**HEADERS, "Accept": "text/event-stream"}
    ) as response:
        event = None
        async for line in response.aiter_lines():
            if line.startswith("event: "):
                event = line[7:]
            elif line.startswith("data: "):
                data = json.loads(line[6:])
                if event == "say":
                    first_say = first_say or round((time.perf_counter() - started) * 1000)
                    says.append(data["text"])
                else:
                    end = data
    total = round((time.perf_counter() - started) * 1000)
    said = f"운전자: {body['driverSaid']}\n  " if body.get("driverSaid") else ""
    error = f", error={end['error']}" if end.get("error") else ""
    print(f"[{body['type']}] {said}옆자리: {' '.join(says) or '(침묵)'}")
    print(f"  첫 문장 {first_say if first_say is not None else '-'}ms, 전체 {total}ms, reason={end.get('reason')}{error}")


async def main() -> None:
    async with httpx.AsyncClient(base_url=BASE, timeout=30) as client:
        print("health", (await client.get("/health")).json())
        vehicle = {"passengerSeated": False, "speedKmh": 0.0, "gear": "PARK", "turnSignalOn": False, "source": "pleos"}
        start = await client.post("/trip/start", json={"tripId": TRIP_ID, "vehicle": vehicle}, headers=HEADERS)
        print("trip/start", start.status_code, start.json())
        await asyncio.sleep(4)  # 먼저 걸 말을 준비할 시간
        await turn(
            client,
            type="proactive",
            canSpeak=True,
            vehicle={
                "speedKmh": 70.0,
                "gear": "DRIVE",
                "nextTurnMeters": 1800.0,
                "remainingMin": 25,
                "destination": "집",
                "region": "강남구 역삼동",
            },
        )
        await turn(
            client,
            type="reply",
            canSpeak=True,
            driverSaid="응 오늘 회의가 길어서 좀 피곤하네",
            vehicle={"speedKmh": 72.0, "gear": "DRIVE", "remainingMin": 24, "destination": "집"},
        )
        await turn(
            client,
            type="reply",
            canSpeak=True,
            driverSaid="주말에는 집에서 푹 쉬려고",
            vehicle={"speedKmh": 68.0, "gear": "DRIVE", "remainingMin": 23, "destination": "집"},
        )
        await turn(client, type="proactive", canSpeak=False)
        plain = await client.post(
            "/decide", json={"tripId": TRIP_ID, "type": "reply", "driverSaid": "아 졸려", "canSpeak": True}, headers=HEADERS
        )
        print("JSON 한 번에 받기", plain.status_code, plain.json())
        bad = await client.post("/decide", json={"tripId": TRIP_ID, "type": "reply", "canSpeak": True}, headers=HEADERS)
        print("잘못된 요청", bad.status_code, bad.json())
        end = await client.post("/trip/end", json={"tripId": TRIP_ID}, headers=HEADERS)
        print("trip/end", end.status_code, end.json())


asyncio.run(main())
