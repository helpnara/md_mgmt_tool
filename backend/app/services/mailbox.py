"""메일 서버(IMAP) 연결 시험 (TODO 475 · 474 의 1단계).

설정 › 시험에서 사내 Exchange 의 IMAP 주소 · 포트 · 보안 · 계정 · 비밀번호 · 폴더를 적고 [연결 시험] —
서버 PC 에서 메일 서버에 닿는지 · 로그인이 되는지 · 폴더 목록 · 그 폴더의 최근 메일 10통(제목 · 보낸 사람 · 날짜 · 첨부 수)을 본다.

* **읽기만** — 폴더는 EXAMINE(읽기 전용)으로 열고 머리만 BODY.PEEK 로 받는다. 메일을 지우거나 옮기지 않고 읽음 표시도 바꾸지 않는다.
* 설정 · 비밀번호는 **데이터 폴더 밖** 프로그램 폴더의 `mail-config.json` (471 의 LLM 키와 같은 방식 — 백업 · 내보내기에
  섞이지 않고, 업데이트가 건드리지 않고, 화면에 비밀번호를 돌려주지 않는다). 받은 메일 내용은 어디에도 남기지 않는다.
* **사람별 설정**(이름 → 계정) — 지금은 팀장 한 사람. 팀원으로 넓힐 때 칸만 더한다(474).
* 관리자(서버 PC)만.
"""
from __future__ import annotations

import base64
import email
import imaplib
import json
import os
import re
import socket
import ssl
import tempfile
import time
from email.header import decode_header, make_header
from email.utils import parseaddr, parsedate_to_datetime
from pathlib import Path
from typing import Any

from ..config import program_home

CONFIG_FILE = "mail-config.json"
SECURITY = ("ssl", "starttls", "none")
ACCOUNT_DEFAULTS: dict[str, Any] = {"host": "", "port": 993, "security": "ssl", "verify_tls": True,
                                    "user": "", "password": "", "folder": "INBOX"}
RECENT = 10
CONNECT_TIMEOUT = 20


class MailError(Exception):
    def __init__(self, message: str, status: int = 502):
        super().__init__(message)
        self.status = status


def config_path() -> Path:
    return program_home() / CONFIG_FILE


def _load_all() -> dict[str, Any]:
    try:
        data = json.loads(config_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"accounts": {}}
    accounts = data.get("accounts") if isinstance(data, dict) else None
    return {"accounts": accounts if isinstance(accounts, dict) else {}}


def load(owner: str) -> dict[str, Any]:
    raw = _load_all()["accounts"].get(owner) or {}
    out = dict(ACCOUNT_DEFAULTS)
    for key, default in ACCOUNT_DEFAULTS.items():
        value = raw.get(key) if isinstance(raw, dict) else None
        if isinstance(value, type(default)) and not (type(default) is int and isinstance(value, bool)):
            out[key] = value
    return out


def _write(data: dict[str, Any]) -> None:
    path = config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, tmp = tempfile.mkstemp(prefix=".mail-", suffix=".json", dir=str(path.parent))
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as out:
            json.dump(data, out, ensure_ascii=False, indent=2)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def public(owner: str) -> dict[str, Any]:
    data = load(owner)
    return {"owner": owner, "host": data["host"], "port": data["port"], "security": data["security"],
            "verify_tls": data["verify_tls"], "user": data["user"], "folder": data["folder"],
            "has_password": bool(data["password"]), "config_file": str(config_path())}


def save(owner: str, changes: dict[str, Any]) -> dict[str, Any]:
    data = load(owner)
    if changes.get("host") is not None:
        host = str(changes["host"]).strip()
        if host and (not re.fullmatch(r"[A-Za-z0-9.\-]+", host)):
            raise MailError("서버 주소는 mail.example.com 이나 10.0.0.5 처럼 이름 · 주소만 적어 주세요(https:// · 포트 없이).", 400)
        data["host"] = host
    if changes.get("port") is not None:
        port = int(changes["port"])
        if not 1 <= port <= 65535:
            raise MailError("포트는 1 ~ 65535 사이로 적어 주세요(IMAP 은 보통 993).", 400)
        data["port"] = port
    if changes.get("security") is not None:
        if changes["security"] not in SECURITY:
            raise MailError("보안 방식이 올바르지 않습니다.", 400)
        data["security"] = changes["security"]
    if changes.get("verify_tls") is not None:
        data["verify_tls"] = bool(changes["verify_tls"])
    if changes.get("user") is not None:
        data["user"] = str(changes["user"]).strip()
    if changes.get("folder") is not None:
        data["folder"] = str(changes["folder"]).strip() or "INBOX"
    if changes.get("clear_password"):
        data["password"] = ""
    elif changes.get("password"):
        data["password"] = str(changes["password"])
    everything = _load_all()
    everything["accounts"][owner] = data
    _write(everything)
    return public(owner)


