"""524 — 긴 진행일지를 업무 외 시간에 사내 LLM 으로 정리해 두고, 확인한 뒤 일지 맨 위에 넣는다."""
from __future__ import annotations

import time
from datetime import datetime

import pytest

LONG = "가나다라마바사 " * 400
NIGHT, DAY = datetime(2026, 10, 20, 21, 0), datetime(2026, 10, 20, 10, 0)      # 화요일


@pytest.fixture()
def fake(monkeypatch):
    from app.services import entry_summaries as es
    from app.services import llm

    state = {"prompts": [], "answer": "다음은 요약입니다.\n\n- 내용 : 원단위 1.75\n  - 2호기 적용\n- 계획 : 재측정", "fail": False}

    def chat(prompt, system="", temperature=None, max_tokens=None, timeout=None):
        state["prompts"].append(prompt)
        state["timeout"] = timeout
        if state["fail"]:
            raise llm.LlmError("LLM 서버가 응답하지 않습니다.", 502)
        return {"text": state["answer"], "model": "m"}

    monkeypatch.setattr(llm, "load", lambda: {"enabled": True, "url": "http://llm", "model": "", "timeout": 60, "api_key": ""})
    monkeypatch.setattr(llm, "chat", chat)
    monkeypatch.setattr(es, "off_hours", lambda now=None: (now or NIGHT).hour >= 19)
    es._job.clear()
    es._job["running"] = False
    es._next_look = None
    return state


def _wait():
    from app.services import entry_summaries as es

    for _ in range(200):
        if not es._job.get("running"):
            return
        time.sleep(0.02)
    raise AssertionError("끝나지 않음")


def _tick(now=NIGHT):
    from app.db import connect
    from app.services import entry_summaries as es

    result = es.tick(connect, now)
    _wait()
    return result


def _make(client, body=f"## 내용\n\n{LONG}\n\n## 계획\n\n원래 계획", day="2026-10-06", title="긴 일지"):
    pid = client.post("/api/projects", json={"title": "과제", "status": "in_progress", "start_date": "2026-01-05"}).json()["id"]
    eid = client.post(f"/api/projects/{pid}/entries", json={"date": day, "title": title, "body": body}).json()["id"]
    return pid, eid


def _entry(client, pid, eid):
    return next(e for e in client.get(f"/api/projects/{pid}/entries").json() if e["id"] == eid)


def _week(client, monday="2026-10-05"):
    return {w["monday"]: w for w in client.get("/api/weekly-excel/weeks?year=2026").json()["weeks"]}[monday]


def test_night_run_then_review_then_insert(client, fake):
    pid, eid = _make(client)
    client.post(f"/api/projects/{pid}/entries", json={"date": "2026-10-13", "title": "짧은 일지", "body": "글"})
    before = _entry(client, pid, eid)["body"]
    assert _tick() == "started" and len(fake["prompts"]) == 1 and fake["timeout"] == 600      # 확인필요 일지만
    prompt = fake["prompts"][0]
    assert "주간 보고용으로 3~5줄로 요약" in prompt and "- 목적 : " in prompt and "가나다라마바사" in prompt     # 보고의 AI 요약 프롬프트 + 양식
    assert _entry(client, pid, eid)["body"] == before                                      # 넣기 전에는 일지 그대로
    # 한 번 정리한 것은 다시 보내지 않는다
    from app.services import entry_summaries as es
    es._next_look = None
    assert _tick() == "nothing" and len(fake["prompts"]) == 1

    data = client.get("/api/weekly-excel/summaries").json()
    [item] = data["items"]
    assert item["text"] == "- 내용 : 원단위 1.75\n  - 2호기 적용\n- 계획 : 재측정" and data["left"] == 0 and item["entry_id"] == eid
    assert client.get("/api/weekly-excel/summaries/count").json() == {"ready": 1}
    # 넣기 전에도 엑셀에는 정리본이 "(AI 정리)" 로
    week = _week(client)
    assert week["checks"] == [] and week["ai"] == 1
    import io
    from openpyxl import load_workbook
    book = load_workbook(io.BytesIO(client.get("/api/weekly-excel?year=2026&weeks=2026-10-05").content), rich_text=True)
    assert str(book.active.cell(row=2, column=3).value) == (
        "○ 과제(10월)  (AI 정리)\n    - 내용 : 원단위 1.75\n              ① 2호기 적용\n    - 계획 : 재측정\n    ('원문' 시트 1번)")

    # 고쳐서 넣기 — 맨 위에 요약, 원문은 그대로
    got = client.post(f"/api/weekly-excel/summaries/{item['key']}/insert", json={"text": "- 내용 : 고친 글\n- 계획 : 재측정"})
    assert got.status_code == 200, got.text
    after = _entry(client, pid, eid)["body"]
    assert after.startswith("## 요약\n\n- 내용 : 고친 글\n- 계획 : 재측정\n\n## 내용\n\n") and after.endswith(before.strip()[-200:] + after[len(after.rstrip()):])
    assert before.strip() in after
    assert client.get("/api/weekly-excel/summaries").json()["items"] == []
    week = _week(client)
    assert week["checks"] == [] and week["ai"] == 0
    es._next_look = None
    assert _tick() == "nothing"
    assert client.post(f"/api/weekly-excel/summaries/{item['key']}/insert", json={}).status_code == 409


