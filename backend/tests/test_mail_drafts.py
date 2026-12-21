"""메일 초안함 (TODO 477 · 474 ①) — 가짜 POP3 받은편지함으로 가져오기 · 다듬기 · 과제 후보 · 저장 · 결정 · 분류 기록 · 권한."""
from __future__ import annotations

import json
import time
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from email.utils import format_datetime

import pytest
from fastapi.testclient import TestClient

from app import clock
from app.config import get_settings
from app.services import mail_drafts, mailbox


def _mail(subject, days_ago, sender=("김서연", "seoyeon@example.com"), body="본문", html=None, pdf=False, logo=False,
          message_id=None, in_reply_to=None):
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = f"{sender[0]} <{sender[1]}>"
    msg["To"] = "팀장님 <leader@example.com>"
    msg["Cc"] = "박도윤 <doyun@example.com>"
    msg["Date"] = format_datetime(clock.now() - timedelta(days=days_ago))
    msg["Message-ID"] = message_id or f"<{subject.encode('utf-8').hex()[:20]}@example.com>"
    if in_reply_to:
        msg["In-Reply-To"] = in_reply_to
    msg.set_content(body)
    if html:
        msg.add_alternative(html, subtype="html")
    if pdf:
        msg.add_attachment(b"%PDF-1.4 test", maintype="application", subtype="pdf", filename="점검결과.pdf")
    if logo:
        msg.add_attachment(b"\x89PNG" + b"0" * 100, maintype="image", subtype="png", filename="logo.png", disposition="inline")
    return msg.as_bytes()


def _fetch(client, days=14):
    """481 — 가져오기는 뒤에서 돈다: 시작한 뒤 끝날 때까지 진행을 본다."""
    import time

    started = client.post("/api/mail-drafts/fetch", json={"days": days})
    if started.status_code != 200:
        return started
    for _ in range(200):
        status = client.get("/api/mail-drafts/fetch").json()
        if not status.get("running"):
            return status
        time.sleep(0.05)
    raise AssertionError("가져오기가 끝나지 않음")


class FakePop:
    def __init__(self, box, state):
        self.box, self.state = box, state

    def user(self, name):
        pass

    def pass_(self, password):
        pass

    def getwelcome(self):
        return b"+OK fake POP3"

    def capa(self):
        return {"UIDL": [], "TOP": []}

    def stat(self):
        return len(self.box), 0

    def uidl(self):
        return b"+OK", [f"{i + 1} UID{i + 1}".encode() for i in range(len(self.box))], 0

    def top(self, number, lines):
        head = self.box[number - 1].split(b"\n\n", 1)[0]
        return b"+OK", head.split(b"\n"), 0

    def retr(self, number):
        self.state.setdefault("retr", []).append(number)
        return b"+OK", self.box[number - 1].split(b"\n"), 0

    def dele(self, number):
        self.state["dele"] = number

    def quit(self):
        pass


