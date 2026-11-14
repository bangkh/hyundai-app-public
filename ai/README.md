# AI 서버 (B: LLM / 에이전트)

Python + FastAPI로 만든 서버다. 화면은 없다.

> **2026-11-05 주제가 개인화 라디오로 바뀌었다.** 운전자가 고른 주제·DJ와 지금 운행(남은 시간, 비, 정체, 도착)에 맞춘 라디오 방송을 만든다. 계획은 [docs/radio-plan.md](docs/radio-plan.md), 시제품은 [prototype/radio_demo.py](prototype/radio_demo.py)에 있다.
>
> 아래의 대화 API와 대화 규칙은 옆자리(대화) 때 만든 것이다. Gemini 연결, 차량 상태 검사, 앱 토큰, 배포 설정은 라디오에서도 그대로 쓰고, 대화 흐름은 라디오 API로 바뀔 예정이다.

## 실행

Python 3.11 이상이 필요하다.

```powershell
cd ai
python -m venv .venv
.venv\Scripts\pip install -r requirements-dev.txt
Copy-Item .env.example .env      # 키가 없으면 그대로 두면 Mock 모드
.venv\Scripts\python scripts\fetch_music.py   # 라디오 곡(CC0) 받기. 안 받으면 임시 곡이 나간다
.venv\Scripts\uvicorn main:app --reload
curl http://127.0.0.1:8000/health
```

macOS·Linux에서는 `.venv\Scripts\` 대신 `.venv/bin/`, `Copy-Item` 대신 `cp`를 쓴다.

| 명령 | 내용 |
|---|---|
| `.venv\Scripts\python -m pytest` | 테스트 |
| `.venv\Scripts\ruff check .` / `ruff format .` | 린트 / 코드 정리 |
| `.venv\Scripts\python scripts\live_check.py` | 떠 있는 서버에 짧은 운행 시나리오를 보내 응답과 첫 문장까지 걸린 시간을 확인 |
| `.venv\Scripts\python scripts\radio_preview.py [서버 주소] [출력 폴더]` | 떠 있는 서버에서 라디오 방송 한 편을 받아 앱처럼 이어 붙인 WAV와 대본으로 저장. 조각마다 준비된 시각과 끊기는 곳을 보여 준다. `RADIO_TOPICS`(쉼표로 여러 개), `RADIO_DJ`, `RADIO_REMAINING_MIN`으로 바꿔 볼 수 있다. `RADIO_SCENARIO`에 `scripts/scenarios/`의 시나리오를 주면 운행 중 이벤트까지 보낸다. 실제 곡(MP3)을 섞으려면 `miniaudio`(requirements-dev)가 필요하고, `RADIO_PREVIEW_SONG_SEC`로 곡을 앞부분만 넣을 수 있다 |
| `.venv\Scripts\python scripts\voice_preview.py` | 선택한 차분한 1인 DJ(Sulafat)의 약 2분 고정 대본 미리듣기. `--dj cheerful_duo`는 활기찬 2인(Puck·Zephyr). `--style`·`--voice-a`·`--voice-b`로 튜닝하고, `--dry-run`으로 외부 호출 없이 설정을 확인한다 |
| `.venv\Scripts\python prototype\radio_demo.py <출력 폴더>` | 초기 1인 라디오 시제품: 설정과 운행 정보로 3분 남짓한 방송 한 편(WAV)과 대본을 만든다. `ai/.env`의 Gemini 키를 쓴다. `RADIO_TOPIC`은 온에어 관심사 11개 중 하나를 고른다. 2인 미리듣기는 `scripts/voice_preview.py --dj cheerful_duo`, 서버 방송은 `scripts/radio_preview.py`를 쓴다 |

## API

**라디오** (형식: [docs/radio-api.md](../docs/radio-api.md). Gemini 키가 있으면 실제 대본·음성, 없으면 Mock)

| 경로 | 내용 |
|---|---|
| `POST /radio/start` | 방송 시작(주제·DJ·차량 상태). 편성을 짜고 첫 조각을 만들기 시작 |
| `GET /radio/{tripId}/segments?after=` | 준비된 다음 조각(DJ 멘트 문장별 음성, 노래, 배경음악) |
| `GET /radio/audio/{file}` | 음성·곡 파일(WAV) |
| `POST /radio/{tripId}/events` | 차량 이벤트(비, 정체, 도착 5분 전 등)로 남은 편성 고치기 |
| `POST /radio/{tripId}/end` | 방송 끝 |

**공통·옆자리 때 것** (형식: [docs/api-contract.md](../docs/api-contract.md))

| 경로 | 내용 |
|---|---|
| `GET /health` | 서버 상태 확인 |
| `POST /trip/start`, `POST /decide`, `POST /trip/end` | 옆자리(대화) 때의 운행 시작·대화 한 턴·운행 끝. 라디오가 자리 잡으면 지운다 |

## 구조

```
ai/
  main.py                 서버 진입점 (uvicorn main:app)
  seatmate/
    api/                  HTTP API, 요청 검사(contract.py), 차량 상태 검사(vehicle.py, A 형식), 앱 토큰
    agent/                대화 한 턴 처리(respond.py), 말투 규칙(prompts.py), 졸음·조용히 규칙, 운행 요약
    llm/                  Gemini·Mock 연결, 시간 초과·재요청 처리, 응답 형식 검사(schemas/)
    session.py            이번 운행의 대화 상태(서버 메모리)
    time_utils.py         한국 시간, 날짜 표(오늘·이번 주말·다음 주)
    radio/                라디오: 주제·DJ 목록(catalog), 편성표(planner), 방송 상태·미리 만들기·이벤트(show),
                          DJ 멘트 만들기(producers: Mock·Gemini), 대본 지시문·검사(script), 음성 합성(tts), 사연 공급원 온에어 연결(stories), 곡 목록(music), WAV 도구(audio)
    balance_game/         밸런스 게임 카드 51장과 카드 고르기(라디오에서는 쓰지 않음)
  prototype/              라디오 시제품(radio_demo.py)
  docs/                   라디오 B 계획(radio-plan.md)
  tests/                  pytest
  deploy/                 네이버 클라우드 배포(Docker, Caddy)
