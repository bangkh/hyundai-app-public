# 차량 데이터 API (A → B·C·D 계약)

**2026-11-05 개인화 라디오로 방향 전환.** A는 차량·내비 데이터를 `VehicleState` 하나로 모으고, 변화를 표준 이벤트로 바꾼다. B(AI 서버)는 상태를 JSON으로 받아 라디오 멘트를 만들고, D(정책)는 이벤트를 받아 언제 말할지 정한다. 이름이나 필드를 바꾸려면 A와 먼저 맞춘다.

옆자리 때 만든 필드·이벤트(좌석, 도어, 속도, 기어, 방향지시등, 경고등, 길 안내, 지역)는 이름 그대로 남겼다. 라디오도 "언제 조용히 해야 하는지"와 "누가 타고 있는지"가 필요하기 때문이다. 아래 **[라디오]** 표시가 이번에 추가한 것이다.

코드: `app/src/main/java/kr/seatmate/app/vehicle/`

| 파일 | 내용 |
|---|---|
| `VehicleEvents.kt` | `VehicleState`, `VehicleEventType`, `VehicleEventAdapter`(상태 변화 → 이벤트), `MockVehicleSource` |
| `Route.kt` | [라디오] 앞길 정보 `RouteAhead`, `Maneuver`, `Jam`, `Incident`, `Caution`, `Stop`, 갈 수도 있는 곳 `Place` |
| `PleosVehicleSource.kt` | 실제 차량. Pleos Vehicle SDK + AAOS + NaviHelper |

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

## 1. 갈 길 · 갈 수도 있는 길 (라디오 핵심)

| 라디오가 하고 싶은 말 | 쓰는 필드 | 출처 |
|---|---|---|
| "판교역까지 16분, 3.1km 남았어요" | `destination`, `remainingMin`, `remainingKm`, `tollWon` | NaviHelper `getDestinationInfo` |
| "80m 앞 좌회전, 이어서 판교IC 방면" | `route.maneuvers` (가까운 순, `distanceM` = 차에서 그 지점까지) | `getTBTInfo` |
| "대왕판교로 금토동삼거리 부근 정체, 평균 8km/h" | `route.jams` (`level`, `roadName`, `fromName`, `toName`, `startM`, `lengthM`, `avgKmh`), `route.delayMin` | `getRouteStateInfo` → `TrafficStatus` |
| "앞쪽 2차로 사고 / 공사 중" | `route.incidents` (`ACCIDENT`, `REPAIRING`, `ROAD_DAMAGE`, `EVENT`, `DISASTER`) | 〃 |
| "곧 어린이 보호구역 / 안개 구간" | `route.cautions` (`SCHOOL_ZONE`, `FOG_AREA`, `SPEED_BUMP` 등 23종) | `onCautionPointInfo` |
| "경유지 카페까지 5분" | `route.waypoints` | `getWaypointInfo` |
| **갈 수도 있는 길:** "2km 앞 만남의광장휴게소, 쉬어 가실래요?" | `route.maneuvers` 중 `branch = true` (IC 출구 `EXIT_IC_*`, 휴게소 `RESTAREA`, 서비스 구역 `ENTER_SERVICEAREA`) | `getTBTInfo` |
| **갈 수도 있는 곳:** "지금 집으로 가면 25분이에요" | `places` (집·회사·즐겨찾기 + 최근 목적지, 최대 8곳, 곳마다 `distanceM`·`etaMin`) | `getBookmarkInfo`, `getRecentDestinationInfo` + `requestTrip` |
| 지역 이야기 | `region`, `latitude`, `longitude` | `getCurrentLocationInfo` |
| 과속 단속·제한속도 | `speedLimitKmh` | `onCurrentRoadSpeedLimit` |

경로가 없으면 `route`는 `null`이고 `destination`·`remainingMin` 등도 `null`이다. 목적지 안내·TBT·현재 위치는 1초, 교통·경유지는 10초, 저장 장소는 5분마다 다시 묻는다.

**다른 경로(갈 수도 있는 다른 길) 미리보기는 SDK에 없다.** `changeRouteOption`(추천·최단·고속도로·무료 등)은 실제 안내 경로를 바꿔 버린다. 그래서 "갈 수도 있는 길"은 앞길의 분기점(출구·휴게소)과 저장 장소까지의 예상 시간으로 만든다.

