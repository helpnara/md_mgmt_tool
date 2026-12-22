"""518 — 한 해 진행일지를 주차별 엑셀로. 과제가 줄, 주차가 칸.

* 주 = 월 ~ 일요일. "○월 ○주차"는 그 주의 **목요일이 든 달**로 센다(국제 표준과 같은 방식) — 2026-12-28 ~ 2027-01-03 은 12월 5주차.
* 일지는 **일지에 적힌 날짜**로 그 주에 넣는다. 도구가 남긴 줄(상태 · 마감 변경)은 뺀다.
* 칸 글 = "[1/6] 제목" + 본문(계획 · 메모 · 표 · 그림 · 첨부 목록은 뺌). 엑셀은 줄 높이가 409pt 까지라 한 칸에 다 안 들어가면
  긴 일지는 내용 대신 붉은 "확인필요"(제목은 남는다).
* 파일은 그때그때 메모리에서 만든다 — 서버에 남기지 않고, 과제 · 일지는 읽기만 한다.
"""
from __future__ import annotations

import io
import math
import re
import sqlite3
import unicodedata
from datetime import date, timedelta
from typing import Any

from .. import clock
from .entries import _PLAN_HEAD
from .projects import NOT_SYSTEM_ENTRY

NEEDS_CHECK = "확인필요"
WEEK_WIDTH = 56          # 주차 칸 너비(반각 글자 수) — 한글은 두 칸
CELL_LINES = 30          # 한 칸에 보이는 줄 수(9pt 글자로 줄 높이 한도 409pt 안)
LINE_PT = 13.0
MAX_ROW_PT = 409.0

_HEAD = re.compile(r"^\s{0,3}(#{1,6})\s+(.*?)\s*#*\s*$")
_MEMO = re.compile(r"^\s*> (💬 \*\*(?:팀장 )?메모\*\*|↳ \*\*답\*\*)")
_IMAGE = re.compile(r"!\[[^\]]*\]\((?:<[^>]*>|[^)]*)\)")
_LINK = re.compile(r"\[([^\]]+)\]\((?:<[^>]*>|[^)]*)\)")
_ASSET_ITEM = re.compile(r"^\s*[-*+]\s*!?\[[^\]]*\]\(<?(?:\.\./)*assets/[^)]*\)\s*$")
_MAIL_HEAD = re.compile(r"^\*\*메일\*\* \d{4}-\d{2}-\d{2} ")


# ── 주차 ──────────────────────────────────────────────────────────────

def thursday(day: date) -> date:
    """그날이 든 주(월 ~ 일)의 목요일 — 이 날의 해 · 달이 그 주의 해 · 달이다."""
    return day + timedelta(days=3 - day.weekday())


