"""518 — 한 해 진행일지를 주차별 엑셀로. 과제가 줄, 주차가 칸.

* 주 = 월 ~ 일요일. "○월 ○주차"는 그 주의 **목요일이 든 달**로 센다(국제 표준과 같은 방식) — 2026-12-28 ~ 2027-01-03 은 12월 5주차.
* 일지는 **일지에 적힌 날짜**로 그 주에 넣는다. 도구가 남긴 줄(상태 · 마감 변경)은 뺀다.
* 한 칸(과제 × 주)은 **한 업무**다(536) — `○ [팀명] 과제명(w/유관부서, 월)` 하나 아래에 그 주의 일지를 모두 합쳐 `    - 배경 · 목적 · 내용 · 진행 · 계획` 다섯으로
  모은다(`_LABELS`). 그 주에 확정한 보고가 있으면 보고 하나만, 제목은 보고에 쓴 대로. 메모 · 첨부 · 메일 인사말과 서명 · 빈 이름표는 뺀다.
* 칸은 회사 양식 크기(열 너비 155 · 맑은 고딕 14)로 **20줄 · 한 줄 한글 66자**까지 채운다. 넘치면 짧은 것부터 채우고 마지막 줄에 붉은
  `확인필요 — 이하 '원문' 시트 00번`. 계획은 1 ~ 2줄로 줄여 꼭 남긴다. 잘린 일지와 큰 표가 있던 일지의 글 전체는 둘째 시트 "원문"에 번호로 모은다.
* 파일은 그때그때 메모리에서 만든다 — 서버에 남기지 않고, 과제 · 일지는 읽기만 한다.
"""
from __future__ import annotations

import io
import math
import re
import sqlite3
import unicodedata
from datetime import date, timedelta
from collections.abc import Callable, Iterator
from typing import Any

from .. import clock
from .entries import _PLAN_HEAD
from .projects import NOT_SYSTEM_ENTRY

NEEDS_CHECK = "확인필요"
WEEK_WIDTH, WEEK_PT = 155, 14      # 회사 양식의 주차 칸 — 열 너비 · 맑은 고딕 크기(사용자, 536)
WEEK_CHARS = 132                   # 그 칸 한 줄에 드는 반각 글자 수 = 한글 66자(사용자가 셈)
CELL_LINES = 20                    # 그 칸에 보이는 줄 수(사용자가 셈 — 줄 높이 한도 409pt)
WEEK_LINE_PT = 20.25
SOURCE_LINES, LINE_PT = 30, 13.0   # "원문" 시트는 9pt 글자
MAX_ROW_PT = 409.0

_HEAD = re.compile(r"^\s{0,3}(#{1,6})\s+(.*?)\s*#*\s*$")
_MEMO = re.compile(r"^\s*> (💬 \*\*(?:팀장 )?메모\*\*|↳ \*\*답\*\*)")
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
_OWN_MARK = re.compile(r"^[○●◎■□]\s+(.+)$")                     # 본문에 직접 쓴 `○ 제목`
_TEAM_MARK = re.compile(r"^\[[^\]]*(팀|부|실|그룹|센터|파트|섹션|담당|TF)\]", re.I)
# 530 — 이미 보고 양식으로 쓴 줄 `○ [선강DX개발팀] 업무명`. ○ 대신 ㅇ · O · ① 로 치거나, 들여 쓰거나, 목록 기호 뒤에 적기도 한다
_FORMED = re.compile(r"^\s*(?:>\s*)?(?:[-*+]\s+)?(?:\*\*|__)?\s*(?:[○●◎■□◯⊙❍⚪ㅇOo]|[①-⑳])\s*(?:\*\*|__)?\s*(\[[^\]\n]{2,40}\](?!\().*)$")
TABLE_ROWS, TABLE_COLS = 8, 6      # 이보다 큰 표는 칸에 풀지 않고 "원문" 시트로


# 529 — 요약의 머리말. `## 요약` 만이 아니라 메일 요약 · AI 요약 · 1. 요약 · [요약] · **요약** · 요약: 도 같은 것으로 본다
_SUMMARY_WORD = (r"(?:(?:사내\s*)?(?:AI|LLM)|메일|핵심|주요|내용|본문|업무|진행|주간|금주|보고|회의|결과|전체|간단|한\s*줄|\d+\s*줄)")
_SUMMARY = re.compile(rf"^[\s\d.)(\[【<「■□○●◎*-]*(?:{_SUMMARY_WORD}\s*){{0,3}}요약(?:본|문|\s*내용|\s*정리|\s*사항)?\s*[\])】>」]*\s*(?:[:：(—–-].*)?$", re.I)
_SOFT_HEAD = re.compile(r"^\s*(?:\*\*|__)?\s*[\[【<「]?\s*([^\[\]【】<>「」*:：]{1,30}?)\s*[\]】>」]?\s*[:：]?\s*(?:\*\*|__)?\s*[:：]?\s*$")
_MARKED = re.compile(r"^\s*(?:\*\*|__|[\[【<「])|[:：]\s*(?:\*\*|__)?\s*$")      # 굵게 · 괄호 · 쌍점 — 제목처럼 쓴 줄


def is_summary(head: str) -> bool:
    return bool(_SUMMARY.match(bare(head)))


_TARGET = re.compile(r"\((?:<[^>\n]*>|(?:[^()\n]|\([^()\n]*\))*)\)")


