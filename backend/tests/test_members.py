"""팀원도 자기 과제를 고치게 — 등록한 IP 로 사람을 알아본다 (TODO 233).

세 사람으로 같은 요청을 보내 본다 — 팀장(서버 PC 안 127.0.0.1) · 팀원(명부에 등록한 10.0.0.5) · 읽기(등록 안 한 10.0.0.9).
"""
from __future__ import annotations

import io

import pytest
from fastapi.testclient import TestClient

from app.config import get_settings

MEMBER_IP = "10.0.0.5"


@pytest.fixture()
def team(tmp_path, monkeypatch):
    monkeypatch.setenv("MD_MGMT_VAULT", str(tmp_path / "vault"))
    monkeypatch.setenv("MD_MGMT_SHARE", "1")
    get_settings.cache_clear()
    from app import readcache, share, who

    monkeypatch.setattr(share, "_today", {"date": None, "ips": set(), "requests": 0})
    monkeypatch.setattr(share, "_seen", {})
    who.forget()
    from app.main import app

    with TestClient(app, client=("127.0.0.1", 51001)) as owner, \
            TestClient(app, client=(MEMBER_IP, 51002)) as member, \
            TestClient(app, client=("10.0.0.9", 51003)) as viewer:
        assert owner.put("/api/people", json={"people": [
            {"name": "가팀원", "ips": [MEMBER_IP]}, {"name": "나팀원"}]}).status_code == 200
        mine = owner.post("/api/projects", json={"title": "가팀원 과제", "owners": ["가팀원"], "status": "in_progress"}).json()
        theirs = owner.post("/api/projects", json={"title": "나팀원 과제", "owners": ["나팀원"], "status": "in_progress"}).json()
        readcache.bump()
        yield {"owner": owner, "member": member, "viewer": viewer, "mine": mine["id"], "theirs": theirs["id"]}
    who.forget()
    get_settings.cache_clear()


def test_ip_rules_in_the_roster(team):
    owner = team["owner"]
    # 한 IP 에 두 사람은 안 된다 — 공용 PC 가 잘못 등록되지 않게
    bad = owner.put("/api/people", json={"people": [{"name": "가팀원", "ips": [MEMBER_IP]}, {"name": "나팀원", "ips": [MEMBER_IP]}]})
    assert bad.status_code == 400 and "두 사람" in bad.json()["detail"]
    # 서버 PC 자신의 주소 · 모양이 아닌 것
    assert owner.put("/api/people", json={"people": [{"name": "가팀원", "ips": ["127.0.0.1"]}]}).status_code == 400
    assert owner.put("/api/people", json={"people": [{"name": "가팀원", "ips": ["10.0.0.999"]}]}).status_code == 400
    # 한 모양으로 적힌다 · IP 칸을 보내지 않으면 지금 값을 물려준다
    assert owner.put("/api/people", json={"people": [{"name": "가팀원", "ips": ["::ffff:10.0.0.5"]}, {"name": "나팀원"}]}).status_code == 200
    assert owner.put("/api/people", json={"people": [{"name": "가팀원"}, {"name": "나팀원"}]}).status_code == 200
    people = {p["name"]: p for p in owner.get("/api/people").json()["people"]}
    assert people["가팀원"]["ips"] == [MEMBER_IP]


def test_who_am_i(team):
    me = team["member"].get("/api/me").json()
    assert me == {"role": "member", "name": "가팀원", "projects": [team["mine"]], "joined": [], "intakes": [], "ip": MEMBER_IP, "share": True,
                  "author": "가팀원"}   # 514 B4 — 메모 · 👍 가 남는 이름
    assert team["viewer"].get("/api/me").json()["role"] == "viewer"
    assert team["viewer"].get("/api/me").json()["author"] == ""
    assert team["owner"].get("/api/me").json()["role"] == "owner"
    # 팀원도 화면 전체로는 읽기 전용이다 — 담당 과제에서만 단추가 선다
    assert team["member"].get("/api/meta").json()["readonly"] is True


def test_member_writes_entries_only_on_own_project_and_is_the_author(team):
    member, viewer, owner = team["member"], team["viewer"], team["owner"]
    made = member.post(f"/api/projects/{team['mine']}/entries", json={"title": "내가 쓴 기록", "body": "본문", "author": "팀장"})
    assert made.status_code == 201, made.text
    assert made.json()["author"] == "가팀원"  # 화면이 보낸 작성자가 아니라 그 사람
    other = member.post(f"/api/projects/{team['theirs']}/entries", json={"title": "남의 과제"})
    assert other.status_code == 403 and "담당 과제만" in other.json()["detail"]
    assert viewer.post(f"/api/projects/{team['mine']}/entries", json={"title": "읽기"}).status_code == 403
    # 고치기 · 지우기는 본인이 쓴 것만
    entry_id = made.json()["id"]
    assert member.patch(f"/api/entries/{entry_id}", json={"body": "고침"}).status_code == 200
    by_owner = owner.post(f"/api/projects/{team['mine']}/entries", json={"title": "팀장이 쓴 기록", "author": "팀장"}).json()
    denied = member.patch(f"/api/entries/{by_owner['id']}", json={"body": "남의 것"})
    assert denied.status_code == 403 and "남이 쓴" in denied.json()["detail"]
    assert member.delete(f"/api/entries/{by_owner['id']}").status_code == 403
    assert member.delete(f"/api/entries/{entry_id}").status_code == 204


