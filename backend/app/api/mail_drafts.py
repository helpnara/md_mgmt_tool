"""메일 초안함 (TODO 477 · 474 ①) — 서버 · 팀장 PC. 설명은 services/mail_drafts.py."""
from __future__ import annotations

import sqlite3

from fastapi import APIRouter, Depends, File, HTTPException, Query, Request, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field

from .. import who
from ..db import connect
from ..deps import get_db
from ..services import mail_drafts as svc
from ..services import settings as settings_service

router = APIRouter(prefix="/api/mail-drafts", tags=["mail-drafts"])


def _owner() -> str:
    return settings_service.leader_name() or "팀장"


def _manager(request: Request) -> who.User:
    """502 — 팀장(서버 · 팀장 PC)은 팀장 초안함, 팀원은 **자기** 초안함. 이 요청의 초안함 주인을 정한다."""
    user = who.of(request)
    if user.role not in (who.OWNER, who.LEADER, who.MEMBER) or (user.role == who.MEMBER and not user.name):
        raise HTTPException(status_code=403, detail="메일 초안함은 서버 · 팀장 PC 와 명부에 등록된 팀원 PC 에서만 씁니다.")
    svc.use_owner(user.name if user.role == who.MEMBER else _owner())
    return user


def _member_target(conn: sqlite3.Connection, user: who.User, target: str) -> None:
    """502 — 팀원은 자기 담당 과제 · 검토 담당 접수에만 넣는다(서버가 본다)."""
    if user.role != who.MEMBER:
        return
    allowed = svc.allowed_targets(conn) or set()
    if target not in allowed:
        raise HTTPException(status_code=403, detail="팀원은 자기가 담당인 과제(또는 검토 담당인 접수)에만 넣을 수 있습니다.")


def _run(call):
    try:
        return call()
    except svc.MailDraftError as exc:
        raise HTTPException(status_code=exc.status, detail=str(exc)) from exc


class FetchIn(BaseModel):
    days: int = svc.DEFAULT_DAYS


class DraftPatch(BaseModel):
    title: str | None = Field(default=None, max_length=200)
    body: str | None = None
    project_id: str | None = None
    include: list[str] | None = None


class DecideIn(BaseModel):
    status: str


class AlreadyIn(BaseModel):
    project_id: str


class AssignIn(BaseModel):
    ids: list[str]
    project_id: str


class SaveIn(BaseModel):
    project_id: str | None = None
    title: str | None = Field(default=None, max_length=200)
    body: str | None = None
    date: str | None = None
    include: list[str] | None = None


class OptionsIn(BaseModel):
    fetch_mode: str | None = None
    interval_min: int | None = None
    days_default: int | None = None


@router.get("")
def list_drafts(request: Request, status: str = "", q: str = "", project: str = "") -> dict:
    _manager(request)
    from ..services import llm

    ai = llm.load()
    return {**svc.list_drafts(status, q, project), "options": svc.options(svc.current_owner()),
            "llm": bool(ai["enabled"] and ai["url"])}   # 498 — 켜져 있을 때만 [사내 LLM 요약]


@router.post("/fetch")
def fetch(payload: FetchIn, request: Request) -> dict:
    """받은편지함에서 새 메일을 초안으로 — 뒤에서 돌고(481) 진행은 GET /fetch 로. **쓰기 줄(get_db)을 잡지 않는다**."""
    _manager(request)
    return _run(lambda: svc.start_fetch(svc.current_owner(), payload.days, connect))


@router.get("/fetch")
def fetch_status(request: Request) -> dict:
    """481 — 가져오기 진행(단계 · 받은편지함 메일 수 · 훑은 수 · 새 메일 · 받은 수 · 만든 초안 · 이미 본 메일)."""
    _manager(request)
    return svc.job_status()


@router.post("/fetch/cancel")
def fetch_cancel(request: Request) -> dict:
    """481 — [멈추기]: 그때까지 받은 메일은 초안으로 넣고 멈춘다."""
    _manager(request)
    return svc.cancel_fetch()


