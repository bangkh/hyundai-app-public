# 끼어들기 규칙: 재생할지, 멈출지, 버릴지

> 서버가 내려준 조각을 차량 상황에 따라 어떻게 재생할지 정한다. 무엇을 편성할지는 [큐시트](cue-sheet.md)와 B의 서버가 정한다.

작성일 2026-11-09 · 담당 D · 초안 · 입력: #6 `VehicleState`와 이벤트 · 조각: #5 `docs/radio-api.md`

## 1. 원칙

1. **판단은 차량 안 코드가 한다.** LLM과 서버는 이 규칙을 건너뛸 수 없다.
2. **모르면 말하지 않는다.** 속도·기어를 확인할 수 없으면 안전하다고 가정하지 않는다.
3. **음악은 이어 가고 말만 멈춘다.** 회전이나 차선 변경 때 곡은 계속 튼다. 멘트만 잠시 멈추고 배경음악은 유지해 방송이 끊긴 느낌을 줄인다.
4. **긴급 상황에는 전부 멈춘다.**
5. **사용자 명령은 안전 규칙 다음으로 강하다.**

> **합의 필요:** #5 `docs/radio-api.md`에는 "방송은 멈추지 않는다. 회전, 경고등, 길 안내 때도 계속 나간다"고 적혀 있다. 이 문서는 멘트를 멈추는 쪽을 제안한다. 안전과 "침묵 판단"을 차별점으로 내세우려면 필요하다고 본다. 내비 음성은 오디오 포커스로 줄어들 수 있지만, 조작 중 대화 음성 자체는 막지 못한다.

숫자 중 #6의 상수를 따른 것을 빼면 모두 시연으로 맞출 **초기값**이다.

## 2. 판단 결과

| 결과 | 멘트(`opening`, `story`, `talk`, `closing`) | 곡(`song`) |
|---|---|---|
| `PLAY` | 재생 | 재생 |
| `HOLD` | 멈추고 위치 보관. `bgm` 유지 | 계속 재생 |
| `SKIP` | 이 조각을 버리고 쉼 후 다음 조각 | 다음 조각 |
| `MUTE` | 멈춤 | 멈춤 |
| `OFF_AIR` | 방송 종료, `/end` 호출 | 멈춤 |

- `HOLD`가 풀리면 멈춘 위치에서 **2초 앞으로 돌아가** 잇는다. 합성 음성이 코너 하나를 통째로 담을 수 있어 처음부터 다시 틀면 길기 때문이다.
- `audioUrl`이 `null`이라 Pleos TTS로 읽는 중이면 위치를 알 수 없어 그 덩어리 처음부터 읽는다.
- 멈춘 시간이 60초를 넘으면 멘트를 처음부터 다시 틀지 않고 조각을 버린다.
- `MUTE`가 풀리면 곡은 이어 틀고, 멘트는 버린다.

## 3. 조각별 재생 기준

§4의 차단 규칙이 먼저 적용되고, 걸리지 않았을 때 이 표를 본다.

| 주행 상태 | 판정 기준 (`VehicleState`) | L0 곡 | L1 오프닝·클로징 | L2 사연·토크 |
|---|---|---|---|---|
| 주차 | P단 | `PLAY` | `PLAY` | `PLAY` |
| 일시 정차·저속 | 5km/h 미만, P단 아님 | `PLAY` | `PLAY` | `PLAY` |
| 일반 주행 | 5km/h 이상 | `PLAY` | `PLAY` | `PLAY` |
| 출발 직후 | `DRIVING_STARTED` 후 10초 | `PLAY` | `HOLD` | `HOLD` |

L3(대답이 필요한 코너)는 현재 API에 없다. 추가하게 되면 일반 주행 이상에서 답을 강요하지 않고, 조작 구간에는 묻지 않는다.

## 4. 차단 규칙

위에서부터 검사해 **처음 맞는 규칙**을 적용한다. **출처**의 "#6"은 A의 이벤트로 바로 쓸 수 있다는 뜻이고, "추가"는 A에 추가를 요청할 입력이다. 없어도 방송은 동작한다.

### P0 긴급: 전부 멈춘다

| ID | 입력 | 결과 | 풀리는 조건 | 출처 |
|---|---|---|---|---|
| R01 | 에어백 전개 | `OFF_AIR` | 재개 없음 | 추가 `Safety.registerSeatAirbagDeployed` |
| R02 | `HARD_BRAKE` (초당 12km/h 초과 감속) | `MUTE` | 10초 후 | #6 |
| R03 | `WARNING_ACTIVE` | `MUTE` | `WARNING_CLEARED` + 10초 | #6 |
| R04 | 후진 기어 | `MUTE` | 후진 해제 + 5초 | #6 `gear` |
| R05 | 주행 중 문 열림 | `MUTE` | 문 닫힘 + 10초 | 추가 `Door.registerDoorPosition` |

