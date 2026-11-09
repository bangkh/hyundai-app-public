# 끼어들기 규칙: 언제 말하고 언제 멈추나

> 차량 신호가 들어왔을 때 라디오가 말할지, 기다릴지, 끊을지 정한다. 무엇을 말할지는 [큐시트](cue-sheet.md)가 정한다.

작성일 2026-11-08 · 담당 D(이벤트 정책 엔진) · 초안 · SDK 기준 Vehicle 2.3.2, NaviHelper 3.0.5, TTS 3.3.1

## 1. 원칙

1. **판단은 차량 안 코드가 한다.** LLM과 서버는 이 규칙을 건너뛸 수 없다.
2. **모르면 말하지 않는다.** 신호를 확인할 수 없으면 안전하다고 가정하지 않는다.
3. **세 번 확인한다.** 아이템을 고를 때, TTS 직전, 말하는 동안.
4. **안전이 편성보다 우선이다.** 필수 아이템도 막을 수 있다.
5. **사용자 명령은 안전 규칙 다음으로 강하다.** "그만"은 곧바로 따른다.

숫자는 모두 에뮬레이터와 시연으로 맞출 **초기값**이다.

## 2. 판단 결과

| 결과 | 뜻 | TTS |
|---|---|---|
| `ALLOW` | 내보낸다 | 재생 |
| `HOLD` | 조건이 풀릴 때까지 기다린다 | 시작 안 함, 재생 중이면 `stop()` 후 재개 대기 |
| `DROP` | 이 아이템을 버린다 | 재생 중이면 `stop()`, 재개 안 함 |
| `OFF_AIR` | 이번 운행의 자동 방송을 끝낸다 | `stop()` |

재생 중 끊을 때는 끝까지 읽지 않고 바로 `stop()`한다. 원고를 20초 이하 조각으로 나눠 두었으므로 조각 처음부터 재개한다.

## 3. 입력 신호

**근거** 표시의 뜻은 다음과 같다.

- **SDK:** Pleos API 문서에서 API 이름을 확인했다.
- **AAOS:** Vehicle SDK에서 찾지 못해 Android Automotive API로 받는다.
- **파생:** 다른 신호로 계산한다.

### 주행 상태

| 표준 이벤트 | 출처 | 근거 |
|---|---|---|
| `SPEED_CHANGED` | AAOS `PERF_VEHICLE_SPEED` | AAOS |
| `DRIVING_STARTED`, `STOPPED`, `PARKED`, `REVERSING` | AAOS `GEAR_SELECTION` + 속도 | AAOS |
| `QUIET_REQUIRED` | `TurnSignal.registerTurnSignalState` | SDK |
| `STEERING_ACTIVE` | `SteeringWheel.registerSteeringWheelAngle` | SDK |
| `HARD_BRAKE` | 속도 감소율 | 파생 |
| `BRAKE_PRESSED` | `Brake.registerBrakePedalStatus` | SDK |
| `WIPER_ON` | `Wiper.registerWiperState`(`ON`) | SDK |
| `TRIP_TIME_UPDATED` | `Odometer.registerTripCurrentDrivingTime` | SDK |

### 경로 (NaviHelper `NaviHelperEventListener`)

| 표준 이벤트 | 출처 | 근거 |
|---|---|---|
| `GUIDANCE_IMMINENT` | `onTBTInfo`의 `type`, `distance` | SDK |
| `CAUTION_AHEAD` | `onCautionPointInfo`의 `type`, `remainDistance` | SDK |
| `CAMERA_AHEAD`, `OVER_SPEED` | `onCameraAlert`의 `remainDistance`, `isOverSpeed` | SDK |
| `ROUTE_CHANGING` | `onRouteStarted` ~ `onRoutingCompleted`, `onReRouteEnded` | SDK |
| `ROUTE_CONTEXT` | `onNavigationStatus`(`ROUTE_DRIVE`, `FREE_DRIVE`, `INACTIVE`, `INITIALIZING`), `onDestinationInfo`의 `remainTime`, `remainDistance` | SDK |
| `ARRIVED` | `onDestinationArrived`, `onWayPointArrived` | SDK |
| `NAVI_ERROR` | `onError` | SDK |

### 차량 경고와 탑승

