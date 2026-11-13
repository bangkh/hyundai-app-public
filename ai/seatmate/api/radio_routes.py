"""라디오 API 경로. 형식은 docs/radio-api.md.

POST /radio/start, GET /radio/{tripId}/segments, POST /radio/{tripId}/events,
POST /radio/{tripId}/end, GET /radio/audio/{file}
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse, Response

from ..radio.audio import MEDIA_TYPES
from ..radio.show import RadioService, UnknownSegment
from .radio_contract import SEGMENT_ID, TRIP_ID, parse_radio_event, parse_radio_start

CheckAuth = Callable[[Request], JSONResponse | None]
ReadJson = Callable[[Request], Awaitable[tuple[Any, JSONResponse | None]]]


def _error(status: int, error: str, message: str) -> JSONResponse:
    return JSONResponse({"ok": False, "error": error, "message": message}, status_code=status)


MAX_POSITION_SEC = 24 * 3600


def _position(value: str | None) -> float | None | JSONResponse:
    """positionSec 쿼리. 없으면 None, 숫자가 아니거나 범위를 벗어나면 400."""
    if value is None:
        return None
    try:
        position = float(value)
    except ValueError:
        position = -1.0
    if not (0 <= position <= MAX_POSITION_SEC):  # NaN도 여기서 걸린다
        return _error(400, "BAD_REQUEST", "positionSec은 0 이상 86400 이하의 초여야 합니다. 예: 312.5")
    return position


def register_radio(app: FastAPI, radio: RadioService | None, check_auth: CheckAuth, read_json: ReadJson) -> None:
    def ready(request: Request) -> JSONResponse | None:
        if denied := check_auth(request):
            return denied
        if radio is None:
            return _error(503, "SERVER_NOT_CONFIGURED", "서버에 라디오가 설정되지 않았습니다")
        return None

    def find_show(trip_id: str) -> Any:
        if not TRIP_ID.fullmatch(trip_id):
            return _error(400, "BAD_REQUEST", "tripId는 영문·숫자·-·_로 된 1~64자 문자열이어야 합니다")
        show = radio.get(trip_id)  # type: ignore[union-attr]
        if show is None:
            return _error(404, "NOT_FOUND", "시작하지 않았거나 이미 끝난 방송입니다")
        return show

    @app.post("/radio/start")
    async def radio_start(request: Request) -> Response:
        """방송을 시작한다. 편성을 짜고 첫 조각을 만들기 시작하며, 기다리지 않고 바로 응답한다."""
        if denied := ready(request):
            return denied
        body, bad = await read_json(request)
        if bad:
            return bad
        parsed = parse_radio_start(body)
        if not parsed.ok:
            return _error(400, "BAD_REQUEST", parsed.message)  # type: ignore[arg-type]
        start = parsed.value
        show = radio.start(start.trip_id, start.topics, start.dj, start.vehicle, start.mix)  # type: ignore[union-attr]
        return JSONResponse({"ok": True, "tripId": show.trip_id, "plannedSegments": len(show.pending)})

    @app.get("/radio/{trip_id}/segments")
    async def radio_segments(
        trip_id: str, request: Request, after: str | None = None, positionSec: str | None = None
    ) -> Response:
        """after 다음에 준비된 조각들. 아직 없으면 빈 목록과 retryAfterSec.

        positionSec(선택): 앱의 지금 재생 위치(방송 시작부터 초). 서버는 이걸로 다음 멘트를 나가기 직전에 만든다.
        """
        if denied := ready(request):
            return denied
        show = find_show(trip_id)
        if isinstance(show, JSONResponse):
            return show
        if after is not None and not SEGMENT_ID.fullmatch(after):
            return _error(400, "BAD_REQUEST", "after는 조각 id여야 합니다. 예: seg-0003")
        position = _position(positionSec)
        if isinstance(position, JSONResponse):
            return position
        try:
            result = radio.segments(show, after, position)  # type: ignore[union-attr]
        except UnknownSegment:
            return _error(400, "BAD_REQUEST", f"이 방송에 없는 조각입니다: {after}")
        return JSONResponse(
            {
                "ok": True,
                "segments": [segment.payload() for segment in result.segments],
                "done": result.done,
                "retryAfterSec": result.retry_after_sec,
            }
        )

    @app.post("/radio/{trip_id}/events")
    async def radio_events(trip_id: str, request: Request, positionSec: str | None = None) -> Response:
        """A의 차량 이벤트. 아직 만들지 않은 조각부터 반영한다. positionSec(선택)은 이벤트가 난 때의 재생 위치다."""
        if denied := ready(request):
            return denied
        show = find_show(trip_id)
        if isinstance(show, JSONResponse):
            return show
        position = _position(positionSec)
        if isinstance(position, JSONResponse):
            return position
        if position is not None:
            radio.note_position(show, position)  # type: ignore[union-attr]
        body, bad = await read_json(request)
        if bad:
            return bad
        parsed = parse_radio_event(body)
        if not parsed.ok:
            return _error(400, "BAD_REQUEST", parsed.message)  # type: ignore[arg-type]
        result = radio.event(show, parsed.value.type, parsed.value.vehicle)  # type: ignore[union-attr]
        return JSONResponse({"ok": True, "change": result.change})

    @app.post("/radio/{trip_id}/end")
    async def radio_end(trip_id: str, request: Request) -> Response:
        """방송을 끝내고 만든 음성 파일을 지운다."""
        if denied := ready(request):
            return denied
        if not TRIP_ID.fullmatch(trip_id):
            return _error(400, "BAD_REQUEST", "tripId는 영문·숫자·-·_로 된 1~64자 문자열이어야 합니다")
        return JSONResponse({"ok": True, "found": radio.end(trip_id)})  # type: ignore[union-attr]

    @app.get("/radio/audio/{file}")
    async def radio_audio(file: str, request: Request) -> Response:
        """조각의 음성(WAV)·곡(WAV 또는 MP3) 파일. 앱 토큰이 필요하다."""
        if denied := ready(request):
            return denied
        path = radio.store.path(file)  # type: ignore[union-attr]
        if path is None:
            return _error(404, "NOT_FOUND", "없는 파일입니다")
        return FileResponse(path, media_type=MEDIA_TYPES[path.suffix])