### P1 사용자 명령

| ID | 입력 | 결과 |
|---|---|---|
| R10 | 끄기 버튼 | `OFF_AIR`에 준해 재생 중단. 다시 켜기로만 복귀 |
| R11 | 건너뛰기 버튼 | 현재 조각 `SKIP` |

음성 명령은 STT 경로를 정한 뒤 추가한다. STT는 `request()` 후에만 마이크를 쓰므로 상시 청취는 하지 않는다.

### P2 조작 구간: 멘트만 멈춘다

| ID | 입력 | 결과 | 풀리는 조건 | 출처 |
|---|---|---|---|---|
| R20 | `QUIET_REQUIRED` (방향지시등) | `HOLD` | `QUIET_CLEARED` + 3초 | #6 |
| R21 | `GUIDANCE_IMMINENT` (안내 지점 300m) | `HOLD` | `GUIDANCE_CLEARED` + 3초 | #6 |
| R22 | `route.cautions`의 어린이 보호구역·안개 등이 300m 이내 | `HOLD` | 지점 통과 | #6 상태값 |
| R23 | 큰 조향각: 30도 이상 + 5km/h 초과 | `HOLD` | 30도 미만 + 3초 | 추가 `SteeringWheel` |
| R24 | 과속 경고 | `HOLD` | 해제 | 추가 `onCameraAlert` |
| R25 | 경로 재탐색 중 | `HOLD` | 완료 + 3초 | 추가 `onReRouteEnded` |

`R21`은 직진 안내에도 걸릴 수 있다. `Maneuver`에 안내 유형이 있으면 `TURN_STRAIGHT`, `TURN_TUNNEL`은 제외한다. A와 확인이 필요하다.

### P3 편성

| ID | 입력 | 결과 |
|---|---|---|
| R30 | 조각 사이 쉼 미달 (초기값 2초) | `HOLD` |
| R31 | §3 표에서 막힘 | `HOLD` |
| R32 | 위에 안 걸림 | `PLAY` |

## 5. 졸음·휴식

대화나 음악으로 졸음을 해결한다고 전제하지 않는다.

| 입력 | 동작 |
|---|---|
| `LONG_DRIVE` | 서버에 전달. 다음 멘트에서 휴식을 권함 |
| `BRANCH_AHEAD`(휴게소) + `LONG_DRIVE` 이후 | 서버에 전달해 들를지 제안. 경유지 추가는 운전자 확인 후에만 |
| 경고등 `DRIVER_ATTENTION` | 화면에 휴식 안내. 멘트 안내는 B와 합의. `WARNING_ACTIVE`에 포함되는지 A 확인 필요 |

