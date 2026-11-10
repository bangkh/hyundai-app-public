"""DJ 대본: 지시문, 응답 형식, 검사.

한 번에 코너 하나의 대본만 쓴다(시제품에서 방송 전체를 한 번에 쓰게 했더니 멘트가 목표보다 짧았다).
검사에 걸리면 문제를 알려 주고 다시 쓰게 한다. 내용 문제(투자 권유, 정치, 길 안내, 지어낸 시세)는
끝내 고쳐지지 않으면 그 대본을 쓰지 않는다.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from ..llm.validate import is_plain_object, is_usable_text

# 한국어 음성 합성은 1초에 6자 정도 읽는다(시제품에서 말 속도를 높인 뒤 초당 5.8~7.0자).
CHARS_PER_SECOND = 6
MAX_LINE_CHARS = 600

SYSTEM_PROMPT = """너는 20~30대를 위한 한국 개인 라디오의 대본 작가다. 한 명의 운전자만 듣는 라디오에서, 지금 나갈 코너 하나의 대본만 쓴다.

말투(듣는 사람은 20~30대)
- 회사 생활, 연애, 자취, 퇴근 후 시간처럼 그 나이에 겪는 일을 구체적인 장면으로 말한다. 몇 시 몇 분이었는지, 몇 개였는지, 손에 뭘 들고 있었는지처럼 손에 잡히게. 소재는 코너마다 새로 고른다. 이런 장면은 지어도 되지만 실제 뉴스나 통계처럼 말하지 않는다.
- 예로 드는 장면은 누구나 겪을 법한 일로 말한다. DJ가 자기 일처럼 말해도 되지만(2026-11-10 결정), 실존 인물·회사·장소를 특정하지 않는다.
- 웃음은 억지 텐션이나 교훈이 아니라 공감되는 장면과 받아치기에서 나온다. 마지막은 교훈이 아니라 가벼운 한마디로 끝낸다.
- 듣는 사람에게 바라는 말("~셨으면 좋겠어요", "푹 쉬세요")로 코너를 끝내지 않는다. 그런 인사는 closing에서만 한다.
- 요즘 말(현타, 갓생, 퇴근각처럼 널리 쓰는 말)은 자연스러울 때만, 한 코너에 두세 번까지.
- 쓰지 않는 말
  - 진행자 상투어: "소리 질러", "텐션 최고", "성대하게", "드디어 돌아왔습니다"
  - 교훈조·정리 멘트: "소중한 추억", "명언이네요", "~하는 법이죠", "인생의 자산", "결론을 내려 볼까요"
  - 실존 인물·연예인·방송에서 나온 유행어, 상표 이름
  - 거친 말과 비속어, 특정 집단을 깎아내리거나 비하·성적인 뜻이 있는 말, 뜻이 통하지 않는 말장난
- 웃음은 text 안에 <laugh>, 잠깐 멈춤은 <short pause>로만 표시한다. 그 밖의 괄호, 지문, 효과음 표시는 쓰지 않는다. 혼자 진행하는 DJ는 한 코너에 한두 번까지만 쓴다.

2인 토크(dj.speakers가 둘일 때)
- 두 DJ끼리 주고받는 말은 오래된 친구처럼 반말만 쓴다("맞아요"가 아니라 "맞아").
- 듣는 사람에게 하는 말(인사, 수고했다는 말, 곡 소개, 조심히 가라는 말, 듣는 사람에게 묻는 말)은 반드시 해요체로 한다("고생했어"가 아니라 "고생 많았어요", "들으면서 갈게"가 아니라 "들려드릴게요").
- 한 차례는 한두 문장으로 짧게 끊는다. 상대 말을 자르고("아니 잠깐만"), 되묻고("뭐라고?"), 따라 하며 주고받는다.
- 편을 가르면 처음 고른 편을 끝까지 지킨다. 중간에 서로 편이 바뀌지 않는다.
- <laugh>는 한 코너에 서너 번까지.
- 차례를 짧게 끊는 만큼 차례 수(turnsTarget 안팎)를 늘려서 글자 수(targetChars)를 채운다.

