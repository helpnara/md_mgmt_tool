"""일지 속 남은 할 일(`- [ ]`) 모아 보기 (TODO 345 — 전수 검토 B2).

321 에서 읽기 화면의 할 일을 체크할 수 있게 됐지만, 할 일이 일지마다 흩어져 과제 · 사람 · 팀 단위로 "아직 남은 것" 을
볼 곳이 없었다. 색인에 든 본문(과제 개요 · 진행일지)에서 빈 체크박스 줄을 읽는다 — 따로 표를 두지 않아 파일이 그대로 원본이다.
완료 · 중단 과제의 할 일은 세지 않는다(끝난 일).
"""
from __future__ import annotations

import re
import sqlite3
from typing import Any

from ..config import FINISHED_STATUSES

# 321 의 화면 규칙과 같은 모양 — 글머리(- * +) 또는 번호(1. 1)) 뒤 [ ] (코드 블록 안은 뺀다)
OPEN_TASK = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+\[ \]\s+(.+?)\s*$")


_DUE_PATTERNS = (
    re.compile(r"(?<!\d)(?P<y>20\d\d)[-./](?P<m>\d{1,2})[-./](?P<d>\d{1,2})(?!\d)"),
    re.compile(r"(?<![\w./])(?P<m>\d{1,2})/(?P<d>\d{1,2})(?![\d/.])"),
    re.compile(r"(?P<m>\d{1,2})월\s*(?P<d>\d{1,2})일"),
)


# 428 — 기한 표시 `(~12/10)` · `(~2026-12-10)` · `(~12월 10일)` — 서식 띠 [기한] 이 넣는다. 있으면 이것만 본다
DUE_MARK = re.compile(r"\(~\s*([^)]+?)\s*\)")

# 437 — 팀 표기(괄호 안, 앞에 ~ 가 붙기도): (12/13) · (12/초) · (12/중) · (12/말) · (12월) · (26.12월) · (27년).
# 기한은 그 기간의 **끝 날**까지 — 초순 10일 · 중순 20일 · 말/월 말일 · 해 12월 31일.
PAREN = re.compile(r"\(\s*~?\s*([^()]{1,20}?)\s*\)")
NO_DUE = "기한 없음"   # [기한 아님] 이 줄 끝에 남기는 표시 — 글 속 날짜를 기한으로 읽지 않는다
_TEAM_FORMS = (
    ("ymd", re.compile(r"^(?P<y>20\d\d)[-./](?P<m>\d{1,2})[-./](?P<d>\d{1,2})$")),
    ("md", re.compile(r"^(?P<m>\d{1,2})/(?P<d>\d{1,2})$")),
    ("mdk", re.compile(r"^(?P<m>\d{1,2})월\s*(?P<d>\d{1,2})일$")),
    ("part", re.compile(r"^(?P<m>\d{1,2})/(?P<p>초|중|말)$")),
    ("ym", re.compile(r"^(?P<y>\d{2})\.\s*(?P<m>\d{1,2})월$")),
    ("m", re.compile(r"^(?P<m>\d{1,2})월$")),
    ("y", re.compile(r"^(?P<y>\d{2}|20\d\d)년$")),
)


def _month_end(year: int, month: int) -> "date":
    from datetime import date as date_cls, timedelta

    first_next = date_cls(year + (month == 12), 1 if month == 12 else month + 1, 1)
    return first_next - timedelta(days=1)


def _team_due(inner: str, today: "date") -> tuple[str, str] | None:
    """괄호 안 한 덩이를 팀 표기로 읽는다 → (기한 ISO, 딱지 글). 아니면 None."""
    from datetime import date as date_cls

    inner = inner.strip()
    for kind, pattern in _TEAM_FORMS:
        m = pattern.match(inner)
        if not m:
            continue
        g = m.groupdict()
        try:
            if kind == "y":
                year = int(g["y"]) + (2000 if len(g["y"]) == 2 else 0)
                return date_cls(year, 12, 31).isoformat(), inner
            month = int(g["m"])
            if not 1 <= month <= 12:
                return None
            explicit = g.get("y")
            year = (int(explicit) + (2000 if len(explicit) == 2 else 0)) if explicit else today.year
            if kind in ("ymd", "md", "mdk"):
                day = date_cls(year, month, int(g["d"]))
            elif kind == "part":
                day = date_cls(year, month, 10) if g["p"] == "초" else date_cls(year, month, 20) if g["p"] == "중" else _month_end(year, month)
            else:   # "m" · "ym"
                day = _month_end(year, month)
        except ValueError:
            return None
        if not explicit and (today - day).days > 183:
            try:
                day = day.replace(year=day.year + 1) if kind in ("ymd", "md", "mdk") or day.day <= 28 else _month_end(day.year + 1, day.month)
            except ValueError:
                return None
        return day.isoformat(), inner
    return None


