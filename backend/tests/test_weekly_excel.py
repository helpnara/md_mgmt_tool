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


A, B = " " * 14, " " * 18


def _cell(*entries, project="과제명", team="", partners=None):
    return wx.week_cell([{"date": "2026-01-06", "title": "제목", **e} for e in entries], project, team, partners)


def _text(title, body, **more):
    """칸 글에서 ○ 줄을 뺀 것."""
    return "\n".join(_cell({"title": title, "body": body}, **more)["lines"])


def _join(*lines):
    return "\n".join(lines)


def test_536_one_cell_is_one_work():
    """한 과제의 한 주는 ○ 하나 — 일지가 여럿이어도, 소제목이 여럿이어도, ○ 를 여럿 적었어도."""
    cell = _cell({"title": "측정", "body": "## 내용\n- a\n- b\n## 계획\n- 재측정"}, {"title": "제어 수정", "body": "파라미터 조정"},
                 {"title": "빈 일지", "body": ""}, {"title": "협의", "body": "## 내용\n완료\n## 이슈\n- 센서 고장\n- 부품 대기\n## 계획\n- 확대"}, team="00팀", partners=["제강부"])
    assert cell["head"] == "[00팀] 과제명(w/제강부, 1월)" and not cell["cut"] and not cell["source"]
    assert cell["lines"] == ["    - 내용 :", A + "① 측정", B + "· a", B + "· b", A + "② 제어 수정 : 파라미터 조정", A + "③ 빈 일지", A + "④ 협의 : 완료",
                             "    - 진행 : 이슈", A + "① 센서 고장", A + "② 부품 대기", "    - 계획 : 확대, 재측정"]
    # 사용자가 준 예 — 소제목마다 ○ 가 되던 것
    assert _text("t", "### 진행 기록\n- 협의함\n- 확인함\n### 데이터 개요\n- 기준 : 00\n- 건수 : 00") == _join(
        "    - 내용 : 데이터 개요", A + "① 기준 : 00", A + "② 건수 : 00", "    - 진행 : t", A + "① 협의함", A + "② 확인함")
    assert _text("t", "○ 현황\n- a\n○ 문제\n- b\n○ 일정\n- c") == _join("    - 배경 :", A + "① a", A + "② 문제 : b", "    - 계획 : c")


@pytest.mark.parametrize("head,label", [
    ("배경", "배경"), ("1. 현황", "배경"), ("추진 배경", "배경"), ("[개요]", "배경"), ("목표", "목적"), ("주요 내용", "내용"), ("회의 내용", "내용"), ("진행 기록", "진행"),
    ("진행 상황", "진행"), ("(1) 경과", "진행"), ("향후 계획", "계획"), ("Ⅲ. 추진 일정", "계획"), ("후속 조치", "계획"), ("다음 주 계획", "계획"), ("④ 할 일", "계획")])
def test_536_similar_words_gather_into_the_five(head, label):
    for shape in (f"## {head}", f"**{head}**", f"### {head} :"):
        assert _text("과제명", f"{shape}\n- 글") == f"    - {label} : 글", shape


def test_536_named_topics_keep_their_name_and_the_order_is_fixed():
    body = "## 향후 계획\n- z\n## 측정 결과\n- 1.75\n- 1.80\n## 요청 사항\n- 부품\n## 목적\n- 원가\n## 문제점\n- 누유\n- 소음"
    assert _text("과제명", body) == _join("    - 배경 : 문제점", A + "① 누유", A + "② 소음", "    - 목적 : 원가", "    - 내용 : 요청 사항", A + "① 부품",
                                       "    - 진행 : 측정 결과", A + "① 1.75", A + "② 1.80", "    - 계획 : z")
    # 첫 단계에 `이름 :` 으로 나눠 쓴 글 · 들여 쓰지 않고 이어 적은 글
    assert _text("t", "- 현황 : x\n- 향후 계획 : y\n- 목적 :\n- a\n- b") == _join("    - 배경 : x", "    - 목적 :", A + "① a", A + "② b", "    - 계획 : y")
    # 내용 안의 `결과 : …` 는 내용이다
    assert _text("과제명", "## 내용\n- 결과 : 1.75\n- 협의") == _join("    - 내용 :", A + "① 결과 : 1.75", A + "② 협의")


