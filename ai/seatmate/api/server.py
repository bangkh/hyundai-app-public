"""서버에서 실제로 쓰는 앱. 환경변수와 ai/.env에서 설정을 읽는다."""

from __future__ import annotations

import logging
import os
from pathlib import Path

from fastapi import FastAPI

from ..llm import LlmClient, create_llm_client, read_llm_config
from ..session import SessionStore
from .app import AppDeps, create_app


def load_env_file(path: Path) -> None:
    """KEY=VALUE 줄만 읽는다. 이미 있는 환경변수는 덮어쓰지 않는다."""
    if not path.is_file():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        value = value.split(" #", 1)[0].strip().strip('"').strip("'")
        os.environ.setdefault(key.strip(), value)


def create_app_from_env(env_file: Path | None = None) -> FastAPI:
    if env_file is not None:
        load_env_file(env_file)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")

    shared: list[LlmClient] = []

    def llm() -> LlmClient:
        # 첫 요청 때 한 번 만든다. 설정이 잘못되면 매 요청 503으로 알려 준다.
        if not shared:
            shared.append(create_llm_client(read_llm_config(os.environ)))
        return shared[0]

    return create_app(
        AppDeps(
            sessions=SessionStore(),
            llm=llm,
            app_token=os.environ.get("APP_TOKEN") or None,
            # 배포 서버(Docker)에서는 토큰이 없으면 요청을 받지 않는다. 노트북 개발 중에는 토큰 없이 쓸 수 있다.
            require_token=os.environ.get("SEATMATE_ENV") == "production",
        )
    )
