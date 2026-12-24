"""518 — 한 해 진행일지를 주차별 엑셀로."""
from __future__ import annotations

import io
from datetime import date

import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook

from app import clock
from app.config import get_settings
from app.services import weekly_excel as wx


def _book(client, year=2026):
    return _whole(client, year).active


def _whole(client, year=2026):
    got = client.get(f"/api/weekly-excel?year={year}")
    assert got.status_code == 200, got.text
    assert "xlsx" in got.headers["content-disposition"]
    return load_workbook(io.BytesIO(got.content), rich_text=True)


def _table(sheet):
    rows = [["" if v is None else str(v) for v in row] for row in sheet.iter_rows(values_only=True)]
    return rows[0], {row[1]: row for row in rows[1:]}


def _project(client, title, **more):
    made = client.post("/api/projects", json={"title": title, "status": "in_progress", "start_date": "2026-01-05", **more})
    assert made.status_code in (200, 201), made.text
    return made.json()["id"]


def _entry(client, pid, day, title, body):
    made = client.post(f"/api/projects/{pid}/entries", json={"date": day, "title": title, "body": body})
    assert made.status_code == 201, made.text


def test_weeks_belong_to_the_month_of_their_thursday():
    weeks = wx.weeks_of(2026)
    assert len(weeks) == 53 and weeks[0]["monday"] == date(2025, 12, 29) and (weeks[0]["month"], weeks[0]["nth"]) == (1, 1)
    assert weeks[-1]["sunday"] == date(2027, 1, 3) and (weeks[-1]["month"], weeks[-1]["nth"]) == (12, 5)
    assert wx.weeks_of(2027)[0]["monday"] == date(2027, 1, 4)
    assert wx.thursday(date(2027, 1, 1)).year == 2026                              # 1월 1일이어도 2026년 12월 5주차
    for before, after in zip(weeks, weeks[1:]):
        assert (after["monday"] - before["monday"]).days == 7
    assert wx.weeks_of(2026, until=date(2026, 1, 8))[-1]["monday"] == date(2026, 1, 5)


def _text(title, body, **more):
    groups, lost = wx.entry_groups(title, body, **more)
    return "\n".join(line for head, lines in groups for line in (f"○ {head}", *lines)), lost


def test_521_team_format():
    """사용자가 준 원본 · 완성본 한 쌍 그대로 — `##` → ○, 첫 단계 -, 둘째 단계 ①②③(항목마다 다시 1부터). 목록 속 "계획"은 남는다."""
    body = """## 2호기 측정 완료 (과제명)
  - 배경 : 원단위 1.82 → 1.75
    - AAA
    - BBB
  - 내용 : 원가절감
    - AAA
    - BBB
  - 계획 : 프로세스 수립
    - AAA
"""
    assert _text("일지 제목", body) == ("""○ 2호기 측정 완료 (과제명)
    - 배경 : 원단위 1.82 → 1.75
              ① AAA
              ② BBB
    - 내용 : 원가절감
              ① AAA
              ② BBB
    - 계획 : 프로세스 수립
              ① AAA""", False)
    # 들여쓰기 폭이 달라도(0 · 4칸, 탭) 같은 모양
    for other in (body.replace("    - ", "\t- ").replace("    - ", "- "), "\n".join(line[2:] if line.startswith("  ") else line for line in body.split("\n")),
                  body.replace("    - ", "        - ").replace("\n  - ", "\n    - ")):
        assert _text("일지 제목", other) == _text("일지 제목", body), other
    # 제목 여럿 · 셋째 단계 · 번호 목록
    text, _ = _text("t", "## 가\n- a\n  1. b\n  2. c\n     - d\n## 나\n- e\n  - f")
    assert text == "○ 가\n    - a\n              ① b\n              ② c\n                  · d\n○ 나\n    - e\n              ① f"
    assert [wx.circled(n) for n in (1, 20, 21, 35, 36, 50, 51)] == ["①", "⑳", "㉑", "㉟", "㊱", "㊿", "(51)"]


