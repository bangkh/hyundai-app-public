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
④ POST /radio/{tripId}/events ────── 차량 이벤트(정체, 도착 5분 전, 비, 오래 운전 등)
⑤ POST /radio/{tripId}/end ───────── 방송 끝
```

방송은 "멘트 하나·곡 하나" 단위의 **조각**으로 나온다. 서버가 하나 앞서 미리 만들어 두고, 앱은 받은 조각을 순서대로 재생한다.

**첫 조각은 25초짜리 시그널 음악(노래, `reason: "signal"`)이다.** 첫 멘트의 대본과 음성을 만드는 동안(약 20초) 조용하지 않게 하려는 것이다.

순서는 시그널 → 오프닝 → 곡 → (멘트 여러 개) → 곡 → … → 클로징이다. **멘트 다음에 곡 없이 멘트가 바로 올 수 있다.** 곡 사이 멘트 수는 `settings.mix`로 정하고, 기본(`talk`)은 실제 토크 위주 라디오처럼 곡 사이에 사연·토크가 번갈아 4개(10분 남짓) 나온다.

## 공통

- **주소:** 개발 중에는 `http://<AI 서버를 띄운 PC의 IP>:8000`
- **헤더:** `Authorization: Bearer <APP_TOKEN>`. 배포 서버에서는 필수이고, **음성 파일(`/radio/audio/...`)을 받을 때도 필요하다.** ExoPlayer라면 `DefaultHttpDataSource.Factory().setDefaultRequestProperties(...)`로 헤더를 넣는다.
- **오류:** `{ "ok": false, "error": "BAD_REQUEST", "message": "이유" }`. 400(형식 틀림), 401(토큰), 404(없는 방송·파일), 503(서버 설정).

## ① 방송 시작 `POST /radio/start`

```json
{
  "tripId": "3f6c2a9e-8b1d-4c57-9e0a-1d2b3c4d5e6f",
  "settings": { "topics": ["직장", "연애"], "dj": "warm_counsel" },
  "vehicle": { "remainingMin": 25, "destination": "집", "wiperOn": true, "gear": "DRIVE", "source": "pleos" }
}
```

```json
{ "ok": true, "tripId": "3f6c2a9e-8b1d-4c57-9e0a-1d2b3c4d5e6f", "plannedSegments": 9 }
```

| 필드 | 값 |
|---|---|
| `tripId` | 앱이 운행마다 새로 만든다(UUID 권장). 같은 값으로 다시 시작하면 이전 방송을 끝내고 새로 시작한다 |
| `settings.topics` | 1~11개를 겹치지 않게 고른 배열: `일상`, `직장`, `연애`, `자동차`, `게임`, `IT`, `미스터리`, `반려동물`, `군대`, `역사소설`, `잡학`. **온에어 관심사와 같은 이름**이다(2026-11-10 온에어 `c04a7b8` 기준). 오프닝에서 모두 소개하고, 토크 코너는 돌아가며 쓰고, 사연은 고른 분야의 것부터 고른다 |
| `settings.dj` | 두 가지 중 하나: `warm_counsel`(차분한 1인, Sulafat), `cheerful_duo`(활기찬 2인 토크, Puck·Zephyr). 미리듣기 기본값은 `warm_counsel`이며, API 요청에는 값을 명시한다 |
| `settings.mix` | 편성 유형, 빼도 된다(기본 `talk`). `talk`: 토크 위주, 곡 사이 멘트 4개(25분 운행에 곡 2개, 음악 27%). `balanced`: 곡 사이 사연과 토크(곡 3개, 42%). `music`: 음악 위주, 곡 사이 멘트 1개(곡 4개, 57%). 나중에 설정 화면에서 고르게 할 예정 |
| `vehicle` | 선택. A의 `VehicleState` 그대로([API 계약](api-contract.md)의 "차량 상태"). `remainingMin`이 있으면 방송 길이를 도착 시간에 맞춘다. 없으면 20분짜리로 짠다 |

응답은 바로 온다. 첫 조각은 서버가 뒤에서 만든다.

## ② 조각 가져오기 `GET /radio/{tripId}/segments?after={마지막으로 받은 조각 id}&positionSec={지금 재생 위치}`