# ── IMAP 의 폴더 이름 — 수정 UTF-7 (RFC 3501 5.1.3). 한글 폴더 "받은편지함/느린나이테" 를 주고받으려면 이 변환이 필요하다 ──

def decode_folder(name: str) -> str:
    out, i = [], 0
    while i < len(name):
        ch = name[i]
        if ch != "&":
            out.append(ch)
            i += 1
            continue
        end = name.find("-", i)
        if end == -1:
            out.append(name[i:])
            break
        chunk = name[i + 1:end]
        if not chunk:
            out.append("&")
        else:
            b64 = chunk.replace(",", "/")
            b64 += "=" * (-len(b64) % 4)
            out.append(base64.b64decode(b64).decode("utf-16-be"))
        i = end + 1
    return "".join(out)


def encode_folder(name: str) -> str:
    out, buffer = [], []

    def flush() -> None:
        if buffer:
            raw = "".join(buffer).encode("utf-16-be")
            out.append("&" + base64.b64encode(raw).decode("ascii").rstrip("=").replace("/", ",") + "-")
            buffer.clear()

    for ch in name:
        if 0x20 <= ord(ch) <= 0x7E:
            flush()
            out.append("&-" if ch == "&" else ch)
        else:
            buffer.append(ch)
    flush()
    return "".join(out)


def _quote(name: str) -> str:
    return '"' + name.replace("\\", "\\\\").replace('"', '\\"') + '"'


_LIST_LINE = re.compile(rb'^\((?P<flags>[^)]*)\) (?P<delim>"[^"]*"|NIL) (?P<name>.+)$')


def _folder_names(lines: list[Any]) -> list[str]:
    names = []
    for line in lines:
        if not isinstance(line, bytes):
            continue
        found = _LIST_LINE.match(line)
        if not found:
            continue
        if b"\\Noselect" in found.group("flags") or b"\\NoSelect" in found.group("flags"):
            continue
        raw = found.group("name").strip()
        if raw.startswith(b'"') and raw.endswith(b'"'):
            raw = raw[1:-1].replace(b'\\"', b'"').replace(b"\\\\", b"\\")
        names.append(decode_folder(raw.decode("ascii", errors="replace")))
    return names


def _text(value: str | None) -> str:
    if not value:
        return ""
    try:
        return str(make_header(decode_header(value))).strip()
    except Exception:  # noqa: BLE001 — 깨진 머리는 그대로
        return value.strip()


def _attachments(structure: bytes) -> int:
    # BODYSTRUCTURE 안의 "attachment" 처리 방식(Content-Disposition) 수 — 첨부 수의 어림
    return len(re.findall(rb'\("attachment"', structure, flags=re.IGNORECASE))


def _connect(data: dict[str, Any]) -> imaplib.IMAP4:
    context = ssl.create_default_context()
    if not data["verify_tls"]:
        context.check_hostname = False
        context.verify_mode = ssl.CERT_NONE
    if data["security"] == "ssl":
        return imaplib.IMAP4_SSL(data["host"], data["port"], ssl_context=context, timeout=CONNECT_TIMEOUT)
    client = imaplib.IMAP4(data["host"], data["port"], timeout=CONNECT_TIMEOUT)
    if data["security"] == "starttls":
        client.starttls(ssl_context=context)
    return client


def _explain(exc: Exception, data: dict[str, Any]) -> MailError:
    where = f"{data['host']}:{data['port']}"
    if isinstance(exc, ssl.SSLCertVerificationError):
        return MailError(f"메일 서버 인증서를 믿을 수 없습니다({where}) — 사내 인증서라면 [인증서 확인] 을 끄고 다시 시험해 보세요. {exc}")
    if isinstance(exc, ssl.SSLError):
        return MailError(f"보안 연결(SSL)에 실패했습니다({where}) — 보안 방식(SSL/TLS · STARTTLS)과 포트가 맞는지 확인해 주세요. {exc}")
    if isinstance(exc, (socket.timeout, TimeoutError)):
        return MailError(f"메일 서버가 {CONNECT_TIMEOUT}초 안에 답하지 않았습니다({where}) — 서버 PC 에서 그 주소 · 포트로 닿는지(사내망 · 방화벽) 확인해 주세요.", 504)
    if isinstance(exc, socket.gaierror):
        return MailError(f"메일 서버 이름을 찾지 못했습니다({data['host']}) — 주소를 확인해 주세요.")
    if isinstance(exc, ConnectionRefusedError):
        return MailError(f"메일 서버가 연결을 거절했습니다({where}) — 포트가 맞는지, IMAP 이 켜져 있는지 확인해 주세요.")
    if isinstance(exc, OSError):
        return MailError(f"메일 서버에 연결하지 못했습니다({where}): {exc}")
    return MailError(f"메일 서버와 주고받다 실패했습니다: {type(exc).__name__} {exc}")