## 2. 차량 주행 데이터 `VehicleState`

| 필드 | 타입 | 출처 | 라디오에서 |
|---|---|---|---|
| `passengerSeated` | Boolean? | Pleos `Seat`, 조수석(ROW_1_RIGHT) | 동승자 맞춤 멘트 |
| [라디오] `occupants` | Int? | Pleos `Seat`, 지원하는 모든 좌석(운전석 포함) | 혼자/여럿 분위기 |
| `passengerDoorOpen` | Boolean? | Pleos `Door`, 조수석 문 | |
| `speedKmh` | Double? | AAOS `PERF_VEHICLE_SPEED` | 후진도 양수 |
| `gear` | PARK / REVERSE / NEUTRAL / DRIVE / UNKNOWN | AAOS `GEAR_SELECTION` | |
| `turnSignalOn` | Boolean? | Pleos `TurnSignal` | 말 끊기 |
| `warningActive` | Boolean? | Pleos `Safety` 경고등 | 즉시 침묵 |
| `nextTurnMeters` | Double? | TBT 첫 항목 | 회전 직전 침묵 |
| `remainingMin`, `destination`, `region` | | NaviHelper | |
| [라디오] `remainingKm`, `tollWon`, `latitude`, `longitude`, `speedLimitKmh`, `route`, `places` | | NaviHelper | 1번 표 |
| [라디오] `fuelPercent` | Int? | Pleos `Fuel` | 주유 안내 |
| [라디오] `batteryPercent` | Int? | Pleos `EvBattery` SoC | 충전 안내 |
| [라디오] `rangeKm` | Double? | Pleos `Odometer` 주행 가능 거리 | 충전·주유 안내 |
| [라디오] `tripMin`, `tripKm` | Int?, Double? | Pleos `Odometer` 이번 주행 시간·거리 | 휴식 권유, 운행 요약 |
| [라디오] `wiperOn` | Boolean? | Pleos `Wiper` 앞유리 | 비 오는 날 선곡 |
| [라디오] `cabinTempC` | Float? | Pleos `HVAC` 운전석 실내 온도 | |
| [라디오] `outsideTempC` | Float? | AAOS `ENV_OUTSIDE_TEMPERATURE` | 날씨 이야기 |
| [라디오] `drivingMode` | NORMAL / ECO / SPORT | Pleos `DrivingMode` | 선곡 템포 |
| `source` | "pleos" / "mock" | | |

**`null`과 `UNKNOWN`은 "모름"이다. 안전하다는 뜻으로 쓰지 않는다.** 예: 속도가 `null`이면 정책 엔진은 말하지 않는 쪽으로 판단한다.

B에 보낼 때는 필드 이름을 그대로 쓴다. 에뮬레이터에서 실제로 받은 값(줄임):

```json
{
  "passengerSeated": true, "occupants": 2, "speedKmh": 0.0, "gear": "PARK",
  "turnSignalOn": false, "warningActive": false,
  "destination": "판교역", "remainingMin": 16, "remainingKm": 3.1, "tollWon": 0, "nextTurnMeters": 80.0,
  "region": "수정구 시흥동", "latitude": 37.4127, "longitude": 127.0947, "speedLimitKmh": null,
  "route": {
    "maneuvers": [
      {"kind": "LEFT", "description": "기업지원허브 방면", "distanceM": 80.0, "branch": false},
      {"kind": "RIGHT", "description": "판교IC 방면", "distanceM": 460.0, "branch": false}
    ],
    "jams": [{"level": "HEAVY", "roadName": "대왕판교로", "fromName": "", "toName": "판교테크노중앙사거리",
              "startM": 1100.0, "lengthM": 500.0, "avgKmh": 8.7}],
    "incidents": [], "cautions": [], "waypoints": [], "delayMin": 7
  },
  "places": [{"name": "판교역", "kind": "RECENT", "latitude": 37.3947, "longitude": 127.1112, "distanceM": 3211, "etaMin": 16}],
  "fuelPercent": null, "batteryPercent": 12, "rangeKm": 40.0, "tripMin": null, "tripKm": null,
  "wiperOn": true, "cabinTempC": 19.1, "outsideTempC": 25.0, "drivingMode": null,
  "source": "pleos"
}
```

