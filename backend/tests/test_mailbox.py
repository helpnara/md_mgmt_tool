"""메일 서버(IMAP) 연결 시험 (TODO 475) — 가짜 IMAP 으로 설정 · 비밀번호 · 폴더 이름 · 읽기 전용 · 머리 · 오류 · 권한."""
from __future__ import annotations

import imaplib
import json

import pytest
from fastapi.testclient import TestClient

from app.config import get_settings
from app.services import mailbox

from email.header import Header

# 사내 메일처럼 제목은 UTF-8, 보낸 사람 이름은 EUC-KR 로 인코딩된 머리
HEADER = (f"Subject: {Header('주간 설비 점검 결과', 'utf-8').encode()}\r\n"
          f"From: {Header('김서연', 'euc-kr').encode()} <seoyeon@example.com>\r\n"
          "Date: Tue, 15 Dec 2026 09:30:00 +0900\r\n\r\n").encode("ascii")


class FakeImap:
    capabilities = ("IMAP4REV1", "AUTH=PLAIN", "IDLE")

    def __init__(self, state):
        self.state = state

    def login(self, user, password):
        if password != "pw-ok":
            raise imaplib.IMAP4.error("b'AUTHENTICATE failed.'")
        self.state["login"] = user

    def list(self):
        korean = mailbox.encode_folder("받은편지함/느린나이테").encode("ascii")
        return "OK", [b'(\\HasNoChildren) "/" INBOX', b'(\\HasNoChildren) "/" "' + korean + b'"',
                      b'(\\Noselect \\HasChildren) "/" "[Gmail]"']

    def select(self, name, readonly=False):
        self.state["select"] = (name, readonly)
        return "OK", [b"2"]

    def fetch(self, ids, what):
        self.state["fetch"] = (ids, what)
        return "OK", [(b'1 (BODYSTRUCTURE (("text" "plain") ("application" "pdf" NIL NIL NIL "base64" 10 NIL ("attachment" ("filename" "a.pdf")))) BODY[HEADER.FIELDS (SUBJECT FROM DATE)] {200}', HEADER), b")",
                      (b"2 (BODY[HEADER.FIELDS (SUBJECT FROM DATE)] {200}", HEADER),
                      b' BODYSTRUCTURE (("text" "plain") ("image" "png" NIL NIL NIL "base64" 10 NIL ("attachment" NIL)) ("x" "y" NIL NIL NIL "base64" 1 NIL ("ATTACHMENT" NIL))))']

    def logout(self):
        self.state["logout"] = True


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
    monkeypatch.setattr(mailbox, "_connect", lambda data: FakeImap(state))
    from app.main import app

    with TestClient(app, client=("127.0.0.1", 51201)) as owner, \
            TestClient(app, client=("10.0.0.7", 51202)) as leader, \
            TestClient(app, client=("10.0.0.5", 51203)) as member:
        assert owner.put("/api/people", json={"people": [
            {"name": "팀장님", "leader": True, "ips": ["10.0.0.7"]}, {"name": "가팀원", "ips": ["10.0.0.5"]}]}).status_code == 200
        yield {"owner": owner, "leader": leader, "member": member, "state": state, "home": tmp_path / "home", "vault": tmp_path / "vault"}
    who.forget()
    get_settings.cache_clear()


def test_folder_names_round_trip():
    for name in ("INBOX", "받은편지함/느린나이테", "보낸 편지함", "A&B", "업무-2026"):
        assert mailbox.decode_folder(mailbox.encode_folder(name)) == name
    # RFC 3501 5.1.3 의 예
    assert mailbox.encode_folder("~peter/mail/台北/日本語") == "~peter/mail/&U,BTFw-/&ZeVnLIqe-"
    assert mailbox.decode_folder("~peter/mail/&U,BTFw-/&ZeVnLIqe-") == "~peter/mail/台北/日本語"


def test_settings_password_never_returned_and_per_person(env):
    owner = env["owner"]
    saved = owner.put("/api/mailbox", json={"host": "mail.example.com", "port": 993, "security": "ssl",
                                            "user": "leader@example.com", "password": "pw-ok", "folder": "받은편지함/느린나이테"}).json()
    assert saved["has_password"] is True and "pw-ok" not in json.dumps(saved) and saved["owner"] == "팀장님"
    stored = json.loads((env["home"] / "mail-config.json").read_text(encoding="utf-8"))
    assert stored["accounts"]["팀장님"]["user"] == "leader@example.com"      # 사람별(474) — 팀원은 나중에 칸만 더한다
    assert "pw-ok" not in "".join(p.read_text(encoding="utf-8", errors="ignore") for p in env["vault"].rglob("*") if p.is_file())
    assert owner.put("/api/mailbox", json={"user": "x"}).json()["has_password"] is True       # 비번은 그대로
    assert owner.put("/api/mailbox", json={"clear_password": True}).json()["has_password"] is False
    assert owner.put("/api/mailbox", json={"host": "https://mail.example.com"}).status_code == 400
    assert owner.put("/api/mailbox", json={"port": 0}).status_code == 400