def test(owner: str) -> dict[str, Any]:
    """연결 → 로그인 → 폴더 목록 → 폴더를 읽기 전용으로 열어 최근 메일 머리 10통. 아무것도 바꾸지 않는다."""
    data = load(owner)
    if not data["host"] or not data["user"]:
        raise MailError("서버 주소와 계정을 먼저 적고 저장해 주세요.", 400)
    if not data["password"]:
        raise MailError("비밀번호를 먼저 적고 저장해 주세요.", 400)
    steps: list[str] = []
    started = time.perf_counter()
    try:
        client = _connect(data)
    except Exception as exc:  # noqa: BLE001
        raise _explain(exc, data) from exc
    steps.append("연결")
    try:
        capabilities = sorted(str(c) for c in getattr(client, "capabilities", ()) or ())
        if "LOGINDISABLED" in capabilities:
            raise MailError("이 서버는 이 보안 방식에서 비밀번호 로그인을 막아 두었습니다(LOGINDISABLED) — 보안 방식을 SSL/TLS 나 STARTTLS 로 바꿔 보세요.", 400)
        try:
            client.login(data["user"], data["password"])
        except imaplib.IMAP4.error as exc:
            oauth_only = any(c.startswith("AUTH=XOAUTH2") or c.startswith("AUTH=OAUTHBEARER") for c in capabilities) \
                and not any(c in ("AUTH=PLAIN", "AUTH=LOGIN") for c in capabilities)
            hint = (" 이 서버는 OAuth2(브라우저 로그인)만 받는 것 같습니다 — 일반 비밀번호로는 들어갈 수 없고 IT 의 앱 등록이 필요할 수 있습니다."
                    if oauth_only else " 계정(보통 메일 주소 전체 또는 사번) · 비밀번호를 확인해 주세요. 썬더버드 계정 설정의 '사용자 이름' 과 같게 적습니다.")
            raise MailError(f"로그인에 실패했습니다: {exc}.{hint}", 400) from exc
        steps.append("로그인")
        status, lines = client.list()
        folders = _folder_names(lines or []) if status == "OK" else []
        steps.append("폴더 목록")
        status, info = client.select(_quote(encode_folder(data["folder"])), readonly=True)
        if status != "OK":
            raise MailError(f"폴더 '{data['folder']}' 를 열 수 없습니다 — 아래 폴더 목록의 이름을 그대로 적어 주세요. ({info})", 400)
        total = int(info[0]) if info and info[0] and info[0].isdigit() else 0
        steps.append("폴더 열기(읽기 전용)")
        messages: list[dict[str, Any]] = []
        if total:
            first = max(1, total - RECENT + 1)
            status, rows = client.fetch(f"{first}:{total}", "(BODY.PEEK[HEADER.FIELDS (SUBJECT FROM DATE)] BODYSTRUCTURE)")
            if status == "OK":
                # 응답 모양: (b'n (BODYSTRUCTURE … BODY[…] {len}', 머리) 다음에 b')' — 서버에 따라 BODYSTRUCTURE 가 머리 뒤(b' BODYSTRUCTURE …)')에 온다
                for row in rows or []:
                    if isinstance(row, tuple) and len(row) >= 2:
                        head = email.message_from_bytes(row[1])
                        name, address = parseaddr(_text(head.get("From")))
                        try:
                            when = parsedate_to_datetime(head.get("Date")).strftime("%Y-%m-%d %H:%M") if head.get("Date") else ""
                        except (TypeError, ValueError):
                            when = ""
                        messages.append({"date": when, "from": name or address, "address": address,
                                         "subject": _text(head.get("Subject")) or "(제목 없음)", "attachments": _attachments(row[0])})
                    elif isinstance(row, bytes) and messages:
                        messages[-1]["attachments"] += _attachments(row)
            messages.reverse()   # 새 것 먼저
        steps.append("최근 메일 머리")
        return {"ok": True, "elapsed_ms": round((time.perf_counter() - started) * 1000), "steps": steps,
                "capabilities": capabilities, "folders": folders[:200], "folder": data["folder"],
                "total": total, "messages": messages}
    except MailError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise _explain(exc, data) from exc
    finally:
        try:
            client.logout()
        except Exception:  # noqa: BLE001
            pass
