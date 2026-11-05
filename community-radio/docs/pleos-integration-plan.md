# Pleos / AAOS 이식 상태

검토일: 2026-11-05. 현재 차량 연결이나 APK 실행을 완료하지 않았음.

## 준비한 코드

`vehicle-app`은 별도 Gradle 프로젝트임. Kotlin, ExoPlayer, MediaLibraryService, MediaLibrarySession을 사용한 미디어 서비스 뼈대를 제공함. 차량 미디어 호스트의 탐색 루트 및 로컬 아이템 제공, ID 기반 아이템 해석, 기본 오디오 포커스 처리와 noisy 이벤트 처리를 작성함. 임의 클라이언트 URI를 그대로 재생하지 않음.

동봉 WAV는 직접 생성한 2초 신호음으로 한국어 사연이 아님. 미디어 제목에도 연결 확인용이라고 명시함. 브라우저 TTS는 음성 파일 URL을 반환하지 않으므로 차량 앱의 실제 사연 소스로 바로 사용할 수 없음. 서버 TTS 파일 또는 네이티브 TTS/플랫폼 음성 정책을 확정한 뒤 연결해야 함.

빌드 도구/Android SDK/Gradle wrapper/에뮬레이터가 없는 환경이므로 Android 소스는 **빌드·실행 미검증**임. APK를 만들거나 테스트 결과를 꾸미지 않았음. Java만 설치되어 있음. AGP 8.9.1 / Kotlin 2.1.20 / Media3 1.6.1은 초기 고정값이며 프로젝트 동기화 시 호환성을 확인해야 함.

## 공식 문서에서 확인한 연결 절차

- Pleos Playground 계정 및 별도 프로젝트가 필요함. 프로젝트 화면에서 SDK 권한 상태를 확인함. 문서에는 STT/TTS 등 일부 SDK가 준비 중으로 기재되어 있어 실제 계정의 이용 가능 상태 확인이 선행되어야 함.
- 공식 시작 가이드는 Android Studio, Android SDK API 34, minSdk 28 이상 및 Pleos system image를 안내함. 본 scaffold는 target/compile 35, minSdk 28로 설정했으며 API 34 실행 호환성 및 마켓 목표 SDK 기준은 별도 검증해야 함.
- 에뮬레이터 저장소 URL은 제공받아 Android Studio SDK Update Sites에 추가함. 이 작업에서 URL이나 인증 정보를 추측하지 않았음.
- 차량 API는 필요한 권한과 지원 기능을 확인해야 함. 현재 라디오는 차량 제어 권한을 요청하지 않으며 센서 데이터를 수신하지 않음.
- Android 미디어 앱은 미디어 서비스와 세션을 통해 차량 호스트의 탐색/재생 UI와 연결함. PC 웹 UI 자체를 주행용으로 인정받았다는 의미가 아님.

## 환경이 준비되면

1. 별도 Pleos 프로젝트/SDK 권한 및 이미지 다운로드 경로 확인.
2. Android Studio에서 `vehicle-app` 열기, JDK 17·Android SDK 설치, Gradle 8.11.1 환경 구성 후 동기화.
3. 필요하면 로컬 Gradle로 `gradle wrapper --gradle-version 8.11.1` 생성. 현재 ZIP에 wrapper JAR는 없음.
4. `gradlew.bat :app:assembleDebug`로 컴파일 오류를 확인하고 해결. 미디어 호스트에서 `온에어 연결 테스트` 서비스 노출 확인.
5. 신호음 재생·정지·오디오 포커스 상실·다른 앱 전환·앱 종료를 먼저 검증.
6. 실제 허가된 음성 소스 연결, 큐/세션 동기화, 네트워크 손실/권리 철회 시 중단 구현.
7. 정차 중 설정 화면, 주행 UX 제한, 음성 명령, 이전/다음/미디어 버튼, 안내 음성 덕킹, 심사 정책 검증.

## 공식 출처

- https://document.pleos.ai/docs/pleos-only/create-my-project
- https://document.pleos.ai/docs/pleos-only/getting-started
- https://document.pleos.ai/docs/pleos-only/connect-sdk-pleos/
- https://developer.android.com/training/cars/media
- https://developer.android.com/media/media3/session/serve-content

서비스 이용 권한과 심사 기준은 변경될 수 있으므로 연결 시점에 재확인해야 함.