def _links(text: str, put: Callable[[str, str, bool], str]) -> str:
    """`[이름](주소)` · `![이름](주소)` 를 `put(이름, 주소, 그림인가)` 로 바꾼다. 이름 속 대괄호(`[[선강] 자료.xlsx](…)`)도 짝을 맞춰 읽는다(536)."""
    at = 0
    while (close := text.find("](", at)) >= 0:
        target = _TARGET.match(text, close + 1)
        depth, start = 1, close - 1
        while start >= 0:
            escaped = start > 0 and text[start - 1] == "\\"
            if text[start] == "]" and not escaped:
                depth += 1
            elif text[start] == "[" and not escaped:
                depth -= 1
                if depth == 0:
                    break
            start -= 1
        if start < 0:                                       # 짝이 안 맞으면 가장 가까운 [
            start = text.rfind("[", 0, close)
        if not target or start < 0:
            at = close + 2
            continue
        image = start > 0 and text[start - 1] == "!"
        new = put(text[start + 1:close], target.group(0)[1:-1].strip("<> "), image)
        begin = start - 1 if image else start
        text = text[:begin] + new + text[target.end():]
        at = begin + len(new)
    return text


def _inline(text: str) -> str:
    text = _links(text, lambda name, _target, _image: name)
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
_ATTACH_WORD = r"(?:첨부\s*(?:파일|문서|자료|물)?|붙임|별첨|attachments?)"
_ATTACH_HEAD = re.compile(rf"^\s{{0,3}}#{{1,6}}\s*{_ATTACH_WORD}\s*(?:목록)?\s*(?:\(?\d+\s*(?:건|개)\)?)?\s*#*\s*$", re.I)
_ATTACH_LINE = re.compile(rf"^[\s>]*(?:[-*+•·]\s+|\d+[.)]\s*|[①-⑳]\s*)?(?:📎\s*)?(?:\*\*|__)?(?:관련\s*)?{_ATTACH_WORD}\s*(?:\*\*|__)?\s*(?:$|[:：]|\(?\d+\s*(?:건|개)\)?\s*(?:$|[:：]))", re.I)
_FILE = r"[^\s,|/\\:*?\"<>][^,|/\\:*?\"<>\n]*?\.(?:pdf|docx?|xls[xmb]?|pptx?|hwpx?|zip|7z|png|jpe?g|gif|bmp|csv|txt|eml|msg|dwg|mp4)"
_FILE_ONLY = re.compile(rf"^[\s>]*(?:[-*+]\s+|\d+[.)]\s+)?(?:📎\s*)?{_FILE}(?:\s*\([\d.,]+\s*[KMG]?B\))?(?:\s*,\s*{_FILE}(?:\s*\([\d.,]+\s*[KMG]?B\))?)*\s*$", re.I)


# 앱에 올린 첨부의 주소 — 지금 과제(`../assets/…`) · 다른 과제(`../../과제/assets/…`) · 앱 주소(`/files/…`). 바깥 누리집(`https://…/assets/`)은 아니다
_ASSET = re.compile(r"^(?!\w+://)(?:/files/|(?:[^\n]*/)?assets/)")
_ASSET_LEFT = re.compile(r"\(?<(?![\w]+://)[^<>\n]*assets/[^<>\n]*>\)?|\((?:\.\./)+(?:[^()\n]|\([^()\n]*\))*assets/(?:[^()\n]|\([^()\n]*\))*\)?|(?:\.\./)+\S*assets/\S+")
# 링크를 빼면 뜻이 없어지는 안내 — "자세한 내용은 [링크] 참조"
_POINTER = re.compile(r"^(?:(?:자세한|상세한?|세부|관련|아래|다음)\s*)*(?:내용|사항|자료|결과|파일|문서|링크)?\s*(?:은|는|을|를)?\s*(?:참조|참고|첨부|확인|별도)\s*(?:함|요|하세요|바람|바랍니다|부탁\s*드립니다|하시기\s*바랍니다)?[\s.]*$")


def without_attachments(body: str | None) -> str:
    """본문에서 첨부에 대한 것을 모두 걷은 글. 문장 속 첨부 링크는 링크만 빠지고 문장은 남는다."""
    out, skipping, fenced = [], False, False
    body = re.sub(r"\][ \t]*\n[ \t]*(?=\(<?(?!\w+://)[^\n]*assets/)", "]", body or "")      # 이름과 주소가 두 줄로 갈린 링크
    for line in body.splitlines():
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
        clean = _links(line, lambda name, target, image: "" if image or _ASSET.match(target) else f"[{name}](<{target}>)")
        clean = line if clean == _links(line, lambda name, target, image: f"[{name}](<{target}>)") else clean
        clean = _ASSET_LEFT.sub("", clean)
        if clean != line:
            # 링크를 빼고 나면 기호 · 용량만 남는 줄은 줄째 뺀다
            if not re.sub(r"\([\d.,]+\s*[KMG]?B\)|📎|[\s>*+\-·,:|]|^\s*(?:\d+[.)]|#+\s)", "", clean, flags=re.I) and "|" not in clean:
                continue
            indent = len(clean) - len(clean.lstrip())
            text = re.sub(r"[ \t]{2,}", " ", clean[indent:])
            if "|" not in text:
                text = re.sub(r"\(\s*[,·/]*\s*\)", "", text)              # 빈 괄호 · 링크 사이에 있던 쉼표
                text = re.sub(r"([:：])\s*(?:[,·/&]\s*)+", r"\1 ", re.sub(r"(?:\s*[,·/&])+\s*$", "", text))
            clean = clean[:indent] + text.rstrip()
            if _POINTER.match(re.sub(r"^\s*(?:>\s*)?(?:[-*+•·]|\d+[.)]|[①-⑳])?\s*", "", clean)):
                continue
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