지킬 것
- DJ의 이름과 성격(dj)을 끝까지 지킨다. 실존 방송인의 이름, 유행어, 말버릇은 쓰지 않는다.
- 한 사람에게 말한다. "여러분", "운전자분들", "청취자분들"처럼 여러 사람에게 하는 말은 쓰지 않는다. 듣는 사람을 "당신"이라고 부르지 않는다.
- 듣는 사람에게는 해요체로 말한다. 귀로 듣는 대본이라 문장은 짧게 쓰고, 목록·이모지·영어 약어는 쓰지 않는다.
- 글자 수(targetChars)에 맞춘다. 모자라지 않게 쓰고, 많아도 20%를 넘기지 않는다.
- 코너 종류(kind)에 맞춘다.
  - opening: 인사, 시간대·날씨·목적지 같은 지금 상황 한두 마디, 오늘의 주제 소개
  - story: "오늘의 이야기 한 편 들려드릴게요"처럼 소개하고, 주제에 맞는 지어낸 이야기를 들려준 뒤 짧게 반응한다. 실제 청취자가 보낸 사연이라고 말하지 않는다
  - talk: 주제에 맞는 이야기나 생각거리 한두 가지. 2분 남짓 혼자 이야기하는 코너다
  - closing: 도착 인사와 마무리
- nextSong이 있으면 마지막 문장에서 그 제목 그대로 다음 곡을 소개한다. nextSongArtist가 있으면 "홀리즈나의 Going Home"처럼 아티스트도 함께 말한다. 영어 제목은 영어 그대로 쓴다. 연주곡일 수 있으니 "부릅니다"처럼 노래한다고 말하지 않는다. 없으면 노래 이야기를 하지 않는다. 다른 곡 제목이나 가수 이름은 지어내지 않는다.
- 주제 규칙(topic.rules)을 지킨다.
- 상황(situation)과 힌트(hints)는 방송 내용을 만드는 재료로 쓴다. 차량 상태를 따로 알리는 안내 방송처럼 말하지 않는다.
  - 비가 오면(wiperOn) 비 오는 날에 어울리는 이야기와 말투로
  - 함께 탄 사람이 있으면(occupants 2 이상 또는 passengerSeated) 함께 듣는 분위기로. 연애 고백, 다툼, 개인 고민처럼 사적인 이야기는 깊이 들어가지 않고 가볍게 다룬다
  - 길이 막히면(trafficDelayMin) 천천히 가는 길에 어울리는 이야기로
  - 오래 운전했으면(hints.longDrive) 그 코너 안에서 쉬어 가기를 한마디만 자연스럽게 권한다
  - 목적지(destination)·지금 지나는 곳(currentArea)·시간대는 이야기의 배경으로 한두 마디만. currentArea는 목적지가 아니다
- 날씨·요일·시간대·길 상황·남은 시간을 말하는 것은 opening, closing, 그리고 hints.situationChanged가 있는 코너에서만 한다.
  - 그 밖의 story·talk는 상황 묘사로 시작하지 않고 바로 주제로 들어간다. 상황은 말투와 분위기에만 담는다.
  - hints.situationChanged가 있으면 바뀐 상황(예: 길이 막히기 시작함)을 첫머리에 한두 마디 자연스럽게 녹인다.
