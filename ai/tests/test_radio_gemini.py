import base64
import io
import json
import wave

import httpx

from seatmate.llm.types import LlmFail, LlmOk
from seatmate.radio.producers import GeminiProducer, ScriptRequest
from seatmate.radio.tts import GeminiTts

T0 = 1_793_782_800_000


def tiny_wav(seconds=0.1, rate=24_000):
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(bytes(int(rate * seconds) * 2))
    return buffer.getvalue()


class ScriptLlm:
    """정해 둔 순서대로 대본(dict) 또는 실패("FAIL")를 돌려준다."""

    provider = "mock"

    def __init__(self, replies):
        self.replies = list(replies)
        self.requests = []

    async def generate(self, request):
        self.requests.append(request)
        reply = self.replies.pop(0) if self.replies else "FAIL"
        if reply == "FAIL":
            return LlmFail(error="PROVIDER_UNAVAILABLE", model="test", latency_ms=0)
        value = request.parse(reply)
        return (
            LlmOk(value=value, model="test", latency_ms=0)
            if value is not None
            else LlmFail(error="SCHEMA_INVALID", model="test", latency_ms=0)
        )


class FakeTts:
    def __init__(self):
        self.calls = []
        self.dialogues = []

    async def synthesize(self, text, voice, style=None):
        self.calls.append((text, voice, style))
        return tiny_wav()

    async def synthesize_dialogue(self, turns, voices, styles=None):
        self.dialogues.append((list(turns), dict(voices), dict(styles or {})))
        return tiny_wav()


def request(kind="talk", dj="warm_counsel", topic="연애", seconds=10, **extra):
    return ScriptRequest(kind=kind, target_sec=seconds, topic=topic, dj=dj, now_ms=T0, **extra)


GOOD = "좋은 관계는 작은 표현에서 자라요. 오늘 고마웠던 일 하나를 말로 전해 보세요. 그 한마디가 하루를 바꿔요."


async def test_writes_script_then_speaks_it_in_one_call():
    talk = f"{GOOD} 다음 곡은 창밖의 비예요."
    llm, tts = ScriptLlm([{"lines": [{"speaker": "A", "text": talk}]}]), FakeTts()
    spoken = await GeminiProducer(lambda: llm, tts).speak(request(next_track_title="창밖의 비"))
    # 무료 등급은 음성 합성이 하루 10번이라, 혼자 말하는 코너는 한 번에 합성한다.
    assert [line.text for line in spoken] == [talk] and len(llm.requests) == 1
    assert len(tts.calls) == 1 and tts.calls[0][1] == "Sulafat"
    assert "conversational" in tts.calls[0][2]
    data = llm.requests[0].data
    assert data["targetChars"] == 60 and data["nextSong"] == "창밖의 비" and data["dj"]["speakers"] == ["A"]
    assert llm.requests[0].task == "summary"  # 토크는 정확성 우선 모델부터
    assert data["hints"] is None


async def test_long_drive_hint_reaches_the_script_model():
    llm = ScriptLlm([{"lines": [{"speaker": "A", "text": GOOD}]}])
    await GeminiProducer(lambda: llm, FakeTts()).speak(request(hints=("long_drive",)))
    assert llm.requests[0].data["hints"] == {"longDrive": True}


async def test_changed_road_hint_reaches_the_script_model():
    llm = ScriptLlm([{"lines": [{"speaker": "A", "text": GOOD}]}])
    await GeminiProducer(lambda: llm, FakeTts()).speak(request(hints=("situation_changed",)))
    assert llm.requests[0].data["hints"] == {"situationChanged": True}


async def test_rewrites_when_check_fails_and_tells_the_problem():
    bad = {"lines": [{"speaker": "A", "text": "지금 사세요. " * 6}]}
    llm = ScriptLlm([bad, {"lines": [{"speaker": "A", "text": GOOD}]}])
    spoken = await GeminiProducer(lambda: llm, FakeTts()).speak(request(topic="직장"))
    assert spoken[0].text.startswith("좋은 관계는")
    assert "투자 권유" in llm.requests[1].data["problem"]