def due_info(text: str, today: "date") -> dict | None:
    """437 — 기한 · 확정인가 · 딱지. 괄호 안 팀 표기(앞 ~ 포함)가 있으면 **확정**(첫 것), `(기한 없음)` 이면 기한 없음,
    아니면 옛 글처럼 글 속 날짜를 **추정**으로."""
    for found in PAREN.finditer(text):
        inner = found.group(1)
        if inner.strip() == NO_DUE:
            return None
        team = _team_due(inner, today)
        if team:
            return {"due": team[0], "certain": True, "label": team[1]}
    guess = _date_in(text, today)
    if guess:
        return {"due": guess, "certain": False, "label": f"{int(guess[5:7])}/{int(guess[8:10])}"}
    return None


def due_in(text: str, today: "date") -> str | None:
    """426 · 428 · 437 — 기한 ISO 만(확정 · 추정 구분 없이)."""
    info = due_info(text, today)
    return info["due"] if info else None


def _date_in(text: str, today: "date") -> str | None:
    from datetime import date as date_cls

    for pattern in _DUE_PATTERNS:
        match = pattern.search(text)
        if not match:
            continue
        parts = match.groupdict()
        try:
            year = int(parts["y"]) if parts.get("y") else today.year
            day = date_cls(year, int(parts["m"]), int(parts["d"]))
        except ValueError:
            continue
        if not parts.get("y") and (today - day).days > 183:
            try:
                day = day.replace(year=day.year + 1)
            except ValueError:
                continue
        return day.isoformat()
    return None


def tasks_in(text: str | None) -> list[tuple[int, str]]:
    """본문에서 남은 할 일 — (줄 번호 0부터, 글)."""
    out: list[tuple[int, str]] = []
    fenced = False
    for number, line in enumerate((text or "").split("\n")):
        if line.lstrip().startswith("```"):
            fenced = not fenced
            continue
        if fenced:
            continue
        match = OPEN_TASK.match(line)
        if match:
            out.append((number, match.group(1)))
    return out


def project_tasks(conn: sqlite3.Connection, project_id: str) -> list[dict[str, Any]]:
    """한 과제의 남은 할 일 — 개요 먼저, 그다음 진행일지 새것부터. 428 — 줄마다 기한(`due`, 없으면 None)."""
    from .. import clock

    today = clock.today()
    items = _project_tasks(conn, project_id)
    for item in items:
        info = due_info(item["text"], today)
        item["due"] = info["due"] if info else None
        item["due_certain"] = bool(info and info["certain"])
        item["due_label"] = info["label"] if info else ""
    return items


def _project_tasks(conn: sqlite3.Connection, project_id: str) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    row = conn.execute("SELECT body FROM project WHERE id = ?", (project_id,)).fetchone()
    if row is None:
        return items
    for line, text in tasks_in(row["body"]):
        items.append({"source": "overview", "entry_id": None, "date": None, "entry_title": "과제 개요", "line": line, "text": text})
    for entry in conn.execute("SELECT id, date, title, body FROM entry WHERE project_id = ? ORDER BY date DESC, COALESCE(created_at, '') DESC, id DESC", (project_id,)):
        for line, text in tasks_in(entry["body"]):
            items.append({"source": "entry", "entry_id": entry["id"], "date": entry["date"], "entry_title": entry["title"],
                          "line": line, "text": text})
    return items


def summary(conn: sqlite3.Connection, project_ids: list[str] | None = None, limit: int = 5) -> dict[str, Any]:
    """여러 과제의 남은 할 일 — 과제마다 수 · 전체 수 · 앞 몇 건(오래된 일지 것 먼저 — 오래 남은 일이 위)."""
    placeholders = ",".join("?" * len(FINISHED_STATUSES))
    where = f"p.status NOT IN ({placeholders})"
    params: list[Any] = [*FINISHED_STATUSES]
    if project_ids is not None:
        if not project_ids:
            return {"total": 0, "by_project": {}, "items": []}
        where += f" AND p.id IN ({','.join('?' * len(project_ids))})"
        params += project_ids
    by_project: dict[str, int] = {}
    items: list[dict[str, Any]] = []
    for project in conn.execute(f"SELECT p.id, p.title, p.body FROM project p WHERE {where} ORDER BY p.id", params).fetchall():
        for line, text in tasks_in(project["body"]):
            by_project[project["id"]] = by_project.get(project["id"], 0) + 1
            items.append({"project_id": project["id"], "project_title": project["title"], "entry_id": None, "date": None,
                          "line": line, "text": text})
    for entry in conn.execute(
            f"SELECT e.id, e.date, e.body, p.id AS pid, p.title AS ptitle FROM entry e JOIN project p ON p.id = e.project_id"
            f" WHERE {where} AND e.body LIKE '%[ ]%' ORDER BY e.date, COALESCE(e.created_at, ''), e.id", params).fetchall():
        for line, text in tasks_in(entry["body"]):
            by_project[entry["pid"]] = by_project.get(entry["pid"], 0) + 1
            items.append({"project_id": entry["pid"], "project_title": entry["ptitle"], "entry_id": entry["id"],
                          "date": entry["date"], "line": line, "text": text})
    # 389 — 끝난 앞 단계에서 넘어온 할 일도 뒤 단계(끝나지 않은 과제)의 것으로 센다
    linked = [r["project_id"] for r in conn.execute(
        f"SELECT DISTINCT pp.project_id FROM project_predecessor pp JOIN project p ON p.id = pp.project_id WHERE {where}", params)]
    for project_id in linked:
        title = conn.execute("SELECT title FROM project WHERE id = ?", (project_id,)).fetchone()
        for item in carried_tasks(conn, project_id):
            by_project[project_id] = by_project.get(project_id, 0) + 1
            items.append({"project_id": project_id, "project_title": title["title"] if title else "", "entry_id": item["entry_id"],
                          "date": item["date"], "line": item["line"], "text": item["text"], "from_project": item["from_project"],
                          "from_title": item["from_title"]})
    return {"total": len(items), "by_project": by_project, "items": items[:limit]}