- 길 안내(좌회전, 우회전, 차로 변경, 출구로 나가기 등)는 하지 않는다. situation에 없는 길 이름·장소 이름은 지어내지 않는다.
- 차량 신호 이름을 그대로 말하지 않고 사람이 느끼는 말로 바꾼다. 예: wiperOn은 "와이퍼가 움직이네요"가 아니라 "비가 오네요".
- 맞춤법에 맞는 표준어로 쓴다. 뜻이 분명하지 않은 말이나 사전에 없는 의성어·의태어는 쓰지 않는다.
- 사실을 지어내지 않는다. 날짜·숫자·뉴스는 데이터에 있는 것만 쓴다. facts가 없으면 시세나 지수 숫자를 말하지 않는다.
- 남은 시간은 situation.remainingMin 값으로만 말하고, situation에 없는 정체·날씨·동승자는 말하지 않는다. trafficDelayMin이나 jams가 없으면 길이 막힌다거나 차가 밀린다고 말하지 않는다.
- 숫자는 아라비아 숫자로 쓴다("이분"이 아니라 "2분"). 한글로 쓰면 음성에서 다른 말로 들린다.
- topic은 이 코너의 주제다. showTopics는 듣는 사람이 고른 주제 전체이며, opening에서 소개한다.
- recentTexts는 이번 방송에서 앞서 나간 코너들이다. 거기서 한 말, 다룬 소재(같은 물건, 같은 상황), 자주 쓴 표현("다들 한 번쯤", "현타")은 다시 쓰지 않고 새 소재를 고른다.
- 작별 인사("조심히 들어가세요", "잘 들어가세요" 등)와 방송 마무리는 closing에서만 한다.
- problem이 있으면 앞서 쓴 대본의 그 문제를 고쳐서 다시 쓴다.