def test_521_other_shapes_become_the_same_format():
    body = ("## 내용\n\n- **원단위** 1.82 → 1.75\n- [ ] 재측정\n- [x] 회의\n\n## 진행\n\n[보고서](https://x.y/z) 갱신\n\n## 계획\n\n다음 주 측정\n\n"
            "## 이슈\n\n- 센서 고장\n- 부품 대기\n\n> 💬 **팀장 메모** (2026-01-06 · 팀장) 언제?\n> ↳ **답** (2026-01-07 · 김) 금요일\n\n**첨부**\n\n- [a.pdf](../assets/2026-01-06/a.pdf)\n")
    text, lost = _text("측정 결과", body)
    assert wx.bare(text) == ("○ 측정 결과\n    - 내용 :\n              ① 원단위 1.82 → 1.75\n              ② ☐ 재측정\n              ③ ☑ 회의\n    - 진행 : 보고서 갱신\n    - 계획 : 다음 주 측정\n    - 이슈 :\n              ① 센서 고장\n              ② 부품 대기") and not lost
    assert f"{wx.BOLD}원단위{wx.BOLD}" in text
    # 표 — 작으면 줄로, 크면 원문 시트로
    small = "앞\n\n| 호기 | 기준 | 12월 |\n| --- | --- | --- |\n| 1호기 | 1.82 | 1.80 |\n| 2호기 | 1.82 |  |"
    assert _text("t", small) == ("○ t\n    - 앞\n    - 1호기 : 기준 1.82, 12월 1.80\n    - 2호기 : 기준 1.82", False)
    big = "| a | b |\n| - | - |\n" + "| 1 | 2 |\n" * 9
    assert _text("t", big) == ("○ t\n    - (표 — '원문' 시트)", True)
    # 목록 글을 이어 쓴 줄은 한 줄로 · 빈 일지 · 제목 없는 서식
    assert _text("t", "- 가나\n  다라\n- 마")[0] == "○ t\n    - 가나 다라\n    - 마"
    assert _text("t", "## 내용\n\n## 진행\n\n## 계획\n") == ("○ t", False)
    # 머리글 앞의 글은 일지 제목 아래로, 더 깊은 머리글은 첫 단계로
    assert _text("t", "머리말\n## 가\n### 세부\n- a\n- b")[0] == "○ t\n    - 머리말\n○ 가\n    - 세부\n              ① a\n              ② b"
    mail = "## 요약\n\n- 핵심 한 줄\n\n## 확인 필요사항\n\n- 일정\n\n**메일** 2026-01-06 09:00 · 보낸 사람 김\n\n" + "긴 메일 본문입니다.\n" * 80
    assert _text("메일", mail) == ("○ 메일\n    - 핵심 한 줄", False)


def test_521_sections_become_the_team_labels():
    """`## 목적 · 내용 · 진행` 으로 나눠 쓴 일지 → `- 목적 : …` 줄. 안에서 이미 나눠 쓴 글은 그대로."""
    body = "## 목적\n\n원가절감\n\n## 내용\n\n- a\n  - a1\n- b\n\n## 진행\n\n- c\n- d"
    assert _text("t", body)[0] == "\n".join(["○ t", "    - 목적 : 원가절감", "    - 내용 :", " " * 14 + "① a", " " * 18 + "· a1", " " * 14 + "② b",
                                              "    - 진행 :", " " * 14 + "① c", " " * 14 + "② d"])
    assert _text("t", "## 내용\n\n- 배경 : x\n  - y\n- 계획 : z")[0] == "\n".join(["○ t", "    - 배경 : x", " " * 14 + "① y", "    - 계획 : z"])


def test_long_block_becomes_needs_check_and_others_stay():
    long = "가나다라마바사 " * 400
    entries = [{"date": "2026-01-06", "title": "두 덩어리", "body": f"## 긴 것\n- {long}\n## 짧은 것\n- 한 줄"}, {"date": "2026-01-07", "title": "짧은 글", "body": "한 줄"},
               {"date": "2026-01-09", "title": "빈 글", "body": ""}]
    got = wx.week_blocks(entries)
    assert [(b["head"], b["lines"], b["entry"]) for b in got] == [("긴 것(1월)", None, 0), ("짧은 것(1월)", ["    - 한 줄"], 0), ("짧은 글(1월)", ["    - 한 줄"], 1), ("빈 글(1월)", [], 2)]


def test_520_long_entry_with_a_summary_uses_it():
    long = "가나다라마바사 " * 400
    entry = {"date": "2026-01-06", "title": "긴 글", "body": f"## 내용\n\n{long}\n\n## 요약\n\n- 한 줄로"}
    assert [(b["head"], b["lines"]) for b in wx.week_blocks([entry])] == [("긴 글(1월)", ["    - 한 줄로"])]
    short = wx.week_blocks([{**entry, "body": "## 내용\n\n짧음\n\n## 요약\n\n- 한 줄로"}])
    assert short[0]["lines"] == ["    - 내용 : 짧음", "    - 요약 : 한 줄로"]                      # 다 들어가면 그대로