# ── 389 앞 단계에서 넘어온 할 일 ─────────────────────────────────────────────
# 다년도 과제(선행 · 후속, 172)에서 앞 단계를 **완료 · 중단**하면 거기 남은 할 일이 어디에도 안 보였다(끝난 과제는 세지 않는다).
# 복사하지 않고 **앞 단계 것을 그대로 이어서 보인다** — 원본은 앞 단계 파일 하나. 뒤 단계에서 체크하면 원본 줄에 적는다.
# 앞 단계가 아직 진행 중이면 넘기지 않는다(그 과제에서 보인다). 2단계도 끝나면 1단계 것까지 3단계로 이어진다(끝난 앞 단계를 거슬러 오른다).
# 뒤 단계가 이미 같은 글의 할 일을 갖고 있으면(이어 쓰기 · 손으로 옮김) 넘어온 쪽은 빼 겹쳐 보이지 않게.

def finished_ancestors(conn: sqlite3.Connection, project_id: str) -> list[str]:
    """끝난 앞 단계들 — 바로 앞부터, 끝난 과제를 따라 거슬러 오른다(끝나지 않은 앞 단계에서 멈춘다)."""
    out: list[str] = []
    seen = {project_id}
    frontier = [project_id]
    while frontier:
        current = frontier.pop(0)
        for row in conn.execute(
                "SELECT pp.predecessor_id AS id, p.status FROM project_predecessor pp JOIN project p ON p.id = pp.predecessor_id"
                " WHERE pp.project_id = ? ORDER BY pp.predecessor_id", (current,)):
            if row["id"] in seen:
                continue
            seen.add(row["id"])
            if row["status"] in FINISHED_STATUSES:
                out.append(row["id"])
                frontier.append(row["id"])
    return out