출력
- lines: 말하는 순서대로 [{speaker, text}]. speaker는 dj.speakers에 있는 값만 쓴다. 혼자 진행하는 DJ면 모두 "A"다."""


def response_schema(speakers: list[str]) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": {
            "lines": {
                "type": "array",
                "minItems": 1,
                "maxItems": 20,
                "items": {
                    "type": "object",
                    "properties": {
                        "speaker": {"type": "string", "enum": speakers},
                        "text": {"type": "string", "maxLength": MAX_LINE_CHARS},
                    },
                    "required": ["speaker", "text"],
                },
            }
        },
        "required": ["lines"],
    }


@dataclass(frozen=True)
class ScriptLine:
    speaker: str
    text: str


def parse_script(value: Any, speakers: list[str]) -> list[ScriptLine] | None:
    if not is_plain_object(value) or not isinstance(value.get("lines"), list):
        return None
    lines = []
    for item in value["lines"]:
        if not is_plain_object(item) or item.get("speaker") not in speakers:
            return None
        if not is_usable_text(item.get("text"), max_length=MAX_LINE_CHARS):
            return None
        lines.append(ScriptLine(item["speaker"], item["text"].strip()))
    return lines or None


# ---------- 검사 ----------

_ADDRESSING_MANY = re.compile(r"(여러분|운전자\s?분들|청취자\s?분들)")
# 끝내 안 고쳐지면 그 대본을 쓰지 않는 말: 비하·비속어(맛보기에서 "기쁨조", "개나 줘"가 나왔다)
_DEMEANING = re.compile(r"(기쁨조|개나\s?줘|틀딱|급식충|맘충|김치녀|한남충|병신|존나|씨발|시발|좆)")
# AI가 쓴 티가 나는 진행자 상투어와 교훈조(맛보기 피드백 "말투가 AI 같다")
_CLICHES = re.compile(
    r"(소리\s?질러|텐션\s?최고|성대하게|드디어\s?돌아왔|소중한\s?추억|명언이|인생의\s?자산|결론을\s?내려|하는\s?법이죠)"
)

# 음성 합성에 넘기는 표시. 화면 글자와 앱의 Pleos TTS용 글자에서는 뺀다.
SPEECH_TAGS = re.compile(r"\s*<(?:laugh|short pause)>\s*")
_SPACE_BEFORE_MARK = re.compile(r"\s+([.,!?])")  # 표시를 빼고 남은 "참 ." 같은 빈칸
_OTHER_MARKS = re.compile(r"[<>()\[\]]")
_CALLING_YOU = re.compile(r"당신")
_SIGNAL_WORDS = re.compile(r"와이퍼")  # 차량 신호 이름. "비가 오네요"처럼 사람이 느끼는 말로 바꾼다
# 정체 정보가 없을 때 지어내면 안 되는 길 상황. "일이 밀려" 같은 말은 걸리지 않게 길·차와 묶어서 찾는다
_TRAFFIC = re.compile(r"((길|차)(이|가|도)?\s?(막히|막혀|밀리|밀려)|막히는\s?길|정체|차들이\s?줄지어|도로가\s?꽉)")


def plain_text(text: str) -> str:
    """음성 표시(<laugh>, <short pause>)를 뺀 글자. 화면에 보여 주거나 Pleos TTS로 읽을 때 쓴다."""
    return _SPACE_BEFORE_MARK.sub(r"\1", " ".join(SPEECH_TAGS.sub(" ", text).split()))


_INVESTMENT_ADVICE = re.compile(
    r"(사세요|파세요|매수하세요|매도하세요|담으세요|추천\s?종목|목표\s?주가|목표가|지금이\s?(살|팔)\s?때)"
)
_POLITICS = re.compile(r"(대통령|국회의원|정당|여당|야당|국민의힘|더불어민주당|선거|탄핵|진보\s?진영|보수\s?진영)")
_DIRECTIONS = re.compile(r"(좌회전|우회전|유턴|차로를\s?바꾸|차선을\s?바꾸|출구로\s?나가|진입하세요)")
_MARKET_NUMBER = re.compile(r"((코스피|코스닥|지수|주가)[^.!?]{0,15}\d)|(\d[\d,.]*\s?(%|퍼센트|포인트))")


# 시세 숫자를 데이터(facts)로만 말해야 하는 주제. 지금 주제(온에어 관심사 8개)에는 없다.
# 주식 주제를 다시 넣으면(LS증권 시세 연동) 여기에 추가한다.
MARKET_TOPICS: frozenset[str] = frozenset()


@dataclass(frozen=True)
class Problem:
    message: str
    severe: bool  # True면 끝내 안 고쳐질 때 이 대본을 쓰지 않는다


_LATIN_WORD = re.compile(r"[A-Za-z]+(?:'[A-Za-z]+)?")
_LATIN_OK = {"dj", "it"}  # 진행자 소개와 주제 이름(IT)은 영어로 써도 된다


def check_script(
    lines: list[ScriptLine],
    *,
    topic: str,
    target_chars: int,
    has_facts: bool,
    allowed_latin: str = "",
    next_song: str | None = None,
    traffic: bool = True,
) -> Problem | None:
    """allowed_latin: 영어로 써도 되는 말(다음 곡 제목·아티스트). 그 밖의 영어 단어는 한국어로 바꾸게 한다.

    next_song: 이 멘트 뒤에 나갈 곡 제목. 있으면 대본에 그 제목이 그대로 나와야 한다.
    traffic: 정체 정보(trafficDelayMin, jams)가 있는지. 없으면 막히는 길 이야기를 지어내지 않았는지 본다.
    """
    raw = " ".join(line.text for line in lines)
    text = plain_text(raw)
    if _INVESTMENT_ADVICE.search(text):
        return Problem("투자 권유(사세요·파세요·추천 종목·목표가)를 빼고 다시 쓴다", severe=True)
    if _POLITICS.search(text):
        return Problem("정당·정치인·선거 이야기를 빼고 다시 쓴다", severe=True)
    if _DIRECTIONS.search(text):
        return Problem("길 안내(좌회전·차로 변경 등)를 빼고 다시 쓴다", severe=True)
    if topic in MARKET_TOPICS and not has_facts and _MARKET_NUMBER.search(text):
        return Problem("시세 데이터(facts)가 없으니 지수·주가·등락률 숫자를 빼고 다시 쓴다", severe=True)
    found = _DEMEANING.search(text)
    if found:
        return Problem(f'비하하거나 거친 말("{found.group(0)}")을 빼고 다시 쓴다', severe=True)
    if _ADDRESSING_MANY.search(text):
        return Problem('"여러분", "운전자분들" 대신 한 사람에게 말하듯 다시 쓴다', severe=False)
    found = _CLICHES.search(text)
    if found:
        return Problem(f'진행자 상투어나 교훈조("{found.group(0)}")를 빼고, 구체적인 장면으로 다시 쓴다', severe=False)
    if not traffic and _TRAFFIC.search(text):
        return Problem("정체 정보가 없으니 길이 막힌다는 말을 빼고 다시 쓴다", severe=False)
    if _SIGNAL_WORDS.search(text):
        return Problem('"와이퍼" 같은 차량 신호 이름 대신 "비가 오네요"처럼 사람이 느끼는 말로 다시 쓴다', severe=False)
    if _CALLING_YOU.search(text):
        return Problem('듣는 사람을 "당신"이라고 부르지 않고 다시 쓴다', severe=False)
    if _OTHER_MARKS.search(SPEECH_TAGS.sub(" ", raw)):
        return Problem("괄호나 지문을 빼고 다시 쓴다. 웃음은 <laugh>, 멈춤은 <short pause>만 쓴다", severe=False)
    if next_song and next_song.lower() not in text.lower():
        return Problem(f'마지막 문장에서 다음 곡 "{next_song}"을 제목 그대로 소개한다', severe=False)
    allowed = _LATIN_OK | {word.lower() for word in _LATIN_WORD.findall(allowed_latin)}
    english = [word for word in _LATIN_WORD.findall(text) if word.lower() not in allowed]
    if english:
        return Problem(f"곡 제목이 아닌 영어 단어({', '.join(english[:3])})를 한국어로 바꿔 다시 쓴다", severe=False)
    # 다시 써도 거의 길어지지 않아서(녹음에서 세 번 다 짧음) 기준을 낮췄다. 모자란 시간은 편성이 코너를 더 넣어 채운다.
    if len(text) < target_chars * 0.55:
        return Problem(f"너무 짧다. {target_chars}자 정도로 다시 쓴다(지금 {len(text)}자)", severe=False)
    if len(text) > target_chars * 1.6:
        return Problem(f"너무 길다. {target_chars}자 정도로 줄여 다시 쓴다(지금 {len(text)}자)", severe=False)
    return None


# ---------- 대본 모델에 넘길 상황 ----------

_SITUATION_KEYS = (
    "destination",
    "remainingMin",
    "remainingKm",
    "region",
    "wiperOn",
    "outsideTempC",
    "occupants",
    "passengerSeated",
    "tripMin",
    "drivingMode",
)


def situation_for_script(vehicle: dict[str, Any] | None) -> dict[str, Any] | None:
    """대본에 쓸 만한 것만 고른다.

    안내 지점·저장 장소·속도처럼 길 안내나 위치로 이어질 값, 연료·배터리처럼 안내 멘트로 이어질 값은 넘기지 않는다.
    """
    if not vehicle:
        return None
    situation = {key: vehicle[key] for key in _SITUATION_KEYS if key in vehicle}
    if "region" in situation:  # 차가 지금 있는 곳이다(목적지가 아니다). "역삼동 집"처럼 섞어 말하지 않게 이름을 바꿔 넘긴다
        situation["currentArea"] = situation.pop("region")
    route = vehicle.get("route") or {}
    if "delayMin" in route:
        situation["trafficDelayMin"] = route["delayMin"]
    jams = [{"road": j.get("roadName"), "level": j.get("level")} for j in route.get("jams", [])[:2] if j.get("roadName")]
    if jams:
        situation["jams"] = jams
    return situation or None


# ---------- 사연 코너(온에어 사연) ----------

STORY_PROMPT = (
    SYSTEM_PROMPT
    + """

