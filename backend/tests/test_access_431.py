"""431 — 역할별 정보 접근 전수 점검에서 바로잡은 것."""
from __future__ import annotations

from tests.test_contributions import team  # noqa: F401 — 팀장(서버 PC) · 팀원(가팀원) · 읽기 셋


def test_raw_project_documents_only_for_managers(team):  # noqa: F811
    owner, member, viewer, pid = team["owner"], team["member"], team["viewer"], team["shared"]
    owner.put(f"/api/projects/{pid}/contributions/나팀원", json={"praise": "남에게 안 보일 한 줄"})
    dir_name = owner.get(f"/api/projects/{pid}").json()["dir_name"]
    assert owner.get(f"/files/{dir_name}/index.md").status_code == 200
    for client in (member, viewer):
        response = client.get(f"/files/{dir_name}/index.md")
        assert response.status_code == 403 and "남에게 안 보일" not in response.text
    # 첨부(assets/)는 그대로 열린다
    up = owner.post(f"/api/projects/{pid}/attachments", files={"file": ("메모.md", b"# note", "text/markdown")}).json()
    assert member.get(f"/files/{dir_name}/{up['rel_path']}").status_code == 200


def test_report_attachments_and_frozen(team):  # noqa: F811
    from app.db import connect

    owner, member, pid = team["owner"], team["member"], team["shared"]
    draft = owner.post(f"/api/projects/{pid}/reports/draft", json={"report_date": "2026-10-20"}).json()
    up = owner.post(f"/api/projects/{pid}/attachments", files={"file": ("자료.xlsx", b"x", "application/octet-stream")}).json()
    conn = connect()
    conn.execute("UPDATE attachment SET report_id = ? WHERE id = ?", (draft["id"], up["id"]))
    conn.commit()
    conn.close()
    assert member.delete(f"/api/attachments/{up['id']}").status_code == 403        # 보고 자료는 팀장만
    assert owner.post(f"/api/reports/{draft['id']}/freeze").status_code == 200
    assert owner.delete(f"/api/attachments/{up['id']}").status_code == 409         # 확정 보고 자료는 누구도


def test_member_cannot_touch_leader_memo_lines(team):  # noqa: F811
    owner, member, pid = team["owner"], team["member"], team["shared"]
    entry = member.post(f"/api/projects/{pid}/entries", json={"date": "2026-10-19", "title": "내 일지", "body": "본문"}).json()
    assert owner.post(f"/api/entries/{entry['id']}/memo", json={"text": "센서 교체 주기는?"}).status_code == 200
    body = owner.get(f"/api/entries/{entry['id']}").json()["body"]
    assert member.patch(f"/api/entries/{entry['id']}", json={"body": "본문만 남김"}).status_code == 403
    assert member.patch(f"/api/entries/{entry['id']}", json={"body": body.replace("센서 교체 주기는?", "바꾼 질문")}).status_code == 403
    assert member.patch(f"/api/entries/{entry['id']}", json={"body": body + "\n\n덧붙임"}).status_code == 200
    fake = "> 💬 **팀장 메모** (2026-10-20 · 팀장) 꾸민 메모"
    assert member.post(f"/api/projects/{pid}/entries", json={"date": "2026-10-20", "title": "가짜", "body": fake}).status_code == 403


def test_left_reason_hidden_from_viewer_and_client_errors_from_member(team):  # noqa: F811
    owner, member, viewer = team["owner"], team["member"], team["viewer"]
    people = owner.get("/api/people").json()["people"]
    for person in people:
        if person["name"] == "나팀원":
            person.update({"left_on": "2026-09-30", "left_reason": "전배"})
    assert owner.put("/api/people", json={"people": people}).status_code == 200
    left_v = viewer.get("/api/meta").json()["people_left"]
    assert left_v and all("left_reason" not in p and "left_on" not in p for p in left_v)
    left_m = member.get("/api/meta").json()["people_left"]
    assert left_m[0].get("left_reason") == "전배"
    rows = viewer.get("/api/activities/summary").json()["people"]
    assert all(not r.get("left_reason") and not r.get("left_on") for r in rows)
    # 면담 표에만 있는 이름은 읽기 전용에 서지 않는다
    owner.post("/api/meetings", json={"person": "명부밖사람", "date": "2026-10-01", "summary": "면담"})
    assert "명부밖사람" not in [r["name"] for r in viewer.get("/api/activities/summary").json()["people"]]
    assert "명부밖사람" in [r["name"] for r in owner.get("/api/activities/summary").json()["people"]]
    # 화면 오류 기록 — 팀원 PC 는 받고 읽기 전용은 막는다
    payload = {"screen": "home", "kind": "TypeError", "message": "x"}
    assert member.post("/api/errors/client", json=payload).status_code == 204
    assert viewer.post("/api/errors/client", json=payload).status_code == 403


def test_leader_pc_does_not_get_server_paths(team, tmp_path):  # noqa: F811
    from fastapi.testclient import TestClient

    from app.main import app

    owner = team["owner"]
    people = owner.get("/api/people").json()["people"]
    for person in people:
        if person["name"] == "팀장":
            person["ips"] = ["10.0.0.7"]
    assert owner.put("/api/people", json=people and {"people": people}).status_code == 200
    backup = tmp_path / "bk"
    backup.mkdir()
    assert owner.put("/api/settings", json={"backup_dir": str(backup)}).status_code == 200
    with TestClient(app, client=("10.0.0.7", 51104)) as leader:
        assert leader.get("/api/health").json()["vault"] == ""
        assert leader.get("/api/settings").json()["backup_dir"] == ""
        assert str(backup) not in leader.get("/api/settings/backup/status").text
        # 빈 칸을 그대로 실어 보내도 지워지거나 막히지 않는다
        saved = leader.put("/api/settings", json={"backup_dir": "", "intake_stale_days": 10})
        assert saved.status_code == 200 and saved.json()["backup_dir"] == ""
    assert owner.get("/api/settings").json()["backup_dir"] == str(backup)