## 3. 이벤트 `VehicleEventType`

이벤트마다 발생 직후의 전체 상태(`state`)와 시각(`atMillis`, `elapsedRealtime`)이 같이 온다.

**라디오용 (새로 추가)**

| 이벤트 | 조건 | 라디오 쓰임 예 |
|---|---|---|
| `ROUTE_STARTED` | 목적지가 생김 | 오프닝, 남은 시간에 맞춰 방송 길이 정하기 |
| `ROUTE_ENDED` | 목적지가 없어짐(도착·취소) | 클로징 |
| `ARRIVING_SOON` | 남은 시간이 5분 이하로 들어옴 | 마무리 멘트 |
| `TRAFFIC_AHEAD` | 정체(SLOW·HEAVY) 구간이나 사고·공사가 새로 생김. 같은 구간은 거리만 바뀌어도 다시 안 냄 | 교통 소식 |
| `BRANCH_AHEAD` | 출구·휴게소가 3km 안으로 들어옴 | "쉬어 가실래요?" |
| `LOW_ENERGY` | 연료·배터리 15% 이하 또는 주행 가능 거리 50km 이하가 됨 | 주유·충전 안내 |
| `LONG_DRIVE` | 이번 주행 시간이 120분을 넘음 | 휴식 권유 |
| `RAIN_STARTED` / `RAIN_STOPPED` | 앞유리 와이퍼 켜짐 / 꺼짐 | 날씨 멘트, 선곡 |

**침묵·탑승 (옆자리 때부터 있던 것)**

| 이벤트 | 조건 |
|---|---|
| `PASSENGER_BOARDED` / `PASSENGER_LEFT` | 조수석 점유 true가 됨 / true → false (`null`은 하차로 안 봄) |
| `PASSENGER_DOOR_CYCLED` | 조수석 문 열림 → 닫힘 |
| `DRIVING_STARTED` / `STOPPED` / `PARKED` | P단 아니고 5km/h 이상 / 1km/h 미만 / P단 |
| `HARD_BRAKE` | 1초에 12km/h 넘게 감속 (약 0.35g) |
| `QUIET_REQUIRED` / `QUIET_CLEARED` | 방향지시등 켜짐 / 꺼짐 |
| `WARNING_ACTIVE` / `WARNING_CLEARED` | 고장·위험 경고등 켜짐 / 모두 꺼짐 |
| `GUIDANCE_IMMINENT` / `GUIDANCE_CLEARED` | 다음 안내 지점이 300m 안 / 밖 |
| `REGION_CHANGED` | 현재 지역(`region`)이 바뀜 |

임계값은 `VehicleEventAdapter`의 상수다(`ARRIVING_MIN`, `BRANCH_METERS`, `LOW_ENERGY_PERCENT`, `LOW_RANGE_KM`, `LONG_DRIVE_MIN` 등). `TRAFFIC_AHEAD`는 교통 정보가 갱신될 때 새 구간이 생기면 또 나온다(에뮬레이터에서 10초 사이에 두 번). 너무 잦으면 D가 간격을 둔다.

## 4. 에뮬레이터에서 확인한 것 (2026-11-05, Pleos 이미지 2.1.0)

```sh
adb install -r -g app/build/outputs/apk/debug/app-debug.apk
adb shell pm grant --user current kr.seatmate.app android.car.permission.CAR_SPEED
adb forward tcp:8088 tcp:8088
bash scripts/vc-scenario.sh          # 탑승·주행·침묵 이벤트
adb logcat -s SeatmateVehicle
```

화면의 **판교역 안내** 버튼을 누르면 앱이 `requestRoute`로 경로를 잡는다(내비 앱을 한 번 화면에 띄워야 계산된다).

