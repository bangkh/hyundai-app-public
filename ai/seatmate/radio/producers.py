"""DJ 멘트 만들기. 대본(문장들)과 문장마다의 음성을 돌려준다.

- MockProducer: 키 없이 정해진 대본과 말소리 비슷한 임시 소리. 앱(C) 재생기 개발과 테스트용.
- GeminiProducer: Gemini 대본(코너마다 따로, 검사 후 다시 쓰기) + Gemini 음성 합성(문장마다).
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Protocol

from ..agent.sentences import SentenceSplitter
from ..llm import LlmClient, LlmRequest
from ..time_utils import SEOUL, seoul_date_time
from .audio import MOCK_RATE, tone_voice, wav_bytes
from .catalog import DJ_TYPES, TOPICS
from .script import (
    CHARS_PER_SECOND,
    STORY_PROMPT,
    STORY_SCHEMA,
    SYSTEM_PROMPT,
    ScriptLine,
    check_script,
    check_story_frame,
    parse_script,
    parse_story_frame,
    response_schema,
    situation_for_script,
)
from .stories import Story
from .tts import GeminiTts

logger = logging.getLogger("seatmate.radio")


@dataclass(frozen=True)
class ScriptRequest:
    kind: str  # opening | story | talk | closing
    target_sec: int
    topic: str
    dj: str
    now_ms: int
    vehicle: dict[str, Any] | None = None
    reason: str | None = None
    hints: tuple[str, ...] = ()  # 차량 데이터에서 온 내용 힌트. 예: long_drive(오래 운전함)
    story: Story | None = None  # 사연 코너에서 읽을 온에어 사연. 없으면 이야기를 지어낸다
    next_track_title: str | None = None  # 이 멘트 다음에 나갈 곡
    recent_texts: tuple[str, ...] = field(default_factory=tuple)  # 이번 방송에서 앞서 한 멘트(반복 방지)


@dataclass(frozen=True)
class SpokenLine:
    text: str
    # WAV. None이면 서버가 음성을 만들지 못한 것이다(한도 초과 등). 앱이 Pleos TTS로 text를 읽는다.
    audio: bytes | None


class Producer(Protocol):
    async def speak(self, request: ScriptRequest) -> list[SpokenLine]: ...


def split_sentences(text: str) -> list[str]:
    splitter = SentenceSplitter()
    return splitter.push(text) + splitter.flush()


def _time_greeting(now_ms: int) -> str:
    hour = datetime.fromtimestamp(now_ms / 1000, SEOUL).hour
    if 5 <= hour < 11:
        return "상쾌한 아침이에요."
    if 11 <= hour < 17:
        return "나른한 오후네요."
    if 17 <= hour < 22:
        return "하루 마무리하는 저녁이에요."
    return "조용한 밤이에요."


_STORIES = {
    "stock": "오늘의 이야기 한 편 들려드릴게요. 남들 수익 이야기에 마음이 급해졌던 한 직장인이 있었어요. 어느 날 화면을 끄고 왜 투자를 시작했는지 노트에 적어 봤대요. 그날부터는 남의 속도가 아니라 자기 속도로 가기로 했답니다.",
    "love": "오늘의 이야기 한 편 들려드릴게요. 사소한 일로 다툰 커플이 있었어요. 먼저 연락하기가 그렇게 어렵더래요. 결국 둘 다 같은 시간에 미안하다는 문자를 보냈다고 해요.",
    "idol": "오늘의 이야기 한 편 들려드릴게요. 티켓팅에 세 번 연속 실패한 팬이 있었어요. 속상해하던 그때, 같은 팬 친구가 남는 자리 하나를 나눠 줬대요. 그날 공연보다 그 친구가 더 오래 기억에 남았다고 해요.",
    "society": "오늘의 이야기 한 편 들려드릴게요. 장바구니 물가가 올라 고민이 많았던 분이 있었어요. 동네 이웃들과 반찬을 나눠 만들기 시작했대요. 돈도 아끼고 이웃도 생겼다고 해요.",
}
_TALKS = {
    "stock": "투자할 때 제일 흔들리기 쉬운 건 마음이에요. 나만의 원칙을 하나 정해 두면 소문에 덜 흔들려요.",
    "love": "좋은 관계는 큰 이벤트보다 작은 표현에서 자라요. 오늘 고마웠던 일 하나를 말로 전해 보세요.",
    "idol": "좋아하는 마음은 일상을 버티게 하는 힘이 되죠. 오늘 하루도 그 힘으로 잘 버티셨어요.",
    "society": "출퇴근길이 길어질수록 내 시간은 줄어들죠. 오늘은 이 시간만큼은 나를 위해 쓰셨으면 해요.",
}


def ieyo(word: str) -> str:
    """받침이 있으면 "이에요", 없으면 "예요". 예: 창밖의 비 → 창밖의 비예요, 퇴근길 → 퇴근길이에요."""
    code = ord(word[-1]) - 0xAC00 if word else -1
    if 0 <= code < 11172 and code % 28 == 0:
        return f"{word}예요"
    return f"{word}이에요"


def mock_story_frame(story: Story) -> tuple[str, str]:
    """사연 앞뒤의 고정 소개·반응. 지어낸 사연이면 누가 보냈다고 하지 않는다."""
    intro = (
        "오늘의 이야기 한 편 들려드릴게요." if story.fiction or not story.author else f"{story.author}님이 보내 주신 사연이에요."
    )
    return f"{intro} 제목은 {ieyo(story.title)}.", "듣고 보니 저도 그런 날이 있었던 것 같아요."


def mock_script(request: ScriptRequest) -> str:
    """정해진 대본. 실제 대본과 같은 규칙(실존 인물·숫자 지어내기 없음)을 지킨다."""
    dj = DJ_TYPES[request.dj]
    topic = TOPICS[request.topic]
    vehicle = request.vehicle or {}
    parts: list[str] = []
    if request.kind == "opening":
        parts.append(f"안녕하세요, {dj['name']}입니다. {_time_greeting(request.now_ms)}")
        if vehicle.get("destination") and vehicle.get("remainingMin") is not None:
            parts.append(f"{vehicle['destination']}까지 {vehicle['remainingMin']}분, 함께 가요.")
        if vehicle.get("wiperOn"):
            parts.append("비가 오네요, 천천히 가요.")
        if (vehicle.get("occupants") or 0) >= 2 or vehicle.get("passengerSeated"):
            parts.append("오늘은 함께 듣고 계시네요.")
        parts.append(f"오늘의 주제는 {ieyo(topic['label'])}.")
    elif request.kind == "story" and request.story is not None:
        intro, reaction = mock_story_frame(request.story)
        parts += [intro, request.story.body, reaction]
    elif request.kind == "story":
        parts.append(_STORIES[request.topic])
    elif request.kind == "talk":
        parts.append(_TALKS[request.topic])
    elif request.kind == "closing":
        place = f"{vehicle['destination']}에 " if vehicle.get("destination") else ""
        parts.append(f"곧 {place}도착이에요. 오늘 방송은 여기까지예요. 조심히 들어가세요.")
    if "long_drive" in request.hints and request.kind in ("story", "talk"):
        parts.append("오래 달리셨네요. 다음 쉼터에서 잠깐 쉬어 가도 좋아요.")
    if request.next_track_title and request.kind != "closing":
        parts.append(f"다음 곡은 {ieyo(request.next_track_title)}.")
    return " ".join(parts)


class MockProducer:
    """time_scale: 임시 소리 길이 배율. 1이면 실제 낭독 길이(초당 5자), 0.3이면 그 30%."""

    def __init__(self, time_scale: float = 0.3) -> None:
        self.time_scale = time_scale

    async def speak(self, request: ScriptRequest) -> list[SpokenLine]:
        lines = []
        for sentence in split_sentences(mock_script(request)):
            seconds = max(0.6, len(sentence) / 5 * self.time_scale)
            lines.append(SpokenLine(sentence, wav_bytes(tone_voice(seconds), MOCK_RATE)))
        return lines


# ---------- 실제: Gemini 대본 + Gemini 음성 합성 ----------

# 코너 종류별 말투 지시(음성 합성의 style). DJ 말투 뒤에 붙인다.
_KIND_STYLE = {
    "opening": "bright, welcoming opening",
    "story": "warm storytelling",
    "talk": "conversational",
    "closing": "gentle sign-off",
}
# 짧고 바로 나가야 하는 코너는 빠른 모델(realtime), 나머지는 정확성 우선 모델(summary)부터 쓴다.
_FAST_KINDS = {"opening", "closing"}


def group_for_tts(lines: list[ScriptLine], max_chars: int = 0) -> list[tuple[str, str]]:
    """음성 합성 요청을 줄이려고 같은 화자가 이어서 하는 말을 한 덩어리로 묶는다.

    무료 등급은 음성 합성이 모델마다 하루 10번이라 문장마다 만들면 짧은 방송 하나도 못 만든다.
    max_chars가 0이면 화자가 바뀔 때만 나누고, 0보다 크면 그 길이를 넘지 않게 문장 경계에서 나눈다.
    덩어리가 크면 앱이 멘트를 멈출 수 있는 지점도 줄어든다(덩어리가 끝나는 곳에서만 멈출 수 있다).
    """
    chunks: list[tuple[str, str]] = []
    for line in lines:
        for sentence in split_sentences(line.text):
            if chunks and chunks[-1][0] == line.speaker and (max_chars <= 0 or len(chunks[-1][1]) + len(sentence) < max_chars):
                chunks[-1] = (line.speaker, f"{chunks[-1][1]} {sentence}")
            else:
                chunks.append((line.speaker, sentence))
    return chunks


class GeminiProducer:
    def __init__(self, llm: Callable[[], LlmClient], tts: GeminiTts, chunk_chars: int = 0) -> None:
        self._llm = llm
        self._tts = tts
        self._chunk_chars = chunk_chars

    async def speak(self, request: ScriptRequest) -> list[SpokenLine]:
        dj = DJ_TYPES[request.dj]
        voices: dict[str, str] = dj["voices"]
        if request.kind == "story" and request.story is not None:
            lines = await self._story_lines(request, list(voices))
        else:
            lines = await self._write(request, list(voices))
        chunks = group_for_tts(lines, self._chunk_chars)
        style = f"{dj['style']}; {_KIND_STYLE.get(request.kind, '')}"
        audio = await asyncio.gather(*(self._synthesize(text, voices[speaker], style) for speaker, text in chunks))
        return [SpokenLine(text, clip) for (_, text), clip in zip(chunks, audio, strict=True)]

    async def _synthesize(self, text: str, voice: str, style: str) -> bytes | None:
        try:
            return await self._tts.synthesize(text, voice, style)
        except Exception:
            logger.warning("음성을 만들지 못해 글자만 보냄(앱이 Pleos TTS로 읽음)")
            return None

    async def _write(self, request: ScriptRequest, speakers: list[str]) -> list[ScriptLine]:
        target = max(30, int(request.target_sec * CHARS_PER_SECOND))
        first = "realtime" if request.kind in _FAST_KINDS else "summary"
        second = "summary" if first == "realtime" else "realtime"
        llm = self._llm()
        problem = None
        fallback: list[ScriptLine] | None = None  # 길이만 아쉬운 대본(끝내 고쳐지지 않으면 이걸 쓴다)
        for task in (first, first, second):
            result = await llm.generate(
                LlmRequest(
                    task=task,  # type: ignore[arg-type]
                    system=SYSTEM_PROMPT,
                    data=self._data(request, speakers, target, problem),
                    response_schema=response_schema(speakers),
                    parse=lambda value: parse_script(value, speakers),
                    mock=lambda: {"lines": [{"speaker": "A", "text": mock_script(request)}]},
                    max_output_tokens=2048,
                )
            )
            if not result.ok:
                logger.warning("대본 생성 실패 %s(%s): %s", request.kind, task, result.error)  # type: ignore[union-attr]
                continue
            lines = result.value  # type: ignore[union-attr]
            found = check_script(lines, topic=request.topic, target_chars=target, has_facts=False)
            if found is None:
                return lines
            logger.info("대본 다시 쓰기 %s: %s", request.kind, found.message)
            problem = found.message
            if not found.severe:
                fallback = lines
        if fallback is not None:
            return fallback
        logger.warning("대본을 쓰지 못해 고정 대본을 씀: %s", request.kind)
        return [ScriptLine("A", mock_script(request))]

    async def _story_lines(self, request: ScriptRequest, speakers: list[str]) -> list[ScriptLine]:
        """온에어 사연 코너: LLM은 소개와 반응만 쓰고, 본문은 그대로 읽는다. 2인 토크면 반응은 B가 한다."""
        story = request.story
        assert story is not None
        target = max(60, int(request.target_sec * CHARS_PER_SECOND) - len(story.body))
        llm = self._llm()
        problem = None
        frame: tuple[str, str] | None = None
        for task in ("summary", "summary", "realtime"):
            data = self._data(request, speakers, target, problem)
            data["story"] = {"title": story.title, "body": story.body, "fiction": story.fiction, "author": story.author}
            result = await llm.generate(
                LlmRequest(
                    task=task,  # type: ignore[arg-type]
                    system=STORY_PROMPT,
                    data=data,
                    response_schema=STORY_SCHEMA,
                    parse=parse_story_frame,
                    mock=lambda: dict(zip(("intro", "reaction"), mock_story_frame(story), strict=True)),
                    max_output_tokens=1024,
                )
            )
            if not result.ok:
                logger.warning("사연 소개 생성 실패(%s): %s", task, result.error)  # type: ignore[union-attr]
                continue
            intro, reaction = result.value  # type: ignore[union-attr,misc]
            found = check_story_frame(intro, reaction, fiction=story.fiction, topic=request.topic, target_chars=target)
            if found is None:
                frame = (intro, reaction)
                break
            logger.info("사연 소개 다시 쓰기: %s", found.message)
            problem = found.message
            if not found.severe:
                frame = (intro, reaction)
        if frame is None:
            logger.warning("사연 소개를 쓰지 못해 고정 문장을 씀")
            frame = mock_story_frame(story)
            if request.next_track_title:
                frame = (frame[0], f"{frame[1]} 다음 곡은 {ieyo(request.next_track_title)}.")
        reacting = "B" if "B" in speakers else "A"
        return [ScriptLine("A", frame[0]), ScriptLine("A", story.body), ScriptLine(reacting, frame[1])]

    def _data(self, request: ScriptRequest, speakers: list[str], target: int, problem: str | None) -> dict[str, Any]:
        dj = DJ_TYPES[request.dj]
        return {
            "dj": {"name": dj["name"], "persona": dj["persona"], "speakers": speakers},
            "topic": TOPICS[request.topic],
            "kind": request.kind,
            "reason": request.reason,
            "targetChars": target,
            "now": seoul_date_time(request.now_ms),
            "situation": situation_for_script(request.vehicle),
            "hints": {"longDrive": True} if "long_drive" in request.hints else None,
            "nextSong": request.next_track_title,
            "recentTexts": list(request.recent_texts[-6:]),
            "facts": None,
            "problem": problem,
        }
