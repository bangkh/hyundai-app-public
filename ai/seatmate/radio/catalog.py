"""고를 수 있는 주제와 DJ 유형. 서버와 시제품(prototype/radio_demo.py)이 같이 쓴다.

DJ는 실존 방송인의 이름·목소리·말버릇을 쓰지 않는 스타일 유형이다(radio-plan.md 0장).
목소리 이름은 Gemini 음성 목록의 성격 설명을 보고 고른 것으로, 들어 보고 바꾼다.
"""

from __future__ import annotations

# 주제는 사연 공급원 온에어(community-radio)의 관심사와 같은 이름을 쓴다(2026-11-10 기준 11개).
# 듣는 사람은 여러 개를 고를 수 있다. 토크 코너는 고른 주제를 돌아가며 쓰고, 사연은 고른 분야에 맞는 것부터 고른다.
TOPICS: dict[str, dict[str, str]] = {
    "일상": {"label": "일상", "rules": "소소한 하루, 생활 속 작은 발견과 웃음. 누구나 겪을 법한 이야기."},
    "직장": {"label": "직장", "rules": "출퇴근, 회사 생활, 동료·상사와의 일. 특정 회사나 실존 인물을 험담하지 않는다."},
    "연애": {"label": "연애", "rules": "설렘, 다툼, 거리 두기 같은 누구나 겪는 연애 이야기. 실존 인물은 등장하지 않는다."},
    "자동차": {
        "label": "자동차",
        "rules": "차와 운전에 얽힌 이야기, 드라이브 추억, 차 안의 소소한 일. 과속·난폭 운전을 멋있게 말하지 않고, 차 고장이나 정비에 대한 판단은 하지 않는다.",
    },
    "게임": {
        "label": "게임",
        "rules": "게임하며 생긴 이야기, 추억의 게임, 같이 하는 재미. 도박·사행성은 미화하지 않는다. 출시일·순위 같은 사실은 지어내지 않는다.",
    },
    "IT": {
        "label": "IT",
        "rules": "스마트폰·앱·인터넷 생활 이야기, 새 기술을 쓰며 겪은 일. 제품 가격·출시일·성능 같은 사실은 지어내지 않는다.",
    },
    "미스터리": {
        "label": "미스터리",
        "rules": "일상 속 작은 미스터리, 오싹하지만 무섭지 않은 이야기. 운전 중이라 잔인하거나 지나치게 무서운 묘사는 하지 않는다. 실제 사건·실존 인물과 엮지 않는다.",
    },
    "반려동물": {"label": "반려동물", "rules": "반려동물과의 일상과 교감. 건강·치료에 대한 조언은 하지 않는다."},
    "군대": {
        "label": "군대",
        "rules": "군 생활의 일상과 사람 사이의 에피소드. 가혹행위·강압·위험 행동을 미화하지 않고, 제공된 경험담을 확인된 실제 사건으로 단정하지 않는다.",
    },
    "역사소설": {
        "label": "역사소설",
        "rules": "역사를 배경으로 한 창작 이야기. 소설임을 밝히고 등장인물·대사·사건을 검증된 역사적 사실로 소개하지 않는다. 잔혹한 전쟁 묘사는 하지 않는다.",
    },
    "잡학": {
        "label": "잡학",
        "rules": "일상에서 떠오르는 질문과 호기심. 제공된 글의 질문을 소개하되 어원·통계·과학적 설명처럼 확인되지 않은 주장을 정답으로 단정하거나 지어내지 않는다.",
    },
}
MAX_TOPICS = len(TOPICS)

# 동승자가 있으면 덜 다루는 사적인 주제(D 큐시트의 요청, 2026-11-10). 다른 주제도 골랐으면 그쪽으로 돌리고,
# 이 주제만 골랐으면 듣는 사람이 고른 것이니 그대로 두되 대본에서 가볍게 다룬다.
PRIVATE_TOPICS = frozenset({"연애"})


def has_passenger(vehicle: dict | None) -> bool:
    """운전자 말고 함께 탄 사람이 있는지. A의 VehicleState에서 occupants(운전자 포함)나 조수석 착석으로 본다."""
    vehicle = vehicle or {}
    return (vehicle.get("occupants") or 0) >= 2 or bool(vehicle.get("passengerSeated"))


def shared_topics(topics: tuple[str, ...], vehicle: dict | None) -> tuple[str, ...]:
    """지금 다룰 주제. 동승자가 있으면 사적인 주제를 빼고, 빼고 나서 남는 게 없으면 고른 그대로 둔다."""
    if not has_passenger(vehicle):
        return topics
    return tuple(t for t in topics if t not in PRIVATE_TOPICS) or topics


DJ_TYPES: dict[str, dict] = {
    # voices: 화자별 Gemini 목소리. 혼자 진행하는 DJ는 A 하나, 2인 토크는 A·B
    "warm_counsel": {
        "voices": {"A": "Sulafat"},
        "name": "다정한 상담 DJ",
        "voice": "Sulafat",
        "style": "warm, friendly Korean radio host, natural broadcast pace, not slow",
        "persona": (
            "차분한 목소리의 친한 선배 같은 DJ. 판단하지 않고 들어 주며, 짧은 문장으로 공감한다. "
            "위로나 교훈으로 결론을 내리지 않고, 공감되는 장면 하나와 가벼운 한마디로 끝낸다. 과장된 감탄사는 쓰지 않는다."
        ),
    },
    "late_night": {
        "voices": {"A": "Gacrux"},
        "name": "심야 감성 DJ",
        "voice": "Gacrux",
        "style": "mature Korean night radio host, relaxed but steady broadcast pace",
        "persona": "담담하게 음악과 지난 이야기를 들려준다. 말수가 적고 여운을 남긴다.",
    },
    "quick_brief": {
        "voices": {"A": "Charon"},
        "name": "시원한 정리 DJ",
        "voice": "Charon",
        "style": "clear, brisk Korean radio host, confident",
        "persona": "핵심을 빠르고 시원하게 정리한다. 군더더기 없이 말하고, 끝에 한 줄로 요약한다.",
    },
    "cheerful_duo": {
        "voices": {"A": "Puck", "B": "Zephyr"},
        "name": "신나는 2인 토크",
        "voice": "Puck",
        # 맛보기 피드백(11/8): 텐션은 더 올리되 "AI 같은 억지 텐션"은 빼기. 아나운서가 아니라 20대 친구 둘처럼 들리게 한다.
        "style": "two close Korean friends in their twenties hosting a lively radio show, quick banter, genuine laughter, not like announcers",
        "styles": {
            "A": "energetic and quick, dry humor, laughs for real, casual twenty-something, not like an announcer",
            "B": "playful teasing, fast comebacks, natural reactions, bursts of real laughter, not like an announcer",
        },
        "persona": (
            "20~30대가 듣는 라디오의 두 DJ(A, B). 오래된 친구처럼 빠르게 티격태격한다. "
            "텐션은 높지만 외치거나 과장하지 않고, 공감되는 장면과 받아치는 속도로 웃긴다. "
            "A가 이야기를 꺼내면 B가 엉뚱한 해석이나 놀림으로 받아치고, 둘이 같이 웃는다. "
            "사연 속 장면을 두세 마디짜리 짧은 상황극으로 다시 해 보기도 한다. "
            "한 사람이 두세 문장 넘게 혼자 말하지 않고, 짧게 자주 주고받는다. "
            "놀리더라도 듣는 사람이나 사연 속 인물을 깎아내리지 않는다."
        ),
    },
}