def test_521_team_format():
    """사용자가 준 원본 · 완성본 한 쌍 — 첫 단계 -, 둘째 단계 ①②③(항목마다 다시 1부터). 들여쓰기 폭이 달라도 같다."""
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
    want = _join("    - 배경 : 원단위 1.82 → 1.75", A + "① AAA", A + "② BBB", "    - 내용 : 원가절감", A + "① AAA", A + "② BBB", "    - 계획 : 프로세스 수립", A + "① AAA")
    for other in (body, body.replace("    - ", "\t- "), "\n".join(line[2:] if line.startswith("  ") else line for line in body.split("\n")),
                  body.replace("    - ", "        - ").replace("\n  - ", "\n    - ")):
        assert _text("일지 제목", other) == want, other
    assert _text("과제명", "## 가\n- a\n  1. b\n  2. c\n     - d\n## 나\n- e\n  - f") == _join(
        "    - 내용 :", A + "① 가", B + "· a", B + "· b", B + "· c", B + "· d", A + "② 나", B + "· e", B + "· f")
    assert [wx.circled(n) for n in (1, 20, 21, 35, 36, 50, 51)] == ["①", "⑳", "㉑", "㉟", "㊱", "㊿", "(51)"]


def test_521_other_shapes_become_the_same_format():
    body = ("## 내용\n\n- **원단위** 1.82 → 1.75\n- [ ] 재측정\n- [x] 회의\n\n## 진행\n\n[보고서](https://x.y/z) 갱신\n\n## 계획\n\n다음 주 측정\n\n"
            "> 💬 **팀장 메모** (2026-01-06 · 팀장) 언제?\n> ↳ **답** (2026-01-07 · 김) 금요일\n\n**첨부**\n\n- [a.pdf](../assets/2026-01-06/a.pdf)\n")
    text = _text("측정", body)
    assert wx.bare(text) == _join("    - 내용 : 측정", A + "① 원단위 1.82 → 1.75", A + "② ☐ 재측정", A + "③ ☑ 회의", "    - 진행 : 보고서 갱신", "    - 계획 : 다음 주 측정")
    assert f"{wx.BOLD}원단위{wx.BOLD}" in text
    small = "앞\n\n| 호기 | 기준 | 12월 |\n| --- | --- | --- |\n| 1호기 | 1.82 | 1.80 |\n| 2호기 | 1.82 |  |"
    assert _text("과제명", small) == _join("    - 내용 :", A + "① 앞", A + "② 1호기 : 기준 1.82, 12월 1.80", A + "③ 2호기 : 기준 1.82")
    big = _cell({"title": "과제명", "body": "| a | b |\n| - | - |\n" + "| 1 | 2 |\n" * 9})
    assert big["lines"] == ["    - 내용 : (표 — '원문' 시트)"] and big["source"] == [0] and not big["cut"]
    assert _text("과제명", "- 가나\n  다라\n- 마") == _join("    - 내용 :", A + "① 가나 다라", A + "② 마")
    assert _text("t", "## 내용\n\n## 진행\n\n## 계획\n") == "    - 내용 : t"
    mail = "## 요약\n\n- 핵심 한 줄\n\n## 확인 필요사항\n\n- 일정\n\n**메일** 2026-01-06 09:00 · 보낸 사람 김\n\n" + "긴 메일 본문입니다.\n" * 80
    assert _text("메일", mail) == "    - 내용 : 핵심 한 줄"


