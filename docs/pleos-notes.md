# Pleos 개발 참고

이전 프로젝트에서 조사한 내용 가운데 이번 프로젝트에도 쓸 수 있는 것만 남겼다. 공식 문서 확인일: 2026-11-02 ~ 11-03.

## SDK

Pleos Connect는 Android Automotive OS(AAOS) 기반이다. 앱은 Android 프로젝트(Java/Kotlin, API 28 이상)로 만든다.

| SDK | 문서 |
|---|---|
| 전체 개요 | https://document.pleos.ai/docs/pleos-only/connect-sdk-pleos/ |
| Vehicle | https://document.pleos.ai/docs/pleos-only/connect-sdk-pleos/Vehicle/intro |
| NaviHelper | https://document.pleos.ai/docs/pleos-only/connect-sdk-pleos/NaviHelper/intro |
| TextToSpeech | https://document.pleos.ai/docs/pleos-only/connect-sdk-pleos/TextToSpeech/intro |
| SpeechToText | https://document.pleos.ai/docs/pleos-only/connect-sdk-pleos/SpeechToText/intro |
| FusedLocation | https://document.pleos.ai/docs/pleos-only/connect-sdk-pleos/FusedLocation/intro |

- Maven 저장소: `https://nexus-playground.pleos.ai/repository/maven-releases/`
- 이전에 쓴 의존성: `ai.pleos.playground:Vehicle:2.3.2`, `ai.pleos.playground:NaviHelper:3.0.5`. TTS·STT 버전은 SDK 문서에서 확인한다.
- 프로젝트 설정: https://document.pleos.ai/docs/pleos-only/connect-sdk-pleos/Vehicle/project-setup
- 초기화·해제: https://document.pleos.ai/docs/pleos-only/connect-sdk-pleos/Vehicle/obtain-domain-object
- 차량 통신은 IPC라서 조회·설정 결과가 `onComplete`·`onFailed` 콜백으로 온다. `release()`는 콜백이 끝난 뒤에 호출한다.
- 기능 지원 여부는 차종마다 다르다. 도메인마다 `checkXXXCapabilities`로 먼저 확인한다. SDK를 가져오거나 초기화한 것만으로 기능 지원이 보장되지 않는다.
- 차종 이름으로 분기하지 말라고 공식 가이드에 적혀 있다.

## 에뮬레이터

공식 안내: https://document.pleos.ai/docs/connect/guide/getting-started/application-development/setup-connect-sdk-emulator

1. Android Studio → SDK Manager → SDK Update Sites에 아래 주소를 등록한다.
   `https://nexus-playground.pleos.ai/repository/raw-releases/connect-avd/2.x/crp-sys-img.xml`
2. API 34의 Pleos Connect 이미지를 설치하고 Automotive AVD를 만든다. 공식 권장은 RAM 4GB, Cold boot.
3. Virtual Console에서 기어(P/D)와 속도를 바꿀 수 있다.
4. 속도 권한은 adb로 줄 수 있다.
   `adb shell pm grant --user current <패키지명> android.car.permission.CAR_SPEED`

**Android Studio 없이 명령줄로 설치하기** (2026-11-04 Windows에서 확인)

1. [command-line tools](https://developer.android.com/studio#command-tools)를 `%LOCALAPPDATA%\Android\Sdk\cmdline-tools\latest`에 푼다.
2. `sdkmanager --licenses` 후 `sdkmanager platform-tools emulator platforms/android-36 build-tools/35.0.0`. 새 버전은 패키지 이름을 `;` 대신 `/`로 쓴다.
3. 위 XML에 적힌 `crp_car_emulator.zip`(4.1GB, SHA-1 `b4f858d5bcc6c71506d7edfc872bcb9e5a11acaa`)을 받아 `Sdk\system-images\android-34\pleos_car_emulator\x86_64`에 푼다(압축 해제 후 약 18GB).
4. `avdmanager create avd -n Pleos -k "system-images;android-34;android-automotive;x86_64" -d Pleos_Connect_v2_0`. 패키지 ID는 이미지의 `source.properties` 기준이라 폴더 이름과 다르다.
5. `~\.android\avd\Pleos.avd\config.ini`에서 `hw.ramSize=4096`, `hw.gpu.enabled=yes`, `hw.gpu.mode=host`로 바꾼다.
6. `emulator -avd Pleos -no-snapshot`으로 콜드 부팅한다.

**Virtual Console HTTP API** (`adb forward tcp:8088 tcp:8088` 후 `http://127.0.0.1:8088/`): 쓰기는 브라우저 세션 heartbeat(`POST /browser/session?client=...`, 1초마다)가 있어야 받아 준다. 없으면 `{"error":"emulator_inactive"}`. 제어 목록은 `GET /vehicle/catalog`에 있다. 좌석 점유(`PUT /vehicle/seat?kind=occupied&area=passenger&value=true`), 도어(`/vehicle/body?door_fr=true`), 방향지시등(`/vehicle/turn-signal?mode=BlinkRight`), 기어(`/vehicle/gear?gear=Drive`), 속도(`/vehicle/controls?speed_kph=60`)를 바꿀 수 있다. 예시는 `scripts/vc-scenario.sh`, 결과는 [차량 이벤트](vehicle-events.md).

이전에 이어달림 앱으로 공식 이미지 2.1.0에서 설치·실행, 차량 연결, P단·정차 신호 수신까지 확인했다.

## AAOS 연동 주의

- 공조 속성(`HVAC_RECIRC_ON`, `HVAC_DEFROSTER` 등)을 쓰는 데 필요한 AAOS 권한은 Signature/Privileged다. 일반 앱은 manifest에 선언해도 쓸 수 없다. 공조를 제어하려면 Pleos Vehicle SDK의 HVAC 도메인을 승인받은 범위에서 쓴다.
- 속도·주차·주행 중 화면 제한(UX Restrictions) 상태를 확인할 수 없으면 안전한 정차로 가정하지 않는다.
- 참고: [Car](https://developer.android.com/reference/android/car/Car), [CarPropertyManager](https://developer.android.com/reference/android/car/hardware/property/CarPropertyManager), [VehiclePropertyIds](https://developer.android.com/reference/android/car/VehiclePropertyIds)

## 다시 쓸 수 있는 코드

`codex/pleos-driver-relay` 브랜치의 `relay-pleos/` 폴더에 있다. 에뮬레이터에서 동작을 확인한 Kotlin + Jetpack Compose 네이티브 앱이다.

- `app/src/main/java/kr/codriver/app/platform/PleosSource.kt`: Vehicle SDK(기어·누적거리), AAOS 속도, NaviHelper(경로·목적지·회전 안내) 연동
- `app/src/main/java/kr/codriver/app/RecordingService.kt`: 주행 중 차량 신호를 계속 받는 포그라운드 서비스
- Gradle Wrapper 8.14.3, AGP 8.11.0, Kotlin 2.1.20, compileSdk 36 / minSdk 28 / targetSdk 34 설정
