import pytest

from seatmate.api.contract import parse_trip_end, parse_trip_start, parse_turn, parse_vehicle


def test_reply_request_is_trimmed():
    parsed = parse_turn({"tripId": "trip-1", "type": "reply", "driverSaid": "  발표 끝났어 ", "canSpeak": True})
    assert parsed.ok
    assert (parsed.value.type, parsed.value.driver_said, parsed.value.can_speak) == ("reply", "발표 끝났어", True)


def test_proactive_request_without_driver_said():
    parsed = parse_turn({"tripId": "trip-1", "type": "proactive", "canSpeak": False, "vehicle": {"speedKmh": 80.4}})
    assert parsed.ok and parsed.value.driver_said is None and parsed.value.vehicle == {"speedKmh": 80}


@pytest.mark.parametrize(
    ("body", "message"),
    [
        ({"tripId": "trip-1", "type": "reply", "canSpeak": True}, "driverSaid"),
        ({"tripId": "trip-1", "type": "reply", "driverSaid": "   ", "canSpeak": True}, "driverSaid"),
        ({"tripId": "trip-1", "type": "reply", "driverSaid": "가" * 301, "canSpeak": True}, "driverSaid"),
        ({"tripId": "trip-1", "type": "proactive", "driverSaid": "안녕", "canSpeak": True}, "driverSaid를 보내지 않습니다"),
        ({"tripId": "trip-1", "type": "reply", "driverSaid": "안녕"}, "canSpeak"),
        ({"tripId": "trip 1", "type": "reply", "driverSaid": "안녕", "canSpeak": True}, "tripId"),
        ({"tripId": "trip-1", "type": "talk", "canSpeak": True}, "type"),
        ({"tripId": "trip-1", "type": "reply", "userText": "안녕", "canSpeak": True}, "모르는 필드가 있습니다: userText"),
        ("trip-1", "JSON 객체"),
    ],
)
def test_bad_turn_requests_explain_why(body, message):
    parsed = parse_turn(body)
    assert not parsed.ok and message in parsed.message


def test_vehicle_accepts_a_role_state_and_drops_unknowns():
    # A의 VehicleState를 JSON으로 바꾼 그대로(docs/vehicle-events.md 예시)
    a_state = {
        "passengerSeated": False,
        "passengerDoorOpen": False,
        "speedKmh": 62.4,
        "gear": "DRIVE",
        "turnSignalOn": False,
        "source": "pleos",
    }
    assert parse_vehicle(a_state).value == {
        "passengerSeated": False,
        "passengerDoorOpen": False,
        "turnSignalOn": False,
        "speedKmh": 62,
        "gear": "DRIVE",
    }
    # null과 UNKNOWN은 "모름"이라 LLM에 넘기지 않는다.
    unknown = {"passengerSeated": None, "speedKmh": None, "gear": "UNKNOWN", "turnSignalOn": None, "source": "mock"}
    assert parse_vehicle(unknown).value is None
    extra = parse_vehicle({"drivingMinutes": 25, "navigating": True, "destinationLabel": " 집 "})
    assert extra.value == {"navigating": True, "drivingMinutes": 25, "destinationLabel": "집"}
    assert parse_vehicle(None).value is None


@pytest.mark.parametrize(
    ("vehicle", "message"),
    [
        ({"speedKmh": -1}, "speedKmh"),
        ({"speedKmh": True}, "speedKmh"),
        ({"gear": "D"}, "gear"),
        ({"passengerSeated": "yes"}, "passengerSeated"),
        ({"source": "real"}, "source"),
        ({"drivingMinutes": 1.5}, "drivingMinutes"),
        ({"destinationLabel": "서울특별시 어딘가 아주 긴 주소 123-45 번지"}, "destinationLabel"),
        ({"speedKph": 60}, "모르는 필드가 있습니다: speedKph"),
    ],
)
def test_bad_vehicle_values(vehicle, message):
    parsed = parse_vehicle(vehicle)
    assert not parsed.ok and message in parsed.message


def test_trip_start_and_end():
    assert parse_trip_start({"tripId": "trip-1"}).value.trip_id == "trip-1"
    start = parse_trip_start({"tripId": "trip-1", "driverId": "driver_a", "vehicle": {"gear": "PARK"}}).value
    assert (start.driver_id, start.vehicle) == ("driver_a", {"gear": "PARK"})
    assert not parse_trip_start({"tripId": "trip-1", "driverId": "이름"}).ok
    assert parse_trip_end({"tripId": "trip-1"}).ok
    assert not parse_trip_end({"tripId": "trip-1", "extra": 1}).ok
