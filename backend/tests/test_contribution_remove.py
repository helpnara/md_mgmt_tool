"""514 B5 — 담당과 역할에서 한 사람을 흔적 없이 빼기(느린 가족 65 벤치마킹). 팀장 · 관리자만."""
from __future__ import annotations

from fastapi.testclient import TestClient

from app.config import get_settings


def make(client, owners=("권경락", "김현우")):
    client.put("/api/people", json={"people": [{"name": "권경락"}, {"name": "김현우"}, {"name": "이수진"}]})
    project = client.post("/api/projects", json={"title": "담당 빼기 시험", "status": "in_progress",
                                                 "owners": list(owners), "start_date": "2026-01-05"}).json()
    return client.get(f"/api/projects/{project['id']}").json()


def names(project):
    return [row["name"] for row in project["contributions"]]


def test_removing_a_current_owner_takes_them_out_completely(client):
    opened = make(client)
    client.put(f"/api/projects/{opened['id']}/contributions/김현우", json={"role": "참여", "did": "잘못 넣은 줄"})
    done = client.delete(f"/api/projects/{opened['id']}/contributions/김현우")
    assert done.status_code == 200, done.text
    data = done.json()
    assert names(data) == ["권경락"]                      # "예전 담당" 으로도 남지 않는다
    assert data["owners"] == ["권경락"]                   # 담당자에서도 빠진다
    # 파일에서 다시 읽어도 같다(색인을 새로 만들어도 되살아나지 않는다)
    again = client.get(f"/api/projects/{opened['id']}").json()
    assert names(again) == ["권경락"] and again["owners"] == ["권경락"]


def test_removing_a_former_owner_row(client):
    opened = make(client)
    # 담당자에서 빼면 "예전 담당" 줄로 남는다(담당 기간 기록)
    client.patch(f"/api/projects/{opened['id']}", json={"owners": ["권경락"]})
    former = client.get(f"/api/projects/{opened['id']}").json()
    assert names(former) == ["권경락", "김현우"] and not next(r for r in former["contributions"] if r["name"] == "김현우")["current"]
    done = client.delete(f"/api/projects/{opened['id']}/contributions/김현우")
    assert done.status_code == 200, done.text
    assert names(done.json()) == ["권경락"] and done.json()["owners"] == ["권경락"]


def test_other_rows_keep_what_was_written(client):
    opened = make(client, owners=("권경락", "김현우", "이수진"))
    client.put(f"/api/projects/{opened['id']}/contributions/권경락", json={"role": "주관", "part": "견적 비교", "did": "세 곳 비교"})
    done = client.delete(f"/api/projects/{opened['id']}/contributions/이수진").json()
    kept = next(row for row in done["contributions"] if row["name"] == "권경락")
    assert kept["role"] == "주관" and kept["part"] == "견적 비교" and kept["did"] == "세 곳 비교"
    assert done["owners"] == ["권경락", "김현우"]


def test_unknown_name_is_404(client):
    opened = make(client)
    assert client.delete(f"/api/projects/{opened['id']}/contributions/없는사람").status_code == 404


def test_stale_page_is_a_conflict(client):
    opened = make(client)
    # 연 뒤 누가 먼저 고쳤다 — 연 때의 수정 시각(여기서는 분명히 예전 시각)을 보내면 409. 같은 1초 안의 두 저장은 시각이 같아 쓰지 않는다
    late = client.delete(f"/api/projects/{opened['id']}/contributions/김현우", params={"base_updated_at": "2020-01-01T00:00:00"})
    assert late.status_code == 409
    assert names(client.get(f"/api/projects/{opened['id']}").json()) == ["권경락", "김현우"]



def test_member_cannot_remove(tmp_path, monkeypatch):
    monkeypatch.setenv("MD_MGMT_VAULT", str(tmp_path / "vault"))
    monkeypatch.setenv("MD_MGMT_SHARE", "1")
    get_settings.cache_clear()
    from app import share, who
    from app.main import app

    monkeypatch.setattr(share, "_today", {"date": None, "ips": set(), "requests": 0})
    monkeypatch.setattr(share, "_seen", {})
    who.forget()
    with TestClient(app, client=("127.0.0.1", 51401)) as owner, TestClient(app, client=("10.0.0.5", 51402)) as member:
        owner.put("/api/people", json={"people": [{"name": "권경락", "leader": True}, {"name": "김현우", "ips": ["10.0.0.5"]}]})
        project = owner.post("/api/projects", json={"title": "담당 빼기", "status": "in_progress", "owners": ["권경락", "김현우"]}).json()
        assert member.delete(f"/api/projects/{project['id']}/contributions/권경락").status_code == 403   # 담당이어도 팀원은 못 지움
        assert owner.get(f"/api/projects/{project['id']}").json()["owners"] == ["권경락", "김현우"]
    who.forget()
    get_settings.cache_clear()