def test_536_fills_twenty_lines_then_points_to_the_source():
    """한 칸 20줄 · 한 줄 한글 66자. 짧은 것은 다 들어가고, 긴 것은 들어가는 데까지, 계획은 꼭."""
    assert (wx.CELL_LINES, wx.line_count("가" * 66), wx.line_count("가" * 67)) == (20, 1, 2)
    long = {"title": "긴 글", "body": "## 내용\n\n" + "가나다라마바사 " * 400 + "\n\n## 이슈\n- 하나\n\n## 계획\n\n재측정"}
    cell = _cell(long, {"title": "짧은 글", "body": "한 줄"})
    assert (cell["cut"], cell["checks"], cell["source"]) == ([0], [0], [0])
    assert cell["lines"][1].startswith(A + "① 긴 글 : 가나다라마바사 ") and cell["lines"][1].endswith("…") and cell["lines"][2] == A + "② 짧은 글 : 한 줄"
    assert cell["lines"][-1] == "    - 계획 : 재측정"
    many = _cell({"title": "t", "body": "## 내용\n" + "\n".join(f"- 줄 {i}" for i in range(40)) + "\n## 진행\n" + "\n".join(f"- 진행 {i}" for i in range(40)) + "\n## 계획\n- 끝"})
    crowd = _cell(*[{"title": f"일지 {i}", "body": f"## 내용\n글 {i}"} for i in range(25)])
    for one in (cell, many, crowd):
        used = wx.line_count("○ " + one["head"]) + wx.line_count("\n".join(one["lines"])) + 1      # 마지막 한 줄은 확인필요 안내
        assert 19 <= used <= 20
    assert sum("진행 " in line for line in many["lines"]) >= 7 and sum("줄 " in line for line in many["lines"]) >= 7      # 한쪽만 채우지 않는다
    assert crowd["cut"] == list(range(17, 25))
    assert not _cell({"title": "과제명", "body": "\n".join(f"- 줄 {i}" for i in range(18))})["cut"]      # 딱 20줄


def test_536_mail_greetings_and_signatures_are_left_out():
    mail = ("발신 : 가\n수신 : 나\n안녕하세요.\n홍길동입니다.\n\n일정을 12/20 로 변경 요청드립니다.\n측정 완료입니다.\n협조해 주셔서 감사합니다만 일정은 유지합니다.\n\n"
            "이상입니다.\n감사합니다.\n홍길동 드림\nTel : 02-000-0000\nhong@example.com")
    want = _join("    - 내용 : t", A + "① 일정을 12/20 로 변경 요청드립니다.", A + "② 측정 완료입니다.", A + "③ 협조해 주셔서 감사합니다만 일정은 유지합니다.")
    assert _text("t", mail) == want
    assert _text("t", "\n".join(f"- {line}" for line in mail.split("\n") if line)) == want                     # 목록으로 옮겨 적어도
    for polite in ("안녕하세요", "안녕하십니까, 김서연 책임님", "홍길동 팀장님 안녕하세요.", "안녕하세요. 선강DX개발팀 홍길동입니다.", "안녕하세요. 000입니다.", "수고 많으십니다.", "많은 협조 부탁드립니다.",
                   "항상 협조해 주셔서 감사합니다.", "좋은 하루 되세요!", "이상입니다.", "제강부 홍길동 책임 드림", "HP: 010-0000-0000", "안녕하세요\n제강부 김서연 선임입니다"):
        assert _text("t", f"{polite}\n\n일정 변경") == _join("    - 내용 : t", A + "① 일정 변경"), polite
    for work in ("측정 완료입니다.", "다음 주 예정입니다.", "2호기 정상입니다.", "검토 부탁드립니다.", "감사 일정을 확정함", "이상 여부 확인", "데이터 수신 : 정상", "수신 : 정상", "메일 발송 완료", "연락처 정리"):
        assert _text("과제명", f"안녕하세요.\n{work}") == f"    - 내용 : {work}", work
    # "원문" 시트에는 쓴 그대로
    assert "안녕하세요." in wx.plain_source(mail)


def test_521_sections_become_the_team_labels():
    body = "## 목적\n\n원가절감\n\n## 내용\n\n- a\n  - a1\n- b\n\n## 진행\n\n- c\n- d"
    assert _text("과제명", body) == _join("    - 목적 : 원가절감", "    - 내용 :", A + "① a", B + "· a1", A + "② b", "    - 진행 :", A + "① c", A + "② d")
    assert _text("t", "## 내용\n\n- 배경 : x\n  - y\n- 계획 : z") == _join("    - 배경 : x", A + "① y", "    - 계획 : z")


