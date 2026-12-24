"""524 — 너무 긴 진행일지를 사내 LLM 으로 **미리** 정리해 두고, 사람이 확인한 뒤 일지 맨 위에 넣는다.

* **대상:** 주차별 엑셀에서 "확인필요" 로 나올 일지(올해 · 지난해). 확정한 보고가 있는 주는 보고를 쓰므로 대상이 아니다.
* **언제:** 서버 PC 의 프로그램이 1분마다 살펴(`tick`) 평일 19시 ~ 다음 날 8시 · 주말에는 쉬지 않고 이어서,
  근무 시간에는 LLM 을 함께 쓰는 사람이 느려지지 않게 **30분마다 한 건씩** 정리한다.
  급하면 화면의 [지금 정리](고른 주만 할 수도 있다).
* **한 건에 한 번만:** 결과를 `.entry-summaries/summaries.json` 에 둔다. 열쇠는 (과제 · 날짜 · 본문)의 해시라, 본문을 고친 일지만 다시 정리한다.
* **일지는 그대로:** 넣기(`insert`)를 누르기 전까지 일지 파일은 건드리지 않는다. 넣으면 맨 위에 `## 요약`, 원문은 그 아래에 한 글자도 안 바뀐다.
* 프롬프트는 보고의 [AI 요약 프롬프트](실 주요업무) 앞 · 뒤 글을 그대로 쓰고, 주간업무 양식과 **과제 상세 정보 · 개요**(배경 · 목적 · 흐름을 알게 — 참고용)를 덧붙인다. 보낸 글은 남기지 않는다.
"""
from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import threading
import time
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Callable

from .. import clock
from ..config import get_settings

ROOT_NAME = ".entry-summaries"
MAX_TRIES = 3                  # 같은 글이 세 번 실패하면 더 보내지 않는다([다시 정리] 로만)
STOP_AFTER_FAILS = 3           # 잇따라 세 건 실패하면(LLM 서버가 꺼짐 등) 이번에는 멈추고 나중에
RETRY_MINUTES = 30             # 근무 시간의 간격 · 업무 외 시간에는 다 했거나 멈춘 뒤 다시 살피기까지
KEEP_DAYS = 60                 # 맞는 일지가 없어진(고침 · 지움 · 넣음) 정리본을 두는 날
MIN_TIMEOUT = 600              # 밤에는 기다리는 사람이 없다 — 건당 10분까지
BODY_MAX = 45_000

FORMAT_RULES = """출력 형식 (위의 지시와 다르면 이 형식을 따르세요)
- 첫 단계는 "- 배경 : ", "- 목적 : ", "- 내용 : ", "- 진행 : ", "- 계획 : " 다섯 가지만 이 순서로 한 번씩만 씁니다. 현황 · 문제점은 배경, 목표는 목적, 결과 · 이슈 · 조치는 진행, 일정은 계획에 넣습니다. 원문에 없는 항목은 줄을 쓰지 않습니다
- 자세한 것은 그 아래에 두 칸 들여 "  - " 로 씁니다. 항목마다 4줄까지
- 계획은 1~2줄로 씁니다. 원문에 계획이 있으면 빼지 마세요
- 전체 12줄 안으로 씁니다
- [과제 상세 정보]와 [과제 개요]는 배경 · 목적과 전체 흐름을 이해하기 위한 참고입니다. "배경" · "목적" 한 줄은 개요에서 가져와도 되지만, "내용" · "진행" · "계획"은 [진행 내용]에 있는 것만 씁니다
- 개요에 있는 계획 · 목표치를 이번에 한 일이나 달성한 결과처럼 쓰지 마세요
- 메일의 인사말 · 자기소개 · 서명 · 발신 · 수신 · 참조는 옮기지 않습니다
- 제목, 설명, 표, 코드 블록, 첨부 파일 이름 · 링크는 쓰지 않습니다"""

_lock = threading.RLock()
_job: dict[str, Any] = {"running": False}
_cancel = threading.Event()
_next_look: datetime | None = None


class SummaryError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


# ── 보관 ─────────────────────────────────────────────────

def _file(root: Path | None = None) -> Path:
    return (root or get_settings().vault_dir) / ROOT_NAME / "summaries.json"


