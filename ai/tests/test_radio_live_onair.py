"""Cross-component radio regression: real OnAir backend -> AI story adapter -> audio segments."""

import asyncio
import importlib
import sys
from pathlib import Path

import httpx

from seatmate.radio.audio import AudioStore
from seatmate.radio.music import MusicLibrary
from seatmate.radio.producers import MockProducer
from seatmate.radio.show import RadioService
from seatmate.radio.stories import OnAirStories


async def test_live_onair_content_is_readable_by_ai_radio(tmp_path):
    # These are separate Python packages; exercise the actual OnAir FastAPI app without
    # opening a public port or calling an external LLM.
    repo = Path(__file__).resolve().parents[2]
    sys.path.insert(0, str(repo / "community-radio" / "backend"))
    onair_module = importlib.import_module("app.main")
    onair = onair_module.create_app(db_path=tmp_path / "onair.sqlite3")
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=onair), base_url="http://127.0.0.1:8001"
    ) as http:
        feed = (await http.get("/api/posts", params={"offset": 0, "limit": 100})).json()
        assert feed["items"]
        assert all(post["safety_status"] == "allow" for post in feed["items"])
        assert all(post["rights_status"] in ("owned_sample", "licensed") for post in feed["items"])
        assert all("[순화]" not in post["body"] for post in feed["items"])

        stories = OnAirStories("http://127.0.0.1:8001", http=http)
        sample = await stories.pick(("일상", "직장"), set(), set())
        assert sample is not None
        assert sample.body and "[순화]" not in sample.body

        store = AudioStore(tmp_path / "audio")
        radio = RadioService(
            MockProducer(time_scale=0.02),
            store,
            MusicLibrary.placeholder(store, seconds=0.2),
            stories=stories,
        )
        show = radio.start("integration", ("일상", "직장"), "warm_counsel", {"remainingMin": 15})
        after = None
        position = 0.0
        seen_real_story = False
        try:
            for _ in range(240):
                await asyncio.sleep(0.02)
                batch = radio.segments(show, after, position)
                for segment in batch.segments:
                    position += segment.duration_sec
                    if segment.story is not None:
                        assert "[순화]" not in segment.payload()["text"]
                        seen_real_story = True
                if batch.segments:
                    after = batch.segments[-1].id
                if seen_real_story or batch.done:
                    break
            assert seen_real_story, "AI radio never consumed a real OnAir story"
        finally:
            radio.end_all()