def test_520_an_entry_with_a_summary_uses_it():
    for text in ("가나다라마바사 " * 400, "짧음"):
        cell = _cell({"title": "글", "body": f"## 내용\n\n{text}\n\n## 요약\n\n- 한 줄로"})
        assert cell["lines"] == ["    - 내용 : 한 줄로"] and not cell["cut"]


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
    assert row[2] == _join("○ 전극봉 원단위(w/생산기술팀, 품질팀, 12월)", "    - 내용 : 해 넘긴 주", A + "① 2025년 날짜지만 1월 1주차")
    assert row[3] == _join("○ 전극봉 원단위(w/생산기술팀, 품질팀, 1월)", "    - 내용 :", A + "① 측정 결과 : 원단위 1.75", A + "② 제어 수정 : 파라미터 조정", "    - 계획 : 재측정")
    assert row[-3:] == ["김서연, 윤성민", "생산기술팀 / 박도윤, 이수\n품질팀", "2026-01-05 ~ 2026-12-31"]
    # 긴 일지 — 들어가는 데까지 채우고 마지막 줄에 붉은 안내
    column = next(i for i, text in enumerate(head) if "2월 1주차" in text)
    cell = next(r[column] for r in sheet.iter_rows(min_row=2) if r[1].value == "전극봉 원단위")
    lines = str(cell.value).split("\n")
    assert lines[0] == "○ 전극봉 원단위(w/생산기술팀, 품질팀, 2월)" and lines[-1] == "    확인필요 — 이하 '원문' 시트 1번" and wx.line_count(str(cell.value)) == 20
    assert [part.text.strip() for part in cell.value if part.font.color and part.font.color.rgb == "FFFF0000"] == [lines[-1].strip()]
    assert sheet.column_dimensions["D"].width == 155 and {part.font.sz for part in cell.value} == {14}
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
    _entry(client, pid, "2026-01-06", "과제", "- **중요** ~~취소~~ 글\n\n| a | b |\n| - | - |\n" + "| 1 | 2 |\n" * 12)
    book = _whole(client)
    value = book.active.cell(row=2, column=4).value
    assert str(value) == _join("○ 과제(1월)", "    - 내용 :", A + "① 중요 취소 글", A + "② (표 — '원문' 시트)", "    ('원문' 시트 1번)")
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
    assert rows["가"][at] == _join("○ 2호기 측정 완료(10월)", "    - 배경 : 원가", A + "① AAA", "    - 계획 : 확대, 3호기")
    assert rows["나"][at] == _join("○ 나(10월)", "    - 내용 :", A + "① 일지 하나 : 글1", A + "② 일지 둘 : 글2")
    assert "글3" in rows["가"][at + 1]                                                   # 보고가 없는 주는 일지
    week = {w["monday"]: w for w in client.get("/api/weekly-excel/weeks?year=2026").json()["weeks"]}["2026-10-05"]
    assert (week["entries"], week["reports"], week["checks"]) == (4, 1, [])
    # 같은 주에 확정한 보고가 또 있으면 나중 것 하나만 · 너무 길면 확인필요 + 원문 시트
    long = _report(client, a, "2026-10-09", "## 긴 보고\n- " + "가나다라마바사 " * 400, title="두 번째")
    book = _whole(client)
    text = _table(book.active)[1]["가"][at]
    assert text.startswith("○ 긴 보고(10월)\n    - 내용 : 가나다라마바사 ") and text.endswith("\n    확인필요 — 이하 '원문' 시트 1번") and book["원문"].cell(row=2, column=4).value == "두 번째 (보고)"
    week = {w["monday"]: w for w in client.get("/api/weekly-excel/weeks?year=2026").json()["weeks"]}["2026-10-05"]
    assert (week["entries"], week["reports"], [(c["report_id"], c["entry_id"]) for c in week["checks"]]) == (4, 1, [(long, None)])