| 항목 | 결과 |
|---|---|
| 목적지·남은 시간·거리·통행료 | ○ 판교역, 16분, 3.1km, 0원 |
| TBT | ○ 7개. **SDK의 거리는 구간 거리다**(80, 380, 730, 1200, 530m…). 앞 구간부터 더해서 `distanceM`을 "차에서 그 지점까지"로 만든다 |
| 정체 구간 | ○ 12~13개(대왕판교로 등, 평균 속도 포함), `delayMin` 7분 |
| 사고·공사, 주의 구간, 경유지, 제한속도 | 이 경로에서는 비어 있음. 형식만 확인 못 함 |
| 저장·최근 장소 + 예상 시간 | ○ 판교역 3211m, 16분(`TripInfo.eta`는 초). 비어 있는 HOME 즐겨찾기는 이름 없이 0,0으로 와서 걸러낸다 |
| 좌석(모든 좌석) | ○ 1열 좌·우, 2열 좌·중·우. 운전석+조수석 착석 → `occupants = 2` |
| 배터리 SoC | ○ 콘솔 12% → 12, `LOW_ENERGY` 발생 |
| 주행 가능 거리 | ○ **단위가 m다.** 콘솔 40000m → SDK 40000 → `rangeKm = 40.0` (`RANGE_TO_KM = 0.001`) |
| 와이퍼 | ○ 콘솔 앞 와이퍼 Low → `wiperOn = true`, `RAIN_STARTED` |
| 실내·외기 온도 | ○ 19.1℃ / 25.0℃ |
| 연료량 | ✕ 에뮬레이터가 전기차라 `ERROR_NOT_SUPPORTED_PROPERTY` |
| 이번 주행 시간·거리, 주행 모드 | ✕ `ERROR_NOT_SUPPORTED_PROPERTY` (콘솔에 주행 시간 값은 있지만 SDK가 지원 안 함). 실차 확인 필요. 시간 단위는 초로 가정(`TRIP_TIME_PER_MIN = 60`) |

Virtual Console로 바꾼 값: `ev-battery?field=soc&value=12`, `odometer?remaining_range_m=40000`, `seat?kind=occupied&area=driver&value=true`, `body?front_wiper=Low`.

![에뮬레이터 결과](img/radio-vehicle-emulator.png)

화면에서 Mock 스위치를 켜면 버튼으로 모든 이벤트를 만들 수 있다(경로 시작, 정체 발생, 휴게소 2km, 도착 5분 전, 연료 10%, 2시간 운전, 와이퍼 등).

## 알아 둘 점

- **SDK 좌석 점유 값이 반대로 나온다.** Vehicle SDK 2.3.2는 원시값이 1일 때 `true`를 주는데 AAOS `SEAT_OCCUPANCY`는 1 = 비어 있음이다. `SEAT_OCCUPANCY_INVERTED = true`로 뒤집어 쓴다. 실차에서 다시 확인한다.
- 지원 여부는 `check...Capabilities`로 먼저 확인하고 등록한다. 지원 안 하는 값은 `null`로 남고 나머지는 그대로 동작한다.
- 필요한 권한: `pleos.car.permission.CAR_SEATS`, `CAR_DOORS`, `CAR_LIGHTS`, `CAR_DRIVE`(주행 거리·시간·모드), `CAR_SAFETY`, `PRIVATE_CAR_SAFETY`(경고등), `CAR_ENERGY`(연료·배터리), `CAR_WINDOWS`(와이퍼), `CAR_CLIMATE`(실내 온도), `NAVI_ROUTE`(내비 조회·`requestTrip`), `NAVI_ROUTE_SEARCH`(데모 버튼의 `requestRoute`), `android.car.permission.CAR_SPEED`(adb grant), `CAR_EXTERIOR_ENVIRONMENT`(외기 온도).
- `PRIVATE_CAR_SAFETY`는 App Market 심사에서 허용되지 않을 수 있다. 그러면 `warningActive`만 `null`이 된다.
- `requestTrip` 응답(`TripInfo`)에는 어느 장소에 대한 답인지 표시가 없다. 그래서 한 번에 한 곳씩 묻는다. 답이 안 오면 5분 뒤 다음 갱신 때까지 예상 시간이 멈춘다.
- 정체 구간 `startM`이 경로 시작 기준인지 현재 위치 기준인지는 차가 서 있는 상태에서만 봐서 아직 모른다. 주행하면서 확인한다.
- 와이퍼 `OTHER`(간헐·자동으로 추정)는 꺼짐으로 본다. 실차에서 확인한다.
