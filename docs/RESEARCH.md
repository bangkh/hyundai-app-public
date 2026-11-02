# 플랫폼 및 데이터 연동 조사

공식 문서 확인일: 2026-11-02. 공개 문서의 사실과 코드 구현 상태를 구분합니다.

## Pleos와 Pleos Connect

Pleos는 그룹의 모빌리티 소프트웨어/서비스 체계이고, 이 앱이 설치되는 구체적인 런타임은 Android Automotive OS 기반 Pleos Connect입니다. 별도 'Pleos 웹 앱'으로 납품하지 않고 Android 프로젝트로 구성했습니다. Pleos 비탑재 구형 현대·기아 차량이나 타 브랜드 IVI에 설치할 수 있다는 의미는 아닙니다. 이전 차가 타 브랜드인 운전자를 지원하는 것과, 타 브랜드 차량에서 앱을 실행하는 것은 별개입니다.

- SDK 개요: https://document.pleos.ai/docs/pleos-only/connect-sdk-pleos/
- Vehicle SDK 소개: https://document.pleos.ai/docs/pleos-only/connect-sdk-pleos/Vehicle/intro
- SDK 의존성: https://document.pleos.ai/docs/pleos-only/connect-sdk-pleos/Vehicle/project-setup
- 초기화/해제: https://document.pleos.ai/docs/pleos-only/connect-sdk-pleos/Vehicle/obtain-domain-object
- 에뮬레이터: https://document.pleos.ai/docs/connect/guide/getting-started/application-development/setup-connect-sdk-emulator

공식 Maven: `ai.pleos.playground:Vehicle:2.3.2`. 기능별 capability와 권한을 확인해야 하며, Pleos App Market은 승인된 API/권한 범위를 요구합니다. SDK import 또는 초기화만으로 기능 지원이 보장되지는 않습니다.

## 데이터 경로는 세 가지

1. 현재 탑승 차량의 로컬 데이터: Pleos Vehicle Service / AAOS. 실시간 상태와 제어 경로.
2. 이전 차량의 원격 계정 데이터: 사용자가 동의한 커넥티드카 API. 지역·계정·차종·승인 조건이 존재.
3. 조작 위치와 방법: 차종·연식·트림·옵션·SW별 설명서 데이터팩. 원격 계정 API가 와이퍼 레버 위치 등을 제공한다고 가정하지 않음.

### 국내 현대·기아

별도 국내 Developers 포털에서 제원과 상태 API를 소개하고 있습니다. 제원 소개에는 브랜드, 모델, 트림, 옵션 정보가 포함됩니다. 차량 등록 정보를 얻어 검증된 설명서 데이터팩과 매핑할 여지는 있으나, 앱용 서비스 승인과 실제 상세 응답 확인이 선행되어야 합니다. 이 프로젝트에는 국내 OAuth/API 클라이언트가 아직 없습니다.

- 현대: https://developers.hyundai.com/web/v1/hyundai/data_api
- 기아: https://developers.kia.com/web/v1/kia/data_api
- 차량 목록 규격 진입점: https://developers.hyundai.com/web/v1/hyundai/specification/data/carprofile_carlist

### Pleos Vehicle Data API

공식 FAQ는 현대·기아·제네시스 커넥티드 서비스 데이터만, 현재는 유럽 지원 국가/차량만 제공한다고 명시합니다. 국내 Developers와 동일한 지원 범위라고 해석하면 안 됩니다.

- FAQ: https://document.pleos.ai/api-reference/vehicle-data-api/faq
- 개인 차량 목록 명세: https://document.pleos.ai/en/api-reference/vehicle-data-api/vehicle-data-api/for-private-users/get-vehicles

이 프로젝트의 보조 도구는 위 명세의 GET `/v1/vehicles/consent`와 `Authorization`, `Brand` 헤더를 사용합니다. API 응답으로 연료 계열 일부는 채울 수 있지만, 와이퍼 위치/변속 방식은 채울 수 없습니다. 토큰 발급 UI 및 한국 계정 연동은 포함하지 않습니다.

### 타 브랜드

해외 범용 차량 API 사업자 Smartcar의 공식 호환성 안내도 북미/유럽 중심이고 그 외 지역 공식 지원을 보장하지 않습니다. 따라서 국내 모든 브랜드를 자동 조회한다고 표시하지 않습니다. '타 브랜드 데이터 API가 세계 어디에도 없다'는 결론도 아닙니다. 현재 납품 범위에서는 타 브랜드 사용자를 수동 습관 프로필로 지원합니다.

- 호환성/지역 FAQ: https://webflow.smartcar.com/product/compatible-vehicles/us/kia

## AAOS 연동과 제한

- Car API: https://developer.android.com/reference/android/car/Car
- CarPropertyManager: https://developer.android.com/reference/android/car/hardware/property/CarPropertyManager
- Property/권한: https://developer.android.com/reference/android/car/VehiclePropertyIds

`HVAC_RECIRC_ON`, `HVAC_DEFROSTER`는 Signature/Privileged 공조 권한이 필요합니다. 현재 코드는 해당 권한을 우회하지 않습니다. 일반 third-party 앱에서 직접 사용할 수 없으면 Pleos의 공식 HVAC 도메인에 승인받아 연결해야 합니다. 속도/주차/UX 상태가 불명확하면 안전한 정차로 가정하지 않습니다.
