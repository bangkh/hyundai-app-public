# 앱 ↔ AI 서버 API (초안)

차량 앱(A·C·D)이 AI 서버(B, `ai/`)와 주고받는 형식이다. 회의에서 정한 뒤 바뀌는 부분은 이 문서와 `ai/seatmate/api/contract.py`를 같이 고친다.

## 한눈에 보기

| 언제 | 요청 | 응답 |
|---|---|---|
| 운행 시작 | `POST /trip/start` | JSON, 바로 |
| 운전자가 말했을 때 | `POST /decide` (`type: "reply"`) | SSE, 문장마다 |
| 먼저 말을 걸어도 되는 순간 | `POST /decide` (`type: "proactive"`) | SSE, 문장마다 |
| 운행 끝 | `POST /trip/end` | JSON, 바로 |

```
시동 켬 ──▶ trip/start
             │
주행 중 ──┬── 운전자가 말함(STT) ─────────▶ decide { type: "reply" }
          └── 정책 엔진: 지금 말해도 됨 ──▶ decide { type: "proactive" }
             │
시동 끔 ──▶ trip/end
```

대답은 LLM이 문장을 하나 완성할 때마다 바로 보낸다. 첫 문장까지는 Gemini 응답 속도에 따라 0.6~5초가 걸렸다(2026-11-04 측정, 무료 키). 미리 만들어 둔 말을 쓰는 먼저 말 걸기는 바로 온다.

## 공통

- **주소:** 개발 중에는 `http://<AI 서버를 띄운 PC의 IP>:8000`. 배포 주소는 서버를 띄운 뒤 적는다.
- **헤더:**
  - `Content-Type: application/json`
  - `Authorization: Bearer <APP_TOKEN>`: 배포 서버에서는 필수다. 토큰 값은 따로 전달한다.
- **tripId:** 앱이 운행마다 새로 만든다(UUID 권장). 영문·숫자·`-`·`_`로 된 1~64자.
- **한 번에 한 턴:** 한 운행에서 `decide` 요청은 한 번에 하나만 보낸다. 앞 턴의 `end`를 받은 뒤 다음 요청을 보낸다.
  - 먼저 말을 거는 중에 운전자가 말하면, 진행 중인 요청의 연결을 끊고 `reply`를 보낸다.
- **오류:** 아래 형식의 JSON으로 온다.

```json
{ "ok": false, "error": "BAD_REQUEST", "message": "type이 reply면 driverSaid에 운전자가 한 말을 300자 이하로 넣어야 합니다" }
```

| 상태 | error | 뜻 |
|---|---|---|
| 400 | `BAD_REQUEST` | 요청 형식이 틀렸다. `message`에 이유가 있다 |
| 401 | `UNAUTHORIZED` | 토큰이 없거나 틀렸다 |
| 503 | `SERVER_NOT_CONFIGURED` | 서버 설정(토큰, LLM 키) 문제. B에게 알려 주세요 |

## 1. 운행 시작 `POST /trip/start`

```json
{
  "tripId": "3f6c2a9e-8b1d-4c57-9e0a-1d2b3c4d5e6f",
  "driverId": "driver_a",
  "vehicle": { "passengerSeated": false, "speedKmh": 0.0, "gear": "PARK", "turnSignalOn": false, "source": "pleos" }
}
```

```json
{ "ok": true, "tripId": "3f6c2a9e-8b1d-4c57-9e0a-1d2b3c4d5e6f" }
```

- 서버가 이 운행의 대화 기록을 만들고, 먼저 걸 말을 미리 준비하기 시작한다. 준비에는 몇 초가 걸리지만 응답은 기다리지 않고 바로 온다.
- `driverId`와 `vehicle`은 선택이다. `driverId`는 장기 기억을 운전자별로 나눌 때 쓸 값으로, 지금은 받아만 둔다.
- 이 요청을 빼먹어도 `decide`는 동작한다. 다만 첫 번째 먼저 말 걸기가 한 번 늦어진다.

## 2. 대화 한 턴 `POST /decide`

