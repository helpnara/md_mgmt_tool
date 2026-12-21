"""514 C1 — 입력 칸 없이 따라다니던 값은 빼고, 저장만 되고 안 보이던 값은 보인다.

빼는 값(tags · need_skills(검토기록) · report_type · related · project_text)은 더 적지 않고,
예전 파일에 남아 있어도 읽기 · 고치기가 깨지지 않아야 한다.
"""
from __future__ import annotations

from app.config import get_settings
from app.vault import markdown as md


def _activity_file(vault_dir, person="권경락"):
    return next((vault_dir / "people" / person / "activities").glob("*.md"))


def test_activity_has_no_tags_and_starts_with_empty_body(client, vault_dir):
    made = client.post("/api/activities", json={"person": "권경락", "date": "2026-05-12", "title": "교육",
                                                "tags": ["예전 값"]})
    assert made.status_code == 201, made.text
    doc = md.load(_activity_file(vault_dir))
    assert "tags" not in doc.meta
    assert doc.body.strip() == ""          # 서식(## 내용 / ## 적용할 것)을 넣지 않는다
    row = client.get("/api/activities").json()[0]
    assert "tags" not in row and row["body"] == ""


def test_activity_body_is_written_and_read(client, vault_dir):
    aid = client.post("/api/activities", json={"person": "권경락", "date": "2026-05-12", "title": "교육",
                                               "body": "## 들은 것\n\n- 열처리"}).json()["id"]
    assert client.get("/api/activities").json()[0]["body"].startswith("## 들은 것")
    assert client.patch(f"/api/activities/{aid}", json={"body": "고친 메모"}).status_code == 200
    assert md.load(_activity_file(vault_dir)).body.strip() == "고친 메모"
    assert client.get("/api/activities").json()[0]["body"].strip() == "고친 메모"


def test_old_activity_with_tags_and_template_still_loads(client, vault_dir):
    from app.services.activities import OLD_BODY_TEMPLATE

    aid = client.post("/api/activities", json={"person": "권경락", "date": "2026-05-12", "title": "교육"}).json()["id"]
    path = _activity_file(vault_dir)
    doc = md.load(path)
    doc.meta["tags"] = ["옛 꼬리표"]
    md.save(path, md.MarkdownDoc(doc.meta, OLD_BODY_TEMPLATE))
    assert client.post("/api/reindex").status_code in (200, 201)
    row = client.get("/api/activities").json()[0]
    assert row["body"] == ""               # 손대지 않은 예전 서식은 빈 메모로 보인다
    # 고치기도 된다 — 예전 값은 그대로 두고 읽지 않는다
    assert client.patch(f"/api/activities/{row['id']}", json={"takeaway": "한 줄"}).status_code == 200
    assert client.get("/api/activities").json()[0]["takeaway"] == "한 줄"
    assert aid == row["id"]


def test_review_log_ignores_need_skills(client):
    iid = client.post("/api/intakes", json={"title": "요청"}).json()["id"]
    made = client.post(f"/api/intakes/{iid}/logs", json={"title": "검토", "body": "메모", "need_skills": ["데이터 분석"]})
    assert made.status_code == 201, made.text
    # 접수 본문의 필요 역량은 그대로다
    assert client.patch(f"/api/intakes/{iid}", json={"need_skills": ["공정 개선"]}).status_code == 200
    detail = client.get(f"/api/intakes/{iid}").json()
    assert detail["need_skills"] == ["공정 개선"]
    assert "created_by" in detail          # 머리에 "등록 ○○○" (있을 때만)


def test_report_has_no_report_type(client, vault_dir):
    project = client.post("/api/projects", json={"title": "과제"}).json()
    draft = client.post(f"/api/projects/{project['id']}/reports/draft", json={"report_date": "2026-08-25"}).json()
    report = client.get(f"/api/reports/{draft['id']}").json()
    path = vault_dir / "projects" / f"{project['id']}-과제" / report["rel_path"]
    assert "report_type" not in md.load(path).meta
    # 예전 문서에 있으면 읽기 · 고치기는 그대로
    doc = md.load(path)
    doc.meta["report_type"] = "정기"
    md.save(path, doc)
    assert client.post("/api/reindex").status_code in (200, 201)
    assert client.patch(f"/api/reports/{draft['id']}", json={"title": "고친 제목", "report_type": "수시"}).status_code == 200
    assert md.load(path).meta["report_type"] == "정기"   # 새 값은 받지 않는다


def test_experience_drops_related_and_project_text(client):
    made = client.post("/api/experiences", json={"person": "권경락", "title": "경험", "kind": "업무",
                                                 "project_text": "적은 과제", "related": ["E-009"]})
    assert made.status_code in (200, 201), made.text
    eid = made.json()["id"]
    path = next(get_settings().people_dir.glob(f"*/experiences/{eid}.md"))
    meta = md.load(path).meta
    assert "project_text" not in meta and "related" not in meta
    # 예전 파일의 값은 읽어도 깨지지 않는다
    doc = md.load(path)
    doc.meta.update({"project_text": "옛 과제", "related": ["E-001"], "affiliation": "생산기술팀"})
    md.save(path, doc)
    assert client.post("/api/reindex").status_code in (200, 201)
    item = client.get(f"/api/experiences/{eid}").json()
    assert item["affiliation"] == "생산기술팀" and "related" not in item
    assert client.patch(f"/api/experiences/{eid}", json={"title": "고친 경험"}).status_code == 200
