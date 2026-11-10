# 콘텐츠 업데이트 · 2026-11-10

완성 대본 24편 + 커뮤니티 각색 9편 추가. **사연 보관함**에서 전체 33편 검색·개별 재생, **취향 설정**에서 180개 욕설 규칙 미리보기·소재 제외 가능함.

[콘텐츠·필터 관리 안내](docs/CONTENT_GUIDE.md) 참고. 아래는 초기 MVP 기록이며 콘텐츠 수·가상 사연 전용 설명은 이번 업데이트를 우선함. 자동 수집·자동 각색과 2인 음성 TTS는 아직 연결되지 않음.

# 온에어 · Community Radio

기존 현대차/Seatmate 프로젝트와 별도로 만든 로컬 커뮤니티 라디오 MVP임. React + TypeScript + FastAPI + SQLite로 실제 연결되어 있음. 외부 게시글·LLM·유료 TTS를 호출하지 않음.

## Windows에서 바로 실행

1. ZIP을 풀고 `community-radio` 폴더로 이동함.
2. Python 3.11 이상과 `py` 런처가 설치되어 있어야 함. 최초 실행 때 Python 패키지 다운로드용 인터넷 연결이 필요함.
3. **`start-windows.cmd`를 더블클릭함.** 가상환경 생성 및 패키지 설치 후 로컬 서버가 실행됨.
4. 브라우저에서 **http://127.0.0.1:8000** 을 엶.
5. 관심사·분량 선택 → **방송 편성하기** → 재생 방식을 선택 → **재생**을 누름.
6. 한국어 로컬 음성이 없으면 `무음 데모 (소리 없음)`를 직접 선택함. 기본 모드가 자동으로 무음으로 바뀌지는 않음.
7. 종료하려면 서버 창에서 Ctrl+C를 누름.

ZIP에 `web/dist` 빌드 결과를 포함했으므로 실행만 할 때는 Node.js가 필요하지 않음. Windows 실제 기기에서의 설치 및 발음은 아직 검증하지 않았음. Linux Chromium에서 API 연결·플레이어 제어를 검증함.

## 소스 수정 / 개발

Node.js 22 이상, Python 3.11 이상을 사용함. 아래는 프로젝트 루트의 PowerShell 기준임.

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt
cd web
npm ci
npm run build
cd ..\backend
..\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

프론트 실시간 개발: 위 서버를 켠 채 별도 터미널의 `web`에서 `npm run dev` 실행 → http://127.0.0.1:5173 접속. `/api` 요청은 Vite 프록시를 거침.

macOS/Linux는 `bash start-local.sh`로 실행 가능함. Python venv 지원 패키지가 필요할 수 있음.

## 폴더 구조

```text
community-radio/
  start-windows.cmd      Windows 실행 진입점
  start-local.sh         macOS/Linux 실행 진입점
  backend/
    app/
      main.py           API 및 로컬 접근·관리 권한 검사
      models.py         Pydantic 요청/응답
      policy.py         수위·안전·권리 및 최종 대본 검사
      service.py        추천·중복 제거·편성·권리 철회
      adapters.py       공급원/분류/DJ/TTS 교체 지점
      store.py          SQLite 상태 저장
    fixtures/           120개 가상 샘플 및 생성기
    tests/              정책·API 통합 테스트
  web/
    src/                React UI / 오디오 엔진 / 단위 테스트
    e2e/                실제 API를 사용하는 브라우저 테스트
    dist/               미리 빌드한 배포 파일
  vehicle-app/          빌드 미검증 AAOS Media3 초기 코드
  docs/                 구조·정책·권리·API·테스트·Pleos 계획
```

## 구현 상태

| 구분 | 내용 |
|---|---|
| 완료 | API 연결 UI, 관심사/수위 저장, 4축 분류, 위험·권리 차단, 순화, 개인화 점수, 중복 제거, 5/10/20분 추정 편성, 연속 후보 편성, 좋아요/싫어요/스킵/완청/로컬 신고, 큐 재검증, 대본 확인, 청취 이력 삭제 |
| 실제 음성 경로 구현 | 브라우저 Web Speech API의 설치된 로컬 한국어 음성만 선택함. 재생·중단·속도·문자 위치 복원 구현. 이 환경에서는 실제 한국어 음성 청취 품질 미검증 |
| Mock/개발용 | 24가지 이야기 × 5변형 = 120개 가상 샘플, 템플릿 DJ, 휴리스틱 재미 점수, 무음 타이머 데모. 실제 LLM 생성·실제 커뮤니티 인기 지표가 아님 |
| 잠금 | 매운맛/원문 중심: UI에 표시하되 비활성, API도 3~4단계 저장 거부 |
| 미완료 | 외부 콘텐츠, 공급자 LLM/TTS, 운영자 신고 전달, 인증·다중 사용자, 연령 검증, 실시간 파형, 정확한 음성 타임라인, Compose 설정 화면, Pleos SDK·차량 연결, APK 빌드/설치 |

재미 점수나 규칙 분류 정확도를 운영 품질로 해석하면 안 됨. 외부 텍스트는 신뢰된 샘플 해시와 일치하지 않으면 `review`로 막음. 120개는 독립된 120가지 이야기가 아니라 경계 표현을 포함한 24개 이야기의 변형임. 동일 이야기 군집은 큐에서 하나만 남음.

## 테스트

```powershell
# 프로젝트 루트
cd backend
..\.venv\Scripts\python.exe -m pytest -q
cd ..\web
npm ci
npm test
npm run build
# 브라우저 테스트는 별도로 실행 중인 8000 서버를 먼저 종료함.
npx playwright install chromium
# Playwright가 실행할 python이 위 venv를 가리키도록 설정함.
$env:PATH = (Resolve-Path ..\.venv\Scripts).Path + ';' + $env:PATH
npx playwright test
```

Playwright가 테스트 전용 DB `backend/e2e.sqlite3`와 서버를 자동 생성함. 테스트 코드가 이 전용 DB의 프로필·이력을 초기화함. 일반 `radio.sqlite3`는 사용하지 않음. 결과와 한계는 `docs/test-report.md`에 정리함.

## 다음 단계

1. Windows 한국어 로컬 음성 설치 상태에서 실제 5분 청취·일시정지·이어서 읽기를 검증함.
2. 이용 허락이 확보된 공급원 1곳과 삭제/철회 동기화 조건을 확정함.
3. 실제 콘텐츠 검토 체계와 독립 검증 세트를 만든 뒤 LLM/TTS 제공자·예산을 결정함.
4. Pleos 개발 프로젝트 및 SDK 접근 상태를 확인하고 AAOS 코드를 빌드·테스트함.

새 GitHub 저장소나 외부 계정을 생성하지 않았으며 유료 API를 사용하지 않았음.
