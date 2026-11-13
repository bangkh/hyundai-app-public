"""DJ 멘트 만들기. 대본(문장들)과 문장마다의 음성을 돌려준다.

- MockProducer: 키 없이 정해진 대본과 말소리 비슷한 임시 소리. 앱(C) 재생기 개발과 테스트용.
- GeminiProducer: Gemini 대본(코너마다 따로, 검사 후 다시 쓰기) + Gemini 음성 합성(문장마다).
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Protocol

from ..agent.sentences import SentenceSplitter
from ..llm import LlmClient, LlmRequest
from ..time_utils import SEOUL, seoul_date_time
from .audio import MOCK_RATE, tone_voice, wav_bytes
from .catalog import DJ_TYPES, TOPICS, has_passenger
from .script import (
    CHARS_PER_SECOND,
    ScriptLine,
    check_script,
    check_story_frame,
    parse_script,
    parse_story_frame,
    plain_text,
    response_schema,
    situation_for_script,
    story_schema,
    system_prompt,
)
from .stories import Story
from .tts import GeminiTts

logger = logging.getLogger("seatmate.radio")

AFTER_SONG_INTRO_CHARS = 60  # 곡 뒤 사연 소개에 더 주는 글자 수(곡을 받고 숨 고르는 한두 마디)
# 사연 소개와 본문 사이, 본문과 반응 사이의 짧은 멈춤. 음성 합성에만 넘기고 화면 글자에서는 뺀다(plain_text).
# 셋을 한 번에 합성하니 멈춤 없이 이어 읽어서 사연이 갑자기 시작하는 느낌이었다.
PAUSE = " <short pause>"
STORY_FRAME_MAX_CHARS = 100  # 소개와 짧은 감상 한 가지만 요청한다.
RECENT_CHARS = 160  # 앞 코너 요약(소재가 겹치지 않게)의 코너당 최대 글자 수
# 두 키 모두 요청 제한(429)이면 그 모델은 이 시간 동안 부르지 않는다. 녹음에서 하루 한도가 바닥난 모델에 429를 65번 받았다.
TEXT_COOLDOWN_SEC = 300


@dataclass(frozen=True)
class ScriptRequest:
    kind: str  # opening | story | talk | closing
    target_sec: int
    topic: str  # 이 코너의 주제(고른 주제를 돌아가며 쓴다)
    dj: str
    now_ms: int
    vehicle: dict[str, Any] | None = None
    reason: str | None = None
    hints: tuple[str, ...] = ()  # 차량 데이터에서 온 내용 힌트. 예: long_drive(오래 운전함)
    story: Story | None = None  # 사연 코너에서 읽을 온에어 사연. 없으면 이야기를 지어낸다
    topics: tuple[str, ...] = ()  # 듣는 사람이 고른 주제 전체(오프닝에서 소개)
    next_track_title: str | None = None  # 이 멘트 다음에 나갈 곡
    next_track_artist: str | None = None  # 그 곡의 아티스트(DJ가 읽는 이름)
    recent_texts: tuple[str, ...] = field(default_factory=tuple)  # 이번 방송에서 앞서 한 멘트(반복 방지)
    previous: dict[str, Any] | None = None  # 바로 앞 코너(kind, lastLine, storyTitle 또는 song·artist). 첫 문장이 이어 받는다


@dataclass(frozen=True)
class SpokenLine:
    text: str
    # WAV. None이면 서버가 음성을 만들지 못한 것이다(한도 초과 등). 앱이 Pleos TTS로 text를 읽는다.
    audio: bytes | None
    turns: tuple[tuple[str, str], ...] = ()  # 2인 토크를 한 번에 합성했으면 (화자, 말) 차례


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
    "일상": "오늘의 이야기 한 편 들려드릴게요. 알람을 다섯 개나 맞춰 두고도 마지막 알람에만 일어나는 분이 있었어요. 앞의 네 개를 지웠더니 이번엔 마지막 알람을 못 믿겠더래요. 결국 다시 다섯 개가 됐답니다.",
    "직장": "오늘의 이야기 한 편 들려드릴게요. 회의 시간을 잘못 알아 한 시간 일찍 도착한 신입이 있었어요. 빈 회의실에서 발표 연습을 몇 번이나 했대요. 덕분에 그날 발표가 제일 매끄러웠다고 해요.",
    "연애": "오늘의 이야기 한 편 들려드릴게요. 사소한 일로 다툰 커플이 있었어요. 먼저 연락하기가 그렇게 어렵더래요. 결국 둘 다 같은 시간에 미안하다는 문자를 보냈다고 해요.",
    "자동차": "오늘의 이야기 한 편 들려드릴게요. 처음 산 중고차에 이름을 붙여 준 분이 있었어요. 아침마다 잘 부탁한다고 인사를 했대요. 십 년이 지난 지금도 그 차를 타고 다닌다고 해요.",
    "게임": "오늘의 이야기 한 편 들려드릴게요. 어릴 때 형제끼리 매일 게임기 차례를 두고 다퉜던 분이 있었어요. 어른이 된 지금은 주말마다 온라인으로 같이 게임을 한대요. 그때 싸우던 이야기가 제일 재밌는 안줏거리라고 해요.",
    "IT": "오늘의 이야기 한 편 들려드릴게요. 부모님께 영상 통화를 알려 드린 분이 있었어요. 처음엔 화면에 이마만 나오셨대요. 지금은 부모님이 먼저 영상 통화를 거신다고 해요.",
    "미스터리": "오늘의 이야기 한 편 들려드릴게요. 퇴근해 보니 현관 앞에 우산이 하나 놓여 있었대요. 아무리 찾아도 주인이 없었는데, 다음 날 비가 오자 그 우산이 딱 필요했다고 해요. 지금도 누가 두고 간 건지 모른대요.",
    "반려동물": "오늘의 이야기 한 편 들려드릴게요. 퇴근 시간만 되면 현관 앞에서 기다리는 강아지가 있었어요. 하루는 일찍 들어갔더니 깜짝 놀라 짖었대요. 그날 이후로는 시간을 정확히 지켜 들어간다고 해요.",
    "군대": "오늘의 창작 이야기 한 편 들려드릴게요. 군 생활 중 빨래에 이름을 적어 둔 사람이 있었어요. 어느 날 자기 양말에 옆자리 동료 이름이 적혀 있었대요. 알고 보니 서로 같은 색 양말에 이름을 잘못 쓴 거였어요.",
    "역사소설": "오늘은 역사적 사실이 아닌 창작 이야기예요. 옛 마을의 서당에서 붓을 잃어버린 학동이 있었어요. 한참 찾다가 자기 귀 뒤에 꽂아 둔 걸 발견했대요. 그날은 글씨보다 친구들 웃음소리가 더 오래 남았어요.",
    "잡학": "오늘의 창작 이야기예요. 평소 쓰는 말이 갑자기 낯설어진 사람이 있었어요. 물고기에는 고기가 붙는데 새에는 왜 안 붙을까 궁금했대요. 정답을 찾기 전에 친구와 이상한 동물 이름만 한참 만들었다고 해요.",
}
_TALKS = {
    "일상": "별일 없는 하루가 사실 제일 고마운 하루예요. 오늘 하루 중 기억하고 싶은 장면 하나만 떠올려 보세요.",
    "직장": "일이 많은 날일수록 작은 끝맺음이 힘이 돼요. 오늘 끝낸 일 하나만 떠올리며 스스로를 칭찬해 주세요.",
    "연애": "좋은 관계는 큰 이벤트보다 작은 표현에서 자라요. 오늘 고마웠던 일 하나를 말로 전해 보세요.",
    "자동차": "차 안은 나만의 작은 방 같아요. 오늘은 이 시간을 좋아하는 노래와 함께 천천히 즐겨 보세요.",
    "게임": "게임이 재밌는 건 이기고 지는 것보다 같이 웃는 순간 때문이죠. 오늘 같이 웃었던 사람을 떠올려 보세요.",
    "IT": "편리한 기술도 결국 사람 사이를 잇는 데 쓰일 때 가장 빛나요. 오늘은 오랜만에 안부 메시지 하나 보내 보세요.",
    "미스터리": "설명할 수 없는 일이 가끔 하루를 재밌게 만들어요. 오늘 이상하게 맞아떨어진 일이 있었는지 떠올려 보세요.",
    "반려동물": "집에서 기다리는 작은 친구가 있다는 건 큰 위로예요. 오늘 저녁엔 조금 더 오래 쓰다듬어 주세요.",
    "군대": "군 생활 이야기에서 같은 색 양말을 구분하던 장면이 떠올라요. 이름표는 작아도 찾을 때는 누구보다 눈에 잘 띄죠.",
    "역사소설": "역사소설 속 인물이 편지를 쓰다 먹물을 엎지르는 장면을 상상해 봤어요. 편지 내용보다 얼룩을 어떻게 가릴지가 더 급했겠죠. 지어낸 장면인데도 괜히 손부터 바빠져요.",
    "잡학": "매일 쓰는 단어도 소리 내어 반복하면 갑자기 낯설어질 때가 있어요. 오늘은 익숙한 말에서 시작한 질문 하나를 가볍게 떠올려 봐요. 모르는 건 모르는 채로 이야기해도 재밌으니까요.",
}


def ieyo(word: str) -> str:
    """받침이 있으면 "이에요", 없으면 "예요". 예: 창밖의 비 → 창밖의 비예요, 퇴근길 → 퇴근길이에요."""
    code = ord(word[-1]) - 0xAC00 if word else -1
    if 0 <= code < 11172 and code % 28 == 0:
        return f"{word}예요"
    return f"{word}이에요"


def gwa(word: str) -> str:
    """받침이 있으면 "과", 없으면 "와". 예: 일상과, 자동차와."""
    code = ord(word[-1]) - 0xAC00 if word else -1
    return f"{word}와" if 0 <= code < 11172 and code % 28 == 0 else f"{word}과"


def topic_list(labels: list[str]) -> str:
    """주제 이름을 말로 잇는다. 예: 일상 / 일상과 연애 / 일상, 연애, IT"""
    if len(labels) == 2:
        return f"{gwa(labels[0])} {labels[1]}"
    return ", ".join(labels)


def mock_story_frame(story: Story) -> tuple[str, str]:
    """사연 앞뒤의 고정 소개·반응. 지어낸 사연이거나 분류가 있는 사연(작성자는 출처 표기)이면 누가 보냈다고 하지 않는다."""
    told_by_listener = not story.fiction and story.author and story.content_kind is None
    intro = f"{story.author}님이 보내 주신 사연이에요." if told_by_listener else "오늘의 이야기 한 편 들려드릴게요."
    return f"{intro} 제목은 {ieyo(story.spoken_title)}.", "듣고 보니 저도 그런 날이 있었던 것 같아요."


def mock_script(request: ScriptRequest) -> str:
    """정해진 대본. 실제 대본과 같은 규칙(실존 인물·숫자 지어내기 없음)을 지킨다."""
    dj = DJ_TYPES[request.dj]
    vehicle = request.vehicle or {}
    parts: list[str] = []
    if request.kind == "opening":
        parts.append(f"안녕하세요, {dj['name']}입니다. {_time_greeting(request.now_ms)}")
        if vehicle.get("destination") and vehicle.get("remainingMin") is not None:
            parts.append(f"{vehicle['destination']}까지 {vehicle['remainingMin']}분, 함께 가요.")
        if vehicle.get("wiperOn"):
            parts.append("비가 오네요, 천천히 가요.")
        if has_passenger(vehicle):
            parts.append("오늘은 함께 듣고 계시네요.")
        labels = [TOPICS[t]["label"] for t in (request.topics or (request.topic,))]
        parts.append(f"오늘은 {topic_list(labels)} 이야기를 준비했어요.")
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
        parts.append(next_song_line(request))
    return " ".join(parts)


def _song_words(request: ScriptRequest) -> str:
    """대본에 영어로 나와도 되는 말: 다음 곡 제목과 아티스트."""
    return f"{request.next_track_title or ''} {request.next_track_artist or ''}"


def _without_body(reaction: str | list[ScriptLine], body: str) -> str | list[ScriptLine]:
    """소개나 반응에서 사연 본문의 문장을 그대로 옮긴 부분을 뺀다. 다 빠지면 빈 값(그러면 고정 문장을 쓴다)."""
    sentences = [s for s in split_sentences(body) if len(s) >= 8]

    def clean(text: str) -> str:
        for sentence in sentences:
            text = text.replace(sentence, " ")
        return " ".join(text.split())

    if isinstance(reaction, str):
        return clean(reaction)
    lines = [ScriptLine(line.speaker, clean(line.text)) for line in reaction]
    return [line for line in lines if line.text]


def _switch_if_limited(tasks: list[str], task: str, error: str) -> None:
    """요청 제한(429)에 걸린 모델은 남은 시도에서 빼고 다른 모델로 시도한다.

    녹음에서 정확성 우선 모델이 두 키 모두 429인데 같은 모델로 다시 보내다가, 마지막 한 번만 빠른 모델로 가서
    형식이 틀리자 고정 대본이 나갔다.
    """
    if error == "RATE_LIMITED":
        other = "realtime" if task == "summary" else "summary"
        tasks[:] = [other if t == task else t for t in tasks]


def _situation(request: ScriptRequest) -> dict[str, Any] | None:
    """대본에 넘길 차량 상황. 남은 시간은 오프닝·클로징·길 상황이 바뀐 코너에만 넘긴다.

    모든 코너에 넘기면 코너마다 "남은 21분 동안은"으로 끝난다(녹음에서 코너 열여섯 개 중 열 개).
    """
    situation = situation_for_script(request.vehicle)
    if situation and request.kind in ("story", "talk") and "situation_changed" not in request.hints:
        situation = {k: v for k, v in situation.items() if k not in ("remainingMin", "remainingKm")} or None
    return situation


def _story_before_talk(request: ScriptRequest) -> str | None:
    """토크 바로 앞이 사연이면 그 제목. 토크가 사연을 다시 요약했는지 볼 때 쓴다."""
    previous = request.previous or {}
    return previous.get("storyTitle") if request.kind == "talk" and previous.get("kind") == "story" else None


def _traffic_just_changed(request: ScriptRequest) -> bool:
    """길이 막히기 시작한 직후의 코너인지(정체 정보가 있고, 길 상황이 바뀌었다는 힌트가 붙었다)."""
    return "situation_changed" in request.hints and _has_traffic(request)


def _has_traffic(request: ScriptRequest) -> bool:
    situation = situation_for_script(request.vehicle) or {}
    return bool(situation.get("trafficDelayMin") or situation.get("jams"))


def _with_next_song(lines: list[ScriptLine], request: ScriptRequest) -> list[ScriptLine]:
    """다시 써도 다음 곡 소개가 빠졌으면 고정 문장으로 붙인다(곡이 소개 없이 나가지 않게)."""
    title = request.next_track_title
    if not title or title.lower() in " ".join(line.text for line in lines).lower():
        return lines
    return [*lines, ScriptLine(lines[-1].speaker if lines else "A", next_song_line(request))]


def next_song_line(request: ScriptRequest) -> str:
    if request.next_track_artist:
        return f"다음 곡, {request.next_track_artist}의 {request.next_track_title} 들려드릴게요."
    return f"다음 곡은 {ieyo(request.next_track_title or '')}."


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


def _hints(hints: tuple[str, ...]) -> dict[str, bool] | None:
    names = {"long_drive": "longDrive", "situation_changed": "situationChanged"}
    return {names[h]: True for h in hints if h in names} or None


class GeminiProducer:
    def __init__(
        self,
        llm: Callable[[], LlmClient],
        tts: GeminiTts,
        chunk_chars: int = 0,
        spare_llm: Callable[[], LlmClient] | None = None,
    ) -> None:
        self._llm = llm
        self._spare_llm = spare_llm  # 다른 키(다른 프로젝트)로 만든 클라이언트. 요청 제한에 걸리면 이걸로 한 번 더
        self._tts = tts
        self._chunk_chars = chunk_chars
        self._cooldown: dict[str, float] = {}  # 모델(task) → 다시 불러도 되는 시각(time.monotonic)

    async def _generate(self, request: LlmRequest) -> Any:
        result = await self._llm().generate(request)
        if not result.ok and result.error == "RATE_LIMITED" and self._spare_llm is not None:  # type: ignore[union-attr]
            logger.info("대본 요청 제한: 다른 키로 다시 요청")
            result = await self._spare_llm().generate(request)
        if not result.ok and result.error == "RATE_LIMITED":  # type: ignore[union-attr]
            logger.warning("대본 모델 %s 요청 제한: %d초 동안 다른 모델로", request.task, TEXT_COOLDOWN_SEC)
            self._cooldown[request.task] = time.monotonic() + TEXT_COOLDOWN_SEC
        return result

    def _tries(self, tasks: list[str]) -> list[str]:
        """이번 대본의 시도 순서. 요청 제한으로 쉬는 모델은 다른 모델로 바꾼다(둘 다 쉬면 그대로)."""
        now = time.monotonic()
        resting = {task for task, until in self._cooldown.items() if until > now}
        swap = {"summary": "realtime", "realtime": "summary"}
        return [swap[t] if t in resting and swap[t] not in resting else t for t in tasks]

    async def speak(self, request: ScriptRequest) -> list[SpokenLine]:
        dj = DJ_TYPES[request.dj]
        voices: dict[str, str] = dj["voices"]
        if request.kind == "story" and request.story is not None:
            lines = await self._story_lines(request, list(voices))
        else:
            lines = await self._write(request, list(voices))
        chunks = group_for_tts(lines, self._chunk_chars)
        style = f"{dj['style']}; {_KIND_STYLE.get(request.kind, '')}"
        if len({speaker for speaker, _ in chunks}) == 2:
            # 2인 토크: 차례마다 합성하면 멘트 하나에 열 번 가까이 걸린다. 대화 전체를 한 번에 합성한다.
            styles = {
                speaker: f"{dj.get('styles', {}).get(speaker, dj['style'])}; {_KIND_STYLE.get(request.kind, '')}"
                for speaker in voices
            }
            try:
                clip = await self._tts.synthesize_dialogue(chunks, voices, styles)
                turns = tuple((speaker, plain_text(text)) for speaker, text in chunks)
                return [SpokenLine(" ".join(text for _, text in turns), clip, turns)]
            except Exception:
                logger.warning("대화 한 번에 합성 실패: 차례마다 합성해 본다")
        audio = await asyncio.gather(*(self._synthesize(text, voices[speaker], style) for speaker, text in chunks))
        # 음성에는 <laugh> 같은 표시를 넘기고, 화면 글자(음성이 없으면 앱이 Pleos TTS로 읽는 글자)에서는 뺀다.
        return [SpokenLine(plain_text(text), clip) for (_, text), clip in zip(chunks, audio, strict=True)]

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
        problem = None
        fallback: list[ScriptLine] | None = None  # 길이만 아쉬운 대본(끝내 고쳐지지 않으면 이걸 쓴다)
        tasks = self._tries([first, first, second])
        while tasks:
            task = tasks.pop(0)
            result = await self._generate(
                LlmRequest(
                    task=task,  # type: ignore[arg-type]
                    system=system_prompt(speakers),
                    data=self._data(request, speakers, target, problem),
                    response_schema=response_schema(speakers),
                    parse=lambda value: parse_script(value, speakers),
                    mock=lambda: {"lines": [{"speaker": "A", "text": mock_script(request)}]},
                    max_output_tokens=2048,
                )
            )
            if not result.ok:
                logger.warning("대본 생성 실패 %s(%s): %s", request.kind, task, result.error)  # type: ignore[union-attr]
                _switch_if_limited(tasks, task, result.error)  # type: ignore[union-attr]
                continue
            lines = result.value  # type: ignore[union-attr]
            found = check_script(
                lines,
                topic=request.topic,
                target_chars=target,
                has_facts=False,
                allowed_latin=_song_words(request),
                next_song=request.next_track_title,
                traffic=_has_traffic(request),
                mention_traffic=_traffic_just_changed(request),
                echo=(request.previous or {}).get("lastLine"),
                retold_story=_story_before_talk(request),
            )
            if found is None:
                return lines
            logger.info("대본 다시 쓰기 %s: %s", request.kind, found.message)
            problem = found.message
            if not found.severe:
                fallback = lines
        if fallback is not None:
            return _with_next_song(fallback, request)
        logger.warning("대본을 쓰지 못해 고정 대본을 씀: %s", request.kind)
        return [ScriptLine("A", mock_script(request))]

    async def _story_lines(self, request: ScriptRequest, speakers: list[str]) -> list[ScriptLine]:
        """온에어 사연 코너: LLM은 소개와 반응만 쓰고, 본문은 그대로 읽는다. 2인 토크면 반응은 B가 한다."""
        story = request.story
        assert story is not None
        # 본문이 이미 마무리된 사연일 수 있으므로 소개와 감상을 짧게 요청한다.
        # 사연 자체는 줄이지 않고, 남는 편성 시간은 다른 코너에서 채운다.
        target = max(60, min(STORY_FRAME_MAX_CHARS, int(request.target_sec * CHARS_PER_SECOND) - len(story.body)))
        if (request.previous or {}).get("kind") == "song":
            # 곡 뒤에는 곡을 받고 한두 마디 숨을 고른 뒤 소개한다. 바로 "오늘의 이야기"로 넘어가면 여유가 없다(11/13 피드백).
            target += AFTER_SONG_INTRO_CHARS
        problem = None
        frame: tuple[str, str | list[ScriptLine]] | None = None
        tasks = self._tries(["summary", "summary", "realtime"])
        while tasks:
            task = tasks.pop(0)
            data = self._data(request, speakers, target, problem)
            if len(speakers) > 1:
                # 일반 토크의 긴 대화 목표를 사연 반응에 그대로 적용하지 않는다.
                data["turnsTarget"] = 3
            data["story"] = {"title": story.spoken_title, "body": story.body, "fiction": story.fiction, "author": story.author}
            if story.content_kind is not None:
                # 분류(창작·각색 등)는 소리로 안내하지 않는다(11/13 결정: "창작 사연이에요" 빼기). 앱 화면에는 contentKind로 띄운다.
                data["story"].update(contentKind=story.content_kind)
            result = await self._generate(
                LlmRequest(
                    task=task,  # type: ignore[arg-type]
                    system=system_prompt(speakers, story=True),
                    data=data,
                    response_schema=story_schema(speakers),
                    parse=lambda value: parse_story_frame(value, speakers),
                    mock=lambda: {
                        "angle": "DJ의 짧은 감상",
                        **dict(zip(("intro", "reaction"), mock_story_frame(story), strict=True)),
                    },
                    max_output_tokens=1024,
                )
            )
            if not result.ok:
                logger.warning("사연 소개 생성 실패(%s): %s", task, result.error)  # type: ignore[union-attr]
                _switch_if_limited(tasks, task, result.error)  # type: ignore[union-attr]
                continue
            intro, reaction = result.value  # type: ignore[union-attr,misc]
            found = check_story_frame(
                intro,
                reaction,
                fiction=story.fiction,
                topic=request.topic,
                target_chars=target,
                allowed_latin=_song_words(request),
                next_song=request.next_track_title,
                traffic=_has_traffic(request),
                mention_traffic=_traffic_just_changed(request),
                echo=(request.previous or {}).get("lastLine"),
                content_kind=story.content_kind,
            )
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
                frame = (frame[0], f"{frame[1]} {next_song_line(request)}")
        intro, reaction = frame
        # 본문은 우리가 한 번 넣어 읽는다. 대본 모델이 소개나 반응에 본문 문장을 그대로 옮겨 적었으면 그 문장을 지운다
        # (녹음에서 그렇게 본문을 두 번 읽었다). 지우고 아무것도 안 남으면 고정 문장을 쓴다.
        fixed_intro, fixed_reaction = mock_story_frame(story)
        intro = _without_body(intro, story.body) or fixed_intro  # type: ignore[assignment]
        reaction = _without_body(reaction, story.body) or fixed_reaction
        if not isinstance(reaction, str):  # 2인 토크: 사연 뒤 두 DJ가 주고받는 반응
            return _with_next_song([ScriptLine("A", intro + PAUSE), ScriptLine("A", story.body + PAUSE), *reaction], request)
        reacting = "B" if "B" in speakers else "A"
        lines = [ScriptLine("A", intro + PAUSE), ScriptLine("A", story.body + PAUSE), ScriptLine(reacting, reaction)]
        return _with_next_song(lines, request)

    def _data(self, request: ScriptRequest, speakers: list[str], target: int, problem: str | None) -> dict[str, Any]:
        dj = DJ_TYPES[request.dj]
        return {
            "dj": {"name": dj["name"], "persona": dj["persona"], "speakers": speakers},
            "topic": TOPICS[request.topic],
            "showTopics": [TOPICS[t]["label"] for t in request.topics] or None,
            "kind": request.kind,
            "reason": request.reason,
            "targetChars": target,
            # 2인 토크는 차례를 짧게 끊다 보니 목표의 절반 길이로 끝나기 쉽다. 차례 수로 길이를 잡아 준다(한 차례 35자 안팎).
            "turnsTarget": max(4, target // 35) if len(speakers) > 1 else None,
            "now": seoul_date_time(request.now_ms),
            "situation": _situation(request),
            "hints": _hints(request.hints),
            "nextSong": request.next_track_title,
            "nextSongArtist": request.next_track_artist,
            "recentTexts": [text[:RECENT_CHARS] for text in request.recent_texts[-6:]] or None,
            "previous": request.previous,
            "problem": problem,
        }