def test_file_has_the_asked_columns_and_rows(client):
    a = _project(client, "전극봉 원단위", owners=["김서연", "윤성민"], due_date="2026-12-31", type="smart",
                 partners=[{"team": "생산기술팀", "people": ["박도윤", "이수"]}, {"team": "품질팀", "people": []}])
    _project(client, "일지 없는 과제")
    formula = _project(client, "=1+1")
    _entry(client, a, "2026-01-06", "측정 결과", "## 내용\n\n- 원단위 1.75\n\n## 계획\n\n재측정")
    _entry(client, a, "2026-01-08", "제어 수정", "파라미터 조정")
    _entry(client, a, "2025-12-30", "해 넘긴 주", "2025년 날짜지만 1월 1주차")
    _entry(client, a, "2026-02-03", "아주 긴 일지", "가나다라마바사 " * 500)
    _entry(client, formula, "2026-01-06", "=HYPERLINK(1)", "=cmd()")
    sheet = _book(client)
    head, rows = _table(sheet)
    assert head[:4] == ["구분", "과제명", "주요이슈 (1월 1주차)\n12/29 ~ 1/4", "주요이슈 (1월 2주차)\n1/5 ~ 1/11"]
    assert head[-3:] == ["담당자", "유관부서/담당자", "일정"]
    assert head[-4].startswith("주요이슈 (10월 4주차)")                             # 시험의 오늘 2026-10-20 — 이번 주까지만
    assert set(rows) == {"전극봉 원단위", "=1+1"}                                   # 일지가 없는 과제는 넣지 않음
    row = rows["전극봉 원단위"]
    assert row[0] == client.get("/api/meta").json()["types"][[t["key"] for t in client.get("/api/meta").json()["types"]].index("smart")]["label"]
    assert row[2] == "○ 해 넘긴 주(w/생산기술팀, 품질팀, 12월)\n    - 2025년 날짜지만 1월 1주차"
    assert row[3] == "○ 측정 결과(w/생산기술팀, 품질팀, 1월)\n    - 내용 : 원단위 1.75\n    - 계획 : 재측정\n○ 제어 수정(w/생산기술팀, 품질팀, 1월)\n    - 파라미터 조정"
    assert row[-3:] == ["김서연, 윤성민", "생산기술팀 / 박도윤, 이수\n품질팀", "2026-01-05 ~ 2026-12-31"]
    # 긴 일지 — 제목은 남고 "확인필요"만 붉게
    column = next(i for i, text in enumerate(head) if "2월 1주차" in text)
    cell = next(r[column] for r in sheet.iter_rows(min_row=2) if r[1].value == "전극봉 원단위")
    assert str(cell.value) == "○ 아주 긴 일지(w/생산기술팀, 품질팀, 2월)  확인필요 ('원문' 시트 1번)"
    assert [part.text for part in cell.value if part.font.color and part.font.color.rgb == "FFFF0000"] == ["  확인필요"]
    # 원문 시트 — 글 전체가 줄 높이 한도에 맞게 나뉘어 빠짐없이
    source = _whole(client)["원문"]
    rows_ = list(source.iter_rows(min_row=2, values_only=True))
    assert rows_[0][:4] == (1, "전극봉 원단위", "2026-02-03", "아주 긴 일지") and all(r[0] == 1 for r in rows_)
    assert "".join(r[4] for r in rows_).replace(" ", "") == "가나다라마바사" * 500
    # 수식처럼 보이는 글은 글자로
    assert all(c.data_type != "f" for r in sheet.iter_rows() for c in r)
    assert sheet.freeze_panes == "C2" and all((d.height or 0) <= 409 for d in sheet.row_dimensions.values())
    # 상태 변경처럼 도구가 남긴 줄은 넣지 않음
    client.patch(f"/api/projects/{a}", json={"status": "on_hold", "hold_reason": "대기"})
    assert not any("(상태)" in text for r in _table(_book(client))[1].values() for text in r)


