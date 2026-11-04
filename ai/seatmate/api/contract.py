"""앱과 AI 서버가 주고받는 요청 형식과 검사. 바꿀 때는 docs/api-contract.md도 같이 고친다.

통합할 때 오타를 빨리 찾도록 모르는 필드가 오면 400으로 알려 준다.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Generic, Literal, TypeVar

from ..llm.validate import has_exact_keys, is_integer_in_range, is_number, is_one_of, is_plain_object, is_usable_text

T = TypeVar("T")

_ID_PATTERN = re.compile(r"[A-Za-z0-9_-]{1,64}")
MAX_DRIVER_SAID_LENGTH = 300
# NaviHelper가 주는 목적지 이름과 지역 주소(번지 제외)의 최대 길이
MAX_PLACE_TEXT_LENGTH = 50
# 차량 상태 필드는 A의 VehicleState(app/.../vehicle/VehicleEvents.kt, docs/vehicle-events.md)와 같은 이름을 쓴다.
GEARS = ("PARK", "REVERSE", "NEUTRAL", "DRIVE", "UNKNOWN")
VEHICLE_SOURCES = ("pleos", "mock")
TURN_TYPES = ("reply", "proactive")
# A가 보내는 필드(a/vehicle-events, 90c68b3 기준)
A_VEHICLE_KEYS = (
    "passengerSeated",
    "passengerDoorOpen",
    "speedKmh",
    "gear",
    "turnSignalOn",
    "warningActive",
    "nextTurnMeters",
    "remainingMin",
    "destination",
    "region",
    "source",
)
# 앱이 따로 채울 수 있는 필드(A의 VehicleState에는 없음)
EXTRA_VEHICLE_KEYS = ("drivingMinutes",)
VEHICLE_KEYS = A_VEHICLE_KEYS + EXTRA_VEHICLE_KEYS
_VEHICLE_BOOLEANS = ("passengerSeated", "passengerDoorOpen", "turnSignalOn", "warningActive")
_VEHICLE_PLACES = ("destination", "region")


@dataclass(frozen=True)
class Parsed(Generic[T]):
    value: T | None = None
    message: str | None = None

    @property
    def ok(self) -> bool:
        return self.message is None


@dataclass(frozen=True)
class TripStartRequest:
    trip_id: str
    # 장기 기억을 운전자별로 나눌 때 쓴다. 지금은 받아만 둔다.
    driver_id: str | None = None
    # 검사를 통과한 차량 상태. LLM에는 이 값만 넘어간다.
    vehicle: dict[str, Any] | None = None


@dataclass(frozen=True)
class TurnRequest:
    trip_id: str
    # reply: 운전자가 한 말에 대답. proactive: 먼저 말을 걸어도 되는 순간이라 할 말이 있는지 묻는 것.
    type: Literal["reply", "proactive"]
    can_speak: bool
    driver_said: str | None = None
    vehicle: dict[str, Any] | None = None


@dataclass(frozen=True)
class TripEndRequest:
    trip_id: str


def _fail(message: str) -> Parsed[Any]:
    return Parsed(message=message)


def _check_keys(value: dict[str, Any], allowed: tuple[str, ...], where: str) -> str | None:
    unknown = [key for key in value if key not in allowed]
    return f"{where}에 모르는 필드가 있습니다: {', '.join(unknown)}" if unknown else None


def _check_id(value: Any, name: str) -> str | None:
    if isinstance(value, str) and _ID_PATTERN.fullmatch(value):
        return None
    return f"{name}는 영문·숫자·-·_로 된 1~64자 문자열이어야 합니다"


def parse_vehicle(value: Any) -> Parsed[dict[str, Any] | None]:
    """차량 상태. 모두 선택 항목이고 null은 "모름"이다. LLM에는 대화 소재로만 넘긴다.

    말해도 되는지는 canSpeak가 정한다. 모르는 값(null, UNKNOWN)과 출처(source)는 LLM에 넘기지 않는다.
    """
    if value is None:
        return Parsed(value=None)
    if not is_plain_object(value):
        return _fail("vehicle은 객체여야 합니다")
    key_error = _check_keys(value, VEHICLE_KEYS, "vehicle")
    if key_error:
        return _fail(key_error)

    for name in _VEHICLE_BOOLEANS:
        if value.get(name) is not None and not isinstance(value[name], bool):
            return _fail(f"vehicle.{name}는 true/false/null이어야 합니다")
    speed = value.get("speedKmh")
    if speed is not None and not (is_number(speed) and 0 <= speed <= 300):
        return _fail("vehicle.speedKmh는 0~300 사이 숫자여야 합니다")
    gear = value.get("gear")
    if gear is not None and not is_one_of(gear, GEARS):
        return _fail(f"vehicle.gear는 {', '.join(GEARS)} 중 하나여야 합니다")
    source = value.get("source")
    if source is not None and not is_one_of(source, VEHICLE_SOURCES):
        return _fail(f"vehicle.source는 {', '.join(VEHICLE_SOURCES)} 중 하나여야 합니다")
    next_turn = value.get("nextTurnMeters")
    if next_turn is not None and not (is_number(next_turn) and 0 <= next_turn <= 1_000_000):
        return _fail("vehicle.nextTurnMeters는 0 이상 숫자여야 합니다")
    remaining = value.get("remainingMin")
    if remaining is not None and not is_integer_in_range(remaining, 0, 24 * 60):
        return _fail("vehicle.remainingMin은 0~1440 사이 정수여야 합니다")
    minutes = value.get("drivingMinutes")
    if minutes is not None and not is_integer_in_range(minutes, 0, 24 * 60):
        return _fail("vehicle.drivingMinutes는 0~1440 사이 정수여야 합니다")
    for name in _VEHICLE_PLACES:
        if value.get(name) is not None and not is_usable_text(value[name], max_length=MAX_PLACE_TEXT_LENGTH):
            return _fail(f"vehicle.{name}은 {MAX_PLACE_TEXT_LENGTH}자 이하 한 줄 문자열이어야 합니다")

    # 검사한 필드 중 아는 값만 새 dict로 옮긴다. LLM에는 이 dict만 넘어간다.
    vehicle: dict[str, Any] = {name: value[name] for name in _VEHICLE_BOOLEANS if value.get(name) is not None}
    if speed is not None:
        vehicle["speedKmh"] = round(speed)
    if gear is not None and gear != "UNKNOWN":
        vehicle["gear"] = gear
    if next_turn is not None:
        vehicle["nextTurnMeters"] = round(next_turn)
    if remaining is not None:
        vehicle["remainingMin"] = remaining
    if minutes is not None:
        vehicle["drivingMinutes"] = minutes
    for name in _VEHICLE_PLACES:
        if value.get(name) is not None:
            vehicle[name] = value[name].strip()
    return Parsed(value=vehicle or None)


def parse_trip_start(body: Any) -> Parsed[TripStartRequest]:
    if not is_plain_object(body):
        return _fail("요청 본문은 JSON 객체여야 합니다")
    key_error = _check_keys(body, ("tripId", "driverId", "vehicle"), "요청")
    if key_error:
        return _fail(key_error)
    id_error = _check_id(body.get("tripId"), "tripId")
    if id_error:
        return _fail(id_error)
    if body.get("driverId") is not None:
        driver_error = _check_id(body["driverId"], "driverId")
        if driver_error:
            return _fail(driver_error)
    vehicle = parse_vehicle(body.get("vehicle"))
    if not vehicle.ok:
        return _fail(vehicle.message)  # type: ignore[arg-type]
    return Parsed(value=TripStartRequest(body["tripId"], body.get("driverId"), vehicle.value))


def parse_turn(body: Any) -> Parsed[TurnRequest]:
    if not is_plain_object(body):
        return _fail("요청 본문은 JSON 객체여야 합니다")
    key_error = _check_keys(body, ("tripId", "type", "driverSaid", "canSpeak", "vehicle"), "요청")
    if key_error:
        return _fail(key_error)
    id_error = _check_id(body.get("tripId"), "tripId")
    if id_error:
        return _fail(id_error)
    turn_type = body.get("type")
    if not is_one_of(turn_type, TURN_TYPES):
        return _fail(f"type은 {', '.join(TURN_TYPES)} 중 하나여야 합니다")
    if not isinstance(body.get("canSpeak"), bool):
        return _fail("canSpeak는 true/false여야 합니다")

    driver_said = body.get("driverSaid")
    if turn_type == "reply":
        if not is_usable_text(driver_said, max_length=MAX_DRIVER_SAID_LENGTH):
            return _fail(f"type이 reply면 driverSaid에 운전자가 한 말을 {MAX_DRIVER_SAID_LENGTH}자 이하로 넣어야 합니다")
    elif "driverSaid" in body:
        return _fail("type이 proactive면 driverSaid를 보내지 않습니다")

    vehicle = parse_vehicle(body.get("vehicle"))
    if not vehicle.ok:
        return _fail(vehicle.message)  # type: ignore[arg-type]
    return Parsed(
        value=TurnRequest(
            trip_id=body["tripId"],
            type=turn_type,  # type: ignore[arg-type]
            can_speak=body["canSpeak"],
            driver_said=driver_said.strip() if turn_type == "reply" else None,
            vehicle=vehicle.value,
        )
    )


def parse_trip_end(body: Any) -> Parsed[TripEndRequest]:
    if not is_plain_object(body) or not has_exact_keys(body, ["tripId"]):
        return _fail('요청 본문은 { "tripId": ... } 형식이어야 합니다')
    id_error = _check_id(body["tripId"], "tripId")
    if id_error:
        return _fail(id_error)
    return Parsed(value=TripEndRequest(body["tripId"]))
