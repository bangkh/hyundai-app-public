import re
from collections import Counter

import pytest

from seatmate.balance_game.cards import BALANCE_CARDS
from seatmate.balance_game.select_card import RECENT_CARD_LIMIT, remember_served_card, select_balance_card

# 운전 중 게임이므로 카드 내용에 지켜야 할 규칙. 카드를 추가할 때도 이 테스트를 통과해야 한다.
MAX_OPTION_LENGTH = 35  # 음성으로 한 번에 읽을 수 있는 길이
MIN_CARDS_PER_CATEGORY = 4
BANNED_TOPICS = [
    ("술·음주", re.compile(r"(^|\s)술|술자리|음주|취중|취해|취하|숙취|2차")),
    ("연애·전애인", re.compile(r"애인|연애|썸|고백")),
    ("정치·종교", re.compile(r"정치|종교|선거|정당|대통령")),
    ("위험 운전", re.compile(r"과속|신호 위반|난폭|칼치기")),
]
CATEGORIES = ["ROAD_TRIP", "FOOD", "CAR_LIFE", "WORK_LIFE", "DAILY", "MONEY_LOYALTY", "PRIVACY_REPUTATION", "ABSURD_SOCIAL"]


def test_ids_are_unique():
    ids = [card.id for card in BALANCE_CARDS]
    assert len(set(ids)) == len(ids) == 51


def test_options_are_short_single_lines_and_different():
    for card in BALANCE_CARDS:
        assert card.option_a.strip() and card.option_b.strip() and card.option_a != card.option_b, card.id
        for option in (card.option_a, card.option_b):
            assert len(option) <= MAX_OPTION_LENGTH and "\n" not in option, f"{card.id}: {option}"


@pytest.mark.parametrize(("topic", "pattern"), BANNED_TOPICS)
def test_no_banned_topics(topic, pattern):
    matched = [card.id for card in BALANCE_CARDS if pattern.search(card.option_a) or pattern.search(card.option_b)]
    assert matched == [], topic


def test_every_category_has_enough_cards():
    counts = Counter(card.category for card in BALANCE_CARDS)
    for category in CATEGORIES:
        assert counts[category] >= MIN_CARDS_PER_CATEGORY, category


def test_skips_recent_cards_and_recent_categories():
    recent = [BALANCE_CARDS[0].id, BALANCE_CARDS[7].id]  # ROAD_TRIP, FOOD
    for index in range(10):
        card = select_balance_card(BALANCE_CARDS, recent, lambda n, index=index: index % n)
        assert card.id not in recent
        assert card.category not in {"ROAD_TRIP", "FOOD"}


def test_falls_back_to_all_cards_when_everything_is_recent():
    cards = BALANCE_CARDS[:2]
    card = select_balance_card(cards, [c.id for c in cards], lambda n: 0)
    assert card in cards


def test_remember_served_card_keeps_recent_limit():
    history: list[str] = []
    for card in BALANCE_CARDS[: RECENT_CARD_LIMIT + 5]:
        history = remember_served_card(history, card.id)
    assert len(history) == RECENT_CARD_LIMIT and history[0] == BALANCE_CARDS[RECENT_CARD_LIMIT + 4].id