def test_connection_reads_only_and_lists(env):
    owner, state = env["owner"], env["state"]
    owner.put("/api/mailbox", json={"host": "mail.example.com", "user": "leader@example.com", "password": "pw-ok", "folder": "받은편지함/느린나이테"})
    result = owner.post("/api/mailbox/test").json()
    assert result["ok"] and result["steps"][-1] == "최근 메일 머리"
    assert "받은편지함/느린나이테" in result["folders"] and "[Gmail]" not in result["folders"]
    assert state["select"] == ('"' + mailbox.encode_folder("받은편지함/느린나이테") + '"', True)   # 한글 폴더 · 읽기 전용(EXAMINE)
    assert "BODY.PEEK" in state["fetch"][1] and state["logout"] is True       # 읽음 표시를 바꾸지 않음
    first, second = result["messages"][1], result["messages"][0]               # 새 것 먼저
    assert first["subject"] == "주간 설비 점검 결과" and first["from"] == "김서연" and first["date"] == "2026-12-15 09:30"
    assert first["attachments"] == 1 and second["attachments"] == 2


def test_errors_are_explained(env):
    owner = env["owner"]
    assert owner.post("/api/mailbox/test").status_code == 400                # 아직 설정 없음
    owner.put("/api/mailbox", json={"host": "mail.example.com", "user": "leader@example.com", "password": "wrong"})
    bad = owner.post("/api/mailbox/test")
    assert bad.status_code == 400 and "로그인에 실패" in bad.json()["detail"] and "사용자 이름" in bad.json()["detail"]
    FakeImap.capabilities = ("IMAP4REV1", "AUTH=XOAUTH2")
    try:
        assert "OAuth2" in owner.post("/api/mailbox/test").json()["detail"]
    finally:
        FakeImap.capabilities = ("IMAP4REV1", "AUTH=PLAIN", "IDLE")


def test_unreachable_server_message(env, monkeypatch):
    owner = env["owner"]
    owner.put("/api/mailbox", json={"host": "mail.example.com", "user": "u", "password": "pw-ok"})

    def refuse(data):
        raise ConnectionRefusedError(111, "refused")

    monkeypatch.setattr(mailbox, "_connect", refuse)
    detail = owner.post("/api/mailbox/test").json()["detail"]
    assert "거절" in detail and "mail.example.com:993" in detail


def test_only_server_pc(env):
    for who in ("leader", "member"):
        assert env[who].get("/api/mailbox").status_code == 403, who
        assert env[who].post("/api/mailbox/test").status_code == 403, who


class FakePop:
    """476 — 사내 Exchange POP3(995). 오래된 것부터 1 · 2 · 3 번."""

    def __init__(self, state):
        self.state = state

    def getwelcome(self):
        return b"+OK The Microsoft Exchange POP3 service is ready."

    def capa(self):
        return {"TOP": [], "UIDL": [], "USER": []}

    def user(self, name):
        self.state["user"] = name

    def pass_(self, password):
        if password != "pw-ok":
            raise mailbox.poplib.error_proto("-ERR Logon failure: unknown user name or bad password.")

    def stat(self):
        return 3, 9000

    def uidl(self):
        return b"+OK", [b"1 AAA1", b"2 AAA2", b"3 AAA3"], 30

    def top(self, number, lines):
        self.state.setdefault("top", []).append((number, lines))
        kind = b"multipart/mixed; boundary=x" if number == 3 else b"text/plain"
        return b"+OK", HEADER.replace(b"\r\n\r\n", b"").split(b"\r\n") + [b"Content-Type: " + kind], 100

    def dele(self, number):   # 쓰면 안 된다
        self.state["dele"] = number

    def quit(self):
        self.state["quit"] = True


def test_pop3_reads_inbox_heads_without_deleting(env, monkeypatch):
    owner, state = env["owner"], env["state"]
    monkeypatch.setattr(mailbox, "_connect_pop", lambda data: FakePop(state))
    saved = owner.put("/api/mailbox", json={"protocol": "pop3", "host": "mail.example.com", "port": 995, "user": "domain\\leader",
                                            "password": "pw-ok"}).json()
    assert saved["protocol"] == "pop3"
    result = owner.post("/api/mailbox/test").json()
    assert result["protocol"] == "pop3" and result["folders"] == ["받은편지함"] and result["total"] == 3
    assert [m["uid"] for m in result["messages"]] == ["AAA3", "AAA2", "AAA1"]          # 새 것 먼저
    assert [n for n, _ in state["top"]] == [3, 2, 1] and all(lines == 0 for _, lines in state["top"])   # 머리만
    assert result["messages"][0]["has_attachments"] is True and result["messages"][1]["has_attachments"] is False
    assert result["messages"][0]["subject"] == "주간 설비 점검 결과" and result["messages"][0]["from"] == "김서연"
    assert "dele" not in state and state["quit"] is True and state["user"] == "domain\\leader"
    assert "POP3" in result["welcome"] and result["uidl"] is True
    owner.put("/api/mailbox", json={"password": "wrong"})
    bad = owner.post("/api/mailbox/test")
    assert bad.status_code == 400 and "로그인에 실패" in bad.json()["detail"]


def test_protocol_mismatch_explained(env, monkeypatch):
    owner = env["owner"]
    owner.put("/api/mailbox", json={"protocol": "imap", "host": "mail.example.com", "port": 995, "user": "u", "password": "pw-ok"})

    def pop_answers(data):
        raise imaplib.IMAP4.error("invalid greeting: +OK The Microsoft Exchange POP3 service is ready.")

    monkeypatch.setattr(mailbox, "_connect", pop_answers)
    detail = owner.post("/api/mailbox/test").json()["detail"]
    assert "POP3 서버입니다" in detail and "방식을 POP3 로" in detail
    assert owner.put("/api/mailbox", json={"protocol": "smtp"}).status_code == 400
