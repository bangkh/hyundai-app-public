"""앱이 부르는 API. 라디오(/radio/*, docs/radio-api.md)와 옆자리 때의 대화 API(/trip/*, /decide, docs/api-contract.md).

create_app은 LLM과 세션 저장소를 바꿔 끼울 수 있게 받는다. 테스트는 Mock을, 서버는 환경변수 설정을 넣는다.
"""

from __future__ import annotations

import asyncio
import hmac
import json
import logging
import time
from collections.abc import AsyncGenerator, Callable
from contextlib import asynccontextmanager, suppress
from dataclasses import dataclass
from typing import Any

import anyio
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response, StreamingResponse

from ..agent.respond import (
    EndEvent,
    RespondOptions,
    SayEvent,
    TurnDecision,
    TurnEvent,
    TurnInput,
    prepare_proactive,
    respond_stream,
)
from ..agent.summarize_trip import TripSummaryOutcome, summarize_trip
from ..llm import LlmClient
from ..radio.show import RadioService
from ..session import SessionStore
from .contract import parse_trip_end, parse_trip_start, parse_turn
from .radio_routes import register_radio

logger = logging.getLogger("seatmate.api")


def _now_ms() -> int:
    return int(time.time() * 1000)


@dataclass
class AppDeps:
    sessions: SessionStore
    # 요청 때마다 부른다. 설정이 잘못되면 여기서 오류가 나고 503으로 돌려준다.
    llm: Callable[[], LlmClient]
    now: Callable[[], int] = _now_ms
    # 설정하면 Authorization: Bearer <토큰>이 맞는 요청만 받는다.
    app_token: str | None = None
    # True면 토큰이 설정되지 않은 서버는 요청을 받지 않는다. 공개된 서버에서 LLM 키를 아무나 쓰지 못하게 한다.
    require_token: bool = False
    # 운행 요약이 끝나면 부른다. 장기 기억 저장이 여기에 붙는다.
    on_trip_summary: Callable[[str, TripSummaryOutcome], None] | None = None
    # 개인화 라디오. 없으면 /radio 경로는 503을 돌려준다.
    radio: RadioService | None = None


def _error(status: int, error: str, message: str) -> JSONResponse:
    return JSONResponse({"ok": False, "error": error, "message": message}, status_code=status)


def end_payload(decision: TurnDecision) -> dict[str, Any]:
    """턴 결과. latencyMs·firstSayMs·error는 디버깅용이다."""
    payload: dict[str, Any] = {
        "action": decision.action,
        "text": decision.utterance if decision.action != "silent" else None,
        "expectReply": decision.expect_reply,
        "reason": decision.reason,
        "latencyMs": decision.latency_ms,
        "firstSayMs": decision.first_say_ms,
    }
    if decision.error is not None:
        payload["error"] = decision.error
    return payload


SERVER_ERROR_END: dict[str, Any] = {
    "action": "silent",
    "text": None,
    "expectReply": False,
    "reason": "server_error",
    "latencyMs": 0,
    "firstSayMs": None,
}


def _sse(event: str, data: dict[str, Any]) -> bytes:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n".encode()


def _log_summary(trip_id: str, outcome: TripSummaryOutcome) -> None:
    # 대화 내용은 로그에 남기지 않는다.
    if outcome.ok:
        logger.info("운행 요약 완료 %s: 기억 %d개", trip_id, len(outcome.value.remember))  # type: ignore[union-attr]
    else:
        logger.warning("운행 요약 실패 %s: %s", trip_id, outcome.error)


