"""먼저 말을 걸 때의 LLM 응답 형식(realtime 작업).

말하지 않는 선택(silent)도 있어서 JSON으로 받는다. 운전자 말에 대답할 때는 빨리 읽기 시작하도록
일반 텍스트 스트리밍을 쓰므로 이 형식을 쓰지 않는다.
기억할 항목은 여기서 뽑지 않는다. 실시간 모델은 날짜 계산을 자주 틀려서, 운행이 끝난 뒤 요약 모델이 뽑는다.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal

from ..validate import has_exact_keys, is_one_of, is_plain_object, is_usable_text

AGENT_ACTIONS = ("speak", "silent", "ask_permission")
AgentAction = Literal["speak", "silent", "ask_permission"]
# 두 문장 정도. 음성으로 읽기에 길지 않게 한다.
MAX_UTTERANCE_LENGTH = 120


@dataclass(frozen=True)
class AgentTurn:
    action: AgentAction
    # 운전자에게 할 말. silent면 빈 문자열.
    utterance: str
    # 말한 뒤 운전자의 대답을 기다릴지. silent면 False.
    expect_reply: bool


AGENT_TURN_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "action": {
            "type": "string",
            "enum": list(AGENT_ACTIONS),
            "description": "speak: 말한다, silent: 말하지 않는다, ask_permission: 무언가 하기 전에 운전자에게 먼저 묻는다",
        },
        "utterance": {
            "type": "string",
            "maxLength": MAX_UTTERANCE_LENGTH,
            "description": "운전자에게 할 말. 두 문장 이내의 한국어 해요체 구어. silent면 빈 문자열.",
        },
        "expectReply": {"type": "boolean", "description": "질문이라 대답을 기다리면 true. 대답이 필요 없는 말이면 false."},
    },
    "required": ["action", "utterance", "expectReply"],
}


def parse_agent_turn(value: Any) -> AgentTurn | None:
    if not is_plain_object(value) or not has_exact_keys(value, ["action", "utterance", "expectReply"]):
        return None
    if not is_one_of(value["action"], AGENT_ACTIONS) or not isinstance(value["expectReply"], bool):
        return None
    if value["action"] == "silent":
        return AgentTurn("silent", "", False)
    if not is_usable_text(value["utterance"], max_length=MAX_UTTERANCE_LENGTH):
        return None
    return AgentTurn(value["action"], value["utterance"].strip(), value["expectReply"])