def test_body_change_skip_redo_and_auto_switch(client, fake):
    pid, eid = _make(client, body=LONG)
    _tick()
    [item] = client.get("/api/weekly-excel/summaries").json()["items"]
    # 일지 본문을 고치면 옛 정리본은 쓰지 않고 다시 정리 대상
    assert client.patch(f"/api/entries/{eid}", json={"body": LONG + "덧붙임"}).status_code == 200
    data = client.get("/api/weekly-excel/summaries").json()
    assert data["items"] == [] and data["left"] == 1
    assert client.put("/api/weekly-excel/summaries/auto", json={"auto": False}).json() == {"auto": False}
    from app.services import entry_summaries as es
    es._next_look = None
    assert _tick() == "off"
    assert client.post("/api/weekly-excel/summaries/run", json={"weeks": ["2026-10-12"]}).status_code == 409      # 그 주에는 없음
    assert client.post("/api/weekly-excel/summaries/run", json={"weeks": ["2026-10-05"]}).json() == {"total": 1}
    _wait()
    [item] = client.get("/api/weekly-excel/summaries").json()["items"]
    client.put(f"/api/weekly-excel/summaries/{item['key']}", json={"text": "- 내용 : 적어 둔 글"})
    assert client.get("/api/weekly-excel/summaries").json()["items"][0]["text"] == "- 내용 : 적어 둔 글"
    fake["answer"] = "- 내용 : 새 글"
    client.post(f"/api/weekly-excel/summaries/{item['key']}/redo")
    _wait()
    assert client.get("/api/weekly-excel/summaries").json()["items"][0]["text"] == "- 내용 : 새 글"
    client.post("/api/weekly-excel/summaries/skip", json={"keys": [item["key"]]})
    data = client.get("/api/weekly-excel/summaries").json()
    week = _week(client)
    assert data["items"] == [] and data["left"] == 0 and week["checks"] == [] and week["ai"] == 0       # 528 — 원문 그대로: 확인필요로 세지 않는다
    # 일지를 고치면 그 판단은 풀린다
    assert client.patch(f"/api/entries/{eid}", json={"body": LONG + "또 고침"}).status_code == 200
    assert len(_week(client)["checks"]) == 1 and client.get("/api/weekly-excel/summaries").json()["left"] == 1


def test_as_is_puts_the_original_into_the_cell(client, fake):
    """528 — [원문 그대로 쓰기]: 붉은 "확인필요" 없이 원문을 들어가는 만큼, 계획은 꼭, 나머지는 원문 시트로 안내."""
    import io
    from openpyxl import load_workbook
    from app.services import weekly_excel as wx

    body = "## 내용\n\n" + "\n".join(f"- 정리된 줄 {i}" for i in range(1, 61)) + "\n\n## 계획\n\n- 재측정\n"
    pid, eid = _make(client, body=body)
    client.post(f"/api/projects/{pid}/entries", json={"date": "2026-10-08", "title": "짧은 일지", "body": "글"})
    _tick()
    [item] = client.get("/api/weekly-excel/summaries").json()["items"]
    client.post("/api/weekly-excel/summaries/skip", json={"keys": [item["key"]]})
    book = load_workbook(io.BytesIO(client.get("/api/weekly-excel?year=2026&weeks=2026-10-05").content), rich_text=True)
    text = str(book.active.cell(row=2, column=3).value)
    assert wx.NEEDS_CHECK not in text and "(AI 정리)" not in text
    assert "정리된 줄 1\n" in text and "정리된 줄 60" not in text and "- 계획 : 재측정" in text and "② 짧은 일지 : 글" in text
    assert "\n    이하 '원문' 시트 1번" in text and wx.line_count(text) <= wx.CELL_LINES
    assert "정리된 줄 60" in "\n".join(str(row[4].value) for row in book["원문"].iter_rows())


def test_work_hours_one_every_30_minutes_and_nights_without_a_break(client, fake, monkeypatch):
    from app.services import entry_summaries as es

    for i in range(5):
        _make(client, body=LONG + str(i), day=f"2026-10-0{i + 5}")
    monkeypatch.setattr(es, "off_hours", lambda now=None: (now or DAY).hour >= 19)
    monkeypatch.setattr(es.clock, "now", lambda: DAY)
    assert _tick(DAY) == "started" and len(fake["prompts"]) == 1 and "2026-10-09" in fake["prompts"][0]      # 최근 것부터 한 건
    assert _tick(DAY.replace(minute=29)) == "wait"
    assert _tick(DAY.replace(minute=30)) == "started" and len(fake["prompts"]) == 2
    monkeypatch.setattr(es, "off_hours", lambda now=None: True)
    assert _tick(NIGHT) == "started" and len(fake["prompts"]) == 5                                           # 밤에는 남은 것을 이어서


