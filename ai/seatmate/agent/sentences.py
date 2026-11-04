"""스트리밍으로 들어오는 글자를 문장 단위로 끊는다. 앱은 문장이 하나 완성될 때마다 바로 음성으로 읽는다.

문장 끝(. ! ? … 。) 뒤에 공백이나 줄바꿈이 오면 한 문장으로 본다. 끝까지 받으면 남은 부분을 마지막 문장으로 낸다.
"""

from __future__ import annotations

import re

_SENTENCE_END = re.compile(r"[.!?…。]+[\"'”’)\]]*\s+")
_CONTROL_CHARACTERS = re.compile(r"[\x00-\x1f\x7f]+")
# Python 표준 re에는 \p{Extended_Pictographic}이 없어 이모지가 모인 범위를 직접 적는다.
_EMOJI = re.compile("[\U0001f000-\U0001faff☀-➿⬀-⯿⌀-⏿️‍]")
_SPACES = re.compile(r"\s+")

# 옆자리는 대화만 할 수 있다. "노래 틀어 드릴까요?"처럼 할 수 없는 일을 해 주겠다는 문장은 서버에서 한 번 더 막는다.
_UNAVAILABLE_OFFER = re.compile(
    r"(틀어|켜|꺼|열어|닫아|전화|찾아|안내해|예약해|검색해|보내|올려|낮춰|바꿔)\s?(드릴까요|드릴게요|드려요|볼까요|줄까요|줄게요)"
)


def clean_sentence(text: str) -> str:
    """음성으로 읽기 좋게 다듬는다: 줄바꿈·제어문자·이모지를 없애고 공백을 하나로 줄인다."""
    text = _CONTROL_CHARACTERS.sub(" ", text)
    text = _EMOJI.sub("", text)
    return _SPACES.sub(" ", text).strip()


def offers_unavailable_action(sentence: str) -> bool:
    return _UNAVAILABLE_OFFER.search(sentence) is not None


class SentenceSplitter:
    def __init__(self) -> None:
        self._buffer = ""

    def push(self, delta: str) -> list[str]:
        self._buffer += delta
        return self._drain(final=False)

    def flush(self) -> list[str]:
        return self._drain(final=True)

    def _drain(self, *, final: bool) -> list[str]:
        sentences: list[str] = []
        start = 0
        for match in _SENTENCE_END.finditer(self._buffer):
            sentences.append(self._buffer[start : match.end()])
            start = match.end()
        self._buffer = self._buffer[start:]
        if final:
            sentences.append(self._buffer)
            self._buffer = ""
        return [cleaned for cleaned in map(clean_sentence, sentences) if cleaned]