def test_member_edits_overview_body_but_not_fields(team):
    member = team["member"]
    assert member.patch(f"/api/projects/{team['mine']}", json={"body": "## 배경\n\n팀원이 고친 개요\n"}).status_code == 200
    denied = member.patch(f"/api/projects/{team['mine']}", json={"status": "done"})
    assert denied.status_code == 403 and "개요 본문만" in denied.json()["detail"]
    for fields in ({"owners": ["가팀원", "나팀원"]}, {"effect_expected": 9.9}, {"due_date": "2026-12-31"}):
        assert member.patch(f"/api/projects/{team['mine']}", json=fields).status_code == 403, fields
    assert member.patch(f"/api/projects/{team['theirs']}", json={"body": "남의 과제"}).status_code == 403


def test_member_cannot_do_the_leaders_work(team):
    member = team["member"]
    for method, path, body in [
        ("post", "/api/projects", {"title": "새 과제"}),
        ("post", f"/api/projects/{team['mine']}/reports/draft", {}),
        ("post", "/api/activities", {"person": "가팀원", "date": "2026-10-01", "title": "교육"}),
        ("post", "/api/meetings", {"person": "가팀원", "date": "2026-10-01"}),
        ("put", "/api/settings", {"author": "가팀원"}),
        ("put", "/api/people", {"people": []}),
        ("post", f"/api/projects/{team['mine']}/archive", None),
        ("post", "/api/reindex", None),
    ]:
        response = getattr(member, method)(path, json=body) if body is not None else getattr(member, method)(path)
        assert response.status_code == 403, (method, path, response.status_code)
    for path in ["/api/settings", "/api/people", "/api/trash", "/api/backup", "/api/edits/recent", "/api/errors"]:
        assert member.get(path).status_code == 403, path


def test_member_attaches_to_own_entry(team):
    member = team["member"]
    entry = member.post(f"/api/projects/{team['mine']}/entries", json={"title": "첨부 기록"}).json()
    png = (b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x06\x00\x00\x00\x1f\x15\xc4\x89"
           b"\x00\x00\x00\rIDATx\x9cc\xf8\x0f\x00\x00\x01\x01\x00\x05\x18\xd8N\x00\x00\x00\x00IEND\xaeB`\x82")
    up = member.post(f"/api/entries/{entry['id']}/attachments", files={"file": ("사진.png", io.BytesIO(png), "image/png")})
    assert up.status_code == 201, up.text
    assert member.delete(f"/api/attachments/{up.json()['id']}").status_code == 204


def test_drafts_are_kept_per_person(team):
    member, owner = team["member"], team["owner"]
    key = f"overview:{team['mine']}"
    assert member.put(f"/api/drafts/{key}", json={"content": "팀원이 쓰다 만 글"}).status_code == 200
    assert owner.put(f"/api/drafts/{key}", json={"content": "팀장이 쓰다 만 글"}).status_code == 200
    assert member.get(f"/api/drafts/{key}").json()["content"] == "팀원이 쓰다 만 글"
    assert owner.get(f"/api/drafts/{key}").json()["content"] == "팀장이 쓰다 만 글"
    assert len(owner.get("/api/drafts").json()["items"]) == 1
    assert len(member.get("/api/drafts").json()["items"]) == 1
    assert team["viewer"].get("/api/drafts").status_code == 403


def test_member_sees_only_own_meetings(team):
    owner, member, viewer = team["owner"], team["member"], team["viewer"]
    for person in ("가팀원", "나팀원"):
        made = owner.post("/api/meetings", json={"person": person, "date": "2026-09-15", "summary": f"{person} 면담",
                                                 "followups": [{"text": f"{person} 할 일", "done": None}]})
        assert made.status_code == 201, made.text
    mine = member.get("/api/meetings").json()
    assert [item["person"] for item in mine["items"]] == ["가팀원"]
    assert [item["person"] for item in mine["open_followups"]] == ["가팀원"]
    # 다른 사람을 물어도 자기 것만
    assert [item["person"] for item in member.get("/api/meetings?person=나팀원").json()["items"]] == ["가팀원"]
    assert viewer.get("/api/meetings").json() == {"items": [], "open_followups": []}
    # 팀원역량 요약 — 자기 줄의 면담 칸만. 답 나눠 쓰기로 남의 답이 새지 않는다(읽기 → 팀원 → 읽기 차례로)
    rows = {p["name"]: p for p in viewer.get("/api/activities/summary").json()["people"]}
    assert rows["가팀원"]["last_meeting"] is None
    rows = {p["name"]: p for p in member.get("/api/activities/summary").json()["people"]}
    assert rows["가팀원"]["last_meeting"] == "2026-09-15" and rows["나팀원"]["last_meeting"] is None
    rows = {p["name"]: p for p in viewer.get("/api/activities/summary").json()["people"]}
    assert rows["가팀원"]["last_meeting"] is None


def test_leader_sees_what_members_changed(team):
    member, owner = team["member"], team["owner"]
    member.post(f"/api/projects/{team['mine']}/entries", json={"title": "기록 하나"})
    member.post(f"/api/projects/{team['mine']}/entries", json={"title": "기록 둘"})
    member.patch(f"/api/projects/{team['mine']}", json={"body": "개요"})
    owner.post(f"/api/projects/{team['mine']}/entries", json={"title": "팀장 기록"})
    items = owner.get("/api/edits/recent").json()["items"]
    assert [(item["name"], item["action"], item["count"]) for item in items] == [
        ("가팀원", "개요 수정", 1), ("가팀원", "진행일지 추가", 2)]
    assert items[0]["project_title"] == "가팀원 과제"