def test_years_and_empty_year(client):
    pid = _project(client, "과제")
    assert client.get("/api/weekly-excel/years").json() == {"years": []}
    _entry(client, pid, "2025-06-10", "지난해", "글")
    _entry(client, pid, "2025-12-31", "2026년 1주차", "글")
    assert client.get("/api/weekly-excel/years").json() == {"years": [2026, 2025]}
    head, _ = _table(_book(client, 2025))
    assert len(head) == 5 + 52                                                       # 지난해는 끝까지
    missing = client.get("/api/weekly-excel?year=2019")
    assert missing.status_code == 404 and "없습니다" in missing.json()["detail"]


@pytest.mark.parametrize("bad", ["\x0b세로 탭", "\x00널"])
def test_control_characters_do_not_break_the_file(client, bad):
    from app.db import connect

    pid = _project(client, "과제")
    _entry(client, pid, "2026-01-06", "제목", "글")
    conn = connect()
    conn.execute("UPDATE entry SET body = ?", (bad,))
    conn.commit()
    conn.close()
    assert bad[1:].strip() in _table(_book(client))[1]["과제"][3]


def test_members_and_viewers_cannot_download(tmp_path, monkeypatch):
    monkeypatch.setenv("MD_MGMT_VAULT", str(tmp_path / "vault"))
    monkeypatch.setenv("MD_MGMT_SHARE", "1")
    get_settings.cache_clear()
    from app import share, who
    from app.main import app

    monkeypatch.setattr(share, "_today", {"date": None, "ips": set(), "requests": 0})
    monkeypatch.setattr(share, "_seen", {})
    who.forget()
    with TestClient(app, client=("127.0.0.1", 51501)) as owner, TestClient(app, client=("10.0.0.7", 51502)) as leader, \
            TestClient(app, client=("10.0.0.5", 51503)) as member, TestClient(app, client=("10.0.0.99", 51504)) as viewer:
        owner.put("/api/people", json={"people": [{"name": "팀장님", "leader": True, "ips": ["10.0.0.7"]}, {"name": "가팀원", "ips": ["10.0.0.5"]}]})
        _entry(owner, _project(owner, "과제"), clock.today().isoformat(), "제목", "글")
        year = wx.thursday(clock.today()).year
        for path in (f"/api/weekly-excel?year={year}", "/api/weekly-excel/years", f"/api/weekly-excel/weeks?year={year}"):
            assert owner.get(path).status_code == 200 and leader.get(path).status_code == 200
            assert member.get(path).status_code == 403 and viewer.get(path).status_code == 403
    who.forget()
    get_settings.cache_clear()


def test_520_only_the_picked_weeks(client):
    from urllib.parse import unquote

    a, b = _project(client, "가"), _project(client, "나")
    _entry(client, a, "2026-09-28", "9월 말", "글")          # 월요일 9/28 — 목요일이 10/1 이라 10월 1주차
    _entry(client, a, "2026-10-06", "10월 2주", "글")
    _entry(client, b, "2026-10-13", "10월 3주", "가나다라마바사 " * 500)
    weeks = client.get("/api/weekly-excel/weeks?year=2026").json()["weeks"]
    assert len(weeks) == 43 and weeks[-1]["monday"] == "2026-10-19"                    # 이번 주(시험의 오늘 2026-10-20)까지
    by = {week["monday"]: week for week in weeks}
    assert (by["2026-09-28"]["month"], by["2026-09-28"]["nth"], by["2026-09-28"]["entries"]) == (10, 1, 1)
    assert [(c["project_id"], c["title"]) for c in by["2026-10-12"]["checks"]] == [(b, "10월 3주")] and by["2026-10-05"]["checks"] == []

    def get(picked):
        got = client.get(f"/api/weekly-excel?year=2026&weeks={picked}")
        assert got.status_code == 200, got.text
        name = unquote(got.headers["content-disposition"].split("UTF-8''")[1])
        return name, *_table(load_workbook(io.BytesIO(got.content), rich_text=True).active)

    name, head, rows = get("2026-10-05")
    assert head == ["구분", "과제명", "주요이슈 (10월 2주차)\n10/5 ~ 10/11", "담당자", "유관부서/담당자", "일정"]
    assert set(rows) == {"가"} and "2026년 10월 2주차 (" in name                          # 그 주에 일지가 없는 과제는 빠짐
    # 띄엄띄엄 여러 주 — 고른 차례와 상관없이 날짜순, 사이의 주는 들어가지 않음
    name, head, rows = get("2026-10-12,2026-09-28")
    assert [text.split("\n")[0] for text in head[2:4]] == ["주요이슈 (10월 1주차)", "주요이슈 (10월 3주차)"] and len(head) == 7
    assert set(rows) == {"가", "나"} and "10월 1주차 외 1주" in name
    assert "10월 2주" not in "".join("".join(row) for row in rows.values())
    assert client.get("/api/weekly-excel?year=2026&weeks=2026-10-19").status_code == 404   # 일지 없는 주만
    for bad in ("2026-10-06", "엉터리", "", "2025-06-02", "2026-10-05,2026-10-06"):
        assert client.get(f"/api/weekly-excel?year=2026&weeks={bad}").status_code == 400, bad


