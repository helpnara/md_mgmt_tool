from __future__ import annotations

import os
import re
import sqlite3
import tempfile
from datetime import date
from pathlib import Path
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel
from starlette.background import BackgroundTask

from .. import clock, share
from ..deps import get_db
from ..services import export as svc

router = APIRouter(prefix="/api", tags=["export"])


def _disposition(filename: str) -> str:
    # 한글 파일명은 RFC 5987 형식으로 보내되, 그것을 모르는 도구(curl -OJ 등)를 위해
    # ASCII 대체 이름도 함께 넣는다.
    ascii_name = re.sub(r"[^A-Za-z0-9._-]+", "-", filename).strip("-") or "export"
    return f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(filename)}"


def _attachment(content: bytes | str, filename: str, media_type: str) -> Response:
    body = content.encode("utf-8") if isinstance(content, str) else content
    return Response(content=body, media_type=media_type, headers={"Content-Disposition": _disposition(filename)})


@router.get("/team-summary")
def team_summary(year: str = Query(..., pattern=r"^\d{4}$"), conn: sqlite3.Connection = Depends(get_db)) -> dict:
    """366 (D10) — 연말 팀 성과 정리: 한 장 md(AI 없이 표와 숫자만)."""
    from ..services import team_summary as team_summary_service

    try:
        return team_summary_service.build(conn, year)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/weekly-excel/years")
def weekly_excel_years(conn: sqlite3.Connection = Depends(get_db)) -> dict:
    """518 — 주차별 엑셀을 만들 수 있는 해(진행일지가 있는 해)."""
    from ..services import weekly_excel

    return {"years": weekly_excel.years(conn)}


@router.get("/weekly-excel/weeks")
def weekly_excel_weeks(year: int = Query(..., ge=2000, le=2100), conn: sqlite3.Connection = Depends(get_db)) -> dict:
    """520 — 그 해의 주마다 일지 수와 "확인필요" 로 나올 일지."""
    from ..services import weekly_excel

    return {"weeks": weekly_excel.week_list(conn, year)}


# ── 524 긴 진행일지 정리(사내 LLM) — 서버 · 팀장 PC 만(share.BLOCKED_PREFIXES 의 /api/weekly-excel) ──────────

def _summary(run):
    from ..services import entry_summaries
    from ..vault.markdown import ExternalChangeError
    from ..vault.paths import FileInUseError

    try:
        return run(entry_summaries)
    except entry_summaries.SummaryError as exc:
        raise HTTPException(status_code=exc.status, detail=str(exc)) from exc
    except ExternalChangeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except FileInUseError as exc:
        raise HTTPException(status_code=423, detail=str(exc)) from exc


class SummaryKeys(BaseModel):
    keys: list[str]


class SummaryText(BaseModel):
    text: str


class SummaryInsert(BaseModel):
    text: str | None = None


class SummaryRun(BaseModel):
    weeks: list[date] | None = None


class SummaryAuto(BaseModel):
    auto: bool


@router.get("/weekly-excel/summaries")
def summaries(conn: sqlite3.Connection = Depends(get_db)) -> dict:
    return _summary(lambda svc_: svc_.listing(conn))


@router.get("/weekly-excel/summaries/count")
def summaries_count(conn: sqlite3.Connection = Depends(get_db)) -> dict:
    return _summary(lambda svc_: {"ready": svc_.ready_count(conn)})


@router.post("/weekly-excel/summaries/run")
def summaries_run(payload: SummaryRun, conn: sqlite3.Connection = Depends(get_db)) -> dict:
    """[지금 정리] — 업무 시간에도. `weeks` 를 주면 그 주들의 확인필요만."""
    def run(svc_):
        if not svc_.llm_on():
            raise svc_.SummaryError("사내 LLM 연동이 꺼져 있습니다 — 서버 PC 의 설정 › 연동에서 켜 주세요.", 409)
        rows = svc_.targets(conn, payload.weeks)
        if not rows:
            raise svc_.SummaryError("새로 정리할 일지가 없습니다.", 409)
        svc_.start(rows, manual=True)
        return {"total": len(rows)}
    return _summary(run)


@router.post("/weekly-excel/summaries/stop")
def summaries_stop() -> dict:
    _summary(lambda svc_: svc_.stop())
    return {"ok": True}


@router.put("/weekly-excel/summaries/auto")
def summaries_auto(payload: SummaryAuto) -> dict:
    _summary(lambda svc_: svc_.set_auto(payload.auto))
    return {"auto": payload.auto}


@router.post("/weekly-excel/summaries/skip")
def summaries_skip(payload: SummaryKeys, conn: sqlite3.Connection = Depends(get_db)) -> dict:
    _summary(lambda svc_: svc_.skip(conn, payload.keys))
    return {"ok": True}


