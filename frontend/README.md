# 옆자리 Python 프론트

setup/project-skeleton의 b3c51b0 커밋 기반. 원본 Kotlin 및 FastAPI 파일은 수정하지 않고 frontend/를 추가했습니다.

main의 frontend/만 받은 경우 서버 뼈대는 setup/project-skeleton 브랜치의 ai/ 폴더를 함께 받아야 합니다. 아래 서버 실행 명령은 프로젝트 루트에 ai/가 있을 때 기준입니다. 프론트만 시연하려면 frontend/requirements.txt만 설치하고 SEATMATE_MODE=mock으로 실행할 수 있습니다.
PC용 Python 프론트이며 APK/Pleos 화면이 아닙니다. 기존 자비스 스타일, 접이식 설정, 미니게임을 유지합니다.

## 실행 (Windows PowerShell, 프로젝트 루트)
```powershell
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r ai/requirements.txt -r frontend/requirements.txt
.\.venv\Scripts\python.exe -m uvicorn main:app --app-dir ai --host 127.0.0.1 --port 8000
```
새 터미널에서 같은 프로젝트 폴더로 이동:
```powershell
.\.venv\Scripts\python.exe frontend/app.py
```
기본 서버 주소: http://127.0.0.1:8000
다른 주소는 실행 전 `$env:SEATMATE_API_URL="http://127.0.0.1:8000"` 설정.
화면만 시연하려면 `$env:SEATMATE_MODE="mock"` 설정 후 실행. 서버 모드 복귀는 `$env:SEATMATE_MODE="server"`.
공급자 API 키를 프론트에 넣지 않습니다. 원격 서버의 인증·TLS 계약은 별도 구현 대상입니다.

## 확인 방법
1. 실행 시 GET /health로 연결 상태 확인.
2. 건너뛰기 또는 설정의 모의 명령란에 '대화 시작' 입력 후 Enter → POST /decide.
3. 원본 서버는 항상 silent를 반환하므로 '지금은 조용히 함께할게요' 표시가 정상입니다. TTS는 재생하지 않습니다.
4. 서버를 끄고 다시 요청하면 연결 실패 표시. 모의 AI로 자동 전환하지 않습니다.
5. 설정에서 밸런스 게임/OX 퀴즈 선택. 게임은 로컬 문항으로 독립 동작합니다.
6. 대화 중단은 진행 중 요청·음성을 취소합니다. '계속' 명령으로 재개합니다.

## 서버 응답 계약 (원본 사용)
- speak + text: 화면 표시 및 사용 가능한 한국어 시스템 TTS로 출력
- silent + text:null: 침묵, 대기 상태 표시
- ask_permission + text: 질문 표시·읽기, A=동의 / B=거절
- 동의: permissionGranted:true와 함께 /decide 재요청. 거절: 로컬 세션 중단, 자동 발화도 중단
- 알 수 없는 action, 누락된 text, 비정상 JSON/HTTP 응답은 오류 표시
- 중단·모드·상황 변경 후 이전 응답은 폐기. 요청 시간제한 10초

## 요청 JSON — 프론트가 제안한 필드, 백엔드 담당과 합의 필요
원본 서버의 state:dict에는 상세 요청 스키마가 없습니다. 다음 필드는 프론트에서 추가한 계약 초안입니다.
```json
{
  "contextVersion": 3,
  "source": "python_frontend_simulator",
  "userText": "안녕",
  "companion": "혼자",
  "interests": ["여행"],
  "vehicle": {"source": "mock", "drivingState": "일반 주행"},
  "preferences": {"proactiveEnabled": false},
  "permissionGranted": null
}
```
실제 속도·기어·좌석 센서를 읽은 것처럼 값을 만들어 보내지 않습니다.
contextVersion은 클라이언트 요청 무효화에 사용합니다. 서버가 이를 반영하거나 대화 이력을 저장하는 것은 아직 구현되지 않았습니다.

## 자동 발화 및 음성 범위
먼저 말 걸기를 켜면 1/3/5분마다 /decide를 호출합니다. 주행 모의 상태가 차단 상태이거나 중단/동의 대기/요청 진행 중이면 호출하지 않습니다.
실제 차량 이벤트에 의한 발화 판단, 외부 LLM, 실제 STT는 미연결입니다. 마이크 대신 설정 패널의 모의 명령 입력 사용.
한국어 OS 음성이 있으면 QTextToSpeech로 읽습니다. 이 개발 환경에서는 실제 한국어 음성 재생을 검증하지 않았습니다.
서버 speak/ask_permission 분기는 테스트용 HTTP 서버로 검증했습니다. 원본 서버가 이 응답을 생성하는 것은 아닙니다.

## 테스트
```powershell
cd frontend
..\.venv\Scripts\python.exe -m unittest -v
```
UI 회귀 8개 + HTTP 연동 4개. 원본 FastAPI를 별도 프로세스로 실행해 /health와 /decide(silent) 왕복도 확인했습니다.

## 입자 구체 UI 업데이트
검은 배경, 중앙 푸른 입자 구체, 하단 자막 구성. 설정은 접이식이고 게임 선택 버튼은 게임/동의 요청 때만 나타납니다.
QPainter로 입자 640개를 그리며 25fps 타이머를 사용합니다. 대기 시 느린 회전, 응답 대기 시 회전 가속, 실제 QTextToSpeech의 Speaking 상태에서 팽창과 입자 흔들림이 발생합니다. 중단 상태는 어두워지고 느려집니다. 숨김/종료 시 타이머를 중지합니다.
실제 오디오 진폭 분석이 아닌 상태 기반 애니메이션입니다. 한국어 TTS가 없으면 실제 발화 애니메이션도 발생하지 않습니다. preview_orb_speaking.gif는 Speaking 상태를 강제로 설정한 무음 시연입니다.