def test_522_report_template_parts():
    def text(body, title="2026-12-01 보고"):
        cell = wx.week_cell([{"report": True, "title": title, "body": body, "date": "2026-12-01"}], "과제명")
        return _join("○ " + cell["head"], *cell["lines"])

    work = "## 진행 내용\n\n### 2026-11-12 측정\n\n## 내용\n\n- a\n- b\n\n### 2026-11-20 협의\n\n글\n\n"
    tail = "## 특이사항 및 이슈\n\n## 다음 계획\n\n- 확대\n"
    asked = "## 지난 보고 지시사항\n\n- **2026-11-01** — 언제?\n\n"
    # 요약을 고쳐 썼으면 요약 + 다음 계획, 진행 내용(일지 모음)은 뺌
    assert text(asked + "## 보고 요약\n\n- 내용 : 목표 달성\n  - 1.75\n\n" + work + tail) == _join("○ 과제명(12월)", "    - 내용 : 목표 달성", A + "① 1.75", "    - 계획 : 확대")
    # 요약이 자동 목록 그대로면 진행 내용으로 — 모아 붙은 일지 제목은 ○ 가 아니다
    auto = "## 보고 요약\n\n- 2026-11-12 측정\n- 2026-11-20 협의\n\n" + work + tail
    want = ["    - 내용 :", A + "① 측정", B + "· a", B + "· b", A + "② 협의 : 글", "    - 계획 : 확대"]
    assert text(auto) == _join("○ 과제명(12월)", *want) and text(auto, title="12월 주간 보고") == _join("○ 12월 주간 보고(12월)", *want)
    # 536 — 업무 제목이 하나면 쓴 그대로, 여럿이면 보고 제목 아래로 합친다
    one = "## 보고 요약\n\n○ [00팀] 2호기 점검(w/제강부, 11월)\n    - 배경 : x\n              ① AAA\n    - 계획 : y\n\n"
    assert text(one) == _join("○ [00팀] 2호기 점검(w/제강부, 11월)", "    - 배경 : x", A + "① AAA", "    - 계획 : y")
    assert text(one + "○ 3호기\n    - 내용 : z\n", title="주간 보고") == _join("○ 주간 보고(12월)", "    - 배경 : 2호기 점검", A + "① x", B + "· AAA", "    - 내용 : 3호기", A + "① z", "    - 계획 : y")
    assert text("그냥 글", title="12월 보고") == "○ 12월 보고(12월)\n    - 내용 : 그냥 글"


def test_521_team_name_leads_every_block(client):
    assert client.put("/api/settings", json={"project_code": "선강DX개발팀"}).status_code == 200      # 설정 › 과제 번호 체계
    pid = _project(client, "과제")
    _entry(client, pid, "2026-01-06", "일지", "## [선강DX개발팀] 업무보고 준비(w/생산기술팀, 12월)\n- 내용 : a\n## 측정\n- 내용 : b\n## [품질팀] 협의\n- c")
    text = _table(_book(client))[1]["과제"][3]
    assert text == _join("○ [선강DX개발팀] 과제(1월)", "    - 내용 :", A + "① 업무보고 준비 : a", A + "② 측정 : b", A + "③ 협의 : c")


def test_521_plan_is_always_there_in_a_line_or_two():
    assert _text("과제명", "## 내용\n\na\n\n## 계획\n\n- 첫째\n  - 자세히\n- 둘째\n- 셋째\n- 넷째") == "    - 내용 : a\n    - 계획 : 첫째, 둘째 외 2건"
    line = _text("t", "## 계획\n\n" + "가나다라 " * 100)
    assert line.endswith("…") and wx.line_count(line) == 2
    # 요약으로 바꾼 일지에도 원문의 계획은 남는다
    body = "## 내용\n\n" + "가나다라마바사 " * 400 + "\n\n## 계획\n\n재측정\n\n## 요약\n\n- 짧게"
    assert _text("t", body) == "    - 내용 : 짧게\n    - 계획 : 재측정"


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
    assert _text("과제명", body) == _join("    - 내용 :", A + "① 측정 참고", A + "② 첨부와 같이 진행", "    - 진행 : 보고서 갱신")
    assert _text("과제명", noise) == ""
    pid = _project(client, "과제")
    _entry(client, pid, "2026-01-06", "긴 일지", body + "\n\n" + "가나다라마바사 " * 400)
    book = _whole(client)
    everything = " ".join(str(c.value) for sheet in book for row in sheet.iter_rows() for c in row if c.value)
    assert "확인필요" in everything and not [w for w in ("assets/", ".pdf", ".xlsx", ".pptx", ".docx", ".hwp", ".png", "그림", "도면") if w in everything]


