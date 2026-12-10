"""팀 전체 일정 · 공지 (TODO 432) — 사람 없이 적어 팀 소식 · 홈 맨 위 공지 띠에 띄운다.

* 원본 — `team/notices/<날짜>-<제목>.md` 한 파일씩(머리: kind · title · date · end_date · memo · author · created_at).
  색인 표는 두지 않고 파일을 바로 읽는다(몇십 개 수준, 파일 시각으로 기억). 백업 · 되살리기는 데이터 폴더째라 함께 간다.
* 종류 — **공지**: 게시 기간(date ~ end_date, 비우면 date + 14일) 동안 홈 맨 위 띠에. **일정**: 다가오는 팀 일정(30일 안 ·
  진행 중)에 역량 활동과 날짜순으로 섞여 보인다. 역량 이력 · 팀역량 셈에는 들지 않는다.
* 쓰기는 서버 PC · 팀장 PC 만(팀원은 허용 목록에 없어 403), 읽기 전용 공유에는 보이지 않는다(share 막음).
"""
from __future__ import annotations

import re
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from .. import clock
from ..config import get_settings
from ..vault import markdown as md
from ..vault import paths

KINDS = ("공지", "일정")
NOTICE_DAYS = 14        # 공지 게시 기간 기본(끝 날을 비우면)
UPCOMING_DAYS = 30      # 다가오는 일정 — 역량 활동(activities.UPCOMING_DAYS)과 같은 창
TITLE_MAX = 80
MEMO_MAX = 200


class NoticeError(ValueError):
    pass


def folder() -> Path:
    return get_settings().vault_dir / "team" / "notices"


def _day(value: Any, label: str, required: bool) -> str | None:
    text = str(value or "").strip()
    if not text:
        if required:
            raise NoticeError(f"{label}을 적어 주세요.")
        return None
    try:
        return date.fromisoformat(text).isoformat()
    except ValueError as exc:
        raise NoticeError(f"{label}은 2026-12-15 처럼 적어 주세요.") from exc


def _clean(data: dict[str, Any]) -> dict[str, Any]:
    kind = str(data.get("kind") or "공지").strip()
    if kind not in KINDS:
        raise NoticeError("종류는 공지 · 일정 중 하나입니다.")
    title = " ".join(str(data.get("title") or "").split())
    if not title:
        raise NoticeError("제목을 적어 주세요.")
    if len(title) > TITLE_MAX:
        raise NoticeError(f"제목은 {TITLE_MAX}자까지입니다.")
    memo = " ".join(str(data.get("memo") or "").split())
    if len(memo) > MEMO_MAX:
        raise NoticeError(f"한 줄 메모는 {MEMO_MAX}자까지입니다.")
    start = _day(data.get("date"), "날짜", True)
    end = _day(data.get("end_date"), "끝 날", False)
    if end and end < start:
        raise NoticeError("끝 날이 시작 날보다 앞입니다.")
    return {"kind": kind, "title": title, "memo": memo, "date": start, "end_date": end}


def _id_of(path: Path) -> str:
    return path.stem


def _path_of(notice_id: str) -> Path:
    if not re.fullmatch(r"[^/\\.][^/\\]*", notice_id or ""):
        raise KeyError(notice_id)
    path = folder() / f"{notice_id}.md"
    if not path.is_file():
        raise KeyError(notice_id)
    return path


def _read(path: Path) -> dict[str, Any] | None:
    try:
        meta = md.load(path).meta
    except (OSError, ValueError):
        return None
    try:
        item = _clean(meta)
    except NoticeError:
        return None
    return {"id": _id_of(path), **item, "author": meta.get("author") or "", "created_at": meta.get("created_at") or ""}


def listing() -> list[dict[str, Any]]:
    base = folder()
    if not base.is_dir():
        return []
    items = [item for item in (_read(p) for p in sorted(base.glob("*.md"))) if item]
    items.sort(key=lambda i: (i["date"], i["id"]))
    return items


