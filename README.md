# 사담

> 청취자는 나 한 명. 차 안의 사적인 라디오.

**내 관심사와 지금 내 운행에 맞춰 AI DJ가 나 한 사람에게만 말을 거는, 20~30대를 위한 차 안의 사적인 라디오입니다.**

현대자동차그룹 차량용 앱 개발 공모전 출품작이며, Pleos Connect에서 동작하는 차량용 앱과 AI 방송 서버로 이루어져 있습니다. 이름 '사담(私談)'은 나와 DJ가 나누는 사적인 이야기라는 뜻입니다.

## 무엇을 하나요

- **내 취향으로 짜는 방송:** 관심사 11개 중 고른 주제로 사연과 토크를 채우고, DJ는 차분한 1인 DJ와 주고받는 2인 DJ 중에서 고릅니다. 곡은 날씨와 시간대에 맞춰 고릅니다.
- **나에게만 하는 말:** DJ는 "여러분"처럼 여럿을 부르지 않고 한 사람에게 말합니다. 남은 시간, 지나는 동네, 막히는 길처럼 지금 나만 겪는 상황을 말에 담고, 코너마다 앞 코너를 이어 받습니다.
- **지금 내 운행에 맞춘 편성:** 목적지까지 남은 시간으로 오프닝·사연·토크·음악·클로징을 편성하고 도착 직전에 끝맺습니다. 각 멘트는 나가기 약 90초 전에 그 순간의 차량 상황으로 만듭니다.
- **사적인 시간을 지키는 방송:** 동승자가 타면 함께 듣는 분위기로 바꾸고 사적인 주제를 줄입니다. 정확한 위치(위도·경도)는 서버로 보내지 않습니다.
- **운전이 먼저인 재생:** 방향지시등이나 안내 지점에서는 멘트만 잠시 멈추고, 급제동·경고등·후진 때는 소리를 모두 멈춥니다. 이 판단은 서버가 아니라 차 안의 앱이 합니다.

## 구성

| 구성 | 폴더 | 하는 일 |
|---|---|---|
| 차량 앱 | `app/` | Kotlin, Jetpack Compose. 차량·내비 신호를 이벤트로 바꾸고, 서버에서 받은 멘트와 곡을 차례로 재생합니다. 재생 판단(멈춤·대기·음소거)은 앱 안에서 합니다. |
| AI 방송 서버 | `ai/` | Python, FastAPI. 편성, 멘트 직전 생성(Gemini), DJ 음성 합성을 합니다. 키가 없으면 Mock으로 동작합니다. |
| 사연 서비스 '온에어' | `community-radio/` | 사연을 모으고 관심사·수위 필터와 비속어 순화를 거쳐 방송용 목록을 줍니다. |
| 문서 | `docs/` | API 형식, 실행 안내, Pleos 메모 |

내부 코드명은 `seatmate`입니다(패키지 `kr.seatmate.app`, 서버 패키지 `ai/seatmate`).

## 사용한 Pleos SDK와 API

| SDK·API | 쓰는 신호 | 방송에서의 쓰임 |
|---|---|---|
| Vehicle SDK 2.3.2 | 좌석 착석, 문 | 동승자가 타면 함께 듣는 분위기, 사적인 주제 줄이기 |
| | 방향지시등 | 멘트 잠시 대기 |
| | 경고등 | 소리 모두 멈춤 |
| | 와이퍼 | 비 오는 날 이야기와 선곡 |
| | 주행 시간 | 오래 운전하면 쉬어 가기 권유 |
| 차량 속성 API(CarPropertyManager) | 속도, 기어 | 급제동·후진 때 소리 멈춤, 멈춰 있을 때만 설정 변경 |
| | 바깥 기온 | 멘트 속 날씨 묘사 |
| NaviHelper SDK 3.0.5 | 목적지, 남은 시간·거리 | 방송 길이와 클로징 시점 |
| | 턴바이턴 안내 지점 | 안내 직전 멘트 대기 |
| | 경로 정체 | 정체 언급, 코너 추가 |

DJ 음성은 서버에서 합성하고, 실패하면 앱이 기기의 TTS(Android)로 대본을 읽습니다. 듣기 전용 방송이라 음성 인식(STT)은 쓰지 않습니다.

## 실행 방법

키 없이 Mock으로 끝까지 돌려 볼 수 있습니다. 아래는 macOS·Linux 기준이고, Windows PowerShell 명령은 [Android 연결 안내](docs/radio-android-run.md)에 있습니다.

