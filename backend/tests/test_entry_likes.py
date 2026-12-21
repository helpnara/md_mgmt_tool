"""514 B3 · B4 — 메모마다 답글 · 일지 · 메모에 👍 (느린 가족 TODO 38 · 70 · 72 · 74 를 들여옴).

* B3 — 답은 자기가 답한 메모 바로 아래(그 메모의 앞선 답들 뒤). 답할 메모 = 답이 하나도 없는 메모. 답이 달린 메모를 지우면 답도 함께.
* B4 — 👍 는 고침이 아니다(updated_at 그대로 · 쓰기 기록에 없음). 쓴 사람 말고 누가 메모에 👍 를 누르면 답할 메모에서 빠진다.
  팀장 쪽 · 팀원은 누르고, 읽기 전용은 못 누른다. 팀원 홈 "내 일에 온 반응" 에 남이 누른 👍 가 뜬다.
"""
from __future__ import annotations

import re

from app.config import get_settings
from app.vault import markdown as md

from .test_members import team  # noqa: F401  (픽스처)


def _entry(client, author="권경락"):
    client.put("/api/settings", json={"author": author})
    project = client.post("/api/projects", json={"title": "좋아요 시험", "status": "in_progress"}).json()
    entry = client.post(f"/api/projects/{project['id']}/entries", json={"title": "측정 조건", "body": "## 내용\n\n측정함"}).json()
    return project, entry


def _memo_key(entry, nth=-1):
    line = [l for l in entry["body"].splitlines() if l.startswith("> 💬")][nth]
    found = re.match(r"^> 💬 \*\*팀장 메모\*\* \((\d{4}-\d{2}-\d{2}) · ([^)]*)\) ?(.*)$", line)
    return f"{found.group(1)}|{found.group(2).strip()}|{found.group(3).strip()}"


def _pending(project_id):
    from app.db import connect
    from app.services import entry_memos

    conn = connect()
    try:
        return entry_memos.pending(conn, [project_id])
    finally:
        conn.close()


# ── B3 메모마다 답글 ─────────────────────────────────────────────────────────
def test_each_memo_gets_its_own_answers(client):
    project, entry = _entry(client)
    eid = entry["id"]
    client.post(f"/api/entries/{eid}/memo", json={"text": "첫 질문"})
    client.post(f"/api/entries/{eid}/memo", json={"text": "둘째 질문"})
    # 둘 다 답할 메모 — 메모마다 한 줄, 차례(index)와 함께
    assert [(m["memo"], m["index"]) for m in _pending(project["id"])] == [("첫 질문", 0), ("둘째 질문", 1)]
    # 앞 메모에 답한다 — 그 메모 바로 아래에 붙는다
    body = client.post(f"/api/entries/{eid}/memo/0/answer", json={"text": "첫 답", "expect": "첫 질문"}).json()["body"]
    lines = [l for l in body.splitlines() if l.startswith("> ")]
    assert [l.split(") ", 1)[1] for l in lines] == ["첫 질문", "첫 답", "둘째 질문"]
    assert lines[1].startswith("> ↳ **답**")
    assert [m["memo"] for m in _pending(project["id"])] == ["둘째 질문"]
    # 같은 메모에 또 답하면 그 메모의 앞선 답 뒤에
    body = client.post(f"/api/entries/{eid}/memo/0/answer", json={"text": "덧붙임"}).json()["body"]
    lines = [l.split(") ", 1)[1] for l in body.splitlines() if l.startswith("> ")]
    assert lines == ["첫 질문", "첫 답", "덧붙임", "둘째 질문"]
    # 답 줄을 가리키면 그 답이 달린 메모에 잇는다
    body = client.post(f"/api/entries/{eid}/memo/1/answer", json={"text": "셋째 답"}).json()["body"]
    lines = [l.split(") ", 1)[1] for l in body.splitlines() if l.startswith("> ")]
    assert lines == ["첫 질문", "첫 답", "덧붙임", "셋째 답", "둘째 질문"]
    # 화면이 본 글과 다르면 409 · 없는 차례 409 · 없는 일지 404
    assert client.post(f"/api/entries/{eid}/memo/4/answer", json={"text": "x", "expect": "옛 글"}).status_code == 409
    assert client.post(f"/api/entries/{eid}/memo/99/answer", json={"text": "x"}).status_code == 409
    assert client.post("/api/entries/99999/memo/0/answer", json={"text": "x"}).status_code == 404
    # 옛 [답하기] 끝점은 답이 없는 가장 나중 메모에
    body = client.post(f"/api/entries/{eid}/memo/answer", json={"text": "둘째 답"}).json()["body"]
    assert body.rstrip().endswith("둘째 답")
    assert _pending(project["id"]) == []


