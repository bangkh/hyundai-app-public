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

# 지시문은 필요한 부분만 보낸다(2026-11-10). 대본 호출 한 번에 지시문이 1,900토큰이라, 2인 토크·사연 규칙은 그 코너에만 붙인다.
BASE_PROMPT = """너는 20~30대를 위한 한국 개인 라디오의 대본 작가다. 운전자 한 명이 듣는 라디오에서 지금 나갈 코너 하나의 대본만 쓴다.

말투
- 회사 생활, 연애, 자취, 퇴근 후처럼 그 나이에 겪는 일을 구체적인 장면으로 말한다(몇 시 몇 분, 몇 개, 손에 든 것처럼). 장면은 지어도 되지만 뉴스나 통계처럼 말하지 않는다. DJ가 자기 일처럼 말해도 되지만 실존 인물·회사·장소는 특정하지 않는다.
- 웃음은 억지 텐션이 아니라 공감되는 장면과 받아치기에서 나온다. 교훈이나 바라는 말("~셨으면 좋겠어요")이 아니라 가벼운 한마디로 끝낸다.
- 요즘 말(현타, 갓생, 퇴근각)은 자연스러울 때만, 한 코너에 두세 번까지.
- 쓰지 않는 말: 진행자 상투어("소리 질러", "텐션 최고"), 교훈조("소중한 추억", "명언이네요", "~하는 법이죠"), 실존 인물·방송의 유행어, 상표 이름, 비속어, 비하하거나 성적인 말, 뜻이 안 통하는 말장난.
- 듣는 사람에게는 해요체로 말한다("~해요", "~죠"). "~다"로 끝나는 글말은 쓰지 않는다.
- 한 사람에게 말한다. "여러분", "운전자분들", "당신"은 쓰지 않는다.
- 귀로 듣는 대본이다. 문장은 짧게, 숫자는 아라비아 숫자로("2분"), 맞춤법에 맞게 쓴다. 목록·이모지·괄호·지문·영어 약어는 쓰지 않는다. 웃음은 <laugh>, 잠깐 멈춤은 <short pause>로만 표시하고, 혼자 진행하면 한 코너에 한두 번까지.

코너
- kind에 맞춘다. opening: 인사, 지금 상황 한두 마디, 오늘의 주제(showTopics) 소개. talk: topic에 맞는 이야기 한두 가지. story: "오늘의 이야기 한 편 들려드릴게요"처럼 소개하고 topic에 맞는 지어낸 이야기를 들려준 뒤 짧게 반응한다(누가 보냈다고 하지 않는다). closing: 도착 인사와 마무리.
- 사연 본문이 없는 코너는 글자 수(targetChars)에 맞추고 많아도 20%를 넘기지 않는다. 사연 본문이 주어진 코너는 소개·반응의 자연스러운 마무리를 우선하고 글자 수를 채우려고 늘이지 않는다.
- topic.rules를 지킨다. recentTexts(앞서 나간 코너의 첫머리)에서 다룬 소재와 표현은 다시 쓰지 않는다.
- previous는 바로 앞 코너다. 첫 문장은 거기서 자연스럽게 이어 받는다. 곡이면 방금 나간 곡을 짧게 받고("방금 들으신 곡, 홀리즈나의 Wetlands였어요"), 사연이면 그 사연의 제목이나 결말을 다시 말하지 않고 "그 얘기 들으니까", "그러고 보니"처럼 짧게 받은 뒤 같은 주제의 새 장면으로 넘어가고, 토크면 다음 이야기로 넘어가는 한마디를 한다. 이어 받는 말은 한 문장이고 앞 코너를 다시 요약하거나 lastLine을 그대로 따라 하지 않는다. 이 한마디는 recentTexts의 반복 금지에 걸리지 않는다. previous가 없으면(오프닝) 이어 받지 않는다.
- nextSong이 있으면 마지막 문장에서 제목 그대로 소개한다(nextSongArtist가 있으면 "홀리즈나의 Going Home"처럼). 연주곡일 수 있으니 "부릅니다"라고 하지 않는다. 없으면 노래 이야기를 하지 않고, 곡 제목이나 가수를 지어내지 않는다.
- 작별 인사와 방송 마무리는 closing에서만 한다.
- problem이 있으면 앞 대본의 그 문제를 고쳐 다시 쓴다.

상황
- situation과 hints는 내용과 분위기의 재료다. 안내 방송처럼 알리지 않고, 신호 이름 대신 사람이 느끼는 말로 한다("와이퍼" 말고 "비가 오네요").
- 비(wiperOn), 함께 탄 사람(occupants 2 이상이나 passengerSeated: 함께 듣는 분위기로, 사적인 이야기는 가볍게), 정체(trafficDelayMin, jams), 오래 운전(hints.longDrive: 쉬어 가기를 한마디만 권함)에 맞춘다.
- 날씨·시간대·길 상황·남은 시간은 opening, closing, hints.situationChanged가 있는 코너에서만 말한다. 그 밖의 코너는 바로 주제로 들어간다. situationChanged가 있으면 바뀐 상황을 첫머리에 한두 마디 녹인다.
- situation에 없는 정체, 남은 시간, 길 이름, 장소 이름은 지어내지 않는다. 앞차의 행동이나 주변 차량의 와이퍼처럼 제공된 데이터로 확인할 수 없는 주변 모습을 실제로 본 것처럼 말하지 않는다. currentArea는 지금 지나는 곳이지 목적지가 아니다. 날짜·숫자·뉴스 같은 사실은 데이터에 있는 것만 쓴다.
- 길 안내(좌회전, 차로 변경 등)는 하지 않는다.

출력
- lines: 말하는 순서대로 [{speaker, text}]. speaker는 dj.speakers의 값만 쓴다."""