async def test_falls_back_to_fixed_script_when_content_never_fixed():
    bad = {"lines": [{"speaker": "A", "text": "대통령 이야기예요. " * 6}]}
    llm = ScriptLlm([bad, bad, bad])
    spoken = await GeminiProducer(lambda: llm, FakeTts()).speak(request(topic="일상"))
    assert "대통령" not in " ".join(line.text for line in spoken)
    assert len(llm.requests) == 3


async def test_keeps_slightly_short_script_rather_than_nothing():
    short = {"lines": [{"speaker": "A", "text": "고마웠던 일 하나를 말해 보세요."}]}
    llm = ScriptLlm([short, short, "FAIL"])
    spoken = await GeminiProducer(lambda: llm, FakeTts()).speak(request(seconds=20))
    assert [line.text for line in spoken] == ["고마웠던 일 하나를 말해 보세요."]


async def test_opening_uses_fast_model_first_and_duo_uses_two_voices():
    duo = {"lines": [{"speaker": "A", "text": "안녕하세요, 오늘도 왔어요."}, {"speaker": "B", "text": "또 왔냐고요? 반가워요."}]}
    llm, tts = ScriptLlm([duo]), FakeTts()
    await GeminiProducer(lambda: llm, tts).speak(request(kind="opening", dj="cheerful_duo", seconds=3))
    assert llm.requests[0].task == "realtime"
    assert llm.requests[0].data["dj"]["speakers"] == ["A", "B"]
    # 2인 토크는 대화 전체를 한 번에 합성한다(차례마다 합성하면 한도가 금방 바닥난다)
    assert tts.calls == [] and len(tts.dialogues) == 1
    turns, voices, styles = tts.dialogues[0]
    assert [speaker for speaker, _ in turns] == ["A", "B"] and voices == {"A": "Puck", "B": "Zephyr"}
    assert "energetic" in styles["A"] and "teasing" in styles["B"]
    assert all("not like an announcer" in style for style in styles.values())  # 아나운서 말고 친구 둘처럼


async def test_missing_next_song_is_rewritten_then_added_as_a_fixed_line():
    llm = ScriptLlm([{"lines": [{"speaker": "A", "text": GOOD}]}] * 3)
    spoken = await GeminiProducer(lambda: llm, FakeTts()).speak(request(next_track_title="창밖의 비"))
    assert len(llm.requests) == 3 and "창밖의 비" in llm.requests[1].data["problem"]
    assert spoken[-1].text == f"{GOOD} 다음 곡은 창밖의 비예요."  # 끝내 빠지면 고정 문장으로 곡을 소개한다


async def test_speech_tags_reach_the_voice_but_not_the_screen():
    duo = {
        "lines": [
            {"speaker": "A", "text": "아니 팀장님이 맞팔을 왜 걸어. <laugh>"},
            {"speaker": "B", "text": "몰라 <short pause> 망했다."},
        ]
    }
    tts = FakeTts()
    spoken = await GeminiProducer(lambda: ScriptLlm([duo]), tts).speak(request(kind="opening", dj="cheerful_duo", seconds=3))
    turns = tts.dialogues[0][0]
    assert turns[0][1].endswith("<laugh>") and "<short pause>" in turns[1][1]  # 음성 합성에는 표시를 넘긴다
    assert spoken[0].turns == (("A", "아니 팀장님이 맞팔을 왜 걸어."), ("B", "몰라 망했다."))  # 화면과 Pleos TTS에는 뺀다
    assert "<" not in spoken[0].text