@pytest.mark.parametrize("line", [
    "- [[선강] 자료.xlsx](<{P}[선강] 자료.xlsx>)", "- [\\[선강\\] 자료.xlsx](<{P}[선강] 자료.xlsx>)", "![[선강] 그림.png](<{P}[선강] 그림.png>)", "- [자료.xlsx]\n(<{P}자료 1.xlsx>)",
    "- 참고 (<{P}자료 1.xlsx>)", "- [[선강] a.xlsx](<../../2026-001_x/assets/2026-12-12/[선강] a.xlsx>)", "- [자료(최종).xlsx]({P}자료(최종).xlsx)", "### [[선강] 자료.xlsx](<{P}[선강] 자료.xlsx>)",
    "- [a](/files/2026-001/assets/a.xlsx)", "- 첨부파일 : [a](<{P}a.xlsx>)", "1. 첨부파일 : [a](<{P}a.xlsx>)", "- 참고자료 : [a](<{P}a.xlsx>)", "- 회의록 : [a](<{P}a>), [b](<{P}b>)", "- 자세한 내용은 [a](<{P}a>) 참조",
    "- 보고서 :\n  - [a](<{P}a>)", "### 참고자료\n- [a](<{P}a>)", "- 관련 문서 :", "- 계획 :", "- 묶음 :\n  - 안쪽 :\n    - [a](<{P}a>)"])
def test_536_no_link_and_no_empty_label_is_left(line):
    assert _text("과제명", "## 내용\n- 앞\n" + line.replace("{P}", "../assets/2026-12-12/")) == "    - 내용 : 앞"


def test_536_what_stays_when_a_link_goes():
    link = "[[선강] a.xlsx](<../assets/2026-12-12/[선강] a.xlsx>)"
    assert _text("과제명", f"- 회의록 : {link}\n  - 일정 합의") == _join("    - 내용 : 회의록 :", A + "① 일정 합의")
    assert _text("과제명", f"- 측정 {link} 반영함") == "    - 내용 : 측정 반영함"
    assert _text("과제명", "- [[선강] 보고서](https://x.y/assets/z) 갱신") == "    - 내용 : [선강] 보고서 갱신"      # 바깥 누리집 링크는 이름만
    assert "assets" not in wx.plain_source(f"- 앞\n- {link}")


LONG = "\n".join(f"- 긴 줄 {i} 가나다라마바사아자차카타파하" for i in range(60))


def test_an_entry_with_a_summary_is_never_needs_check():
    """529 — 요약이 있으면 정리된 것. 제목 꼴이 조금 달라도, 뒤에 원문이 제목 없이 이어져도, 그 주가 붐벼도."""
    two = "- 핵심 하나\n- 핵심 둘"
    shapes = [f"{head}\n\n{two}\n\n## 내용\n\n{LONG}" for head in (
        "## 요약", "# 요약", "### 요약", "## 메일 요약", "## AI 요약", "## 사내 LLM 요약", "## 핵심 요약", "## 1. 요약", "## [요약]", "## 요약 (3줄)",
        "## **요약**", "**요약**", "**요약:**", "[요약]", "요약:", "■ 요약", "> **요약**")]
    shapes += [f"## 내용\n\n{LONG}\n\n## 요약\n\n{two}", f"## 요약\n\n{two}\n\n---\n\n{LONG}",
               f"## 요약\n\n{two}\n\n**메일** 2026-10-07 10:00 · 보낸 사람 홍길동\n\n{LONG}", f"**요약**\n{two}\n\n**상세**\n{LONG}"]
    for body in shapes:
        cell = _cell({"body": body})
        assert cell["lines"] == ["    - 내용 :", A + "① 핵심 하나", A + "② 핵심 둘"] and not cell["cut"], body[:40]
    assert _text("t", f"## 요약\n\n### 목적\n\n- 원가\n\n### 진행\n\n- 하나\n- 둘\n\n## 내용\n\n{LONG}") == _join("    - 목적 : 원가", "    - 진행 :", A + "① 하나", A + "② 둘")
    assert _text("t", f"- 요약 : 핵심\n  - 덧붙임\n\n## 내용\n\n{LONG}") == _join("    - 내용 : 핵심", A + "① 덧붙임")
    # 한 주에 여럿이라 넘치면 들어가는 데까지 — 손볼 목록(checks)에는 세지 않는다
    crowd = _cell(*[{"body": f"## 요약\n\n" + "\n".join(f"- {n} 줄 {i}" for i in range(12)) + f"\n\n## 내용\n\n{LONG}"} for n in range(4)])
    assert crowd["cut"] and not crowd["checks"]
    for body in (f"## 내용\n\n{LONG}", f"## 내용\n\n- 결과를 요약하여 보고 예정\n{LONG}", f"## 요약\n\n## 내용\n\n{LONG}", f"## 요약 보고서 작성\n\n{LONG}"):
        assert _cell({"body": body})["checks"] == [0], body[:30]