처음에는 `after` 없이 부르고, 그다음부터는 마지막으로 받은 조각의 `id`를 `after`로 넘긴다.

`positionSec`(선택, 2026-11-13): 방송을 시작한 뒤 지금까지 재생한 초(끝난 조각들의 길이 + 지금 조각에서 재생한 만큼, 멈춘 시간은 빼고). 서버는 이 위치로 다음 멘트를 **나가기 직전에** 만든다. 보내지 않으면 방송 시작 뒤 흐른 시간으로 어림한다(앱이 오래 멈췄다면 그만큼 일찍 만들어진다). 0~86400 밖이거나 숫자가 아니면 400.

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
      "song": { "id": "signal-01", "title": "시그널", "artist": null, "license": null, "sourceUrl": null, "audioUrl": "/radio/audio/track-signal-01-v2-250.wav", "durationSec": 25.0 },
      "bgm": null,
      "durationSec": 25.0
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
      "bgm": { "id": "calm-01", "title": "잔잔한 퇴근길", "audioUrl": "/radio/audio/track-calm-01-v2-120.wav", "durationSec": 12.0 },
      "durationSec": 23.8
    }
  ],
  "done": false,
  "retryAfterSec": null
}
```

| 필드 | 뜻 |
|---|---|
| `kind` | `opening` 오프닝, `story` 사연, `talk` 주제 토크, `song` 노래, `closing` 마무리 |
| `reason` | 첫 노래(시그널 음악)는 `signal`, 그 밖에는 `null` |
| `text` | DJ 멘트 전체(화면 자막용). 노래면 `null` |
| `sentences` | DJ 멘트 음성 덩어리. **순서대로 이어서 재생한다.** Mock은 한 문장씩, 실제 모드는 음성 합성 요청을 줄이려고 화자가 바뀔 때까지 한 덩어리다(혼자 진행하는 DJ면 보통 코너 하나가 한 덩어리) |
| `sentences[].audioUrl` | **`null`이면 서버가 음성을 만들지 못한 것이다(음성 합성 한도 초과 등). 앱이 Pleos TTS로 `text`를 읽는다.** 이때 `durationSec`은 글자 수로 어림한 값이다 |
| `song` | 노래 조각일 때 곡 정보와 파일: `id`, `title`, `artist`, `license`(예: `CC0-1.0`), `sourceUrl`, `audioUrl`, `durationSec`. 시그널과 임시 곡은 `artist`·`license`·`sourceUrl`이 `null`이다. 실제 곡은 MP3(`audio/mpeg`), 음성·시그널·임시 곡은 WAV다. 앱의 "지금 나오는 곡"과 크레딧 화면에 `title`·`artist`를 쓰면 된다 |
| `bgm` | DJ 멘트 아래에 작게 깔 배경음악. 멘트가 끝나면 멈춘다 |
| `sentences[].turns` | 2인 토크를 한 파일로 합성한 덩어리에만 있다. `[{speaker: "A"|"B", text}]` 차례. 화면에 누가 말하는지 보여 줄 때 쓴다. 음성은 `audioUrl` 하나에 두 목소리가 다 들어 있다 |
| `story` | 사연 코너에서 온에어 사연을 읽었으면 `{ id, title, fiction }`. 온에어에 분류가 있으면 `contentKind`(`fiction`, `adaptation`, `anecdote`, `trivia`)도 담는다. 화면에 제목·분류를 띄울 때 쓴다. 서버가 지어낸 이야기면 `null` |
| `durationSec` | 조각 전체 길이 |
| `done` | `true`면 방송이 끝났다. 더 부르지 않는다 |
| `retryAfterSec` | 아직 준비된 조각이 없을 때 몇 초 뒤 다시 부를지 |

**부르는 때**
- 앱의 재생 대기열에 남은 조각이 **2개 이하**가 되면 부른다.
- `segments`가 비어 있고 `done`이 `false`면 `retryAfterSec`초 뒤 다시 부른다. 그때마다 `positionSec`을 같이 보낸다.
- **서버는 자리(편성)만 미리 잡고, 멘트는 나가기 직전에 만든다**(2026-11-13). 앞에 쌓인 소리(만든 조각 중 아직 재생되지 않은 길이)가 `RADIO_LEAD_SEC`(기본 90초)보다 적어지면 다음 자리를 채운다. 곡은 만들 것이 없어 바로 채우므로, 곡이 끝나기 90초 전쯤 다음 멘트가 그때의 차량 상황으로 만들어진다. 앱이 가져간 조각보다 2개 넘게 앞서 만들지는 않는다.
- 그래서 곡이 나가는 동안에는 빈 응답(`segments: []`)이 이어지는 게 정상이다. 대기열에 곡이 남아 있으니 침묵이 아니다.

**재생 (C)**
- DJ 조각: `sentences`를 차례로 재생하고, 그동안 `bgm`을 작게(예: 15~20%) 반복해서 깐다. `audioUrl`이 `null`인 덩어리는 Pleos TTS로 `text`를 읽는다.
- 노래 조각: `song.audioUrl`을 재생한다.
- **차량 상황별 재생 판단은 앱에서 한다.** D의 `d/radio-policy`(`bcbd79a`) 기준 급제동·경고·후진·주행 중 조수석 문 열림은 음악과 멘트 모두 `MUTE`, 방향지시등·안내 지점 근처·위험 구간·출발 직후·속도/기어 미상은 멘트 `HOLD`다. 사용자의 종료·건너뛰기 판단도 포함한다. 서버는 이 신호로 편성을 바꾸지 않고 다음 조각을 미리 만든다. 해당 코드는 판단 모듈이며 플레이어·큐와의 실제 연결은 별도 작업이다.
- 음성 파일 하나에 든 말의 길이: 혼자 진행하는 DJ는 화자가 바뀔 때까지 한 파일, 2인 토크는 주고받는 대화 한 덩어리가 한 파일이다. 파일을 멈춘 뒤 어디서 재개할지와 실제 플레이어 제어는 별도 구현·확인이 필요하다. 서버의 `RADIO_TTS_CHUNK_CHARS`를 0보다 크게 하면 혼자 진행하는 DJ의 파일을 문장 경계에서 더 잘게 나누지만, 그만큼 음성 합성 횟수가 늘어난다. 기본은 나누지 않는다(0).
- 내비 안내 음성이 나올 때는 일반 미디어처럼 안드로이드 오디오 포커스 규칙을 따르면 시스템이 방송 소리를 줄인다. ExoPlayer라면 `setAudioAttributes(AudioAttributes.Builder().setUsage(C.USAGE_MEDIA)..., handleAudioFocus = true)`.

## ③ 음성·곡 파일 `GET /radio/audio/{file}`

`audioUrl` 그대로 부른다. WAV(16-bit, mono)다. Mock은 16 kHz, 실제 DJ 음성은 24 kHz가 된다. 방송이 끝나면 DJ 음성 파일은 지워지고, 곡 파일은 남는다.

## ④ 차량 이벤트 `POST /radio/{tripId}/events`

```json
{ "type": "ARRIVING_SOON", "vehicle": { "remainingMin": 5, "destination": "집" } }
```

```json
{ "ok": true, "change": "closing" }
```

`type`은 A의 `VehicleEventType` 이름 그대로다. `vehicle`은 선택이고, 보내면 서버가 가진 차량 상황을 그걸로 바꾼다. 쿼리 `?positionSec=`(선택)로 이벤트가 난 때의 재생 위치를 함께 보내면 도착 예상 시각을 더 정확히 잡는다(② 조회와 같은 값).

**차량 데이터는 안내 멘트로 따로 말하지 않는다.** "비가 오기 시작했네요", "배터리가 부족해요" 같은 코너를 끼워 넣지 않고, 다음에 만드는 사연·토크·선곡·방송 길이에 반영한다.

| 이벤트 | 서버가 하는 것 | `change` |
|---|---|---|
| `ROUTE_STARTED`, `TRAFFIC_AHEAD` | 편성은 다시 짜지 않고 도착 예상 시각과 차량 상황만 바꾼다. `TRAFFIC_AHEAD`면 다음 멘트 첫머리에 길 상황을 한두 마디 녹인다 | `updated` |
| (이벤트 아님, 자리를 채울 때마다) | 다음 자리를 넣으면 도착 전에 클로징이 안 끝나면 남은 코너를 건너뛰고 클로징으로 간다(바로 앞 멘트에서 소개한 곡은 틀고 간다). 클로징만 남았는데 시간이 남으면 코너를 더 넣는다. 도착 시각은 시작할 때와 이벤트에 실린 `vehicle.remainingMin`으로 잡는다 | |
| `ARRIVING_SOON`, `ROUTE_ENDED` | 남은 편성을 접고 다음 조각을 클로징으로 | `closing` |
| `LONG_DRIVE` | 다음 사연·토크 안에서 쉬어 가기를 한마디 권하고, 밝은 곡을 고른다 | `updated` |
| 그 밖(`RAIN_STARTED`, `PASSENGER_BOARDED` 등) | 차량 상황만 바꾼다. 비가 오면 비 오는 날 어울리는 이야기·선곡, 동승자가 있으면 함께 듣는 분위기로 다음 내용이 바뀐다 | `updated`(`vehicle`을 보냈을 때) / `ignored` |

- 이벤트에 `vehicle`을 같이 보내야 내용에 반영된다. 예: `RAIN_STARTED`에는 `"vehicle": { "wiperOn": true, ... }`
- 클로징이 이미 만들어졌으면 모든 이벤트를 `ignored`로 처리한다.
- **반영은 아직 만들지 않은 조각부터**다. 멘트는 나가기 90초 전쯤 만들어지므로, 이벤트가 온 뒤 늦어도 다음 멘트부터 바뀐다. 앱이 이미 받아 둔 조각은 그대로 나간다.

## ⑤ 방송 끝 `POST /radio/{tripId}/end`

```json
{ "ok": true, "found": true }
```

DJ 음성 파일을 지운다. 90분 동안 아무 요청이 없는 방송도 서버가 정리한다.

## 사연 (온에어)

사연 코너는 bangkh의 **온에어**(`feature/community-radio-mvp` 브랜치의 `community-radio/`)에서 사연을 받아 만든다.

- 온에어가 듣는 사람의 관심사·수위에 맞게 거르고 순화한 사연을 순위대로 주면, 서버가 고른 주제(같은 이름)의 사연을 먼저 고른다. 맞는 사연이 없으면 온에어 순위대로 고른다.
- DJ가 소개하고 → **사연 본문은 고치지 않고 그대로 읽고** → 짧게 반응한다. 수위·권리 검사는 온에어가 이미 했다.
- 지어낸 사연(`fiction: true`)은 "보내 주신 사연"이라고 소개하지 않는다.
- 온에어의 `content_kind`가 있으면 창작·각색·경험담·잡학 구분을 소개 앞에 붙인다. `fiction`·`adaptation`은 `story.fiction: true`다. `anecdote`는 실제 일인지 별도로 확인되지 않은 경험담으로 소개하며, `trivia`의 질문·추정을 검증된 사실로 단정하지 않는다. `licensed`는 이용 허락 상태이며 실화라는 뜻이 아니다. 구버전 응답처럼 분류가 없으면 기존 출처 기반 처리를 유지한다.
- 한 방송에서 같은 사연(같은 묶음 포함)은 다시 읽지 않는다.
- 온에어가 꺼져 있거나 사연이 떨어지면 서버가 이야기를 지어낸다(`story: null`).

온에어는 같은 PC(localhost)에서만 부를 수 있으므로 AI 서버와 같은 컴퓨터에서 띄운다. 두 서버 모두 기본 포트가 8000이라 온에어는 8001로 띄운다.

```sh
cd community-radio/backend
python -m uvicorn app.main:app --host 127.0.0.1 --port 8001     # 온에어
# ai/.env에 ONAIR_URL=http://127.0.0.1:8001 을 넣고 AI 서버를 띄운다
```

## 직접 시험하기 (키 없이)

```sh
cd ai && .venv/bin/python scripts/fetch_music.py     # 처음 한 번: 실제 곡(CC0) 14개를 music/files/로 받는다(91MB)
.venv/bin/uvicorn main:app --reload                 # 설치는 ai/README.md
.venv/bin/python scripts/radio_preview.py            # 방송 한 편을 받아 앱처럼 이어 붙인 WAV로 저장(귀로 확인용)
RADIO_SCENARIO=scripts/scenarios/rainy-friday-commute.json .venv/bin/python scripts/radio_preview.py
                                                     # 시나리오: 주제·DJ·차량 상태와 운행 중 이벤트(정체, 도착 임박)를 정해진 시각에 보낸다

