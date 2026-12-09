"""팀원 입장 — 내 할 일 · 일지 알림 · 보고 횟수 · 팀장의 인정 한 줄 (TODO 242). 시험의 오늘은 2026-10-20."""
from __future__ import annotations

from app.vault import markdown as md
from tests.test_contributions import _index_md, team  # noqa: F401 — 팀장 · 팀원(가팀원) · 읽기 셋


def _row(client, pid, name):
    return {r["name"]: r for r in client.get(f"/api/projects/{pid}").json()["contributions"]}[name]


def test_praise_is_written_by_leader_and_seen_only_by_that_person(team):  # noqa: F811
    owner, member, viewer, pid = team["owner"], team["member"], team["viewer"], team["shared"]
    url = f"/api/projects/{pid}/contributions/"
    assert owner.put(url + "가팀원", json={"praise": "현장 설득이 결정적이었음"}).status_code == 200
    owner.put(url + "나팀원", json={"praise": "모델 학습을 꼼꼼히"})
    assert _row(owner, pid, "가팀원")["praise"] == "현장 설득이 결정적이었음"
    assert _row(owner, pid, "가팀원")["praise_at"] == "2026-10-20"
    assert _row(member, pid, "가팀원")["praise"] == "현장 설득이 결정적이었음"  # 본인
    assert _row(member, pid, "나팀원")["praise"] == ""  # 남의 것은 빼고 준다
    assert _row(viewer, pid, "가팀원")["praise"] == ""  # 읽기 전용
    history = viewer.get("/api/person-history", params={"name": "가팀원"}).json()
    assert all(item["praise"] == "" for item in history["projects"])
    mine = member.get("/api/person-history", params={"name": "가팀원"}).json()
    assert mine["projects"][0]["praise"] == "현장 설득이 결정적이었음"
    # 팀원은 적지 못한다 · 한 줄 · 200자
    denied = member.put(url + "가팀원", json={"praise": "스스로 칭찬"})
    assert denied.status_code == 403 and "팀장" in denied.json()["detail"]
    assert owner.put(url + "가팀원", json={"praise": "두\n줄"}).status_code == 400
    assert owner.put(url + "가팀원", json={"praise": "가" * 201}).status_code == 400
    # 파일에는 남고, 내보내기에는 없다
    assert md.load(_index_md(pid)).meta["contributions"][0]["praise"] == "현장 설득이 결정적이었음"
    assert "현장 설득" not in owner.get(f"/api/projects/{pid}/export?format=md").text


def test_my_work_lists_my_projects_stale_logs_retro_and_praise(team):  # noqa: F811
    owner, member, viewer, pid = team["owner"], team["member"], team["viewer"], team["shared"]
    other = owner.post("/api/projects", json={"title": "나팀원만 과제", "owners": ["나팀원"], "status": "in_progress"}).json()["id"]
    soon = owner.post("/api/projects", json={"title": "곧 마감", "owners": ["가팀원"], "status": "planned",
                                              "start_date": "2026-10-01", "due_date": "2026-10-25"}).json()
    work = member.get("/api/projects/my-work").json()
    ids = [item["id"] for item in work["projects"]]
    assert pid in ids and other not in ids
    upcoming = next(item for item in work["projects"] if item["id"] == soon["id"])
    assert upcoming["days_left"] == 5 and upcoming["stale"] is False  # 예정 과제는 일지 알림을 하지 않는다
    shared = next(item for item in work["projects"] if item["id"] == pid)
    assert shared["stale"] is True and shared["last_entry"] is None and shared["days_since_entry"] > 14  # 시작일부터 센다
    assert ids[0] == pid  # 일지가 필요한 것이 먼저
    # 일지를 쓰면 알림이 내려간다
    member.post(f"/api/projects/{pid}/entries", json={"date": "2026-10-19", "title": "이번 주"})
    shared = next(item for item in member.get("/api/projects/my-work").json()["projects"] if item["id"] == pid)
    assert shared["stale"] is False and shared["days_since_entry"] == 1
    # 도구가 남긴 줄(상태 변경)은 마지막 일지로 세지 않는다 (TODO 244)
    owner.patch(f"/api/projects/{pid}", json={"status": "on_hold"})
    owner.patch(f"/api/projects/{pid}", json={"status": "in_progress"})
    shared = next(item for item in member.get("/api/projects/my-work").json()["projects"] if item["id"] == pid)
    assert shared["last_entry"] == "2026-10-19"
    # 끝난 과제는 회고를 적을 과제로, 인정 한 줄은 새것으로
    owner.patch(f"/api/projects/{pid}", json={"status": "done"})
    owner.put(f"/api/projects/{pid}/contributions/가팀원", json={"praise": "끝까지 챙김"})
    work = member.get("/api/projects/my-work").json()
    assert pid not in [item["id"] for item in work["projects"]]
    assert [item["id"] for item in work["retro_due"]] == [pid]
    assert work["praises"][0]["praise"] == "끝까지 챙김" and work["praises"][0]["new"] is True
    assert viewer.get("/api/projects/my-work").json()["projects"] == []


