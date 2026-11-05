import copy

import pytest

from seatmate.api.contract import parse_vehicle

# A 문서(docs/vehicle-events.md, a/radio-vehicle-api 527192a)에 있는 에뮬레이터 실제 값 그대로
A_EMULATOR_STATE = {
    "passengerSeated": True,
    "occupants": 2,
    "speedKmh": 0.0,
    "gear": "PARK",
    "turnSignalOn": False,
    "warningActive": False,
    "destination": "판교역",
    "remainingMin": 16,
    "remainingKm": 3.1,
    "tollWon": 0,
    "nextTurnMeters": 80.0,
    "region": "수정구 시흥동",
    "latitude": 37.4127,
    "longitude": 127.0947,
    "speedLimitKmh": None,
    "route": {
        "maneuvers": [
            {"kind": "LEFT", "description": "기업지원허브 방면", "distanceM": 80.0, "branch": False},
            {"kind": "RIGHT", "description": "판교IC 방면", "distanceM": 460.0, "branch": False},
        ],
        "jams": [
            {
                "level": "HEAVY",
                "roadName": "대왕판교로",
                "fromName": "",
                "toName": "판교테크노중앙사거리",
                "startM": 1100.0,
                "lengthM": 500.0,
                "avgKmh": 8.7,
            }
        ],
        "incidents": [],
        "cautions": [],
        "waypoints": [],
        "delayMin": 7,
    },
    "places": [{"name": "판교역", "kind": "RECENT", "latitude": 37.3947, "longitude": 127.1112, "distanceM": 3211, "etaMin": 16}],
    "fuelPercent": None,
    "batteryPercent": 12,
    "rangeKm": 40.0,
    "tripMin": None,
    "tripKm": None,
    "wiperOn": True,
    "cabinTempC": 19.1,
    "outsideTempC": 25.0,
    "drivingMode": None,
    "source": "pleos",
}


def test_accepts_a_emulator_state_and_drops_coordinates_and_unknowns():
    vehicle = parse_vehicle(A_EMULATOR_STATE).value
    assert vehicle == {
        "passengerSeated": True,
        "speedKmh": 0,
        "gear": "PARK",
        "turnSignalOn": False,
        "warningActive": False,
        "nextTurnMeters": 80,
        "remainingMin": 16,
        "destination": "판교역",
        "region": "수정구 시흥동",
        "remainingKm": 3.1,
        "tollWon": 0,
        "route": {
            "maneuvers": [
                {"kind": "LEFT", "description": "기업지원허브 방면", "distanceM": 80, "branch": False},
                {"kind": "RIGHT", "description": "판교IC 방면", "distanceM": 460, "branch": False},
            ],
            "jams": [
                {
                    "level": "HEAVY",
                    "roadName": "대왕판교로",
                    "toName": "판교테크노중앙사거리",
                    "startM": 1100,
                    "lengthM": 500,
                    "avgKmh": 9,
                }
            ],
            "delayMin": 7,
        },
        "places": [{"name": "판교역", "kind": "RECENT", "distanceM": 3211, "etaMin": 16}],
        "occupants": 2,
        "batteryPercent": 12,
        "rangeKm": 40,
        "wiperOn": True,
        "cabinTempC": 19.1,
        "outsideTempC": 25.0,
    }
    # 정확한 위치는 어디에도 남지 않는다.
    assert "latitude" not in str(vehicle) and "longitude" not in str(vehicle)


def test_state_without_route_or_known_values():
    unknown = {"gear": "UNKNOWN", "route": None, "places": [], "speedKmh": None, "source": "mock"}
    assert parse_vehicle(unknown).value is None
    empty_route = {"route": {"maneuvers": [], "jams": [], "incidents": [], "cautions": [], "waypoints": [], "delayMin": None}}
    assert parse_vehicle(empty_route).value is None


def test_long_lists_are_trimmed_but_branches_are_kept():
    maneuvers = [{"kind": "STRAIGHT", "description": f"{i}번 지점", "distanceM": i * 100.0, "branch": False} for i in range(10)]
    maneuvers.append({"kind": "RESTAREA", "description": "만남의광장휴게소", "distanceM": 2000.0, "branch": True})
    jams = [
        {"level": "SLOW", "roadName": "도로", "fromName": "", "toName": "", "startM": 0.0, "lengthM": 1.0, "avgKmh": 20.0}
    ] * 9
    vehicle = parse_vehicle({"route": {"maneuvers": maneuvers, "jams": jams}}).value
    kept = vehicle["route"]["maneuvers"]
    assert [m["description"] for m in kept] == ["0번 지점", "1번 지점", "2번 지점", "만남의광장휴게소"]
    assert len(vehicle["route"]["jams"]) == 5


def test_incident_coordinates_are_dropped():
    route = {"incidents": [{"kind": "ACCIDENT", "description": "2차로 사고", "latitude": 37.1, "longitude": 127.1}]}
    assert parse_vehicle({"route": route}).value == {"route": {"incidents": [{"kind": "ACCIDENT", "description": "2차로 사고"}]}}


def _with(path, value):
    state = copy.deepcopy(A_EMULATOR_STATE)
    target = state
    for key in path[:-1]:
        target = target[key]
    target[path[-1]] = value
    return state


@pytest.mark.parametrize(
    ("path", "value", "message"),
    [
        (("speedKmh",), -1, "vehicle.speedKmh"),
        (("gear",), "D", "vehicle.gear"),
        (("occupants",), 2.5, "vehicle.occupants"),
        (("batteryPercent",), 120, "vehicle.batteryPercent"),
        (("drivingMode",), "TURBO", "vehicle.drivingMode"),
        (("latitude",), 200.0, "vehicle.latitude"),
        (("route", "jams", 0, "level"), "JAM", "vehicle.route.jams[0].level"),
        (("route", "maneuvers", 0, "kind"), "left turn", "vehicle.route.maneuvers[0].kind"),
        (("route", "maneuvers", 0, "branch"), "no", "vehicle.route.maneuvers[0].branch"),
        (("places", 0, "name"), " ", "vehicle.places[0].name"),
        (("places",), "판교역", "vehicle.places"),
        (("region",), "줄\n바꿈", "vehicle.region"),
    ],
)
def test_bad_values_say_where(path, value, message):
    parsed = parse_vehicle(_with(path, value))
    assert not parsed.ok and message in parsed.message


@pytest.mark.parametrize(
    ("path", "message"),
    [
        (("speedKph",), "vehicle에 모르는 필드가 있습니다: speedKph"),
        (("route", "eta"), "vehicle.route에 모르는 필드가 있습니다: eta"),
        (("places", 0, "address"), "vehicle.places[0]에 모르는 필드가 있습니다: address"),
    ],
)
def test_unknown_fields_are_reported_with_path(path, message):
    parsed = parse_vehicle(_with(path, 1))
    assert not parsed.ok and message in parsed.message
