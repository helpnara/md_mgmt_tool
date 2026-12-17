"""메일 서버(IMAP) 연결 시험 (TODO 475) — 관리자(서버 PC)만. 설명은 services/mailbox.py."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from .. import who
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


# ── 501 [내 메일 계정] — 각자 자기 PC 에서 자기 사용자 이름 · 비밀번호만(공통 접속 정보는 서버 PC 관리자) ──────────
class MyAccount(BaseModel):
    user: str | None = Field(default=None, max_length=320)
    password: str | None = Field(default=None, max_length=1000)
    clear_password: bool = False


def _me(request: Request) -> str:
    user = who.of(request)
    if user.role == who.OWNER:
        return _owner()          # 서버 PC 에서 열면 팀장 계정(메일 초안함의 주인)
    if user.role in (who.LEADER, who.MEMBER) and user.name:
        return user.name
    raise HTTPException(status_code=403, detail="명부에 등록된 PC 에서만 자기 메일 계정을 적습니다.")


@router.get("/me")
def get_my_account(request: Request) -> dict:
    return svc.public_personal(_me(request))


@router.put("/me")
def put_my_account(payload: MyAccount, request: Request) -> dict:
    return _run(lambda: svc.save_personal(_me(request), payload.model_dump()))


@router.post("/me/test")
def test_my_account(request: Request) -> dict:
    name = _me(request)
    if not svc.common_ready():
        raise HTTPException(status_code=400, detail="공통 접속 정보(서버 주소 · 방식)가 아직 없습니다 — 서버 PC 의 설정 › 연동 › 메일 서버 연결에서 먼저 적어 주세요.")
    return _run(lambda: svc.test(name))
