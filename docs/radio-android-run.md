# 개인화 라디오 Android 연결 및 검증 (2026-11-14)

## 실행 환경

- Android 앱: `app/` (Kotlin/Compose), 개발 중 UI에 차량 상태와 라디오 조작을 함께 표시.
- AI 서버: `ai/` (FastAPI), 온에어 사연: `community-radio/backend/` (FastAPI).
- `main`에 라디오 기능 브랜치 병합 완료 이후의 코드 기준. 실제 Pleos 차량 SDK 작동 여부와 Android 오디오 포커스는 에뮬레이터 또는 실차로 추가 확인해야 함.
- 테스트 계정 또는 개발 전용 `APP_TOKEN` 사용. 앱 화면 입력 토큰은 저장하지 않으며 로그에도 기록하지 않음.

## Windows 개발 PC에서 서버 실행

PowerShell 창 1 — 온에어 사연 API:

```powershell
cd community-radio/backend
py -3.11 -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python -m uvicorn app.main:app --host 127.0.0.1 --port 8001
```

PowerShell 창 2 — AI 서버(외부 LLM 키 없이 Mock 시연):

```powershell
cd ai
py -3.11 -m venv .venv
.venv\Scripts\python -m pip install -r requirements-dev.txt
$env:RADIO_PRODUCER="mock"
$env:ONAIR_URL="http://127.0.0.1:8001"
$env:APP_TOKEN="local-radio-demo"
.venv\Scripts\python -m uvicorn main:app --host 0.0.0.0 --port 8000
```

## Android 앱

1. GitHub Actions의 `Radio checks`에서 `android` job이 성공했다면 `pleos-radio-debug` 아티팩트의 디버그 APK를 에뮬레이터에 설치하거나, Android Studio에서 `app` 모듈을 실행.
2. Android Emulator는 개발 PC의 localhost에 접근할 때 `http://10.0.2.2:8000` 사용. **HTTPS가 아닌 HTTP는 debug 빌드에서만 허용**. 실차 테스트는 접근 가능한 HTTPS 주소를 사용해야 함.
3. 앱에서 `AI 서버 주소`, `토큰`(`local-radio-demo`) 입력.
4. `Mock` 스위치를 켜고, `경로 시작`, `D · 60km/h`, `정체 발생`, `도착 5분 전` 등을 시연. 안전을 위해 실제 주행 중에는 앱 설정과 DJ/주제 변경을 차단.
5. 주제(11개), DJ(1인/2인) 선택 후 **주차 또는 정차 상태**에서 `라디오 시작` 누르기. 시그널, 멘트, 곡 순서대로 재생되는지 확인.
6. `급제동`, `경고등`, `P`, `후진` 등의 신호를 바꾸고 재생 제어 동작을 확인. 시작되지 않은 곡은 URL을 받아 로컬 파일로 다운로드한 후 MediaPlayer로 재생. 음원 파일이 없으면 Android 기기 한국어 TTS로 대체(선택된 DJ 음색은 보장되지 않음).
7. `종료`를 누르면 서버 방송 종료 API 호출, 로컬 오디오·캐시 파일 정리.

## 기술 사항 및 한계

- `RadioApi.kt`: Bearer 인증으로 방송 시작/조각/이벤트/종료 API 및 음원 다운로드. URL은 HTTPS 또는 로컬 시뮬레이터 HTTP만 허용.
- `VehicleRadioController.kt`: 방송 조각 큐, 오디오 포커스, 로컬 `RadioPolicyState` 평가. 위험 신호 발생 시 서버 왕복과 무관하게 재생 중단. HOLD 중 플레이어 위치 유지. Android TTS fallback은 일시정지 시 현재 문장 처음부터 재시작할 수 있음.
- `RadioPolicyState`: 차량 상태/이벤트 기반 `PLAY`, `HOLD`, `MUTE`, `SKIP`, `OFF_AIR`. 문서의 기준(300ms 중단 등)은 에뮬레이터/실차에서 측정해야 검증 가능.
- `positionSec`: 실재생 시간만 서버에 전달, HOLD/MUTE 시 시간 증가 제외. 서버 재생 타임라인은 약 2초 간격으로 조회해 갱신.
- 온에어 프로필과 평점은 **로컬 데모의 전역 상태**임. 개인별 인증·설정 격리 구현 전에는 여러 차량/사용자의 공유 서버에 배포하지 말 것.
- 온라인 TTS/Gemini를 실제로 이용하려면 `ai/.env.example`을 참고해 개발용 키를 서버에만 저장. 키를 APK·저장소에 넣지 말 것.
- 내비·통화 오디오 포커스, 실제 경고등·Pleos SDK 신호, 주행 중 조작 정책, 차량 하드웨어 반응시간은 현장 검증이 필요함.

## CI 자동 검증

GitHub Actions `Radio checks`:
- AI 서버: pytest, Ruff lint, format
- 온에어: pytest 및 웹 Vitest/build
- Android: `./gradlew :app:testDebugUnitTest :app:assembleDebug --no-daemon --stacktrace`
- 성공한 Android job의 `pleos-radio-debug` 아티팩트에서 APK를 확인할 수 있음

자동 검증은 APK가 빌드되고 Mock 계약이 일관적인지 확인하지만, **실차 주행 안전 테스트를 대체하지 않음**.