def test_history_counts_reports_of_my_projects(team):  # noqa: F811
    owner, member, pid = team["owner"], team["member"], team["shared"]
    for day in ("2026-03-10", "2026-06-15"):
        draft = owner.post(f"/api/projects/{pid}/reports/draft", json={"report_date": day}).json()
        assert owner.post(f"/api/reports/{draft['id']}/freeze").status_code == 200
    owner.post(f"/api/projects/{pid}/reports/draft", json={"report_date": "2026-09-01"})  # 확정하지 않은 것은 세지 않는다
    data = member.get("/api/person-history", params={"name": "가팀원"}).json()
    assert data["summary"]["reports_this_year"] == 2 and data["summary"]["reports_last_year"] == 0
    assert data["projects"][0]["reports"] == 2


def test_milestones_and_star_entries(team):  # noqa: F811
    """중간 성과 · 성과 후보 일지 (TODO 243 B2 · B3) — 규칙 · 이력 · 내보내기."""
    owner, member, viewer, pid = team["owner"], team["member"], team["viewer"], team["shared"]
    url = f"/api/projects/{pid}/contributions/가팀원"
    done = member.put(url, json={"milestones": [{"date": "2026-06-30", "text": "상반기: 시범 운영 재작업 38 → 23건"},
                                                {"date": "2026-03-31", "text": " 1분기:  데이터 정제 끝 "}, {"date": "", "text": ""}]})
    assert done.status_code == 200, done.text
    row = {r["name"]: r for r in done.json()["contributions"]}["가팀원"]
    assert row["milestones"] == [{"date": "2026-03-31", "text": "1분기: 데이터 정제 끝"},
                                 {"date": "2026-06-30", "text": "상반기: 시범 운영 재작업 38 → 23건"}]  # 날짜 순 · 공백 정리 · 빈 줄 버림
    assert member.put(url, json={"milestones": [{"date": "2026-13-01", "text": "x"}]}).status_code == 400
    assert member.put(url, json={"milestones": [{"date": "", "text": "날짜 없음"}]}).status_code == 400
    assert member.put(url, json={"milestones": [{"date": "2026-01-01", "text": "가" * 201}]}).status_code == 400
    assert member.put(f"/api/projects/{pid}/contributions/나팀원", json={"milestones": []}).status_code == 403
    # 다른 칸을 고쳐도 남는다
    member.put(url, json={"part": "데이터"})
    assert len(_row(member, pid, "가팀원")["milestones"]) == 2
    # 성과 후보 일지 — ★성과 태그
    made = member.post(f"/api/projects/{pid}/entries", json={"date": "2026-06-20", "title": "시범 결과", "tags": ["★성과", "현장"],
                                                             "body": "## 내용\n\n- 재작업 38 → 23건\n"}).json()
    member.post(f"/api/projects/{pid}/entries", json={"date": "2026-06-21", "title": "그냥 일지"})
    stars = owner.get(f"/api/projects/{pid}").json()["star_entries"]
    assert [(item["id"], item["first_line"], item["author"]) for item in stars] == [(made["id"], "재작업 38 → 23건", "가팀원")]
    history = viewer.get("/api/person-history", params={"name": "가팀원"}).json()
    mine = next(item for item in history["projects"] if item["id"] == pid)
    assert len(mine["milestones"]) == 2 and mine["star_entries"][0]["title"] == "시범 결과"
    text = owner.get(f"/api/projects/{pid}/export?format=md").text
    assert "  - 중간 성과:\n    - 2026-03-31 1분기: 데이터 정제 끝\n    - 2026-06-30 상반기" in text