에뮬레이터에서는 주행 시간을 지원하지 않아 `LONG_DRIVE`는 Mock으로 시연한다(#6 확인 결과).

## 6. 서버로 보내는 이벤트

D는 A의 이벤트를 받아 재생 판단에 쓰고, 편성에 필요한 것만 `POST /radio/{tripId}/events`로 보낸다. 내용에 반영되려면 `vehicle`을 함께 보낸다.

| 이벤트 | 전달 | 비고 |
|---|---|---|
| `ROUTE_STARTED`, `ROUTE_ENDED`, `ARRIVING_SOON`, `LONG_DRIVE` | 즉시 | 편성·클로징 변경 |
| `TRAFFIC_AHEAD` | 최소 60초 간격 | #6에 따르면 10초 사이 두 번 나오기도 함 |
| `RAIN_STARTED`, `RAIN_STOPPED`, `PASSENGER_BOARDED`, `PASSENGER_LEFT`, `BRANCH_AHEAD`, `LOW_ENERGY` | 즉시 | 다음 멘트 내용에 반영 |
| 침묵 이벤트 (`QUIET_*`, `GUIDANCE_*`, `WARNING_*`, `HARD_BRAKE`) | 보내지 않음 | 차량 안에서 처리 |

## 7. 신호를 못 받을 때

`checkXXXCapabilities`로 먼저 확인하고, 지원하지 않는 값은 `null`로 온다(#6). 차종 이름으로 분기하지 않는다.

| 빠진 신호 | 동작 |
|---|---|
| 속도 또는 기어 | 멘트 자동 시작 안 함. 곡만 재생 |
| 방향지시등 또는 경고등 | R20, R03 없이 진행하고 화면에 안내 |
| 내비 정보 없음 | R21, R22 없이 진행. 서버는 20분 기준으로 편성 |
| 좌석 | 동승자 없음으로 가정하지 않고 사적인 사연을 줄이도록 전달 |
| 서버 오류 | 재생 중인 조각까지만 틀고 재시도. 곡이 있으면 이어 틂 |
| 음성 파일 오류, `audioUrl` 없음 | Pleos TTS로 `text`를 읽음. 실패하면 조각 `SKIP` |

## 8. 판단 순서

```kotlin
fun decide(seg: Segment?, s: VehicleState, t: Long): Decision {
    firstBlockingRule(s, t)?.let { return it.applyTo(seg) }  // P0, P1, P2. 곡이면 HOLD는 PLAY로
    if (seg == null) return Wait
    if (gapNotElapsed(t)) return Hold(PACING)
    return allowedByLoad(seg, s, t)                           // §3, §7
}
```

- 입력이 같으면 항상 같은 결과를 내는 순수 함수로 만든다. 시간도 입력으로 받는다.
- 임계값은 한곳에 모으고, 모든 판단을 규칙 ID와 함께 로그로 남긴다.

## 9. 시나리오 테스트

Mock으로 아래 입력을 넣고 결과를 검사한다.

| # | 입력 | 기대 결과 |
|---|---|---|
| 1 | 사연 재생 중 `QUIET_REQUIRED` | 멘트 멈춤, bgm 유지 (R20) |
| 2 | 1 이후 `QUIET_CLEARED` + 3초 | 2초 앞에서 이어 재생 |
| 3 | 곡 재생 중 `QUIET_REQUIRED` | 곡 계속 재생 |
| 4 | 멘트 재생 중 `GUIDANCE_IMMINENT` | 멘트 멈춤 (R21) |
| 5 | 멘트 재생 중 `HARD_BRAKE` | 곡·멘트 모두 멈춤, 10초 후 복귀, 멘트는 버림 (R02) |
| 6 | `WARNING_ACTIVE` | 전부 멈춤, 해제 10초 후 복귀 (R03) |
| 7 | 후진 기어 | 전부 멈춤 (R04) |
| 8 | 끄기 버튼 | 도착까지 재생 0회 (R10) |
| 9 | 멈춘 시간 61초 | 해당 멘트 버리고 다음 조각 |
| 10 | 속도 값 없음 | 멘트 시작 안 함, 곡은 재생 (§7) |
| 11 | `TRAFFIC_AHEAD` 10초 간격 2회 | 서버에는 1회만 전달 (§6) |
| 12 | `ARRIVING_SOON` | 서버 전달, 응답 `closing` 이후 받은 조각 재생 |
| 13 | `audioUrl`이 `null`인 멘트 | Pleos TTS로 읽음 |
| 14 | `HOLD` 중 `LONG_DRIVE` | 재생 상태 유지, 서버 전달 |

**합격 기준:** P0, P2 구간 멘트 재생 0회. 신호 변경 후 멈출 때까지 300ms 이하.

## 10. 합의할 것

| 항목 | 담당 | 왜 필요한가 |
|---|---|---|
| 멘트를 멈출지 (§1) | B, C | #5 문서와 충돌 |
| 경고등 범위 | A | `WARNING_ACTIVE`에 어떤 경고등이 들어가는지. `FCA`, `LKA`, `LFA`처럼 평소에 켜지는 값이 포함되면 방송이 자주 끊김 |
| `Maneuver` 유형 | A | 직진 안내 제외 (R21) |
| "추가" 입력 | A | R01, R05, R23~R25 중 무엇을 넣을지. 없어도 시연 가능 |
| 재생 제어 API | C | 멘트·bgm 분리 제어, pause 위치 복귀, 반응 시간 측정 |
| 오디오 포커스 | C | 내비 안내·통화·Gleo와 겹칠 때 실제 동작 |

## 출처

- [Vehicle SDK](https://document.pleos.ai/docs/pleos-only/connect-sdk-pleos/Vehicle/intro) · [NaviHelper 이벤트](https://document.pleos.ai/docs/pleos-only/connect-sdk-pleos/NaviHelper/event-listeners) · [TTS 이벤트](https://document.pleos.ai/docs/pleos-only/connect-sdk-pleos/TextToSpeech/event-listeners) (2026-11-08 확인). "추가" 표시한 API 이름은 공식 문서 사이트맵에서 확인했고, 타입과 단위는 확인하지 못했다.
- [Pleos 개발 참고](pleos-notes.md)