def test_521_bold_strike_and_big_table_in_the_file(client):
    pid = _project(client, "과제")
    _entry(client, pid, "2026-01-06", "표 일지", "- **중요** ~~취소~~ 글\n\n| a | b |\n| - | - |\n" + "| 1 | 2 |\n" * 12)
    book = _whole(client)
    value = book.active.cell(row=2, column=4).value
    assert str(value) == "○ 표 일지(1월)\n    - 중요 취소 글\n    - (표 — '원문' 시트) ('원문' 시트 1번)"
    assert [p.text for p in value if p.font.b] == ["중요"] and [p.text for p in value if p.font.strike] == ["취소"]
    assert book["원문"].cell(row=2, column=5).value.count("| 1 | 2 |") == 12
    assert "원문" not in _whole_after_simple(client, pid).sheetnames


def _whole_after_simple(client, pid):
    for entry in client.get(f"/api/projects/{pid}/entries").json():
        client.delete(f"/api/entries/{entry['id']}")
    _entry(client, pid, "2026-01-06", "짧은 일지", "글")
    return _whole(client)


def _report(client, pid, day, body, title=None, freeze=True):
    rid = client.post(f"/api/projects/{pid}/reports/draft", json={"report_date": day}).json()["id"]
    if body is not None:
        assert client.patch(f"/api/reports/{rid}", json={"body": body, **({"title": title} if title else {})}).status_code == 200
    if freeze:
        got = client.post(f"/api/reports/{rid}/freeze")
        assert got.status_code == 200, got.text
    return rid


def test_522_a_confirmed_report_replaces_the_weeks_entries(client):
    a, b = _project(client, "가"), _project(client, "나")
    for pid in (a, b):
        _entry(client, pid, "2026-10-05", "일지 하나", "글1")
        _entry(client, pid, "2026-10-07", "일지 둘", "글2")
    _entry(client, a, "2026-10-13", "다음 주 일지", "글3")
    team = "## 2호기 측정 완료\n  - 배경 : 원가\n    - AAA\n  - 계획 : 확대\n\n## 계획\n\n- 3호기"
    _report(client, a, "2026-10-08", team, title="주간 보고")
    _report(client, b, "2026-10-08", "## 보고 요약\n\n- 초안", freeze=False)          # 확정 전 — 일지를 그대로 씀
    head, rows = _table(_book(client))
    at = next(i for i, text in enumerate(head) if text.startswith("주요이슈 (10월 2주차)"))
    assert rows["가"][at] == "\n".join(["○ 2호기 측정 완료(10월)", "    - 배경 : 원가", " " * 14 + "① AAA", "    - 계획 : 확대", "    - 계획 : 3호기"])
    assert rows["나"][at] == "○ 일지 하나(10월)\n    - 글1\n○ 일지 둘(10월)\n    - 글2"
    assert "글3" in rows["가"][at + 1]                                                   # 보고가 없는 주는 일지
    week = {w["monday"]: w for w in client.get("/api/weekly-excel/weeks?year=2026").json()["weeks"]}["2026-10-05"]
    assert (week["entries"], week["reports"], week["checks"]) == (4, 1, [])
    # 같은 주에 확정한 보고가 또 있으면 나중 것 하나만 · 너무 길면 확인필요 + 원문 시트
    long = _report(client, a, "2026-10-09", "## 긴 보고\n- " + "가나다라마바사 " * 400, title="두 번째")
    book = _whole(client)
    text = _table(book.active)[1]["가"][at]
    assert text == "○ 긴 보고(10월)  확인필요 ('원문' 시트 1번)" and book["원문"].cell(row=2, column=4).value == "두 번째 (보고)"
    week = {w["monday"]: w for w in client.get("/api/weekly-excel/weeks?year=2026").json()["weeks"]}["2026-10-05"]
    assert (week["entries"], week["reports"], [(c["report_id"], c["entry_id"]) for c in week["checks"]]) == (4, 1, [(long, None)])


