"""사연 공급원. 사연은 온에어(bangkh, feature/community-radio-mvp의 community-radio/)가 고르고 거른다.

온에어의 GET /api/posts는 듣는 사람의 관심사·수위(온에어 프로필)에 맞게 거르고 순화한 사연을 순위대로 준다.
B는 그 목록에서 듣는 사람이 고른 주제(온에어 관심사와 같은 이름)의 사연을 고르고, DJ 소개 → 사연 본문(그대로) → DJ 반응 코너로 만든다.
본문은 고치지 않는다. 수위·권리 검사는 온에어가 이미 했다.

- 온에어는 같은 PC(localhost)에서만 부를 수 있다(온에어의 로컬 전용 검사). B 서버와 같은 컴퓨터에서 띄운다.
- 온에어에 연결되지 않거나 맞는 사연이 없으면 None을 돌려준다. 그러면 B가 이야기를 지어낸다.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any, Protocol

import httpx

from ..llm.validate import is_plain_object, is_usable_text

logger = logging.getLogger("seatmate.radio.stories")

MAX_STORY_CHARS = 800  # 이보다 긴 사연은 한 코너에 읽기 길어서 건너뛴다
# 온에어 필터가 남긴 "[순화]" 같은 표시. 화면용이라 소리로 읽으면 말이 안 된다(녹음에서 "[순화], 그래도 웃고 넘겼다").
# 본문은 고치지 않고 읽으므로, 이런 표시가 있는 사연은 건너뛰고 다른 사연을 고른다.
_MARKER = re.compile(r"\[[^\[\]\n]{1,10}\]")
DISCLOSURES = {
    "fiction": "창작 사연이에요.",
    "adaptation": "커뮤니티 소재를 바탕으로 각색한 이야기예요. 대사와 반응에는 창작이 포함돼 있어요.",
    "anecdote": "사용자가 제공한 경험담을 각색했어요. 실제 일인지는 별도로 확인되지 않았어요.",
    "trivia": "사용자가 제공한 글에서 질문을 가져온 잡학 이야기예요.",
}


@dataclass(frozen=True)
class Story:
    id: str
    title: str
    body: str
    tags: tuple[str, ...]
    cluster: str | None
    fiction: bool  # 지어낸 사연이면 실제 청취자가 보냈다고 말하지 않는다
    author: str | None  # 실제 사연일 때 소개할 이름
    content_kind: str | None = None  # 온에어의 창작·각색·경험담·잡학 분류. 구 API는 생략

    @property
    def disclosure(self) -> str | None:
        return DISCLOSURES.get(self.content_kind)

    @property
    def spoken_title(self) -> str:
        """DJ가 소개할 때 읽는 제목. 온에어 샘플 제목 뒤의 " · 주말 아침" 같은 꼬리표는 내용과 상관없어 뺀다."""
        return self.title.split(" · ")[0].strip() or self.title


class StorySource(Protocol):
    async def pick(
        self, topics: tuple[str, ...], used_ids: set[str], used_clusters: set[str], avoid: frozenset[str] = frozenset()
    ) -> Story | None: ...


def parse_story(item: Any) -> Story | None:
    """온에어 PostView 하나를 Story로. 형식이 틀리거나 너무 길면 None."""
    if not is_plain_object(item) or item.get("safety_status") != "allow":
        return None
    # The upstream OnAir API filters rights and revocations, but a stale or
    # incorrectly configured feed must never be able to bypass those checks.
    if item.get("rights_status") not in ("owned_sample", "licensed") or item.get("source_deleted_at"):
        return None
    if not (isinstance(item.get("id"), str) and is_usable_text(item.get("title"), max_length=200)):
        return None
    body = item.get("body")
    if not isinstance(body, str) or not body.strip() or len(body) > MAX_STORY_CHARS or "\x00" in body:
        return None
    if _MARKER.search(body) or _MARKER.search(item["title"]):
        logger.info("표시가 남은 사연은 건너뜀: %s", item["id"])
        return None
    tags = item.get("tags") if isinstance(item.get("tags"), list) else []
    kind = item.get("content_kind")
    content_kind = kind if isinstance(kind, str) and kind in DISCLOSURES else None
    # 이용 허락(licensed)은 내용이 실화라는 뜻이 아니다. 새 분류가 있으면 그 값을 우선한다.
    fiction = (
        content_kind in ("fiction", "adaptation")
        if content_kind is not None
        else item.get("rights_status") == "owned_sample" or item.get("source") == "original-fiction"
    )
    author = item.get("source_author_display")
    return Story(
        id=item["id"],
        title=item["title"].strip(),
        body=" ".join(body.split()),
        tags=tuple(t for t in tags if isinstance(t, str)),
        cluster=item.get("duplicate_cluster_id") if isinstance(item.get("duplicate_cluster_id"), str) else None,
        fiction=fiction,
        author=None if fiction or not isinstance(author, str) else author.strip() or None,
        content_kind=content_kind,
    )


def choose(
    stories: Iterable[Story],
    topics: tuple[str, ...],
    used_ids: set[str],
    used_clusters: set[str],
    avoid: frozenset[str] = frozenset(),
) -> Story | None:
    """고른 주제(온에어 관심사와 같은 이름)의 사연을 먼저, 없으면 온에어가 높게 매긴 순서대로.

    topics는 앞에 둔 주제일수록 먼저 찾는다(첫 번째가 이번 코너의 주제). 같은 주제 안에서는 온에어 순서를 따른다.
    한 방송에서 같은 사연·묶음은 다시 쓰지 않는다. avoid 태그가 붙은 사연(동승자가 있을 때의 사적인 주제)은 고르지 않는다.
    """
    fresh = [
        s
        for s in stories
        if s.id not in used_ids and (s.cluster is None or s.cluster not in used_clusters) and not avoid.intersection(s.tags)
    ]
    for topic in topics:
        found = next((s for s in fresh if topic in s.tags), None)
        if found is not None:
            return found
    return fresh[0] if fresh else None


class OnAirStories:
    def __init__(self, base_url: str, http: httpx.AsyncClient | None = None, timeout_sec: float = 5.0) -> None:
        self._url = base_url.rstrip("/") + "/api/posts"
        self._http = http or httpx.AsyncClient(timeout=timeout_sec)

    async def pick(
        self, topics: tuple[str, ...], used_ids: set[str], used_clusters: set[str], avoid: frozenset[str] = frozenset()
    ) -> Story | None:
        try:
            response = await self._http.get(self._url, params={"offset": 0, "limit": 50})
        except httpx.HTTPError as error:
            logger.warning("온에어에 연결하지 못함: %s", type(error).__name__)
            return None
        if response.status_code != 200:
            logger.warning("온에어 사연 목록 실패 %s", response.status_code)
            return None
        try:
            payload = response.json()
        except ValueError:
            logger.warning("온에어 응답이 JSON이 아님")
            return None
        if not is_plain_object(payload) or not isinstance(payload.get("items"), list):
            logger.warning("온에어 응답에 사연 목록(items)이 없음")
            return None
        stories = [story for story in map(parse_story, payload["items"]) if story is not None]
        return choose(stories, topics, used_ids, used_clusters, avoid)