def create_app(deps: AppDeps) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
        async def sweep_radio() -> None:
            while True:
                await asyncio.sleep(60)
                if deps.radio is not None:
                    deps.radio.cleanup_expired()

        cleaner = asyncio.create_task(sweep_radio()) if deps.radio is not None else None
        try:
            yield
        finally:
            if cleaner is not None:
                cleaner.cancel()
                with suppress(asyncio.CancelledError):
                    await cleaner
            if deps.radio is not None:
                deps.radio.end_all()

    app = FastAPI(title="Seatmate AI", docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
    on_trip_summary = deps.on_trip_summary or _log_summary
    background: set[asyncio.Task[None]] = set()

    def check_auth(request: Request) -> JSONResponse | None:
        if not deps.app_token:
            return _error(503, "SERVER_NOT_CONFIGURED", "서버에 APP_TOKEN이 설정되지 않았습니다") if deps.require_token else None
        header = request.headers.get("authorization", "")
        given = header[len("Bearer ") :] if header.startswith("Bearer ") else ""
        if hmac.compare_digest(given.encode(), deps.app_token.encode()):
            return None
        return _error(401, "UNAUTHORIZED", "Authorization 헤더의 토큰이 맞지 않습니다")

    async def read_json(request: Request) -> tuple[Any, JSONResponse | None]:
        try:
            return await request.json(), None
        except (ValueError, UnicodeDecodeError):
            return None, _error(400, "BAD_REQUEST", "요청 본문이 올바른 JSON이 아닙니다")

    def llm_or_error() -> LlmClient | JSONResponse:
        try:
            return deps.llm()
        except Exception as error:  # 설정 오류의 내용(키 등)은 응답에 넣지 않는다.
            logger.error("LLM 설정 오류: %s", error)
            return _error(503, "SERVER_NOT_CONFIGURED", "서버의 LLM 설정이 잘못됐습니다")

    def run_later(coroutine: Any) -> None:
        task = asyncio.create_task(coroutine)
        background.add(task)
        task.add_done_callback(background.discard)

    register_radio(app, deps.radio, check_auth, read_json)

    @app.get("/health")
    async def health() -> dict[str, Any]:
        """서버가 떠 있는지 확인하는 용도. 앱과 통합 테스트가 연결 확인에 쓴다."""
        return {"ok": True, "service": "seatmate-ai"}

    @app.post("/trip/start")
    async def trip_start(request: Request) -> Response:
        """세션을 만들고 먼저 걸 말을 미리 준비한다. 준비는 기다리지 않고 바로 응답한다."""
        if denied := check_auth(request):
            return denied
        body, bad = await read_json(request)
        if bad:
            return bad
        parsed = parse_trip_start(body)
        if not parsed.ok:
            return _error(400, "BAD_REQUEST", parsed.message)  # type: ignore[arg-type]
        llm = llm_or_error()
        if isinstance(llm, JSONResponse):
            return llm

        start = parsed.value
        now = deps.now()
        deps.sessions.sweep(now)
        situation = {"vehicle": start.vehicle} if start.vehicle else None  # type: ignore[union-attr]
        prepare_proactive(
            TurnInput(session_id=start.trip_id, now=now, can_speak=True, situation=situation),  # type: ignore[union-attr]
            RespondOptions(llm=llm, sessions=deps.sessions),
        )
        return JSONResponse({"ok": True, "tripId": start.trip_id})  # type: ignore[union-attr]

    @app.post("/decide")
    async def decide(request: Request) -> Response:
        """대화 한 턴. Accept: text/event-stream이면 문장마다 say, 마지막에 end를 SSE로 보낸다.

        그 밖에는 턴이 끝난 뒤 end와 같은 내용을 JSON 한 번으로 돌려준다(PC 시뮬레이터 등 간단한 클라이언트용).
        """
        if denied := check_auth(request):
            return denied
        body, bad = await read_json(request)
        if bad:
            return bad
        parsed = parse_turn(body)
        if not parsed.ok:
            return _error(400, "BAD_REQUEST", parsed.message)  # type: ignore[arg-type]
        llm = llm_or_error()
        if isinstance(llm, JSONResponse):
            return llm

        turn = parsed.value
        turn_input = TurnInput(
            session_id=turn.trip_id,  # type: ignore[union-attr]
            now=deps.now(),
            can_speak=turn.can_speak,  # type: ignore[union-attr]
            driver_said=turn.driver_said,  # type: ignore[union-attr]
            situation={"vehicle": turn.vehicle} if turn.vehicle else None,  # type: ignore[union-attr]
        )
        events = respond_stream(turn_input, RespondOptions(llm=llm, sessions=deps.sessions))

        if "text/event-stream" not in request.headers.get("accept", ""):
            decision: TurnDecision | None = None
            try:
                async for event in events:
                    if isinstance(event, EndEvent):
                        decision = event.decision
            except Exception:
                logger.exception("턴 처리 중 오류")
                return JSONResponse(SERVER_ERROR_END)
            return JSONResponse(end_payload(decision) if decision else SERVER_ERROR_END)

        return StreamingResponse(
            _stream(events),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no"},
        )

    @app.post("/trip/end", status_code=202)
    async def trip_end(request: Request) -> Response:
        """세션을 닫는다. 요약은 서버가 뒤에서 만들고, 응답은 바로 돌려준다."""
        if denied := check_auth(request):
            return denied
        body, bad = await read_json(request)
        if bad:
            return bad
        parsed = parse_trip_end(body)
        if not parsed.ok:
            return _error(400, "BAD_REQUEST", parsed.message)  # type: ignore[arg-type]
        llm = llm_or_error()
        if isinstance(llm, JSONResponse):
            return llm

        trip_id = parsed.value.trip_id  # type: ignore[union-attr]
        session = deps.sessions.end(trip_id)
        if session is not None:
            now = deps.now()

            async def summarize() -> None:
                try:
                    on_trip_summary(trip_id, await summarize_trip(session, llm, now))
                except Exception:
                    logger.exception("운행 요약 오류 %s", trip_id)

            run_later(summarize())
        return JSONResponse({"ok": True, "found": session is not None}, status_code=202)

    return app


async def _stream(events: AsyncGenerator[TurnEvent, None]) -> AsyncGenerator[bytes, None]:
    try:
        async for event in events:
            if isinstance(event, SayEvent):
                yield _sse("say", {"text": event.text})
            else:
                yield _sse("end", end_payload(event.decision))
    except Exception:
        logger.exception("턴 처리 중 오류")
        yield _sse("end", SERVER_ERROR_END)
    finally:
        # 앱이 연결을 끊으면 턴을 멈춘다. LLM 스트림도 함께 닫혀 요청이 취소된다.
        with anyio.CancelScope(shield=True):
            await events.aclose()