def weeks_of(year: int, until: date | None = None) -> list[dict[str, Any]]:
    """그 해의 주 — `{monday, sunday, month, nth}`. `until` 을 주면 그날이 든 주까지."""
    day = thursday(date(year, 1, 1))
    if day.year < year:
        day += timedelta(days=7)
    last = thursday(until) if until else None
    out = []
    while day.year == year and (last is None or day <= last):
        out.append({"monday": day - timedelta(days=3), "sunday": day + timedelta(days=3), "month": day.month, "nth": (day.day - 1) // 7 + 1})
        day += timedelta(days=7)
    return out


def years(conn: sqlite3.Connection) -> list[int]:
    """사람이 쓴 일지가 있는 해(주차 기준) — 새 해부터."""
    found = {thursday(day).year for row in conn.execute(f"SELECT DISTINCT e.date AS date FROM entry e WHERE {NOT_SYSTEM_ENTRY}")
             if (day := _day(row["date"]))}
    return sorted(found, reverse=True)


def _day(value: str | None) -> date | None:
    try:
        return date.fromisoformat((value or "")[:10])
    except ValueError:
        return None


# ── 본문 → 칸 글 ─────────────────────────────────────────────────────────

def _inline(text: str) -> str:
    text = _LINK.sub(r"\1", text)
    text = re.sub(r"<br\s*/?>", " ", text, flags=re.I)
    text = re.sub(r"\*\*|__|~~|`", "", text)
    return re.sub(r"\\([\\`*_{}\[\]()#+.!|>-])", r"\1", text).strip()


def cell_text(body: str | None, brief: bool = False) -> tuple[str, bool]:
    """본문에서 칸에 넣을 글과, 넣지 못한 것(표 · 그림)이 있었는지.
    메일로 만든 일지에 "요약"이 있으면 메일 전문 대신 요약만 쓴다(전문은 길어 거의 늘 넘친다).
    `brief` — 어떤 일지든 "요약" 구분만(없으면 빈 글). 520 — 너무 긴 일지에 요약을 적어 두면 그것으로 채운다."""
    sections: list[tuple[str, list[str]]] = [("", [])]
    skipping = fenced = table = False
    lost = mail = False
    for raw in re.sub(r"<!--.*?-->", "", body or "", flags=re.S).splitlines():
        if raw.lstrip().startswith("```"):
            fenced = not fenced
            continue
        head = None if fenced else _HEAD.match(raw)
        if head:
            skipping = bool(_PLAN_HEAD.match(raw))
            sections.append((_inline(head.group(2)), []))
            continue
        if skipping or _MEMO.match(raw):
            continue
        if _MAIL_HEAD.match(raw):
            mail = True
            continue
        out = sections[-1][1]
        if not fenced and raw.lstrip().startswith("|"):
            if not table:
                out.append("(표 생략)")
            table = lost = True
            continue
        table = False
        if _ASSET_ITEM.match(raw) or raw.strip() == "**첨부**":
            continue
        if _IMAGE.search(raw):
            lost = True
            raw = _IMAGE.sub("(그림 생략)", raw)
        line = re.sub(r"^\s*(?:>\s?)+", "", raw)
        indent = "  " if re.match(r"^\s{2,}[-*+]\s", line) else ""
        line = re.sub(r"^\s*[-*+]\s+\[( |x|X)\]\s*", lambda m: "- ☑ " if m.group(1) != " " else "- ☐ ", line)
        line = re.sub(r"^\s*[*+]\s+", "- ", line)
        line = _inline(line)
        if line and not re.fullmatch(r"[-*_]{3,}|-", line):
            out.append(indent + line)
    if mail or brief:
        summary = next((lines for name, lines in sections if name.startswith("요약") and lines), None)
        if summary or brief:
            return "\n".join(summary or []), False
    parts = []
    for name, lines in sections:
        if lines:
            parts.extend(([] if name in ("", "내용") else [f"<{name}>"]) + lines)
    return "\n".join(parts), lost


def _units(text: str) -> int:
    return sum(2 if unicodedata.east_asian_width(ch) in "WFA" else 1 for ch in text)


def line_count(text: str, width: int = WEEK_WIDTH) -> int:
    """그 너비의 칸에서 줄바꿈되어 보이는 줄 수(어림)."""
    return sum(max(1, math.ceil(_units(line) / (width - 2))) for line in text.split("\n")) if text else 0


def week_blocks(entries: list[dict[str, Any]]) -> list[tuple[str, str | None]]:
    """한 주의 일지 → `(제목 줄, 내용)`. 내용이 None 이면 "확인필요".
    제목은 모두 남기고, 남은 줄에 **짧은 내용부터** 채운다 — 긴 일지 하나 때문에 다른 일지까지 빠지지 않게."""
    titles, texts = [], []
    for entry in entries:
        day = _day(entry["date"])
        titles.append(f"[{day.month}/{day.day}] {_inline(entry['title'] or '')}")
        text, lost = cell_text(entry["body"])
        # 표 · 그림뿐이라 옮길 글이 없는 일지 — 빈 것처럼 보이지 않게
        texts.append(None if lost and not re.sub(r"\((?:표|그림) 생략\)|\s|<[^>]*>", "", text) else text)
    room = CELL_LINES - sum(line_count(f"{title} — {NEEDS_CHECK}") for title in titles)
    keep: set[int] = set()
    for index in sorted((i for i, text in enumerate(texts) if text is not None), key=lambda i: (line_count(texts[i]), i)):
        need = line_count(texts[index])
        if need <= room:
            keep.add(index)
            room -= need
    for index, entry in enumerate(entries):          # 520 — 넘친 일지에 "요약" 이 있으면 요약으로
        if index not in keep and (summary := cell_text(entry["body"], brief=True)[0]) and line_count(summary) <= room:
            texts[index] = summary
            keep.add(index)
            room -= line_count(summary)
    return [(title, texts[i] if i in keep else None) for i, title in enumerate(titles)]


# ── 엑셀 ──────────────────────────────────────────────────────────────

def _year_weeks(year: int) -> list[dict[str, Any]]:
    today = clock.today()
    return weeks_of(year, until=today if thursday(today).year == year else None)


def _entries_by_week(conn: sqlite3.Connection, first: date, last: date) -> dict[str, dict[date, list[dict[str, Any]]]]:
    """과제 → 그 주의 월요일 → 일지(날짜순). 도구가 남긴 줄은 뺀다."""
    out: dict[str, dict[date, list[dict[str, Any]]]] = {}
    for row in conn.execute(
        f"SELECT e.id, e.project_id, e.date, e.title, e.body FROM entry e WHERE e.date >= ? AND e.date <= ? AND {NOT_SYSTEM_ENTRY}"
        " ORDER BY e.date, COALESCE(e.created_at, ''), e.id", (first.isoformat(), last.isoformat())):
        day = _day(row["date"])
        if day:
            out.setdefault(row["project_id"], {}).setdefault(day - timedelta(days=day.weekday()), []).append(dict(row))
    return out


def week_list(conn: sqlite3.Connection, year: int) -> list[dict[str, Any]]:
    """520 — 고를 수 있는 주와 그 주의 일지 수 · "확인필요" 로 나올 일지(내려받기 전에 열어 보완하게)."""
    weeks = _year_weeks(year)
    if not weeks:
        return []
    found = _entries_by_week(conn, weeks[0]["monday"], weeks[-1]["sunday"])
    titles = {row["id"]: row["title"] for row in conn.execute("SELECT id, title FROM project")}
    out = []
    for week in weeks:
        count, checks = 0, []
        for pid in sorted(found):
            entries = found[pid].get(week["monday"], [])
            count += len(entries)
            checks += [{"project_id": pid, "project_title": titles.get(pid, pid), "entry_id": entry["id"], "date": entry["date"], "title": entry["title"]}
                       for entry, (_, text) in zip(entries, week_blocks(entries)) if text is None]
        out.append({"monday": week["monday"].isoformat(), "sunday": week["sunday"].isoformat(), "month": week["month"], "nth": week["nth"],
                    "entries": count, "checks": checks})
    return out


def pick_label(year: int, picked: list[dict[str, Any]], all_weeks: bool) -> str:
    """파일 이름에 넣을 말 — "2026년" · "2026년 12월 3주차" · "2026년 12월 1주차 외 2주"."""
    if all_weeks:
        return f"{year}년"
    first = f"{year}년 {picked[0]['month']}월 {picked[0]['nth']}주차"
    return first if len(picked) == 1 else f"{first} 외 {len(picked) - 1}주"


def build(conn: sqlite3.Connection, year: int, mondays: list[date] | None = None) -> tuple[bytes, str]:
    """엑셀 파일과 파일 이름에 넣을 말. `mondays` 를 주면 그 주들만(520) — 줄도 그 주들에 일지가 있는 과제만."""
    from openpyxl import Workbook
    from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
    from openpyxl.cell.rich_text import CellRichText, TextBlock
    from openpyxl.cell.text import InlineFont
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter

    from . import settings as settings_service

    weeks = _year_weeks(year)
    if not weeks:
        raise LookupError(f"{year}년은 아직 시작하지 않았습니다.")
    every = weeks
    if mondays is not None:
        wanted = set(mondays)
        weeks = [week for week in every if week["monday"] in wanted]
        if not weeks or len(weeks) != len(wanted):
            raise ValueError(f"{year}년에 없는 주가 들어 있습니다 — 창을 닫았다 다시 열어 골라 주세요.")
    chosen = {week["monday"] for week in weeks}
    by_project = {pid: kept for pid, found in _entries_by_week(conn, weeks[0]["monday"], weeks[-1]["sunday"]).items()
                  if (kept := {monday: entries for monday, entries in found.items() if monday in chosen})}
    if not by_project:
        raise LookupError("고른 주에 쓴 진행일지가 없습니다." if mondays is not None else f"{year}년에 쓴 진행일지가 없습니다.")

    labels = settings_service.type_labels()
    order = {key: index for index, key in enumerate(labels)}
    projects = sorted((p for p in conn.execute("SELECT id, title, type, start_date, due_date FROM project") if p["id"] in by_project),
                      key=lambda p: (order.get(p["type"], len(order)), p["id"]))
    owners: dict[str, list[str]] = {}
    for row in conn.execute("SELECT project_id, name FROM project_owner ORDER BY position, name"):
        owners.setdefault(row["project_id"], []).append(row["name"])
    partners: dict[str, dict[str, list[str]]] = {}
    for row in conn.execute("SELECT project_id, team, person FROM project_partner ORDER BY position, person"):
        people = partners.setdefault(row["project_id"], {}).setdefault(row["team"], [])
        if row["person"]:
            people.append(row["person"])

    book = Workbook()
    sheet = book.active
    sheet.title = f"{year}년"
    line = Side(style="thin", color="FFBFC5CE")
    border = Border(left=line, right=line, top=line, bottom=line)
    body_font = Font(name="맑은 고딕", size=9)
    head_font = Font(name="맑은 고딕", size=9, bold=True)
    red = InlineFont(rFont="맑은 고딕", sz=9, b=True, color="FFFF0000")
    bold = InlineFont(rFont="맑은 고딕", sz=9, b=True)
    plain = InlineFont(rFont="맑은 고딕", sz=9)
    top = Alignment(wrap_text=True, vertical="top")

    def clean(text: str) -> str:
        return ILLEGAL_CHARACTERS_RE.sub("", text)

    def put(row: int, column: int, text: Any) -> None:
        cell = sheet.cell(row=row, column=column)
        cell.value = clean(text) if isinstance(text, str) else text
        if isinstance(text, str) and text:
            cell.data_type = "s"          # "=…" 로 시작하는 제목이 수식으로 돌지 않게 글자로
        cell.font, cell.alignment, cell.border = body_font, top, border

    def span(week: dict[str, Any]) -> str:
        return f"{week['monday'].month}/{week['monday'].day} ~ {week['sunday'].month}/{week['sunday'].day}"

    heads = ["구분", "과제명", *(f"주요이슈 ({w['month']}월 {w['nth']}주차)\n{span(w)}" for w in weeks), "담당자", "유관부서/담당자", "일정"]
    widths = [14, 34, *([WEEK_WIDTH] * len(weeks)), 18, 28, 26]
    # 일지가 한 건도 없는 주는 칸은 두되 좁게(빠진 주가 보이면서 넘겨 보기 쉽게)
    used = {monday for found in by_project.values() for monday in found}
    for index, week in enumerate(weeks):
        if week["monday"] not in used:
            widths[2 + index] = 20
    for column, (text, width) in enumerate(zip(heads, widths), start=1):
        put(1, column, text)
        cell = sheet.cell(row=1, column=column)
        cell.font, cell.fill = head_font, PatternFill("solid", fgColor="FFE8ECF3")
        cell.alignment = Alignment(wrap_text=True, horizontal="center", vertical="center")
        sheet.column_dimensions[get_column_letter(column)].width = width
    sheet.row_dimensions[1].height = 30

    for number, project in enumerate(projects, start=2):
        pid = project["id"]
        tail = len(weeks) + 3
        teams = "\n".join(f"{team} / {', '.join(people)}" if people else team for team, people in partners.get(pid, {}).items())
        start, due = project["start_date"], project["due_date"]
        texts = {1: labels.get(project["type"]) or project["type"] or "", 2: project["title"], tail: ", ".join(owners.get(pid, [])), tail + 1: teams,
                 tail + 2: f"{start or '미정'} ~ {due or '미정'}" if start or due else ""}
        for column, text in texts.items():
            put(number, column, text)
        tallest = max(line_count(text, widths[column - 1]) for column, text in texts.items())
        for index, week in enumerate(weeks):
            found = by_project[pid].get(week["monday"])
            if not found:
                put(number, 3 + index, None)
                continue
            parts: list[TextBlock] = []
            shown = []
            for title, text in week_blocks(found):
                parts.append(TextBlock(bold, clean(("\n" if parts else "") + title)))
                if text is None:
                    parts.extend([TextBlock(plain, " — "), TextBlock(red, NEEDS_CHECK)])
                    shown.append(f"{title} — {NEEDS_CHECK}")
                else:
                    if text:
                        parts.append(TextBlock(plain, clean("\n" + text)))
                    shown.append(f"{title}\n{text}" if text else title)
            put(number, 3 + index, CellRichText(*parts))
            tallest = max(tallest, line_count("\n".join(shown)))
        sheet.row_dimensions[number].height = min(MAX_ROW_PT, max(18.0, tallest * LINE_PT + 4))

    sheet.freeze_panes = "C2"            # 구분 · 과제명 · 머리줄은 넘겨도 보인다
    sheet.page_setup.orientation, sheet.page_setup.paperSize = "landscape", 8   # A3
    sheet.print_title_rows, sheet.print_title_cols = "1:1", "A:B"
    out = io.BytesIO()
    book.save(out)
    return out.getvalue(), pick_label(year, weeks, len(weeks) == len(every))
