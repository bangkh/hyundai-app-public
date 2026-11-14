import asyncio

import httpx
import pytest

from seatmate.api.app import AppDeps, create_app
from seatmate.llm.mock import MockLlmClient
from seatmate.radio.audio import AudioStore
from seatmate.radio.music import MusicLibrary
from seatmate.radio.producers import MockProducer
from seatmate.radio.show import RadioService
from seatmate.session import SessionStore

T0 = 1_793_782_800_000


@pytest.fixture
def radio(tmp_path):
    store = AudioStore(tmp_path)
    service = RadioService(MockProducer(time_scale=0.05), store, MusicLibrary.placeholder(store, seconds=0.5), now=lambda: T0)
    yield service
    service.end_all()


def client_for(radio, **overrides):
    llm = MockLlmClient()
    app = create_app(AppDeps(sessions=SessionStore(), llm=lambda: llm, now=lambda: T0, radio=radio, **overrides))
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")


START = {
    "tripId": "trip-1",
    "settings": {"topics": ["일상", "연애"], "dj": "warm_counsel"},
    "vehicle": {"remainingMin": 3, "destination": "집"},
}


async def fetch_until_done(client):
    """앱처럼 가져온다. 받은 조각은 바로 다 들었다고 재생 위치(positionSec)를 알려 준다."""
    segments, after, played = [], None, 0.0
    for _ in range(200):
        params = {"positionSec": played, **({"after": after} if after else {})}
        body = (await client.get("/radio/trip-1/segments", params=params)).json()
        segments += body["segments"]
        played += sum(segment["durationSec"] for segment in body["segments"])
        if body["done"]:
            return segments
        if body["segments"]:
            after = body["segments"][-1]["id"]
        else:
            await asyncio.sleep(0.01)
    raise AssertionError("방송이 끝나지 않음")


@pytest.mark.parametrize("dj", ["warm_counsel", "cheerful_duo"])
async def test_full_show_over_http(radio, dj):
    async with client_for(radio) as client:
        started = await client.post("/radio/start", json={**START, "settings": {**START["settings"], "dj": dj}})
        assert started.json() == {"ok": True, "tripId": "trip-1", "plannedSegments": 4}
        segments = await fetch_until_done(client)
        assert [s["kind"] for s in segments] == ["song", "opening", "talk", "closing"]
        song = await client.get(segments[0]["song"]["audioUrl"])
        assert song.status_code == 200 and song.content[:4] == b"RIFF"

        sentence = segments[1]["sentences"][0]
        audio = await client.get(sentence["audioUrl"])
        assert audio.status_code == 200 and audio.headers["content-type"] == "audio/wav" and audio.content[:4] == b"RIFF"

        event = await client.post("/radio/trip-1/events", json={"type": "RAIN_STARTED", "vehicle": {"wiperOn": True}})
        assert event.json() == {"ok": True, "change": "ignored"}  # 이미 클로징까지 나갔다

        ended = await client.post("/radio/trip-1/end")
        assert ended.json() == {"ok": True, "found": True}
        assert (await client.get(sentence["audioUrl"])).status_code == 404
        assert (await client.get("/radio/trip-1/segments")).status_code == 404


async def test_mix_setting_changes_the_running_order(radio):
    long_trip = {"remainingMin": 30}
    async with client_for(radio) as client:
        talk = await client.post("/radio/start", json={**START, "vehicle": long_trip})
        music = await client.post(
            "/radio/start", json={**START, "settings": {**START["settings"], "mix": "music"}, "vehicle": long_trip}
        )
    # 같은 30분이라도 토크 위주는 2분짜리 멘트가 3분짜리 곡 자리를 채워 조각 수가 더 많다
    assert talk.json()["plannedSegments"] > music.json()["plannedSegments"]


@pytest.mark.parametrize("topic", ["군대", "역사소설", "잡학"])
async def test_new_onair_topics_finish_a_show_including_fallback_story(radio, topic):
    async with client_for(radio) as client:
        response = await client.post(
            "/radio/start",
            json={**START, "settings": {"topics": [topic], "dj": "warm_counsel"}, "vehicle": {"remainingMin": 10}},
        )
        assert response.status_code == 200
        segments = await fetch_until_done(client)
    assert segments[-1]["kind"] == "closing"
    assert {"story", "talk"}.issubset(s["kind"] for s in segments)
    assert all(s["text"] for s in segments if s["kind"] != "song")


async def test_all_eleven_onair_interests_can_be_selected(radio):
    # 온에어 c04a7b8의 Profile.interests. API가 예전 8개 한도로 거부하지 않아야 한다.
    topics = ["일상", "직장", "연애", "자동차", "게임", "IT", "미스터리", "반려동물", "군대", "역사소설", "잡학"]
    async with client_for(radio) as client:
        response = await client.post("/radio/start", json={**START, "settings": {"topics": topics, "dj": "warm_counsel"}})
        assert response.status_code == 200
        segments = await fetch_until_done(client)
    opening = next(s["text"] for s in segments if s["kind"] == "opening")
    assert all(topic in opening for topic in topics)