def test_foreign_origin_cannot_write(team):
    owner = team["owner"]
    evil = owner.post("/api/projects", json={"title": "남의 사이트"}, headers={"Origin": "http://evil.example"})
    assert evil.status_code == 403 and "다른 사이트" in evil.json()["detail"]
    assert owner.post("/api/projects", json={"title": "내 화면"}, headers={"Origin": "http://127.0.0.1:8000"}).status_code == 201
    assert owner.post("/api/projects", json={"title": "null"}, headers={"Origin": "null"}).status_code == 403


def test_second_save_is_told_who_saved_first(team):
    member, owner = team["member"], team["owner"]
    entry = member.post(f"/api/projects/{team['mine']}/entries", json={"title": "함께 고치는 기록"}).json()
    opened = entry["updated_at"]
    import time

    time.sleep(1.1)
    assert member.patch(f"/api/entries/{entry['id']}", json={"body": "팀원이 먼저", "base_updated_at": opened}).status_code == 200
    late = owner.patch(f"/api/entries/{entry['id']}", json={"body": "팀장이 나중", "base_updated_at": opened})
    assert late.status_code == 409 and "가팀원 님이" in late.json()["detail"]
    assert owner.get(f"/api/entries/{entry['id']}").json()["body"].strip() == "팀원이 먼저"
    # 개요도 같다
    project = owner.get(f"/api/projects/{team['mine']}").json()
    time.sleep(1.1)
    assert member.patch(f"/api/projects/{team['mine']}", json={"body": "새 개요", "base_updated_at": project["updated_at"]}).status_code == 200
    assert owner.patch(f"/api/projects/{team['mine']}", json={"body": "옛 개요", "base_updated_at": project["updated_at"]}).status_code == 409


def test_left_person_is_only_a_viewer(team):
    owner, member = team["owner"], team["member"]
    assert owner.put("/api/people", json={"people": [{"name": "가팀원", "left_on": "2026-09-30", "left_reason": "전배"}, {"name": "나팀원"}]}).status_code == 200
    assert member.get("/api/me").json()["role"] == "viewer"
    assert member.post(f"/api/projects/{team['mine']}/entries", json={"title": "떠난 뒤"}).status_code == 403


def test_visitors_list_shows_who_was_recognized(team):
    team["member"].get("/api/projects")
    team["viewer"].get("/api/projects")
    items = {item["ip"]: item for item in team["owner"].get("/api/people/visitors").json()["items"]}
    assert items[MEMBER_IP]["name"] == "가팀원"
    assert items["10.0.0.9"]["name"] == ""
    assert team["member"].get("/api/people/visitors").status_code == 403


# ── 명부의 팀장 (TODO 235) ─────────────────────────────────────────────

def test_one_leader_and_the_author_follows(team):
    owner = team["owner"]
    two = owner.put("/api/people", json={"people": [{"name": "가팀원", "leader": True}, {"name": "나팀원", "leader": True}]})
    assert two.status_code == 400 and "한 명" in two.json()["detail"]
    left = owner.put("/api/people", json={"people": [{"name": "나팀원", "leader": True, "left_on": "2026-09-30", "left_reason": "전배"}]})
    assert left.status_code == 400 and "떠난 사람" in left.json()["detail"]
    assert owner.put("/api/people", json={"people": [{"name": "팀장님", "leader": True}, {"name": "가팀원"}, {"name": "나팀원"}]}).status_code == 200
    people = owner.get("/api/people").json()["people"]
    assert people[0]["name"] == "팀장님" and people[0]["leader"] is True  # 맨 위
    # 리더 칸을 보내지 않으면 물려준다
    assert owner.put("/api/people", json={"people": [{"name": "팀장님"}, {"name": "가팀원"}, {"name": "나팀원"}]}).status_code == 200
    assert owner.get("/api/meta").json()["leader"] == "팀장님"
    assert owner.get("/api/settings").json()["leader"] == "팀장님"
    # 서버 PC 에서 쓴 기록의 작성자는 명부의 팀장 — 설정의 작성자 칸과 달라도
    owner.put("/api/settings", json={"author": "옛 이름"})
    made = owner.post(f"/api/projects/{team['mine']}/entries", json={"title": "팀장 기록"}).json()
    assert made["author"] == "팀장님"


def test_author_in_roster_becomes_leader_until_chosen(team):
    owner = team["owner"]
    owner.put("/api/settings", json={"author": "나팀원"})
    assert owner.get("/api/meta").json()["leader"] == "나팀원"
    owner.put("/api/settings", json={"author": "명부에 없는 이름"})
    assert owner.get("/api/meta").json()["leader"] == ""
    made = owner.post(f"/api/projects/{team['mine']}/entries", json={"title": "옛 방식"}).json()
    assert made["author"] == "명부에 없는 이름"  # 고르기 전에는 지금처럼


