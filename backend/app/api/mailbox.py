"""메일 서버(IMAP) 연결 시험 (TODO 475) — 관리자(서버 PC)만. 설명은 services/mailbox.py."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from ..services import mailbox as svc
from ..services import settings as settings_service

router = APIRouter(prefix="/api/mailbox", tags=["mailbox"])


def _owner() -> str:
    # 474 — 사람별 설정. 지금은 팀장 한 사람(명부의 팀장, 없으면 "팀장")
    return settings_service.leader_name() or "팀장"


class MailSettings(BaseModel):
    protocol: str | None = None   # 476 — imap · pop3
    host: str | None = Field(default=None, max_length=253)
    port: int | None = None
    security: str | None = None
    verify_tls: bool | None = None
    user: str | None = Field(default=None, max_length=320)
    password: str | None = Field(default=None, max_length=1000)
    clear_password: bool = False
    folder: str | None = Field(default=None, max_length=500)


def _run(call):
    try:
        return call()
    except svc.MailError as exc:
        raise HTTPException(status_code=exc.status, detail=str(exc)) from exc


@router.get("")
def get_settings() -> dict:
    return svc.public(_owner())


@router.put("")
def put_settings(payload: MailSettings) -> dict:
    return _run(lambda: svc.save(_owner(), payload.model_dump()))


@router.post("/test")
def test_connection() -> dict:
    return _run(lambda: svc.test(_owner()))