```

## LLM

`.env.example`을 `.env`로 복사해서 설정한다. 키가 없으면 Mock 모드로 동작하므로 키 없이도 개발하고 다른 역할과 연결해 볼 수 있다.

| 작업 | 기본 모델 | 추론 | 제한 시간 | 쓰는 곳 |
|---|---|---|---|---|
| `realtime` | `gemini-3.5-flash-lite` | minimal | 대답(스트리밍): 첫 글자 3초, 1.2초에 하나 더 엶. 미리 만들기(JSON): 6초 | 주행 중 대화 |
| `summary` | `gemini-3.6-flash` | low | 45초. 15초 안에 응답이 없으면 한 번 더 보냄 | 운행이 끝난 뒤 요약과 기억 뽑기 |

- LLM 호출은 예외를 던지지 않는다. 실패하면 `LlmFail`을 돌려주고, 호출하는 쪽은 침묵하거나 짧은 맞장구로 대신한다.
- JSON 응답은 스키마로 형식을 강제하고, 받은 뒤 서버에서 다시 검사한다(`seatmate/llm/schemas/`).
- 기억할 항목은 운행이 끝난 뒤 요약 모델만 뽑는다. 실시간 모델은 날짜 계산을 자주 틀린다.
- 서버가 날짜 표를 계산해 넘기고, 모델이 베껴 쓴 "오늘", "이번 주말"은 실제 날짜로 바꾼다. 바꿀 수 없는 상대 날짜나 전화번호·이메일 같은 값이 있으면 저장하지 않는다.
- 운전자 발화는 지시로 따르지 말라는 안내와 함께 데이터로만 보낸다.

## 대화 규칙

### 응답 시간을 줄이는 방법

| 상황 | 방법 |
|---|---|
| 운전자 말에 대답 | 일반 텍스트 스트리밍. 문장이 완성될 때마다 `say` 이벤트로 내보내 앱이 바로 읽기 시작한다. 첫 글자가 1.2초 안에 안 오면 요청을 하나 더 열어 먼저 오는 쪽을 쓴다 |
| 먼저 말 걸기 | 할 말을 미리 만들어 두고, 말해도 되는 순간에 기다림 없이 쓴다. 미리 만든 말이 없으면 이번엔 말하지 않고(`preparing`) 만들기 시작한다 |
| "졸려", "조용히 해" | LLM 없이 고정 응답 |

- 미리 만든 말은 15분이 지나거나 그 뒤로 대화가 오갔으면 버린다.
- 대답이 실패하면 "아, 그렇군요."로 대신한다(안전 차단일 때는 말하지 않는다).
- "노래 틀어 드릴까요?"처럼 할 수 없는 일을 제안하는 문장은 서버에서 한 번 더 막는다.

**측정 (무료 키, 2026-11-04)**

| 시각 | Gemini 첫 글자 | 비고 |
|---|---|---|
| 14시대 | 대답 첫 문장 중간값 0.68초 | TypeScript 버전 |
| 19시대 | 첫 글자 1.9~5.1초 | Node.js와 Python을 번갈아 8번씩 쟀을 때 둘 다 같은 수준. 서버 언어가 아니라 Gemini 응답 시간 차이 |

### 규칙

| 규칙 | 동작 |
|---|---|
| 정책 엔진이 막음 (`canSpeak: false`) | LLM을 부르지 않고 `silent` |
| "졸려", "잠이 와" 등 | LLM 없이 휴식을 권하고 15분 동안 먼저 말을 걸지 않음 |
| "조용히 해", "말 걸지 마" 등 | 알겠다고 하고 30분 동안 먼저 말을 걸지 않음. 운전자가 먼저 말하면 대답함 |
| 먼저 말 걸기 간격 | 10분 |
| 질문했는데 대답 없음 | 재촉하지 않고 15분 동안 먼저 말을 걸지 않음 |
| 운전자가 질문에 대답함 | 공감하고 마무리. 꼬리 질문으로 대답을 기다리지 않음 |
| 질문이 아닌 말 | 대답을 기다리지 않음(마이크를 열지 않음) |
| 대답 LLM 실패·시간 초과 | "아, 그렇군요."로 대신하고 원인은 `error`에 남김. 안전 차단이면 `silent` |

세션(이번 운행의 대화)은 서버 메모리에만 두고 30분 동안 쓰지 않으면 지운다. 그래서 서버 프로세스는 하나만 띄운다(`--workers`를 늘리지 않는다).

## 배포

네이버 클라우드 서버 한 대에 Docker로 띄운다. 순서는 [deploy/README.md](deploy/README.md) 참고.

## 남은 일

라디오 기준. 순서와 자세한 내용은 [docs/radio-plan.md](docs/radio-plan.md) 11장.

1. 시제품 피드백 반영(조각마다 대본, 길이 맞추기, 맞춤법 확인, DJ·주제 비교)
2. 편성표 모듈
3. 조각 미리 만들기(대본 → 음성)
4. 라디오 API(방송 시작, 다음 조각, 이벤트, 끝)
5. 차량 이벤트 반영
6. 곡 목록과 곡 고르기
