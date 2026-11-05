# 라디오 API (앱 ↔ AI 서버)

차량 앱(C·D)이 AI 서버(B, `ai/`)에서 라디오 방송을 받아 재생하는 방법이다. 설계 배경은 [라디오 B 계획](../ai/docs/radio-plan.md)에 있다.

- 상태(2026-11-05): 두 가지 모드로 동작한다. 앱이 받는 형식은 같다.
  - **실제 모드**: 대본은 Gemini가 코너마다 쓰고, DJ 음성은 Gemini 음성 합성으로 만든다. `ai/.env`에 Gemini 키가 있으면(`LLM_PROVIDER=gemini`) 이 모드가 된다.
  - **Mock 모드**: 키 없이 정해진 대본과 말소리 비슷한 임시 소리를 쓴다. 키가 없는 PC에서는 자동으로 이 모드가 된다.
  - 노래는 두 모드 모두 아직 코드로 만든 임시 음악(12초)이다.
- 코드: `ai/seatmate/api/radio_routes.py`(경로), `ai/seatmate/api/radio_contract.py`(요청 검사), `ai/seatmate/radio/`(편성·조각·이벤트)

## 한눈에 보기

```
① POST /radio/start ─────────────── 방송 시작(주제·DJ·차량 상태)
② GET  /radio/{tripId}/segments ──── 준비된 조각 가져오기 ┐ 대기열이 2개 이하로 줄면 다시
③      GET /radio/audio/{file} ───── 조각의 음성·곡 파일   ┘
④ POST /radio/{tripId}/events ────── 차량 이벤트(비, 정체, 도착 5분 전 등)
⑤ POST /radio/{tripId}/end ───────── 방송 끝
```

방송은 "멘트 하나·곡 하나" 단위의 **조각**으로 나온다. 서버가 하나 앞서 미리 만들어 두고, 앱은 받은 조각을 순서대로 재생한다.

**첫 조각은 시그널 음악(노래, `reason: "signal"`)이다.** 첫 멘트의 대본과 음성을 만드는 동안 조용하지 않게 하려는 것이다.

## 공통

- **주소:** 개발 중에는 `http://<AI 서버를 띄운 PC의 IP>:8000`
- **헤더:** `Authorization: Bearer <APP_TOKEN>`. 배포 서버에서는 필수이고, **음성 파일(`/radio/audio/...`)을 받을 때도 필요하다.** ExoPlayer라면 `DefaultHttpDataSource.Factory().setDefaultRequestProperties(...)`로 헤더를 넣는다.
- **오류:** `{ "ok": false, "error": "BAD_REQUEST", "message": "이유" }`. 400(형식 틀림), 401(토큰), 404(없는 방송·파일), 503(서버 설정).

## ① 방송 시작 `POST /radio/start`

```json
{
  "tripId": "3f6c2a9e-8b1d-4c57-9e0a-1d2b3c4d5e6f",
  "settings": { "topic": "stock", "dj": "warm_counsel" },
  "vehicle": { "remainingMin": 25, "destination": "집", "wiperOn": true, "gear": "DRIVE", "source": "pleos" }
}
```

```json
{ "ok": true, "tripId": "3f6c2a9e-8b1d-4c57-9e0a-1d2b3c4d5e6f", "plannedSegments": 9 }
```

| 필드 | 값 |
|---|---|
| `tripId` | 앱이 운행마다 새로 만든다(UUID 권장). 같은 값으로 다시 시작하면 이전 방송을 끝내고 새로 시작한다 |
| `settings.topic` | `stock`(주식), `love`(연애), `idol`(아이돌), `society`(사회·생활) |
| `settings.dj` | `warm_counsel`(다정한 상담), `late_night`(심야 감성), `quick_brief`(시원한 정리), `cheerful_duo`(유쾌한 2인 토크) |
| `vehicle` | 선택. A의 `VehicleState` 그대로([API 계약](api-contract.md)의 "차량 상태"). `remainingMin`이 있으면 방송 길이를 도착 시간에 맞춘다. 없으면 20분짜리로 짠다 |

응답은 바로 온다. 첫 조각은 서버가 뒤에서 만든다.

## ② 조각 가져오기 `GET /radio/{tripId}/segments?after={마지막으로 받은 조각 id}`

처음에는 `after` 없이 부르고, 그다음부터는 마지막으로 받은 조각의 `id`를 `after`로 넘긴다.