def test_deleting_a_memo_takes_its_answers(client):
    project, entry = _entry(client)
    eid = entry["id"]
    client.post(f"/api/entries/{eid}/memo", json={"text": "첫 질문"})
    client.post(f"/api/entries/{eid}/memo", json={"text": "둘째 질문"})
    client.post(f"/api/entries/{eid}/memo/0/answer", json={"text": "첫 답"})
    client.post(f"/api/entries/{eid}/memo/0/answer", json={"text": "또 답"})
    body = client.delete(f"/api/entries/{eid}/memo/0", params={"expect": "첫 질문"}).json()["body"]
    assert "첫 질문" not in body and "첫 답" not in body and "또 답" not in body
    assert "둘째 질문" in body and body.startswith("## 내용")
    assert [m["memo"] for m in _pending(project["id"])] == ["둘째 질문"]


def test_member_answers_any_memo_on_own_project(team):
    owner, member = team["owner"], team["member"]
    entry = owner.post(f"/api/projects/{team['mine']}/entries", json={"title": "측정", "body": "본문"}).json()
    other = owner.post(f"/api/projects/{team['theirs']}/entries", json={"title": "남의 것", "body": "x"}).json()
    owner.post(f"/api/entries/{entry['id']}/memo", json={"text": "첫 질문"})
    owner.post(f"/api/entries/{entry['id']}/memo", json={"text": "둘째 질문"})
    owner.post(f"/api/entries/{other['id']}/memo", json={"text": "?"})
    memos = member.get("/api/projects/my-work").json()["memos_open"]
    assert [(m["memo"], m["index"]) for m in memos] == [("첫 질문", 0), ("둘째 질문", 1)]
    # 담당 과제 일지면 앞 메모에도 답한다 · 남의 과제는 403
    done = member.post(f"/api/entries/{entry['id']}/memo/0/answer", json={"text": "25도", "expect": "첫 질문"})
    assert done.status_code == 200, done.text
    assert "↳ **답** (" in done.json()["body"] and "· 가팀원) 25도" in done.json()["body"]
    assert member.post(f"/api/entries/{other['id']}/memo/0/answer", json={"text": "답"}).status_code == 403
    assert [m["memo"] for m in member.get("/api/projects/my-work").json()["memos_open"]] == ["둘째 질문"]
    # 팀원은 팀장 메모를 지우지 못한다(답이 달렸든 아니든) — 자기 답만
    assert member.delete(f"/api/entries/{entry['id']}/memo/0").status_code == 403
    assert member.delete(f"/api/entries/{entry['id']}/memo/1").status_code == 200


# ── B4 👍 ───────────────────────────────────────────────────────────────────
def test_like_and_unlike_an_entry_does_not_touch_updated_at(client):
    _, entry = _entry(client)
    client.put("/api/settings", json={"author": "김연지"})
    done = client.post(f"/api/entries/{entry['id']}/like", json={"on": True})
    assert done.status_code == 200, done.text
    data = done.json()
    assert [p["name"] for p in data["likes"]] == ["김연지"]
    assert data["updated_at"] == entry["updated_at"]          # 고침이 아니다
    again = client.post(f"/api/entries/{entry['id']}/like", json={"on": True}).json()
    assert [p["name"] for p in again["likes"]] == ["김연지"]   # 또 눌러도 한 번
    off = client.post(f"/api/entries/{entry['id']}/like", json={"on": False}).json()
    assert off["likes"] == []


def test_two_people_do_not_erase_each_other(client):
    _, entry = _entry(client)
    for name in ("김연지", "권현수"):
        client.put("/api/settings", json={"author": name})
        client.post(f"/api/entries/{entry['id']}/like", json={"on": True})
    data = client.get(f"/api/entries/{entry['id']}").json()
    assert sorted(p["name"] for p in data["likes"]) == ["권현수", "김연지"]
    client.post("/api/reindex")   # 파일에 남는다 — 색인을 새로 만들어도 그대로
    assert sorted(p["name"] for p in client.get(f"/api/entries/{entry['id']}").json()["likes"]) == ["권현수", "김연지"]


def test_an_editor_left_open_is_not_a_conflict(client):
    _, entry = _entry(client)
    client.put("/api/settings", json={"author": "김연지"})
    client.post(f"/api/entries/{entry['id']}/like", json={"on": True})
    client.put("/api/settings", json={"author": "권경락"})
    saved = client.patch(f"/api/entries/{entry['id']}", json={"body": "## 내용\n\n측정함 — 고침", "base_updated_at": entry["updated_at"]})
    assert saved.status_code == 200, saved.text
    assert [p["name"] for p in client.get(f"/api/entries/{entry['id']}").json()["likes"]] == ["김연지"]