def test_leader_is_not_a_meeting_target(team):
    owner = team["owner"]
    owner.put("/api/people", json={"people": [{"name": "가팀원", "ips": [MEMBER_IP]}, {"name": "나팀원", "leader": True}]})
    owner.post("/api/meetings", json={"person": "나팀원", "date": "2026-03-01", "summary": "예전 면담"})
    rows = {p["name"]: p for p in owner.get("/api/activities/summary").json()["people"]}
    assert rows["나팀원"]["leader"] is True and rows["나팀원"]["quiet"] is False and rows["나팀원"]["meeting_due"] is False
    assert rows["나팀원"]["last_meeting"] is None
    assert rows["가팀원"]["leader"] is False


def test_leader_pc_has_team_rights_but_not_server_admin(team):
    """TODO 247 — 서버를 운영 서버로 따로 두면 팀장 PC 는 바깥이다. 명부의 팀장 IP 는 **팀장**: 서버 운영만 빼고 모두.
    (235 ② 에서는 팀장 IP 를 팀원 권한으로 두었다 — 팀장 PC 가 곧 서버 PC 이던 때의 결정.)"""
    owner, leader = team["owner"], team["member"]
    owner.put("/api/people", json={"people": [{"name": "가팀원", "ips": [MEMBER_IP], "leader": True}, {"name": "나팀원"}]})
    me = leader.get("/api/me").json()
    assert me["role"] == "leader" and me["name"] == "가팀원" and me["ip"] == MEMBER_IP
    meta = leader.get("/api/meta").json()
    assert meta["readonly"] is False and meta["vault"] == "" and meta["share"] is None  # 서버 폴더 · 접속 수는 관리자 것

    # 팀을 맡은 일 — 남의 과제 · 설정 · 명부의 팀원 · 면담 · 누가 고쳤나 · 전체 백업
    assert leader.patch(f"/api/projects/{team['theirs']}", json={"status": "on_hold"}).status_code == 200
    assert leader.put("/api/settings", json={"report_weekday": 3}).status_code == 200
    rows = leader.get("/api/people").json()["people"]
    for row in rows:
        if row["name"] == "나팀원":
            row["ips"] = ["10.0.0.7"]
    assert leader.put("/api/people", json={"people": rows}).status_code == 200
    assert leader.get("/api/meetings").status_code == 200
    assert leader.get("/api/edits/recent").status_code == 200
    assert leader.get("/api/backup?assets=none").status_code == 200
    assert leader.get("/api/people/visitors").status_code == 200  # 팀원 PC 주소를 붙이는 자리

    # 서버 운영 — 관리자(서버 PC)만
    assert leader.put("/api/settings", json={"backup_dir": "D:/백업"}).status_code == 403
    assert leader.post("/api/backup/restore", json={"token": "0" * 32}).status_code == 403
    assert leader.get("/api/folders").status_code == 403
    for change in ({"leader": False}, {"ips": ["10.0.0.99"]}, {"left_on": "2026-10-01"}):
        rows = leader.get("/api/people").json()["people"]
        for row in rows:
            if row["name"] == "가팀원":
                row.update(change)
        res = leader.put("/api/people", json={"people": rows})
        assert res.status_code == 403 and "서버 PC" in res.json()["detail"], change
    rows = leader.get("/api/people").json()["people"]
    for row in rows:
        row["leader"] = row["name"] == "나팀원"
    assert leader.put("/api/people", json={"people": rows}).status_code == 403  # 다른 사람을 팀장으로
    # 관리자는 그대로 모두
    assert owner.put("/api/settings", json={"backup_keep": 9}).status_code == 200

    # 팀장이 고친 것은 홈 "팀원이 고친 것" 에 섞이지 않는다 — 작성자는 팀장 이름
    leader.post(f"/api/projects/{team['theirs']}/entries", json={"title": "팀장 PC 에서"})
    assert all(item["name"] != "가팀원" for item in owner.get("/api/edits/recent").json()["items"])
    entries = owner.get(f"/api/projects/{team['theirs']}/entries").json()
    assert any(item.get("author") == "가팀원" for item in (entries["items"] if isinstance(entries, dict) else entries))


def test_roster_shows_the_migrated_leader(team):
    owner = team["owner"]
    owner.put("/api/settings", json={"author": "나팀원"})
    rows = {p["name"]: p for p in owner.get("/api/people").json()["people"]}
    assert rows["나팀원"]["leader"] is True and rows["가팀원"]["leader"] is False
    # 화면이 받은 그대로 저장하면 파일에 남는다 — 작성자를 바꿔도 팀장은 그대로
    owner.put("/api/people", json={"people": list(rows.values())})
    owner.put("/api/settings", json={"author": "가팀원"})
    assert owner.get("/api/meta").json()["leader"] == "나팀원"