```json
{
  "ok": true,
  "segments": [
    {
      "id": "seg-0001",
      "kind": "song",
      "reason": "signal",
      "text": null,
      "sentences": [],
      "song": { "id": "rain-01", "title": "창밖의 비", "audioUrl": "/radio/audio/track-rain-01-120.wav", "durationSec": 12.0 },
      "bgm": null,
      "durationSec": 12.0
    },
    {
      "id": "seg-0002",
      "kind": "opening",
      "reason": null,
      "text": "목요일 오후 네 시, 역삼동을 지나 집으로 가는 길이에요. 비가 조용히 내리네요. ...",
      "sentences": [
        { "text": "목요일 오후 네 시, 역삼동을 지나 집으로 가는 길이에요. 비가 조용히 내리네요. ...", "audioUrl": "/radio/audio/seg-1a2b3c4d5e6f7a8b.wav", "durationSec": 23.8 }
      ],
      "song": null,
      "bgm": { "id": "calm-01", "title": "잔잔한 퇴근길", "audioUrl": "/radio/audio/track-calm-01-120.wav", "durationSec": 12.0 },
      "durationSec": 23.8
    }
  ],
  "done": false,
  "retryAfterSec": null
}
```

| 필드 | 뜻 |
|---|---|
| `kind` | `opening` 오프닝, `story` 사연, `talk` 주제 토크, `notice` 상황 한마디, `song` 노래, `closing` 마무리 |
| `reason` | `notice`일 때 이유: `rain_started`, `rain_stopped`, `traffic`, `rest`, `low_energy`, `passenger`. 첫 노래는 `signal`(시그널 음악) |
| `text` | DJ 멘트 전체(화면 자막용). 노래면 `null` |
| `sentences` | DJ 멘트 음성 덩어리. **순서대로 이어서 재생한다.** Mock은 한 문장씩, 실제 모드는 음성 합성 요청을 줄이려고 화자가 바뀔 때까지 한 덩어리다(혼자 진행하는 DJ면 보통 코너 하나가 한 덩어리) |
| `sentences[].audioUrl` | **`null`이면 서버가 음성을 만들지 못한 것이다(음성 합성 한도 초과 등). 앱이 Pleos TTS로 `text`를 읽는다.** 이때 `durationSec`은 글자 수로 어림한 값이다 |
| `song` | 노래 조각일 때 곡 정보와 파일 |
| `bgm` | DJ 멘트 아래에 작게 깔 배경음악. 멘트가 끝나면 멈춘다 |
| `durationSec` | 조각 전체 길이 |
| `done` | `true`면 방송이 끝났다. 더 부르지 않는다 |
| `retryAfterSec` | 아직 준비된 조각이 없을 때 몇 초 뒤 다시 부를지 |

**부르는 때**
- 앱의 재생 대기열에 남은 조각이 **2개 이하**가 되면 부른다.
- `segments`가 비어 있고 `done`이 `false`면 `retryAfterSec`초 뒤 다시 부른다.
- 서버는 앱이 마지막으로 가져간 조각보다 2개 앞까지 미리 만든다.

**재생 (C)**
- DJ 조각: `sentences`를 차례로 재생하고, 그동안 `bgm`을 작게(예: 15~20%) 반복해서 깐다. `audioUrl`이 `null`인 덩어리는 Pleos TTS로 `text`를 읽는다.
- DJ 멘트를 멈출 수 있는 곳은 덩어리가 끝나는 곳이다. 실제 모드는 덩어리가 길어서, 조용해야 할 때는 덩어리 중간이라도 일시 정지했다가 이어 가는 편이 낫다(정할 것).
- 노래 조각: `song.audioUrl`을 재생한다.
- **조용해야 할 때(D의 정책 엔진: 방향지시등, 경고등, 길 안내 300m 앞 등):** DJ 멘트는 지금 문장이 끝나는 곳에서 멈추고, 조용해지면 다음 문장부터 이어 간다. 노래는 그대로 틀어도 된다(계획 13장에서 정할 것).
- 내비 안내 음성이 나올 때는 안드로이드 오디오 포커스 규칙대로 소리를 줄인다.

## ③ 음성·곡 파일 `GET /radio/audio/{file}`

`audioUrl` 그대로 부른다. WAV(16-bit, mono)다. Mock은 16 kHz, 실제 DJ 음성은 24 kHz가 된다. 방송이 끝나면 DJ 음성 파일은 지워지고, 곡 파일은 남는다.

## ④ 차량 이벤트 `POST /radio/{tripId}/events`

```json
{ "type": "ARRIVING_SOON", "vehicle": { "remainingMin": 5, "destination": "집" } }
```

```json
{ "ok": true, "change": "closing" }
```

`type`은 A의 `VehicleEventType` 이름 그대로다. `vehicle`은 선택이고, 보내면 서버가 가진 차량 상태를 그걸로 바꾼다.

