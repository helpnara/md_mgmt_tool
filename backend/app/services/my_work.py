"""팀원의 내 할 일 (TODO 242) — 팀원 PC 의 홈 [할 일] 이 그린다.

* 내 진행 과제 — 지금 담당이고 끝나지 않은(완료 · 중단이 아닌) 과제. 마지막 일지(누가 썼든) 며칠 전 · 마감 D-N.
* **일지 쓸 때가 됐어요**(C3) — 진행중 · 검토중인 과제에 마지막 일지가 `STALE_DAYS` 일을 넘었으면. 일지가 아직 없으면 시작일부터 센다.
  팀장 화면의 "오래 방치"(마지막 *보고* 로부터)와 다른 규칙이다 — 날수는 접수 묵힘(`intake_stale_days`)과 같은 14일.
* 회고를 적을 과제(237) · 팀장의 인정 한 줄(242 A2, 새것 순 다섯).
"""
from __future__ import annotations

import json
import sqlite3
from datetime import date, timedelta
from typing import Any

from .. import clock
from .projects import NOT_SYSTEM_ENTRY

STALE_DAYS = 14
ACTIVE = ("in_progress", "reviewing")
PRAISE_LIMIT = 5
TASKS_LIMIT = 30      # 426 — 이번 주 할 일 줄 수(넘으면 "그 밖 n건")
REACTION_DAYS = 14    # 426 — 반응(확정된 보고 · 남이 쓴 일지)을 며칠 거슬러 보나
REACTION_LIMIT = 6


def retro_due(conn: sqlite3.Connection, name: str) -> list[dict[str, Any]]:
    """회고를 적을 과제 (237) — 내 것, 끝난 지 1년 안, 회고(내가 한 일 · 결과)가 모두 빈 것."""
    rows = conn.execute(
        "SELECT p.id, p.title, p.completed_at FROM project p JOIN project_contribution c ON c.project_id = p.id"
        " WHERE c.name = ? AND p.status = 'done' AND p.completed_at >= DATE(app_today(), '-365 day')"
        " AND COALESCE(c.did, '') = '' AND COALESCE(c.result, '') = ''"
        " ORDER BY p.completed_at DESC, p.id DESC",
        (name,),
    ).fetchall()
    return [dict(row) for row in rows]


def _days(since: str | None, today: date) -> int | None:
    try:
        return (today - date.fromisoformat(since[:10])).days if since else None
    except ValueError:
        return None