# ── 536 ③ 메일의 인사말 · 서명 ─────────────────────────────────────────────────
_GREETING = re.compile(
    r"^(?:(?:[가-힣A-Za-z0-9·/&()]+\s*){0,4}님(?:들)?[,\s]*)?안녕하(?:세요|십니까|셨습니까)(?:[,\s]*(?:[가-힣A-Za-z0-9·/&()]+\s*){1,4}님(?:들)?)?$"
    r"|^(?:반갑습니다|이상(?:입니다|임)?|끝)$"
    r"|^(?:항상|늘|오늘도|모두|그럼|바쁘신\s*(?:중에|와중에))?\s*(?:(?:업무에?|많은|협조(?:해\s*주셔서|에)?|도움(?:에)?|노고에|관심(?:에)?)\s*)*(?:대단히|정말|미리)?\s*(?:감사합니다|감사드립니다|고맙습니다)$"
    r"|^(?:항상|늘|오늘도|모두)?\s*(?:업무에\s*)?수고(?:가|들)?\s*(?:많으십니다|많으세요|많으셨습니다|하십니다|하세요|하십시오|하셨습니다)$"
    r"|^(?:그럼\s*|앞으로도\s*)?(?:많은\s*)?(?:협조|관심)?(?:를|을)?\s*(?:잘\s*)?부탁\s*드(?:립니다|리겠습니다)$"
    r"|^(?:좋은|즐거운|행복한|편안한|남은)\s*(?:하루|주말|저녁|오후|오전|한\s*주|연휴|명절)\s*(?:되세요|되십시오|보내세요|보내십시오|보내시기\s*바랍니다)$")
_JOB = r"(?:책임|선임|수석|사원|대리|과장|차장|부장|팀장|파트장|실장|그룹장|센터장|매니저|프로|연구원|박사|기사|주임|계장)"
_SURNAME = "김이박최정강조윤장임한오서신권황안송류유전홍고문양손배백허남심노하곽성차주우구민진나지엄채원천방공현함변염여추도소석선설마길연위표명기반왕금옥육인맹제모탁국어은편용"
_INTRO = re.compile(rf"^(?:저는\s*)?((?:[가-힣A-Za-z0-9·/&()]+\s+)*)(?:(?!{_JOB}\s*입니다)([{_SURNAME}][가-힣]{{1,3}})|0{{2,3}}|[Oo○]{{2,3}})\s*({_JOB})?\s*입니다$")
_NOT_NAME = re.compile(r"(?:완료|예정|진행|정상|이상|지연|변경|보고|조치|조사|제외|제출|공유|요청|문제|원인|결과|내용|계획|상태|필요|가능|불가|사항|현황|일정|자료|방안|수준|단계|대상|기준|유지|종료|추가|하락|상승|감소|증가|중|건|것)$")
_ORG = re.compile(r"(?:팀|부|실|그룹|센터|파트|섹션|TF|본부|연구소|공장)\s*$")
_CLOSING = re.compile(rf"^(?:[가-힣A-Za-z0-9·/&()]+\s+){{0,4}}(?:[가-힣]{{2,4}}|[0Oo○]{{2,3}})\s*{_JOB}?\s*(?:드림|올림|배상)$")
_CONTACT = re.compile(r"^(?:(?:tel|phone|mobile|h\.?\s*p|m|t|f|fax|전화(?:번호)?|휴대폰|핸드폰|팩스|내선|연락처|e-?mail|이메일|메일)\s*[.:：)]*\s*)?(?:\+?\d[\d\s().-]{6,}\d|[\w.+-]+@[\w-]+(?:\.[\w-]+)+)$", re.I)
_MAIL_FIELD = re.compile(r"^(?:발신(?:자|인)?|수신(?:자|인)?|(?:숨은\s*)?참조(?:자|인)?|보낸\s*(?:사람|이|날짜|시간)|받는\s*(?:사람|이)|받은\s*날짜|제목|from|to|b?cc|sent|date|subject)\s*[:：]", re.I)
_BULLET = re.compile(r"^\s*(?:>\s*)*(?:(?:[-*+•·○]|\d+[.)]|[①-⑳])\s+)?")


def without_courtesy(body: str) -> str:
    """메일에서 옮겨 온 인사말 · 자기소개 · 서명 · 발신 / 수신 줄을 뺀 글. **문장 전체가** 그 꼴일 때만 — 업무 문장 속의 말은 그대로 둔다.
    "○○○입니다"는 인사말 바로 앞뒤에서만, 발신 · 수신은 두 줄 넘게 잇따를 때만 메일 머리로 본다."""
    lines = body.splitlines()
    bodies = [bare(re.sub(r"\*\*|__", "", _BULLET.sub("", line))).strip() for line in lines]
    fields = [at for at, text in enumerate(bodies) if _MAIL_FIELD.match(text)]
    drop = {at for at in fields if any(other != at and abs(other - at) <= 3 for other in fields)}
    out, fenced, greeted = [], False, 0          # greeted — 인사말 뒤 두 문장 안인가
    for at, line in enumerate(lines):
        if line.lstrip().startswith("```"):
            fenced = not fenced
        text = bodies[at]
        if fenced or not text or _HEAD.match(line) or "|" in line:
            out.append(line)
            continue
        if at in drop or _CONTACT.match(text):
            continue
        after = next((other for other in bodies[at + 1:] if other), "")
        kept, changed = [], False
        for sentence in re.split(r"(?<=[.!?~])\s+", text):
            core = sentence.strip(" .,!~^;:)")
            if _GREETING.match(core):
                greeted, changed = 2, True
            elif _CLOSING.match(core):
                changed = True
            elif (greeted or _GREETING.match(after.strip(" .,!~^;:)"))) and _is_intro(core):
                changed = True
            else:
                kept.append(sentence)
                greeted = max(0, greeted - 1)
        if not changed:
            out.append(line)
        elif kept:
            out.append(_BULLET.match(line).group(0) + " ".join(kept))
    return "\n".join(out)


def _is_intro(core: str) -> bool:
    """"선강DX개발팀 홍길동입니다" — "측정 완료입니다" 와 가린다: 성으로 시작하는 세 글자 이름이거나, 소속 · 직함이 붙은 이름."""
    found = _INTRO.match(core)
    if not found:
        return False
    before, name, job = found.groups()
    if name is None:
        return True
    if _NOT_NAME.search(name):
        return False
    return bool(job or _ORG.search(before)) or (len(name) == 3 and not before.strip())