def test_my_work_shows_next_report_day_and_report_state(team):  # noqa: F811
    """337 — 팀원 내 할 일에 다음 보고일 · 과제마다 마지막 보고 뒤 며칠 · 보고 뒤 쓴 일지 수 · 보고 불필요."""
    owner, member, pid = team["owner"], team["member"], team["shared"]
    member.post(f"/api/projects/{pid}/entries", json={"date": "2026-10-19", "title": "보고 전 일지"})
    work = member.get("/api/projects/my-work").json()
    assert work["next_report_date"] >= "2026-10-20"
    shared = next(item for item in work["projects"] if item["id"] == pid)
    assert shared["report"]["never_reported"] is True and shared["report"]["unreported_entries"] == 1
    owner.patch(f"/api/projects/{pid}", json={"no_report": True})
    shared = next(item for item in member.get("/api/projects/my-work").json()["projects"] if item["id"] == pid)
    assert shared["report"] is None   # 보고 불필요


def test_426_member_home_tasks_reactions_growth_and_team_news(team):  # noqa: F811
    """426 — 팀원 홈: 이번 주 할 일(기한 읽기 · 바로 체크) · 반응 · 나의 성장 · 이번 달 마친 팀 과제."""
    owner, member, viewer, pid = team["owner"], team["member"], team["viewer"], team["shared"]
    owner.patch(f"/api/projects/{pid}", json={"body": "## 할 일\n\n- [ ] 개요 할 일 10/25"})
    mine = member.post(f"/api/projects/{pid}/entries", json={
        "date": "2026-10-19", "title": "내 일지", "body": "- [ ] 기한 없는 일\n- [ ] 자료 정리 10/22 까지"}).json()
    lead = owner.post(f"/api/projects/{pid}/entries", json={"date": "2026-10-18", "title": "팀장 일지", "body": "- [ ] 팀장이 적은 일"}).json()
    work = member.get("/api/projects/my-work").json()
    texts = [t["text"] for t in work["tasks"]]
    assert texts[:2] == ["자료 정리 10/22 까지", "개요 할 일 10/25"]   # 기한 있는 것 이른 순
    assert work["tasks"][0]["due"] == "2026-10-22" and work["tasks"][0]["days_left"] == 2
    assert work["tasks_total"] == 4
    checks = {t["text"]: t["can_check"] for t in work["tasks"]}
    assert checks == {"자료 정리 10/22 까지": True, "개요 할 일 10/25": True, "기한 없는 일": True, "팀장이 적은 일": False}
    # 반응 — 남이 쓴 일지
    assert [e["id"] for e in work["reactions"]["entries"]] == [lead["id"]]
    # 바로 체크 — 내 일지 · 개요는 되고, 남의 일지는 403, 줄이 바뀌었으면 409, 읽기 전용 403
    item = next(t for t in work["tasks"] if t["text"] == "자료 정리 10/22 까지")
    url = f"/api/projects/{pid}/tasks/done"
    assert member.post(url, json={"entry_id": item["entry_id"], "line": item["line"], "text": "다른 글"}).status_code == 409
    assert member.post(url, json={"entry_id": item["entry_id"], "line": item["line"], "text": item["text"]}).status_code == 200
    assert "- [x] 자료 정리" in owner.get(f"/api/entries/{mine['id']}").json()["body"]
    other = next(t for t in work["tasks"] if t["text"] == "팀장이 적은 일")
    assert member.post(url, json={"entry_id": other["entry_id"], "line": other["line"], "text": other["text"]}).status_code == 403
    over = next(t for t in work["tasks"] if t["text"] == "개요 할 일 10/25")
    assert viewer.post(url, json={"entry_id": None, "line": over["line"], "text": over["text"]}).status_code == 403
    assert member.post(url, json={"entry_id": None, "line": over["line"], "text": over["text"]}).status_code == 200
    assert member.get("/api/projects/my-work").json()["tasks_total"] == 2
    # 남의 과제에서는 403(허용 목록)
    elsewhere = owner.post("/api/projects", json={"title": "나팀원만", "owners": ["나팀원"], "status": "in_progress"}).json()["id"]
    assert member.post(f"/api/projects/{elsewhere}/tasks/done", json={"line": 0, "text": "x"}).status_code == 403
    # 반응 — 확정된 보고
    draft = owner.post(f"/api/projects/{pid}/reports/draft", json={"report_date": "2026-10-20"}).json()
    assert owner.post(f"/api/reports/{draft['id']}/freeze").status_code == 200
    assert [r["id"] for r in member.get("/api/projects/my-work").json()["reactions"]["frozen"]] == [draft["id"]]
    # 나의 성장 — 목표 · 하기로 한 것 · 다음 면담 · 숫자
    assert owner.put("/api/growth/가팀원/2026", json={"goals": [{"skill": "데이터 분석", "way": "과제"}]}).status_code == 200
    assert owner.post("/api/meetings", json={"person": "가팀원", "date": "2026-10-10", "summary": "면담",
                                             "followups": [{"text": "ML 기초 과정 신청"}, {"text": "끝낸 일", "done": "2026-10-12"}],
                                             "next_date": "2026-11-10"}).status_code in (200, 201)
    grow = member.get("/api/projects/my-growth").json()
    assert grow["name"] == "가팀원" and grow["year"] == "2026"
    assert [g["skill"] for g in grow["goals"]] == ["데이터 분석"] and grow["goals"][0]["why"]["kind"] == "none"
    assert [f["text"] for f in grow["followups"]] == ["ML 기초 과정 신청"] and grow["next_meeting"] == "2026-11-10"
    assert grow["numbers"]["entries"] >= 1 and grow["numbers"]["reports"] == 1
    assert viewer.get("/api/projects/my-growth").json()["goals"] == []
    # 팀 소식 — 이번 달 마친 팀 과제
    owner.patch(f"/api/projects/{elsewhere}", json={"status": "done"})
    done = member.get("/api/home").json()["this_week"]["team_done_month"]
    assert [d["id"] for d in done] == [elsewhere] and done[0]["owners"] == ["나팀원"]