async def test_duo_falls_back_to_turn_by_turn_when_dialogue_synthesis_fails():
    class NoDialogue(FakeTts):
        async def synthesize_dialogue(self, turns, voices, styles=None):
            raise RuntimeError("fail")

    duo = {"lines": [{"speaker": "A", "text": "안녕하세요, 오늘도 왔어요."}, {"speaker": "B", "text": "또 왔냐고요? 반가워요."}]}
    tts = NoDialogue()
    spoken = await GeminiProducer(lambda: ScriptLlm([duo]), tts).speak(request(kind="opening", dj="cheerful_duo", seconds=3))
    assert [voice for _, voice, _ in tts.calls] == ["Puck", "Zephyr"] and len(spoken) == 2


async def test_dialogue_request_names_each_turns_speaker():
    seen = []

    def handler(req: httpx.Request):
        seen.append(json.loads(req.content))
        return httpx.Response(200, json=audio_response(tiny_wav()))

    tts = GeminiTts("key", http=httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    await tts.synthesize_dialogue([("A", "왔어요?"), ("B", "왔죠!")], {"A": "Puck", "B": "Zephyr"}, {"A": "excited"})
    body = seen[0]
    assert body["generation_config"]["speech_config"] == {
        "speakers": [{"speaker": "A", "voice": "Puck"}, {"speaker": "B", "voice": "Zephyr"}]
    }
    content = body["input"][0]["content"]
    assert [c["text"] for c in content] == ["왔어요?", "왔죠!"]  # 본문에 "A:"를 붙이지 않는다
    assert content[0]["annotations"] == [{"type": "speech_metadata", "speaker": "A", "style": "excited"}]
    assert content[1]["annotations"] == [{"type": "speech_metadata", "speaker": "B"}]


async def test_chunk_size_splits_long_turns_at_sentence_ends():
    from seatmate.radio.producers import group_for_tts
    from seatmate.radio.script import ScriptLine

    lines = [ScriptLine("A", GOOD), ScriptLine("B", "맞아요. 저도 그래요."), ScriptLine("A", "그렇죠.")]
    assert group_for_tts(lines) == [("A", GOOD), ("B", "맞아요. 저도 그래요."), ("A", "그렇죠.")]
    assert group_for_tts(lines, max_chars=30)[:2] == [
        ("A", "좋은 관계는 작은 표현에서 자라요."),
        ("A", "오늘 고마웠던 일 하나를 말로 전해 보세요."),
    ]


async def test_text_only_when_tts_fails():
    class BrokenTts:
        async def synthesize(self, text, voice, style=None):
            raise RuntimeError("한도 초과")

    llm = ScriptLlm([{"lines": [{"speaker": "A", "text": GOOD}]}])
    spoken = await GeminiProducer(lambda: llm, BrokenTts()).speak(request())
    assert [(line.text, line.audio) for line in spoken] == [(GOOD, None)]


# ---------- 음성 합성 ----------


def audio_response(data: bytes):
    return {"steps": [{"type": "model_output", "content": [{"type": "audio", "data": base64.b64encode(data).decode()}]}]}


async def test_tts_request_format_and_retry_on_busy():
    seen = []

    def handler(req: httpx.Request):
        seen.append(json.loads(req.content))
        if len(seen) == 1:
            return httpx.Response(503)
        return httpx.Response(200, json=audio_response(tiny_wav()))

    tts = GeminiTts("key", http=httpx.AsyncClient(transport=httpx.MockTransport(handler)), backoff_sec=0)
    audio = await tts.synthesize("안녕하세요.", "Sulafat", "warm")
    assert audio[:4] == b"RIFF" and len(seen) == 2
    body = seen[0]
    assert body["model"] == "gemini-3.8-flash-tts"
    assert body["generation_config"] == {"speech_config": [{"voice": "Sulafat"}]}
    assert body["input"][0]["content"][0]["annotations"] == [{"type": "speech_metadata", "style": "warm"}]


async def test_tts_switches_model_and_wraps_raw_pcm():
    models = []

    def handler(req: httpx.Request):
        model = json.loads(req.content)["model"]
        models.append(model)
        if model == "gemini-3.8-flash-tts":
            return httpx.Response(429)
        return httpx.Response(200, json=audio_response(bytes(4800)))  # 헤더 없는 PCM 0.1초

    tts = GeminiTts("key", http=httpx.AsyncClient(transport=httpx.MockTransport(handler)), backoff_sec=0, retries=2)
    audio = await tts.synthesize("안녕하세요.", "Sulafat")
    assert models == ["gemini-3.8-flash-tts", "gemini-3.8-flash-tts", "gemini-3.8-flash-lite-tts"]
    with wave.open(io.BytesIO(audio)) as w:
        assert w.getframerate() == 24_000 and w.getnframes() == 2400


async def test_tts_gives_up_after_all_models():
    tts = GeminiTts(
        "key", http=httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(503))), backoff_sec=0, retries=1
    )
    try:
        await tts.synthesize("안녕", "Sulafat")
    except Exception as error:
        assert type(error).__name__ == "TtsError"
    else:
        raise AssertionError("실패해야 함")


