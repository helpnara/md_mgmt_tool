"""432 — 팀 전체 일정 · 공지. 시험의 오늘은 2026-10-20."""
from __future__ import annotations

from tests.test_contributions import team  # noqa: F401


def test_notices_crud_window_and_roles(team):  # noqa: F811
    owner, member, viewer = team["owner"], team["member"], team["viewer"]
    made = owner.post("/api/notices", json={"kind": "공지", "title": "연말 성과 공유회 안내", "date": "2026-10-18", "memo": "발표 자료는 12/15까지"})
    assert made.status_code == 201
    nid = made.json()["id"]
    owner.post("/api/notices", json={"kind": "공지", "title": "지난 공지", "date": "2026-09-01"})                     # 14일 지남
    owner.post("/api/notices", json={"kind": "일정", "title": "팀 워크숍", "date": "2026-10-28", "end_date": "2026-10-29"})
    owner.post("/api/notices", json={"kind": "일정", "title": "먼 일정", "date": "2027-01-20"})                       # 30일 밖
    assert owner.post("/api/notices", json={"kind": "공지", "title": ""}).status_code == 400
    assert owner.post("/api/notices", json={"kind": "일정", "title": "x", "date": "2026-10-10", "end_date": "2026-10-01"}).status_code == 400
    data = member.get("/api/notices").json()
    assert [n["title"] for n in data["notices"]] == ["연말 성과 공유회 안내"] and data["notices"][0]["until"] == "2026-11-01"
    assert [e["title"] for e in data["events"]] == ["팀 워크숍"] and data["events"][0]["days_left"] == 8
    assert len(data["items"]) == 3 and data["past_total"] == 1 and [p["title"] for p in data["past"]] == ["지난 공지"]   # 438
    # 홈에도 — 팀원 PC 는 보이고 읽기 전용에는 비어 있다
    assert member.get("/api/home").json()["this_week"]["team_notices"]["notices"][0]["id"] == nid
    assert viewer.get("/api/home").json()["this_week"]["team_notices"] == {"notices": [], "events": []}
    assert viewer.get("/api/notices").status_code == 403
    # 쓰기는 관리 쪽만
    assert member.post("/api/notices", json={"kind": "공지", "title": "팀원이", "date": "2026-10-20"}).status_code == 403
    assert member.delete(f"/api/notices/{nid}").status_code == 403
    # 고치기 · 지우기(보관함)
    fixed = owner.patch(f"/api/notices/{nid}", json={"end_date": "2026-10-25"}).json()
    assert fixed["end_date"] == "2026-10-25" and fixed["title"] == "연말 성과 공유회 안내"
    assert owner.delete(f"/api/notices/{nid}").status_code == 204
    assert owner.get("/api/notices").json()["notices"] == []
    assert any(item["kind"] == "notice" for item in owner.get("/api/trash").json())
