# AAOS 초기 코드 — 빌드 미검증

이 폴더는 PC MVP와 독립된 후속 프로젝트임. Media3 미디어 서비스와 신호음 하나만 준비되어 있으며 사연 재생·서버 연결·Pleos SDK·Compose 화면은 미구현임. APK 없음.

필요: JDK 17, Android SDK 35, Android Studio, Gradle 8.11.1. wrapper JAR는 동봉하지 않았음. Gradle 환경을 준비한 뒤 `gradle :app:assembleDebug` 실행 및 호환성 수정 필요. 현재 코드를 빌드 성공한 앱으로 취급하면 안 됨.

서비스는 차량 미디어 호스트를 통해 발견하도록 설계하여 일반 런처 Activity가 없음. 호스트 연결 허용 정책은 실제 Pleos 미디어 호스트 신뢰 정보와 비교 검증해야 함. 상세 단계는 `../docs/pleos-integration-plan.md` 참고.
