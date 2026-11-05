# 실제 API 계약

기본 URL: `http://127.0.0.1:8000/api`. 실행 시 `/docs`에서 Swagger UI, `/openapi.json`에서 실제 스키마 확인 가능함. 문서의 `openapi.json`은 코드로 생성한 스냅샷임. 주요 요청·응답을 Pydantic으로 정의함.

| 메서드 | 경로 | 기능 |
|---|---|---|
| GET | /health | 소스·분류·음성 모드 및 상한 |
| GET | /posts?offset=0&limit=30 | 현재 프로필로 걸러진 후보. limit 1~150 |
| GET | /profile | 단일 로컬 프로필 |
| PATCH | /profile | 전체 프로필 교체. 이름은 PATCH지만 모든 필드를 보내는 계약임 |
| POST | /radio/sessions | `{ "minutes": 5 }` — 5/10/20/0(연속) |
| GET | /radio/current | 마지막 세션 또는 null |
| GET | /radio/sessions/{id} | 현재 세션 큐 재검증 후 조회 |
| PATCH | /radio/sessions/{id} | `{ "post_id": "demo-001", "char_index": 10 }` 위치 저장. post_id null이면 종료 상태 |
| POST | /radio/episodes/{id}/script | 최종 검사한 템플릿 대본 |
| POST | /radio/episodes/{id}/audio | `{ "voice": "ko-KR", "speed": 1 }` — text와 브라우저 음성용 메타데이터 반환 |
| POST | /feedback | `{ "post_id": "demo-001", "action": "like" }`. like/dislike/skip/complete/report |
| DELETE | /profile/history | 피드백·세션 삭제, 프로필/철회 목록 유지 |
| POST | /ingest/demo | 샘플 재분석, 관리자만 가능 |
| POST | /posts/{id}/analyze | 기존 샘플 분석, 관리자만 가능 |
| DELETE | /posts/{id} | 권리 철회 및 메모리 원문 제거, 관리자만 가능 |

## 프로필 예시

```json
{"interests":["일상","IT"],"level":1,"axes":{"profanity":4,"sexual":1,"violence":1,"dark_humor":2}}
```

level 3~4는 422로 거부함. 위험·권리 검사를 통과하지 못한 script/audio 요청은 403임. 잘못된 ID/세션은 404 또는 제공 차단을 뜻하는 403임. 서버는 loopback Host/Origin만 허용하고 외부 Origin은 403으로 거부함. 프론트 요청 타임아웃은 15초임.

## 관리 API

기본적으로 비활성임. 필요할 때 서버 실행 전에 환경변수 `RADIO_ADMIN_TOKEN`을 설정하고 `X-Admin-Token` 헤더를 전달함. `.env.example`은 설명 템플릿이며 `.env` 자동 로딩은 하지 않음. Windows 예: `$env:RADIO_ADMIN_TOKEN = '직접-생성한-긴-토큰'`. 브라우저 UI에는 관리 토큰 입력 경로가 없음.

외부 사용자를 인증하는 제품 API가 아님. 여러 사용자가 접속하면 하나의 로컬 프로필을 공유하므로 공용 서비스로 노출하지 말 것. 정적 UI는 `web/dist`가 있을 때만 루트 경로에서 제공함.