**1. 사연 서비스(온에어)** · 선택. 띄우지 않으면 서버가 사연 코너의 이야기를 직접 만듭니다.

```bash
cd community-radio/backend
python3.11 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8001
```

**2. AI 방송 서버** · Python 3.11 이상

```bash
cd ai
python3.11 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
cp .env.example .env                    # 그대로 두면 Mock 모드
.venv/bin/python scripts/fetch_music.py # CC0 곡 받기. 안 받으면 임시 곡이 나갑니다
RADIO_PRODUCER=mock ONAIR_URL=http://127.0.0.1:8001 APP_TOKEN=local-radio-demo \
  .venv/bin/uvicorn main:app --host 0.0.0.0 --port 8000
curl http://127.0.0.1:8000/health
```

**3. 앱**

1. Pleos Connect 에뮬레이터를 띄웁니다(아래 테스트 환경 참고).
2. APK를 설치하거나(`adb install <APK 경로>`) Android Studio에서 `app` 모듈을 실행합니다.
3. 앱에서 AI 서버 주소 `http://10.0.2.2:8000`과 토큰 `local-radio-demo`를 입력합니다. 에뮬레이터에서 개발 PC의 localhost는 `10.0.2.2`입니다.
4. 주제와 DJ를 고르고, 주차하거나 멈춘 상태에서 `라디오 시작`을 누릅니다.
5. `Mock` 스위치를 켜고 `경로 시작`, `D · 60km/h`, `정체 발생`, `도착 5분 전`, `급제동`, `후진`으로 운행 상황을 바꿔 봅니다.

**실제 대본과 음성으로 듣기** · `ai/.env`에 `RADIO_PRODUCER=gemini`와 Gemini API 키를 넣고 서버를 다시 띄웁니다. 키는 서버에만 두고 APK나 저장소에 넣지 않습니다.

## 테스트 환경

| 항목 | 내용 |
|---|---|
| 에뮬레이터 | Pleos Connect 시스템 이미지(Android API 34, Automotive x86_64), 기기 프로필 `Pleos_Connect_v2_0`, RAM 4GB, 콜드 부팅. 이미지 버전: [확인 필요] |
| 화면 | 가로 고정. 화면 규격: [확인 필요] |
| 앱 | minSdk 28, targetSdk 34, compileSdk 36, Kotlin, Jetpack Compose, JDK 17 |
| 서버 | Python 3.11 이상, FastAPI |
| 권한 | 인터넷, 차량 속도·파워트레인, Pleos 좌석·문·조명·주행·안전·에너지·내비 경로. 에뮬레이터에서 속도 권한은 `adb shell pm grant --user current kr.seatmate.app android.car.permission.CAR_SPEED`로 줍니다 |
| 네트워크 | debug 빌드만 HTTP(로컬 서버)를 허용합니다. release 빌드는 HTTPS 서버 주소가 필요합니다 |

에뮬레이터 설치 방법은 [Pleos 메모](docs/pleos-notes.md)에 있습니다.

## APK

- release: `apk/[팀명]_사담_release.apk`
- debug: GitHub Actions `Radio checks`의 `pleos-radio-debug` 아티팩트

## 테스트

```bash
cd ai && .venv/bin/python -m pytest -q
```

PR마다 GitHub Actions `Radio checks`가 AI 서버 테스트, 온에어 필터 테스트, 웹 테스트, Android 빌드와 단위 테스트를 돌립니다.

## 콘텐츠와 개인정보

- 곡은 CC0 음원을 씁니다. 목록과 출처는 [ai/music](ai/music/README.md)에 있습니다.
- DJ는 합성 음성이며, 실존 진행자의 이름이나 목소리를 쓰지 않습니다.
- 정확한 위치는 서버로 보내지 않고 동네 이름만 보냅니다. 대본 생성에도 위도·경도를 넘기지 않습니다.

## 문서

- [라디오 API](docs/radio-api.md): 방송 시작, 조각 조회, 차량 이벤트, 종료
- [Android 연결 안내](docs/radio-android-run.md): Windows 실행 명령, 기술 사항과 한계
- [라디오 설계](ai/docs/radio-plan.md): 편성, 멘트 직전 생성, 대본 검사
- [AI 서버](ai/README.md), [온에어](community-radio/README.md)