def carried_tasks(conn: sqlite3.Connection, project_id: str, own: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    """이 과제로 넘어온 할 일 — 끝난 앞 단계들의 남은 할 일(개요 · 진행일지). 줄마다 어느 과제에서 왔는지."""
    ancestors = finished_ancestors(conn, project_id)
    if not ancestors:
        return []
    mine = {item["text"].strip() for item in (own if own is not None else project_tasks(conn, project_id))}
    out: list[dict[str, Any]] = []
    for ancestor in ancestors:
        title = conn.execute("SELECT title FROM project WHERE id = ?", (ancestor,)).fetchone()
        for item in project_tasks(conn, ancestor):
            if item["text"].strip() in mine:
                continue
            mine.add(item["text"].strip())   # 여러 앞 단계에 같은 글이면 가까운 단계 것 하나만
            out.append({**item, "from_project": ancestor, "from_title": title["title"] if title else ""})
    return out


class CarriedChanged(Exception):
    """화면이 본 줄과 지금 파일의 줄이 다르다(다른 곳에서 먼저 고침) — 409."""


def close_carried(conn: sqlite3.Connection, project_id: str, source_project: str, entry_id: int | None,
                  line: int, text: str, action: str) -> None:
    """넘어온 할 일을 **원본 줄에서** 닫는다 — `done`(체크) · `drop`(넘기지 않음: 체크 + 줄 긋기 + 날짜).

    `source_project` 가 이 과제의 끝난 앞 단계인지 서버가 본다(화면이 보낸 값을 믿지 않는다). 줄 번호와 글이 지금 파일과
    같을 때만 바꾼다 — 다르면 고치지 않고 알린다.
    """
    if action not in ("done", "drop"):
        raise ValueError("done 또는 drop 만 됩니다.")
    if source_project not in finished_ancestors(conn, project_id):
        raise PermissionError("이 과제로 넘어온 할 일이 아닙니다 — 끝난 앞 단계의 것만 여기서 닫습니다.")
    _close_line(conn, source_project, entry_id, line, text, action)


def close_own(conn: sqlite3.Connection, project_id: str, entry_id: int | None, line: int, text: str,
              member: str | None = None) -> None:
    """426 — 이 과제의 할 일 한 줄을 체크한다(홈 [할 일] 의 "이번 주 할 일"). 줄 번호와 글이 지금 파일과 같을 때만.

    `member` 가 있으면(팀원 PC) 남이 쓴 일지의 할 일은 고치지 않는다(233 ③ — 남의 일지는 보기만). 과제 개요는 담당이면 된다.
    """
    if entry_id is not None:
        row = conn.execute("SELECT project_id, author FROM entry WHERE id = ?", (entry_id,)).fetchone()
        if row is None or row["project_id"] != project_id:
            raise CarriedChanged("그 일지를 찾지 못했습니다 — 다시 불러와 주세요.")
        if member is not None and (row["author"] or "") != member:
            raise PermissionError("남이 쓴 진행일지의 할 일은 그 사람이나 팀장이 체크합니다.")
    _close_line(conn, project_id, entry_id, line, text, "done")


def mark_due(conn: sqlite3.Connection, project_id: str, entry_id: int | None, line: int, text: str, action: str,
             member: str | None = None, today: "date | None" = None) -> None:
    """437 — 추정 기한을 [기한으로 확정](그 날짜를 팀 표기 괄호로 줄 끝에) · [기한 아님](`(기한 없음)`)으로 정한다.
    줄 번호 · 글이 지금 파일과 같을 때만, 팀원은 개요 · 자기 일지 줄만(close_own 과 같은 규칙)."""
    from .. import clock

    if action not in ("confirm", "none"):
        raise ValueError("confirm 또는 none 만 됩니다.")
    if entry_id is not None:
        row = conn.execute("SELECT project_id, author FROM entry WHERE id = ?", (entry_id,)).fetchone()
        if row is None or row["project_id"] != project_id:
            raise CarriedChanged("그 일지를 찾지 못했습니다 — 다시 불러와 주세요.")
        if member is not None and (row["author"] or "") != member:
            raise PermissionError("남이 쓴 진행일지의 할 일은 그 사람이나 팀장이 정합니다.")
    info = due_info(text, today or clock.today())
    if action == "confirm":
        if not info:
            raise ValueError("이 줄에서 날짜를 찾지 못했습니다.")
        mark = f" ({int(info['due'][5:7])}/{int(info['due'][8:10])})"
    else:
        mark = f" ({NO_DUE})"
    _close_line(conn, project_id, entry_id, line, text, "suffix:" + mark)


def _close_line(conn: sqlite3.Connection, source_project: str, entry_id: int | None, line: int, text: str, action: str) -> None:
    """한 과제(개요 또는 진행일지) 파일의 할 일 한 줄을 닫는다 — 389 · 426 이 함께 쓴다."""
    from .. import clock
    from ..vault import markdown as md
    from ..vault.indexer import index_project
    from .projects import project_dir

    directory = project_dir(conn, source_project)
    if entry_id is None:
        path = directory / "index.md"
    else:
        row = conn.execute("SELECT project_id, rel_path FROM entry WHERE id = ?", (entry_id,)).fetchone()
        if row is None or row["project_id"] != source_project:
            raise CarriedChanged("그 일지를 찾지 못했습니다 — 다시 불러와 주세요.")
        path = directory / row["rel_path"]
    doc = md.load(path)
    lines = doc.body.split("\n")
    if not (0 <= line < len(lines)):
        raise CarriedChanged("다른 곳에서 먼저 고쳤습니다 — 다시 불러와 주세요.")
    found = OPEN_TASK.match(lines[line])
    if not found or found.group(1).strip() != text.strip():
        raise CarriedChanged("다른 곳에서 먼저 고쳤습니다 — 다시 불러와 주세요.")
    if action.startswith("suffix:"):   # 437 — 체크하지 않고 줄 끝에 표시만 단다
        lines[line] = lines[line].rstrip() + action[len("suffix:"):]
        doc.body = "\n".join(lines)
        md.save(path, doc)
        index_project(conn, directory)
        conn.commit()
        return
    done = lines[line].replace("[ ]", "[x]", 1)
    if action == "drop":
        today = clock.today().isoformat()
        body = found.group(1)
        done = done[: done.rfind(body)] + f"~~{body}~~ (넘기지 않음 · {today})" + done[done.rfind(body) + len(body):]
    lines[line] = done
    doc.body = "\n".join(lines)
    md.save(path, doc)
    index_project(conn, directory)
    conn.commit()
