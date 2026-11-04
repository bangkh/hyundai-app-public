import json

import httpx
import pytest

from seatmate.api.app import AppDeps, create_app
from seatmate.llm.mock import MockLlmClient
from seatmate.session import SessionStore

T0 = 1_793_782_800_000


def make(**overrides):
    sessions = overrides.pop("sessions", SessionStore())
    llm = MockLlmClient()
    deps = AppDeps(sessions=sessions, llm=lambda: llm, now=lambda: T0, **overrides)
    transport = httpx.ASGITransport(app=create_app(deps))
    return httpx.AsyncClient(transport=transport, base_url="http://test"), sessions


def read_sse(text):
    events = []
    for block in text.split("\n\n"):
        if not block.strip():
            continue
        lines = dict(line.split(": ", 1) for line in block.splitlines())
        events.append((lines["event"], json.loads(lines["data"])))
    return events


SSE = {"Accept": "text/event-stream"}


async def test_health():
    client, _ = make()
    async with client:
        response = await client.get("/health")
    assert response.json() == {"ok": True, "service": "seatmate-ai"}


async def test_decide_returns_json_by_default():
    client, _ = make()
    async with client:
        response = await client.post(
            "/decide", json={"tripId": "trip-1", "type": "reply", "driverSaid": "발표 끝났어", "canSpeak": True}
        )
    assert response.status_code == 200
    body = response.json()
    assert (body["action"], body["text"], body["expectReply"], body["reason"]) == (
        "speak",
        "그랬군요. 이야기해 줘서 고마워요.",
        False,
        "llm",
    )


async def test_decide_streams_sentences_with_sse():
    client, _ = make()
    async with client:
        response = await client.post(
            "/decide", headers=SSE, json={"tripId": "trip-1", "type": "reply", "driverSaid": "발표 끝났어", "canSpeak": True}
        )
    assert response.headers["content-type"].startswith("text/event-stream")
    events = read_sse(response.text)
    assert [name for name, _ in events] == ["say", "say", "end"]
    assert events[0][1] == {"text": "그랬군요."}
    assert events[2][1]["text"] == "그랬군요. 이야기해 줘서 고마워요."


async def test_silent_turn_has_null_text():
    client, _ = make()
    async with client:
        body = (await client.post("/decide", json={"tripId": "trip-1", "type": "proactive", "canSpeak": False})).json()
    assert body == {
        "action": "silent",
        "text": None,
        "expectReply": False,
        "reason": "policy_blocked",
        "latencyMs": 0,
        "firstSayMs": None,
    }


async def test_bad_requests_get_400_with_reason():
    client, _ = make()
    async with client:
        missing = await client.post("/decide", json={"tripId": "trip-1", "type": "reply", "canSpeak": True})
        broken = await client.post("/decide", content=b"{not json", headers={"Content-Type": "application/json"})
    assert missing.status_code == 400 and missing.json()["error"] == "BAD_REQUEST"
    assert broken.status_code == 400


async def test_llm_config_error_is_503():
    def broken():
        raise ValueError("LLM_CONFIG_INVALID")

    client = httpx.AsyncClient(
        transport=httpx.ASGITransport(app=create_app(AppDeps(sessions=SessionStore(), llm=broken))), base_url="http://test"
    )
    async with client:
        response = await client.post("/decide", json={"tripId": "trip-1", "type": "proactive", "canSpeak": True})
    assert response.status_code == 503 and response.json()["error"] == "SERVER_NOT_CONFIGURED"


async def test_trip_start_prepares_first_line():
    client, sessions = make()
    async with client:
        started = await client.post(
            "/trip/start",
            json={
                "tripId": "trip-1",
                "vehicle": {"passengerSeated": False, "speedKmh": 0.0, "gear": "PARK", "turnSignalOn": False, "source": "mock"},
            },
        )
        assert started.json() == {"ok": True, "tripId": "trip-1"}
        await sessions.get_or_create("trip-1", T0).preparation
        events = read_sse(
            (await client.post("/decide", headers=SSE, json={"tripId": "trip-1", "type": "proactive", "canSpeak": True})).text
        )
    assert [name for name, _ in events] == ["say", "end"]
    assert events[1][1]["reason"] == "prepared" and events[1][1]["firstSayMs"] == 0


async def test_trip_end_returns_at_once_and_summarizes_later():
    summaries = []
    client, _ = make(on_trip_summary=lambda trip_id, outcome: summaries.append((trip_id, outcome)))
    async with client:
        await client.post("/decide", json={"tripId": "trip-1", "type": "reply", "driverSaid": "주말에 캠핑 가", "canSpeak": True})
        ended = await client.post("/trip/end", json={"tripId": "trip-1"})
        again = await client.post("/trip/end", json={"tripId": "trip-1"})
    assert ended.status_code == 202 and ended.json() == {"ok": True, "found": True}
    assert again.json() == {"ok": True, "found": False}
    import asyncio

    for _ in range(50):
        if summaries:
            break
        await asyncio.sleep(0.01)
    assert summaries and summaries[0][0] == "trip-1" and summaries[0][1].ok


@pytest.mark.parametrize(
    ("headers", "status"), [({}, 401), ({"Authorization": "Bearer wrong"}, 401), ({"Authorization": "Bearer secret"}, 200)]
)
async def test_app_token(headers, status):
    client, _ = make(app_token="secret")
    async with client:
        response = await client.post(
            "/decide", headers=headers, json={"tripId": "trip-1", "type": "proactive", "canSpeak": False}
        )
    assert response.status_code == status


async def test_production_without_token_refuses():
    client, _ = make(require_token=True)
    async with client:
        response = await client.post("/trip/start", json={"tripId": "trip-1"})
    assert response.status_code == 503 and response.json()["error"] == "SERVER_NOT_CONFIGURED"