DUO_PROMPT = """

2인 토크(dj.speakers가 A, B)
- DJ끼리는 오래된 친구처럼 반말("맞아")로, 듣는 사람에게 하는 말(인사, 수고했다는 말, 곡 소개, 묻는 말)은 해요체("고생 많았어요", "들려드릴게요")로 한다.
- 한 차례는 한두 문장. 말을 자르고("아니 잠깐만"), 되묻고("뭐라고?"), 따라 하며 주고받는다. 편을 가르면 끝까지 지킨다.
- <laugh>는 한 코너에 서너 번까지. 일반 토크는 차례 수(turnsTarget 안팎)로 글자 수를 채운다. 사연 반응은 아래 사연 코너 규칙을 우선한다."""

STORY_RULES = """

사연 코너(story가 주어졌을 때)
- 본문(story.body)은 프로그램이 따로 그대로 읽는다. 본문 전체를 다시 읽거나 소개에서 줄거리를 미리 요약하지 않는다.
- angle: 사연의 한 장면을 가볍게 받아주거나 DJ 자신의 관찰·일상 장면으로 이어갈 생각 하나를 짧게 정한다. 각색된 사건을 사실처럼 추가하지 않는다. angle은 제작 메모이며 읽거나 자막에 넣지 않는다.
- intro: previous에서 이어 받는 한마디(hints.situationChanged가 있으면 바뀐 길 상황 한마디, 예: "올림픽대로가 막히기 시작했네요.") 다음에, 제목(story.title)을 넣은 소개 한 문장. 줄거리는 말하지 않는다.
- previous가 곡이면 곡을 받자마자 사연으로 넘어가지 않는다. 곡을 받은 뒤 지금 분위기나 사연 주제로 이어지는 가벼운 한두 마디로 숨을 고르고 나서 소개한다(예: "방금 들으신 곡, 홀리즈나의 Wetlands였어요. 비 오는 금요일엔 괜히 회사 생각이 더 나죠. 오늘은 그런 날 딱 맞는 이야기 하나 준비했어요. 의자 하나 사러 갔다가 면접 봤습니다."). 이 한두 마디에도 줄거리는 말하지 않는다. fiction이 true면 "오늘의 이야기"로 소개하고 누가 보냈다고 하지 않는다. fiction이 false고 contentKind가 없으며 author가 있으면 author를 밝혀 소개한다.
- story.contentKind가 있으면 story.author는 출처 표기이므로 청취자가 직접 보낸 것처럼 소개하지 않는다. fiction·adaptation은 창작이 포함된 이야기, anecdote는 확인되지 않은 경험담, trivia는 제공 글의 질문이다. 내용과 반응을 검증된 실화·역사·상식으로 단정하지 않는다. 분류(창작·각색 등)를 따로 안내하는 문장은 넣지 않는다.
- reaction: 본문을 들은 DJ의 짧고 자연스러운 감상과 대화다. 사건·결말이나 인상적인 말을 한 번 가볍게 받아주는 것은 괜찮다. 같은 내용을 여러 문장이나 여러 턴에서 표현만 바꿔 되풀이하지 않는다. angle의 관찰, DJ 자신의 사소한 경험이나 가벼운 농담으로 이어가거나 자연스럽게 마무리한다. 사연 속 인물에게 없는 일을 지어 붙이지 않는다.
- 1인 DJ는 하나의 감상이나 관찰을 한두 문장으로 말한다. 2인 DJ는 하나의 생각을 2~3턴으로 이어 받아치고 같은 뜻을 다시 말하지 않는다. 각자 사건을 한 번씩 요약하지 않는다. 분량보다 자연스러운 마무리를 우선한다. nextSong이 있으면 마지막에 소개한다.
- 반응 예시(사연이 충전기를 두고 나온 이야기인 경우): 나쁜 예는 '충전기를 두고 왔네요. 충전이 안 돼서 당황했겠어요. 충전기를 놓고 온 게 문제였네요.'처럼 같은 내용을 계속 풀어 말하는 것이다. 좋은 1인 예는 '충전기 두고 나오면 당황하죠. 저는 가방에 선만 넣으면 늘 엉키더라고요.'처럼 한 번 받아주고 다른 생각으로 잇는 것이다. 좋은 2인 예는 A: '난 가방에 선만 넣으면 다 엉켜.' B: '네 가방에 자동 뜨개질 기능 있나 봐.'처럼 서로 받아치는 것이다. 이 예시의 소재와 표현을 실제 대본에 가져오지 않는다.
- 출력은 {angle, intro, reaction} 순서이고 targetChars는 intro와 reaction을 합친 길이다. 2인 토크면 intro는 A가 말하고 reaction은 [{speaker, text}] 대화로 쓴다."""