def my_work(conn: sqlite3.Connection, name: str) -> dict[str, Any]:
    today = clock.today()
    rows = conn.execute(
        "SELECT p.id, p.title, p.status, p.start_date, p.due_date, c.role,"
        f" (SELECT MAX(e.date) FROM entry e WHERE e.project_id = p.id AND {NOT_SYSTEM_ENTRY}) AS last_entry"
        " FROM project_contribution c JOIN project p ON p.id = c.project_id"
        " WHERE c.name = ? AND c.current = 1 AND p.status NOT IN ('done', 'dropped')",
        (name,),
    ).fetchall()
    projects = []
    for row in rows:
        since = row["last_entry"] or row["start_date"]
        quiet = _days(since, today)
        started = not row["start_date"] or row["start_date"] <= today.isoformat()
        due = _days(today.isoformat(), date.fromisoformat(row["due_date"])) if row["due_date"] else None
        projects.append({
            "id": row["id"], "title": row["title"], "status": row["status"], "role": row["role"] or "",
            "due_date": row["due_date"], "days_left": due,
            "last_entry": row["last_entry"], "days_since_entry": quiet,
            "stale": row["status"] in ACTIVE and started and quiet is not None and quiet > STALE_DAYS,
            # 513 — 시작일이 지났는데 아직 예정(상태는 팀장이 바꾼다 — 팀원 홈은 알리기만)
            "start_overdue": row["status"] == "planned" and bool(row["start_date"]) and row["start_date"] < today.isoformat(),
            "start_date": row["start_date"],
        })
    # 일지가 필요한 것 → 마감이 가까운 것 → 번호 순
    projects.sort(key=lambda item: (not item["stale"], item["days_left"] if item["days_left"] is not None else 99999, item["id"]))
    praises = [
        {"project_id": row["project_id"], "title": row["title"], "praise": row["praise"], "praise_at": row["praise_at"],
         "new": (_days(row["praise_at"], today) or 0) <= STALE_DAYS}
        for row in conn.execute(
            "SELECT c.project_id, p.title, c.praise, c.praise_at FROM project_contribution c JOIN project p ON p.id = c.project_id"
            " WHERE c.name = ? AND COALESCE(c.praise, '') <> '' ORDER BY c.praise_at DESC, c.project_id DESC LIMIT ?",
            (name, PRAISE_LIMIT))
    ]
    # 최근 마친 내 과제 (TODO 244 A4) — 끝난 지 30일 안
    recent_done = [
        {"id": row["id"], "title": row["title"], "completed_at": row["completed_at"]}
        for row in conn.execute(
            "SELECT p.id, p.title, p.completed_at FROM project p JOIN project_contribution c ON c.project_id = p.id"
            " WHERE c.name = ? AND p.status = 'done' AND p.completed_at >= DATE(app_today(), '-30 day')"
            " ORDER BY p.completed_at DESC, p.id DESC", (name,))
    ]
    # 334 — 내 과제에 받은 지시 중 아직 답하지 않은 것
    from . import reports as reports_service

    feedback = reports_service.open_feedback_list(conn, [item["id"] for item in projects], limit=10)
    # 345 — 내 과제마다 남은 할 일 수
    from . import open_tasks

    task_counts = open_tasks.summary(conn, [item["id"] for item in projects], limit=0)["by_project"]
    for item in projects:
        item["open_tasks"] = task_counts.get(item["id"], 0)
    # 337 — 다음 보고일 · 과제마다 마지막 보고 뒤 며칠 · 보고 뒤 쓴 일지 수. 팀장이 초안을 쓰기 전에 일지를 채우게
    report_info = {row["id"]: row for row in reports_service.candidates(conn, include_inactive=True)}
    for item in projects:
        info = report_info.get(item["id"])
        item["report"] = None if info is None else {
            "last_reported_at": info["last_reported_at"], "days_since_report": info["days_since_report"],
            "unreported_entries": info["unreported_entries"], "never_reported": info["never_reported"],
        }   # None 이면 "보고 불필요" 로 정한 과제
    # 370 — 내 과제 일지에 팀장이 남긴, 아직 답하지 않은 메모
    from . import entry_memos
    from ..permissions import member_projects

    memos = entry_memos.pending(conn, sorted(set(member_projects(conn, name)) | {item["id"] for item in projects}))
    tasks = my_tasks(conn, name, [item["id"] for item in projects], today)
    return {"projects": projects, "retro_due": retro_due(conn, name), "praises": praises, "stale_days": STALE_DAYS,
            "memos_open": memos,
            "tasks": tasks[:TASKS_LIMIT], "tasks_total": len(tasks),
            "reactions": reactions(conn, name, [item["id"] for item in projects]),
            "recent_done": recent_done, "feedback_open": feedback,
            "reviews": my_reviews(conn, name),
            "next_report_date": reports_service.default_report_date()}