def test_failures_stop_and_give_up_after_three(client, fake):
    from app.services import entry_summaries as es

    _make(client, body=LONG)
    fake["fail"] = True
    for _ in range(5):
        es._next_look = None
        _tick()
    assert len(fake["prompts"]) == es.MAX_TRIES
    data = client.get("/api/weekly-excel/summaries").json()
    assert data["items"][0]["state"] == "failed" and "응답하지" in data["items"][0]["error"] and data["left"] == 0
    assert len(_week(client)["checks"]) == 1


def test_confirmed_report_week_is_not_a_target(client, fake):
    pid, _ = _make(client, body=LONG)
    rid = client.post(f"/api/projects/{pid}/reports/draft", json={"report_date": "2026-10-08"}).json()["id"]
    client.patch(f"/api/reports/{rid}", json={"body": "## 보고\n- 내용 : 끝"})
    assert client.post(f"/api/reports/{rid}/freeze").status_code == 200
    assert _tick() == "nothing" and not fake["prompts"]


def test_prompt_carries_the_project_overview(client, fake):
    pid, _ = _make(client, body=LONG)
    assert client.patch(f"/api/projects/{pid}", json={"body": "## 배경\n\n원단위가 높음\n\n## 목적\n\n<!-- 안내 -->\n\n## 기대 효과\n\n- 연 3억\n- [도면.pdf](../assets/도면.pdf)\n"}).status_code == 200
    _tick()
    text = fake["prompts"][0]
    part = text.split("--- 과제 개요(참고) ---\n")[1].split("\n\n--- 진행 내용 ---")[0]
    assert part == "## 배경\n원단위가 높음\n## 기대 효과\n- 연 3억"                # 비운 구분 · 주석 · 첨부는 뺌
    assert "이번에 한 일이나 달성한 결과처럼 쓰지 마세요" in text
    assert "--- 과제 상세 정보(참고) ---\n상태: 진행중" in text                   # 526 — 상세 정보도
    from app.services import ai_prompt
    assert len(ai_prompt.overview_text("가" * 9000)) < ai_prompt.OVERVIEW_MAX + 20 and ai_prompt.overview_text(None) == ""


def test_tidy_and_with_summary():
    from app.services import entry_summaries as es

    assert es.tidy("<think>음\n- 생각</think>\n물론입니다.\n```markdown\n## 요약\n* 내용 : a\n  * b\n\n### 이슈\n---\n- 계획 : c\n```") == "- 내용 : a\n  - b\n- 이슈\n- 계획 : c"
    assert es.tidy("그냥 한 줄") == "그냥 한 줄" and es.tidy("  \n") == ""
    assert es.with_summary("본문\n둘째", "- a") == "## 요약\n\n- a\n\n## 원문\n\n본문\n둘째"
    from app.services import weekly_excel as wx
    cell = wx.week_cell([{"title": "t", "date": "2026-01-06", "body": es.with_summary("**메일** 2026-01-06 09:00 · 김\n\n긴 메일", "- 내용 : a\n  - b")}], "과제")
    assert cell["lines"] == ["    - 내용 : a", "              ① b"]


def test_not_in_backup_and_member_blocked(client, fake):
    import os
    os.environ["MD_MGMT_SHARE"] = "1"
    try:
        from app import share
        assert any("/api/weekly-excel/summaries".startswith(p) for p in share.BLOCKED_PREFIXES)
    finally:
        os.environ.pop("MD_MGMT_SHARE", None)
    from app.services.restore import KEEP_IN_PLACE
    assert ".entry-summaries" in KEEP_IN_PLACE


def test_an_entry_with_a_summary_is_not_sent_or_listed(client, fake, monkeypatch):
    """529 — 이미 요약이 있으면 LLM 에 보내지 않고, 전에 만들어 둔 정리본도 확인 목록에 세우지 않는다."""
    from app.services import weekly_excel as wx

    _make(client, body="**요약**\n- 짧게\n\n## 내용\n\n" + LONG)
    assert _week(client)["checks"] == [] and _tick() == "nothing" and not fake["prompts"]
    with monkeypatch.context() as old:                     # 전 판이 요약을 못 알아보고 만들어 둔 정리본
        old.setattr(wx, "_summary_items", lambda parts: [])
        from app.services import entry_summaries as es
        es._next_look = None
        assert _tick() == "started" and len(fake["prompts"]) == 1
    data = client.get("/api/weekly-excel/summaries").json()
    assert data["items"] == [] and data["left"] == 0 and client.get("/api/weekly-excel/summaries/count").json() == {"ready": 0}
