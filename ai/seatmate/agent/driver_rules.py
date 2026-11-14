"""운전자 발화 중 LLM에 맡기지 않고 바로 처리하는 것.

안전과 직결되거나 반드시 지켜야 하는 요청이라, 모델의 판단과 응답 속도에 기대지 않는다.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

DriverRule = Literal["drowsy", "quiet"]

_DROWSY = re.compile(r"졸려|졸리|졸음|잠\s?(이\s?)?와|잠\s?(이\s?)?온다|눈이\s?감|눈\s?감겨")
_QUIET = re.compile(r"조용히|그만\s?말|말\s?(좀\s?)?걸지\s?마|시끄러|입\s?다물|닥쳐|말\s?그만")


def match_driver_rule(driver_said: str) -> DriverRule | None:
    if _DROWSY.search(driver_said):
        return "drowsy"
    if _QUIET.search(driver_said):
        return "quiet"
    return None


@dataclass(frozen=True)
class RuleResponse:
    utterance: str
    # 먼저 말을 걸지 않을 시간
    quiet_ms: int


DRIVER_RULE_RESPONSES: dict[DriverRule, RuleResponse] = {
    "drowsy": RuleResponse(
        "졸릴 때는 대화로 버티기보다 쉬어 가는 게 안전해요. 가까운 쉼터에서 잠깐 쉬었다 가요.", 15 * 60 * 1000
    ),
    "quiet": RuleResponse("알겠어요. 조용히 있을게요.", 30 * 60 * 1000),
}