def test_an_entry_already_in_report_form_is_never_needs_check():
    """530 — `○ [팀명] 업무명` 양식으로 쓴 것은 정리된 것. 원문이 뒤에 붙어 넘치면 양식 부분만."""
    lines = "    - 목적 : 원가절감\n    - 내용 : 측정 완료\n              ① 1.82 → 1.75\n    - 계획 : 재측정"
    for mark in ("○ ", "○", "◯ ", "ㅇ ", "O ", "  ○ ", "- ○ ", "**○ ", "① ", "## ", "## ○ "):
        body = f"{mark}[선강DX개발팀] 2호기 측정(w/제강부, 10월){'**' if mark.startswith('**') else ''}\n{lines}"
        for tail in ("", f"\n\n---\n\n{LONG}", f"\n\n## 원문\n\n{LONG}", f"\n\n**메일** 2026-10-07 10:00 · 보낸 사람 홍길동\n\n{LONG}"):
            cell = _cell({"body": body + tail}, team="선강DX개발팀", partners=["제강부"])
            assert cell["head"] == "[선강DX개발팀] 과제명(w/제강부, 1월)"                      # 확정한 보고가 아니면 과제명
            assert (cell["lines"], cell["cut"]) == (lines.split("\n"), []), (mark, tail[:12])
            assert wx.is_settled(body + tail)
    many = "\n\n".join(f"○ [선강DX개발팀] 업무 {n}(10월)\n    - 내용 : 글 {n}\n    - 계획 : 뒤 {n}" for n in (1, 2))
    assert _text("t", f"{many}\n\n## 상세\n\n{LONG}") == _join("    - 내용 :", A + "① 업무 1 : 글 1", A + "② 업무 2 : 글 2", "    - 계획 :", A + "① 뒤 1", A + "② 뒤 2")
    cell = _cell({"body": f"○ [선강DX개발팀] 긴 업무(10월)\n{LONG}\n- 계획 : 재측정"})
    assert cell["cut"] == [0] and not cell["checks"] and cell["lines"][-1] == "    - 계획 : 재측정"
    for body in (f"## 내용\n\n- [제강부] 협의\n{LONG}", f"- [ ] 할 일\n{LONG}", f"- [x] 한 일\n{LONG}", f"○ 2호기 측정\n{LONG}", f"○ [자료](https://a.b)\n{LONG}"):
        assert not wx.is_settled(body) and _cell({"body": body})["checks"] == [0], body[:20]
    for inner in ("  ① [제강부] 자료 요청", "              ① [제강부] 자료 요청", "    ○ [제강부] 자료 요청"):
        assert not wx.is_settled(f"- 협조 사항\n{inner}\n- 끝")
    report = wx.week_cell([{"report": True, "title": "2026-10-07 보고", "date": "2026-10-07", "body": f"## 진행 내용\n\n○ [선강DX개발팀] 보고(10월)\n{lines}\n{LONG}"}], "과제")
    assert report["head"] == "[선강DX개발팀] 보고(10월)" and report["cut"] and not report["checks"]