curl -X POST localhost:8000/radio/start -H 'Content-Type: application/json' \
  -d '{"tripId":"test-1","settings":{"topics":["직장","연애"],"dj":"warm_counsel"},"vehicle":{"remainingMin":12,"destination":"집"}}'
curl "localhost:8000/radio/test-1/segments"
curl "localhost:8000/radio/test-1/segments?after=seg-0002"
curl -X POST localhost:8000/radio/test-1/events -H 'Content-Type: application/json' -d '{"type":"ARRIVING_SOON"}'
curl -o first.wav "localhost:8000/radio/audio/<audioUrl의 파일 이름>"
curl -X POST localhost:8000/radio/test-1/end
```

| 환경변수(`ai/.env`) | 기본값 | 뜻 |
|---|---|---|
| `RADIO_PRODUCER` | `LLM_PROVIDER=gemini`면 `gemini`, 아니면 `mock` | `gemini`: 실제 대본·음성. `mock`: 키 없이 정해진 대본과 임시 소리 |
| `GEMINI_API_KEY_2` | 없음 | (선택) 다른 Google Cloud 프로젝트의 Gemini 키. 무료 한도는 프로젝트마다라, 첫 키가 음성 합성 하루 한도나 대본 요청 제한에 걸리면 이 키로 넘어간다. 같은 프로젝트에서 만든 키는 한도를 같이 써서 소용없다 |
| `RADIO_TTS_CHUNK_CHARS` | `0` | 실제 모드에서 음성 덩어리 최대 글자 수. `0`이면 화자가 바뀔 때만 나눈다. 값을 주면 덩어리가 짧아지지만 음성 합성 요청이 늘어난다 |
| `RADIO_MOCK_TIME_SCALE` | `0.3` | Mock 음성 길이 배율. 1이면 실제 낭독 길이(초당 5자) |
| `RADIO_MOCK_SONG_SEC` | `12` | Mock 곡 길이(초). 실제 곡은 3분 안팎 |
| `RADIO_AUDIO_DIR` | 시스템 임시 폴더 아래 `seatmate-radio` | 음성·곡 파일을 두는 폴더 |
| `RADIO_MUSIC_DIR` | `ai/music` | 곡 목록(`tracks.json`)과 곡 파일(`files/`)이 있는 폴더. 곡 파일은 `scripts/fetch_music.py`로 받는다. 없으면 임시 곡을 쓴다 |
| `ONAIR_URL` | 없음 | 온에어 서버 주소(예: `http://127.0.0.1:8001`). 없으면 사연 코너의 이야기를 서버가 지어낸다 |
| `RADIO_CLOCK_START` | 없음 | 시연 녹음용. 서버 시계를 이 한국 시각(예: `2026-11-06T18:40`)부터 흐르게 한다. "금요일 저녁 퇴근길"처럼 요일·시간대를 정해 둘 때 쓴다 |

## 아직 없는 것

- 넉넉한 음성 합성: **무료 키는 음성 합성이 모델마다 하루 10번**이다(Gemini 오류 메시지로 확인). 짧은 방송 두세 편이면 바닥난다. 바닥나면 `audioUrl: null`로 글자만 간다. 유료 키, 앱의 Pleos TTS, 다른 음성 합성 중 무엇으로 갈지 팀이 정해야 한다.
- 실제 곡: 팀이 AI 음악으로 만들면 곡 목록에 넣는다.
- 사연 피드백: 앱의 좋아요·건너뛰기를 온에어 추천에 돌려주는 경로. 온에어는 같은 PC에서만 부를 수 있어서 앱이 직접 못 부르므로, AI 서버가 대신 전달하는 API가 필요하다.