def system_prompt(speakers: list[str], story: bool = False) -> str:
    """이 코너에 보낼 지시문. 공통 규칙에 2인 토크 규칙(진행자가 둘일 때)과 사연 규칙(온에어 사연 코너일 때)만 붙인다."""
    return BASE_PROMPT + (DUO_PROMPT if len(speakers) > 1 else "") + (STORY_RULES if story else "")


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
_TRAFFIC = re.compile(
    r"((길|차|차들)(이|가|도)?\s?(막히|막혀|막혔|밀리|밀려|밀렸)|막히는\s?길|정체|차들이\s?(줄지어|천천히|느릿느릿)|도로가\s?꽉)"
)
# 길 상황이 바뀐 코너(hints.situationChanged)에서 바뀐 정체를 말했는지 볼 때 쓰는 말
_TRAFFIC_MENTION = re.compile(r"(막히|막혀|막혔|밀리|밀려|밀렸|정체|꽉\s?찼|가다\s?서다|거북이)")


_TITLE_WORD = re.compile(r"[가-힣]{2,}")
_TITLE_STOPWORDS = frozenset({"하나", "오늘", "이야기", "사연", "정말", "진짜", "그날", "우리"})


def _retells(text: str, title: str) -> bool:
    """첫머리 두 문장에 사연 제목의 낱말이 둘 이상 나오면 사연을 다시 요약한 것으로 본다.

    녹음에서 "의자 하나 사러 갔다가 면접 봤습니다" 뒤 토크가 "당근 거래하러 갔다가 면접까지 보고 오다니…"로 시작했다.
    낱말은 앞 두 글자로 견준다(면접 → 면접까지, 팀장님께 → 팀장님에게).
    """
    stems = {word[:2] for word in _TITLE_WORD.findall(title) if word not in _TITLE_STOPWORDS}
    head = " ".join(split_sentences_simple(text)[:2])
    return sum(stem in head for stem in stems) >= 2


def split_sentences_simple(text: str) -> list[str]:
    """마침표·물음표·느낌표 뒤에서 나눈다(검사용)."""
    return [part for part in re.split(r"(?<=[.!?])\s+", text.strip()) if part]


def mentions_traffic(text: str) -> bool:
    """막힘·정체를 말하는 문장인지."""
    return bool(_TRAFFIC_MENTION.search(text))


def plain_text(text: str) -> str:
    """음성 표시(<laugh>, <short pause>)를 뺀 글자. 화면에 보여 주거나 Pleos TTS로 읽을 때 쓴다."""
    return _SPACE_BEFORE_MARK.sub(r"\1", " ".join(SPEECH_TAGS.sub(" ", text).split()))


_INVESTMENT_ADVICE = re.compile(
    r"(사세요|파세요|매수하세요|매도하세요|담으세요|추천\s?종목|목표\s?주가|목표가|지금이\s?(살|팔)\s?때)"
)
_POLITICS = re.compile(r"(대통령|국회의원|정당|여당|야당|국민의힘|더불어민주당|선거|탄핵|진보\s?진영|보수\s?진영)")
_DIRECTIONS = re.compile(r"(좌회전|우회전|유턴|차로를\s?바꾸|차선을\s?바꾸|출구로\s?나가|진입하세요)")
_MARKET_NUMBER = re.compile(r"((코스피|코스닥|지수|주가)[^.!?]{0,15}\d)|(\d[\d,.]*\s?(%|퍼센트|포인트))")