def test_leader_sees_where_members_changed(team):
    """305 — 홈의 줄마다 고치기 전 보관본 ↔ 지금: 더한 · 고친 · 지운 줄, 새 일지, 역할 · 회고."""
    member, owner = team["member"], team["owner"]
    pid = team["mine"]
    # 개요 — 팀장이 먼저 써 두고 팀원이 고친다(두 번)
    owner.patch(f"/api/projects/{pid}", json={"body": "## 배경\n\n첫째 줄\n둘째 줄\n셋째 줄\n"})
    assert member.patch(f"/api/projects/{pid}", json={"body": "## 배경\n\n첫째 줄\n둘째 줄 고침\n셋째 줄\n넷째 줄\n"}).status_code == 200
    assert member.patch(f"/api/projects/{pid}", json={"body": "## 배경\n\n첫째 줄\n둘째 줄 고침\n넷째 줄\n"}).status_code == 200
    # 일지 — 새로 둘, 하나는 고침
    a = member.post(f"/api/projects/{pid}/entries", json={"title": "새 일지 하나", "body": "본문 A\n둘째"}).json()
    member.post(f"/api/projects/{pid}/entries", json={"title": "새 일지 둘", "body": "본문 B"})
    assert member.patch(f"/api/entries/{a['id']}", json={"body": "본문 A 고침\n둘째\n셋째 더함"}).status_code == 200
    items = owner.get("/api/edits/recent").json()["items"]
    by = {(item["action"], item.get("entry_id")): item for item in items}
    overview = by[("개요 수정", None)]
    assert overview["count"] == 2 and overview["first_real"] and overview["key"]

    def diff(item):
        params = {"project": item["project_id"], "action": item["action"], "since": item["first_real"], "person": item["name"],
                  "first_at": item["first_at"], "last_at": item["at"], "base": item["first_base"]}
        if item.get("entry_id"):
            params["entry"] = item["entry_id"]
        return owner.get("/api/edits/diff", params=params).json()

    d = diff(overview)                                 # 두 번 고친 것을 한 번에 — 첫 수정 직전 ↔ 지금
    assert d["kind"] == "diff", d
    ops = [(line["op"], line["text"]) for line in d["lines"] if line["op"] != "same"]
    assert ("old", "둘째 줄") in ops and ("new", "둘째 줄 고침") in ops
    assert ("del", "셋째 줄") in ops or ("old", "셋째 줄") in ops
    assert any(text == "넷째 줄" and op in ("add", "new") for op, text in ops)
    assert "셋째 줄" in d["before"]
    d = diff(by[("진행일지 추가", None)])
    assert d["kind"] == "new" and [e["title"] for e in d["new_entries"]] == ["새 일지 하나", "새 일지 둘"]
    d = diff(by[("진행일지 수정", a["id"])])
    ops = [(line["op"], line["text"]) for line in d["lines"] if line["op"] != "same"]
    assert d["kind"] == "diff" and ("new", "본문 A 고침") in ops and ("add", "셋째 더함") in ops and d["added"] == 1
    # 팀원 · 읽기 PC 는 볼 수 없다
    assert member.get("/api/edits/diff", params={"project": pid, "action": "개요 수정"}).status_code == 403


def test_leader_sees_changed_retro_lines(team):
    """305 — 역할 · 회고 수정은 그 사람 줄만 견준다."""
    member, owner = team["member"], team["owner"]
    pid = team["mine"]
    assert member.put(f"/api/projects/{pid}/contributions/가팀원", json={"role": "참여", "did": "현장 데이터 수집"}).status_code == 200
    assert member.put(f"/api/projects/{pid}/contributions/가팀원", json={"role": "참여", "did": "현장 데이터 수집 · 정제", "result": "불량 12% 감소"}).status_code == 200
    item = next(i for i in owner.get("/api/edits/recent").json()["items"] if i["action"] == "역할 · 회고 수정")
    d = owner.get("/api/edits/diff", params={"project": pid, "action": item["action"], "since": item["first_real"], "person": "가팀원",
                                             "base": item["first_base"]}).json()
    texts = {(line["op"], line["text"]) for line in d["lines"]}
    assert d["kind"] == "diff", d
    # 첫 수정 전에는 그 사람 줄이 비어 있었다 → 두 번 고친 결과가 모두 "더한 줄"
    assert ("add", "내가 한 일: 현장 데이터 수집 · 정제") in texts and ("add", "결과: 불량 12% 감소") in texts
    assert not any(op in ("del", "old") for op, _ in texts)


def test_member_requests_done_and_leader_answers(team):
    """365 (D7) — 팀원은 담당 과제에만 완료 · 보류 요청. 팀장 홈 목록에 서고, 상태를 바꾸거나 [그대로 두기]로 내려간다."""
    owner, member = team["owner"], team["member"]
    assert member.post(f"/api/projects/{team['theirs']}/request", json={"kind": "done", "note": "끝"}).status_code == 403
    assert member.post(f"/api/projects/{team['mine']}/request", json={"kind": "done", "note": ""}).status_code == 400
    made = member.post(f"/api/projects/{team['mine']}/request", json={"kind": "done", "note": "검증 끝, 보고서 올림"})
    assert made.status_code == 201
    items = owner.get("/api/projects/requests/pending").json()["items"]
    assert [(i["project_id"], i["kind"], i["author"]) for i in items] == [(team["mine"], "done", "가팀원")]
    entry = owner.get(f"/api/entries/{made.json()['entry_id']}").json()
    assert entry["title"] == "(요청) 완료 요청" and entry["author"] == "가팀원"
    # 팀원은 답하지 못한다
    assert member.post(f"/api/projects/{team['mine']}/request/close", json={}).status_code == 403
    # [그대로 두기] → 내려감, 다시 요청하면 다시 선다, 상태를 바꾸면 내려감
    assert owner.post(f"/api/projects/{team['mine']}/request/close", json={"note": "효과 확인 뒤"}).status_code == 200
    assert owner.get("/api/projects/requests/pending").json()["items"] == []
    member.post(f"/api/projects/{team['mine']}/request", json={"kind": "on_hold", "note": "설비 대기"})
    assert len(owner.get("/api/projects/requests/pending").json()["items"]) == 1
    assert owner.patch(f"/api/projects/{team['mine']}", json={"status": "on_hold", "hold_reason": "설비 대기"}).status_code == 200
    assert owner.get("/api/projects/requests/pending").json()["items"] == []


