"""다음에 낼 카드를 고른다. llmgame(AI피셜)의 카드 선택 로직을 옮겨 왔다.

- 최근에 낸 카드(RECENT_CARD_LIMIT장)는 다시 내지 않는다. 전부 최근 카드면 전체에서 고른다.
- 그 안에서 직전 두 장과 다른 유형을 먼저 고른다. 비슷한 질문이 연달아 나오지 않게 하려는 것이다.
- 난수는 편향 없이 고른다(secrets.randbelow). 테스트에서는 고르는 함수를 주입한다.
"""

from __future__ import annotations

import secrets
from collections.abc import Callable, Sequence

from .cards import BalanceCard

RECENT_CARD_LIMIT = 20
_CATEGORY_SPACING = 2

RandomIndex = Callable[[int], int]


def select_balance_card(
    cards: Sequence[BalanceCard], previous_card_ids: Sequence[str], random_index: RandomIndex = secrets.randbelow
) -> BalanceCard:
    """previous_card_ids는 이전에 낸 카드 id다. 가장 최근 것이 맨 앞."""
    if not cards:
        raise ValueError("BALANCE_CARD_POOL_EMPTY")
    recent_ids = set(previous_card_ids[:RECENT_CARD_LIMIT])
    base_pool = [card for card in cards if card.id not in recent_ids] or list(cards)

    by_id = {card.id: card for card in cards}
    recent_categories = {by_id[i].category for i in previous_card_ids[:_CATEGORY_SPACING] if i in by_id}
    pool = [card for card in base_pool if card.category not in recent_categories] or base_pool

    index = random_index(len(pool))
    if not 0 <= index < len(pool):
        raise ValueError("BALANCE_CARD_RANDOM_INVALID")
    return pool[index]


def remember_served_card(previous_card_ids: Sequence[str], card_id: str) -> list[str]:
    """방금 낸 카드를 기록에 추가한다. 최근 RECENT_CARD_LIMIT장만 남긴다."""
    return [card_id, *(i for i in previous_card_ids if i != card_id)][:RECENT_CARD_LIMIT]