@router.get("/weekly-excel/summaries/{key}")
def summary_original(key: str, conn: sqlite3.Connection = Depends(get_db)) -> dict:
    return _summary(lambda svc_: svc_.original(conn, key))


@router.put("/weekly-excel/summaries/{key}")
def summary_keep(key: str, payload: SummaryText, conn: sqlite3.Connection = Depends(get_db)) -> dict:
    _summary(lambda svc_: svc_.keep_text(conn, key, payload.text))
    return {"ok": True}


@router.post("/weekly-excel/summaries/{key}/insert")
def summary_insert(key: str, payload: SummaryInsert, conn: sqlite3.Connection = Depends(get_db)) -> dict:
    return _summary(lambda svc_: {"entry_id": svc_.insert(conn, key, payload.text)})


@router.post("/weekly-excel/summaries/{key}/redo")
def summary_redo(key: str, conn: sqlite3.Connection = Depends(get_db)) -> dict:
    _summary(lambda svc_: svc_.redo(conn, key))
    return {"ok": True}


@router.get("/weekly-excel")
def weekly_excel_file(year: int = Query(..., ge=2000, le=2100), weeks: str | None = Query(None, max_length=800), conn: sqlite3.Connection = Depends(get_db)) -> Response:
    """518 — 그 해 진행일지를 과제 × 주차 엑셀로. 팀 전체 일지가 한 파일에 모이므로 서버 · 팀장 PC 만(share.BLOCKED_PREFIXES).
    `weeks` — 고른 주만(520): 그 주들의 월요일을 쉼표로."""
    from ..services import weekly_excel

    try:
        mondays = [date.fromisoformat(day) for day in weeks.split(",")] if weeks is not None else None
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="주를 읽을 수 없습니다 — 창을 닫았다 다시 열어 골라 주세요.") from exc
    try:
        content, label = weekly_excel.build(conn, year, mondays)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return _attachment(content, f"주차별 주요이슈 {label} ({clock.today().isoformat()}).xlsx",
                       "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


@router.get("/backup")
def backup_everything(
    assets: str = Query("all", pattern="^(all|none)$"),
    conn: sqlite3.Connection = Depends(get_db),
) -> Response:
    """vault 전체 백업. 설정 화면에서 내려받는다.

    zip 을 **임시 파일에 흘려 쓴 뒤** 그 파일을 내려보내고, 다 보내면 지운다 (TODO 202 ⑬) — 첨부가 GB 여도
    메모리에 통째로 올리지 않는다. `assets=none` 이면 첨부(`assets/`)를 뺀 문서만 (TODO 197 ③).
    """
    from ..services import backup_jobs, workspace

    with_assets = assets != "none"
    # 작업 파일은 데이터 폴더 드라이브의 `.work/` 에(TODO 267 — %TEMP% 는 C: 라 모자랐다) · 쓰기 전에 남은 자리를 본다
    folder = workspace.work_dir("backup")
    try:
        workspace.ensure_space(folder, backup_jobs.estimate(with_assets)["bytes"], "전체 백업 만들기")
    except workspace.SpaceError as exc:
        raise HTTPException(status_code=507, detail=str(exc)) from exc
    fd, tmp_name = tempfile.mkstemp(dir=str(folder), prefix="과제이력-백업-", suffix=".zip.part")
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as handle:
            svc.write_backup_all(handle, assets=with_assets)
    except OSError as exc:
        tmp_path.unlink(missing_ok=True)
        if exc.errno == 28:
            raise HTTPException(status_code=507, detail=str(workspace.space_error_from(exc, folder, "전체 백업"))) from exc
        raise
    except BaseException:
        tmp_path.unlink(missing_ok=True)
        raise
    filename = svc.backup_all_filename(with_assets)
    return FileResponse(
        tmp_path,
        media_type="application/zip",
        headers={"Content-Disposition": _disposition(filename)},
        background=BackgroundTask(tmp_path.unlink, missing_ok=True),
    )


# ── 전체 백업 — 뒤에서 만들고 진행을 보인다 (TODO 266) ──────────────────────

class BackupJobIn(BaseModel):
    assets: bool = True


@router.get("/backup/estimate")
def backup_estimate(assets: str = Query("all", pattern="^(all|none)$")) -> dict:
    """담을 파일 수 · 크기(문서 · 첨부) · 작업 자리의 남은 자리 — 시작 전에 보인다."""
    from ..services import backup_jobs

    return backup_jobs.estimate(assets != "none")


@router.post("/backup/jobs", status_code=201)
def backup_job_start(payload: BackupJobIn) -> dict:
    from ..services import backup_jobs, workspace

    try:
        return backup_jobs.start(payload.assets).as_dict()
    except workspace.SpaceError as exc:
        raise HTTPException(status_code=507, detail=str(exc)) from exc


@router.get("/backup/jobs/current")
def backup_job_current() -> dict:
    """지금 작업(없으면 null) — 다른 화면에 갔다 와도 이어 보이게."""
    from ..services import backup_jobs

    job = backup_jobs.current()
    return {"job": job.as_dict() if job else None}


@router.get("/backup/jobs/{job_id}")
def backup_job_status(job_id: str) -> dict:
    from ..services import backup_jobs

    try:
        return backup_jobs.get(job_id).as_dict()
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="그 백업 작업이 없습니다(프로그램을 다시 켰거나 이미 받았습니다).") from exc


