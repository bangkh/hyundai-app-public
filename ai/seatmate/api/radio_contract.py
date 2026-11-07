"""라디오 API 요청 형식과 검사. 바꿀 때는 docs/radio-api.md도 같이 고친다."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from ..llm.validate import is_one_of, is_plain_object
from ..radio.catalog import DJ_TYPES, MAX_TOPICS, TOPICS
from ..radio.planner import DEFAULT_MIX, MIXES
from ..radio.show import EVENT_TYPES
from .contract import Parsed
from .vehicle import VehicleError, parse_vehicle_state

TRIP_ID = re.compile(r"[A-Za-z0-9_-]{1,64}")
SEGMENT_ID = re.compile(r"seg-\d{4,6}")


@dataclass(frozen=True)
class RadioStart:
    trip_id: str
    topics: tuple[str, ...]
    dj: str
    vehicle: dict[str, Any] | None
    mix: str = DEFAULT_MIX


@dataclass(frozen=True)
class RadioEvent:
    type: str
    vehicle: dict[str, Any] | None


def _fail(message: str) -> Parsed[Any]:
    return Parsed(message=message)


def _unknown(value: dict[str, Any], allowed: tuple[str, ...], where: str) -> str | None:
    unknown = [key for key in value if key not in allowed]
    return f"{where}에 모르는 필드가 있습니다: {', '.join(unknown)}" if unknown else None


def _vehicle(value: Any) -> Parsed[dict[str, Any] | None]:
    try:
        return Parsed(value=parse_vehicle_state(value))
    except VehicleError as error:
        return _fail(str(error))


def parse_radio_start(body: Any) -> Parsed[RadioStart]:
    if not is_plain_object(body):
        return _fail("요청 본문은 JSON 객체여야 합니다")
    if error := _unknown(body, ("tripId", "settings", "vehicle"), "요청"):
        return _fail(error)
    trip_id = body.get("tripId")
    if not (isinstance(trip_id, str) and TRIP_ID.fullmatch(trip_id)):
        return _fail("tripId는 영문·숫자·-·_로 된 1~64자 문자열이어야 합니다")
    settings = body.get("settings")
    if not is_plain_object(settings):
        return _fail('settings는 { "topics": [...], "dj": ... } 객체여야 합니다')
    if error := _unknown(settings, ("topics", "dj", "mix"), "settings"):
        return _fail(error)
    topics = settings.get("topics")
    if (
        not isinstance(topics, list)
        or not 1 <= len(topics) <= MAX_TOPICS
        or len(set(map(str, topics))) != len(topics)
        or not all(is_one_of(topic, TOPICS) for topic in topics)
    ):
        return _fail(f"settings.topics는 {', '.join(TOPICS)} 중 1~{MAX_TOPICS}개를 겹치지 않게 고른 배열이어야 합니다")
    if not is_one_of(settings.get("dj"), DJ_TYPES):
        return _fail(f"settings.dj는 {', '.join(DJ_TYPES)} 중 하나여야 합니다")
    mix = settings.get("mix", DEFAULT_MIX)
    if not is_one_of(mix, MIXES):
        return _fail(f"settings.mix는 {', '.join(MIXES)} 중 하나여야 합니다(빼면 {DEFAULT_MIX})")
    vehicle = _vehicle(body.get("vehicle"))
    if not vehicle.ok:
        return _fail(vehicle.message)  # type: ignore[arg-type]
    return Parsed(value=RadioStart(trip_id, tuple(topics), settings["dj"], vehicle.value, mix))


def parse_radio_event(body: Any) -> Parsed[RadioEvent]:
    if not is_plain_object(body):
        return _fail("요청 본문은 JSON 객체여야 합니다")
    if error := _unknown(body, ("type", "vehicle"), "요청"):
        return _fail(error)
    if not is_one_of(body.get("type"), EVENT_TYPES):
        return _fail("type은 A의 VehicleEventType 중 하나여야 합니다(docs/radio-api.md 참고)")
    vehicle = _vehicle(body.get("vehicle"))
    if not vehicle.ok:
        return _fail(vehicle.message)  # type: ignore[arg-type]
    return Parsed(value=RadioEvent(body["type"], vehicle.value))