def _read(root: Path | None = None) -> dict[str, Any]:
    try:
        data = json.loads(_file(root).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    if not isinstance(data, dict):
        data = {}
    items = data.get("items")
    return {"auto": data.get("auto") is not False,
            "items": {k: v for k, v in items.items() if isinstance(v, dict)} if isinstance(items, dict) else {}}


def _change(edit: Callable[[dict[str, Any]], None], root: Path | None = None) -> dict[str, Any]:
    from .settings import write_atomic

    with _lock:
        data = _read(root)
        edit(data)
        write_atomic(_file(root), json.dumps(data, ensure_ascii=False, indent=1))
        return data


def key_of(project_id: str, day: str, body: str | None) -> str:
    return hashlib.sha1("\x00".join((project_id, str(day), (body or "").strip())).encode("utf-8")).hexdigest()[:20]


def ready_texts() -> dict[str, str]:
    """엑셀이 쓰는 정리본 — 열쇠 → 글(안 쓰기로 한 것 · 실패한 것은 뺀다)."""
    return {k: v["text"] for k, v in _read()["items"].items() if v.get("state") == "ready" and v.get("text")}


def as_is_keys() -> set[str]:
    """528 — [원문 그대로 쓰기]로 정한 일지의 열쇠. 엑셀이 "확인필요"로 세지 않고 원문을 들어가는 만큼 넣는다."""
    return {k for k, v in _read()["items"].items() if v.get("state") == "skip"}


# ── 프롬프트 · 답 다듬기 ─────────────────────────────────────

def prompt(conn: sqlite3.Connection, entry: dict[str, Any], project_title: str) -> str:
    from . import ai_prompt
    from . import settings as settings_service
    from .weekly_excel import plain_source

    body = plain_source(entry["body"])
    if len(body) > BODY_MAX:
        body = body[:BODY_MAX] + "\n(뒤는 줄임)"
    parts = [settings_service.ai_prompt_prefix("sil"), settings_service.ai_prompt_suffix("sil"), FORMAT_RULES,
             f"과제: {project_title}\n날짜: {entry['date']}\n제목: {entry['title'] or ''}",
             *ai_prompt.context(conn, entry["project_id"], entry.get("overview")), f"--- 진행 내용 ---\n{body}"]
    return "\n\n".join(part.strip() for part in parts if part.strip()) + "\n"


def tidy(text: str) -> str:
    """LLM 답 → 일지에 넣을 글. 생각 과정 · 코드 울타리 · 인사말을 걷고, 머리글은 목록 줄로 바꾼다(일지의 구분이 깨지지 않게)."""
    text = re.sub(r"<think>.*?</think>", "", text or "", flags=re.S | re.I)
    text = re.sub(r"^.*</think>", "", text, flags=re.S | re.I)
    lines = [line.rstrip() for line in text.replace("\r\n", "\n").expandtabs(4).split("\n") if not re.match(r"^\s*```", line)]
    first = next((i for i, line in enumerate(lines) if re.match(r"^\s*(?:[-*•○]|#{1,6}\s|\d+[.)])", line)), None)
    if first is not None:
        lines = lines[first:]                       # "다음은 요약입니다:" 같은 앞말
    out = []
    for line in lines:
        head = re.match(r"^\s*#{1,6}\s*(.+?)\s*#*$", line)
        if head:
            name = head.group(1).strip("* ")
            if re.match(r"^(주간\s*)?(업무\s*)?(보고\s*)?요약", name):
                continue
            line = f"- {name}"
        if line.strip() and not re.fullmatch(r"\s*[-*_]{3,}\s*", line):
            out.append(re.sub(r"^(\s*)[*•]\s", r"\1- ", line))
    return "\n".join(out).strip()


# ── 대상 찾기 ──────────────────────────────────────────────

def _rows(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    from .projects import NOT_SYSTEM_ENTRY

    return [dict(row) for row in conn.execute(
        "SELECT e.id, e.project_id, e.date, e.title, e.body, p.title AS project_title, p.body AS overview FROM entry e JOIN project p ON p.id = e.project_id"
        f" WHERE {NOT_SYSTEM_ENTRY} ORDER BY e.date DESC, e.id DESC")]


def targets(conn: sqlite3.Connection, mondays: list[date] | None = None) -> list[dict[str, Any]]:
    """아직 정리하지 않은 "확인필요" 일지 — 최근 것부터."""
    from . import weekly_excel

    this_year = clock.today().isocalendar()[0]
    years = sorted({weekly_excel.thursday(day).year for day in mondays}) if mondays else [this_year - 1, this_year]
    wanted = {day.isoformat() for day in mondays} if mondays else None
    ids = {check["entry_id"] for year in years for week in weekly_excel.week_list(conn, year)
           if wanted is None or week["monday"] in wanted for check in week["checks"] if check["entry_id"]}
    known = _read()["items"]
    out = []
    for row in _rows(conn) if ids else []:
        if row["id"] not in ids:
            continue
        kept = known.get(key_of(row["project_id"], row["date"], row["body"]))
        if kept and (kept.get("state") in ("ready", "skip") or int(kept.get("tries") or 0) >= MAX_TRIES):
            continue
        out.append(row)
    return out


# ── 돌리기 ────────────────────────────────────────────────

def off_hours(now: datetime | None = None) -> bool:
    from .mail_drafts import _in_work_hours

    return not _in_work_hours((now or clock.now()).replace(tzinfo=None))


def llm_on() -> bool:
    from . import llm

    data = llm.load()
    return bool(data["enabled"] and data["url"])


def _one(row: dict[str, Any], root: Path) -> str | None:
    """한 건을 보내고 결과를 적는다. 실패하면 그 사유. DB 는 보낼 글을 만드는 동안만 짧게 연다(답은 몇 분 걸린다)."""
    from ..db import connect
    from . import llm

    key = key_of(row["project_id"], row["date"], row["body"])
    started = time.monotonic()
    conn = connect()
    try:
        text_to_send = prompt(conn, row, row["project_title"])
    finally:
        conn.close()
    try:
        answer = llm.chat(text_to_send, timeout=max(MIN_TIMEOUT, int(llm.load()["timeout"])))
        text = tidy(answer.get("text", ""))
        error = None if text else "답이 비어 있습니다."
    except llm.LlmError as exc:
        answer, text, error = {}, "", str(exc)

    def edit(data: dict[str, Any]) -> None:
        old = data["items"].get(key, {})
        data["items"][key] = {"state": "failed" if error else "ready", "text": text, "error": error, "model": answer.get("model"),
                              "seconds": round(time.monotonic() - started), "at": clock.now().replace(tzinfo=None).isoformat(timespec="minutes"),
                              "tries": int(old.get("tries") or 0) + 1 if error else 0}
    _change(edit, root)
    return error


def _run(rows: list[dict[str, Any]], manual: bool, root: Path) -> None:
    global _next_look
    fails = 0
    try:
        for row in rows:
            if _cancel.is_set() or (not manual and _job["done"] and not off_hours()):      # 근무 시간에는 한 건만
                break
            with _lock:
                _job.update(current=f"{row['date']} {row['title'] or ''}".strip())
            error = _one(row, root)
            fails = fails + 1 if error else 0
            with _lock:
                _job["done"] += 1
                if error:
                    _job["failed"] += 1
                    _job["error"] = error
            if fails >= STOP_AFTER_FAILS:
                break
    except Exception as exc:  # noqa: BLE001 — 한 번의 실패가 서버를 흔들지 않게
        with _lock:
            _job["error"] = f"정리하다 멈췄습니다 — {type(exc).__name__}: {exc}"
    finally:
        with _lock:
            _job.update(running=False, current=None)
        _next_look = clock.now().replace(tzinfo=None) + timedelta(minutes=RETRY_MINUTES)


def start(rows: list[dict[str, Any]], manual: bool) -> None:
    with _lock:
        if _job.get("running"):
            raise SummaryError("이미 정리하고 있습니다.", 409)
        _cancel.clear()
        _job.clear()
        _job.update(running=True, manual=manual, total=len(rows), done=0, failed=0, error=None, current=None)
    threading.Thread(target=_run, args=(rows, manual, get_settings().vault_dir), name="entry-summaries", daemon=True).start()


def stop() -> None:
    _cancel.set()


def tick(connect_db: Callable[[], sqlite3.Connection], now: datetime | None = None) -> str:
    """1분마다 — 정리할 것이 있으면 시작한다(근무 시간에는 최근 것 한 건)."""
    global _next_look
    now = (now or clock.now()).replace(tzinfo=None)
    if _job.get("running"):
        return "running"
    if get_settings().mode == "demo" or not llm_on() or not _read()["auto"]:
        return "off"
    if _next_look and now < _next_look:
        return "wait"
    conn = connect_db()
    try:
        rows = targets(conn)
        _prune(conn, now)
    finally:
        conn.close()
    if not rows:
        _next_look = now + timedelta(minutes=RETRY_MINUTES)
        return "nothing"
    start(rows if off_hours(now) else rows[:1], manual=False)
    return "started"


def _prune(conn: sqlite3.Connection, now: datetime) -> None:
    alive = {key_of(row["project_id"], row["date"], row["body"]) for row in _rows(conn)}
    limit = (now - timedelta(days=KEEP_DAYS)).isoformat()
    old = [k for k, v in _read()["items"].items() if k not in alive and str(v.get("at") or "") < limit]
    if old:
        _change(lambda data: [data["items"].pop(k, None) for k in old])


# ── 화면 ─────────────────────────────────────────────────

def matched(conn: sqlite3.Connection) -> list[tuple[str, dict[str, Any], dict[str, Any]]]:
    known = _read()["items"]
    if not known:
        return []
    pairs = ((key_of(row["project_id"], row["date"], row["body"]), row) for row in _rows(conn))
    return [(key, row, known[key]) for key, row in pairs if key in known]


def _waiting(conn: sqlite3.Connection, states: tuple[str, ...]) -> list[tuple[str, dict[str, Any], dict[str, Any]]]:
    """확인을 기다리는 정리본. 일지에 이미 요약이 있거나 보고 양식으로 썼으면 볼 것이 없다(529 · 530)."""
    from .weekly_excel import is_settled

    return [found for found in matched(conn) if found[2].get("state") in states and not is_settled(found[1]["body"])]


def listing(conn: sqlite3.Connection) -> dict[str, Any]:
    items = [{"key": key, "entry_id": row["id"], "project_id": row["project_id"], "project_title": row["project_title"], "date": row["date"],
              "title": row["title"], "text": kept.get("text") or "", "state": kept.get("state"), "error": kept.get("error"),
              "seconds": kept.get("seconds"), "at": kept.get("at")}
             for key, row, kept in _waiting(conn, ("ready", "failed"))]
    with _lock:
        job = dict(_job)
    return {"items": items, "auto": _read()["auto"], "llm": llm_on(), "off_hours": off_hours(), "left": len(targets(conn)), "job": job}


def ready_count(conn: sqlite3.Connection) -> int:
    return len(_waiting(conn, ("ready",)))


def _find(conn: sqlite3.Connection, key: str) -> tuple[dict[str, Any], dict[str, Any]]:
    for found, row, kept in matched(conn):
        if found == key:
            return row, kept
    raise SummaryError("그 사이 진행일지가 바뀌었거나 지워졌습니다 — 목록을 새로 고쳐 주세요.", 409)


def original(conn: sqlite3.Connection, key: str) -> dict[str, Any]:
    row, _ = _find(conn, key)
    return {"body": row["body"] or "", "project_id": row["project_id"], "entry_id": row["id"]}


def with_summary(body: str, text: str) -> str:
    """`## 요약` + 정리본 + 원문. 원문이 머리글로 시작하지 않으면 요약에 이어지지 않게 `## 원문` 을 세운다."""
    head = "" if re.match(r"^\s*#{1,6}\s", body) else "## 원문\n\n"
    return f"## 요약\n\n{text.strip()}\n\n{head}{body.lstrip(chr(10))}"


def insert(conn: sqlite3.Connection, key: str, text: str | None = None) -> int:
    """정리본(고쳤으면 고친 글)을 일지 맨 위에 넣는다. 일지 번호를 돌려준다."""
    from . import entries

    row, kept = _find(conn, key)
    text = tidy(text) if text is not None else kept.get("text") or ""
    if not text:
        raise SummaryError("넣을 정리본이 비어 있습니다.")
    entries.update_entry(conn, row["id"], {"body": with_summary(row["body"] or "", text)})
    _change(lambda data: data["items"].pop(key, None))
    return row["id"]


def keep_text(conn: sqlite3.Connection, key: str, text: str) -> None:
    """아직 넣지 않고 고친 글만 적어 둔다(엑셀에도 고친 글이 나간다)."""
    _find(conn, key)
    text = tidy(text)
    if not text:
        raise SummaryError("정리본이 비어 있습니다.")
    _change(lambda data: data["items"][key].update(text=text, state="ready", error=None))


def skip(conn: sqlite3.Connection, keys: list[str]) -> None:
    """528 [원문 그대로 쓰기] — 원문이 이미 잘 정리돼 있다는 판단. 엑셀은 "확인필요" 대신 원문을 넣고, 일지를 고치기 전에는 다시 정리하지 않는다."""
    def edit(data: dict[str, Any]) -> None:
        for key in keys:
            if key in data["items"]:
                data["items"][key].update(state="skip")
    _change(edit)


def redo(conn: sqlite3.Connection, key: str) -> None:
    row, _ = _find(conn, key)
    start([row], manual=True)


def set_auto(on: bool) -> None:
    _change(lambda data: data.update(auto=bool(on)))
