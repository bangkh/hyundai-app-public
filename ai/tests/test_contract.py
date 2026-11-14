import pytest

from seatmate.api.contract import parse_trip_end, parse_trip_start, parse_turn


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


def test_trip_start_and_end():
    assert parse_trip_start({"tripId": "trip-1"}).value.trip_id == "trip-1"
    start = parse_trip_start({"tripId": "trip-1", "driverId": "driver_a", "vehicle": {"gear": "PARK"}}).value
    assert (start.driver_id, start.vehicle) == ("driver_a", {"gear": "PARK"})
    assert not parse_trip_start({"tripId": "trip-1", "driverId": "이름"}).ok
    assert parse_trip_end({"tripId": "trip-1"}).ok
    assert not parse_trip_end({"tripId": "trip-1", "extra": 1}).ok
