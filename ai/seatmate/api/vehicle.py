"""차량 상태(vehicle) 검사. A의 VehicleState를 JSON으로 바꾼 그대로 받는다.

기준: a/vehicle-events + a/radio-vehicle-api(527192a)의 VehicleEvents.kt, Route.kt, docs/vehicle-events.md.
필드 이름이나 형식이 바뀌면 A와 맞춘 뒤 여기와 docs/api-contract.md를 같이 고친다.

- 모르는 필드는 400으로 알려 준다(통합할 때 오타를 빨리 찾으려고).
- null과 UNKNOWN은 "모름"이다. 받되 결과에서는 뺀다.
- 위도·경도(현재 위치, 집·회사 같은 저장 장소, 사고 위치)는 받기만 하고 버린다.
  라디오에는 동네 이름(region)과 걸리는 시간이면 충분하고, 정확한 위치는 저장하지 않는다.
- 목록은 앞쪽 몇 개만 남긴다. LLM에 넘길 데이터가 지나치게 길어지지 않게 하려는 것이다.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any

from ..llm.validate import is_number, is_plain_object

_DROP = object()  # 검사는 통과했지만 결과에 넣지 않는 값(모름, 좌표 등)
_CODE = re.compile(r"[A-Z0-9_]{1,40}")
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")

GEARS = ("PARK", "REVERSE", "NEUTRAL", "DRIVE", "UNKNOWN")
DRIVING_MODES = ("NORMAL", "ECO", "SPORT")
SOURCES = ("pleos", "mock")
JAM_LEVELS = ("FAST", "MODERATE", "SLOW", "HEAVY")
INCIDENT_KINDS = ("ACCIDENT", "ROAD_DAMAGE", "REPAIRING", "EVENT", "DISASTER", "ETC")

# 결과에 남기는 목록 길이
KEEP_MANEUVERS = 3  # 가까운 안내 지점. 출구·휴게소(branch)는 따로 2개까지 더 남긴다
KEEP_BRANCHES = 2
KEEP_JAMS = 5
KEEP_INCIDENTS = 5
KEEP_CAUTIONS = 5
KEEP_PLACES = 8


class VehicleError(ValueError):
    pass


Check = Callable[[Any, str], Any]  # (값, 경로) → 정리한 값 또는 _DROP. 틀리면 VehicleError


def _boolean(value: Any, path: str) -> Any:
    if not isinstance(value, bool):
        raise VehicleError(f"{path}는 true/false/null이어야 합니다")
    return value


def _number(minimum: float, maximum: float, digits: int | None = 0) -> Check:
    def check(value: Any, path: str) -> Any:
        if not (is_number(value) and minimum <= value <= maximum):
            raise VehicleError(f"{path}는 {minimum:g}~{maximum:g} 사이 숫자여야 합니다")
        return round(value) if digits == 0 else round(value, digits) if digits else value

    return check


def _integer(minimum: int, maximum: int) -> Check:
    def check(value: Any, path: str) -> Any:
        if not (isinstance(value, int) and not isinstance(value, bool) and minimum <= value <= maximum):
            raise VehicleError(f"{path}는 {minimum}~{maximum} 사이 정수여야 합니다")
        return value

    return check


def _text(max_length: int, *, allow_empty: bool = True) -> Check:
    def check(value: Any, path: str) -> Any:
        if not isinstance(value, str) or len(value) > max_length or _CONTROL.search(value):
            raise VehicleError(f"{path}는 {max_length}자 이하 한 줄 문자열이어야 합니다")
        text = value.strip()
        if not text:
            if not allow_empty:
                raise VehicleError(f"{path}가 비어 있습니다")
            return _DROP
        return text

    return check


def _one_of(allowed: tuple[str, ...], *, drop: tuple[str, ...] = ()) -> Check:
    def check(value: Any, path: str) -> Any:
        if not isinstance(value, str) or value not in allowed:
            raise VehicleError(f"{path}는 {', '.join(allowed)} 중 하나여야 합니다")
        return _DROP if value in drop else value

    return check


def _code(value: Any, path: str) -> Any:
    if not isinstance(value, str) or not _CODE.fullmatch(value):
        raise VehicleError(f"{path}는 대문자·숫자·_로 된 코드여야 합니다")
    return value


def _ignored(check: Check) -> Check:
    """검사만 하고 결과에서는 뺀다(좌표, 출처)."""

    def wrapped(value: Any, path: str) -> Any:
        check(value, path)
        return _DROP

    return wrapped


_LATITUDE = _ignored(_number(-90, 90, None))
_LONGITUDE = _ignored(_number(-180, 180, None))


def _object(fields: dict[str, Check]) -> Check:
    def check(value: Any, path: str) -> Any:
        if not is_plain_object(value):
            raise VehicleError(f"{path}는 객체여야 합니다")
        unknown = [key for key in value if key not in fields]
        if unknown:
            raise VehicleError(f"{path}에 모르는 필드가 있습니다: {', '.join(unknown)}")
        cleaned: dict[str, Any] = {}
        for key, field_check in fields.items():
            item = value.get(key)
            if item is None:
                continue
            result = field_check(item, f"{path}.{key}")
            if result is not _DROP:
                cleaned[key] = result
        return cleaned

    return check


def _array(item: Check, max_items: int) -> Check:
    def check(value: Any, path: str) -> Any:
        if not isinstance(value, list) or len(value) > max_items:
            raise VehicleError(f"{path}는 {max_items}개 이하 배열이어야 합니다")
        return [item(element, f"{path}[{index}]") for index, element in enumerate(value)]

    return check


_MANEUVER = _object({"kind": _code, "description": _text(100), "distanceM": _number(0, 1_000_000), "branch": _boolean})
_JAM = _object(
    {
        "level": _one_of(JAM_LEVELS),
        "roadName": _text(50),
        "fromName": _text(50),
        "toName": _text(50),
        "startM": _number(0, 1_000_000),
        "lengthM": _number(0, 1_000_000),
        "avgKmh": _number(0, 300),
    }
)
_INCIDENT = _object({"kind": _one_of(INCIDENT_KINDS), "description": _text(200), "latitude": _LATITUDE, "longitude": _LONGITUDE})
_CAUTION = _object({"kind": _code, "distanceM": _integer(0, 1_000_000)})
_STOP = _object({"name": _text(50), "remainingM": _integer(0, 10_000_000), "remainingMin": _integer(0, 10_000)})
_ROUTE = _object(
    {
        "maneuvers": _array(_MANEUVER, 100),
        "jams": _array(_JAM, 100),
        "incidents": _array(_INCIDENT, 50),
        "cautions": _array(_CAUTION, 100),
        "waypoints": _array(_STOP, 20),
        "delayMin": _integer(0, 10_000),
    }
)
_PLACE = _object(
    {
        "name": _text(50, allow_empty=False),
        "kind": _code,
        "latitude": _LATITUDE,
        "longitude": _LONGITUDE,
        "distanceM": _integer(0, 10_000_000),
        "etaMin": _integer(0, 10_000),
    }
)

_VEHICLE = _object(
    {
        # 탑승·침묵 (옆자리 때부터)
        "passengerSeated": _boolean,
        "passengerDoorOpen": _boolean,
        "speedKmh": _number(0, 300),
        "gear": _one_of(GEARS, drop=("UNKNOWN",)),
        "turnSignalOn": _boolean,
        "warningActive": _boolean,
        "nextTurnMeters": _number(0, 1_000_000),
        "remainingMin": _integer(0, 10_000),
        "destination": _text(50),
        "region": _text(50),
        # 라디오 (2026-11-05)
        "remainingKm": _number(0, 10_000, 1),
        "tollWon": _integer(0, 1_000_000),
        "latitude": _LATITUDE,
        "longitude": _LONGITUDE,
        "speedLimitKmh": _integer(0, 300),
        "route": _ROUTE,
        "places": _array(_PLACE, 30),
        "occupants": _integer(0, 12),
        "fuelPercent": _integer(0, 100),
        "batteryPercent": _integer(0, 100),
        "rangeKm": _number(0, 5_000),
        "tripMin": _integer(0, 10_000),
        "tripKm": _number(0, 100_000, 1),
        "wiperOn": _boolean,
        "cabinTempC": _number(-60, 90, 1),
        "outsideTempC": _number(-60, 70, 1),
        "drivingMode": _one_of(DRIVING_MODES),
        "source": _ignored(_one_of(SOURCES)),
        # A의 VehicleState에 없는 추가 필드
        "drivingMinutes": _integer(0, 1440),
    }
)


def _trim(vehicle: dict[str, Any]) -> dict[str, Any]:
    """목록을 앞쪽 몇 개만 남기고, 빈 목록과 빈 경로는 뺀다."""
    route = vehicle.get("route")
    if route is not None:
        maneuvers = route.get("maneuvers", [])
        nearest = maneuvers[:KEEP_MANEUVERS]
        branches = [m for m in maneuvers[KEEP_MANEUVERS:] if m.get("branch")][:KEEP_BRANCHES]
        trimmed = {
            "maneuvers": nearest + branches,
            "jams": route.get("jams", [])[:KEEP_JAMS],
            "incidents": route.get("incidents", [])[:KEEP_INCIDENTS],
            "cautions": route.get("cautions", [])[:KEEP_CAUTIONS],
            "waypoints": route.get("waypoints", []),
        }
        trimmed = {key: items for key, items in trimmed.items() if items}
        if "delayMin" in route:
            trimmed["delayMin"] = route["delayMin"]
        if trimmed:
            vehicle["route"] = trimmed
        else:
            del vehicle["route"]
    places = vehicle.get("places")
    if places is not None:
        if places:
            vehicle["places"] = places[:KEEP_PLACES]
        else:
            del vehicle["places"]
    return vehicle


def parse_vehicle_state(value: Any) -> dict[str, Any] | None:
    """검사를 통과한 차량 상태. 남는 값이 없으면 None. 틀리면 VehicleError."""
    if value is None:
        return None
    cleaned = _trim(_VEHICLE(value, "vehicle"))
    return cleaned or None
