"""535 — 다른 과제를 번호로만 가리키던 곳에 과제명도 함께."""


def test_linked_projects_carry_their_title(client):
    intake = client.post("/api/intakes", json={"title": "요청 일정 예측", "leader": "홍길동"}).json()
    done = client.post(f"/api/intakes/{intake['id']}/promote", json={"title": "승격한 과제"})
    assert done.status_code in (200, 201), done.text
    pid = done.json()["project_id"]
    row = next(item for item in client.get("/api/intakes", params={"scope": "all", "status": "started"}).json()["items"] if item["id"] == intake["id"])
    assert (row["project_id"], row["project_title"]) == (pid, "승격한 과제")
    hit = next(item for item in client.get("/api/search", params={"q": "예측"}).json()["intakes"] if item["id"] == intake["id"])
    assert (hit["project_id"], hit["project_title"]) == (pid, "승격한 과제")


def test_carried_tasks_carry_the_title_of_the_previous_stage(client):
    first = client.post("/api/projects", json={"title": "1단계 수집"}).json()["id"]
    client.post(f"/api/projects/{first}/entries", json={"date": "2026-09-01", "title": "t", "body": "- [ ] 남은 확인"})
    client.post("/api/projects", json={"title": "2단계", "predecessors": [first]})
    client.patch(f"/api/projects/{first}", json={"status": "done"})
    import sqlite3
    from app.config import get_settings
    from app.db import connect
    from app.services import open_tasks
    import inspect

    fn = next(f for name, f in inspect.getmembers(open_tasks, inspect.isfunction) if "by_project" in inspect.getsource(f) and "linked" in inspect.getsource(f))
    with connect() as conn:
        items = [item for item in fn(conn)["items"] if item.get("from_project")]
    assert [(item["from_project"], item["from_title"]) for item in items] == [(first, "1단계 수집")]
