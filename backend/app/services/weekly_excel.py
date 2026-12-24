"""518 — 한 해 진행일지를 주차별 엑셀로. 과제가 줄, 주차가 칸.

* 주 = 월 ~ 일요일. "○월 ○주차"는 그 주의 **목요일이 든 달**로 센다(국제 표준과 같은 방식) — 2026-12-28 ~ 2027-01-03 은 12월 5주차.
* 일지는 **일지에 적힌 날짜**로 그 주에 넣는다. 도구가 남긴 줄(상태 · 마감 변경)은 뺀다.
* 칸 글은 팀 양식으로 맞춘다(521) — `○ 제목` / `    - 배경 : …` / `              ① …`. 본문이 이미 그 양식(`## 제목` 아래 목록)이면 기호만 바꾸고,
  기본 서식(내용 · 진행 …)이나 메일이면 일지 제목을 ○ 로 세우고 그 아래로 맞춰 넣는다. 메모 · 첨부 목록은 빼고, `## 계획` 구분은 1 ~ 2줄로 줄여 꼭 넣는다.
* 엑셀은 줄 높이가 409pt 까지라 한 칸에 다 안 들어가는 덩어리는 ○ 제목만 남기고 붉은 "확인필요". 그 글과 큰 표가 있던 일지는
  둘째 시트 "원문"에 번호로 모은다.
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
_LINK = re.compile(r"\[([^\]]+)\]\((?:<[^>]*>|[^)]*)\)")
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

# 줄 안의 굵게 · 취소선은 엑셀까지 가져간다 — 글 속에 한 글자 표지로 끼워 두고(너비에는 안 셈) 마지막에 서식으로 바꾼다
BOLD, STRIKE = "\x01", "\x02"
_ITEM = re.compile(r"^(\s*)(?:([-*+•○●◦▪])|(\d+)[.)]|([①-⑳]))\s+(.*)$")
_TEMPLATE_HEADS = re.compile(r"^(주요\s*)?(배경|목적|내용|진행|진행\s*(사항|내용|상황)|이슈|결과|요약|비고|기타|특이\s*사항(\s*및\s*이슈)?|((다음|향후)\s*)?계획|확인\s*필요\s*(사항)?)$")
_OWN_MARK = re.compile(r"^[○●◎■□]\s+(.+)$")                     # 본문에 직접 쓴 `○ 제목`
_TEAM_MARK = re.compile(r"^\[[^\]]*(팀|부|실|그룹|센터|파트|섹션|담당|TF)\]", re.I)
# 530 — 이미 보고 양식으로 쓴 줄 `○ [선강DX개발팀] 업무명`. ○ 대신 ㅇ · O · ① 로 치거나, 들여 쓰거나, 목록 기호 뒤에 적기도 한다
_FORMED = re.compile(r"^\s*(?:>\s*)?(?:[-*+]\s+)?(?:\*\*|__)?\s*(?:[○●◎■□◯⊙❍⚪ㅇOo]|[①-⑳])\s*(?:\*\*|__)?\s*(\[[^\]\n]{2,40}\](?!\().*)$")
_LABELLED = re.compile(r"^(배경|목적|내용|진행|계획)\s*[:：]")      # 팀이 첫 단계에 쓰는 말은 거의 이것으로 정해져 있다(521)
TABLE_ROWS, TABLE_COLS = 8, 6      # 이보다 큰 표는 칸에 풀지 않고 "원문" 시트로


# 529 — 요약의 머리말. `## 요약` 만이 아니라 메일 요약 · AI 요약 · 1. 요약 · [요약] · **요약** · 요약: 도 같은 것으로 본다
_SUMMARY_WORD = (r"(?:(?:사내\s*)?(?:AI|LLM)|메일|핵심|주요|내용|본문|업무|진행|주간|금주|보고|회의|결과|전체|간단|한\s*줄|\d+\s*줄)")
_SUMMARY = re.compile(rf"^[\s\d.)(\[【<「■□○●◎*-]*(?:{_SUMMARY_WORD}\s*){{0,3}}요약(?:본|문|\s*내용|\s*정리|\s*사항)?\s*[\])】>」]*\s*(?:[:：(—–-].*)?$", re.I)
_SOFT_HEAD = re.compile(r"^\s*(?:\*\*|__)?\s*[\[【<「]?\s*([^\[\]【】<>「」*:：]{1,30}?)\s*[\]】>」]?\s*[:：]?\s*(?:\*\*|__)?\s*[:：]?\s*$")
_MARKED = re.compile(r"^\s*(?:\*\*|__|[\[【<「])|[:：]\s*(?:\*\*|__)?\s*$")      # 굵게 · 괄호 · 쌍점 — 제목처럼 쓴 줄


def is_summary(head: str) -> bool:
    return bool(_SUMMARY.match(bare(head)))


def _inline(text: str) -> str:
    text = _LINK.sub(r"\1", text)
    text = re.sub(r"<br\s*/?>", " ", text, flags=re.I)
    text = re.sub(r"(\*\*|__)(?=\S)(.+?)(?<=\S)\1", BOLD + r"\2" + BOLD, text)
    text = re.sub(r"~~(?=\S)(.+?)(?<=\S)~~", STRIKE + r"\1" + STRIKE, text)
    text = re.sub(r"\*\*|__|~~|`", "", text)
    return re.sub(r"\\([\\`*_{}\[\]()#+.!|>-])", r"\1", text).strip()


def bare(text: str) -> str:
    return text.replace(BOLD, "").replace(STRIKE, "")


def circled(number: int) -> str:
    """①②③ … ㊿, 그 뒤는 (51)."""
    for first, last, base in ((1, 20, 0x2460), (21, 35, 0x3251), (36, 50, 0x32B1)):
        if first <= number <= last:
            return chr(base + number - first)
    return f"({number})"


# 523 — 첨부에 대한 것은 엑셀에 하나도 넣지 않는다(칸 · 원문 시트 모두): 첨부 링크 · 그림 · "첨부: …" 줄 · `## 첨부` 구분 · 파일 이름만 있는 줄
_ASSET_LINK = re.compile(r"!?\[[^\]\n]*\]\((?:<(?:\.\./)*assets/[^>\n]*>|(?:\.\./)*assets/(?:[^()\n]|\([^()\n]*\))*)\)")
_ANY_IMAGE = re.compile(r"!\[[^\]\n]*\]\((?:<[^>\n]*>|(?:[^()\n]|\([^()\n]*\))*)\)")
_ATTACH_WORD = r"(?:첨부\s*(?:파일|문서|자료|물)?|붙임|별첨|attachments?)"
_ATTACH_HEAD = re.compile(rf"^\s{{0,3}}#{{1,6}}\s*{_ATTACH_WORD}\s*(?:목록)?\s*(?:\(?\d+\s*(?:건|개)\)?)?\s*#*\s*$", re.I)
_ATTACH_LINE = re.compile(rf"^[\s>]*(?:[-*+]\s+)?(?:📎\s*)?(?:\*\*|__)?{_ATTACH_WORD}\s*(?:\*\*|__)?\s*(?:$|[:：]|\(?\d+\s*(?:건|개)\)?\s*(?:$|[:：]))", re.I)
_FILE = r"[^\s,|/\\:*?\"<>][^,|/\\:*?\"<>\n]*?\.(?:pdf|docx?|xls[xmb]?|pptx?|hwpx?|zip|7z|png|jpe?g|gif|bmp|csv|txt|eml|msg|dwg|mp4)"
_FILE_ONLY = re.compile(rf"^[\s>]*(?:[-*+]\s+|\d+[.)]\s+)?(?:📎\s*)?{_FILE}(?:\s*\([\d.,]+\s*[KMG]?B\))?(?:\s*,\s*{_FILE}(?:\s*\([\d.,]+\s*[KMG]?B\))?)*\s*$", re.I)


def without_attachments(body: str | None) -> str:
    """본문에서 첨부에 대한 것을 모두 걷은 글. 문장 속 첨부 링크는 링크만 빠지고 문장은 남는다."""
    out, skipping, fenced = [], False, False
    for line in (body or "").splitlines():
        if line.lstrip().startswith("```"):
            fenced = not fenced
        if fenced:
            if not skipping:
                out.append(line)
            continue
        if _HEAD.match(line):
            skipping = bool(_ATTACH_HEAD.match(line))
        if skipping or _ATTACH_LINE.match(line) or _FILE_ONLY.match(line):
            continue
        clean = _ANY_IMAGE.sub("", _ASSET_LINK.sub("", line))
        if clean != line:
            # 링크를 빼고 나면 기호 · 용량만 남는 줄은 줄째 뺀다
            if not re.sub(r"\([\d.,]+\s*[KMG]?B\)|📎|[\s>*+\-·,:|]|^\s*\d+[.)]", "", clean, flags=re.I) and "|" not in clean:
                continue
            indent = len(clean) - len(clean.lstrip())
            clean = clean[:indent] + re.sub(r"[ \t]{2,}", " ", clean[indent:]).rstrip()
        out.append(clean)
    return "\n".join(out)


def _is_formed(raw: str, head: str, stack: list[int]) -> bool:
    """`○ [팀명] …` 줄이 업무의 머리인가. 목록 안에 들여 쓴 `① [제강부] 자료 요청` 같은 줄은 내용이다."""
    indent = len(raw) - len(raw.lstrip())
    if is_summary(head) or (stack and indent > stack[-1]):
        return False
    if re.match(r"^\s*(?:>\s*)?(?:[-*+]\s+)?(?:\*\*|__)?\s*[ㅇOo①-⑳]", raw):      # 다른 뜻으로도 쓰는 글자는 팀 이름일 때만
        return bool(_TEAM_MARK.match(bare(_inline(head)))) and indent < 4
    return True


def _parse(body: str | None) -> tuple[list[dict[str, Any]], bool, bool]:
    """본문 → 구분들 `{head, depth, items: [(단계, 글)]}`, 칸에 못 넣은 것(큰 표)이 있었나, 메일로 만든 일지인가.
    단계는 들여쓰기의 **상대** 깊이 — `  - 배경` 처럼 처음부터 두 칸 들여 써도 첫 단계다."""
    parts: list[dict[str, Any]] = [{"head": "", "depth": 0, "items": []}]
    lost = mail = fenced = False
    stack: list[int] = []            # 지금 열려 있는 목록들의 들여쓰기
    table: list[list[str]] = []
    table_level = 1

    def end_table() -> None:
        nonlocal lost
        level = table_level
        rows = [row for row in table if not all(re.fullmatch(r":?-{1,}:?|", cell) for cell in row)]
        table.clear()
        if not rows:
            return
        if len(rows) < 2 or len(rows) - 1 > TABLE_ROWS or len(rows[0]) > TABLE_COLS:
            parts[-1]["items"].append((level, "(표 — '원문' 시트)"))
            lost = True
            return
        heads = rows[0]
        for row in rows[1:]:
            rest = ", ".join(f"{bare(name)} {cell}".strip() for name, cell in zip(heads[1:], row[1:]) if cell)
            parts[-1]["items"].append((level, f"{row[0]} : {rest}" if row[0] and rest else row[0] or rest))

    for raw in [*re.sub(r"<!--.*?-->", "", without_attachments(body), flags=re.S).expandtabs(4).splitlines(), ""]:
        if raw.lstrip().startswith("```"):
            fenced = not fenced
            continue
        if not fenced and raw.lstrip().startswith("|"):
            cells = re.split(r"(?<!\\)\|", raw.strip().strip("|"))
            if not table:      # 목록 아래로 들여 쓴 표만 그 목록에 딸린 것으로
                table_level = 1 + sum(1 for indent in stack if indent < len(raw) - len(raw.lstrip()))
            table.append([_inline(cell) for cell in cells])
            continue
        end_table()
        head = None if fenced else _HEAD.match(raw)
        if head:
            stack.clear()
            text = _inline(re.sub(r"^\s*[○●◎■□◯⊙❍⚪]\s*", "", head.group(2)))
            parts.append({"head": text, "depth": len(head.group(1)), "items": [], "formed": bool(_TEAM_MARK.match(bare(text)))})
            continue
        if _MEMO.match(raw):
            continue
        if not fenced and (mark := _FORMED.match(raw)) and _is_formed(raw, mark.group(1), stack):
            stack.clear()
            parts.append({"head": _inline(mark.group(1)), "depth": 9, "items": [], "own": True, "formed": True})
            continue
        if not fenced and (mark := _OWN_MARK.match(raw)):
            stack.clear()
            parts.append({"head": _inline(mark.group(1)), "depth": 9, "items": [], "own": True})
            continue
        if _MAIL_HEAD.match(raw):
            mail = True
            stack.clear()
            parts.append({"head": "", "depth": 0, "items": []})      # 요약 뒤에 이어 붙은 메일 본문은 요약이 아니다(529)
            continue
        line = re.sub(r"^\s*(?:>\s?)+", "", raw)
        soft = None if fenced or not _MARKED.search(line) else _SOFT_HEAD.match(line)
        if soft and (is_summary(soft.group(1)) or parts[-1].get("soft")):      # `**요약**` · `요약:` 과, 그 뒤의 `**상세**`
            stack.clear()
            parts.append({"head": _inline(soft.group(1)), "depth": 9, "items": [], "soft": True})
            continue
        if not fenced and (is_summary(parts[-1]["head"]) or parts[-1].get("formed")) and parts[-1]["items"] and re.fullmatch(r"\s*(?:[-*_]\s*){3,}", line):
            stack.clear()
            parts.append({"head": "", "depth": 0, "items": []})      # 요약 · 보고 양식 아래의 가로줄 — 그 뒤는 원문
            continue
        if not line.strip() or re.fullmatch(r"\s*(?:[-*_]\s*){3,}|\s*[-*+]\s*", line):
            continue
        items = parts[-1]["items"]
        found = None if fenced else _ITEM.match(line)
        if found:
            indent = len(found.group(1))
            while stack and stack[-1] >= indent:
                stack.pop()
            stack.append(indent)
            text = re.sub(r"^\[( |x|X)\]\s*", lambda m: "☐ " if m.group(1) == " " else "☑ ", found.group(5))
            items.append((len(stack), _inline(text)))
        elif stack and items and len(line) - len(line.lstrip()) > stack[-1]:
            items[-1] = (items[-1][0], f"{items[-1][1]} {_inline(line)}")      # 목록 글을 이어 쓴 줄
        else:
            stack.clear()
            items.append((1, _inline(line)))
    return parts, lost, mail


PLAN_ITEMS, PLAN_LINES = 2, 2      # 계획은 1 ~ 2줄 안팎으로(사용자, 521)


def _is_plan(head: str) -> bool:
    return bool(head) and bool(_PLAN_HEAD.match(f"## {bare(head)}") or re.match(r"^((다음|향후)\s*)?계획$", bare(head)))


def _clip(line: str, lines: int = PLAN_LINES) -> str:
    """그 줄 수를 넘는 글은 … 로 끊는다."""
    if line_count(line) <= lines:
        return line
    while line and line_count(line + "…") > lines:
        line = line[:-1]
    line = line.rstrip()
    return line + (BOLD if line.count(BOLD) % 2 else "") + (STRIKE if line.count(STRIKE) % 2 else "") + "…"


def _plan_line(items: list[tuple[int, str]]) -> str:
    """`    - 계획 : 첫째, 둘째 외 3건`."""
    tops = [text for level, text in items if level == 1] or [text for _, text in items]
    more = f" 외 {len(tops) - PLAN_ITEMS}건" if len(tops) > PLAN_ITEMS else ""
    return _clip(f"{' ' * INDENTS[0]}- 계획 : " + ", ".join(tops[:PLAN_ITEMS]) + more)


def _summary_items(parts: list[dict[str, Any]]) -> list[tuple[int, str]]:
    """본문에 사람(또는 AI)이 적어 둔 요약의 줄들. 없으면 빈 목록. `### 목적` 처럼 요약 안을 다시 나눈 것도 모은다."""
    for at, part in enumerate(parts):
        if not is_summary(part["head"]):
            continue
        items = list(part["items"])
        # `# 요약` + 글 다음의 `## 내용` 은 요약의 아래가 아니라 원문이다
        inside = not part.get("soft") and not part.get("own") and not (part["depth"] == 1 and items)
        for below in parts[at + 1:] if inside else []:
            if below["depth"] <= part["depth"] or below.get("own") or below.get("soft"):
                break
            if len(below["items"]) == 1:
                items.append((1, f"{below['head']} : {below['items'][0][1]}"))
            elif below["items"]:
                items += [(1, f"{below['head']} :"), *((level + 1, text) for level, text in below["items"])]
        if items:
            return items
    for part in parts:                                     # `- 요약 : …` 한 줄(과 그 아래 줄들)
        for at, (level, text) in enumerate(part["items"]):
            told = re.match(r"^([^:：]{1,20}?)\s*[:：]\s*(.*)$", bare(text)) if level == 1 else None
            if told and is_summary(told.group(1)):
                below = []
                for deep, more in part["items"][at + 1:]:
                    if deep == 1:
                        break
                    below.append((deep if told.group(2) else deep - 1, more))
                if told.group(2) or below:
                    return ([(1, told.group(2))] if told.group(2) else []) + below
    return []


def _formed_parts(parts: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """530 — 보고 양식(`○ [팀명] 업무명` 아래 목록)으로 쓴 부분만. 그 앞의 글 · 뒤에 이어 붙은 메일이나 원문은 뺀다."""
    out: list[dict[str, Any]] = []
    depth = 0
    inside = False
    for part in parts:
        if part.get("formed"):
            inside, depth = True, part["depth"]
        elif not part["head"] or is_summary(part["head"]) or (depth < 9 and part["depth"] <= depth) or (depth == 9 and part["depth"] < 9):
            inside = False
        if inside:
            out.append(part)
    return out if any(part["items"] for part in out) else []


def is_settled(body: str | None) -> bool:
    """529 · 530 — 이미 정리된 일지인가: 요약이 있거나 보고 양식으로 썼다. 확인필요로 세지 않고 사내 LLM 에도 보내지 않는다."""
    parts = _parse(body)[0]
    return bool(_summary_items(parts) or _formed_parts(parts))


def entry_groups(title: str | None, body: str | None, brief: bool = False) -> tuple[list[tuple[str, list[str]]], bool]:
    """일지 하나 → 팀 양식의 덩어리들 `(○ 제목, 아래 줄들)`과, 칸에 못 넣은 것이 있었나(521).
    메일로 만든 일지에 "요약"이 있으면 전문 대신 요약만. `brief` 면 어떤 일지든 요약만(없으면 빈 목록)."""
    parts, lost, mail = _parse(body)
    own = _inline(title or "") or "제목 없음"
    first = next((part for part in parts if part["head"] or part["items"]), None)
    if mail or brief or (first and is_summary(first["head"])):      # 맨 위의 요약 — 원문 대신 보라고 넣은 것(524)
        summary = _summary_items(parts)
        if summary:
            plan = next((part["items"] for part in parts if _is_plan(part["head"]) and part["items"]), None)
            told = any(level == 1 and re.match(r"^((다음|향후)\s*)?계획\s*[:：]", bare(text)) for level, text in summary)
            return [(own, _lines(summary) + ([_plan_line(plan)] if plan and not told else []))], False
        if brief:                                      # 요약은 없지만 보고 양식으로 쓴 부분이 있으면 그 부분만(530)
            parts = _formed_parts(parts)
            if not parts:
                return [], lost
    top = min((part["depth"] for part in parts if part["head"] and not part.get("own") and not _TEMPLATE_HEADS.match(bare(part["head"]))), default=0)
    groups: list[tuple[str, list[tuple[int, str]]]] = []
    for part in parts:
        head, items = part["head"], part["items"]
        if head and (part.get("own") or part["depth"] == top and not _TEMPLATE_HEADS.match(bare(head))):
            groups.append((head, list(items)))            # `## 2호기 측정 완료` — 이미 팀 양식
            continue
        if not items and (not head or _TEMPLATE_HEADS.match(bare(head))):
            continue                                       # 비워 둔 서식 칸
        if not groups:
            groups.append((own, []))
        target = groups[-1][1]
        if _is_plan(head) and not any(level == 1 and _LABELLED.match(bare(text)) for level, text in items):
            target.append((1, _plan_line(items).strip()[2:]))    # 나눠 쓴 계획은 한 줄로 줄여 꼭 넣는다
        elif not head or any(level == 1 and _LABELLED.match(bare(text)) for level, text in items):
            target.extend(items)                            # 구분 없이 썼거나, 안에서 이미 `- 배경 : …` 으로 나눠 쓴 글
        elif len(items) == 1:
            target.append((1, f"{head} : {items[0][1]}"))   # `- 진행 : 한 줄`
        else:
            target.append((1, f"{head} :" if _TEMPLATE_HEADS.match(bare(head)) else head))
            target.extend((level + 1, text) for level, text in items)
    return [(head, _lines(items)) for head, items in groups] or [(own, [])], lost


# 단계마다 앞에 두는 빈칸 — 팀이 실제로 띄우는 수(521, 사용자가 셈). 맑은 고딕에서 - 는 ○ 다음 글자, ① 은 "- 배경 : " 다음 글자쯤에 선다
INDENTS = (4, 14, 18)


def _lines(items: list[tuple[int, str]]) -> list[str]:
    """`- ` 앞 4칸 / `① ` 앞 14칸 / 그 아래 `· ` 앞 18칸. ①②③ 은 윗줄(-)이 바뀔 때마다 1부터."""
    out, number = [], 0
    for level, text in items:
        pad = " " * INDENTS[min(level, len(INDENTS)) - 1]
        if level == 1:
            number = 0
            out.append(f"{pad}- {text}")
        elif level == 2:
            number += 1
            out.append(f"{pad}{circled(number)} {text}")
        else:
            out.append(f"{pad}· {text}")
    return out


def _units(text: str) -> int:
    return sum(2 if unicodedata.east_asian_width(ch) in "WFA" else 1 for ch in bare(text))


def line_count(text: str, width: int = WEEK_WIDTH) -> int:
    """그 너비의 칸에서 줄바꿈되어 보이는 줄 수(어림)."""
    return sum(max(1, math.ceil(_units(line) / (width - 2))) for line in text.split("\n")) if text else 0


def with_team(head: str, team: str) -> str:
    """`[선강DX개발팀] 업무보고 준비` — 팀 양식의 ○ 줄은 늘 팀명으로 시작한다(521). 이미 어느 팀이든 적혀 있으면 그대로."""
    plain = bare(head)
    return head if not team or plain.startswith(f"[{team}]") or _TEAM_MARK.match(plain) else f"[{team}] {head}"


def with_tail(head: str, day: str, partners: list[str]) -> str:
    """`…(w/생산기술팀, 12월)` — 유관부서가 없으면 월만. 월은 일지 · 보고의 날짜에서. 끝에 이미 괄호로 적었으면 그대로(사용자, 521)."""
    if re.search(r"\((?:[^()]*\d{1,2}\s*월[^()]*|\s*w/[^()]*)\)\s*$", bare(head), re.I):
        return head
    parts = [f"w/{', '.join(partners)}" if partners else "", f"{int(day[5:7])}월"]
    return f"{head}({', '.join(part for part in parts if part)})"


def week_blocks(entries: list[dict[str, Any]], team: str = "", partners: list[str] | None = None) -> list[dict[str, Any]]:
    """한 주의 일지 → 덩어리 `{head, lines, entry}`. lines 가 None 이면 "확인필요". `source` 는 "원문" 시트에 실을 일지인가.
    ○ 제목은 모두 남기고, 남은 줄에 **짧은 덩어리부터** 채운다 — 긴 것 하나 때문에 다른 것까지 빠지지 않게.
    넘친 일지에 "요약"이 있으면 그 일지는 요약으로 바꿔 한 번 더 채운다(520).
    [원문 그대로 쓰기]로 정한 일지(`as_is`, 528)는 넘쳐도 "확인필요"가 아니다 — 들어가는 데까지 넣고(`cut`) 나머지는 "원문" 시트로."""
    made = [_groups_of(entry) for entry in entries]
    swapped: set[int] = set()
    ai: set[int] = set()
    # 요약이 있는 일지는 원문 대신 요약으로 — [원문 그대로 쓰기]보다 앞선다
    as_is = {index for index, entry in enumerate(entries) if entry.get("as_is") and not is_settled(entry["body"])}
    as_is |= {index for index, entry in enumerate(entries) if entry.get("report") and (_report_parts(entry["body"])[1] or is_settled(report_text(entry["body"])))}
    while True:
        blocks = [{"head": with_tail(with_team(head, team), entries[index]["date"], partners or []), "lines": lines, "plan": None, "entry": index, "source": lost, "ai": index in ai, "cut": False}
                  for index, (groups, lost) in enumerate(made) for head, lines in groups]
        room = CELL_LINES - sum(line_count(f"○ {b['head']}  {NEEDS_CHECK} ('원문' 시트 00번)") for b in blocks)
        over = set()
        for block in sorted(blocks, key=lambda b: line_count("\n".join(b["lines"]))):
            need = line_count("\n".join(block["lines"]))
            if need > room and (block["entry"] in as_is or block["entry"] in swapped):      # 정리된 것(요약 · 보고 양식 · AI 정리본 · 원문 그대로)은 "확인필요"가 아니다(528 · 529)
                plan = [_clip(line) for line in block["lines"] if line.startswith(f"{' ' * INDENTS[0]}- 계획")][:1]
                left = room - 1 - sum(line_count(line) for line in plan)      # 한 줄은 "이하 원문 시트" 안내 몫
                kept: list[str] = []
                for line in block["lines"]:
                    if line.startswith(f"{' ' * INDENTS[0]}- 계획"):
                        break
                    if line_count(line) > left:
                        break
                    kept.append(line)
                    left -= line_count(line)
                kept += plan if left >= 0 else []
                block.update(lines=kept, cut=True, source=True)
                room -= line_count("\n".join(kept)) + 1
            elif need > room:
                over.add(block["entry"])
                plan = next((_clip(line) for line in block["lines"] if line.startswith(f"{' ' * INDENTS[0]}- 계획")), None)
                if plan and line_count(plan) <= room:       # 내용은 못 넣어도 계획은 남긴다
                    room -= line_count(plan)
                else:
                    plan = None
                block.update(lines=None, plan=plan, source=True)
            else:
                room -= need
        brief = {index: _groups_of(entries[index], brief=True)[0] for index in over - swapped}
        brief = {index: groups for index, groups in brief.items() if groups}
        if not brief:
            return blocks
        for index, groups in brief.items():
            by_ai = bool(entries[index].get("ai")) and not entry_groups(entries[index]["title"], entries[index]["body"], brief=True)[0]
            made[index] = (groups, by_ai)          # AI 정리본은 원문도 "원문" 시트에 — 견주어 볼 수 있게
            swapped.add(index)
            if by_ai:
                ai.add(index)


_REPORT_DATE_TITLE = re.compile(r"^\d{4}-\d{2}-\d{2}\s*(보고)?$")


def report_text(body: str | None) -> str:
    return _report_parts(body)[0]


def _report_parts(body: str | None) -> tuple[str, bool]:
    """522 — 보고 본문에서 엑셀에 넣을 부분과, 그것이 사람이 쓴 보고 요약인가. 서식의 틀(보고 요약 · 진행 내용)은 걷고 사람이 다듬은 글을 고른다.

    * `## 보고 요약` 을 고쳐 썼으면 그것 + 특이사항 + 다음 계획. 손대지 않은 자동 목록(`- 2026-12-01 제목`)뿐이면 `## 진행 내용` 을 쓴다.
    * 틀을 쓰지 않은 보고는 글 전체. `## 지난 보고 지시사항` 은 늘 뺀다.
    """
    zones: dict[str, list[str]] = {"etc": []}
    zone, fenced = "etc", False
    for line in (body or "").splitlines():
        if line.lstrip().startswith("```"):
            fenced = not fenced
        name = "" if fenced else (re.match(r"^##\s+(.+?)\s*#*$", line) or [None, ""])[1]
        if re.match(r"^보고\s*요약", name):
            zone = "summary"
        elif re.match(r"^진행\s*내용$", name) and zone != "work":
            zone = "work"            # 이 안에는 일지의 `## 내용` 들이 그대로 들어 있다 — 특이사항 · 다음 계획이 나올 때까지
        elif name.startswith("지난 보고 지시사항"):
            zone = "asked"
        elif re.match(r"^특이\s*사항|^(다음|향후)\s*계획", name) or (name and zone in ("summary", "asked")):
            zone = "etc"
            zones["etc"].append(line)
        else:
            zones.setdefault(zone, []).append(line)
    summary = [line for line in zones.get("summary", []) if line.strip()]
    auto = all(re.match(r"^- (\d{4}-\d{2}-\d{2} |\(이번 기간에)", line) for line in summary)
    written = bool(summary) and not auto
    if written:
        main = zones["summary"]
    else:
        main = [re.sub(r"^###\s+\d{4}-\d{2}-\d{2}\s+(.+)$", r"○ \1", line) for line in zones.get("work", [])]
    return "\n".join([*main, "", *zones["etc"]]), written


def _groups_of(entry: dict[str, Any], brief: bool = False) -> tuple[list[tuple[str, list[str]]], bool]:
    if not entry.get("report"):
        found = entry_groups(entry["title"], entry["body"], brief=brief)
        if brief and not found[0] and entry.get("ai"):      # 524 — 일지에 요약이 없으면 사내 LLM 이 미리 정리해 둔 글로
            plan = "\n\n".join(f"## {part['head']}\n\n" + "\n".join(f"- {text}" for level, text in part["items"] if level == 1)
                               for part in _parse(entry["body"])[0] if _is_plan(part["head"]) and part["items"])
            return entry_groups(entry["title"], f"## 요약\n\n{entry['ai']}\n\n{plan}", brief=True)
        return found
    if brief:
        return [], False
    # 보고 제목이 "2026-12-01 보고" 뿐이면 알려 주는 것이 없다 — 과제명을 ○ 로
    title = entry["title"] or ""
    groups, lost = entry_groups(entry["project_title"] if not title or _REPORT_DATE_TITLE.match(title) else title, report_text(entry["body"]))
    return [group for group in groups if group[1]] or groups[:1], lost


def plain_source(body: str | None) -> str:
    """"원문" 시트에 싣는 글 — 메모 · 첨부만 빼고 쓴 그대로(표 · 목록 기호까지)."""
    return "\n".join(line.rstrip() for line in without_attachments(body).splitlines() if not _MEMO.match(line)).strip()


# ── 엑셀 ──────────────────────────────────────────────────────────────

def _partner_teams(conn: sqlite3.Connection) -> dict[str, list[str]]:
    """과제 → 유관부서 이름들(적은 차례)."""
    out: dict[str, list[str]] = {}
    for row in conn.execute("SELECT project_id, team FROM project_partner ORDER BY position, person"):
        if row["team"] not in out.setdefault(row["project_id"], []):
            out[row["project_id"]].append(row["team"])
    return out


def _year_weeks(year: int) -> list[dict[str, Any]]:
    today = clock.today()
    return weeks_of(year, until=today if thursday(today).year == year else None)


def _entries_by_week(conn: sqlite3.Connection, first: date, last: date) -> dict[str, dict[date, list[dict[str, Any]]]]:
    """과제 → 그 주의 월요일 → 일지(날짜순) 또는 그 주의 보고 하나(522). 도구가 남긴 줄은 뺀다."""
    from . import entry_summaries

    ready, as_is = entry_summaries.ready_texts(), entry_summaries.as_is_keys()
    out: dict[str, dict[date, list[dict[str, Any]]]] = {}
    for row in conn.execute(
        f"SELECT e.id, e.project_id, e.date, e.title, e.body FROM entry e WHERE e.date >= ? AND e.date <= ? AND {NOT_SYSTEM_ENTRY}"
        " ORDER BY e.date, COALESCE(e.created_at, ''), e.id", (first.isoformat(), last.isoformat())):
        day = _day(row["date"])
        if day:
            key = entry_summaries.key_of(row["project_id"], row["date"], row["body"]) if ready or as_is else ""
            out.setdefault(row["project_id"], {}).setdefault(day - timedelta(days=day.weekday()), []).append({**dict(row), "ai": ready.get(key), "as_is": key in as_is})
    # 522 — 그 주에 **확정한 보고**가 있으면 일지 대신 보고 하나만(여럿이면 가장 나중 것). 초안은 일지를 모아 붙인 것이라 안 본다
    for row in conn.execute(
        "SELECT r.id, r.project_id, r.report_date AS date, r.title, r.body, p.title AS project_title FROM report r JOIN project p ON p.id = r.project_id"
        " WHERE r.report_date >= ? AND r.report_date <= ? AND r.frozen_at IS NOT NULL AND TRIM(COALESCE(r.body, '')) <> ''"
        " ORDER BY r.report_date, r.frozen_at, r.id", (first.isoformat(), last.isoformat())):
        day = _day(row["date"])
        if day:
            weeks = out.setdefault(row["project_id"], {})
            monday = day - timedelta(days=day.weekday())
            before = weeks.get(monday, [])
            covered = before[0]["covered"] if before and before[0].get("report") else len(before)
            weeks[monday] = [{**dict(row), "report": True, "covered": covered}]      # covered — 보고에 자리를 내준 일지 수
    return out


def week_list(conn: sqlite3.Connection, year: int) -> list[dict[str, Any]]:
    """520 — 고를 수 있는 주와 그 주의 일지 수 · "확인필요" 로 나올 일지(내려받기 전에 열어 보완하게)."""
    from . import settings as settings_service

    weeks = _year_weeks(year)
    if not weeks:
        return []
    found = _entries_by_week(conn, weeks[0]["monday"], weeks[-1]["sunday"])
    titles = {row["id"]: row["title"] for row in conn.execute("SELECT id, title FROM project")}
    team = settings_service.project_code()
    teams = _partner_teams(conn)
    out = []
    for week in weeks:
        count, reports, by_ai, checks = 0, 0, 0, []
        for pid in sorted(found):
            entries = found[pid].get(week["monday"], [])
            if entries and entries[0].get("report"):
                reports += 1
                count += entries[0]["covered"]
            else:
                count += len(entries)
            blocks = week_blocks(entries, team, teams.get(pid))
            over = {block["entry"] for block in blocks if block["lines"] is None}
            by_ai += len({block["entry"] for block in blocks if block["ai"]} - over)
            checks += [{"project_id": pid, "project_title": titles.get(pid, pid), "entry_id": None if entries[i].get("report") else entries[i]["id"],
                        "report_id": entries[i]["id"] if entries[i].get("report") else None, "date": entries[i]["date"], "title": entries[i]["title"]}
                       for i in sorted(over)]
        out.append({"monday": week["monday"].isoformat(), "sunday": week["sunday"].isoformat(), "month": week["month"], "nth": week["nth"],
                    "entries": count, "reports": reports, "ai": by_ai, "checks": checks})
    return out


def pick_label(year: int, picked: list[dict[str, Any]], all_weeks: bool) -> str:
    """파일 이름에 넣을 말 — "2026년" · "2026년 12월 3주차" · "2026년 12월 1주차 외 2주"."""
    if all_weeks:
        return f"{year}년"
    first = f"{year}년 {picked[0]['month']}월 {picked[0]['nth']}주차"
    return first if len(picked) == 1 else f"{first} 외 {len(picked) - 1}주"


def _source_sheet(book: Any, sources: list[tuple[int, str, dict[str, Any]]], *, put_font: tuple, look: tuple, clean: Any) -> None:
    """521 — "원문" 시트: 칸에 다 못 넣은 일지의 글 전체. 한 줄이 엑셀의 줄 높이 한도를 넘지 않게 나눠 싣는다."""
    from openpyxl.styles import Alignment, PatternFill

    sheet = book.create_sheet("원문")
    widths = (7, 34, 12, 34, 110)
    for column, (name, width) in enumerate(zip(("번호", "과제명", "날짜", "제목", "원문"), widths), start=1):
        cell = sheet.cell(row=1, column=column, value=name)
        cell.font, cell.fill, cell.border = put_font[1], PatternFill("solid", fgColor="FFE8ECF3"), look[1]
        cell.alignment = Alignment(horizontal="center", vertical="center")
        sheet.column_dimensions["ABCDE"[column - 1]].width = width
    row = 2
    for number, title, entry in sources:
        chunks: list[list[str]] = [[]]
        room = CELL_LINES
        for line in plain_source(entry["body"]).split("\n"):
            # 아주 긴 한 줄도 한 칸 한도에 맞게 끊는다
            for at, piece in enumerate([line[i:i + 1200] for i in range(0, len(line), 1200)] or [""]):
                need = line_count(piece, widths[4]) or 1
                if need > room and chunks[-1]:
                    chunks.append([])
                    room = CELL_LINES
                if at and chunks[-1]:
                    chunks[-1][-1] += piece      # 끊은 줄의 뒤쪽이 같은 칸에 들어가면 줄바꿈 없이 잇는다
                else:
                    chunks[-1].append(piece)
                room -= need
        for index, chunk in enumerate(chunks):
            text = "\n".join(chunk)
            values = (number, title, entry["date"], f"{entry['title'] or ''} (보고)".strip() if entry.get("report") else entry["title"], text) if index == 0 else (number, "", "", "(이어서)", text)
            for column, value in enumerate(values, start=1):
                cell = sheet.cell(row=row, column=column)
                cell.value = clean(value) if isinstance(value, str) else value
                if isinstance(value, str) and value:
                    cell.data_type = "s"
                cell.font, cell.alignment, cell.border = put_font[0], look[0], look[1]
            sheet.row_dimensions[row].height = min(MAX_ROW_PT, max(18.0, max(line_count(text, widths[4]), line_count(title, widths[1])) * LINE_PT + 4))
            row += 1
    sheet.freeze_panes = "A2"
    sheet.page_setup.orientation = "landscape"
    sheet.print_title_rows = "1:1"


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
        raise LookupError("고른 주에 쓴 진행일지나 보고가 없습니다." if mondays is not None else f"{year}년에 쓴 진행일지가 없습니다.")

    team = settings_service.project_code()      # 설정 › 과제 번호 체계의 팀·부문 코드 = 팀명(521)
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
    gray = InlineFont(rFont="맑은 고딕", sz=9, color="FF7A828E")
    sources: list[tuple[int, str, dict[str, Any]]] = []      # "원문" 시트에 실을 일지(번호, 과제명, 일지)
    top = Alignment(wrap_text=True, vertical="top")

    def clean(text: str) -> str:
        return ILLEGAL_CHARACTERS_RE.sub("", text)

    def runs(text: str) -> list[TextBlock]:
        """굵게 · 취소선 표지를 서식으로. 표지는 엑셀에 쓸 수 없는 글자라 여기서 모두 걷힌다."""
        out, strong, struck = [], False, False
        for piece in re.split(f"([{BOLD}{STRIKE}])", text):
            if piece == BOLD:
                strong = not strong
            elif piece == STRIKE:
                struck = not struck
            elif clean(piece):
                out.append(TextBlock(InlineFont(rFont="맑은 고딕", sz=9, b=strong or None, strike=struck or None), clean(piece)))
        return out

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
            numbered: dict[int, int] = {}
            blocks = week_blocks(found, team, list(partners.get(pid, {})))
            for at, block in enumerate(blocks):
                parts += runs(("\n" if at else "") + f"○ {block['head']}")
                text = f"○ {block['head']}"
                note = ""
                last_of_entry = at + 1 == len(blocks) or blocks[at + 1]["entry"] != block["entry"]
                if block["source"] and (block["lines"] is None or block["cut"] or last_of_entry):
                    if block["entry"] not in numbered:
                        numbered[block["entry"]] = len(sources) + 1
                        sources.append((len(sources) + 1, project["title"], found[block["entry"]]))
                    note = f" ('원문' 시트 {numbered[block['entry']]}번)"
                if block["lines"] is None:
                    parts += [TextBlock(red, f"  {NEEDS_CHECK}"), TextBlock(gray, note)]
                    text += f"  {NEEDS_CHECK}{note}"
                    if block["plan"]:
                        parts += runs("\n" + block["plan"])
                        text += "\n" + block["plan"]
                else:
                    if block["ai"]:
                        parts.append(TextBlock(gray, "  (AI 정리)"))
                        text += "  (AI 정리)"
                    if block["lines"]:
                        parts += runs("\n" + "\n".join(block["lines"]))
                        text += "\n" + "\n".join(block["lines"])
                    if block["cut"]:               # 528 — 원문 그대로, 들어가는 데까지
                        note = f"\n{' ' * INDENTS[0]}… 이하{note.replace(' (', ' ', 1).removesuffix(')')}"
                    if note:                       # 큰 표가 있던 일지 — 내용 끝에 어디서 보는지
                        parts.append(TextBlock(gray, note))
                        text += note
                shown.append(text)
            put(number, 3 + index, CellRichText(*parts))
            tallest = max(tallest, line_count("\n".join(shown)))
        sheet.row_dimensions[number].height = min(MAX_ROW_PT, max(18.0, tallest * LINE_PT + 4))

    sheet.freeze_panes = "C2"            # 구분 · 과제명 · 머리줄은 넘겨도 보인다
    sheet.page_setup.orientation, sheet.page_setup.paperSize = "landscape", 8   # A3
    sheet.print_title_rows, sheet.print_title_cols = "1:1", "A:B"
    if sources:
        _source_sheet(book, sources, put_font=(body_font, head_font), look=(top, border), clean=clean)
    out = io.BytesIO()
    book.save(out)
    return out.getvalue(), pick_label(year, weeks, len(weeks) == len(every))
