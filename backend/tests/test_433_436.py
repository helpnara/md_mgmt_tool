"""433 · 434 · 435 · 436 — 다른 기록 곳별 수 · 팀원 홈 개요 수정의 바뀐 줄 · 남은 권한 둘. 시험의 오늘은 2026-10-20."""
from __future__ import annotations

from tests.test_contributions import team  # noqa: F401


def test_433_records_by_place(team):  # noqa: F811
    owner, pid = team["owner"], team["shared"]
    owner.post("/api/intakes", json={"title": "요청", "leader": "현업이, 김밖", "leader_team": "품질팀"})
    owner.post("/api/meetings", json={"person": "김밖", "date": "2026-10-01", "summary": "면담"})
    data = owner.get("/api/people").json()
    rows = {r["name"]: r for r in data["unregistered"]}
    assert rows["현업이"]["records_by"] == {"접수 리더": 1}
    assert rows["김밖"]["records"] == 2 and rows["김밖"]["records_by"] == {"접수 리더": 1, "면담": 1}


def test_435_member_sees_overview_diff_of_own_project(team):  # noqa: F811
    owner, member, viewer, pid = team["owner"], team["member"], team["viewer"], team["shared"]
    assert owner.patch(f"/api/projects/{pid}", json={"body": "## 배경\n\n팀장이 더한 줄"}).status_code == 200
    change = next(c for c in member.get("/api/projects/my-work").json()["reactions"]["changes"] if c["action"] == "개요 수정")
    assert change["diff"]["project"] == pid
    diff = member.get("/api/projects/my-work/diff", params=change["diff"])
    assert diff.status_code == 200 and any("팀장이 더한 줄" in (line.get("text") or "") for line in diff.json()["lines"])
    other = owner.post("/api/projects", json={"title": "남의 과제", "owners": ["나팀원"], "status": "in_progress"}).json()["id"]
    assert member.get("/api/projects/my-work/diff", params={**change["diff"], "project": other}).status_code == 403
    assert viewer.get("/api/projects/my-work/diff", params=change["diff"]).status_code == 403


def test_436_member_cannot_ask_for_others(team):  # noqa: F811
    owner, member, viewer = team["owner"], team["member"], team["viewer"]
    assert member.get("/api/growth", params={"person": "나팀원"}).status_code == 403
    assert member.get("/api/growth", params={"person": "가팀원"}).status_code == 200
    assert member.get("/api/growth").status_code == 200
    assert member.get("/api/growth/shape", params={"person": "나팀원"}).status_code == 403
    assert member.get("/api/experiences", params={"person": "나팀원"}).status_code == 403
    assert member.get("/api/experiences", params={"person": "가팀원"}).status_code == 200
    assert member.get("/api/projects/requests/pending").status_code == 403
    assert viewer.get("/api/projects/requests/pending").status_code == 403
    assert owner.get("/api/projects/requests/pending").status_code == 200
    assert member.get("/api/home").json()["this_week"]["member_requests"] == []
