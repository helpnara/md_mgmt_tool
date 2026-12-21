"""514 B2(느린 가족 76 벤치마킹) — "팀원이 고친 것" 을 눌러도 그 일지로 못 가던 것.

일지 번호(`entry.id`)는 색인이 매기는 번호다. 다른 과제로 옮기면 새 번호를 받고, 색인을 통째로 다시 만들면 다시 매겨지고,
지운 일지의 번호는 다음 일지가 다시 받기도 한다. 쓰기 기록은 그 번호만 남겨 옛 과제 · 없는 일지 · 엉뚱한 일지로 이어졌다.
이제 기록에 일지의 **바뀌지 않는 표**(만든 시각 · 쓴 사람)를 함께 남기고, 홈에 보일 때 지금 자리를 다시 찾는다.
"""
from __future__ import annotations

import json
import time

from app import clock
from app.config import get_settings
from app.db import connect
from app.services import edits


def _news(action: str | None = None) -> list[dict]:
    conn = connect()
    try:
        items = edits.recent(conn, days=7, role=None)
    finally:
        conn.close()
    return [item for item in items if action is None or item["action"] == action]


def _setup(client):
    client.put("/api/settings", json={"author": "김연지"})
    a = client.post("/api/projects", json={"title": "전극봉 원단위", "status": "in_progress"}).json()["id"]
    b = client.post("/api/projects", json={"title": "가열로 연소", "status": "in_progress"}).json()["id"]
    return a, b


def _new_entry(client, project, title, body="## 내용\n\n적음"):
    made = client.post(f"/api/projects/{project}/entries", json={"title": title, "body": body})
    assert made.status_code == 201, made.text
    return made.json()


def _edit(client, entry, body):
    done = client.patch(f"/api/entries/{entry['id']}", json={"body": body, "base_updated_at": entry["updated_at"]})
    assert done.status_code == 200, done.text
    return done.json()


def test_moved_entry_news_follows_it_to_the_new_project(client):
    a, b = _setup(client)
    entry = _new_entry(client, a, "측정 결과")
    entry = _edit(client, entry, "## 내용\n\n측정 고침")
    assert client.post(f"/api/entries/{entry['id']}/memo", json={"text": "재측정은 언제?"}).status_code == 200
    keys_before = {item["action"]: item["key"] for item in _news()}
    moved = client.post(f"/api/entries/{entry['id']}/move", json={"project_id": b})
    assert moved.status_code == 200, moved.text
    new_id = moved.json()["id"]
    news = _news()
    for action in ("진행일지 수정",):
        item = next(item for item in news if item["action"] == action)
        assert item["project_id"] == b and item["entry_id"] == new_id and item["gone"] is False, (action, item)
        assert item["moved_from"] == a, (action, item)                       # 옮겨 온 곳을 알린다
    for action, key in keys_before.items():                                     # 본 것 표시는 그대로(다시 "새 소식" 이 아님)
        assert next(item for item in news if item["action"] == action)["key"] == key


def test_deleted_entry_news_says_gone(client):
    a, _ = _setup(client)
    entry = _new_entry(client, a, "버릴 일지")
    _edit(client, entry, "## 내용\n\n고침")
    assert client.delete(f"/api/entries/{entry['id']}").status_code == 204
    for action in ("진행일지 수정", "진행일지 삭제"):
        item = next(item for item in _news() if item["action"] == action)
        assert item["gone"] is True and item["entry_id"] is None and item["project_id"] == a, (action, item)


def test_a_reused_number_does_not_lead_to_someone_elses_entry(client):
    a, _ = _setup(client)
    _new_entry(client, a, "먼저 쓴 일지")
    time.sleep(1.1)
    doomed = _new_entry(client, a, "지울 일지")
    _edit(client, doomed, "## 내용\n\n고침")
    assert client.delete(f"/api/entries/{doomed['id']}").status_code == 204
    time.sleep(1.1)
    reborn = _new_entry(client, a, "새로 쓴 일지")
    assert reborn["id"] == doomed["id"]                     # 색인이 그 번호를 다시 준다 — 엇나감의 씨앗
    edited = next(item for item in _news("진행일지 수정"))
    assert edited["gone"] is True and edited["entry_id"] is None


def test_news_survives_renumbered_index(client):
    a, _ = _setup(client)
    entry = _new_entry(client, a, "번호가 바뀔 일지")
    _edit(client, entry, "## 내용\n\n고침")
    conn = connect()
    try:
        conn.execute("UPDATE entry SET id = id + 500")
        conn.commit()
    finally:
        conn.close()
    item = next(item for item in _news("진행일지 수정"))
    assert item["entry_id"] == entry["id"] + 500 and item["gone"] is False


def test_old_lines_without_a_ref_still_work(client):
    a, _ = _setup(client)
    entry = _new_entry(client, a, "옛 기록의 일지")
    path = get_settings().logs_dir / f"edits-{clock.now().strftime('%Y-%m')}.jsonl"
    path.write_text(path.read_text(encoding="utf-8") + json.dumps({
        "at": clock.now().isoformat(timespec="seconds"), "name": "가팀원", "role": "member", "action": "메모 남기기",
        "project_id": a, "entry_id": entry["id"], "real": "", "base": ""}, ensure_ascii=False) + "\n", encoding="utf-8")
    item = next(item for item in _news("메모 남기기"))
    assert item["entry_id"] == entry["id"] and item["gone"] is False


def test_place_says_where_an_entry_lives_without_404(client):
    a, b = _setup(client)
    entry = _new_entry(client, a, "자리 묻기")
    assert client.get(f"/api/entries/{entry['id']}/place").json() == {"id": entry["id"], "project_id": a}
    moved = client.post(f"/api/entries/{entry['id']}/move", json={"project_id": b}).json()
    assert client.get(f"/api/entries/{moved['id']}/place").json() == {"id": moved["id"], "project_id": b}
    assert client.delete(f"/api/entries/{moved['id']}").status_code == 204
    gone = client.get(f"/api/entries/{moved['id']}/place")
    assert gone.status_code == 200 and gone.json() == {"id": None, "project_id": None}