| 이벤트 | 서버가 하는 것 | `change` |
|---|---|---|
| `ROUTE_STARTED` | `vehicle.remainingMin`으로 남은 편성을 다시 짠다 | `replanned` |
| `TRAFFIC_AHEAD` | "길이 좀 막히네요" 안내를 넣고, 남은 시간이 있으면 편성을 다시 짠다 | `replanned` / `notice` |
| `ARRIVING_SOON`, `ROUTE_ENDED` | 남은 편성을 접고 다음 조각을 클로징으로 | `closing` |
| `RAIN_STARTED` / `RAIN_STOPPED` | 비 안내를 넣는다. `vehicle.wiperOn`이 `true`면 다음 곡은 비 분위기 곡 | `notice` |
| `LONG_DRIVE` | 쉬어 가기 안내 | `notice` |
| `BRANCH_AHEAD` | 오래 운전했을 때만(`LONG_DRIVE` 뒤) 쉬어 가기 안내 | `notice` / `ignored` |
| `LOW_ENERGY` | 주유·충전 안내 | `notice` |
| `PASSENGER_BOARDED` | "함께 듣고 계시네요" 안내 | `notice` |
| 그 밖(`QUIET_REQUIRED`, `GUIDANCE_IMMINENT` 등) | 아무것도 하지 않는다. 조용히 하는 건 앱이 바로 한다 | `ignored` |

- 같은 안내는 10분 안에 다시 넣지 않는다(`TRAFFIC_AHEAD`가 자주 와도 괜찮다).
- 클로징이 이미 만들어졌으면 모든 이벤트를 `ignored`로 처리한다.
- **반영은 아직 만들지 않은 조각부터**다. 앱이 이미 받아 둔 조각은 그대로 나가므로, 반영이 대기열 길이만큼 늦을 수 있다. 대기열을 2개 정도로만 유지하면 늦어지는 시간이 짧다.

## ⑤ 방송 끝 `POST /radio/{tripId}/end`

```json
{ "ok": true, "found": true }
```

DJ 음성 파일을 지운다. 90분 동안 아무 요청이 없는 방송도 서버가 정리한다.

## 직접 시험하기 (키 없이)

```sh
cd ai && .venv/bin/uvicorn main:app --reload        # 설치는 ai/README.md
.venv/bin/python scripts/radio_preview.py            # 방송 한 편을 받아 앱처럼 이어 붙인 WAV로 저장(귀로 확인용)

curl -X POST localhost:8000/radio/start -H 'Content-Type: application/json' \
  -d '{"tripId":"test-1","settings":{"topic":"stock","dj":"warm_counsel"},"vehicle":{"remainingMin":12,"destination":"집"}}'
curl "localhost:8000/radio/test-1/segments"
curl "localhost:8000/radio/test-1/segments?after=seg-0002"
curl -X POST localhost:8000/radio/test-1/events -H 'Content-Type: application/json' -d '{"type":"ARRIVING_SOON"}'
curl -o first.wav "localhost:8000/radio/audio/<audioUrl의 파일 이름>"
curl -X POST localhost:8000/radio/test-1/end
```

| 환경변수(`ai/.env`) | 기본값 | 뜻 |
|---|---|---|
| `RADIO_PRODUCER` | `LLM_PROVIDER=gemini`면 `gemini`, 아니면 `mock` | `gemini`: 실제 대본·음성. `mock`: 키 없이 정해진 대본과 임시 소리 |
| `RADIO_TTS_CHUNK_CHARS` | `0` | 실제 모드에서 음성 덩어리 최대 글자 수. `0`이면 화자가 바뀔 때만 나눈다. 값을 주면 멈출 수 있는 지점이 늘지만 음성 합성 요청도 늘어난다 |
| `RADIO_MOCK_TIME_SCALE` | `0.3` | Mock 음성 길이 배율. 1이면 실제 낭독 길이(초당 5자) |
| `RADIO_MOCK_SONG_SEC` | `12` | Mock 곡 길이(초). 실제 곡은 3분 안팎 |
| `RADIO_AUDIO_DIR` | 시스템 임시 폴더 아래 `seatmate-radio` | 음성·곡 파일을 두는 폴더 |

## 아직 없는 것

- 넉넉한 음성 합성: **무료 키는 음성 합성이 모델마다 하루 10번**이다(Gemini 오류 메시지로 확인). 짧은 방송 두세 편이면 바닥난다. 바닥나면 `audioUrl: null`로 글자만 간다. 유료 키, 앱의 Pleos TTS, 다른 음성 합성 중 무엇으로 갈지 팀이 정해야 한다.
- 실제 곡: 팀이 AI 음악으로 만들면 곡 목록에 넣는다.
- 사연: C 팀원이 전달하는 형식이 정해지면 `/radio/start`에 받는다.
- 주식 시세: LS증권 키를 받으면 붙인다.