def test_522_report_template_parts():
    def text(body, title="2026-12-01 보고"):
        groups, _ = wx._groups_of({"report": True, "title": title, "project_title": "과제명", "body": body})
        return "\n".join(line for head, lines in groups for line in (f"○ {head}", *lines))

    work = "## 진행 내용\n\n### 2026-11-12 측정\n\n## 내용\n\n- a\n- b\n\n### 2026-11-20 협의\n\n글\n\n"
    tail = "## 특이사항 및 이슈\n\n## 다음 계획\n\n- 확대\n"
    asked = "## 지난 보고 지시사항\n\n- **2026-11-01** — 언제?\n\n"
    # 요약을 고쳐 썼으면 요약 + 다음 계획, 진행 내용(일지 모음)은 뺌
    assert text(asked + "## 보고 요약\n\n- 내용 : 목표 달성\n  - 1.75\n\n" + work + tail) == "\n".join(
        ["○ 과제명", "    - 내용 : 목표 달성", " " * 14 + "① 1.75", "    - 계획 : 확대"])
    # 요약이 자동 목록 그대로면 진행 내용으로
    assert text("## 보고 요약\n\n- 2026-11-12 측정\n- 2026-11-20 협의\n\n" + work + tail) == "\n".join(
        ["○ 측정", "    - 내용 :", " " * 14 + "① a", " " * 14 + "② b", "○ 협의", "    - 글", "    - 계획 : 확대"])
    # 요약 칸에 완성본 모양(○ · - · ①)으로 바로 쓴 글
    own = "## 보고 요약\n\n○ 2호기\n    - 배경 : x\n              ① AAA\n              ② BBB\n    - 계획 : y\n○ 3호기\n    - 내용 : z\n\n"
    assert text(own + "## 특이사항 및 이슈\n\n## 다음 계획\n") == own.split("\n\n", 1)[1].strip()
    assert text("그냥 글", title="12월 보고") == "○ 12월 보고\n    - 그냥 글"


def test_521_team_name_leads_every_block(client):
    assert client.put("/api/settings", json={"project_code": "선강DX개발팀"}).status_code == 200      # 설정 › 과제 번호 체계
    pid = _project(client, "과제")
    _entry(client, pid, "2026-01-06", "일지", "## [선강DX개발팀] 업무보고 준비(w/생산기술팀, 12월)\n- 내용 : a\n## 측정\n- 내용 : b\n## [품질팀] 협의\n- c\n## [긴급] 고장\n- d")
    text = _table(_book(client))[1]["과제"][3]
    assert [line for line in text.split("\n") if line.startswith("○")] == [
        "○ [선강DX개발팀] 업무보고 준비(w/생산기술팀, 12월)", "○ [선강DX개발팀] 측정(1월)", "○ [품질팀] 협의(1월)", "○ [선강DX개발팀] [긴급] 고장(1월)"]


def test_521_plan_is_always_there_in_a_line_or_two(client):
    assert _text("t", "## 내용\n\na\n\n## 계획\n\n- 첫째\n  - 자세히\n- 둘째\n- 셋째\n- 넷째")[0] == "○ t\n    - 내용 : a\n    - 계획 : 첫째, 둘째 외 2건"
    line = _text("t", "## 계획\n\n" + "가나다라 " * 100)[0].split("\n")[1]
    assert line.endswith("…") and wx.line_count(line) == 2
    # 요약으로 바꾼 일지 · 확인필요 일지에도 계획은 남는다
    long = "가나다라마바사 " * 400
    entry = {"date": "2026-01-06", "title": "긴 글", "body": f"## 내용\n\n{long}\n\n## 계획\n\n재측정"}
    [block] = wx.week_blocks([entry])
    assert block["lines"] is None and block["plan"] == "    - 계획 : 재측정"
    [block] = wx.week_blocks([{**entry, "body": entry["body"] + "\n\n## 요약\n\n- 짧게"}])
    assert block["lines"] == ["    - 짧게", "    - 계획 : 재측정"]


