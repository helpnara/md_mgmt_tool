"""팀 전체 일정 · 공지 (TODO 432). 읽기 — 관리자 · 팀장 · 팀원(읽기 전용 공유는 share 가 막음). 쓰기 — 관리 쪽만."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, HTTPException, Request

from .. import who
from ..services import settings as settings_service
from ..services import team_notices as svc

router = APIRouter(prefix="/api/notices", tags=["notices"])


def _manager(request: Request) -> who.User:
    user = who.of(request)
    if not user.manages:
        raise HTTPException(status_code=403, detail="팀 일정 · 공지는 팀장이 적습니다 — 팀원은 보기만 합니다.")
    return user


@router.get("")
def list_notices() -> dict:
    """모두(관리 화면) + 지금 띄울 것(홈 공지 띠 · 팀 소식)."""
    return {"items": svc.listing(), **svc.active()}


@router.post("", status_code=201)
def create_notice(request: Request, data: dict[str, Any] = Body(...)) -> dict:
    user = _manager(request)
    author = (user.name if user.role == who.LEADER else "") or settings_service.current_author(None) or ""
    try:
        return svc.create(data, author)
    except svc.NoticeError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.patch("/{notice_id}")
def update_notice(notice_id: str, request: Request, data: dict[str, Any] = Body(...)) -> dict:
    _manager(request)
    try:
        return svc.update(notice_id, data)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="그 일정 · 공지를 찾을 수 없습니다.") from exc
    except svc.NoticeError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.delete("/{notice_id}", status_code=204)
def delete_notice(notice_id: str, request: Request) -> None:
    _manager(request)
    try:
        svc.delete(notice_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="그 일정 · 공지를 찾을 수 없습니다.") from exc
