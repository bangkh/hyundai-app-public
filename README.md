# 옆자리 (Seatmate)

> 혼자 운전해도, 혼자가 아닌 시간.

동승자가 없거나 졸릴 때 동승자 역할을 해 주는 Pleos Connect 차량용 앱입니다. 차량 데이터로 안전하게 주행 중인지 판단하고, 그런 순간에만 먼저 말을 걸고 대화를 나눕니다.

현대자동차그룹 차량용 앱 개발 공모전 출품작이며, 현재 개발을 시작하는 단계입니다.

## 핵심 아이디어

- **동승자 역할:** 혼자 운전하거나 졸릴 때 대화 상대가 되어 준다.
- **말할 타이밍은 차량 데이터로 정한다:** 착석, 문, 속도, 기어 같은 차량 데이터를 보고 지금 말해도 되는지 판단한다.
- **필요한 기능을 실행한다:** 대화 중에 필요한 기능을 도구 호출(Tool Calling)로 수행한다.

## 기존 서비스와 다른 점

| 서비스 | 성격 | 먼저 말 걸기 | 동승자 유무 인식 | 말하면 안 되는 순간 판단 | 운행 간 기억 |
|---|---|---|---|---|---|
| **옆자리** | 빈 조수석을 채우는 대화 상대 | ○ 안부·대화 | ○ 착석 데이터 | ○ 회전·차선 변경·길 안내·경고 때 침묵 | ○ |
| Gleo AI (현대, Pleos 기본 탑재) | 부르면 명령을 수행하는 비서 | 확인 못 함 | 말한 사람의 좌석 구분 | 언급 없음 | 언급 없음 |
| 에이닷 오토 (SKT, 르노 필랑트) | 정보·업무를 먼저 챙겨 주는 비서 | ○ 일정 기반 목적지, 미세먼지 시 창문 닫기 | 언급 없음 | 언급 없음 | ✕ 한 대화 안에서만 |
| Grok (테슬라) | 성격을 고를 수 있는 대화형 AI | 확인 못 함 | 언급 없음 | 언급 없음 | 언급 없음 |
| 에너자이 | 자동차 회사에 납품하는 온디바이스 음성 비서 기술 | ✕ | 언급 없음 | 언급 없음 | 언급 없음 |

음성으로 공조·창문·내비게이션을 조작하는 기능은 위 서비스 대부분이 이미 제공한다. 옆자리는 기능 실행을 동승자 역할에 필요한 범위로만 쓴다. 예: 졸릴 때 휴게소를 경유지로 추가, 환기.

**차별점**

1. 착석 데이터로 **동승자가 없을 때만** 대화 상대가 된다.
2. 차량 데이터로 **말하면 안 되는 순간을 판단해 침묵**한다.
3. **운행과 운행 사이를 기억**한다. 출근길에 나눈 이야기를 퇴근길 안부로 잇는다.

> Gleo AI는 부르면 오는 비서, 옆자리는 상황을 보고 먼저 말을 거는 동승자.