async def test_tts_daily_limit_skips_model_without_waiting():
    models = []
    daily = "Rate limit exceeded for model gemini-3.8-flash-tts (limit: 10 requests per day on Free Tier). Please retry in 1h2m4s"

    def handler(req: httpx.Request):
        model = json.loads(req.content)["model"]
        models.append(model)
        if model == "gemini-3.8-flash-tts":
            return httpx.Response(429, json={"error": {"code": 429, "message": daily}})
        return httpx.Response(200, json=audio_response(tiny_wav()))

    tts = GeminiTts("key", http=httpx.AsyncClient(transport=httpx.MockTransport(handler)), backoff_sec=60)
    await tts.synthesize("안녕하세요.", "Sulafat")  # backoff가 60초여도 기다리지 않고 바로 넘어간다
    await tts.synthesize("또 왔어요.", "Sulafat")  # 하루 한도에 걸린 모델은 아예 부르지 않는다
    assert models == ["gemini-3.8-flash-tts", "gemini-3.8-flash-lite-tts", "gemini-3.8-flash-lite-tts"]


def test_retry_in_parsing():
    from seatmate.radio.tts import _retry_in

    assert _retry_in("Please retry in 1h2m4s or upgrade") == 3724
    assert _retry_in("Please retry in 37.5s") == 37
    assert _retry_in("no hint") is None


async def test_next_song_artist_reaches_the_script_model():
    llm = ScriptLlm([{"lines": [{"speaker": "A", "text": GOOD}]}])
    await GeminiProducer(lambda: llm, FakeTts()).speak(request(next_track_title="Going Home", next_track_artist="홀리즈나"))
    assert (llm.requests[0].data["nextSong"], llm.requests[0].data["nextSongArtist"]) == ("Going Home", "홀리즈나")


async def test_tts_moves_to_the_second_key_after_both_models_hit_the_daily_limit():
    seen = []
    daily = "limit: 10 requests per day on Free Tier. Please retry in 16h40m0s"

    def handler(req: httpx.Request):
        key, model = req.headers["x-goog-api-key"], json.loads(req.content)["model"]
        seen.append((key, model))
        if key == "first":
            return httpx.Response(429, json={"error": {"code": 429, "message": daily}})
        return httpx.Response(200, json=audio_response(tiny_wav()))

    tts = GeminiTts(("first", "second"), http=httpx.AsyncClient(transport=httpx.MockTransport(handler)), backoff_sec=60)
    await tts.synthesize("안녕하세요.", "Sulafat")
    await tts.synthesize("또 왔어요.", "Sulafat")  # 첫 키는 다시 부르지 않는다
    assert seen == [
        ("first", "gemini-3.8-flash-tts"),
        ("first", "gemini-3.8-flash-lite-tts"),
        ("second", "gemini-3.8-flash-tts"),
        ("second", "gemini-3.8-flash-tts"),
    ]


