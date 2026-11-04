"""옆자리 AI 서버. 차량 상태와 운전자 말을 받아 speak / silent / ask_permission 중 하나와 할 말을 돌려준다.

실행: uvicorn main:app --app-dir ai  (설정은 ai/.env, 형식은 docs/api-contract.md)
대화 세션을 메모리에 두므로 프로세스는 하나만 띄운다(--workers를 늘리지 않는다).
"""

from pathlib import Path

from seatmate.api.server import create_app_from_env

app = create_app_from_env(Path(__file__).parent / ".env")