@pytest.mark.parametrize(
    ("body", "message"),
    [
        ({**START, "settings": {"topics": ["정치"], "dj": "warm_counsel"}}, "settings.topics"),
        ({**START, "settings": {"topics": [], "dj": "warm_counsel"}}, "settings.topics"),
        ({**START, "settings": {"topics": ["일상", "일상"], "dj": "warm_counsel"}}, "settings.topics"),
        ({**START, "settings": {"topics": "일상", "dj": "warm_counsel"}}, "settings.topics"),
        ({**START, "settings": {"topics": ["일상"], "dj": "baecheolsu"}}, "settings.dj"),
        ({**START, "settings": {"topics": ["일상"], "dj": "late_night"}}, "settings.dj"),
        ({**START, "settings": {"topics": ["일상"], "dj": "quick_brief"}}, "settings.dj"),
        ({**START, "settings": {"topics": ["일상"], "dj": "warm_counsel", "voice": "x"}}, "settings에 모르는 필드"),
        ({**START, "settings": {"topics": ["일상"], "dj": "warm_counsel", "mix": "radio"}}, "settings.mix"),
        ({**START, "vehicle": {"speedKph": 3}}, "vehicle에 모르는 필드"),
        ({**START, "tripId": "trip 1"}, "tripId"),
    ],
)
async def test_bad_start_requests(radio, body, message):
    async with client_for(radio) as client:
        response = await client.post("/radio/start", json=body)
    assert response.status_code == 400 and message in response.json()["message"]


async def test_bad_cursor_event_and_unknown_trip(radio):
    async with client_for(radio) as client:
        assert (await client.get("/radio/nope/segments")).status_code == 404
        await client.post("/radio/start", json=START)
        assert (await client.get("/radio/trip-1/segments", params={"after": "../x"})).status_code == 400
        assert (await client.get("/radio/trip-1/segments", params={"after": "seg-0099"})).status_code == 400
        for bad in ("-1", "abc", "nan", "999999"):
            assert (await client.get("/radio/trip-1/segments", params={"positionSec": bad})).status_code == 400
        assert (await client.get("/radio/trip-1/segments", params={"positionSec": "12.5"})).status_code == 200
        bad_event = await client.post("/radio/trip-1/events", json={"type": "SUNNY"})
        assert bad_event.status_code == 400 and "VehicleEventType" in bad_event.json()["message"]
        assert (await client.get("/radio/audio/..%2F..%2Fetc%2Fpasswd")).status_code == 404


async def test_token_is_needed_for_audio_too(radio):
    async with client_for(radio, app_token="secret") as client:
        assert (await client.post("/radio/start", json=START)).status_code == 401
        headers = {"Authorization": "Bearer secret"}
        assert (await client.post("/radio/start", json=START, headers=headers)).status_code == 200
        await asyncio.sleep(0.05)
        body = (await client.get("/radio/trip-1/segments", headers=headers)).json()
        url = next(s for s in body["segments"] if s["sentences"])["sentences"][0]["audioUrl"]
        assert (await client.get(url)).status_code == 401
        assert (await client.get(url, headers=headers)).status_code == 200


async def test_radio_not_configured():
    llm = MockLlmClient()
    app = create_app(AppDeps(sessions=SessionStore(), llm=lambda: llm))
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        response = await client.post("/radio/start", json=START)
    assert response.status_code == 503


async def test_an_event_can_carry_the_playback_position(radio):
    async with client_for(radio) as client:
        await client.post("/radio/start", json={**START, "vehicle": {"remainingMin": 30}})
        show = radio.get("trip-1")
        bad = await client.post("/radio/trip-1/events", params={"positionSec": "x"}, json={"type": "TRAFFIC_AHEAD"})
        assert bad.status_code == 400
        reply = await client.post(
            "/radio/trip-1/events", params={"positionSec": "200"}, json={"type": "TRAFFIC_AHEAD", "vehicle": {"remainingMin": 10}}
        )
        assert reply.json() == {"ok": True, "change": "updated"}
        assert show.position_sec == 200
        assert show.arrival_sec >= 10 * 60  # 재생 위치 200초 뒤로 10분


async def test_server_lifespan_cleans_up_live_radio_sessions(radio):
    app = create_app(AppDeps(sessions=SessionStore(), llm=MockLlmClient, radio=radio))
    async with app.router.lifespan_context(app):
        radio.start("shutdown-cleanup", ("직장",), "warm_counsel", None)
        assert radio.get("shutdown-cleanup") is not None
    assert radio.shows == {}