@router.post("/backup/jobs/{job_id}/cancel")
def backup_job_cancel(job_id: str) -> dict:
    from ..services import backup_jobs

    try:
        return backup_jobs.cancel(job_id).as_dict()
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="그 백업 작업이 없습니다.") from exc


@router.get("/backup/jobs/{job_id}/file")
def backup_job_file(job_id: str) -> Response:
    """다 만든 zip 을 내려보내고, 다 보내면 지운다."""
    from ..services import backup_jobs

    try:
        job = backup_jobs.take(job_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="아직 다 만들지 않았거나 이미 받은 백업입니다.") from exc
    return FileResponse(job.path, media_type="application/zip", headers={"Content-Disposition": _disposition(job.filename)},
                        background=BackgroundTask(backup_jobs.release, job_id))


@router.get("/projects/{project_id}/export")
def export_project(
    request: Request,
    project_id: str,
    format: str = Query("zip", pattern="^(md|zip|html|backup)$"),
    assets: str = Query("zip", pattern="^(zip|inline|link)$"),
    include_reports_full: bool = False,
    job: str = Query("", max_length=64),
    conn: sqlite3.Connection = Depends(get_db),
) -> Response:
    """과제 이력을 한 덩어리로 내보낸다.

    - md   : 마크다운 한 파일 (assets=inline이면 이미지를 파일 안에 심는다)
    - zip  : 병합 마크다운 + 참조된 첨부 (압축을 풀면 링크가 그대로 살아 있다)
    - html : 이미지까지 담긴 단일 HTML
    - backup: 과제 폴더 원본 구조 그대로 — **읽기 전용 공유의 바깥에는 열지 않는다** (TODO 206 ㉙, 결정 ④):
      화면에 없는 수기 파일까지 통째로 나간다. md · zip · html 내보내기는 바깥에서도 된다.
    """
    from .. import who

    # 팀장 PC(TODO 247)는 팀의 자료를 맡은 쪽이라 연다 — 전체 백업을 내려받을 수 있는 것과 같다
    if format == "backup" and share.is_remote(request) and not who.of(request).manages:
        raise HTTPException(status_code=403, detail=share.READONLY_DETAIL)
    from ..services import running, workspace

    # 화면은 `job` 을 붙여 보내고 /api/running?key= 로 진행을 본다(TODO 268) — 링크로 받는 일이라 끝났는지도 거기서 안다
    try:
        with running.track("과제 내보내기", job):
            if format in ("zip", "backup"):
                # zip 은 데이터 폴더 드라이브의 작업 자리에 흘려 쓰고 보낸 뒤 지운다 — 첨부가 GB 여도 메모리에 올리지 않는다
                import uuid

                folder = workspace.work_dir("export")
                part = folder / f"{uuid.uuid4().hex}.zip.part"
                try:
                    if format == "zip":
                        filename = svc.write_export_zip(conn, project_id, part, include_reports_full,
                                                        progress=running.phase("zip 만들기"))
                    else:
                        filename = svc.write_backup_zip(conn, project_id, part, progress=running.phase("zip 만들기"))
                    done = part.with_suffix("")
                    part.replace(done)
                except BaseException:
                    part.unlink(missing_ok=True)
                    raise
                return FileResponse(done, media_type="application/zip", headers={"Content-Disposition": _disposition(filename)},
                                    background=BackgroundTask(lambda: done.unlink(missing_ok=True)))
            if format == "html":
                filename, text = svc.export_html(conn, project_id, include_reports_full)
                return _attachment(text, filename, "text/html; charset=utf-8")

            filename, text, _ = svc.merged_markdown(conn, project_id, assets, include_reports_full)
            return _attachment(text, filename, "text/markdown; charset=utf-8")
    except workspace.SpaceError as exc:
        raise HTTPException(status_code=507, detail=str(exc)) from exc
    except OSError as exc:
        if exc.errno == 28:
            raise HTTPException(status_code=507, detail=str(workspace.space_error_from(exc, workspace.work_dir("export"), "과제 내보내기"))) from exc
        raise
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="과제를 찾을 수 없습니다.") from exc