def my_reviews(conn: sqlite3.Connection, name: str) -> list[dict[str, Any]]:
    """465 — 내가 검토 담당인, 아직 판정이 나지 않은(풀에 있는) 접수 — 오래 검토하지 않은 것 먼저."""
    from ..config import INTAKE_POOL_STATUSES, INTAKE_STATUS_LABELS
    from ..permissions import member_intakes

    ids = member_intakes(conn, name)
    if not ids:
        return []
    marks = ",".join("?" * len(ids))
    pool = list(INTAKE_POOL_STATUSES)
    rows = conn.execute(
        f"SELECT id, title, status, leader_team, received_on, last_log_date FROM intake"
        f" WHERE id IN ({marks}) AND status IN ({','.join('?' * len(pool))})", [*ids, *pool]).fetchall()
    today = clock.today()
    out = [{"id": row["id"], "title": row["title"], "status": row["status"],
            "status_label": INTAKE_STATUS_LABELS.get(row["status"], row["status"]), "leader_team": row["leader_team"],
            "last_log_date": row["last_log_date"],
            "days_since_log": _days(row["last_log_date"] or row["received_on"], today)} for row in rows]
    out.sort(key=lambda item: (-(item["days_since_log"] or 0), item["id"]))
    return out


def my_tasks(conn: sqlite3.Connection, name: str, project_ids: list[str], today: date) -> list[dict[str, Any]]:
    """426 — 내 진행 과제의 남은 할 일(개요 · 진행일지 · 넘어온 것) 한데. 글 속 날짜를 기한(`due`)으로 읽어
    기한 있는 것(이른 순) → 기한 없는 것(오래 남은 순). `can_check` — 여기서 바로 체크해도 되는 줄(개요 · 내가 쓴 일지 · 넘어온 것)."""
    from . import open_tasks

    items = open_tasks.summary(conn, project_ids, limit=100000)["items"] if project_ids else []
    entry_ids = sorted({item["entry_id"] for item in items if item.get("entry_id")})
    authors: dict[int, str] = {}
    if entry_ids:
        marks = ",".join("?" * len(entry_ids))
        authors = {row["id"]: row["author"] or "" for row in conn.execute(f"SELECT id, author FROM entry WHERE id IN ({marks})", entry_ids)}
    out = []
    for item in items:
        info = open_tasks.due_info(item["text"], today)
        due = info["due"] if info else None
        carried = bool(item.get("from_project"))
        out.append({
            **item, "due": due, "days_left": (date.fromisoformat(due) - today).days if due else None,
            # 437 — 괄호 안 팀 표기면 확정, 글 속 날짜만이면 추정(흐린 딱지 · 확정하기)
            "due_certain": bool(info and info["certain"]), "due_label": info["label"] if info else "",
            "author": authors.get(item["entry_id"], "") if item.get("entry_id") else "",
            "can_check": carried or not item.get("entry_id") or authors.get(item["entry_id"], "") == name,
        })
    out.sort(key=lambda t: (t["due"] is None, t["due"] or "", t["date"] or "", t["project_id"], t["line"]))
    return out


def reactions(conn: sqlite3.Connection, name: str, project_ids: list[str]) -> dict[str, list[dict[str, Any]]]:
    """426 — 내 과제에 최근(`REACTION_DAYS`) 생긴 일: 확정된 보고 · 남(팀장 · 다른 담당)이 쓴 진행일지.
    514 B4 — 내가 쓴 일지 · 메모 · 답에 남이 누른 👍(`likes` — 어느 과제든)."""
    if not project_ids:
        return {"frozen": [], "entries": [], "changes": [], "likes": likes_received(conn, name)}
    marks = ",".join("?" * len(project_ids))
    frozen = [dict(row) for row in conn.execute(
        f"SELECT r.id, r.project_id, p.title AS project_title, r.report_date, SUBSTR(r.frozen_at, 1, 10) AS frozen_at"
        f" FROM report r JOIN project p ON p.id = r.project_id WHERE r.project_id IN ({marks}) AND r.frozen_at IS NOT NULL"
        f" AND SUBSTR(r.frozen_at, 1, 10) >= DATE(app_today(), '-{REACTION_DAYS} day')"
        f" ORDER BY r.frozen_at DESC, r.id DESC LIMIT {REACTION_LIMIT}", project_ids)]
    entries = [dict(row) for row in conn.execute(
        f"SELECT e.id, e.project_id, p.title AS project_title, e.title, e.date, e.author FROM entry e JOIN project p ON p.id = e.project_id"
        f" WHERE e.project_id IN ({marks}) AND {NOT_SYSTEM_ENTRY} AND COALESCE(e.author, '') NOT IN ('', ?)"
        f" AND e.date >= DATE(app_today(), '-{REACTION_DAYS} day')"
        f" ORDER BY e.date DESC, e.id DESC LIMIT {REACTION_LIMIT}", [*project_ids, name])]
    return {"frozen": frozen, "entries": entries, "changes": changes(conn, name, project_ids), "likes": likes_received(conn, name)}