def test_leader_memo_and_member_answer(team):
    """370 (D8) — 팀장 메모는 일지 본문 끝 인용 줄, 팀원 내 할 일에 '답할 메모', 답하면 내려간다."""
    owner, member = team["owner"], team["member"]
    entry = owner.post(f"/api/projects/{team['mine']}/entries", json={"title": "측정", "body": "오늘 측정함"}).json()
    other = owner.post(f"/api/projects/{team['theirs']}/entries", json={"title": "남의 일지", "body": "x"}).json()
    # 팀원은 메모를 남기지 못한다
    assert member.post(f"/api/entries/{entry['id']}/memo", json={"text": "질문"}).status_code == 403
    assert owner.post(f"/api/entries/{entry['id']}/memo", json={"text": ""}).status_code == 400
    body = owner.post(f"/api/entries/{entry['id']}/memo", json={"text": "측정 온도는?"}).json()["body"]
    assert "> 💬 **팀장 메모**" in body and "측정 온도는?" in body and body.startswith("오늘 측정함")
    memos = member.get("/api/projects/my-work").json()["memos_open"]
    assert [(m["entry_id"], m["memo"]) for m in memos] == [(entry["id"], "측정 온도는?")]
    # 남의 과제 일지에는 답하지 못한다 · 답할 메모가 없으면 400
    owner.post(f"/api/entries/{other['id']}/memo", json={"text": "?"})
    assert member.post(f"/api/entries/{other['id']}/memo/answer", json={"text": "답"}).status_code == 403
    answered = member.post(f"/api/entries/{entry['id']}/memo/answer", json={"text": "25도입니다"})
    assert answered.status_code == 200
    assert "> ↳ **답**" in answered.json()["body"] and "가팀원" in answered.json()["body"]
    assert member.get("/api/projects/my-work").json()["memos_open"] == []
    assert member.post(f"/api/entries/{entry['id']}/memo/answer", json={"text": "또"}).status_code == 400


def test_memo_edit_and_delete(team):
    """383 — 메모 · 답 한 줄 고치기 · 지우기. 팀원은 자기 답만, 화면이 본 글과 다르면 409."""
    owner, member = team["owner"], team["member"]
    entry = owner.post(f"/api/projects/{team['mine']}/entries", json={"title": "메모 고치기", "body": "본문"}).json()
    owner.post(f"/api/entries/{entry['id']}/memo", json={"text": "오타 있는 질문"})
    member.post(f"/api/entries/{entry['id']}/memo/answer", json={"text": "답 첫 판"})
    # 팀장이 자기 메모를 고친다(날짜 · 이름은 그대로)
    body = owner.patch(f"/api/entries/{entry['id']}/memo/0", json={"text": "고친 질문", "expect": "오타 있는 질문"}).json()["body"]
    assert "고친 질문" in body and "오타 있는" not in body and "💬 **팀장 메모**" in body
    # 본 글과 다르면 409
    assert owner.patch(f"/api/entries/{entry['id']}/memo/0", json={"text": "또", "expect": "옛 글"}).status_code == 409
    # 팀원은 팀장 메모를 못 고치고, 자기 답은 고친다
    assert member.patch(f"/api/entries/{entry['id']}/memo/0", json={"text": "몰래"}).status_code == 403
    assert "답 고친 판" in member.patch(f"/api/entries/{entry['id']}/memo/1", json={"text": "답 고친 판"}).json()["body"]
    # 지우기 — 답을 지우면 다시 답 대기
    after = member.delete(f"/api/entries/{entry['id']}/memo/1").json()["body"]
    assert "답 고친 판" not in after and after.rstrip().endswith("고친 질문")
    assert len(member.get("/api/projects/my-work").json()["memos_open"]) == 1
    # 팀장이 메모를 지우면 본문만 남는다
    assert owner.delete(f"/api/entries/{entry['id']}/memo/0").json()["body"].strip() == "본문"
    assert owner.delete(f"/api/entries/{entry['id']}/memo/0").status_code == 409


def test_386_activity_files_leader_writes_everyone_reads(team):
    """386 — 팀원역량 기록의 첨부: 올리기 · 지우기는 팀장 · 관리자, 팀원 PC · 바깥은 보기 · 내려받기만."""
    owner, member, viewer = team["owner"], team["member"], team["viewer"]
    made = owner.post("/api/activities", json={"person": "가팀원", "date": "2026-05-12", "kind": "education", "title": "공유할 교육"})
    activity_id = made.json()["id"]
    up = owner.post(f"/api/activities/{activity_id}/attachments", files={"file": ("교재.pdf", io.BytesIO(b"pdf"), "application/pdf")})
    assert up.status_code == 201, up.text
    url, rel = up.json()["url"], up.json()["rel_path"]
    for client in (member, viewer):
        assert client.get(url).content == b"pdf"
        assert client.get("/api/activities").json()[0]["files"][0]["orig_name"] == "교재.pdf"
        assert client.post(f"/api/activities/{activity_id}/attachments", files={"file": ("x.txt", io.BytesIO(b"x"), "text/plain")}).status_code == 403
        assert client.delete(f"/api/activities/{activity_id}/attachments", params={"path": rel}).status_code == 403
    assert owner.delete(f"/api/activities/{activity_id}/attachments", params={"path": rel}).status_code == 204


