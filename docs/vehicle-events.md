# 차량 이벤트 (A → D·B 계약 초안)

A가 만드는 표준 이벤트와 차량 상태 형식이다. D(정책 엔진)는 이벤트를 받고, B(서버)에는 같은 상태를 JSON으로 보낸다. 이름이나 필드를 바꾸려면 A와 먼저 맞춘다.

코드: `app/src/main/java/kr/seatmate/app/vehicle/`

| 파일 | 내용 |
|---|---|
| `VehicleEvents.kt` | `VehicleState`, `VehicleEventType`, `VehicleEventAdapter`(상태 변화 → 이벤트), `MockVehicleSource` |
| `PleosVehicleSource.kt` | 실제 차량. Pleos Vehicle SDK(좌석·도어·방향지시등·경고등) + AAOS(속도·기어) + NaviHelper(다음 안내·남은 시간·목적지·지역) |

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
| `warningActive` | Boolean? | Pleos `Safety` 경고등(telltale) | 고장·위험 경고등(마스터 경고, ABS, ESC, 에어백, MDPS, TPMS, 엔진 오일·온도, EV 시스템 등)이 켜지거나 깜빡임. LKA·크루즈·전조등 같은 기능 표시등은 제외 |
| `nextTurnMeters` | Double? | NaviHelper TBT 첫 항목 | 다음 길 안내 지점까지 거리(m). 경로가 없으면 `null` |
| `remainingMin` | Int? | NaviHelper 목적지 정보 | 목적지까지 남은 시간(분, 올림) |
| `destination` | String? | NaviHelper 목적지 정보 | 목적지 이름 |
| `region` | String? | NaviHelper 현재 위치 주소 | 번지를 뺀 앞 3단계. 예: "수정구 시흥동" |
| `source` | "pleos" / "mock" | | |

**`null`과 `UNKNOWN`은 "모름"이다. 안전하다는 뜻으로 쓰지 않는다.** 예: 속도가 `null`이면 정책 엔진은 말하지 않는 쪽으로 판단한다.

B에 보낼 때는 필드 이름을 그대로 쓴다. 예:

```json
{
  "passengerSeated": false, "passengerDoorOpen": false, "speedKmh": 62.0, "gear": "DRIVE",
  "turnSignalOn": false, "warningActive": false,
  "nextTurnMeters": 1250.0, "remainingMin": 15, "destination": "판교역", "region": "수정구 시흥동",
  "source": "pleos"
}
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
| `HARD_BRAKE` | 1초에 12km/h 넘게 감속 (약 0.35g). 직전 속도 변화와 2초 넘게 떨어진 값은 비교하지 않음 |
| `WARNING_ACTIVE` | 경고등이 켜짐 → 즉시 침묵, 대기 발화 취소 |
| `WARNING_CLEARED` | 경고등이 모두 꺼짐 |
| `GUIDANCE_IMMINENT` | 다음 길 안내 지점이 300m 안으로 들어옴 → 침묵 |
| `GUIDANCE_CLEARED` | 안내 지점을 지나 다음 지점이 300m 밖이거나 경로가 끝남 |
| `REGION_CHANGED` | 현재 지역(`region`)이 바뀜 → 지역 소재 갱신 |

`SAFE_WINDOW_OPENED`(지금 말해도 되는 구간)는 이 이벤트들과 상태를 보고 D의 정책 엔진이 판단한다. A는 만들지 않는다.

임계값(`START_KMH`, `STOP_KMH`, `HARD_BRAKE_KMH_PER_S`, `GUIDANCE_METERS`)은 `VehicleEventAdapter`의 상수다. 실차에서 맞춘다.

## 에뮬레이터에서 확인하기 (2026-11-04, Pleos 이미지 2.1.0)

```sh
adb install -r -g app/build/outputs/apk/debug/app-debug.apk
adb shell pm grant --user current kr.seatmate.app android.car.permission.CAR_SPEED
adb forward tcp:8088 tcp:8088
bash scripts/vc-scenario.sh          # Virtual Console API로 카풀 한 번을 재생
adb logcat -s SeatmateVehicle        # EVENT ... 줄 확인
```

결과: 탑승 → 출발 → 방향지시등 → 경고등 → 급제동 → 서서히 정차 → P단 → 하차 순서로 모든 이벤트가 실제 Pleos·AAOS 신호로 발생했다. 서서히 감속할 때(초당 5km/h)는 `HARD_BRAKE`가 나오지 않았다.

길 안내는 콘솔에서 바꿀 수 없어서 내비에 경로(판교역)를 잡아 확인했다. 앱이 `nextTurnMeters=80, remainingMin=15, destination=판교역`을 받아 `GUIDANCE_IMMINENT`를 냈고, `REGION_CHANGED`(수정구 시흥동)도 실제 내비 주소로 발생했다. 앱에서 요청한 경로는 내비 앱을 한 번 화면에 띄운 뒤에야 계산됐다.

화면에서 Mock 스위치를 켜면 버튼으로 모든 이벤트를 만들 수 있다(급제동, 회전 200m 앞, 경고등 등).

![에뮬레이터 결과](img/vehicle-events-emulator.png)
![Mock 모드](img/vehicle-events-mock.png)

## 알아 둘 점

- **SDK 좌석 점유 값이 반대로 나온다.** Vehicle SDK 2.3.2는 원시값이 1일 때 `true`를 돌려주는데, AAOS `SEAT_OCCUPANCY`는 1 = 비어 있음, 2 = 앉아 있음이다. Virtual Console에서 "Occupied"를 넣으면 SDK는 `false`를 준다. `PleosVehicleSource.SEAT_OCCUPANCY_INVERTED = true`로 뒤집어 쓰고 있다. 실차나 고쳐진 SDK에서는 `false`로 바꾼다.
- 좌석·도어·방향지시등은 `check...Capabilities`로 지원 여부를 먼저 확인한 뒤 등록한다. 에뮬레이터는 1·2열 좌석 점유, 모든 도어, 방향지시등(READ)을 지원한다.
- 필요한 권한: `pleos.car.permission.CAR_SEATS`, `CAR_DOORS`, `CAR_LIGHTS`, `CAR_DRIVE`, `CAR_SAFETY`, `PRIVATE_CAR_SAFETY`, `NAVI_ROUTE`(manifest 선언만으로 허용됨), `android.car.permission.CAR_SPEED`(실행 중 요청 또는 adb grant).
- **경고등은 `PRIVATE_CAR_SAFETY`가 있어야 읽힌다.** `CAR_SAFETY`만으로는 "need Permission"으로 실패했다. 이름이 PRIVATE이라 App Market 심사에서 허용되지 않을 수 있다. 허용되지 않으면 `warningActive`는 `null`로 남고 다른 이벤트는 그대로 동작한다.
- 좌석·도어 신호에 흔들림 방지(debounce)는 없다. 실차에서 값이 튀면 유지 시간을 추가한다.
