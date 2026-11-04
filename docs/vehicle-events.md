# 차량 이벤트 (A → D·B 계약 초안)

A가 만드는 표준 이벤트와 차량 상태 형식이다. D(정책 엔진)는 이벤트를 받고, B(서버)에는 같은 상태를 JSON으로 보낸다. 이름이나 필드를 바꾸려면 A와 먼저 맞춘다.

코드: `app/src/main/java/kr/seatmate/app/vehicle/`

| 파일 | 내용 |
|---|---|
| `VehicleEvents.kt` | `VehicleState`, `VehicleEventType`, `VehicleEventAdapter`(상태 변화 → 이벤트), `MockVehicleSource` |
| `PleosVehicleSource.kt` | 실제 차량. Pleos Vehicle SDK(좌석·도어·방향지시등) + AAOS(속도·기어) |

## 쓰는 법

```kotlin
val adapter = VehicleEventAdapter { event -> policyEngine.onEvent(event) }   // D
val source: VehicleSource = PleosVehicleSource(context)                      // 또는 MockVehicleSource()
source.start(
    onState = { state -> adapter.update(state, SystemClock.elapsedRealtime()) },
    onStatus = { message -> Log.i("SeatmateVehicle", message) },
)
// 끝낼 때 source.stop()
```

콜백은 모두 메인 스레드에서 온다. `adapter.state`로 언제든 최신 상태를 읽을 수 있다.

## 차량 상태 `VehicleState`

| 필드 | 타입 | 출처 | 비고 |
|---|---|---|---|
| `passengerSeated` | Boolean? | Pleos `Seat` 좌석 점유, 조수석(ROW_1_RIGHT) | |
| `passengerDoorOpen` | Boolean? | Pleos `Door` 위치, 조수석 문 | 위치 > 0이면 열림 |
| `speedKmh` | Double? | AAOS `PERF_VEHICLE_SPEED` | 후진도 양수 |
| `gear` | PARK / REVERSE / NEUTRAL / DRIVE / UNKNOWN | AAOS `GEAR_SELECTION` | |
| `turnSignalOn` | Boolean? | Pleos `TurnSignal` | 좌·우 구분 없음 |
| `source` | "pleos" / "mock" | | |

**`null`과 `UNKNOWN`은 "모름"이다. 안전하다는 뜻으로 쓰지 않는다.** 예: 속도가 `null`이면 정책 엔진은 말하지 않는 쪽으로 판단한다.

B에 보낼 때는 필드 이름을 그대로 쓴다. 예:

```json
{ "passengerSeated": false, "passengerDoorOpen": false, "speedKmh": 62.0, "gear": "DRIVE", "turnSignalOn": false, "source": "pleos" }
```

## 이벤트 `VehicleEventType`

이벤트마다 발생 직후의 전체 상태(`state`)와 시각(`atMillis`, `elapsedRealtime`)이 같이 온다.

| 이벤트 | 조건 |
|---|---|
| `PASSENGER_BOARDED` | 조수석 점유가 true가 됨 (앱 시작 때 이미 앉아 있어도 한 번 발생) |
| `PASSENGER_LEFT` | 조수석 점유가 true → false. 신호가 끊겨 `null`이 된 것은 하차로 보지 않음 |
| `PASSENGER_DOOR_CYCLED` | 조수석 문 열림 → 닫힘. 좌석 점유를 못 쓰는 차에서 탑승을 추정할 때 사용 |
| `DRIVING_STARTED` | P단이 아니고 속도 5km/h 이상 |
| `STOPPED` | 주행 중 속도가 1km/h 미만으로 떨어짐 |
| `PARKED` | P단으로 바뀜 |
| `QUIET_REQUIRED` | 방향지시등 켜짐 → 대기 중인 발화 취소 |
| `QUIET_CLEARED` | 방향지시등 꺼짐 |

기획서의 `SAFE_WINDOW_OPENED`, `GUIDANCE_IMMINENT`, `WARNING_ACTIVE`, `HARD_BRAKE`, `REGION_CHANGED`는 아직 만들지 않았다(D4~D7 범위).

## 에뮬레이터에서 확인하기 (2026-11-04, Pleos 이미지 2.1.0)

```sh
adb install -r -g app/build/outputs/apk/debug/app-debug.apk
adb shell pm grant --user current kr.seatmate.app android.car.permission.CAR_SPEED
adb forward tcp:8088 tcp:8088
bash scripts/vc-scenario.sh          # Virtual Console API로 카풀 한 번을 재생
adb logcat -s SeatmateVehicle        # EVENT ... 줄 확인
```

결과: 탑승 → 출발 → 방향지시등 → 정차 → P단 → 하차 순서로 9개 이벤트가 모두 실제 Pleos·AAOS 신호로 발생했다. 화면에서 Mock 스위치를 켜면 버튼으로 같은 상태를 만들 수 있다.

![에뮬레이터 결과](img/vehicle-events-emulator.png)

## 알아 둘 점

- **SDK 좌석 점유 값이 반대로 나온다.** Vehicle SDK 2.3.2는 원시값이 1일 때 `true`를 돌려주는데, AAOS `SEAT_OCCUPANCY`는 1 = 비어 있음, 2 = 앉아 있음이다. Virtual Console에서 "Occupied"를 넣으면 SDK는 `false`를 준다. `PleosVehicleSource.SEAT_OCCUPANCY_INVERTED = true`로 뒤집어 쓰고 있다. 실차나 고쳐진 SDK에서는 `false`로 바꾼다.
- 좌석·도어·방향지시등은 `check...Capabilities`로 지원 여부를 먼저 확인한 뒤 등록한다. 에뮬레이터는 1·2열 좌석 점유, 모든 도어, 방향지시등(READ)을 지원한다.
- 필요한 권한: `pleos.car.permission.CAR_SEATS`, `CAR_DOORS`, `CAR_LIGHTS`, `CAR_DRIVE`(manifest 선언만으로 허용됨), `android.car.permission.CAR_SPEED`(실행 중 요청 또는 adb grant).
- 좌석·도어 신호에 흔들림 방지(debounce)는 없다. 실차에서 값이 튀면 유지 시간을 추가한다.