def test_389_390_member_rules(team):
    """389 — 넘어온 할 일은 뒤 단계 담당이면 닫는다(원본이 남의 과제여도). 390 — 일지 옮기기는 자기 일지 · 두 과제 모두 담당."""
    owner, member = team["owner"], team["member"]
    # 389: 나팀원 과제(theirs) → 가팀원 과제(다음 단계)
    nxt = owner.post("/api/projects", json={"title": "가팀원 2단계", "owners": ["가팀원"], "status": "in_progress",
                                            "predecessors": [team["theirs"]]}).json()["id"]
    owner.post(f"/api/projects/{team['theirs']}/entries", json={"title": "앞 단계 일지", "body": "- [ ] 넘길 일"})
    owner.patch(f"/api/projects/{team['theirs']}", json={"status": "done"})
    item = member.get(f"/api/projects/{nxt}/tasks").json()["carried"][0]
    ok = member.post(f"/api/projects/{nxt}/carried", json={"source_project": team["theirs"], "entry_id": item["entry_id"], "line": item["line"], "text": item["text"]})
    assert ok.status_code == 200, ok.text
    # 390: 자기 일지를 자기 담당 과제끼리 → 됨, 남의 과제로 → 403
    made = member.post(f"/api/projects/{team['mine']}/entries", json={"title": "옮길 내 일지", "body": "본문"}).json()
    assert member.post(f"/api/entries/{made['id']}/move", json={"project_id": team["theirs"]}).status_code == 403
    moved = member.post(f"/api/entries/{made['id']}/move", json={"project_id": nxt})
    assert moved.status_code == 200, moved.text



def test_me_lists_joined_projects_apart_from_owned(team):
    """454 — 담당은 아니지만 [담당과 역할]에 이름이 있는 과제는 "참여" 로 따로. 팀장 · 서버 PC 는 표시하지 않으므로 비어 있다."""
    owner = team["owner"]
    # [담당과 역할]의 줄은 담당자에게 생긴다 — 함께 맡았다가 담당에서 빠진 사람(넘겨준 사람)이 "참여" 로 남는다
    assert owner.patch(f"/api/projects/{team['theirs']}", json={"owners": ["나팀원", "가팀원"]}).status_code == 200
    assert owner.put(f"/api/projects/{team['theirs']}/contributions/가팀원", json={"role": "참여", "did": "- 시험 도움"}).status_code == 200
    assert owner.patch(f"/api/projects/{team['theirs']}", json={"owners": ["나팀원"]}).status_code == 200
    # 담당 과제에 역할을 적어도 "참여" 로 겹치지 않는다
    assert owner.put(f"/api/projects/{team['mine']}/contributions/가팀원", json={"role": "주관"}).status_code == 200
    from app import readcache
    readcache.bump()
    me = team["member"].get("/api/me").json()
    assert me["projects"] == [team["mine"]] and me["joined"] == [team["theirs"]]
    assert owner.get("/api/me").json()["joined"] == []


def test_report_history_mine_only_for_members(team):
    """454 — 보고이력의 [내 과제만]은 서버가 거른다(목록은 나눠 오므로 전체 수가 맞아야 한다). 팀원 PC 에서만 듣는다."""
    owner = team["owner"]
    for pid in (team["mine"], team["theirs"]):
        draft = owner.post(f"/api/projects/{pid}/reports/draft", json={"report_date": "2026-03-02"}).json()
        owner.post(f"/api/reports/{draft['id']}/freeze")
    from app import readcache
    readcache.bump()
    page = team["member"].get("/api/reports", params={"mine": 1, "with_total": 1}).json()
    assert page["total"] == 1 and [item["project_id"] for item in page["items"]] == [team["mine"]]
    assert team["member"].get("/api/reports", params={"with_total": 1}).json()["total"] == 2   # 끄면 팀 전체
    assert owner.get("/api/reports", params={"mine": 1, "with_total": 1}).json()["total"] == 2   # 서버 PC 는 듣지 않는다


def test_member_writes_own_retro_on_handed_over_project(team):
    """463 — 넘겨준 과제(담당에서 빠졌지만 [담당과 역할]에 내 줄이 남은 과제)의 **내 회고**는 팀원이 적는다. 남의 줄 · 과제 정보는 그대로 막는다."""
    owner, member = team["owner"], team["member"]
    pid = team["theirs"]
    assert owner.patch(f"/api/projects/{pid}", json={"owners": ["나팀원", "가팀원"]}).status_code == 200
    assert owner.put(f"/api/projects/{pid}/contributions/가팀원", json={"role": "참여"}).status_code == 200
    assert owner.patch(f"/api/projects/{pid}", json={"owners": ["나팀원"]}).status_code == 200
    assert member.put(f"/api/projects/{pid}/contributions/가팀원", json={"did": "- 초기 분석"}).status_code == 200
    assert member.put(f"/api/projects/{pid}/contributions/나팀원", json={"did": "x"}).status_code == 403
    assert member.patch(f"/api/projects/{pid}", json={"title": "x"}).status_code == 403
    # 줄이 없는 남의 과제는 여전히 막는다
    other = owner.post("/api/projects", json={"title": "줄 없는 과제", "owners": ["나팀원"]}).json()["id"]
    assert member.put(f"/api/projects/{other}/contributions/가팀원", json={"did": "x"}).status_code == 403