async def test_script_retries_with_the_spare_key_when_rate_limited():
    class Limited(ScriptLlm):
        async def generate(self, request):
            self.requests.append(request)
            return LlmFail(error="RATE_LIMITED", model="test", latency_ms=0)

    first, spare = Limited([]), ScriptLlm([{"lines": [{"speaker": "A", "text": GOOD}]}])
    spoken = await GeminiProducer(lambda: first, FakeTts(), spare_llm=lambda: spare).speak(request())
    assert spoken[0].text == GOOD and len(first.requests) == 1 and len(spare.requests) == 1


async def test_remaining_time_only_goes_to_corners_that_may_mention_it():
    vehicle = {"remainingMin": 21, "remainingKm": 9.5, "destination": "집", "wiperOn": True}
    for kind, hints, shown in (
        ("talk", (), False),
        ("talk", ("situation_changed",), True),
        ("opening", (), True),
        ("closing", (), True),
    ):
        llm = ScriptLlm([{"lines": [{"speaker": "A", "text": GOOD}]}])
        await GeminiProducer(lambda llm=llm: llm, FakeTts()).speak(request(kind=kind, vehicle=vehicle, hints=hints))
        situation = llm.requests[0].data["situation"]
        assert ("remainingMin" in situation) is shown, kind
        assert situation["destination"] == "집" and situation["wiperOn"] is True


async def test_a_rate_limited_model_hands_the_remaining_tries_to_the_other():
    class LimitedSummary(ScriptLlm):
        async def generate(self, request):
            if request.task == "summary":
                self.requests.append(request)
                return LlmFail(error="RATE_LIMITED", model="test", latency_ms=0)
            return await super().generate(request)

    talk = f"{GOOD} 다음 곡은 창밖의 비예요."
    llm = LimitedSummary([{"lines": "형식이 틀린 답"}, {"lines": [{"speaker": "A", "text": talk}]}])
    spoken = await GeminiProducer(lambda: llm, FakeTts()).speak(request(next_track_title="창밖의 비"))
    assert [r.task for r in llm.requests] == ["summary", "realtime", "realtime"]
    assert [line.text for line in spoken] == [talk]  # 고정 대본으로 떨어지지 않는다


async def test_only_the_needed_prompt_parts_are_sent():
    llm = ScriptLlm([{"lines": [{"speaker": "A", "text": GOOD}]}])
    await GeminiProducer(lambda: llm, FakeTts()).speak(request())
    duo = ScriptLlm([{"lines": [{"speaker": "A", "text": "아니 잠깐만."}, {"speaker": "B", "text": "뭐라고?"}]}])
    await GeminiProducer(lambda: duo, FakeTts()).speak(request(dj="cheerful_duo", seconds=1))
    solo_system, duo_system = llm.requests[0].system, duo.requests[0].system
    assert "2인 토크(" not in solo_system and "2인 토크(" in duo_system
    assert "사연 코너(" not in solo_system and "facts" not in llm.requests[0].data
    assert len(duo_system) < 3200  # 지시문을 줄였다(예전 3,523자)


async def test_a_model_that_is_rate_limited_on_both_keys_rests_for_a_while():
    class LimitedSummary(ScriptLlm):
        async def generate(self, request):
            if request.task == "summary":
                self.requests.append(request)
                return LlmFail(error="RATE_LIMITED", model="test", latency_ms=0)
            return await super().generate(request)

    talk = {"lines": [{"speaker": "A", "text": GOOD}]}
    llm = LimitedSummary([talk, talk])
    producer = GeminiProducer(lambda: llm, FakeTts())
    await producer.speak(request())
    await producer.speak(request())  # 두 번째 코너는 쉬는 모델을 부르지 않는다
    assert [r.task for r in llm.requests] == ["summary", "realtime", "realtime"]


async def test_a_short_but_whole_script_is_not_rewritten():
    llm = ScriptLlm([{"lines": [{"speaker": "A", "text": GOOD}]}])  # 목표 120자에 60자 남짓
    await GeminiProducer(lambda: llm, FakeTts()).speak(request(seconds=20))
    assert len(llm.requests) == 1