@router.post("/import", status_code=201)
def import_eml(request: Request, file: UploadFile = File(...)) -> dict:
    """`.eml` 한 통을 초안으로 — 메일 서버에 못 닿을 때의 길."""
    _manager(request)
    raw = file.file.read(50 * 1024 * 1024 + 1)
    if len(raw) > 50 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="메일 파일은 50MB 까지입니다.")
    return _run(lambda: svc.import_eml(raw, connect))


@router.get("/log.csv")
def log_csv(request: Request) -> Response:
    _manager(request)
    return Response(svc.log_csv(), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": "attachment; filename*=UTF-8''mail-decisions.csv"})


@router.get("/stats")
def stats(request: Request) -> dict:
    _manager(request)
    return svc.log_stats()


@router.get("/rules")
def rule_check(request: Request) -> dict:
    """499 — 후보 규칙 점검(까닭별 맞힘률 · 헷갈리는 짝 · 관련 없음 유형 · 규칙 후보 다시 매기기)."""
    _manager(request)
    return svc.rule_check()


class RuleIn(BaseModel):
    key: str


@router.put("/rules")
def apply_rule(payload: RuleIn, request: Request) -> dict:
    user = _manager(request)
    if user.role == who.MEMBER:
        raise HTTPException(status_code=403, detail="후보 규칙은 팀장이 고릅니다(팀 공통).")
    _run(lambda: svc.apply_rule(payload.key))
    return svc.rule_check()


@router.put("/options")
def put_options(payload: OptionsIn, request: Request) -> dict:
    _manager(request)
    return _run(lambda: svc.save_options(svc.current_owner(), payload.model_dump()))


class ManyIn(BaseModel):
    ids: list[str]
    status: str


@router.post("/decide-many")
def decide_many(payload: ManyIn, request: Request) -> dict:
    """511 — 고른 여러 건을 한 번에 관련 없음(초안함에서 지우기) · 나중에 · 다시 새로."""
    user = _manager(request)
    return _run(lambda: svc.decide_many(payload.ids, payload.status, user.name or settings_service.current_author()))


class MuteIn(BaseModel):
    addresses: list[str]
    mute: bool = True


@router.post("/mute")
def mute(payload: MuteIn, request: Request) -> dict:
    """511 — 보낸 사람 막기(앞으로 가져오면 바로 관련 없음) · 풀기. 사람마다 따로(자기 초안함)."""
    user = _manager(request)
    return _run(lambda: svc.mute(payload.addresses, payload.mute, user.name or settings_service.current_author()))


@router.post("/assign")
def assign(payload: AssignIn, request: Request, conn: sqlite3.Connection = Depends(get_db)) -> dict:
    user = _manager(request)
    if svc.target_kind(conn, payload.project_id) is None:   # 490 — 과제 또는 아직 판정 전인 접수
        raise HTTPException(status_code=404, detail="과제(또는 검토 중인 접수)를 찾을 수 없습니다.")
    _member_target(conn, user, payload.project_id)
    return {"assigned": _run(lambda: svc.assign(payload.ids, payload.project_id))}


@router.get("/{draft_id}")
def get_draft(draft_id: str, request: Request) -> dict:
    _manager(request)
    return _run(lambda: svc.get(draft_id))


@router.patch("/{draft_id}")
def patch_draft(draft_id: str, payload: DraftPatch, request: Request) -> dict:
    _manager(request)
    return _run(lambda: svc.update(draft_id, payload.model_dump()))


@router.post("/{draft_id}/decide")
def decide(draft_id: str, payload: DecideIn, request: Request) -> dict:
    user = _manager(request)
    return _run(lambda: svc.decide(draft_id, payload.status, user.name or settings_service.current_author()))


@router.post("/{draft_id}/save")
def save(draft_id: str, payload: SaveIn, request: Request, conn: sqlite3.Connection = Depends(get_db)) -> dict:
    user = _manager(request)
    author = user.name if user.role in (who.LEADER, who.MEMBER) and user.name else settings_service.current_author()
    if user.role == who.MEMBER:
        target = str(payload.project_id or _run(lambda: svc.get(draft_id)).get("project_id") or "")
        _member_target(conn, user, target)
    result = _run(lambda: svc.save_to_entry(conn, draft_id, payload.model_dump(), author))
    if user.role == who.MEMBER and result.get("kind") != "intake":
        from ..services import edits

        edits.record(user.name, "member", "진행일지 추가", result["project_id"], result["entry_id"])   # 팀장 홈 "팀원이 고친 것"
    return result


@router.get("/{draft_id}/files/{name}")
def download(draft_id: str, name: str, request: Request):
    _manager(request)
    from .attachments import file_response

    path = _run(lambda: svc.attachment_path(draft_id, name))
    return file_response(path)


@router.post("/{draft_id}/already")
def mark_already(draft_id: str, payload: AlreadyIn, request: Request, conn: sqlite3.Connection = Depends(get_db)) -> dict:
    """485 — 이미 진행일지에 넣은 메일: 일지는 만들지 않고 넘김(바르게 맞힌 경우로 기록)."""
    user = _manager(request)
    if svc.target_kind(conn, payload.project_id) is None:   # 490 — 과제 또는 아직 판정 전인 접수
        raise HTTPException(status_code=404, detail="과제(또는 검토 중인 접수)를 찾을 수 없습니다.")
    _member_target(conn, user, payload.project_id)
    return _run(lambda: svc.mark_already(draft_id, payload.project_id, user.name or settings_service.current_author()))


@router.post("/{draft_id}/undo")
def undo_already(draft_id: str, request: Request) -> dict:
    """492 — [이미 반영]으로 넘긴 것을 되돌림(다시 새로)."""
    user = _manager(request)
    return _run(lambda: svc.undo_already(draft_id, user.name or settings_service.current_author()))



class AiIn(BaseModel):
    detail: bool = False
    body: str | None = None      # 509 — 화면에서 고친 본문(저장 전). 없으면 초안에 저장된 본문


@router.post("/{draft_id}/reread")
def reread(draft_id: str, request: Request) -> dict:
    """509 — 예전 모양 초안을 메일 서버에서 다시 읽어 표 · 그림 · 전달 내용을 살린다. **쓰기 줄(get_db)을 잡지 않는다**."""
    _manager(request)
    return _run(lambda: svc.reread(svc.current_owner(), draft_id, connect))


@router.post("/{draft_id}/ai-summary")
def ai_summary(draft_id: str, payload: AiIn, request: Request) -> dict:
    """498 — 고른 메일을 사내 LLM 으로 요약(5줄 내외 · [더 자세히] 최대 20줄) + 확인 필요사항(최대 5개).
    사내 LLM 연동이 켜져 있을 때만. **쓰기 줄(get_db)을 잡지 않는다** — 답을 기다리는 동안 다른 저장이 막히지 않게.
    메일 본문 · 답은 남기지 않는다(분류 기록에는 요약을 썼는지만)."""
    from ..services import llm

    _manager(request)
    data = llm.load()
    if not (data["enabled"] and data["url"]):
        raise HTTPException(status_code=409, detail="사내 LLM 연동이 꺼져 있습니다 — 서버 PC 의 설정 › 연동에서 켜 주세요.")
    prompt = _run(lambda: svc.ai_prompt(draft_id, payload.detail, payload.body))
    try:
        result = llm.chat(prompt, system=svc.AI_SYSTEM)
    except llm.LlmError as exc:
        raise HTTPException(status_code=exc.status, detail=str(exc)) from exc
    svc.mark_ai_used(draft_id, payload.detail)
    return {"text": result.get("text", ""), "model": result.get("model"), "elapsed_ms": result.get("elapsed_ms"), "usage": result.get("usage"),
            "detail": payload.detail}