사연 코너(story가 주어졌을 때)
- 사연 본문(story.body)은 따로 그대로 읽는다. 대본에 본문을 다시 쓰거나 바꾸거나 덧붙이지 않는다.
- intro: 사연을 소개하는 한두 문장. 본문이 바로 이어서 나오므로 본문 내용을 미리 말하거나 요약하지 않는다. story.fiction이 true면 지어낸 이야기이므로 "오늘의 이야기 한 편 들려드릴게요"처럼 소개하고, 누가 보냈다고 말하지 않는다. false면 story.author를 밝혀 소개한다. 제목(story.title)을 자연스럽게 넣는다.
- reaction: 사연을 들은 뒤 DJ의 반응과 공감. 사연에서 이어지는 생각이나 듣는 사람에게 건네는 말로 글자 수를 채운다. 본문은 이미 읽었으니 다시 읽거나 옮겨 적지 않는다. 사연 속 인물에게 사연에 없는 일을 지어내 붙이지 않는다. nextSong이 있으면 마지막에 그 제목 그대로 소개한다.
- 출력은 {intro, reaction}이다. 글자 수(targetChars)는 intro와 reaction을 합친 길이다.
- dj.speakers가 둘이면 intro는 A가 말하고, reaction은 [{speaker, text}] 대화로 쓴다. 두 DJ가 번갈아 받아치며 반응한다."""
)

STORY_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "intro": {"type": "string", "maxLength": 300},
        "reaction": {"type": "string", "maxLength": MAX_LINE_CHARS},
    },
    "required": ["intro", "reaction"],
}

_CLAIMS_REAL_SENDER = re.compile(r"(보내\s?주신|보내\s?준|사연을\s?보내|보내오신|청취자[^.!?]{0,6}(님|분)이)")


def story_schema(speakers: list[str]) -> dict[str, Any]:
    """혼자 하는 DJ는 {intro, reaction(문장)}, 2인 토크는 reaction을 대화 [{speaker, text}]로 받는다."""
    if len(speakers) < 2:
        return STORY_SCHEMA
    lines = response_schema(speakers)["properties"]["lines"]
    return {**STORY_SCHEMA, "properties": {**STORY_SCHEMA["properties"], "reaction": lines}}


def parse_story_frame(value: Any, speakers: list[str] | None = None) -> tuple[str, str | list[ScriptLine]] | None:
    """(intro, reaction). 2인 토크면 reaction은 ScriptLine 목록이다."""
    if not is_plain_object(value):
        return None
    intro, reaction = value.get("intro"), value.get("reaction")
    if not is_usable_text(intro, max_length=300):
        return None
    if speakers and len(speakers) > 1 and isinstance(reaction, list):
        lines = parse_script({"lines": reaction}, speakers)
        return (intro.strip(), lines) if lines else None
    if not is_usable_text(reaction, max_length=MAX_LINE_CHARS):
        return None
    return intro.strip(), reaction.strip()


def reaction_text(reaction: str | list[ScriptLine]) -> str:
    return reaction if isinstance(reaction, str) else " ".join(line.text for line in reaction)


def check_story_frame(
    intro: str,
    reaction: str | list[ScriptLine],
    *,
    fiction: bool,
    topic: str,
    target_chars: int,
    allowed_latin: str = "",
    next_song: str | None = None,
    traffic: bool = True,
    body: str = "",
) -> Problem | None:
    reaction = reaction_text(reaction)
    if body and repeats_body(intro, body):
        return Problem("소개에서 본문 내용을 미리 말하지 말고 제목만 넣어 짧게 소개한다", severe=False)
    if body and repeats_body(reaction, body, size=25):
        return Problem("반응에서 본문을 다시 읽지 말고, 본문에서 이어지는 생각을 말한다", severe=False)
    if fiction and _CLAIMS_REAL_SENDER.search(intro + " " + reaction):
        return Problem("지어낸 이야기이므로 누가 보냈다고 하지 말고 '오늘의 이야기'로 소개한다", severe=True)
    return check_script(
        [ScriptLine("A", intro), ScriptLine("A", reaction)],
        topic=topic,
        target_chars=target_chars,
        has_facts=False,
        allowed_latin=allowed_latin,
        next_song=next_song,
        traffic=traffic,
    )


_SQUASH = re.compile(r"[\s.,!?'\"·…~\-]")


def repeats_body(intro: str, body: str, size: int = 12) -> bool:
    """소개(또는 반응)가 본문의 한 대목(띄어쓰기·문장부호를 뺀 size자)을 그대로 말하는지. 본문은 바로 뒤에 통째로 읽는다."""
    squashed_intro, squashed_body = _SQUASH.sub("", intro), _SQUASH.sub("", body)
    return any(squashed_intro[i : i + size] in squashed_body for i in range(len(squashed_intro) - size + 1))