@pytest.fixture()
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("MD_MGMT_VAULT", str(tmp_path / "vault"))
    monkeypatch.setenv("MD_MGMT_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("MD_MGMT_SHARE", "1")
    get_settings.cache_clear()
    from app import share, who

    monkeypatch.setattr(share, "_today", {"date": None, "ips": set(), "requests": 0})
    monkeypatch.setattr(share, "_seen", {})
    who.forget()
    state: dict = {}
    box: list[bytes] = []
    monkeypatch.setattr(mailbox, "_connect_pop", lambda data: FakePop(box, state))
    from app.main import app

    with TestClient(app, client=("127.0.0.1", 51301)) as owner, \
            TestClient(app, client=("10.0.0.7", 51302)) as leader, \
            TestClient(app, client=("10.0.0.5", 51303)) as member:
        assert owner.put("/api/people", json={"people": [
            {"name": "팀장님", "leader": True, "ips": ["10.0.0.7"]}, {"name": "가팀원", "ips": ["10.0.0.5"]},
            {"name": "김서연"}]}).status_code == 200
        owner.put("/api/mailbox", json={"protocol": "pop3", "host": "mail.example.com", "port": 995, "user": "leader", "password": "pw"})
        p1 = owner.post("/api/projects", json={"title": "전극봉 원단위 절감", "owners": ["김서연"], "status": "in_progress",
                                               "start_date": "2026-01-01"}).json()["id"]
        p2 = owner.post("/api/projects", json={"title": "가열로 연소 최적화", "owners": ["가팀원"], "status": "in_progress",
                                               "start_date": "2026-01-01"}).json()["id"]
        yield {"owner": owner, "leader": leader, "member": member, "box": box, "state": state, "p1": p1, "p2": p2,
               "vault": tmp_path / "vault"}
    who.forget()
    get_settings.cache_clear()


def test_clean_subject_and_body():
    assert mail_drafts.clean_subject("RE: FW: [외부] 회신: 전극봉 일정") == "전극봉 일정"
    body, cut = mail_drafts.clean_body("안녕하세요.\n일정 공유드립니다.\n\n감사합니다.\n김서연 드림\n010-0000\n\n-----Original Message-----\nFrom: x")
    assert body.endswith("감사합니다.") and "Original" not in body and "010" not in body and cut["signature"]
    body, cut = mail_drafts.clean_body("네 확인했습니다.\n\n보낸 사람: 박도윤\n받는 사람: 팀장\n지난 내용")
    assert body == "네 확인했습니다." and cut["quote"]
    assert "표" in mail_drafts.html_to_text("<p>첫 줄</p><table><tr><td>표</td></tr></table><style>x{}</style>")


def test_fetch_makes_drafts_newest_only_once(env):
    owner, box, state, p1 = env["owner"], env["box"], env["state"], env["p1"]
    box.extend([
        _mail("아주 오래된 메일", 60), _mail("오래된 메일 2", 59), _mail("오래된 메일 3", 58), _mail("오래된 메일 4", 57), _mail("오래된 메일 5", 56),
        _mail(f"[{p1}] 전극봉 점검 결과 공유", 3, pdf=True, logo=True,
              body="점검 결과를 공유드립니다.\n\n감사합니다.\n김서연\n\n-----Original Message-----\nFrom: 이전"),
        _mail("RE: 가열로 연소 회의", 1, sender=("최민재", "minjae@example.com")),
    ])
    result = _fetch(owner, 14)["result"]
    assert result["new"] == 2 and result["already"] == 0 and "dele" not in state
    assert sorted(state["retr"]) == [6, 7]                        # 기간 안의 것만 본문을 받는다
    again = _fetch(owner, 14)["result"]
    assert again["new"] == 0 and again["already"] == 2              # 같은 메일은 다시 넣지 않는다
    listing = owner.get("/api/mail-drafts").json()
    assert listing["counts"]["new"] == 2 and listing["last_fetch"]["new"] == 0 and listing["options"]["days_default"] == 14
    first = next(i for i in listing["items"] if "전극봉" in i["subject"])
    assert first["suggested"]["project_id"] == p1 and first["attachments"] == 1
    draft = owner.get(f"/api/mail-drafts/{first['id']}").json()
    assert draft["title"] == f"[{p1}] 전극봉 점검 결과 공유" and "Original" not in draft["body"] and draft["body"].startswith("**메일**")
    names = {a["name"]: a["include"] for a in draft["attachments"]}
    assert names == {"점검결과.pdf": True, "logo.png": False}       # 첨부는 기본 모두, 본문 속 작은 그림은 빼 둠
    assert any("제목에 과제 번호" in r for r in draft["candidates"][0]["reasons"])
    reply = next(i for i in listing["items"] if "가열로" in i["subject"])
    assert owner.get(f"/api/mail-drafts/{reply['id']}").json()["title"] == "가열로 연소 회의"


def test_save_to_entry_with_attachments_and_log(env):
    owner, box, p1, p2 = env["owner"], env["box"], env["p1"], env["p2"]
    box.append(_mail("전극봉 점검 결과", 2, pdf=True, logo=True, message_id="<thread-1@example.com>"))
    _fetch(owner, 14)
    item = owner.get("/api/mail-drafts").json()["items"][0]
    # 과제를 바꿔 고름(2번째 후보이거나 후보 밖) · 본문 고침 · 첨부는 기본
    saved = owner.post(f"/api/mail-drafts/{item['id']}/save", json={"project_id": p2, "body": "고친 본문"}).json()
    assert saved["project_id"] == p2 and saved["attachments"] == 1
    entry = owner.get(f"/api/projects/{p2}/entries").json()
    entry = entry["items"] if isinstance(entry, dict) else entry
    mine = next(e for e in entry if e["title"] == "전극봉 점검 결과")
    expected_date = (clock.now() - timedelta(days=2)).date().isoformat()
    assert mine["date"] == expected_date and "점검결과.pdf" in mine["body"] and mine["body"].startswith("고친 본문")
    assert owner.post(f"/api/mail-drafts/{item['id']}/save", json={"project_id": p2}).status_code == 409
    assert owner.get("/api/mail-drafts").json()["counts"]["saved"] == 1
    # 같은 스레드의 회신은 앞 일지의 과제를 먼저 권한다
    box.append(_mail("RE: 전극봉 점검 결과", 1, sender=("박도윤", "doyun@example.com"), in_reply_to="<thread-1@example.com>"))
    _fetch(owner, 14)
    reply = next(i for i in owner.get("/api/mail-drafts").json()["items"] if i["subject"].startswith("RE:"))
    assert reply["suggested"]["project_id"] == p2
    # 분류 기록 — 저장 · 관련 없음, 특징 · 몇 번째 후보, 본문은 남기지 않음
    owner.post(f"/api/mail-drafts/{reply['id']}/decide", json={"status": "ignored"})
    csv_text = owner.get("/api/mail-drafts/log.csv").text
    assert "진행일지로 저장" in csv_text and "관련 없음" in csv_text and "seoyeon@example.com" in csv_text and "고친 본문" not in csv_text
    stats = owner.get("/api/mail-drafts/stats").json()
    assert stats["saved"] == 1 and stats["ignored"] == 1


def test_decide_assign_options_import(env):
    owner, box, p1 = env["owner"], env["box"], env["p1"]
    box.extend([_mail("메일 하나", 1), _mail("메일 둘", 1)])
    _fetch(owner, 7)
    ids = [i["id"] for i in owner.get("/api/mail-drafts").json()["items"]]
    assert owner.post("/api/mail-drafts/assign", json={"ids": ids, "project_id": p1}).json()["assigned"] == 2
    assert {owner.get(f"/api/mail-drafts/{i}").json()["project_id"] for i in ids} == {p1}
    later = owner.post(f"/api/mail-drafts/{ids[0]}/decide", json={"status": "later"}).json()
    assert later["status"] == "later" and owner.get("/api/mail-drafts", params={"status": "later"}).json()["items"][0]["id"] == ids[0]
    patched = owner.patch(f"/api/mail-drafts/{ids[1]}", json={"title": "새 제목", "include": []}).json()
    assert patched["title"] == "새 제목"
    # 가져오기 방식 — 수동 기본, 자동 주기는 최소 15분
    opts = owner.put("/api/mail-drafts/options", json={"fetch_mode": "auto", "interval_min": 30, "days_default": 21}).json()
    assert opts["fetch_mode"] == "auto" and opts["interval_min"] == 30 and opts["days_default"] == 21
    assert owner.put("/api/mail-drafts/options", json={"interval_min": 5}).status_code == 400
    # 메일 서버 설정을 다시 저장해도 가져오기 방식은 남는다
    owner.put("/api/mailbox", json={"user": "leader2"})
    assert owner.get("/api/mail-drafts").json()["options"]["interval_min"] == 30
    raw = _mail("eml 로 넣은 메일", 1, message_id="<eml-1@example.com>")
    made = owner.post("/api/mail-drafts/import", files={"file": ("a.eml", raw, "message/rfc822")})
    assert made.status_code == 201 and made.json()["title"] == "eml 로 넣은 메일"
    assert owner.post("/api/mail-drafts/import", files={"file": ("a.eml", raw, "message/rfc822")}).status_code == 409


def test_drafts_stay_out_of_backup(env):
    from app.services import export, restore

    env["box"].append(_mail("백업 시험", 1, pdf=True))
    _fetch(env["owner"], 7)
    files = [rel for _, rel in export._vault_files(env["vault"], True)]
    assert files and not any(".mail-drafts" in rel for rel in files)
    assert ".mail-drafts" in restore.KEEP_IN_PLACE


def test_only_manager_pcs(env):
    assert env["leader"].get("/api/mail-drafts").status_code == 200
    assert _fetch(env["leader"], 7)["stage"] == "끝"
    # 502 — 팀원은 **자기** 초안함(팀장 것은 안 보임) · 자기 계정이 없으면 가져오지 않는다
    mine = env["member"].get("/api/mail-drafts")
    assert mine.status_code == 200 and mine.json()["items"] == []
    assert env["member"].post("/api/mail-drafts/fetch", json={"days": 7}).status_code == 400
    assert env["owner"].post("/api/mail-drafts/fetch", json={"days": 0}).status_code == 400


def test_fetch_progress_and_cancel(env, monkeypatch):
    """481 — 진행: 단계 · 받은편지함 메일 수 · 훑은 수 · 새 메일 · 만든 초안 · [멈추기] 하면 그때까지 받은 것만 넣고 멈춤."""
    owner, box = env["owner"], env["box"]
    box.extend([_mail(f"메일 {n}", 1) for n in range(6)])
    done = _fetch(owner, 14)
    assert done["stage"] == "끝" and done["total"] == 6 and done["made"] == 6 and done["result"]["new"] == 6 and done["elapsed_s"] >= 0
    box.extend([_mail(f"더 {n}", 1) for n in range(6)])
    calls = {"n": 0}
    real = mail_drafts._progress

    def cancel_after_two(**fields):
        if "fetched" in fields:
            calls["n"] += 1
            if calls["n"] >= 2:
                mail_drafts._cur_job()["cancel"] = True
        return real(**fields)

    monkeypatch.setattr(mail_drafts, "_progress", cancel_after_two)
    stopped = _fetch(owner, 14)
    assert stopped["cancelled"] is True and stopped["result"]["new"] == 2 and stopped["result"]["more"] is True
    # 설정이 없으면 시작하지 않고 바로 알린다
    owner.put("/api/mailbox", json={"clear_password": True})
    bad = owner.post("/api/mail-drafts/fetch", json={"days": 14})
    assert bad.status_code == 400 and "메일 서버 설정" in bad.json()["detail"]


def test_already_in_timeline_counts_as_correct(env):
    """485 — [이미 진행일지 반영 완료]: 일지는 만들지 않고 넘기며, 고른 과제는 맞힌 경우로 기록 · 학습."""
    owner, box, p1 = env["owner"], env["box"], env["p1"]
    box.append(_mail("전극봉 주간 공유", 1, message_id="<already-1@example.com>"))
    _fetch(owner, 7)
    item = owner.get("/api/mail-drafts").json()["items"][0]
    before = owner.get(f"/api/projects/{p1}/entries").json()
    before = before["items"] if isinstance(before, dict) else before
    assert owner.post(f"/api/mail-drafts/{item['id']}/already", json={"project_id": ""}).status_code in (400, 404)
    done = owner.post(f"/api/mail-drafts/{item['id']}/already", json={"project_id": p1}).json()
    assert done["status"] == "already" and done["status_label"] == "이미 반영" and done["project_id"] == p1
    after = owner.get(f"/api/projects/{p1}/entries").json()
    after = after["items"] if isinstance(after, dict) else after
    assert len(after) == len(before)
    assert owner.post(f"/api/mail-drafts/{item['id']}/already", json={"project_id": p1}).status_code == 409
    listing = owner.get("/api/mail-drafts").json()
    assert listing["counts"]["already"] == 1 and all(i["id"] != item["id"] for i in listing["items"])
    stats = owner.get("/api/mail-drafts/stats").json()
    assert stats["saved"] == 1
    hit = stats["hit"]   # 484-1 — 맞힘률: 이미 반영도 과제를 고른 결정
    assert hit["mapped"] == 1 and hit["top1"] + (hit["top3"] - hit["top1"]) + hit["outside"] == 1
    assert len(hit["misses"]) == (0 if hit["top1"] == 1 else 1)
    assert "이미 진행일지 반영" in owner.get("/api/mail-drafts/log.csv").text
    # 492 — 잘못 넘겼으면 [되돌리기]: 다시 새로 · 학습 걷음 · 맞힘률은 마지막 결정만 · 다시 바른 과제로
    p2 = env["p2"]
    back = owner.post(f"/api/mail-drafts/{item['id']}/undo").json()
    assert back["status"] == "new"
    assert owner.get("/api/mail-drafts/stats").json()["hit"]["mapped"] == 0
    assert owner.post(f"/api/mail-drafts/{item['id']}/undo").status_code == 409
    owner.post(f"/api/mail-drafts/{item['id']}/already", json={"project_id": p2})
    owner.post(f"/api/mail-drafts/{item['id']}/undo")
    assert "되돌림" in owner.get("/api/mail-drafts/log.csv").text
    owner.post(f"/api/mail-drafts/{item['id']}/already", json={"project_id": p1})
    assert owner.get("/api/mail-drafts/stats").json()["hit"]["mapped"] == 1
    # 회신은 그 과제를 먼저 권한다(학습)
    box.append(_mail("RE: 전극봉 주간 공유", 0, sender=("박도윤", "doyun@example.com"), in_reply_to="<already-1@example.com>"))
    _fetch(owner, 7)
    reply = next(i for i in owner.get("/api/mail-drafts").json()["items"] if i["subject"].startswith("RE:"))
    assert reply["suggested"]["project_id"] == p1


def test_intake_in_review_is_a_target(env):
    """490 — 아직 판정 전인 접수도 후보 · 저장 대상: 메일 1통 = 그 접수의 검토기록 1개 + 첨부."""
    owner, box = env["owner"], env["box"]
    intake = owner.post("/api/intakes", json={"title": "용접 불량 자동 판정 요청", "leader": "박요청", "leader_team": "품질팀"}).json()["id"]
    box.append(_mail(f"[{intake}] 용접 불량 사진 보내드립니다", 1, sender=("박요청", "req@example.com"), pdf=True,
                     message_id="<intake-1@example.com>"))
    _fetch(owner, 7)
    item = next(i for i in owner.get("/api/mail-drafts").json()["items"] if "용접" in i["subject"])
    draft = owner.get(f"/api/mail-drafts/{item['id']}").json()
    top = draft["candidates"][0]
    assert top["project_id"] == intake and top["kind"] == "intake"
    assert any("접수 번호" in r for r in top["reasons"]) and any("요청자 박요청" in r for r in top["reasons"])
    saved = owner.post(f"/api/mail-drafts/{item['id']}/save", json={"project_id": intake}).json()
    assert saved["kind"] == "intake" and saved["attachments"] == 1
    detail = owner.get(f"/api/intakes/{intake}").json()
    logs = detail.get("logs") or owner.get(f"/api/intakes/{intake}/logs").json()
    mine = next(log for log in logs if "용접 불량" in log["title"])
    assert "점검결과.pdf" in mine["body"] and mine["date"] == (clock.now() - timedelta(days=1)).date().isoformat()
    # 판정이 난 접수는 대상이 아님
    assert owner.post("/api/mail-drafts/assign", json={"ids": [item["id"]], "project_id": "R1999-001"}).status_code == 404


def test_auto_fetch_runs_on_schedule_in_work_hours(env, monkeypatch):
    """500 — 방식이 "자동"이면 평일 근무 시간에 주기마다 새 메일을 가져오고, 밤 · 주말 · 주기 안 · 수동이면 쉰다."""
    from datetime import datetime as dt

    from app.db import connect
    from app.services import mail_drafts as svc

    owner, box = env["owner"], env["box"]
    monkeypatch.setattr(svc, "_autos", {})
    assert svc.auto_tick(connect, dt(2026, 12, 15, 9, 0)) == "manual"
    assert owner.put("/api/mail-drafts/options", json={"fetch_mode": "auto", "interval_min": 15}).json()["auto_ready"] is True
    box.append(_mail("자동 가져오기 메일", 0))
    assert svc.auto_tick(connect, dt(2026, 12, 19, 10, 0)) == "off-hours"   # 토요일
    assert svc.auto_tick(connect, dt(2026, 12, 15, 20, 0)) == "off-hours"   # 밤
    assert svc.auto_tick(connect, dt(2026, 12, 15, 9, 0)) == "started"
    for _ in range(100):
        if not owner.get("/api/mail-drafts/fetch").json().get("running"):
            break
        time.sleep(0.05)
    assert any(i["subject"] == "자동 가져오기 메일" for i in owner.get("/api/mail-drafts").json()["items"])
    assert svc.auto_tick(connect, dt(2026, 12, 15, 9, 10)) == "wait"         # 주기(15분) 안
    status = owner.get("/api/mail-drafts").json()["options"]["auto"]
    assert status["last_new"] == 1 and status["fails"] == 0 and status["next_at"]
    assert svc.auto_tick(connect, dt(2026, 12, 15, 9, 16)) == "started"


def test_personal_mail_account_on_each_pc(env):
    """501 — 공통 접속 정보는 서버 PC(관리자), 사용자 이름 · 비밀번호는 각자 자기 PC 에서. 남의 것은 못 보고, 비밀번호는 돌려주지 않는다."""
    import json

    from app.services import mailbox

    owner, leader, member = env["owner"], env["leader"], env["member"]
    # 옛 파일(공통 칸이 팀장 줄 안에) → 공통으로 옮겨 읽힌다(fixture 가 그렇게 저장)
    assert owner.get("/api/mailbox").json()["host"] == "mail.example.com"
    # 팀장 PC — 자기 계정만
    me = leader.get("/api/mailbox/me").json()
    assert me["owner"] == "팀장님" and me["common"]["host"] == "mail.example.com" and me["common_ready"]
    assert leader.put("/api/mailbox/me", json={"user": "leader-new", "password": "pw2"}).json()["has_password"] is True
    assert leader.get("/api/mailbox").status_code == 403          # 공통 칸은 관리자만
    # 팀원 PC — 자기 계정만 적고 시험할 수 있다(남의 줄은 없음)
    put = member.put("/api/mailbox/me", json={"user": "member1", "password": "mpw"}).json()
    assert put["owner"] == "가팀원" and put["user"] == "member1" and "password" not in json.dumps(put).replace("has_password", "")
    assert member.get("/api/mailbox").status_code in (403, 404)
    tested = member.post("/api/mailbox/me/test"); assert tested.status_code == 200, tested.text        # FakePop — 공통 + 자기 계정으로 붙는다
    # 저장 모양 — 공통은 한 벌, 사람 줄에는 사용자 이름 · 비밀번호(+ 가져오기 방식)만
    stored = json.loads(mailbox.config_path().read_text(encoding="utf-8"))
    assert stored["common"]["host"] == "mail.example.com"
    assert set(stored["accounts"]["가팀원"]) <= {"user", "password"}
    assert "host" not in stored["accounts"]["팀장님"] and stored["accounts"]["팀장님"]["user"] == "leader-new"
    # 관리자가 공통을 바꿔도 사람 계정은 그대로
    owner.put("/api/mailbox", json={"host": "mail2.example.com"})
    assert member.get("/api/mailbox/me").json()["common"]["host"] == "mail2.example.com"
    assert member.get("/api/mailbox/me").json()["user"] == "member1"


def test_member_mail_box_is_separate_and_limited(env):
    """502 — 팀원별 메일 초안함: 자기 계정으로 가져오고, 자기 담당 과제에만 넣으며, 팀장 홈의 "팀원이 고친 것"에 남는다."""
    owner, member, box, p1, p2 = env["owner"], env["member"], env["box"], env["p1"], env["p2"]
    member.put("/api/mailbox/me", json={"user": "member1", "password": "mpw"})
    box.append(_mail("가열로 연소 점검 회신", 1, message_id="<member-1@example.com>"))
    done = _fetch(member, 7)
    assert done["stage"] == "끝" and done["result"]["new"] == 1
    item = member.get("/api/mail-drafts").json()["items"][0]
    draft = member.get(f"/api/mail-drafts/{item['id']}").json()
    assert all(c["project_id"] == p2 for c in draft["candidates"])          # 후보도 자기 담당 과제만(p2 = 가팀원 담당)
    assert member.post(f"/api/mail-drafts/{item['id']}/save", json={"project_id": p1}).status_code == 403   # 남의 과제
    saved = member.post(f"/api/mail-drafts/{item['id']}/save", json={"project_id": p2}).json()
    entries = owner.get(f"/api/projects/{p2}/entries").json()
    entries = entries["items"] if isinstance(entries, dict) else entries
    mine = next(e for e in entries if e["title"] == "가열로 연소 점검 회신")
    assert mine["author"] == "가팀원" and saved["project_id"] == p2
    # 팀장 초안함에는 섞이지 않고, 팀장 분류 기록에도 없다
    assert all(i["subject"] != "가열로 연소 점검 회신" for i in owner.get("/api/mail-drafts", params={"status": "all"}).json()["items"])
    assert owner.get("/api/mail-drafts/stats").json()["hit"]["mapped"] == 0
    assert member.get("/api/mail-drafts/stats").json()["hit"]["mapped"] == 1


def test_rule_check_and_apply(env):
    """499 — 후보 규칙 점검: 까닭별 맞힘률 · 헷갈리는 짝 · 관련 없음 유형, 규칙 후보를 기록에 다시 매기고 [이 규칙 쓰기]."""
    owner, box, p1, p2 = env["owner"], env["box"], env["p1"], env["p2"]
    box.extend([_mail(f"[{p1}] 전극봉 결과 {n}", 1, message_id=f"<rc-{n}@example.com>") for n in range(3)])
    box.append(_mail("가열로 점검 결과", 1, message_id="<rc-x@example.com>"))
    box.append(_mail("뉴스레터", 1, message_id="<rc-n@example.com>"))
    _fetch(owner, 7)
    items = {i["subject"]: i["id"] for i in owner.get("/api/mail-drafts").json()["items"]}
    for n in range(3):
        owner.post(f"/api/mail-drafts/{items[f'[{p1}] 전극봉 결과 {n}']}/already", json={"project_id": p1})
    owner.post(f"/api/mail-drafts/{items['가열로 점검 결과']}/already", json={"project_id": p2})
    owner.post(f"/api/mail-drafts/{items['뉴스레터']}/decide", json={"status": "ignored"})
    check = owner.get("/api/mail-drafts/rules").json()
    assert check["mapped"] == 4 and check["ignored"] == 1
    kinds = {r["kind"]: r for r in check["by_reason"]}
    assert kinds["subject_id"]["seen"] == 3 and kinds["subject_id"]["hit"] == 3
    assert {v["key"] for v in check["variants"]} >= {"current", "people_low", "threshold", "all"}
    assert all(v["mapped"] == 4 for v in check["variants"])
    applied = owner.put("/api/mail-drafts/rules", json={"key": "threshold"}).json()
    assert applied["rule"]["variant"] == "threshold" and applied["rule"]["threshold"] == 30
    assert owner.put("/api/mail-drafts/rules", json={"key": "nope"}).status_code == 400
    assert env["member"].put("/api/mail-drafts/rules", json={"key": "all"}).status_code == 403
    assert owner.put("/api/mail-drafts/rules", json={"key": "default"}).json()["rule"]["threshold"] == 0


def test_ai_summary_only_when_llm_on(env, monkeypatch):
    """498 — 사내 LLM 이 켜져 있을 때만 요약(5줄 · 자세히 20줄) + 확인 필요사항(최대 5개). 첨부는 이름만, 본문 · 답은 기록에 남기지 않음."""
    from app.services import llm

    owner, box = env["owner"], env["box"]
    box.append(_mail("전극봉 원가 보고", 1, body="원단위 1.82 에서 1.75 로 낮아졌습니다. 12월 말까지 2호기 적용 예정.", pdf=True,
                     message_id="<ai-1@example.com>"))
    _fetch(owner, 7)
    item = owner.get("/api/mail-drafts").json()["items"][0]
    assert owner.get("/api/mail-drafts").json()["llm"] is False
    assert owner.post(f"/api/mail-drafts/{item['id']}/ai-summary", json={}).status_code == 409
    sent = {}
    monkeypatch.setattr(llm, "load", lambda: {"enabled": True, "url": "http://llm", "model": "", "timeout": 60, "api_key": ""})
    monkeypatch.setattr(llm, "chat", lambda prompt, system="", **kw: sent.update(prompt=prompt, system=system) or {"text": "## 요약\n- 원단위 1.75\n## 확인 필요사항\n- [팀장] 2호기 일정", "model": "qwen", "elapsed_ms": 5, "usage": {}})
    assert owner.get("/api/mail-drafts").json()["llm"] is True
    out = owner.post(f"/api/mail-drafts/{item['id']}/ai-summary", json={"detail": True}).json()
    assert "확인 필요사항" in out["text"] and out["detail"] is True
    assert "최대 20줄" in sent["prompt"] and "최대 5개" in sent["prompt"] and "1.82" in sent["prompt"] and "점검결과.pdf" in sent["prompt"]
    assert "%PDF" not in sent["prompt"] and "지어내지" in sent["system"]
    owner.post(f"/api/mail-drafts/{item['id']}/decide", json={"status": "ignored"})
    csv_text = owner.get("/api/mail-drafts/log.csv").text
    assert "1.82" not in csv_text and "원단위 1.75" not in csv_text


# ── 509 — 원문 모양 그대로(표 · 그림 · 전달 내용) · 고친 본문으로 요약 ─────────────────────────

_HTML_509 = """<html><head><style>p{margin:0}</style></head><body><div class=WordSection1>
<p class=MsoNormal>안녕하세요, <b>김서연</b>입니다.</p><p class=MsoNormal>&nbsp;</p>
<p class=MsoNormal>측정 결과입니다.</p>
<table border=1><tr><td><p class=MsoNormal><b>항목</b></p></td><td>1차</td><td>2차</td></tr>
<tr><td>수율</td><td>91%</td><td><p>93%</p><p>재측정</p></td></tr></table>
<p class=MsoNormal><img src="cid:shot001@x"><img src="http://track.example.com/open.gif"><img src="cid:tiny@x"></p>
<script>alert(1)</script></div></body></html>"""


def _html_mail(subject, days_ago, html=_HTML_509, plain="글자 본문"):
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = "김서연 <seoyeon@example.com>"
    msg["To"] = "팀장님 <leader@example.com>"
    msg["Date"] = format_datetime(clock.now() - timedelta(days=days_ago))
    msg["Message-ID"] = f"<{subject.encode('utf-8').hex()[:20]}@example.com>"
    msg.set_content(plain)
    msg.add_alternative(html, subtype="html")
    body = msg.get_payload()[1]
    body.add_related(b"\x89PNG" + b"1" * 9000, maintype="image", subtype="png", cid="<shot001@x>", filename="측정 화면.png")
    body.add_related(b"\x89PNG" + b"2" * 300, maintype="image", subtype="png", cid="<tiny@x>", filename="line.png")
    msg.add_attachment(b"%PDF-1.4 test", maintype="application", subtype="pdf", filename="점검결과.pdf")
    return msg.as_bytes()


def test_509_html_to_markdown_units():
    from app.services.mail_html import html_to_markdown

    text, used = html_to_markdown(_HTML_509, {"shot001@x": "측정 화면.png"})
    assert "| **항목** | 1차 | 2차 |" in text and "| 수율 | 91% | 93%<br>재측정 |" in text       # 표는 마크다운 표로, 칸 안 줄바꿈은 <br>
    assert "안녕하세요, **김서연**입니다.\n\n측정 결과입니다." in text                           # Outlook 빈 줄 = 문단
    assert "![측정 화면.png](cid:shot001@x)" in text and used == ["shot001@x"]
    assert "track.example.com" not in text and "alert" not in text and "margin" not in text  # 바깥 그림 · 스크립트 · 스타일은 버림
    # 배치용 표(표 속에 표 · 칸 하나)는 풀어서
    text, _ = html_to_markdown("<table><tr><td><p>머리</p><table><tr><td>a</td><td>b</td></tr><tr><td>1</td><td>2</td></tr></table></td></tr></table>")
    assert text == "머리\n\n| a | b |\n| --- | --- |\n| 1 | 2 |"
    # 합친 칸 · 목록 · 링크
    text, _ = html_to_markdown('<table><tr><td colspan=2>가</td></tr><tr><td rowspan=2>나</td><td>1</td></tr><tr><td>2</td></tr></table>'
                               '<ul><li>하나<ul><li>속</li></ul></li></ul><a href="https://ex.com/a">문서</a> <a href="javascript:x()">나쁨</a>')
    assert "| 가 |   |\n| --- | --- |\n| 나 | 1 |\n|   | 2 |" in text and "- 하나\n  - 속" in text
    assert "[문서](https://ex.com/a)" in text and "javascript" not in text


def test_509_table_and_inline_image_survive_to_entry(env):
    owner, box, p1 = env["owner"], env["box"], env["p1"]
    box.append(_html_mail(f"[{p1}] 측정 결과 공유", 1))
    assert _fetch(owner)["result"]["new"] == 1
    item = owner.get("/api/mail-drafts").json()["items"][0]
    draft = owner.get(f"/api/mail-drafts/{item['id']}").json()
    assert draft["format"] == 3 and "| 수율 | 91% |" in draft["body"] and "글자 본문" not in draft["body"]
    by_name = {a["name"]: a for a in draft["attachments"]}
    assert by_name["측정 화면.png"]["in_body"] and not by_name["line.png"]["in_body"] and by_name["점검결과.pdf"]["include"]
    url = f"/api/mail-drafts/{item['id']}/files/%EC%B8%A1%EC%A0%95%20%ED%99%94%EB%A9%B4.png"
    assert f"![측정 화면.png]({url})" in draft["body"] and "line.png" not in draft["body"]      # 작은 그림은 넣지 않음
    assert owner.get(url).status_code == 200                                                    # 초안함에서 바로 보인다
    saved = owner.post(f"/api/mail-drafts/{item['id']}/save", json={"project_id": p1}).json()
    assert saved["attachments"] == 2
    rows = owner.get(f"/api/projects/{p1}/entries").json()
    entry = next(e for e in (rows["items"] if isinstance(rows, dict) else rows) if e["id"] == saved["entry_id"])
    assert "/api/mail-drafts/" not in entry["body"] and "| 수율 | 91% |" in entry["body"]
    assert "![측정 화면.png](<../assets/" in entry["body"]                                       # 본문 그 자리에 그림
    assert entry["body"].count("측정 화면.png") == 2 and "- [점검결과.pdf]" in entry["body"]     # 그림은 첨부 목록에 또 적지 않는다


def test_509_forward_keeps_quoted_mail_reply_cuts_it():
    quoted = "참고하세요.\n\n-----Original Message-----\nFrom: 박도윤\nSubject: 일정\n\n알맹이 내용입니다.\n감사합니다.\n박도윤"
    body, cut = mail_drafts.clean_body(quoted, forward=True, reply=False)
    assert "알맹이 내용입니다." in body and "From: 박도윤" in body and cut["forward"] and not cut["quote"]
    body, cut = mail_drafts.clean_body(quoted, forward=False, reply=True)                        # 회신은 지금처럼 끊는다
    assert body == "참고하세요." and cut["quote"]
    body, cut = mail_drafts.clean_body(quoted, forward=False, reply=False)                       # 제목에 FW 가 없어도 머리가 짧으면 전달
    assert "알맹이 내용입니다." in body and cut["forward"]
    long_head = "가" * 300 + "\n\n**From:** 박도윤\n지난 내용"
    body, cut = mail_drafts.clean_body(long_head, forward=False, reply=False)                    # 굵게 적힌 머리줄도 인용 시작
    assert "지난 내용" not in body and cut["quote"]


def test_509_forward_mail_draft_keeps_content(env):
    owner, box, p1 = env["owner"], env["box"], env["p1"]
    html = ("<p>검토 부탁드립니다.</p><hr><p><b>From:</b> 박도윤<br><b>Sent:</b> Monday</p>"
            "<table><tr><td>구분</td><td>값</td></tr><tr><td>원단위</td><td>2.1</td></tr></table>")
    box.append(_html_mail(f"FW: [{p1}] 원단위 자료", 1, html=html))
    _fetch(owner)
    item = owner.get("/api/mail-drafts").json()["items"][0]
    draft = owner.get(f"/api/mail-drafts/{item['id']}").json()
    assert "| 원단위 | 2.1 |" in draft["body"] and "From: 박도윤" in draft["body"] and draft["cut"]["forward"]


def test_509_ai_summary_uses_edited_body(env, monkeypatch):
    from app.services import llm

    owner, box, p1 = env["owner"], env["box"], env["p1"]
    box.append(_html_mail(f"[{p1}] 측정 결과 공유", 1))
    _fetch(owner)
    draft_id = owner.get("/api/mail-drafts").json()["items"][0]["id"]
    prompt = mail_drafts.ai_prompt(draft_id)
    assert "| 수율 | 91% |" in prompt and "[그림: 측정 화면.png]" in prompt and "/api/mail-drafts/" not in prompt
    edited = mail_drafts.ai_prompt(draft_id, False, "고친 본문 — 수율 95%\n![새 그림](/api/mail-drafts/x/files/a.png)")
    assert "고친 본문 — 수율 95%" in edited and "91%" not in edited and "[그림: 새 그림]" in edited
    sent: dict = {}
    monkeypatch.setattr(llm, "load", lambda: {"enabled": True, "url": "http://llm", "model": "m", "key": ""})
    monkeypatch.setattr(llm, "chat", lambda prompt, system="": sent.update(prompt=prompt) or {"text": "요약", "model": "m"})
    assert owner.post(f"/api/mail-drafts/{draft_id}/ai-summary", json={"detail": False, "body": "화면에서 고친 글"}).status_code == 200
    assert "화면에서 고친 글" in sent["prompt"] and "91%" not in sent["prompt"]
    stored = owner.get(f"/api/mail-drafts/{draft_id}").json()
    assert "화면에서 고친 글" not in stored["body"]                                              # 요약하려고 보낸 글은 저장하지 않는다


def test_509_reread_old_draft_from_server(env):
    owner, box, state, p1, p2 = env["owner"], env["box"], env["state"], env["p1"], env["p2"]
    box.append(_html_mail(f"[{p1}] 측정 결과 공유", 1))
    _fetch(owner)
    draft_id = owner.get("/api/mail-drafts").json()["items"][0]["id"]
    path = mail_drafts.root() / draft_id / "draft.json"
    old = json.loads(path.read_text(encoding="utf-8"))
    old.pop("format")
    old.update(body="예전 글자 본문", project_id=p2, status="later")
    path.write_text(json.dumps(old, ensure_ascii=False), encoding="utf-8")
    state["retr"] = []
    fresh = owner.post(f"/api/mail-drafts/{draft_id}/reread")
    assert fresh.status_code == 200, fresh.text
    fresh = fresh.json()
    assert fresh["format"] == 3 and "| 수율 | 91% |" in fresh["body"] and state["retr"] == [1] and "dele" not in state
    assert fresh["project_id"] == p2 and fresh["status"] == "later"                              # 고른 과제 · 상태는 그대로
    box.clear()                                                                                  # 메일 서버에서 사라졌으면 알린다
    assert owner.post(f"/api/mail-drafts/{draft_id}/reread").status_code == 404
    assert "| 수율 | 91% |" in owner.get(f"/api/mail-drafts/{draft_id}").json()["body"]          # 초안은 그대로


# ── 510 — v172 확인: 표가 여전히 한 칸씩 늘어지고 그림이 안 보이던 메일들 ─────────────────────

def test_510_deep_unclosed_tags_and_missing_head_end():
    from app.services.mail_html import html_to_markdown

    table = "<table><tr><td><p class=MsoNormal>컬럼명1<o:p></o:p></p></td><td><p class=MsoNormal>컬럼명2<o:p></o:p></p></td></tr>" \
            "<tr><td>내용1</td><td>내용2</td></tr></table>"
    want = "| 컬럼명1 | 컬럼명2 |\n| --- | --- |\n| 내용1 | 내용2 |"
    deep = "<p>" + "<span style='font-family:맑은 고딕'>" * 800 + "머리글</p>" + table          # 닫지 않은 span 800겹(전에는 변환 실패)
    assert want in html_to_markdown(deep)[0]
    no_head_end = "<html><head><meta charset=utf-8><style>p{}</style><body>" + table + "</body></html>"   # </head> 없음(전에는 본문이 통째로 사라짐)
    assert html_to_markdown(no_head_end)[0] == want
    assert html_to_markdown("<html><body>" + table)[0] == want                             # <o:p> 는 문단이 아님


def test_510_fallback_text_keeps_cells_on_one_line():
    text = mail_drafts.html_to_text("<table><tr><td><p class=MsoNormal>컬럼명1</p></td><td><p>컬럼명2</p></td></tr><tr><td>내용1</td><td>내용2</td></tr></table>")
    lines = [line.strip() for line in text.split("\n") if line.strip()]
    assert lines == ["| 컬럼명1 | 컬럼명2", "| 내용1 | 내용2"]


def _related_mail(subject, html, image_headers, plain=None):
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = "김서연 <seoyeon@example.com>"
    msg["To"] = "팀장님 <leader@example.com>"
    msg["Date"] = format_datetime(clock.now() - timedelta(hours=2))
    msg["Message-ID"] = f"<{subject.encode('utf-8').hex()[:24]}@example.com>"
    if html is None:
        msg.set_content(plain)
        msg.add_attachment(b"\x89PNG" + b"7" * 9000, maintype="image", subtype="png", **image_headers)
        return msg.as_bytes()
    msg.set_content(plain or "글자 본문")
    msg.add_alternative(html, subtype="html")
    part = msg.get_payload()[1]
    part.add_related(b"\x89PNG" + b"7" * 9000, maintype="image", subtype="png", **image_headers)
    return msg.as_bytes()


def test_510_images_by_case_filename_and_plain_placeholder(env):
    owner, box, p1 = env["owner"], env["box"], env["p1"]
    box.append(_related_mail(f"[{p1}] 대문자 cid", '<p>그림</p><img src="cid:IMAGE001.PNG@01DB1234">',
                             {"cid": "<image001.png@01db1234>", "filename": "image001.png"}))
    box.append(_related_mail(f"[{p1}] 파일 이름 그림", '<p>그림</p><img src="image002.png">',
                             {"cid": "<x2@y>", "filename": "image002.png"}))
    box.append(_related_mail(f"[{p1}] 글자 본문 그림", None, {"filename": "image003.png", "cid": "<image003.png@01DB>"},
                             plain="아래 그래프입니다.\n[cid:image003.png@01DB]\n끝."))
    _fetch(owner)
    items = owner.get("/api/mail-drafts").json()["items"]
    for item in items:
        draft = owner.get(f"/api/mail-drafts/{item['id']}").json()
        assert "](/api/mail-drafts/" in draft["body"], (item["subject"], draft["body"], draft["source"])
        assert draft["source"]["images"] == 1 and draft["format"] == 3
    plain = next(i for i in items if "글자 본문" in i["subject"])
    src = owner.get(f"/api/mail-drafts/{plain['id']}").json()["source"]
    assert src["part"] == "plain" and "[cid:" not in owner.get(f"/api/mail-drafts/{plain['id']}").json()["body"]


def test_510_source_record_has_no_content(env):
    owner, box, p1 = env["owner"], env["box"], env["p1"]
    box.append(_html_mail(f"[{p1}] 비밀 수치 측정", 1))
    _fetch(owner)
    draft = owner.get(f"/api/mail-drafts/{owner.get('/api/mail-drafts').json()['items'][0]['id']}").json()
    src = draft["source"]
    assert src["part"] == "html" and src["tables"] == 1 and src["cid_refs"] == 2 and src["images"] == 1 and not src["error"]
    assert src["mime"].startswith("multipart/mixed[multipart/alternative[text/plain,multipart/related[text/html")
    assert "91%" not in json.dumps(src, ensure_ascii=False) and "수율" not in json.dumps(src, ensure_ascii=False)


# ── 511 — 여러 건 한 번에 지우기 · 나중에 · 같은 보낸 사람 · 보낸 사람 막기 ─────────────────────

def test_511_bulk_ignore_later_and_undo(env):
    owner, box, p1 = env["owner"], env["box"], env["p1"]
    ad = ("광고", "promo@ads.example.com")
    box.extend([_mail("연말 특가 안내", 1, sender=ad), _mail("신제품 출시", 1, sender=ad), _mail(f"[{p1}] 측정", 1)])
    _fetch(owner)
    items = owner.get("/api/mail-drafts").json()["items"]
    ads = [i["id"] for i in items if i["from"]["address"] == ad[1]]
    keep = next(i["id"] for i in items if i["from"]["address"] != ad[1])
    out = owner.post("/api/mail-drafts/decide-many", json={"ids": ads, "status": "ignored"}).json()
    assert out["changed"] == 2 and sorted(out["ids"]) == sorted(ads)
    listing = owner.get("/api/mail-drafts").json()
    assert [i["id"] for i in listing["items"]] == [keep] and listing["counts"]["ignored"] == 2       # 할 일에서 빠짐
    csv_text = owner.get("/api/mail-drafts/log.csv").text
    assert csv_text.count("관련 없음") >= 2                                                           # 사람의 결정 — 분류 기록에
    back = owner.post("/api/mail-drafts/decide-many", json={"ids": ads, "status": "new"}).json()       # 되돌리기
    assert back["changed"] == 2 and len(owner.get("/api/mail-drafts").json()["items"]) == 3
    later = owner.post("/api/mail-drafts/decide-many", json={"ids": [*ads, "없는초안"], "status": "later"}).json()
    assert later["changed"] == 2 and later["skipped"] == 1
    owner.post(f"/api/mail-drafts/{keep}/save", json={"project_id": p1})
    saved = owner.post("/api/mail-drafts/decide-many", json={"ids": [keep], "status": "ignored"}).json()
    assert saved["changed"] == 0 and saved["skipped"] == 1                                            # 저장한 것은 건너뜀
    assert owner.post("/api/mail-drafts/decide-many", json={"ids": ads, "status": "saved"}).status_code == 400


def test_511_mute_sender(env):
    owner, box, state = env["owner"], env["box"], env["state"]
    ad = ("광고", "Promo@Ads.example.com")
    box.extend([_mail("연말 특가 안내", 2, sender=ad), _mail("일반 메일", 2)])
    _fetch(owner)
    out = owner.post("/api/mail-drafts/mute", json={"addresses": ["promo@ads.example.com"]}).json()
    assert out["ignored"] == 1 and out["muted"][0]["address"] == "promo@ads.example.com"            # 이미 받은 것도 관련 없음으로
    listing = owner.get("/api/mail-drafts").json()
    assert len(listing["items"]) == 1 and listing["muted"][0]["address"] == "promo@ads.example.com"
    before = owner.get("/api/mail-drafts/log.csv").text.count("\n")
    box.append(_mail("새해 특가", 1, sender=ad))                                                       # 막은 뒤 새로 온 광고
    assert _fetch(owner)["result"]["new"] == 1
    listing = owner.get("/api/mail-drafts").json()
    assert len(listing["items"]) == 1 and listing["counts"]["ignored"] == 2                           # 바로 관련 없음 칸으로
    muted = next(i for i in owner.get("/api/mail-drafts?status=ignored").json()["items"] if i["subject"] == "새해 특가")
    assert muted["muted"] is True
    assert owner.get("/api/mail-drafts/log.csv").text.count("\n") == before                            # 자동 처리는 분류 기록에 넣지 않음
    assert _fetch(owner)["result"]["new"] == 0                                                         # 다시 가져오지 않음
    out = owner.post("/api/mail-drafts/mute", json={"addresses": ["promo@ads.example.com"], "mute": False}).json()
    assert out["muted"] == [] and owner.get("/api/mail-drafts").json()["muted"] == []
    assert owner.post("/api/mail-drafts/mute", json={"addresses": ["주소아님"]}).status_code == 400