def test_intake_reviewer_member_writes(team):
    """465 — 과제접수의 **검토 담당** 팀원: 검토기록(자기 것만 고치고 지움) · 첨부 올리기 · 사전점검 · 요청 내용.
    등록 · 상태 · 승격 · 보관 · 검토 담당 정하기 · 다른 칸 · 첨부 지우기는 팀장. 담당이 아닌 접수는 모두 막는다."""
    owner, member = team["owner"], team["member"]
    mine = owner.post("/api/intakes", json={"title": "검토할 접수", "leader": "현업 홍길동"}).json()["id"]
    other = owner.post("/api/intakes", json={"title": "남의 접수"}).json()["id"]
    assert member.post(f"/api/intakes/{mine}/logs", json={"title": "인터뷰"}).status_code == 403   # 아직 담당 아님
    data = owner.patch(f"/api/intakes/{mine}", json={"reviewers": ["가팀원", "나팀원"]}).json()
    assert data["reviewers"] == ["가팀원", "나팀원"]
    assert member.get("/api/me").json()["intakes"] == [mine]
    # 검토기록 — 작성자는 그 팀원
    made = member.post(f"/api/intakes/{mine}/logs", json={"title": "인터뷰", "body": "현업 면담", "author": "팀장"})
    assert made.status_code == 201
    log = next(item for item in made.json()["intake"]["logs"] if item["name"] == made.json()["name"])
    assert log["author"] == "가팀원"
    name = made.json()["name"]
    assert member.patch(f"/api/intakes/{mine}/logs/{name}", json={"body": "고침"}).status_code == 200
    # 팀장이 쓴 기록은 고치거나 지우지 못한다
    lead = owner.post(f"/api/intakes/{mine}/logs", json={"title": "팀장 메모"}).json()["name"]
    assert member.patch(f"/api/intakes/{mine}/logs/{lead}", json={"body": "x"}).status_code == 403
    assert member.delete(f"/api/intakes/{mine}/logs/{lead}").status_code == 403
    # 요청 내용만
    assert member.patch(f"/api/intakes/{mine}", json={"body": "## 요청 배경\n보완"}).status_code == 200
    assert member.patch(f"/api/intakes/{mine}", json={"title": "x"}).status_code == 403
    assert member.patch(f"/api/intakes/{mine}", json={"reviewers": ["가팀원"]}).status_code == 403
    # 첨부 올리기 · 사전점검
    up = member.post(f"/api/intakes/{mine}/attachments", files={"file": ("메모.txt", b"hello", "text/plain")})
    assert up.status_code == 201
    assert member.put(f"/api/intakes/{mine}/precheck", json={"items": []}).status_code == 200
    # 팀장만
    assert member.post(f"/api/intakes/{mine}/status", json={"status": "reviewing"}).status_code == 403
    assert member.post(f"/api/intakes/{mine}/archive").status_code == 403
    assert member.post("/api/intakes", json={"title": "새 접수"}).status_code == 403
    assert member.delete(f"/api/intakes/{mine}/attachments", params={"path": "x"}).status_code == 403
    # 자기 기록은 지운다
    assert member.delete(f"/api/intakes/{mine}/logs/{name}").status_code == 204
    # 담당이 아닌 접수
    assert member.post(f"/api/intakes/{other}/logs", json={"title": "x"}).status_code == 403
    assert member.patch(f"/api/intakes/{other}", json={"body": "x"}).status_code == 403
    # 팀원 홈 "검토할 접수" · 팀장 홈 "팀원이 고친 것"
    reviews = member.get("/api/projects/my-work").json()["reviews"]
    assert [item["id"] for item in reviews] == [mine]
    edits = owner.get("/api/edits/recent").json()
    edits = edits.get("items", edits) if isinstance(edits, dict) else edits
    line = next(item for item in edits if item.get("intake_id") == mine)
    assert line["intake_title"] == "검토할 접수" and line["name"] == "가팀원"


def test_intake_list_reviewer_filter_and_sort(team):
    """468 — 접수 목록의 검토 담당: 이름으로 · 아무도 안 맡은 것(none) · 이름 순 정렬(빈 것은 맨 뒤)."""
    owner = team["owner"]
    a = owner.post("/api/intakes", json={"title": "가 맡음", "reviewers": ["가팀원"]}).json()["id"]
    b = owner.post("/api/intakes", json={"title": "둘이 맡음", "reviewers": ["나팀원", "가팀원"]}).json()["id"]
    c = owner.post("/api/intakes", json={"title": "아무도"}).json()["id"]
    ids = lambda **params: [item["id"] for item in owner.get("/api/intakes", params=params).json()["items"]]
    assert set(ids(reviewer="가팀원")) == {a, b}
    assert ids(reviewer="나팀원") == [b]
    assert ids(reviewer="팀원") == []          # 이름의 일부로는 걸리지 않는다
    assert c in ids(reviewer="none") and a not in ids(reviewer="none")
    assert ids(sort="reviewer")[-1] == c