| 필드 | 형식 | 필수 | 뜻 |
|---|---|---|---|
| `tripId` | string | ○ | 운행 시작 때 쓴 값 |
| `type` | `"reply"` 또는 `"proactive"` | ○ | `reply`: 운전자 말에 대답. `proactive`: 먼저 말을 걸 게 있는지 묻기 |
| `driverSaid` | string, 300자 이하 | `reply`일 때만 | 음성 인식 결과. `proactive`일 때는 보내지 않는다 |
| `canSpeak` | boolean | ○ | 정책 엔진(D)이 지금 말해도 된다고 판단했는지. `false`면 서버는 LLM을 부르지 않고 침묵한다 |
| `vehicle` | object | | 아래 [차량 상태](#차량-상태-vehicle) |

**요청 예시**

```json
{
  "tripId": "3f6c2a9e-8b1d-4c57-9e0a-1d2b3c4d5e6f",
  "type": "reply",
  "driverSaid": "응 오늘 회의가 길어서 좀 피곤하네",
  "canSpeak": true,
  "vehicle": { "passengerSeated": false, "speedKmh": 72.0, "gear": "DRIVE", "turnSignalOn": false, "source": "pleos" }
}
```

**응답은 두 가지로 받을 수 있다.**

| 요청 헤더 | 응답 | 쓰는 곳 |
|---|---|---|
| `Accept: text/event-stream` | SSE. 문장마다 `say`, 마지막에 `end` | 차량 앱. 첫 문장부터 바로 읽을 수 있다 |
| 없음 | 턴이 끝난 뒤 `end`와 같은 내용을 JSON 한 번으로 | PC 시뮬레이터처럼 간단한 클라이언트 |

**SSE 응답** (`Content-Type: text/event-stream`)

```
event: say
data: {"text":"퇴근길인데 많이 지치셨겠어요."}

event: say
data: {"text":"오늘은 무리하지 말고 편하게 쉬세요."}

event: end
data: {"action":"speak","text":"퇴근길인데 많이 지치셨겠어요. 오늘은 무리하지 말고 편하게 쉬세요.","expectReply":false,"reason":"llm","latencyMs":807,"firstSayMs":711}
```

- `say`: 이 문장을 바로 읽는다. 한 턴에 최대 두 문장이다.
- `end`: 턴이 끝났다. 항상 마지막에 한 번 온다.
- 말하지 않는 턴은 `end` 하나만 온다.

말하지 않는 턴:

```
event: end
data: {"action":"silent","text":null,"expectReply":false,"reason":"policy_blocked","latencyMs":0,"firstSayMs":null}
```

**JSON 응답** (헤더 없이 보냈을 때). `end`의 `data`와 같은 내용이다.

```json
{"action":"speak","text":"퇴근길인데 많이 지치셨겠어요. 오늘은 무리하지 말고 편하게 쉬세요.","expectReply":false,"reason":"llm","latencyMs":807,"firstSayMs":711}
```

### end 필드

| 필드 | 뜻 |
|---|---|
| `action` | `speak`: 말함. `silent`: 말하지 않음. `ask_permission`: 무언가를 시작해도 되는지 물음(예: 밸런스 게임) |
| `text` | 이번 턴에 한 말 전체. `say`를 이어 붙인 것과 같다. 화면 표시용. `silent`면 `null` |
| `expectReply` | `true`면 다 읽은 뒤 마이크를 연다 |
| `reason` | 왜 이렇게 했는지. 시나리오 테스트와 디버깅용이다. 앱 동작을 이 값으로 나누지 않는다 |
| `latencyMs`, `firstSayMs`, `error` | 디버깅용 |

**reason 값**

| reason | 뜻 |
|---|---|
| `llm` | LLM이 대답했다 |
| `fallback` | LLM이 실패해서 "아, 그렇군요."로 대신했다 |
| `prepared` | 미리 만들어 둔 말로 먼저 말을 걸었다 |
| `preparing` | 미리 만든 말이 아직 없다. 이번엔 침묵하고 서버가 만들기 시작했다 |
| `nothing_to_say` | 지금은 먼저 꺼낼 이야기가 없다 |
| `llm_failed` | LLM 실패(안전 차단 등)로 침묵했다 |
| `policy_blocked` | `canSpeak: false` |
| `quiet_mode` | "조용히 해", 졸음 호소, 대답 없음 뒤 쉬는 중 |
| `proactive_cooldown` | 먼저 말을 건 지 10분이 안 됐다 |
| `no_reply_backoff` | 질문했는데 대답이 없었다. 15분 동안 먼저 말을 걸지 않는다 |
| `rule_drowsy` | 졸리다는 말에 쉬어 가기를 권했다(LLM 없이 바로) |
| `rule_quiet` | "조용히 해"에 알겠다고 답했다. 30분 동안 먼저 말을 걸지 않는다 |
| `server_error` | 서버 오류. B에게 알려 주세요 |

### 앱(C)이 할 일

1. `say`가 오는 대로 차례로 TTS에 넣는다. `end`를 기다리지 않는다.
2. **문장을 읽기 직전에 지금도 말해도 되는지 다시 확인한다.** 대답이 오는 몇 초 사이에 회전이나 경고가 생길 수 있다. 안 되면 남은 문장은 버린다.
3. `expectReply`가 `true`면 다 읽은 뒤 마이크를 연다. `false`면 열지 않는다.
4. `ask_permission`은 예/아니오 질문이다. 마이크를 열고, 운전자의 대답을 `reply`로 보낸다.
5. 음성 인식 결과가 비어 있으면 보내지 않는다.
6. 10초 안에 `end`가 오지 않으면 연결을 끊고 침묵으로 처리한다. 서버의 LLM 제한 시간은 6초다.

Android에서는 `com.squareup.okhttp3:okhttp-sse` 라이브러리로 받을 수 있다.

### 먼저 말 걸기를 부르는 쪽(D)

- 정책 엔진이 "지금 말해도 된다"고 판단할 때마다 `type: "proactive"`로 부른다.
- 자주 불러도 괜찮다. 먼저 말을 거는 간격은 서버가 지킨다.
  - 먼저 말을 건 뒤 10분
  - 질문했는데 대답이 없으면 15분
  - "조용히 해"라고 하면 30분
- 준비된 말이 없으면 그 턴은 `preparing`으로 침묵하고, 서버가 말을 만들기 시작한다. 다음 호출 때는 바로 말한다.

## 3. 운행 끝 `POST /trip/end`

```json
{ "tripId": "3f6c2a9e-8b1d-4c57-9e0a-1d2b3c4d5e6f" }
```

```json
{ "ok": true, "found": true }
```

- 응답(202)은 바로 온다. 이번 운행의 요약과 다음 운행에서 쓸 기억은 서버가 뒤에서 만든다. 5~20초 걸린다.
- `found: false`면 이미 끝났거나 모르는 운행이다.

## 차량 상태 `vehicle`

A의 `VehicleState`([차량 이벤트](vehicle-events.md), `a/vehicle-events` 브랜치)를 JSON으로 바꿔 그대로 보낸다.

```json
{
  "passengerSeated": false, "passengerDoorOpen": false, "speedKmh": 62.0, "gear": "DRIVE",
  "turnSignalOn": false, "warningActive": false,
  "nextTurnMeters": 1250.0, "remainingMin": 15, "destination": "판교역", "region": "수정구 시흥동",
  "source": "pleos"
}
```

| 필드 | 형식 | 뜻 |
|---|---|---|
| `passengerSeated` | boolean / null | 조수석에 사람이 앉아 있는지 |
| `passengerDoorOpen` | boolean / null | 조수석 문이 열려 있는지 |
| `speedKmh` | 숫자 0~300 / null | 속도(km/h) |
| `gear` | `PARK` / `REVERSE` / `NEUTRAL` / `DRIVE` / `UNKNOWN` | 기어 |
| `turnSignalOn` | boolean / null | 방향지시등이 켜져 있는지 |
| `warningActive` | boolean / null | 고장·위험 경고등이 켜졌거나 깜빡이는지 |
| `nextTurnMeters` | 숫자 0 이상 / null | 다음 길 안내 지점까지 거리(m). 경로가 없으면 `null` |
| `remainingMin` | 정수 0~1440 / null | 목적지까지 남은 시간(분) |
| `destination` | 문자열 50자 이하 / null | 목적지 이름 |
| `region` | 문자열 50자 이하 / null | 현재 지역. 번지를 뺀 주소 앞부분. 예: "수정구 시흥동" |
| `source` | `pleos` / `mock` | 실제 차량인지 Mock인지 |

A의 `VehicleState`에는 없지만 앱이 채워 보낼 수 있는 필드:

| 필드 | 형식 | 뜻 |
|---|---|---|
| `drivingMinutes` | 정수, 0~1440 | 운행을 시작한 뒤 지난 시간(분). 오래 운전하면 쉬어 가기를 권할 때 쓴다 |

- 모두 선택이다. `null`과 `UNKNOWN`은 "모름"으로 보고 LLM에 넘기지 않는다.
- 서버는 이 값을 대화 소재로만 쓴다. 예를 들어 목적지나 지역 이야기를 꺼내거나, 두 시간째 운전 중이면 쉬어 가자고 권한다. 말해도 되는지는 `canSpeak`로만 정한다. 방향지시등·경고등·길 안내가 가까울 때 말하지 않는 판단은 D의 정책 엔진이 한다.
- 목적지와 지역은 이번 운행 대화에만 쓰고, 운행 끝 요약과 장기 기억에는 넣지 않는다(정확한 위치는 저장하지 않는다는 원칙).
- 목록에 없는 필드는 400으로 거절한다. 오타를 빨리 찾기 위해서다. 필드를 늘리려면 A·B가 같이 정한다.

## 직접 시험하기

AI 서버를 키 없이(Mock 모드) 띄우면 LLM 없이 정해진 문장으로 답한다.

```sh
cd ai && .venv/bin/uvicorn main:app --reload   # 설치는 ai/README.md

curl -X POST localhost:8000/trip/start -H 'Content-Type: application/json' \
  -d '{"tripId":"test-1"}'

curl -N -X POST localhost:8000/decide -H 'Accept: text/event-stream' -H 'Content-Type: application/json' \
  -d '{"tripId":"test-1","type":"reply","driverSaid":"오늘 좀 피곤하네","canSpeak":true}'

curl -X POST localhost:8000/trip/end -H 'Content-Type: application/json' \
  -d '{"tripId":"test-1"}'
```

느린 응답이나 실패는 `ai/.env`의 `LLM_MOCK_LATENCY_MS`, `LLM_MOCK_FAIL`로 흉내 낼 수 있다.

## 회의에서 정할 것

1. **정책 엔진의 위치(B 결정, D 확인 필요):** 정책 엔진은 앱(Kotlin) 안에 두고, 서버에는 판단 결과만 `canSpeak`로 보낸다. 안전 판단은 네트워크를 거치지 않고 바로 해야 하고, 말하기 직전 재확인도 어차피 앱이 해야 하며, A의 이벤트가 이미 앱 안에 있기 때문이다.
2. **`vehicle` 필드(A):** A의 `VehicleState`(경고등·길 안내·목적지·지역 포함)에 맞췄다. `drivingMinutes`를 누가 채울지 정한다.
3. **`proactive`를 부르는 조건(D):** 예: 직진 순항이 1분 이상 이어지고 길 안내 음성이 없을 때.
4. **`driverId`:** 무엇으로 만들지. 예: 차량 프로필 ID, 앱 설치 ID.
5. **도구 동작:** 휴게소 경유지 추가처럼 앱이 실행할 동작을 `end`에 어떻게 담을지. 도구 목록을 정한 뒤 추가한다. 예: `"tool": { "name": "add_rest_stop" }`
6. **읽지 못한 문장:** 앱이 다 읽지 못하고 버린 문장을 서버에 알려 줄지. 지금은 서버가 보낸 말은 모두 운전자에게 전달된 것으로 기억한다.
7. **PC 시뮬레이터(`frontend/`) 요청 필드:** 지금은 `userText`, `companion` 등을 보내서 400이 난다. `driverSaid`, `type`, `canSpeak`로 맞춘다. 응답의 `action`·`text`는 그대로 쓸 수 있다.