def test_521_partners_and_month_follow_the_title():
    assert wx.with_tail("업무보고 준비", "2026-12-15", ["생산기술팀", "품질팀"]) == "업무보고 준비(w/생산기술팀, 품질팀, 12월)"
    assert wx.with_tail("업무보고 준비", "2026-01-06", []) == "업무보고 준비(1월)"
    for done in ("준비(w/품질팀, 11월)", "준비 (11월)", "준비(w/품질팀)", "준비(11월 완료)"):
        assert wx.with_tail(done, "2026-12-15", ["생산기술팀"]) == done
    assert wx.with_tail("측정(과제명)", "2026-12-15", []) == "측정(과제명)(12월)"


def test_523_nothing_about_attachments_gets_in(client):
    noise = ("- [a.pdf](../assets/2026-01-06/a.pdf)\n[a (1) b.pdf](<../assets/2026-01-06/a (1) b.pdf>)\n- 📎 [c.pptx](../assets/c.pptx) (1.2 MB)\n![그림](../assets/x.png)\n"
             "![밖](https://x.y/z.png)\n**첨부** 2건\n**첨부** : 가.pdf, 나.xlsx\n첨부파일: 회의록.docx\n붙임 : 계획서.hwp\n- 결과 보고.xlsx (3.4 MB)\n**첨부**\n")
    body = f"## 내용\n\n- 측정 [결과.xlsx](../../assets/1/결과.xlsx) 참고\n- 첨부와 같이 진행\n{noise}\n## 첨부파일\n\n- 도면 설명\n\n## 진행\n\n[보고서](https://x.y/z) 갱신"
    assert _text("t", body) == ("\n".join(["○ t", "    - 내용 :", " " * 14 + "① 측정 참고", " " * 14 + "② 첨부와 같이 진행", "    - 진행 : 보고서 갱신"]), False)
    assert _text("t", noise) == ("○ t", False)
    pid = _project(client, "과제")
    _entry(client, pid, "2026-01-06", "긴 일지", body + "\n\n" + "가나다라마바사 " * 400)
    book = _whole(client)
    everything = " ".join(str(c.value) for sheet in book for row in sheet.iter_rows() for c in row if c.value)
    assert "확인필요" in everything and not [w for w in ("assets/", ".pdf", ".xlsx", ".pptx", ".docx", ".hwp", ".png", "그림", "도면") if w in everything]


def test_an_entry_with_a_summary_is_never_needs_check():
    """529 — 요약이 있으면 정리된 것. 제목 꼴이 조금 달라도, 뒤에 원문이 제목 없이 이어져도, 그 주가 붐벼도."""
    from app.services import weekly_excel as wx

    long = "\n".join(f"- 긴 줄 {i} 가나다라마바사아자차카타파하" for i in range(60))
    two = "- 핵심 하나\n- 핵심 둘"
    shapes = [f"{head}\n\n{two}\n\n## 내용\n\n{long}" for head in (
        "## 요약", "# 요약", "### 요약", "## 메일 요약", "## AI 요약", "## 사내 LLM 요약", "## 핵심 요약", "## 1. 요약", "## [요약]", "## 요약 (3줄)",
        "## **요약**", "**요약**", "**요약:**", "[요약]", "요약:", "■ 요약", "> **요약**")]
    shapes += [f"## 내용\n\n{long}\n\n## 요약\n\n{two}", f"## 요약\n\n{two}\n\n---\n\n{long}",
               f"## 요약\n\n{two}\n\n**메일** 2026-10-07 10:00 · 보낸 사람 홍길동\n\n{long}", f"**요약**\n{two}\n\n**상세**\n{long}"]
    for body in shapes:
        [block] = wx.week_blocks([{"title": "t", "body": body, "date": "2026-10-07"}])
        assert block["lines"] == ["    - 핵심 하나", "    - 핵심 둘"] and not block["cut"], body[:40]
    nested = f"## 요약\n\n### 목적\n\n- 원가\n\n### 진행\n\n- 하나\n- 둘\n\n## 내용\n\n{long}"
    [block] = wx.week_blocks([{"title": "t", "body": nested, "date": "2026-10-07"}])
    assert block["lines"] == ["    - 목적 : 원가", "    - 진행 :", "              ① 하나", "              ② 둘"]
    [block] = wx.week_blocks([{"title": "t", "body": f"- 요약 : 핵심\n  - 덧붙임\n\n## 내용\n\n{long}", "date": "2026-10-07"}])
    assert block["lines"] == ["    - 핵심", "              ① 덧붙임"]
    # 요약이 길거나 한 주에 여럿이어도 들어가는 데까지
    much = "## 요약\n\n" + "\n".join(f"- 줄 {i}" for i in range(12)) + f"\n\n## 내용\n\n{long}"
    blocks = wx.week_blocks([{"title": "t", "body": much, "date": "2026-10-07"}] * 4)
    assert all(b["lines"] is not None for b in blocks) and sum(b["cut"] for b in blocks) >= 1
    assert sum(wx.line_count("\n".join([b["head"], *b["lines"]])) for b in blocks) <= wx.CELL_LINES
    # 요약이 없으면 그대로 확인필요 — 글 속의 "요약" 이라는 말에 속지 않는다
    for body in (f"## 내용\n\n{long}", f"## 내용\n\n- 결과를 요약하여 보고 예정\n{long}", f"## 요약\n\n## 내용\n\n{long}", f"## 요약 보고서 작성\n\n{long}"):
        assert wx.week_blocks([{"title": "t", "body": body, "date": "2026-10-07"}])[0]["lines"] is None, body[:30]