# 시세 숫자를 데이터(facts)로만 말해야 하는 주제. 지금 주제(온에어 관심사 11개)에는 없다.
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
    max_chars: int | None = None,
    mention_traffic: bool = False,
    echo: str | None = None,
    retold_story: str | None = None,
) -> Problem | None:
    """allowed_latin: 영어로 써도 되는 말(다음 곡 제목·아티스트). 그 밖의 영어 단어는 한국어로 바꾸게 한다.

    next_song: 이 멘트 뒤에 나갈 곡 제목. 있으면 대본에 그 제목이 그대로 나와야 한다.
    traffic: 정체 정보(trafficDelayMin, jams)가 있는지. 없으면 막히는 길 이야기를 지어내지 않았는지 본다.
    mention_traffic: 길이 막히기 시작한 직후의 코너인지. 그렇다면 정체를 한마디라도 말했는지 본다(시연의 핵심 장면이다).
    echo: 바로 앞 코너의 마지막 문장. 이어 받는다며 그 문장을 그대로 따라 했는지 본다.
    retold_story: 토크 바로 앞 사연의 제목. 토크 첫머리가 그 사연을 다시 요약했는지 본다.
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
    if echo and len(plain_text(echo)) >= 8 and plain_text(echo) in text:
        return Problem("앞 코너의 마지막 말을 그대로 따라 하지 말고, 거기서 이어 받는 새 한마디로 시작한다", severe=False)
    if retold_story and _retells(text, retold_story):
        return Problem(
            '앞 사연의 제목이나 결말을 다시 말하지 말고, "그 얘기 들으니까"처럼 짧게 받고 새 장면으로 넘어간다', severe=False
        )
    if mention_traffic and not mentions_traffic(text):
        return Problem("길이 막히기 시작했으니 첫머리에 바뀐 길 상황을 한마디 넣는다", severe=False)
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
    # 짧다고 다시 쓰게 하지는 않는다. 다시 써도 거의 길어지지 않았고(녹음에서 다시 쓰기 27번 중 대부분),
    # 모자란 시간은 편성이 코너를 더 넣어 채운다. 한두 문장으로 끝난 깨진 대본만 다시 쓰게 한다.
    if len(text) < target_chars * 0.3:
        return Problem(f"너무 짧다. {target_chars}자 정도로 다시 쓴다(지금 {len(text)}자)", severe=False)
    if len(text) > (max_chars if max_chars is not None else target_chars * 1.6):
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

STORY_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "angle": {"type": "string", "maxLength": 80},
        "intro": {"type": "string", "maxLength": 300},
        "reaction": {"type": "string", "maxLength": MAX_LINE_CHARS},
    },
    "required": ["angle", "intro", "reaction"],
}

_CLAIMS_REAL_SENDER = re.compile(r"(보내\s?주신|보내\s?준|사연을\s?보내|보내오신|청취자[^.!?]{0,6}(님|분)이)")


def story_schema(speakers: list[str]) -> dict[str, Any]:
    """제작 메모 angle과 소개·반응을 받는다. 2인 토크의 반응은 대화다."""
    if len(speakers) < 2:
        return STORY_SCHEMA
    lines = response_schema(speakers)["properties"]["lines"]
    return {**STORY_SCHEMA, "properties": {**STORY_SCHEMA["properties"], "reaction": lines}}


def parse_story_frame(value: Any, speakers: list[str] | None = None) -> tuple[str, str | list[ScriptLine]] | None:
    """(intro, reaction)만 반환한다. angle은 읽지 않으며 기존 응답처럼 없어도 된다."""
    if not is_plain_object(value):
        return None
    if "angle" in value and not is_usable_text(value["angle"], max_length=80):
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
    content_kind: str | None = None,
    mention_traffic: bool = False,
    echo: str | None = None,
) -> Problem | None:
    reaction = reaction_text(reaction)
    if content_kind is not None and _CLAIMS_REAL_SENDER.search(intro + " " + reaction):
        return Problem("출처 표기를 직접 보낸 청취자로 바꾸지 말고, 제공된 콘텐츠 분류에 맞게 소개한다", severe=True)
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
        mention_traffic=mention_traffic,
        echo=echo,
        # 목표 100자는 대본을 짧게 요청하기 위한 값이다. 제목이 긴 사연·듀오의 자연스러운 반응이나
        # 곡 소개까지 160자로 제한해 불필요하게 여러 번 다시 쓰지 않도록 여유를 둔다.
        max_chars=max(320, len(plain_text(intro)) + 180, int(target_chars * 1.6)),
    )
