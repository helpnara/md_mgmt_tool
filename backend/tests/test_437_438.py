"""437 팀 기한 표기 · 추정 확정 / 438 공지 나눠 받기 · 찾기. 시험의 오늘은 2026-10-20."""
from __future__ import annotations

from datetime import date

from app.services.open_tasks import due_info
from tests.test_contributions import team  # noqa: F401


def test_437_team_notations():
    t = date(2026, 12, 10)
    cases = {"(12/13)": "2026-12-13", "(~12/13)": "2026-12-13", "(12월)": "2026-12-31", "(26.12월)": "2026-12-31",
             "(12/말)": "2026-12-31", "(12/중)": "2026-12-20", "(12/초)": "2026-12-10", "(27년)": "2027-12-31",
             "(~12월)": "2026-12-31", "(1/초)": "2027-01-10", "(2월)": "2027-02-28"}
    for text, want in cases.items():
        info = due_info(f"자료 정리 {text}", t)
        assert info and info["due"] == want and info["certain"], text
    assert due_info("회의 12/10", t) == {"due": "2026-12-10", "certain": False, "label": "12/10"}
    assert due_info("3/4 분기 계획 (12/20)", t)["due"] == "2026-12-20"
    assert due_info("3/4 분기 (기한 없음)", t) is None
    assert due_info("메모(참고)", t) is None


def test_437_confirm_or_none_estimated_due(team):  # noqa: F811
    owner, member, pid = team["owner"], team["member"], team["shared"]
    entry = member.post(f"/api/projects/{pid}/entries", json={"date": "2026-10-19", "title": "할 일",
                                                             "body": "- [ ] 회의 준비 10/25\n- [ ] 3/4 분기 계획\n- [ ] 팀 표기 (11/말)"}).json()
    tasks = {t["text"]: t for t in member.get("/api/projects/my-work").json()["tasks"]}
    assert tasks["팀 표기 (11/말)"]["due"] == "2026-11-30" and tasks["팀 표기 (11/말)"]["due_certain"]
    guess = tasks["회의 준비 10/25"]
    assert guess["due_certain"] is False
    url = f"/api/projects/{pid}/tasks/due"
    assert member.post(url, json={"entry_id": entry["id"], "line": guess["line"], "text": guess["text"], "action": "confirm"}).status_code == 200
    q = tasks["3/4 분기 계획"]
    assert member.post(url, json={"entry_id": entry["id"], "line": q["line"], "text": q["text"], "action": "none"}).status_code == 200
    body = owner.get(f"/api/entries/{entry['id']}").json()["body"]
    assert "- [ ] 회의 준비 10/25 (10/25)" in body and "- [ ] 3/4 분기 계획 (기한 없음)" in body
    tasks = {t["text"]: t for t in member.get("/api/projects/my-work").json()["tasks"]}
    assert tasks["회의 준비 10/25 (10/25)"]["due_certain"] and tasks["3/4 분기 계획 (기한 없음)"]["due"] is None
    assert member.post(url, json={"entry_id": entry["id"], "line": 0, "text": "다른 글 10/30", "action": "confirm"}).status_code == 409


def test_438_notices_split_paging_search(team):  # noqa: F811
    owner = team["owner"]
    for i in range(25):
        owner.post("/api/notices", json={"kind": "공지", "title": f"지난 공지 {i:02d}", "date": f"2026-0{1 + i % 8}-0{1 + i % 9}"})
    owner.post("/api/notices", json={"kind": "공지", "title": "게시 중 공지", "date": "2026-10-18"})
    owner.post("/api/notices", json={"kind": "일정", "title": "예약 일정", "date": "2026-12-20"})
    first = owner.get("/api/notices").json()
    assert {i["title"] for i in first["items"]} == {"게시 중 공지", "예약 일정"}
    assert first["past_total"] == 25 and len(first["past"]) == 20 and first["past_years"] == ["2026"]
    more = owner.get("/api/notices", params={"offset": 20}).json()
    assert len(more["past"]) == 5
    found = owner.get("/api/notices", params={"q": "공지 07"}).json()
    assert [p["title"] for p in found["past"]] == ["지난 공지 07"] and found["items"] == []