def likes_received(conn: sqlite3.Connection, name: str) -> list[dict[str, Any]]:
    """514 B4 — 최근(`REACTION_DAYS`) 내 일지 · 메모 · 답에 남이 누른 👍. 같은 일지(같은 메모)는 한 줄로 묶어 누른 사람을 모은다. 새 것부터."""
    from .entry_likes import received

    since = (clock.today() - timedelta(days=REACTION_DAYS)).isoformat()
    grouped: dict[tuple[int, str], dict[str, Any]] = {}
    for item in received(conn, name, since):
        key = (item["entry_id"], item["memo"] or "")
        row = grouped.get(key)
        if row is None:
            grouped[key] = {"entry_id": item["entry_id"], "project_id": item["project_id"], "project_title": item["project_title"],
                            "entry_title": item["entry"]["title"], "memo": item["memo"], "names": [item["name"]],
                            "date": str(item["at"])[:10]}
        elif item["name"] not in row["names"]:
            row["names"].append(item["name"])
    return list(grouped.values())[:REACTION_LIMIT]


CHANGE_ACTIONS = {"개요 수정", "일정 변경"}


def changes(conn: sqlite3.Connection, name: str, project_ids: list[str]) -> list[dict[str, Any]]:
    """427 — 팀장 쪽이 내 과제를 고친 것(최근 `REACTION_DAYS`): 상태 변경(도구가 남긴 진행일지 한 줄) · 일정 변경 · 개요 수정 ·
    담당과 역할(내 줄). 과제 · 무엇 · 날짜가 같으면 한 줄로 묶는다(횟수)."""
    from . import edits
    from .projects import STATUS_CHANGE_TAG

    titles = {row["id"]: row["title"] for row in conn.execute(
        f"SELECT id, title FROM project WHERE id IN ({','.join('?' * len(project_ids))})", project_ids)}
    rows: list[dict[str, Any]] = []
    for item in edits.by_others(project_ids, name, REACTION_DAYS, CHANGE_ACTIONS):
        rows.append({"project_id": item["project_id"], "action": item["action"], "date": str(item.get("at", ""))[:10],
                     "by": item.get("name") or "", "detail": "",
                     # 435 — 바뀐 줄 보기의 열쇠(305 와 같은 것): 이 쓰기의 시각 · 고치기 전 보관본
                     "at": item.get("at", ""), "real": item.get("real") or "", "base": item.get("base") or ""})
    marks = ",".join("?" * len(project_ids))
    for row in conn.execute(
            f"SELECT e.project_id, e.date, e.title, e.author FROM entry e JOIN entry_tag et ON et.entry_id = e.id JOIN tag t ON t.id = et.tag_id"
            f" WHERE t.name = ? AND e.project_id IN ({marks}) AND e.date >= DATE(app_today(), '-{REACTION_DAYS} day')"
            f" AND COALESCE(e.author, '') <> ? ORDER BY e.date DESC, e.id DESC", [STATUS_CHANGE_TAG, *project_ids, name]):
        rows.append({"project_id": row["project_id"], "action": "상태 변경", "date": row["date"], "by": row["author"] or "", "detail": row["title"]})
    grouped: dict[tuple[str, str, str], dict[str, Any]] = {}
    for row in rows:
        key = (row["project_id"], row["action"], row["date"])
        if key in grouped:
            grouped[key]["count"] += 1
            # 새 것부터 오므로 묶이는 것은 더 이른 쓰기 — 바뀐 줄은 그 첫 쓰기 직전 보관본부터
            if row.get("at"):
                grouped[key]["diff"] = {**grouped[key].get("diff", {}), "since": row["real"] or row["at"], "base": row["base"], "first_at": row["at"]}
            continue
        grouped[key] = {**row, "project_title": titles.get(row["project_id"], ""), "count": 1}
        if row["action"] == "개요 수정" and row.get("at"):
            grouped[key]["diff"] = {"project": row["project_id"], "action": "개요 수정", "person": row["by"],
                                    "since": row["real"] or row["at"], "base": row["base"], "first_at": row["at"], "last_at": row["at"]}
    for row in grouped.values():
        for key in ("at", "real", "base"):
            row.pop(key, None)
        if row["action"] != "개요 수정":
            row.pop("diff", None)
    out = sorted(grouped.values(), key=lambda r: (r["date"], r["project_id"]), reverse=True)
    return out[:REACTION_LIMIT * 2]