| 표준 이벤트 | 출처 | 근거 |
|---|---|---|
| `WARNING_ACTIVE` | `Safety.registerTelltales`의 경고등 | SDK |
| `AIRBAG_DEPLOYED` | `Safety.registerSeatAirbagDeployed` | SDK |
| `SEATBELT_WARNING` | `Safety.registerSeatBeltNotBuckledWarning` | SDK |
| `DRIVER_ATTENTION` | 경고등 `DRIVER_ATTENTION` | SDK |
| `PASSENGER_BOARDED`, `PASSENGER_LEFT` | `Seat.registerSeatOccupancy` | SDK |
| `DOOR_OPENED` | `Door.registerDoorPosition` | SDK |

### 음성과 위치

| 표준 이벤트 | 출처 | 근거 |
|---|---|---|
| `TTS_STARTED`, `TTS_DONE`, `TTS_STOPPED`, `TTS_ERROR` | TTS `onStart`, `onDone`, `onStop`, `onError` | SDK |
| `USER_SPOKE` | STT `onUpdated(stt, completed)`, `onUpdatedEpdData` | SDK |
| `REGION_CHANGED` | `FusedLocation.registerFusedLocationCallback` | SDK |
| `AUDIO_FOCUS_LOST` | Android `AudioManager` | Android |

### 신호에서 알 수 없는 것

- **내비가 지금 음성 안내 중인지.** 찾아본 이벤트에 없다. `onTBTInfo` 거리로 미리 비켜 준다.
- **통화·Gleo 사용 여부.** Pleos SDK에서 찾지 못했다. 오디오 포커스 상실로 대신 판단하며, 실제 동작 확인이 필요하다.
- **급제동 여부.** 브레이크 신호는 페달 상태로 보여 강도를 알 수 없다. 속도 감소율로 계산한다.
- **대화 중인지.** STT는 `request()`를 부른 뒤에만 마이크를 쓴다. 상시 청취는 하지 않는다.

## 4. 주행 상태별 허용 표