# ── 536 ① 다섯 묶음 ───────────────────────────────────────────────────────
_LABELS = ("배경", "목적", "내용", "진행", "계획")
_SAME = {      # 소제목이 이 말이면 그 묶음의 이름과 같은 뜻 — 이름은 버리고 아래 글만 모은다(빈칸은 셈하지 않음)
    "배경": "배경 추진배경 현황 현상 필요성 추진필요성 개요 과제개요 업무개요 배경및현황 현황및배경 현황및문제점 배경및필요성",
    "목적": "목적 추진목적 목표 추진목표 배경및목적 목적및배경 목적및목표",
    "내용": "내용 주요내용 검토내용 회의내용 논의내용 논의사항 협의내용 협의사항 세부내용 상세내용 상세 본문 원문 메일 메일원문 메일내용 업무내용 추진내용 작업내용 주요업무 주요사항 비고 기타",
    "진행": "진행 진행기록 진행사항 진행내용 진행상황 진행현황 진행경과 경과 추진경과 추진현황 추진사항 추진실적 실적 수행내용 수행사항 주요진행",
    "계획": "계획 향후계획 다음계획 차주계획 다음주계획 추진계획 세부계획 후속계획 향후일정 추진일정 일정 예정 예정사항 향후추진계획 후속조치 후속업무 할일 todo",
}
_NAMED = {     # 묶음은 정해지지만 그 말이 뜻을 가져서 이름을 남기는 소제목
    "배경": "문제점 문제 문제사항", "목적": "기대효과 효과", "내용": "요청사항 확인사항 확인필요사항 확인필요 결정사항 참고사항",
    "진행": "이슈 이슈사항 주요이슈 특이사항 특이사항및이슈 결과 측정결과 검토결과 회의결과 조치 조치사항 조치내용 조치결과",
}
_BY_WORD = {word: (label, False) for label, words in _SAME.items() for word in words.split()}
_BY_WORD |= {word: (label, True) for label, words in _NAMED.items() for word in words.split()}
_BY_TAIL = (("배경", r"(?:배경|필요성|문제점)$"), ("목적", r"(?:목적|목표|기대\s*효과)$"), ("진행", r"(?:결과|경과|진행|이슈|진행\s*(?:상황|현황|사항)|조치(?:\s*(?:사항|내용))?)$"), ("계획", r"(?:계획|예정|일정)$"))
_LABELLED = re.compile(r"^(배경|목적|내용|진행|계획)\s*[:：]")      # 팀이 첫 단계에 쓰는 말은 거의 이것으로 정해져 있다(521)
_ANY_LABELLED = re.compile(r"^([^:：]{1,14}?)\s*[:：]\s*(.*)$", re.S)
_LOG_MARK = "\x03"


def _head_word(head: str) -> str:
    """`1. [향후 계획]` → `향후계획`."""
    text = re.sub(r"^\s*(?:\d+(?:[.\-]\d+)*[.)]?|\(\d+\)|[①-⑳]|[가-하][.)]|[IVXⅠ-Ⅹ]+[.)]?)\s*(?=\D)", "", bare(head))
    return re.sub(r"[\s\[\]【】<>「」■□○●◎:：.]", "", text).lower().replace("&", "및")


def _exact_label(head: str) -> tuple[str, bool] | None:
    """소제목 → (묶음, 이름을 남기는가). 정해 둔 말이 아니면 None."""
    word = _head_word(head)
    return _BY_WORD.get(word) or (("계획", False) if word and _PLAN_HEAD.match(f"## {bare(head)}") else None)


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

    for raw in [*re.sub(r"<!--.*?-->", "", without_courtesy(without_attachments(body)), flags=re.S).expandtabs(4).splitlines(), ""]:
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
        if raw.startswith(_LOG_MARK):                          # 보고의 진행 내용에 모아 붙은 일지의 제목
            stack.clear()
            parts.append({"head": _inline(raw[1:]), "depth": 9, "items": [], "own": True, "log": True})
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
        if soft and (is_summary(soft.group(1)) or parts[-1].get("soft")
                     or not is_summary(parts[-1]["head"]) and _exact_label(soft.group(1))):      # `**요약**` · `요약:` 과, 그 뒤의 `**상세**` · `**향후 계획**`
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


def _clip(line: str, lines: int = PLAN_LINES) -> str:
    """그 줄 수를 넘는 글은 … 로 끊는다."""
    if line_count(line) <= lines:
        return line
    room, at = lines * WEEK_CHARS - 1, 0                  # … 한 자 몫을 남긴다
    while at < len(line) and (wide := _units(line[at])) <= room:
        room -= wide
        at += 1
    line = line[:at].rstrip()
    return line + (BOLD if line.count(BOLD) % 2 else "") + (STRIKE if line.count(STRIKE) % 2 else "") + "…"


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


# ── 536 일지 → 묶음 → 칸 ─────────────────────────────────────────────────────
# 글 한 줄은 마디 `{text, below: [마디]}`. 묶음 하나는 `{label, nodes, plain}` — plain 은 일지 제목을 붙여 줄 만한, 이름 없이 쓴 글인가.