def my_growth(conn: sqlite3.Connection, name: str) -> dict[str, Any]:
    """426 — 팀원 홈 [나의 성장] 탭. 탭을 열 때만 부른다(홈 첫 화면 빠르기와 무관).

    * 올해 나의 숫자 — `person_history.year_review`(연말 카드와 같은 셈).
    * 올해 육성 목표 — `team_plans.growth`(팀장이 적고 본인은 보기만, 423 까닭 포함).
    * 면담에서 하기로 한 것(아직 안 한 것) · 다음 면담일 — 내 면담 기록.
    * 경험 정리 할 것 — 내 경험 중 초안 · 구조화(확정 전이라 역량으로 아직 안 셈).
    """
    from . import team_plans
    from .person_history import year_review

    today = clock.today()
    year = str(today.year)
    review = year_review(conn, name, year)
    numbers = {key: review[key] for key in ("projects", "done", "entries", "reports", "activities", "milestones")}
    numbers["new_skills"] = len(review["new_skills"])
    goals = [
        {"skill": g["skill"], "way": g["way"], "note": g["note"], "mark": g["mark"], "started": g["started"],
         "experiences": g["experiences"], "confirmed": g["confirmed"], "why": g["why"]}
        for g in team_plans.growth(name, year)["goals"]
    ]
    followups: list[dict[str, Any]] = []
    next_meeting = None
    for row in conn.execute("SELECT id, date, followups, next_date FROM meeting WHERE person = ? ORDER BY date DESC, id DESC", (name,)):
        if next_meeting is None and row["next_date"] and row["next_date"] >= today.isoformat():
            next_meeting = row["next_date"]
        try:
            items = json.loads(row["followups"] or "[]")
        except ValueError:
            items = []
        for index, item in enumerate(items):
            if isinstance(item, dict) and item.get("text") and not item.get("done"):
                followups.append({"meeting_id": row["id"], "index": index, "date": row["date"], "text": item["text"]})
    tidy = [dict(row) for row in conn.execute(
        "SELECT id, title, status, project_id, project_text, open_count, updated_at FROM experience"
        " WHERE person = ? AND status IN ('초안', '구조화') ORDER BY CASE status WHEN '초안' THEN 0 ELSE 1 END, COALESCE(updated_at, '') DESC, id",
        (name,))]
    return {"name": name, "year": year, "numbers": numbers, "new_skills": review["new_skills"][:8],
            "goals": goals, "followups": followups[:10], "followups_total": len(followups), "next_meeting": next_meeting,
            "tidy": tidy[:8], "tidy_total": len(tidy),
            "tidy_counts": {"초안": sum(1 for t in tidy if t["status"] == "초안"), "구조화": sum(1 for t in tidy if t["status"] == "구조화")}}