def test_427_reactions_show_leader_changes_to_my_projects(team):  # noqa: F811
    """427 — 팀장 쪽이 내 과제를 고친 것: 상태 · 일정 · 개요 · 담당과 역할(내 줄만). 팀원 자신의 쓰기 · 남의 줄은 빼고."""
    owner, member, pid = team["owner"], team["member"], team["shared"]
    assert owner.patch(f"/api/projects/{pid}", json={"due_date": "2026-12-31"}).status_code == 200
    assert owner.patch(f"/api/projects/{pid}", json={"body": "## 배경\n\n팀장이 고친 개요"}).status_code == 200
    assert owner.patch(f"/api/projects/{pid}", json={"status": "reviewing"}).status_code == 200
    assert owner.patch(f"/api/projects/{pid}", json={"tags": ["자동화"]}).status_code == 200      # 과제 정보 — 알리지 않음
    owner.put(f"/api/projects/{pid}/contributions/가팀원", json={"role": "주관"})
    owner.put(f"/api/projects/{pid}/contributions/나팀원", json={"role": "참여"})                 # 남의 줄 — 빼고
    member.patch(f"/api/projects/{pid}", json={"body": "## 배경\n\n내가 다시 고침"})               # 내 쓰기 — 빼고
    changes = member.get("/api/projects/my-work").json()["reactions"]["changes"]
    actions = sorted(c["action"] for c in changes)
    assert actions == ["개요 수정", "담당과 역할 수정", "상태 변경", "일정 변경"], changes
    status = next(c for c in changes if c["action"] == "상태 변경")
    assert "검토" in status["detail"] and status["project_title"] == "함께 하는 과제"
    # 같은 날 같은 것은 한 줄(횟수)
    owner.patch(f"/api/projects/{pid}", json={"due_date": "2027-01-15"})
    again = member.get("/api/projects/my-work").json()["reactions"]["changes"]
    assert next(c for c in again if c["action"] == "일정 변경")["count"] == 2


def test_428_due_mark_wins_over_dates_in_text():
    """428 — 기한 표시 `(~…)` 가 있으면 그것만, 없으면 옛 글처럼 글 속 날짜."""
    from datetime import date

    from app.services.open_tasks import due_in

    today = date(2026, 12, 8)
    assert due_in("3/4 분기 계획 (~12/20)", today) == "2026-12-20"
    assert due_in("자료 정리 (~2027-01-05)", today) == "2027-01-05"
    assert due_in("(~ 12월 11일) 보고", today) == "2026-12-11"
    assert due_in("회의 12/10", today) == "2026-12-10"   # 표시 없는 옛 글
    assert due_in("할 일만", today) is None
