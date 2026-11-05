"""DJ 멘트 만들기. 대본(문장들)과 문장마다의 음성을 돌려준다.

- MockProducer: 키 없이 정해진 대본과 말소리 비슷한 임시 소리. 앱(C) 재생기 개발과 테스트용.
- 실제(Gemini 대본 + Gemini 음성 합성)는 다음 단계에서 붙인다(radio-plan.md 11장 1·3단계).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Protocol

from ..agent.sentences import SentenceSplitter
from ..time_utils import SEOUL
from .audio import MOCK_RATE, tone_voice, wav_bytes
from .catalog import DJ_TYPES, TOPICS


@dataclass(frozen=True)
class ScriptRequest:
    kind: str  # opening | story | talk | notice | closing
    target_sec: int
    topic: str
    dj: str
    now_ms: int
    vehicle: dict[str, Any] | None = None
    reason: str | None = None  # notice 이유
    next_track_title: str | None = None  # 이 멘트 다음에 나갈 곡
    recent_texts: tuple[str, ...] = field(default_factory=tuple)  # 이번 방송에서 앞서 한 멘트(반복 방지)


@dataclass(frozen=True)
class SpokenLine:
    text: str
    audio: bytes  # WAV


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
_NOTICES = {
    "rain_started": "비가 오기 시작했네요. 빗길 천천히 가세요.",
    "rain_stopped": "비가 그쳤네요. 창밖이 한결 맑아졌어요.",
    "traffic": "앞쪽 길이 좀 막히네요. 그동안 이야기 하나 더 들려드릴게요.",
    "rest": "오래 운전하셨네요. 가까운 휴게소에서 잠깐 쉬어 가세요.",
    "low_energy": "연료나 배터리가 얼마 남지 않았어요. 미리 채워 두세요.",
    "passenger": "함께 듣고 계시네요. 반가워요.",
}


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
        parts.append(f"오늘의 주제는 {topic['label']}이에요.")
    elif request.kind == "story":
        parts.append(_STORIES[request.topic])
    elif request.kind == "talk":
        parts.append(_TALKS[request.topic])
    elif request.kind == "notice":
        parts.append(_NOTICES.get(request.reason or "", "잠깐 소식 하나 전해 드릴게요."))
    elif request.kind == "closing":
        place = f"{vehicle['destination']}에 " if vehicle.get("destination") else ""
        parts.append(f"곧 {place}도착이에요. 오늘 방송은 여기까지예요. 조심히 들어가세요.")
    if request.next_track_title and request.kind != "closing":
        parts.append(f"다음 곡은 {request.next_track_title}이에요.")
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
