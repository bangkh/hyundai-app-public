# 옆자리 AI 서버 이미지. ai/ 폴더를 빌드 컨텍스트로 쓴다.
# API 키는 이미지에 넣지 않는다. 실행할 때 deploy/.env로 넘긴다.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 SEATMATE_ENV=production
WORKDIR /app
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY main.py ./
COPY seatmate ./seatmate
# 곡 목록과 곡 파일. 이미지를 만들기 전에 scripts/fetch_music.py로 music/files/를 채운다(없으면 임시 곡으로 돈다).
COPY music ./music
USER nobody
EXPOSE 8000
# 대화 세션을 메모리에 두므로 프로세스는 하나만 띄운다(--workers를 늘리지 않는다).
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers"]