def test_an_entry_already_in_report_form_is_never_needs_check():
    """530 — `○ [팀명] 업무명` 양식으로 쓴 것은 그대로 엑셀에. 뒤에 붙은 원문 · 메일은 빼고, 길면 들어가는 데까지."""
    from app.services import weekly_excel as wx

    long = "\n".join(f"- 긴 줄 {i} 가나다라마바사아자차카타파하" for i in range(60))
    lines = "    - 목적 : 원가절감\n    - 내용 : 측정 완료\n              ① 1.82 → 1.75\n    - 계획 : 재측정"
    want = ["    - 목적 : 원가절감", "    - 내용 : 측정 완료", "              ① 1.82 → 1.75", "    - 계획 : 재측정"]
    def blocks(body, **more):
        return wx.week_blocks([{"title": "t", "body": body, "date": "2026-10-07", **more}], "선강DX개발팀", ["제강부"])
    for mark in ("○ ", "○", "◯ ", "ㅇ ", "O ", "  ○ ", "- ○ ", "**○ ", "① ", "## ", "## ○ "):
        body = f"{mark}[선강DX개발팀] 2호기 측정(w/제강부, 10월){'**' if mark.startswith('**') else ''}\n{lines}"
        for tail in ("", f"\n\n---\n\n{long}", f"\n\n## 원문\n\n{long}", f"\n\n**메일** 2026-10-07 10:00 · 보낸 사람 홍길동\n\n{long}"):
            [block] = blocks(body + tail)
            assert (block["head"], block["lines"], block["cut"]) == ("[선강DX개발팀] 2호기 측정(w/제강부, 10월)", want, False), (mark, tail[:12])
            assert wx.is_settled(body + tail)
    # 업무가 여럿이면 모두, 양식 자체가 길면 들어가는 데까지(계획은 꼭)
    many = "\n\n".join(f"○ [선강DX개발팀] 업무 {n}(10월)\n{lines}" for n in (1, 2))
    assert [b["head"] for b in blocks(f"{many}\n\n## 상세\n\n{long}")] == ["[선강DX개발팀] 업무 1(10월)", "[선강DX개발팀] 업무 2(10월)"]
    [block] = blocks(f"○ [선강DX개발팀] 긴 업무(10월)\n{long}\n- 계획 : 재측정")
    assert block["cut"] and len(block["lines"]) > 5 and block["lines"][-1] == "    - 계획 : 재측정"
    # 양식이 아닌 것 — 팀 이름이 글 속에 나오거나, 할 일 칸 · 링크 · ○ 만 있는 제목
    for body in (f"## 내용\n\n- [제강부] 협의\n{long}", f"- [ ] 할 일\n{long}", f"- [x] 한 일\n{long}", f"○ 2호기 측정\n{long}", f"○ [자료](https://a.b)\n{long}"):
        assert not wx.is_settled(body) and any(b["lines"] is None for b in blocks(body)), body[:20]
    # 목록 안의 ① [부서] · ○ [부서] 는 내용이지 업무의 머리가 아니다
    for inner in ("  ① [제강부] 자료 요청", "              ① [제강부] 자료 요청", "    ○ [제강부] 자료 요청"):
        assert not wx.is_settled(f"- 협조 사항\n{inner}\n- 끝")
    # 확정한 보고도 같다
    assert all(b["lines"] is not None for b in blocks(f"## 진행 내용\n\n○ [선강DX개발팀] 보고(10월)\n{lines}\n{long}", report=True, project_title="과제"))