def _node(text: str, below: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    return {"text": text, "below": below or []}


def _tree(items: list[tuple[int, str]]) -> list[dict[str, Any]]:
    """`(단계, 글)` 들 → 마디. 아래가 빈 이름표(`참고자료 :`)와 빈 줄은 아래에서부터 걷는다(536 ⑤)."""
    top: list[dict[str, Any]] = []
    open_: list[tuple[int, dict[str, Any]]] = []
    for level, text in items:
        node = _node(text)
        while open_ and open_[-1][0] >= level:
            open_.pop()
        (open_[-1][1]["below"] if open_ else top).append(node)
        open_.append((level, node))
    return top


def _pruned(nodes: list[dict[str, Any]], first: bool = True) -> list[dict[str, Any]]:
    out = []
    for node in nodes:
        below = _pruned(node["below"], False)
        text = bare(node["text"]).strip()
        if first and not below and re.search(r"[:：]\s*$", text) and _exact_label(text):      # `- 내용 :` 다음 줄에 들여 쓰지 않고 적었을 수 있다
            out.append(_node(node["text"]))
            continue
        if not below and (not re.search(r"[^\s☐☑:：,·/|-]", text) or re.search(r"[:：]\s*$", text)):
            continue
        out.append(_node(node["text"], below))
    return out


def _named(name: str, nodes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """이름 아래로 묶는다 — 아래가 한 줄뿐이면 `_draw` 가 `이름 : 글` 한 줄로 그린다."""
    return [{**_node(name, nodes), "named": True}] if name and nodes else nodes


def _joined(nodes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out = []
    for node in nodes:
        below = _joined(node["below"])
        if node.get("named") and len(below) == 1 and not below[0]["below"]:
            out.append(_node(f"{node['text']} : {below[0]['text']}"))
        else:
            out.append(_node(node["text"], below))
    return out


def _split(nodes: list[dict[str, Any]], label: str | None) -> list[dict[str, Any]]:
    """첫 단계에서 `- 배경 : …` 으로 나눠 쓴 글을 묶음으로. 소제목으로 이미 묶음이 정해진 글은 다섯 이름만, 아니면 비슷한 말(`일정 :`)도 본다."""
    out: list[dict[str, Any]] = []
    flat = None                    # `- 내용 :` 다음에 들여 쓰지 않고 이어 적은 줄들이 갈 묶음
    for node in nodes:
        text = node["text"]
        plain = bare(text)
        told = _ANY_LABELLED.match(plain)
        found = _exact_label(told.group(1)) if told and (label is None or _LABELLED.match(plain)) else None
        if found:
            name = "" if not found[1] else bare(told.group(1)).strip()
            at = re.search(r"[:：]", text).end()
            rest = re.sub(f"^[{BOLD}{STRIKE}]+(?=\\s)", "", text[at:]).strip()
            rest = rest if rest.count(BOLD) % 2 == 0 and rest.count(STRIKE) % 2 == 0 else bare(rest)
            inner = [_node(rest, node["below"])] if rest else node["below"]
            out.append({"label": found[0], "nodes": _named(name, inner), "plain": False})
            flat = out[-1] if not inner else None
            if flat:
                flat["said"] = name
        elif not node["below"] and re.search(r"[:：]\s*$", plain):
            continue
        elif flat is not None:
            flat["nodes"].append(node)
        elif out and out[-1]["plain"]:
            out[-1]["nodes"].append(node)
        else:
            out.append({"label": label or "내용", "nodes": [node], "plain": True})
    for section in out:
        if said := section.pop("said", ""):
            section["nodes"] = _named(said, section["nodes"])
    return out


def _work_name(head: str) -> str:
    """`[선강DX개발팀] 업무 1(w/제강부, 10월)` → `업무 1` — 칸의 ○ 줄에 이미 있는 것은 뗀다."""
    text = re.sub(r"\((?:[^()]*\d{1,2}\s*월[^()]*|\s*w/[^()]*)\)\s*$", "", head)
    return (re.sub(r"^\[[^\]]*\]\s*", "", text) if _TEAM_MARK.match(bare(text)) else text).strip() or head


def _sections(parts: list[dict[str, Any]], report: bool = False) -> tuple[list[dict[str, Any]], list[str]]:
    """구분들 → 묶음들과, 글쓴이가 세운 업무 제목들(보고의 ○ 제목 후보). 소제목은 ○ 가 되지 않는다 — 다섯 묶음 가운데 하나로 가고,
    정해 둔 말이 아니면 이름을 살려 그 묶음 안의 한 줄로 둔다. 업무 제목이 여럿이면 저마다 이름을 붙인다."""
    made: list[dict[str, Any]] = []
    works: list[dict[str, Any]] = []
    work: dict[str, Any] | None = None
    for part in parts:
        head, items = part["head"], _pruned(_tree(part["items"]))
        if not head:
            work, name, label = None, "", None
        elif found := _exact_label(head):
            label, name = found[0], bare(head) if found[1] else ""
            name = re.sub(r"^\s*\d+[.)]\s*", "", name)
            if work and not (work["own"] or part["depth"] > work["depth"]):
                work = None
        elif is_summary(head):
            label, name, work = "내용", "", None
        else:
            label = next((label for label, tail in _BY_TAIL if re.search(tail, bare(head))), "내용")
            name = ""
            if work and not part.get("own") and (not work["own"] and part["depth"] > work["depth"]):
                name = head                                # 업무 제목 아래의 작은 소제목
            else:
                work = {"name": _work_name(head), "depth": part["depth"], "own": bool(part.get("own")), "log": bool(part.get("log")), "topic": False, "used": False}
                works.append(work)
                label = None if any(_LABELLED.match(bare(node["text"])) for node in items) else label
        for section in _split(items, label):
            if work:
                work["used"] = True
                work["topic"] = work["topic"] or (section["plain"] and not name and not work["own"])
            nodes = _named(name, section["nodes"]) if section["plain"] else section["nodes"]
            made.append({"label": section["label"], "nodes": nodes, "plain": section["plain"] and not name, "work": work})
    used = [one for one in works if one["used"]]
    shown = len({one["name"] for one in used}) > 1
    out = []
    for section in made:
        one = section.pop("work")
        if not section["nodes"]:
            continue
        if one and (shown or one["topic"] and not report) and section["label"] != "계획":
            section["nodes"], section["plain"] = _named(one["name"], section["nodes"]), False
        last = next((other for other in reversed(out) if other["label"] == section["label"]), None)
        if last and last["nodes"] and len(section["nodes"]) == 1 and last["nodes"][-1]["below"] and last["nodes"][-1]["text"] == section["nodes"][0]["text"]:
            last["nodes"][-1]["below"] += section["nodes"][0]["below"]      # 같은 이름은 한 번만
            continue
        out.append(section)
    return out, [one["name"] for one in used if not one["log"]]


def _read_entry(entry: dict[str, Any], project_title: str = "", brief: bool = False) -> dict[str, Any] | None:
    """일지(또는 보고) 하나 → `{sections, lost, heads}`. 요약이 있으면 늘 요약만(529). `brief` 면 줄인 글이 있을 때만 —
    보고 양식으로 쓴 부분(530), 없으면 사내 LLM 정리본(524, `ai`)."""
    body = report_text(entry["body"]) if entry.get("report") else entry["body"]
    parts, lost, _ = _parse(body)
    summary = _summary_items(parts)
    ai = False
    if not summary and brief:
        if formed := _formed_parts(parts):
            parts = formed
        elif entry.get("ai"):
            summary, ai = _summary_items(_parse(f"## 요약\n\n{entry['ai']}")[0]), True
        if not formed and not summary:
            return None
    if summary:
        sections = [section for section in _split(_pruned(_tree(summary)), None) if section["nodes"]]
        if not any(section["label"] == "계획" for section in sections):      # 요약에 계획이 없으면 원문의 계획을
            sections += [section for section in _sections([part for part in parts if not is_summary(part["head"])])[0] if section["label"] == "계획"]
        return {"sections": [{**section, "plain": False} for section in sections], "lost": False, "heads": [], "ai": ai}
    sections, heads = _sections(parts, bool(entry.get("report")))      # 보고에 하나뿐인 제목은 ○ 로 간다
    title = _inline(entry["title"] or "")
    if not entry.get("report") and title and bare(title) != project_title:
        # 이름 없이 쓴 글은 무엇에 대한 것인지 일지 제목이 알려 준다
        plain = next((label for label in ("내용", "진행") if any(s["plain"] and s["label"] == label for s in sections)), None)
        mine = [s for s in sections if s["plain"] and s["label"] == plain]
        if mine:
            nodes = [node for section in mine for node in section["nodes"]]
            if not (len(nodes) == 1 and bare(title) in bare(nodes[0]["text"])):
                nodes = _named(title, nodes)
            at = sections.index(mine[0])
            sections = [s for s in sections if s not in mine]
            sections.insert(at, {"label": plain, "nodes": nodes, "plain": False})
        elif not sections:
            sections = [{"label": "내용", "nodes": [_node(title)], "plain": False}]      # 본문을 비워 둔 일지
    return {"sections": sections, "lost": lost, "heads": heads, "ai": ai}


# 단계마다 앞에 두는 빈칸 — 팀이 실제로 띄우는 수(521, 사용자가 셈). 맑은 고딕에서 - 는 ○ 다음 글자, ① 은 "- 배경 : " 다음 글자쯤에 선다
INDENTS = (4, 14, 18)


def _walk(nodes: list[dict[str, Any]], depth: int = 0) -> Iterator[tuple[int, dict[str, Any]]]:
    for node in nodes:
        yield depth, node
        yield from _walk(node["below"], depth + 1)


def _draw(label: str, nodes: list[dict[str, Any]]) -> list[str]:
    """묶음 하나의 줄들 — 한 가지면 `- 내용 : 글` 아래 ①②, 여럿이면 `- 내용 :` 아래 ①②, 더 깊은 것은 `·`."""
    first, second, third = (" " * n for n in INDENTS)
    if not nodes:
        return []
    if len(nodes) == 1:
        out, rows = [f"{first}- {label} : {nodes[0]['text']}"], _joined(nodes[0]["below"])
    else:
        out, rows = [f"{first}- {label} :"], _joined(nodes)
    number = 0
    for depth, node in _walk(rows):
        if depth == 0:
            number += 1
            out.append(f"{second}{circled(number)} {node['text']}")
        else:
            out.append(f"{third}· {node['text']}")
    return out


def _plan_line(nodes: list[dict[str, Any]]) -> str:
    """`    - 계획 : 첫째, 둘째 외 3건`."""
    tops = [node["text"] for node in _joined(nodes)]
    more = f" 외 {len(tops) - PLAN_ITEMS}건" if len(tops) > PLAN_ITEMS else ""
    return _clip(f"{' ' * INDENTS[0]}- 계획 : " + ", ".join(tops[:PLAN_ITEMS]) + more)


def _units(text: str) -> int:
    return sum(2 if unicodedata.east_asian_width(ch) in "WFA" else 1 for ch in bare(text))


def line_count(text: str, chars: int = WEEK_CHARS) -> int:
    """한 줄에 반각 `chars` 자가 드는 칸에서 줄바꿈되어 보이는 줄 수(어림)."""
    return sum(max(1, math.ceil(_units(line) / chars)) for line in text.split("\n")) if text else 0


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


def _share(needs: list[int], room: int) -> list[int]:
    """남은 줄 나누기 — 짧은 것은 다 넣고, 긴 것들이 나머지를 고르게 나눈다."""
    out = [0] * len(needs)
    waiting = sorted(range(len(needs)), key=lambda at: (needs[at], at))
    while waiting:
        at = waiting.pop(0)
        out[at] = min(needs[at], max(0, room) // (len(waiting) + 1)) if room >= len(waiting) + 1 else min(1, max(0, room))
        room -= out[at]
    return out


def _trimmed(nodes: list[dict[str, Any]], room: int) -> tuple[list[dict[str, Any]], bool]:
    """마디들을 앞에서부터 그 줄 수만큼만. 걸친 긴 글은 … 로 끊는다. (남긴 것, 잘렸는가)"""
    pad = " " * (INDENTS[1] + 3)
    left, stopped = room, False

    def take(level: list[dict[str, Any]]) -> list[dict[str, Any]]:
        nonlocal left, stopped
        out = []
        for node in level:
            if stopped or left <= 0:
                stopped = True
                break
            if node.get("named") and len(node["below"]) == 1 and not node["below"][0]["below"]:      # `이름 : 글` 한 줄로 그려질 것
                lead, text = pad + f"{node['text']} : ", node["below"][0]["text"]
                if line_count(lead + text) > left:
                    text, stopped = _clip(lead + text, left)[len(lead):] or "…", True
                left -= line_count(lead + text)
                out.append({**node, "below": [_node(text)]})
                continue
            need = line_count(pad + node["text"])
            if need > left:
                out.append(_node(_clip(pad + node["text"], left)[len(pad):]))
                left, stopped = 0, True
                break
            left -= need
            out.append({**node, "below": take(node["below"])})
        return out

    kept = take(nodes)
    return kept, stopped


def week_cell(entries: list[dict[str, Any]], project_title: str, team: str = "", partners: list[str] | None = None) -> dict[str, Any]:
    """한 과제의 한 주 → 칸 하나 `{head, lines, cut, checks, source, ai}`(536). 숫자는 `entries` 의 차례.

    * `cut` 다 못 들어간 일지 · `checks` 그 가운데 손봐야 할 것(요약 · 보고 양식 · [원문 그대로 쓰기] · AI 정리본은 이미 정리된 것이라 뺀다)
    * `source` "원문" 시트에 실을 일지 · `ai` 사내 LLM 정리본을 쓴 일지
    * 넘치면 줄인 글(보고 양식 부분 · 정리본)이 있는 일지를 긴 것부터 바꿔 보고, 그래도 넘치면 고르게 잘라 채운다.
    """
    read = [_read_entry(entry, project_title) for entry in entries]
    head = project_title
    if entries[-1].get("report"):                       # 확정한 보고는 제목을 쓴 그대로(사용자, 536)
        title, own = _inline(entries[-1]["title"] or ""), read[-1]["heads"]
        head = _report_head(entries[-1]) if len(set(own)) == 1 else project_title if not title or _REPORT_DATE_TITLE.match(title) else title
    head = with_tail(with_team(head, team), entries[-1]["date"], partners or [])

    def queues() -> list[tuple[str, int, list[dict[str, Any]]]]:
        return [(label, at, nodes) for label in _LABELS[:-1] for at, one in enumerate(read)
                if (nodes := [node for section in one["sections"] if section["label"] == label for node in section["nodes"]])]

    def plans() -> tuple[list[dict[str, Any]], bool]:
        mine = [section for one in reversed(read) for section in one["sections"] if section["label"] == "계획"]      # 나중 일지의 계획부터
        return list({repr(node): node for section in mine for node in section["nodes"]}.values()), all(not section["plain"] for section in mine)

    def drawn(kept: list[tuple[str, int, list[dict[str, Any]]]], plan: list[str]) -> list[str]:
        out = []
        for label in _LABELS[:-1]:
            seen: set[str] = set()
            nodes = []
            for node in (node for name, _, mine in kept if name == label for node in mine):
                key = repr(node)
                if key not in seen:                     # 같은 글을 두 일지에 적었으면 한 번만
                    seen.add(key)
                    nodes.append(node)
            out += _draw(label, nodes)
        return out + plan

    def size(lines: list[str], extra: int = 0) -> int:
        return line_count(f"○ {head}  (AI 정리)") + line_count("\n".join(lines)) + extra

    swapped: set[int] = set()
    while True:
        nodes, formed = plans()
        full = _draw("계획", nodes)
        short = full if line_count("\n".join(full)) <= PLAN_LINES else [_plan_line(nodes)]
        lost = {at for at, one in enumerate(read) if one["lost"]}
        note = 1 if lost or any(one["ai"] for one in read) else 0
        for plan in ([full, short] if formed else [short]):
            lines = drawn(queues(), plan)
            if size(lines, note) <= CELL_LINES:
                break
        else:
            waiting = sorted((at for at in range(len(entries)) if at not in swapped),
                             key=lambda at: -sum(1 for section in read[at]["sections"] for _ in _walk(section["nodes"])) - len(entries[at]["body"] or "") / 1e6)
            for at in waiting:
                swapped.add(at)
                if less := _read_entry(entries[at], project_title, brief=True):
                    read[at] = less
                    break
            else:
                break
            continue
        break
    cut: set[int] = set()
    if size(lines, note) > CELL_LINES:
        rows = queues()
        pad = " " * (INDENTS[1] + 3)
        needs = [sum(line_count(pad + node["text"]) for _, node in _walk(_joined(nodes))) for _, _, nodes in rows]
        for room in range(CELL_LINES, -1, -1):
            kept, cut = [], set()
            for (label, at, nodes), share in zip(rows, _share(needs, room)):
                some, stopped = _trimmed(nodes, share)
                if stopped:
                    cut.add(at)
                if some:
                    kept.append((label, at, some))
            lines = drawn(kept, short)
            if size(lines, 1) <= CELL_LINES:
                break
    ai = {at for at, one in enumerate(read) if one["ai"]}
    done = {at for at, entry in enumerate(entries) if entry.get("as_is") or at in ai or _is_settled_entry(entry)}
    return {"head": head, "lines": lines, "cut": sorted(cut), "checks": sorted(cut - done), "source": sorted(cut | lost | ai), "ai": sorted(ai)}


def _is_settled_entry(entry: dict[str, Any]) -> bool:
    if not entry.get("report"):
        return is_settled(entry["body"])
    text, written = _report_parts(entry["body"])
    return written or is_settled(text)


def _report_head(entry: dict[str, Any]) -> str:
    """보고 본문에 하나뿐인 업무 제목 — 쓴 그대로."""
    return next(part["head"] for part in _parse(report_text(entry["body"]))[0]
                if part["head"] and not part.get("log") and not _exact_label(part["head"]) and not is_summary(part["head"]))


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
        main = [re.sub(r"^###\s+\d{4}-\d{2}-\d{2}\s+(.+)$", _LOG_MARK + r"\1", line) for line in zones.get("work", [])]
    return "\n".join([*main, "", *zones["etc"]]), written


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
            if not entries:
                continue
            cell = week_cell(entries, titles.get(pid, pid), team, teams.get(pid))
            by_ai += len(cell["ai"])
            checks += [{"project_id": pid, "project_title": titles.get(pid, pid), "entry_id": None if entries[i].get("report") else entries[i]["id"],
                        "report_id": entries[i]["id"] if entries[i].get("report") else None, "date": entries[i]["date"], "title": entries[i]["title"]}
                       for i in cell["checks"]]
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
        room = SOURCE_LINES
        for line in plain_source(entry["body"]).split("\n"):
            # 아주 긴 한 줄도 한 칸 한도에 맞게 끊는다
            for at, piece in enumerate([line[i:i + 1200] for i in range(0, len(line), 1200)] or [""]):
                need = line_count(piece, widths[4] - 2) or 1
                if need > room and chunks[-1]:
                    chunks.append([])
                    room = SOURCE_LINES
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
            sheet.row_dimensions[row].height = min(MAX_ROW_PT, max(18.0, max(line_count(text, widths[4] - 2), line_count(title, widths[1] - 2)) * LINE_PT + 4))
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
    from openpyxl.worksheet.properties import PageSetupProperties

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
    body_font = Font(name="맑은 고딕", size=WEEK_PT)
    head_font = Font(name="맑은 고딕", size=WEEK_PT, bold=True)
    red = InlineFont(rFont="맑은 고딕", sz=WEEK_PT, b=True, color="FFFF0000")
    gray = InlineFont(rFont="맑은 고딕", sz=WEEK_PT, color="FF7A828E")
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
                out.append(TextBlock(InlineFont(rFont="맑은 고딕", sz=WEEK_PT, b=strong or None, strike=struck or None), clean(piece)))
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
    widths = [18, 48, *([WEEK_WIDTH] * len(weeks)), 26, 42, 34]
    # 일지가 한 건도 없는 주는 칸은 두되 좁게(빠진 주가 보이면서 넘겨 보기 쉽게)
    used = {monday for found in by_project.values() for monday in found}
    for index, week in enumerate(weeks):
        if week["monday"] not in used:
            widths[2 + index] = 32
    for column, (text, width) in enumerate(zip(heads, widths), start=1):
        put(1, column, text)
        cell = sheet.cell(row=1, column=column)
        cell.font, cell.fill = head_font, PatternFill("solid", fgColor="FFE8ECF3")
        cell.alignment = Alignment(wrap_text=True, horizontal="center", vertical="center")
        sheet.column_dimensions[get_column_letter(column)].width = width
    sheet.row_dimensions[1].height = 45

    for number, project in enumerate(projects, start=2):
        pid = project["id"]
        tail = len(weeks) + 3
        teams = "\n".join(f"{team} / {', '.join(people)}" if people else team for team, people in partners.get(pid, {}).items())
        start, due = project["start_date"], project["due_date"]
        texts = {1: labels.get(project["type"]) or project["type"] or "", 2: project["title"], tail: ", ".join(owners.get(pid, [])), tail + 1: teams,
                 tail + 2: f"{start or '미정'} ~ {due or '미정'}" if start or due else ""}
        for column, text in texts.items():
            put(number, column, text)
        tallest = max(line_count(text, int(widths[column - 1] * WEEK_CHARS / WEEK_WIDTH)) for column, text in texts.items())
        for index, week in enumerate(weeks):
            found = by_project[pid].get(week["monday"])
            if not found:
                put(number, 3 + index, None)
                continue
            cell = week_cell(found, project["title"], team, list(partners.get(pid, {})))
            first = len(sources) + 1
            sources += [(first + at, project["title"], found[index_]) for at, index_ in enumerate(cell["source"])]
            where = f"'원문' 시트 {' · '.join(str(first + at) for at in range(len(cell['source'])))}번"
            parts = runs(f"○ {cell['head']}")
            text = f"○ {cell['head']}"
            if cell["ai"]:
                parts.append(TextBlock(gray, "  (AI 정리)"))
                text += "  (AI 정리)"
            if cell["lines"]:
                parts += runs("\n" + "\n".join(cell["lines"]))
                text += "\n" + "\n".join(cell["lines"])
            if cell["source"]:
                # 잘렸으면 붉게(사람이 마무리), 다 들어갔지만 큰 표 · AI 정리본이라 원문도 실은 것은 흐리게
                lead = f"{NEEDS_CHECK} — 이하 " if cell["checks"] else "이하 " if cell["cut"] else ""
                note = f"\n{' ' * INDENTS[0]}" + (f"{lead}{where}" if lead else f"({where})")
                parts.append(TextBlock(red if cell["cut"] else gray, note))
                text += note
            put(number, 3 + index, CellRichText(*parts))
            tallest = max(tallest, line_count(text))
        sheet.row_dimensions[number].height = min(MAX_ROW_PT, max(24.0, tallest * WEEK_LINE_PT + 4))

    sheet.freeze_panes = "C2"            # 구분 · 과제명 · 머리줄은 넘겨도 보인다
    sheet.page_setup.orientation, sheet.page_setup.paperSize = "landscape", 8   # A3
    sheet.print_title_rows, sheet.print_title_cols = "1:1", "A:B"
    if len(weeks) == 1:                  # 한 주만 받으면 인쇄했을 때 좌우가 다른 쪽으로 갈리지 않게
        sheet.sheet_properties.pageSetUpPr = PageSetupProperties(fitToPage=True)
        sheet.page_setup.fitToWidth, sheet.page_setup.fitToHeight = 1, 0
    if sources:
        _source_sheet(book, sources, put_font=(Font(name="맑은 고딕", size=9), Font(name="맑은 고딕", size=9, bold=True)), look=(top, border), clean=clean)
    out = io.BytesIO()
    book.save(out)
    return out.getvalue(), pick_label(year, weeks, len(weeks) == len(every))