코너의 부하 등급(L1~L3)은 [큐시트 §3](cue-sheet.md#3-콘텐츠-목록)을 따른다. §5의 차단 규칙이 먼저 적용되고, 차단되지 않았을 때 이 표를 본다.

| 주행 상태 | 판정 기준 | L1 | L2 | L3 |
|---|---|---|---|---|
| 주차 | P단, 속도 0 | 허용 | 허용 | 허용 |
| 일시 정차 | D단, 속도 0 | 허용 | `HOLD` | `HOLD` |
| 저속·혼잡 | 1~20km/h | 허용 | `HOLD` | `HOLD` |
| 일반 주행 | 21~90km/h, 30초 이상 유지 | 허용 | 허용 | 허용 |
| 고속 주행 | 91km/h 이상 | 허용 | 허용 | `HOLD` |
| 비·눈 추정 | 와이퍼 `ON` | 허용 | 허용 | `HOLD` |
| 출발 직후 | 주행 시작 후 60초 이내 | `HOLD` | `HOLD` | `HOLD` |

- 여러 상태에 해당하면 더 엄격한 쪽을 따른다.
- 와이퍼 상태 값은 `OFF`, `ON`, `OTHER`, `SERVICE`뿐이라 비의 세기는 알 수 없다.
- L3은 답을 강요하지 않는다. 대답이 없으면 8초 뒤 넘어가고, 다시 묻지 않는다.

**프로토타입과 다른 점:** `frontend/core.py`는 내비 안내 중을 통째로 막는다. 라디오는 경로 주행이 기본이라 그대로 두면 방송할 틈이 없다. 안내 **임박** 구간만 막는 것으로 바꾼다.

## 5. 차단 규칙

위에서부터 검사해 **처음 맞는 규칙**을 적용한다.

### P0 긴급: 즉시 끊는다

| ID | 입력 | 결과 | 풀리는 조건 |
|---|---|---|---|
| R01 | `AIRBAG_DEPLOYED` | `OFF_AIR` | 이번 운행은 재개 없음 |
| R02 | 경고등 `EMERGENCY_CALL` | `OFF_AIR` | 이번 운행은 재개 없음 |
| R03 | `HARD_BRAKE`: 초당 15km/h 이상 감속 | `DROP` | 30초 후 |
| R04 | 경고등 `MASTER_WARNING`, `ENGINE`, `ENGINE_OIL_PRESSURE`, `ENGINE_TEMPERATURE`, `EV_SYSTEM`, `MDPS`, `ABS`, `ESC` | `DROP` | 경고등 꺼짐 + 30초 |
| R05 | 속도 > 0에서 `DOOR_OPENED` | `DROP` | 문 닫힘 + 30초 |
| R06 | 후진 기어 | `HOLD` | 후진 해제 + 10초 |
| R07 | `AUDIO_FOCUS_LOST` | `HOLD` | 포커스 복귀 + 3초 |

### P1 사용자 명령

| ID | 입력 | 결과 |
|---|---|---|
| R10 | "그만", "조용히", 끄기 버튼 | `OFF_AIR`, "계속"으로만 복귀 |
| R11 | "다음", "건너뛰기" | 현재 아이템 `DROP` 후 쉼 |
| R12 | "계속" | `OFF_AIR` 해제. 안전 규칙은 그대로 적용 |

사용자 응답은 앱이 묻거나 사용자가 버튼을 누른 뒤에만 듣는다. 질문에 답하는 도중 P0, P2 규칙에 걸리면 듣기도 함께 멈춘다.

### P2 조작 구간: 끊고 기다린다

| ID | 입력 | 결과 | 풀리는 조건 |
|---|---|---|---|
| R20 | `QUIET_REQUIRED`: 방향지시등 켜짐 | `HOLD` | 꺼짐 + 5초 |
| R21 | `GUIDANCE_IMMINENT`: 회전형 `type`이 시내 300m, 고속 1km 이내 | `HOLD` | 지점 통과 + 5초 |
| R22 | `STEERING_ACTIVE`: 조향각 30도 이상 + 속도 > 5km/h | `HOLD` | 30도 미만 + 5초 |
| R23 | `CAUTION_AHEAD`: §5.1의 주의 유형이 300m 이내 | `HOLD` | 지점 통과 |
| R24 | `CAMERA_AHEAD`: 300m 이내 | `HOLD` | 지점 통과 |
| R25 | `OVER_SPEED` | `HOLD` | 해제 |
| R26 | `ROUTE_CHANGING`: 경로 재탐색 중 | `HOLD` | 탐색 완료 + 5초 |
| R27 | `SEATBELT_WARNING` | `HOLD` | 해제 |

#### 5.1 내비 유형 분류

| 구분 | `onTBTInfo` 또는 `onCautionPointInfo`의 `type` |
|---|---|
| 차단하는 회전 | `TURN_LEFT`, `TURN_RIGHT`, `TURN_SHARP_*`, `TURN_UTURN`, `TURN_KEEP_*`, `TURN_ENTER_IC_*`, `TURN_EXIT_IC_*`, `TURN_ENTER_ROUNDABOUT_*`, `TURN_EXIT_ROUNDABOUT`, `TURN_ENTER_OVER_*`, `TURN_ENTER_UNDER_*`, `TURN_AVOID_OVER_*`, `TURN_AVOID_UNDER_*`, `TURN_DEVIDE_MERGE`, `TURN_TOLL`, `TURN_ARRIVE` |
| 차단 안 함 | `TURN_STRAIGHT`, `TURN_TUNNEL`, `TURN_ENTER_SERVICEAREA`, `TURN_RESTAREA`, `TURN_UNKNOWN`, `TURN_WAY` |
| 차단하는 주의 지점 | `SCHOOL_ZONE`, `ACCIDENT_PRONE_AREA`, `RAILROAD_CROSSING`, `WRONG_WAY_DRIVING_ALERT`, `SLIPPERY_ROAD_ALERT`, `FOG_AREA`, `DOWNHILL_CAUTION_AREA`, `NARROW_ROAD`, `SPEED_BUMP`, `FALLING_ROCK_AREA`, `WILDLIFE_CROSSING`, `ROAD_DAMAGE_ALERT`, `HIGHWAY_CONSTRUCTION` |
| 차단 안 함 | `NO_PARKING_ZONE`, `BUS_LANE_*`, `BLOCK_INTERSECTION_ENFORCEMENT`, `CUT_IN_VIOLATION_ENFORCEMENT`, `LANE_CHANGE_CAMERA_ALERT`, `TRAFFIC_LIGHT_VIOLATION_ENFORCEMENT`, `TRAFFIC_INFO_COLLECTION`, `SIGN_MALFUNCION` |

`TURN_UNKNOWN`, `TURN_WAY`는 문서에서 뜻을 확인하지 못했다. 안내 음성이 겹칠 수 있어 `distance`가 100m 이내면 막는다.

### P3 편성 조건

| ID | 입력 | 결과 |
|---|---|---|
| R30 | 유효 시간 초과 | `DROP` |
| R31 | 위치 관련 원고인데 `REGION_CHANGED` 발생 | `DROP` |
| R32 | 방송 밀도 초과, 아이템 사이 쉼 미달 | `HOLD` |
| R33 | §4 표에서 막힘 | `HOLD` |
| R34 | 위 어디에도 안 걸림 | `ALLOW` |

### 복귀

- `HOLD`가 풀리면 쉼을 거친 뒤 조각 처음부터 재개한다. 끊겼던 시간이 60초를 넘으면 연결 멘트를 넣는다.
- 3분 이상 막힌 사실 콘텐츠는 유효 시간 안이어도 다시 받아 온다.
- 차단이 연달아 들어오면 가장 늦게 풀리는 조건을 기다린다.

## 6. 졸음·휴식

대화나 게임으로 졸음을 해결한다고 전제하지 않는다. 휴식 안내가 우선이다.

| 입력 | 동작 |
|---|---|
| 경고등 `DRIVER_ATTENTION` 켜짐 | P2 조작 구간이 풀리는 즉시 휴식 안내 1회. L2, L3 중단. L1만 유지 |
| 사용자가 "졸려"라고 말함 | 같음 |
| `TRIP_TIME_UPDATED`로 연속 2시간 초과 | 다음 쉼에 휴식 안내 1회 |
| 휴게소 안내 `TURN_ENTER_SERVICEAREA`, `TURN_RESTAREA` 접근 | 졸음이나 휴식 조건일 때 들를지 물음 |

경유지 추가(`addWaypoint`)는 운전자가 확인한 뒤에만 실행한다. 휴식 안내는 §5의 P0, P2를 넘어서지 못한다.

## 7. 신호를 못 받을 때

`checkXXXCapabilities`와 `isSupported()`로 먼저 확인한다. 차종 이름으로 분기하지 않는다. SDK를 초기화했다고 지원이 보장되지는 않는다.

| 빠진 신호 | 동작 |
|---|---|
| 속도 또는 기어 | **자동 방송 안 함.** 사용자가 버튼으로 요청한 경우에도 L1만 |
| 방향지시등 | R20 없이 진행하되 L2, L3 금지 |
| 조향각 | R22 없이 진행 |
| 경고등 | L1만 |
| 내비 이벤트 없음, `FREE_DRIVE`, `INACTIVE` | 회전 예측 불가. R21 제외, L3 금지. 교통 코너 제외 |
| 착석 | 동승 여부 모름. 고민 상담, 개인 기억 제외 |
| TTS 오류 | 아이템 `DROP`, 화면 카드로만 표시. 재시도 1회 |
| STT 오류 | L3 코너 제외, 버튼만 사용 |
| 서버·네트워크 | 내장 콘텐츠만 편성 |

차량 통신은 IPC라 결과가 콜백으로 온다. 시작할 때 현재 값을 한 번 조회하고 이후 변경을 구독한다. 값을 아직 못 받았으면 "모름"으로 처리한다. 변경 이벤트 방식이므로 이벤트가 안 왔다고 신호가 끊겼다고 보지는 않는다. `onFailed`가 오면 해당 신호를 "모름"으로 바꾼다.

## 8. 판단 순서

```kotlin
fun decide(item: CueItem?, s: VehicleState): Decision {
    firstBlockingRule(s)?.let { return it.decision }   // P0, P1, P2
    if (item == null) return Hold(NO_ITEM)
    if (item.isExpired() || item.isStaleFor(s)) return Drop(item)
    if (density.exceeded() || gap.notElapsed()) return Hold(PACING)
    if (!allowedByLoad(item.load, s)) return Hold(LOAD)  // §4, §7
    return Allow(item)
}
```

- 정책 엔진은 입력이 같으면 항상 같은 결과를 내는 순수 함수로 만든다. 시간도 입력으로 받는다.
- 규칙 값은 코드 상수가 아닌 표 하나에 모아 튜닝하기 쉽게 한다.
- 모든 판단을 규칙 ID와 함께 로그로 남긴다. 시연과 디버깅에 쓴다.

## 9. 시나리오 테스트

하네스는 Mock Provider로 아래 입력을 순서대로 넣고 결과를 검사한다.

| # | 입력 순서 | 기대 결과 |
|---|---|---|
| 1 | P단 → D단 + 40km/h 유지 70초 | 오프닝 `ALLOW` |
| 2 | 헤드라인 재생 중 방향지시등 켜짐 | 즉시 `stop()`, `HOLD`(R20) |
| 3 | 2번 이후 방향지시등 꺼짐 + 5초 | 같은 조각부터 재개 |
| 4 | 응답 대기 중 `onTBTInfo` 좌회전 250m | 듣기 중단, `HOLD`(R21) |
| 5 | `TURN_STRAIGHT` 100m | 영향 없음 |
| 6 | 재생 중 초당 20km/h 감속 | `DROP`(R03), 30초간 시작 안 함 |
| 7 | `MASTER_WARNING` 켜짐 | `DROP`(R04), 꺼진 뒤 30초 후 재개 |
| 8 | 재생 중 후진 기어 | `HOLD`(R06) |
| 9 | "그만" → 도착까지 | `OFF_AIR`, 자동 방송 0회 |
| 10 | "그만" 후 "계속" + 방향지시등 켜짐 | 해제되지만 R20으로 `HOLD` |
| 11 | 속도 신호 없음 | 자동 방송 0회 |
| 12 | 일시 정차에서 퀴즈 차례 | `HOLD`(§4) |
| 13 | 고속 주행에서 퀴즈 차례 | `HOLD`(§4), 시보·교통 등 L1은 허용 |
| 14 | 대기 중 유효 시간 초과 | `DROP`(R30), 다음 아이템 |
| 15 | `DRIVER_ATTENTION` 켜짐 | L2, L3 중단, 조작 구간 후 휴식 안내 1회 |
| 16 | 서버 응답이 방향지시등 켜진 뒤 도착 | TTS 시작 안 함 |
| 17 | 내비 없이 `FREE_DRIVE`로 주행 | L1, L2만 허용 |
| 18 | `remainTime` 170초 | 코너 버리고 클로징 |

**합격 기준:** P0, P2 구간 발화 0회. 신호 변경 후 `stop()` 호출까지 지연 목표는 300ms 이하(초기값).

## 10. A·B·C와 합의할 것

| 항목 | 담당 | 왜 필요한가 |
|---|---|---|
| 경고등 값의 뜻 | A | 문서에서 켜짐이 경고·고장·기능 동작 중 무엇인지 못 찾았다. `FCA`, `LKA`, `LCA_*`, `LFA`는 평소에도 켜질 수 있어 **R04에서 뺐다** |
| 신호 타입과 단위 | A | 조향각, TBT 거리 등 API 상세가 웹 문서에서 읽히지 않았다. 이름만 확인했으니 Dokka나 SDK 코드로 확인 |
| 차종별 지원 | A | `Seat` 착석, `Telltales` 등 `checkXXXCapabilities` 결과 |
| Virtual Console 조작 범위 | A, D | 못 바꾸는 신호는 Mock으로 시연 |
| 속도·기어 권한 | A | `CAR_SPEED`는 adb 부여를 확인했다. 기어 권한과 등록용 승인 범위는 확인 필요 |
| 오디오 포커스 | C | 내비 안내·통화·Gleo와 TTS가 겹칠 때 실제 동작, TTS `Mode` 선택 |
| TTS 조각 재생 | C | 조각 사이 끊김, `stop()` 반응 시간 측정 |
| 큐 아이템 응답 형식 | B | `chunks`, `dataRefs`, 유효 시간 |

## 출처

- [Vehicle SDK](https://document.pleos.ai/docs/pleos-only/connect-sdk-pleos/Vehicle/intro) · [NaviHelper 이벤트](https://document.pleos.ai/docs/pleos-only/connect-sdk-pleos/NaviHelper/event-listeners) · [TTS 이벤트](https://document.pleos.ai/docs/pleos-only/connect-sdk-pleos/TextToSpeech/event-listeners) · [STT 이벤트](https://document.pleos.ai/docs/pleos-only/connect-sdk-pleos/SpeechToText/result-listeners) · [FusedLocation](https://document.pleos.ai/docs/pleos-only/connect-sdk-pleos/FusedLocation/intro) (2026-11-08 확인)
- API 이름, 내비 데이터 필드, 경고등과 내비 유형 값은 `document.pleos.ai/sitemap.xml`의 API 레퍼런스 경로에서 확인했다. 대소문자는 경로에서 복원한 것이라 코드 작성 때 다시 확인한다.
- [Pleos 개발 참고](pleos-notes.md): 속도 권한, UX 제한을 모르면 안전한 정차로 가정하지 않는다는 원칙