출처: [Gleo AI](https://www.heraldk.com/article/2026052016554565137) · [에이닷 오토](https://news.sktelecom.com/221639) · [Grok](https://insideevs.com/news/765676/tesla-grok-ai-launch-july/) · [에너자이](https://enerzai.com/ko/resources/blog/%EC%B0%A8%EB%9F%89%EC%9A%A9-%EC%98%A8%EB%94%94%EB%B0%94%EC%9D%B4%EC%8A%A4-%EC%9D%8C%EC%84%B1-ai-%EC%97%90%EC%9D%B4%EC%A0%84%ED%8A%B8-%EC%9A%B4%EC%A0%84-%EA%B2%BD%ED%97%98%EC%9D%84-%ED%98%81%EC%8B%A0%ED%95%98%EB%8B%A4) (2026년 11월 확인. "언급 없음"은 공개 자료에 설명이 없다는 뜻이다.)

## 동작 흐름

**이벤트 감지 → 정책 판단 → 컨텍스트 구성 → LLM 행동 결정 → 실행 → 사용자 피드백**

| 단계 | 내용 | 담당 |
|---|---|---|
| 이벤트 감지 | 차량 데이터(착석, 문, 속도·기어 등)를 표준 이벤트로 바꾼다. 예: `PASSENGER_BOARDED` | A |
| 정책 판단 | 이벤트 정책 엔진이 지금 말해도 되는 상황인지 결정한다. | D |
| 컨텍스트 구성 | 차량 상황, 대화 맥락, 사용자 취향을 모은다. | B |
| LLM 행동 결정 | `speak`, `silent`, `ask_permission` 중 하나를 고른다. | B |
| 실행 | 음성으로 말하고 화면에 표시한다. | C |
| 사용자 피드백 | 사용자 응답을 다음 대화와 취향 저장에 반영한다. | B |

화면에는 평소 작은 상태 카드만 보이고, 필요할 때만 대화가 열린다.

## 기술 스택

| 영역 | 사용 기술 |
|---|---|
| 차량 앱 | Kotlin + Jetpack Compose |
| 차량 연동 | Pleos Vehicle SDK |
| 음성 입출력 | Pleos SpeechToText · TextToSpeech SDK |
| AI 서버 | Python + FastAPI (`ai/`) |
| LLM | Gemini API (대화: 3.5 Flash-Lite, 운행 요약·기억: 3.6 Flash) |
| 에이전트 | Python으로 직접 작성한 상태 머신 + Tool Calling |
| 데이터 저장 | 로컬 우선, 필요하면 Supabase |
| 테스트 | Pleos Emulator + Virtual Console + Mock Events |

- 차량 앱은 Kotlin 네이티브로 만든다. 공식 개발 환경이 Java/Kotlin 기반이고 Android API 28 이상이며, 차량 SDK와 음성 기능을 구현하기에 유리하다.
- 에이전트 프레임워크(LangGraph, 멀티 에이전트 등)는 쓰지 않는다. 직접 작성한 상태 머신으로 충분하다.

## 역할 분담

일정 기준: D1 = 11/4(시작일), D3 = 11/6, D7 = 11/10. 공모전 접수 마감은 11/15.

| 역할 | 기술 | 맡는 일 | D3(11/6)까지 산출물 |
|---|---|---|---|
| **A** 차량 SDK / Android 시스템 | Kotlin, Pleos SDK, Android Automotive | 착석(Seat Occupancy), 문, 속도·기어 등 차량 데이터를 읽어 표준 이벤트로 변환 | 에뮬레이터에서 탑승자를 추가하면 `PASSENGER_BOARDED` 이벤트 발생. 차량 API 실패에 대비한 Mock Provider |
| **B** LLM / 에이전트 백엔드 | Python, FastAPI, LLM API | 대화 생성, 사용자 취향 저장, 에이전트 행동 결정, LLM 도구 호출. 차량 상황과 대화 맥락을 LLM에 전달하고 구조화된 응답을 돌려주는 서버 | 차량 상태 JSON을 보내면 `speak` / `silent` / `ask_permission` 중 하나를 반환하는 API. 사용자 응답을 반영한 2~3턴 대화 |
| **C** 차량 UI / 음성 인터페이스 | Kotlin, Jetpack Compose, STT/TTS SDK | 운전자에게 보이는 화면과 음성 상호작용 | 에뮬레이터에서 실행되는 차량용 UI, 음성 출력, 버튼이나 명시적인 음성 입력으로 시작하는 대화 |
| **D** 에이전트 오케스트레이션 / 통합 / 시연 | 상태 머신, 이벤트 정책, 테스트, DevOps | A·B·C 연결. 말해도 되는 상황을 정하는 이벤트 정책 엔진, Mock 시나리오, 통합 테스트. D7(11/10) 이후 데모 영상과 기획서 주도 | 이벤트 정책 엔진, 시나리오 테스트 하네스, 첫 통합 테스트 |

## 실행 방법

```
app/   Kotlin 차량 앱 (Jetpack Compose, Pleos Vehicle·NaviHelper SDK)
ai/    Python AI 서버 (FastAPI). 차량 상태 JSON → speak / silent / ask_permission
```

준비물: JDK 17, Android SDK(platform 36, build-tools 35), Python 3.11 이상. SDK 경로는 `local.properties`의 `sdk.dir`에 적는다(커밋하지 않는다). 처음 설치하는 방법은 [Pleos 개발 참고 → 에뮬레이터](docs/pleos-notes.md#에뮬레이터)에 있다.

**차량 앱**

```powershell
.\gradlew.bat :app:assembleDebug
adb install -r app\build\outputs\apk\debug\app-debug.apk
adb shell pm grant --user current kr.seatmate.app android.car.permission.CAR_SPEED
adb shell am start --user current -n kr.seatmate.app/.MainActivity
```

Virtual Console: `adb forward tcp:8088 tcp:8088`을 실행한 뒤 브라우저에서 `http://127.0.0.1:8088/`을 연다.

**AI 서버**

```powershell
cd ai
python -m venv .venv
.venv\Scripts\pip install -r requirements-dev.txt
Copy-Item .env.example .env      # Gemini 키를 넣거나, 비워 두면 Mock 모드
.venv\Scripts\uvicorn main:app --reload
```

`GET /health`, `POST /trip/start`, `POST /decide`, `POST /trip/end`. 요청·응답 형식은 [API 계약](docs/api-contract.md), 설정·구조·테스트는 [ai/README.md](ai/README.md)에 있다.

공모전 제출 규격: release APK를 `apk/팀명_앱이름_release.apk`로 넣는다. 용량이 크면 GitHub Releases에 올리고 링크를 적는다.

## 참고 문서

- [앱 ↔ AI 서버 API 계약](docs/api-contract.md): 운행 시작, 대화 한 턴, 운행 끝의 요청·응답 형식(팀 합의 전 초안)
- [AI 서버 배포](ai/deploy/README.md): 네이버 클라우드 서버에 Docker로 띄우는 순서
- [Pleos 개발 참고](docs/pleos-notes.md): SDK 문서, Maven 저장소, 에뮬레이터 설정, AAOS 권한 주의점, 다시 쓸 수 있는 이전 코드 위치