def test_memo_like_by_someone_else_closes_the_open_memo(client):
    project, entry = _entry(client, author="권경락")
    client.put("/api/settings", json={"author": "김연지"})
    with_memo = client.post(f"/api/entries/{entry['id']}/memo", json={"text": "측정 온도는?"}).json()
    key = _memo_key(with_memo)
    # 쓴 사람이 자기 메모에 누른 것은 답으로 치지 않는다
    client.post(f"/api/entries/{entry['id']}/like", json={"on": True, "memo": key})
    assert len(_pending(project["id"])) == 1
    client.put("/api/settings", json={"author": "권경락"})
    data = client.post(f"/api/entries/{entry['id']}/like", json={"on": True, "memo": key}).json()
    assert sorted(p["name"] for p in data["memo_likes"][key]) == ["권경락", "김연지"]
    assert _pending(project["id"]) == []
    assert "측정 온도는?" in data["body"]                     # 메모 줄은 그대로


def test_like_on_a_removed_memo_is_409_and_unknown_entry_404(client):
    _, entry = _entry(client)
    assert client.post(f"/api/entries/{entry['id']}/like", json={"on": True, "memo": "2026-01-01|없는사람|없는 메모"}).status_code == 409
    assert client.post("/api/entries/99999/like", json={"on": True}).status_code == 404


def test_likes_live_in_the_entry_file(client):
    _, entry = _entry(client)
    client.put("/api/settings", json={"author": "김연지"})
    client.post(f"/api/entries/{entry['id']}/like", json={"on": True})
    files = [p for p in (get_settings().vault_dir / "projects").rglob("*.md") if "logs" in p.parts and p.is_file()]
    meta = md.load(files[0]).meta
    assert [p["name"] for p in meta["likes"]] == ["김연지"]


def test_member_likes_any_entry_viewer_cannot_and_member_sees_it(team):
    owner, member, viewer = team["owner"], team["member"], team["viewer"]
    owner.put("/api/settings", json={"author": "팀장님"})
    other = owner.post(f"/api/projects/{team['theirs']}/entries", json={"title": "남의 과제 일지", "body": "x"}).json()
    from datetime import datetime, timedelta

    from app.services import edits as edits_service

    def written():
        return len(edits_service._lines(datetime.now() - timedelta(days=1)))

    before = written()
    # 팀원은 담당이 아닌 과제의 일지에도 👍 — 이름은 그 사람
    done = member.post(f"/api/entries/{other['id']}/like", json={"on": True})
    assert done.status_code == 200, done.text
    assert [p["name"] for p in done.json()["likes"]] == ["가팀원"]
    # 읽기 전용은 못 누른다
    assert viewer.post(f"/api/entries/{other['id']}/like", json={"on": True}).status_code == 403
    owner.post(f"/api/entries/{other['id']}/like", json={"on": True})
    assert written() == before   # 👍 는 쓰기 기록에 남지 않는다(팀원 · 팀장 모두)
    # 팀원이 쓴 일지 · 답에 팀장이 👍 → 팀원 홈 "내 일에 온 반응"
    mine = member.post(f"/api/projects/{team['mine']}/entries", json={"title": "내 일지", "body": "본문"}).json()
    owner.post(f"/api/entries/{mine['id']}/memo", json={"text": "질문"})
    answered = member.post(f"/api/entries/{mine['id']}/memo/0/answer", json={"text": "내 답"}).json()
    owner.post(f"/api/entries/{mine['id']}/like", json={"on": True})
    answer_line = [l for l in answered["body"].splitlines() if l.startswith("> ↳")][0]
    found = re.match(r"^> ↳ \*\*답\*\* \((\d{4}-\d{2}-\d{2}) · ([^)]*)\) ?(.*)$", answer_line)
    key = f"{found.group(1)}|{found.group(2)}|{found.group(3)}"
    assert owner.post(f"/api/entries/{mine['id']}/like", json={"on": True, "memo": key}).status_code == 200
    member.post(f"/api/entries/{mine['id']}/like", json={"on": True})   # 내가 누른 것은 반응이 아니다
    likes = member.get("/api/projects/my-work").json()["reactions"]["likes"]
    assert sorted((item["entry_title"], item["memo"] or "", tuple(item["names"])) for item in likes) == [
        ("내 일지", "", ("팀장님",)), ("내 일지", "내 답", ("팀장님",))]