def _with_window(item: dict[str, Any], today: date) -> dict[str, Any]:
    start = date.fromisoformat(item["date"])
    if item["kind"] == "공지":
        end = date.fromisoformat(item["end_date"]) if item["end_date"] else start + timedelta(days=NOTICE_DAYS)
    else:
        end = date.fromisoformat(item["end_date"]) if item["end_date"] else start
    return {**item, "until": end.isoformat(), "days_left": (start - today).days,
            "ongoing": start < today <= end}


def active() -> dict[str, list[dict[str, Any]]]:
    """지금 띄울 것 — 공지(게시 기간 안) · 다가오는 일정(30일 안 · 진행 중)."""
    today = clock.today()
    notices, events = [], []
    for item in listing():
        item = _with_window(item, today)
        start, end = date.fromisoformat(item["date"]), date.fromisoformat(item["until"])
        if item["kind"] == "공지":
            if start <= today <= end:
                notices.append(item)
        elif end >= today and start <= today + timedelta(days=UPCOMING_DAYS):
            events.append(item)
    notices.sort(key=lambda i: (i["date"], i["id"]), reverse=True)   # 새 공지가 위
    return {"notices": notices, "events": events}


def create(data: dict[str, Any], author: str) -> dict[str, Any]:
    item = _clean(data)
    base = folder()
    base.mkdir(parents=True, exist_ok=True)
    stem = re.sub(r"[\\/:*?\"<>|\s.]+", "-", f"{item['date']}-{item['title']}").strip("-")[:60]
    target = paths.unique_path(base, stem, ".md")
    meta = {**item, "author": author or None, "created_at": clock.now().isoformat(timespec="seconds")}
    md.save(target, md.MarkdownDoc(meta, ""))
    return _read(target) or {}


def update(notice_id: str, data: dict[str, Any]) -> dict[str, Any]:
    path = _path_of(notice_id)
    doc = md.load(path)
    item = _clean({**doc.meta, **data})
    doc.meta = {**doc.meta, **item, "updated_at": clock.now().isoformat(timespec="seconds")}
    md.save(path, doc)
    return _read(path) or {}


def delete(notice_id: str) -> None:
    """지우지 않고 보관함으로(다른 기록과 같은 방식)."""
    from datetime import datetime

    from . import trash as trash_service

    path = _path_of(notice_id)
    item = _read(path) or {"kind": "공지", "title": path.stem, "date": ""}
    settings = get_settings()
    settings.trash_dir.mkdir(parents=True, exist_ok=True)
    target = paths.unique_path(settings.trash_dir, f"{path.stem}-{datetime.now():%Y%m%d%H%M%S}", ".md")
    paths.move(path, target)
    trash_service.record("notice", label=f"{item['kind']} · {item['date']} {item['title']}", moved_to=target, origin=path, project_id=None)


def split(q: str = "", year: str = "", offset: int = 0, limit: int = 20) -> dict[str, Any]:
    """438 — 지금 · 예정(모두)과 지난 것(새 것부터, 해 · 찾기 · 쪽 나눔)을 나눠 준다. 여러 해 쌓여도 창이 가볍게."""
    today = clock.today()
    current, past = [], []
    for item in listing():
        item = _with_window(item, today)
        (past if item["until"] < today.isoformat() else current).append(item)
    years = sorted({i["date"][:4] for i in past}, reverse=True)
    words = [w for w in (q or "").lower().split() if w]
    if words:
        match = lambda i: all(w in f"{i['title']} {i['memo']}".lower() for w in words)  # noqa: E731
        current = [i for i in current if match(i)]
        past = [i for i in past if match(i)]
    if year:
        past = [i for i in past if i["date"].startswith(year)]
    past.sort(key=lambda i: (i["until"], i["id"]), reverse=True)
    return {"items": current, "past": past[offset:offset + limit], "past_total": len(past), "past_years": years}
