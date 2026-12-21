"""메일 초안함 (TODO 477 · 474 ①) — 받은편지함 메일을 진행일지 **초안**으로 모아 두고, 사람이 과제를 골라 저장한다.

흐름: [새 메일 가져오기](누를 때만 · 기간 기본 14일) → 받은편지함에서 기간 안의 **새** 메일만 받아(POP3 RETR · IMAP BODY.PEEK —
지우지 않음 · 읽음 표시 안 바꿈) → 메일 한 통 = 초안 한 장(머리 · 다듬은 본문 · 첨부 사본 · 과제 후보 1 ~ 3 과 까닭)
→ 팀장이 [진행일지로 저장](과제 고름 · 첨부 빼기 · 본문 고침) / [관련 없음] / [나중에].

* **분류 기록(474 5절 3번):** 사람이 결정할 때마다 그 메일의 특징(보낸 주소 · 도메인 · 받는 사람 수 · 참조 · 제목 낱말 · 첨부 ·
  회신 · 전달 · 자동 발송 머리 · 회의 초대)과 규칙이 고른 과제 후보 · 사람이 고른 과제(몇 번째 후보였나)를 한 줄씩 남긴다.
  본문 · 첨부 내용은 남기지 않는다. 이 기록으로 필터 · 매핑 규칙을 키운다(CSV 로 내려받기).
* **보관:** 데이터 폴더의 `.mail-drafts/` — **백업에 넣지 않고**(메일 본문 · 첨부 사본), 되살리기도 건드리지 않는다.
  저장 · 관련 없음으로 처리한 초안은 30일 뒤 지운다(첨부 사본 포함). 본 메일의 고유 번호(seen)는 남겨 같은 메일을 다시 넣지 않는다.
* LLM 요약 · 팀장 확인할 일은 다음 판(474 ②). 지금 초안은 메일 머리 + 회신 인용 · 서명을 걷어 낸 본문.
"""
from __future__ import annotations

import contextvars
import csv
import email
import email.policy
import hashlib
import html
import io
import json
import os
import re
import shutil
import sqlite3
import tempfile
import threading
import time
from datetime import datetime, timedelta, timezone
from email.utils import getaddresses, parseaddr, parsedate_to_datetime
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import quote
from typing import Any

from .. import clock
from ..config import get_settings
from . import mail_html, mailbox

ROOT_NAME = ".mail-drafts"
STATE_FILE = "state.json"
LOG_FILE = "mail-decisions.jsonl"
STATUSES = ("new", "later", "saved", "already", "ignored")
STATUS_LABELS = {"new": "새 메일", "later": "나중에", "saved": "저장됨", "already": "이미 반영", "ignored": "관련 없음"}
# 485 — 과제를 바르게 맞힌 결정(맞힘률 · 학습에 같은 무게)
MAPPED_DECISIONS = ("진행일지로 저장", "이미 진행일지 반영")
DEFAULT_DAYS = 14
MAX_DAYS = 120
MAX_NEW_PER_FETCH = 100     # 한 번에 새로 넣는 메일 — 넘으면 "더 있음" 으로 알리고 다음에 이어서
MAX_SCAN = 3000             # 받은편지함에서 거슬러 읽는 머리 수의 한도
OLDER_STREAK_STOP = 5       # 기간보다 오래된 머리가 이만큼 이어지면 그만 거슬러 읽는다(POP3 는 날짜로 거를 수 없다)
KEEP_DONE_DAYS = 30
LOG_KEEP_DAYS = 92
BODY_MAX = 60_000            # 509 — 표 · 전달 내용까지 담도록 늘림(전에는 20,000)
FORMAT = 3                   # 509 — 초안 모양: 2 = HTML 본문을 마크다운으로(표 · 그림 · 전달 내용), 3 = 510 깊은 꾸밈 · </head> 빠짐 · 본문 읽기 기록. 없으면 예전(글자만)
BODY_IMAGE_MIN = 5_000       # 본문 속 그림이 이보다 작으면 넣지 않는다(구분선 · 아이콘 · 작은 로고)
FORWARD_HEAD_MAX = 200       # 인용 위에 적은 글이 이보다 짧고 회신이 아니면 전달로 본다 — 아래를 끊지 않는다

_lock = threading.RLock()


class MailDraftError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


# ── 자리 ────────────────────────────────────────────────────────────────

# 502 — 팀원별 메일 초안함: 초안 · 상태(본 메일 · 학습) · 진행 · 자동 가져오기 · 분류 기록을 **사람마다**.
# 지금 누구의 초안함인가는 요청(또는 자동 가져오기 회차)마다 정한다 — 팀장은 예전 자리(.mail-drafts/) 그대로,
# 팀원은 .mail-drafts/~people/<이름>/ (팀장 초안함 목록 · 정리는 초안 폴더(16자리)만 보므로 섞이지 않는다).
_owner_var: contextvars.ContextVar[str | None] = contextvars.ContextVar("mail_owner", default=None)


def current_owner() -> str:
    return _owner_var.get() or default_owner()


def use_owner(name: str):
    """이 요청 · 회차의 초안함 주인을 정한다. 돌려받은 표로 `_owner_var.reset` 한다."""
    return _owner_var.set(name)


def _is_leader_box(name: str) -> bool:
    return name == default_owner()


def root() -> Path:
    base = get_settings().vault_dir / ROOT_NAME
    owner = _owner_var.get()
    if not owner or _is_leader_box(owner):
        return base
    return base / "~people" / re.sub(r"[^0-9A-Za-z가-힣._-]", "_", owner)[:60]


def allowed_targets(conn: sqlite3.Connection) -> set[str] | None:
    """502 — 팀원의 초안함은 자기가 담당인 과제와 검토 담당인 접수에만 넣는다. 팀장 · 관리자는 제한 없음(None)."""
    owner = current_owner()
    if _is_leader_box(owner):
        return None
    from ..permissions import member_intakes

    rows = conn.execute("SELECT project_id FROM project_owner WHERE name = ?", (owner,)).fetchall()
    return {row["project_id"] for row in rows} | set(member_intakes(conn, owner))


def _draft_dir(draft_id: str) -> Path:
    if not re.fullmatch(r"[0-9a-f]{12,40}", draft_id or ""):
        raise MailDraftError("초안 번호가 올바르지 않습니다.", 404)
    return root() / draft_id


def _write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, tmp = tempfile.mkstemp(prefix=".tmp-", suffix=".json", dir=str(path.parent))
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as out:
            json.dump(data, out, ensure_ascii=False, indent=1)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def _read_json(path: Path, default: Any) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def _state() -> dict[str, Any]:
    data = _read_json(root() / STATE_FILE, {})
    data = data if isinstance(data, dict) else {}
    for key in ("seen", "threads", "senders", "muted"):
        if not isinstance(data.get(key), dict):
            data[key] = {}
    return data


def _save_state(data: dict[str, Any]) -> None:
    _write_json(root() / STATE_FILE, data)


def _load(draft_id: str) -> dict[str, Any]:
    data = _read_json(_draft_dir(draft_id) / "draft.json", None)
    if not isinstance(data, dict):
        raise MailDraftError("초안을 찾을 수 없습니다.", 404)
    return data


def _save(draft: dict[str, Any]) -> None:
    _write_json(_draft_dir(draft["id"]) / "draft.json", draft)


# ── 메일 읽기 ──────────────────────────────────────────────────────────

class _Text(HTMLParser):
    """글자만 뽑기 — 마크다운 변환(mail_html)이 실패했을 때의 마지막 길. 510 — 표 칸은 한 줄에 ` | ` 로(전에는 칸마다 한 줄씩 늘어짐)."""
    BREAKS = {"br", "p", "div", "tr", "li", "h1", "h2", "h3", "h4", "table", "blockquote"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.out: list[str] = []
        self.skip = 0
        self.cell = 0

    def handle_starttag(self, tag: str, attrs: Any) -> None:
        if tag == "body":
            self.skip = 0
        if tag in ("style", "script", "head"):
            self.skip += 1
        elif tag in ("td", "th"):
            self.cell += 1
            self.out.append(" | ")
        elif tag == "tr":
            self.cell = 0
            self.out.append("\n")
        elif tag in self.BREAKS:
            self.out.append(" " if self.cell else "\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in ("style", "script", "head"):
            self.skip = max(0, self.skip - 1)
        elif tag in ("td", "th"):
            self.cell = max(0, self.cell - 1)
        elif tag in self.BREAKS:
            self.out.append(" " if self.cell else "\n")

    def handle_data(self, data: str) -> None:
        if not self.skip:
            self.out.append(data)


def html_to_text(value: str) -> str:
    parser = _Text()
    try:
        parser.feed(value)
        parser.close()
    except Exception:  # noqa: BLE001 — 깨진 HTML 이면 태그만 걷는다
        return re.sub(r"<[^>]+>", " ", html.unescape(value))
    text = "".join(parser.out).replace("\xa0", " ")
    text = "\n".join(re.sub(r"[ \t]+", " ", line).strip() for line in text.split("\n"))
    return re.sub(r"\n[ \t]*\n[\s]*\n+", "\n\n", text)


_SUBJECT_PREFIX = re.compile(r"^\s*(?:(?:re|fw|fwd|회신|전달|답장|ㄴ)\s*(?:\[\d+\])?\s*[:：]|\[(?:외부|external|외부메일)\])\s*", re.IGNORECASE)


def clean_subject(subject: str) -> str:
    text = subject or ""
    for _ in range(10):
        nxt = _SUBJECT_PREFIX.sub("", text, count=1)
        if nxt == text:
            break
        text = nxt
    return text.strip() or "(제목 없음)"


_QUOTE_START = re.compile(
    r"^(?:-{2,}\s*(?:original message|원본 메시지|원본 메일|forwarded message|전달된 메시지)\s*-{2,}"
    r"|_{5,}"
    r"|(?:from|보낸 사람|보낸사람|발신자|발신)\s*:\s*.+"
    r"|on .{5,200} wrote:"
    r"|.{2,80}님이 작성:)\s*$", re.IGNORECASE)
_SIGNATURE = re.compile(r"^(?:--\s*|━{5,}|={5,}|감사합니다\.?|수고하세요\.?|regards,?|best regards,?)\s*$", re.IGNORECASE)
_DISCLAIMER = re.compile(r"(본 메일은|이 메일은|this e-?mail|confidential|보안\s*등급|무단\s*(?:전재|배포))", re.IGNORECASE)


def clean_body(text: str, forward: bool = False, reply: bool = True) -> tuple[str, dict[str, bool]]:
    """앞 회신 인용 · 서명 · 고지 문구를 걷어 낸다. 걷어 낸 것이 있었는지도 돌려준다(화면이 "원문 보기" 를 권한다).
    509 — **전달 메일은 인용 아래가 알맹이**라 끊지 않는다: 제목이 FW/전달이거나(forward), 회신이 아닌데 인용 위 글이 짧을 때."""
    lines = (text or "").replace("\r\n", "\n").replace("\r", "\n").split("\n")
    out: list[str] = []
    cut = {"quote": False, "signature": False, "disclaimer": False, "forward": False}
    keep_all = forward
    for index, line in enumerate(lines):
        stripped = line.strip()
        plain = stripped.replace("*", "").lstrip("> ").strip() if keep_all else stripped.replace("*", "")
        if not keep_all and _QUOTE_START.match(plain) and index > 0:
            if not reply and len("".join(out).strip()) < FORWARD_HEAD_MAX:
                keep_all = True
            else:
                cut["quote"] = True
                break
        if keep_all:
            cut["forward"] = True
            if _DISCLAIMER.search(stripped) and len(stripped) > 30 and not stripped.startswith("|"):
                cut["disclaimer"] = True
                continue
            out.append(line)
            continue
        if stripped.startswith(">"):
            cut["quote"] = True
            continue
        if _SIGNATURE.match(stripped) and index > 0:
            # "감사합니다" 뒤에 몇 줄(이름 · 부서 · 전화)이 서명 — 거기서 끊되 그 인사 줄은 남긴다
            if not stripped.startswith(("--", "━", "=")):
                out.append(line)
            cut["signature"] = True
            break
        if _DISCLAIMER.search(stripped) and len(stripped) > 30 and not stripped.startswith("|"):
            cut["disclaimer"] = True
            continue
        out.append(line)
    if not out and keep_all:
        cut["forward"] = False
    body = "\n".join(out).strip()
    body = re.sub(r"\n{3,}", "\n\n", body)
    return body[:BODY_MAX], cut


def _decoded(value: Any) -> str:
    return str(value or "").strip()


def _addresses(values: list[str]) -> list[dict[str, str]]:
    return [{"name": name.strip(), "address": addr.strip().lower()} for name, addr in getaddresses(values) if addr or name]


_AUTO_SENDER = re.compile(r"(no-?reply|do-?not-?reply|mailer-daemon|postmaster|notification|alert|system|admin@)", re.IGNORECASE)


def _mime_shape(msg: Any) -> str:
    """메일의 짜임(내용 없이 종류만) — `multipart/mixed[multipart/alternative[text/plain,text/html],application/pdf]`."""
    def walk(part: Any, depth: int) -> str:
        kind = part.get_content_type()
        if part.is_multipart() and depth < 4:
            inner = part.get_payload()
            kids = ",".join(walk(p, depth + 1) for p in inner[:8]) + (",…" if len(inner) > 8 else "")
            return f"{kind}[{kids}]"
        return kind
    try:
        return walk(msg, 0)[:300]
    except Exception:  # noqa: BLE001
        return ""


_PLAIN_CID = re.compile(r"\[cid:([^\]\s]+)\]", re.IGNORECASE)


def _plain_images(text: str, images: dict[str, tuple[str, str]]) -> tuple[str, list[str]]:
    """510 — 글자 본문의 `[cid:image001.png@01DB…]` 자리(Outlook 이 글자로 바꿀 때 남김)를 그림으로."""
    used: list[str] = []

    def swap(match: re.Match[str]) -> str:
        found = images.get(match.group(1).lower())
        if not found:
            return match.group(0)
        if found[0] not in used:
            used.append(found[0])
        return f"![{found[1]}](cid:{found[0]})"
    return _PLAIN_CID.sub(swap, text), used


def parse_message(raw: bytes) -> dict[str, Any]:
    msg = email.message_from_bytes(raw, policy=email.policy.default)
    subject = _decoded(msg.get("Subject"))
    sender_name, sender = parseaddr(_decoded(msg.get("From")))
    to = _addresses([_decoded(v) for v in msg.get_all("To", [])])
    cc = _addresses([_decoded(v) for v in msg.get_all("Cc", [])])
    try:
        when = parsedate_to_datetime(_decoded(msg.get("Date")))
        if when.tzinfo is None:
            when = when.replace(tzinfo=timezone.utc)
        date_iso = when.astimezone().strftime("%Y-%m-%dT%H:%M")
    except (TypeError, ValueError, IndexError):
        date_iso = clock.now().strftime("%Y-%m-%dT%H:%M")
    def content_of(part: Any) -> str:
        try:
            return str(part.get_content())
        except (LookupError, ValueError):
            return (part.get_payload(decode=True) or b"").decode("utf-8", errors="replace")

    attachments: list[dict[str, Any]] = []
    invite = False
    listed = list(msg.iter_attachments())
    seen = {id(part) for part in listed}
    # 509 — 본문 속 그림(multipart/related 안)은 iter_attachments 가 건너뛴다(본문의 일부로 봄). 따로 줍는다.
    for part in msg.walk():
        if id(part) not in seen and part.get_content_maintype() == "image" and part.get("Content-ID"):
            listed.append(part)
            seen.add(id(part))
    for index, part in enumerate(listed, start=1):
        content_type = part.get_content_type()
        if content_type == "text/calendar":
            invite = True
        if content_type == "message/rfc822":
            inner = part.get_payload()
            data = inner[0].as_bytes() if isinstance(inner, list) and inner else part.as_bytes()
            name = part.get_filename() or f"첨부메일-{index}.eml"
        else:
            data = part.get_payload(decode=True)
            name = part.get_filename() or ""
        if data is None:
            continue
        inline = part.get_content_disposition() == "inline" or bool(part.get("Content-ID") and not part.get_filename())
        if not name:
            ext = {"image/png": ".png", "image/jpeg": ".jpg", "image/gif": ".gif", "text/calendar": ".ics"}.get(content_type, ".bin")
            name = f"{'그림' if content_type.startswith('image/') else '첨부'}-{index}{ext}"
        attachments.append({"name": name, "data": data, "size": len(data), "content_type": content_type,
                            "cid": _decoded(part.get("Content-ID")).strip("<>"), "location": _decoded(part.get("Content-Location")),
                            "token": str(len(attachments)),
                            # 서명 로고 같은 본문 속 작은 그림 — 기본은 빼 둔다(첨부는 기본 모두 넣기, 474)
                            "inline": inline, "small_image": content_type.startswith("image/") and len(data) < 15_000})
    # 509 — 본문: HTML 이 있으면 마크다운으로(표 · 그림 · 굵게 · 목록 · 링크). 없거나 못 옮기면 글자 본문.
    html_part = msg.get_body(preferencelist=("html",))
    plain_part = msg.get_body(preferencelist=("plain",))
    text = ""
    body_images: list[str] = []
    # 510 — 본문을 어떻게 읽었는지(내용 없이 구조만) — 표가 늘어지거나 그림이 빠지면 화면에서 까닭을 본다
    source: dict[str, Any] = {"part": "none", "error": "", "mime": _mime_shape(msg), "html_kb": 0, "tables": 0,
                              "cid_refs": 0, "images": 0, "charset": ""}
    images: dict[str, tuple[str, str]] = {}
    for a in attachments:
        if not a["content_type"].startswith("image/") or a["size"] < BODY_IMAGE_MIN:
            continue
        for key in (a["cid"], a["location"].rsplit("/", 1)[-1], a["name"]):
            if key and key.lower() not in images:
                images[key.lower()] = (a["token"], a["name"])
    if html_part is not None:
        content = content_of(html_part)
        source.update(part="html", html_kb=round(len(content) / 1024), charset=str(html_part.get_content_charset() or ""),
                      tables=len(re.findall(r"<table\b", content, re.IGNORECASE)),
                      cid_refs=len(re.findall(r"src\s*=\s*[\"']?cid:", content, re.IGNORECASE)))
        try:
            text, body_images = mail_html.html_to_markdown(content, images)
        except Exception as exc:  # noqa: BLE001 — 깨진 HTML 이면 글자만
            source.update(part="html-text", error=type(exc).__name__)
            text, body_images = html_to_text(content), []
    if not text.strip() and plain_part is not None:
        source["part"] = "plain" if source["part"] == "none" else source["part"] + "+plain"
        text, body_images = _plain_images(content_of(plain_part), images)
    source["images"] = len(body_images)
    for item in attachments:
        item["in_body"] = item["token"] in body_images
    precedence = _decoded(msg.get("Precedence")).lower()
    auto = _decoded(msg.get("Auto-Submitted")).lower()
    return {
        "message_id": _decoded(msg.get("Message-ID")),
        "in_reply_to": _decoded(msg.get("In-Reply-To")),
        "references": _decoded(msg.get("References")).split(),
        "subject": subject or "(제목 없음)",
        "from": {"name": sender_name.strip(), "address": sender.strip().lower()},
        "to": to, "cc": cc, "date": date_iso, "text": text, "attachments": attachments, "source": source,
        "flags": {
            "auto": bool(auto and auto != "no") or precedence in ("bulk", "list", "junk") or bool(_AUTO_SENDER.search(sender or "")),
            "list": bool(msg.get("List-Id") or msg.get("List-Unsubscribe")),
            "invite": invite,
            "reply": bool(msg.get("In-Reply-To")) or bool(re.match(r"^\s*(re|회신|답장)\s*[:：]", subject, re.IGNORECASE)),
            "forward": bool(re.match(r"^\s*(fw|fwd|전달)\s*[:：]", subject, re.IGNORECASE)),
        },
        "size": len(raw),
    }


# ── 과제 후보 ─────────────────────────────────────────────────────────

_PROJECT_ID = re.compile(r"\b(\d{4}-(?:[0-9A-Za-z가-힣]+-)?\d{3})\b")
_INTAKE_ID = re.compile(r"\b(R\d{4}-(?:[0-9A-Za-z가-힣]+-)?\d{3})\b")   # 490 — 접수 번호 R2026-소재-001


def target_kind(conn: sqlite3.Connection, target_id: str) -> str | None:
    """490 — 넣을 곳이 과제인가 · (아직 판정 전) 접수인가. 없거나 판정이 난 접수면 None."""
    if not target_id:
        return None
    if conn.execute("SELECT 1 FROM project WHERE id = ?", (target_id,)).fetchone():
        return "project"
    from ..config import INTAKE_POOL_STATUSES

    row = conn.execute("SELECT status FROM intake WHERE id = ?", (target_id,)).fetchone()
    if row is not None and row["status"] in INTAKE_POOL_STATUSES:
        return "intake"
    return None
_WORD = re.compile(r"[0-9A-Za-z가-힣]{2,}")
_STOP = {"관련", "건의", "요청", "회의", "공유", "결과", "자료", "검토", "보고", "일정", "확인", "문의", "안내", "the", "and", "for"}


# ── 499 후보 규칙 — 가중치 · 문턱(고른 규칙은 .mail-drafts/rules.json, 팀 공통) ─────────────────────────
DEFAULT_WEIGHTS: dict[str, float] = {"thread": 100, "subject_id": 90, "sender": 40, "subject_words": 25, "body_words": 6,
                                     "tag": 10, "owner": 15, "partner": 12, "requester": 20}
REASON_KINDS: list[tuple[str, str, str]] = [   # (종류, 까닭 글 앞머리, 화면 이름)
    ("thread", "같은 스레드", "같은 메일 스레드(회신)"), ("subject_id", "제목에 ", "제목의 과제 · 접수 번호"),
    ("sender", "지난번 이 보낸 사람", "같은 보낸 사람의 이전 메일"), ("subject_words", "제목에 과제 이름 낱말", "제목의 과제명 키워드"),
    ("body_words", "본문에 과제 이름 낱말", "본문의 과제명 키워드"), ("tag", "태그 ", "태그"), ("owner", "담당 ", "담당자가 수신 · 참조에"),
    ("partner", "유관부서 ", "유관부서 사람이 수신 · 참조에"), ("requester", "요청자 ", "접수 요청자가 수신 · 참조에")]
# 512 — 근거 글을 바꾼 뒤(키워드 · 이전 메일)의 앞머리. 499 이후 기록은 parts 가 있어 이것을 쓰지 않지만, 혹시 몰라 함께 본다
REASON_PREFIX_NEW = {"sender": "이 보낸 사람의 이전 메일", "subject_words": "제목에 과제명 키워드", "body_words": "본문에 과제명 키워드"}
RULE_VARIANTS: list[dict[str, Any]] = [
    {"key": "current", "label": "지금 규칙"},
    {"key": "people_low", "label": "담당 · 유관부서 가중치 낮춤(15 · 12 → 5 · 4)", "weights": {"owner": 5, "partner": 4}},
    {"key": "body_low", "label": "본문 키워드 가중치 낮춤(6 → 3)", "weights": {"body_words": 3}},
    {"key": "threshold", "label": "최소 점수 30 — 못 미치면 추천하지 않음", "threshold": 30},
    {"key": "all", "label": "위 세 가지 모두", "weights": {"owner": 5, "partner": 4, "body_words": 3}, "threshold": 30},
]


def _rules_path() -> Path:
    return get_settings().vault_dir / ROOT_NAME / "rules.json"


def rules() -> dict[str, Any]:
    data = _read_json(_rules_path(), {})
    data = data if isinstance(data, dict) else {}
    weights = dict(DEFAULT_WEIGHTS)
    for key, value in (data.get("weights") or {}).items():
        if key in weights and isinstance(value, (int, float)) and value >= 0:
            weights[key] = float(value)
    threshold = data.get("threshold") if isinstance(data.get("threshold"), (int, float)) else 0
    return {"weights": weights, "threshold": float(threshold), "variant": data.get("variant") or "default"}


def candidates(conn: sqlite3.Connection, parsed: dict[str, Any], state: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    """과제 후보 1 ~ 3 과 까닭 — 고르는 것은 사람(474). 강한 순: 같은 스레드 · 제목의 과제 번호 · 지난번 같은 보낸 사람 ·
    과제 이름 · 태그 낱말 · 담당 · 유관부서 사람."""
    state = state or _state()
    projects = {row["id"]: {**dict(row), "kind": "project"} for row in conn.execute(
        "SELECT id, title, status FROM project WHERE status NOT IN ('dropped')")}
    # 490 — 아직 판정 전인 접수도 후보(메일로 미리 정보를 주고받는다). 요청자(접수 리더)가 메일에 있으면 더 가깝게
    from ..config import INTAKE_POOL_STATUSES

    marks_pool = ",".join("?" * len(INTAKE_POOL_STATUSES))
    intake_leaders: dict[str, str] = {}
    for row in conn.execute(f"SELECT id, title, status, leader FROM intake WHERE status IN ({marks_pool})", list(INTAKE_POOL_STATUSES)):
        projects[row["id"]] = {"id": row["id"], "title": row["title"], "status": row["status"], "kind": "intake"}
        if row["leader"]:
            intake_leaders[row["id"]] = row["leader"]
    allowed = allowed_targets(conn)   # 502 — 팀원 초안함은 자기 담당 과제 · 검토 담당 접수만
    if allowed is not None:
        projects = {pid: info for pid, info in projects.items() if pid in allowed}
    if not projects:
        return []
    scores: dict[str, float] = {}
    reasons: dict[str, list[str]] = {}
    parts: dict[str, dict[str, float]] = {}
    rule = rules()   # 499 — 고른 규칙(가중치 · 문턱)
    W = rule["weights"]

    def add(pid: str | None, score: float, reason: str, kind: str = "", n: int = 1) -> None:
        # 499 — parts 에는 까닭 종류별 **개수**(낱말 수 등)를 남긴다 — 규칙(가중치)을 바꿔 다시 매길 재료
        if not pid or pid not in projects:
            return
        if kind:
            parts.setdefault(pid, {})[kind] = parts.get(pid, {}).get(kind, 0) + n
        if score <= 0:
            return
        scores[pid] = scores.get(pid, 0) + score
        reasons.setdefault(pid, [])
        if reason not in reasons[pid]:
            reasons[pid].append(reason)

    for ref in [parsed.get("in_reply_to"), *parsed.get("references", [])]:
        if ref and ref in state["threads"]:
            add(state["threads"][ref], W["thread"], "같은 스레드(회신)", "thread")
    subject = parsed.get("subject", "")
    for pid in _PROJECT_ID.findall(subject):
        add(pid, W["subject_id"], f"제목에 과제 번호 {pid}", "subject_id")
    for iid in _INTAKE_ID.findall(subject):
        add(iid, W["subject_id"], f"제목에 접수 번호 {iid}", "subject_id")
    sender = parsed.get("from", {}).get("address", "")
    if sender and sender in state["senders"]:
        add(state["senders"][sender], W["sender"], "이 보낸 사람의 이전 메일을 넣은 과제", "sender")
    words_subject = {w.lower() for w in _WORD.findall(clean_subject(subject))} - _STOP
    words_body = {w.lower() for w in _WORD.findall(parsed.get("text", "")[:4000])} - _STOP
    tags: dict[str, list[str]] = {}
    for row in conn.execute("SELECT pt.project_id, t.name FROM project_tag pt JOIN tag t ON t.id = pt.tag_id"):
        tags.setdefault(row["project_id"], []).append(row["name"].lower())
    for pid, info in projects.items():
        title_words = {w.lower() for w in _WORD.findall(info["title"] or "")} - _STOP
        hit_subject = title_words & words_subject
        hit_body = (title_words & words_body) - hit_subject
        if hit_subject:
            add(pid, W["subject_words"] * len(hit_subject), "제목에 과제명 키워드 " + " · ".join(sorted(hit_subject))[:60], "subject_words", len(hit_subject))
        if len(hit_body) >= 2:
            add(pid, W["body_words"] * len(hit_body), "본문에 과제명 키워드 " + " · ".join(sorted(hit_body))[:60], "body_words", len(hit_body))
        hit_tags = {t for t in tags.get(pid, []) if t and (t in words_subject or t in words_body)}
        if hit_tags:
            add(pid, W["tag"] * len(hit_tags), "태그 " + " · ".join(sorted(hit_tags))[:60], "tag", len(hit_tags))
    people = [parsed.get("from", {})] + list(parsed.get("to", [])) + list(parsed.get("cc", []))
    names = {p.get("name", "").strip() for p in people if p.get("name")}
    from .settings import leader_name

    names.discard(leader_name() or "")
    if names:
        marks = ",".join("?" * len(names))
        for row in conn.execute(f"SELECT project_id, name FROM project_owner WHERE name IN ({marks})", list(names)):
            add(row["project_id"], W["owner"], f"담당 {row['name']}", "owner")
        for row in conn.execute(f"SELECT project_id, person FROM project_partner WHERE person IN ({marks})", list(names)):
            add(row["project_id"], W["partner"], f"유관부서 {row['person']}", "partner")
        for iid, leader in intake_leaders.items():
            if leader in names:
                add(iid, W["requester"], f"요청자 {leader}", "requester")
    order = sorted(scores, key=lambda pid: (-scores[pid], projects[pid]["status"] in ("done",), pid))[:3]
    if order and scores[order[0]] < rule["threshold"]:
        return []   # 499 — 1순위 점수가 문턱 아래면 "후보 없음"(엉뚱한 후보를 내지 않는다)
    return [{"project_id": pid, "title": projects[pid]["title"], "score": round(scores[pid], 1),
             "reasons": reasons.get(pid, []), "kind": projects[pid].get("kind", "project"),
             "parts": {k: round(v, 1) for k, v in parts.get(pid, {}).items()}} for pid in order]


# ── 초안 만들기 ────────────────────────────────────────────────────────

def _features(parsed: dict[str, Any]) -> dict[str, Any]:
    sender = parsed["from"]["address"]
    words = sorted({w for w in _WORD.findall(clean_subject(parsed["subject"]))})[:20]
    return {
        "from_address": sender, "from_domain": sender.split("@")[-1] if "@" in sender else "", "from_name": parsed["from"]["name"],
        "to_count": len(parsed["to"]), "cc_count": len(parsed["cc"]),
        "to_domains": sorted({p["address"].split("@")[-1] for p in parsed["to"] + parsed["cc"] if "@" in p["address"]})[:10],
        "subject_words": words, "has_attachments": any(not a["inline"] for a in parsed["attachments"]),
        "attachment_count": sum(1 for a in parsed["attachments"] if not a["inline"]),
        "inline_count": sum(1 for a in parsed["attachments"] if a["inline"]),
        **{f"is_{key}": value for key, value in parsed["flags"].items()}, "size": parsed["size"],
    }


def draft_body(parsed: dict[str, Any], body: str) -> str:
    """규칙 초안(474 ① — LLM 요약은 ②): 메일 머리 한 줄 + 다듬은 본문."""
    who = parsed["from"]["name"] or parsed["from"]["address"]
    to = ", ".join(p["name"] or p["address"] for p in parsed["to"][:5]) + (" 외" if len(parsed["to"]) > 5 else "")
    cc = ", ".join(p["name"] or p["address"] for p in parsed["cc"][:5]) + (" 외" if len(parsed["cc"]) > 5 else "")
    head = f"**메일** {parsed['date'].replace('T', ' ')} · 보낸 사람 {who}" + (f" · 받는 사람 {to}" if to else "") + (f" · 참조 {cc}" if cc else "")
    return f"{head}\n\n{body}".strip() + "\n"


def file_url(draft_id: str, name: str) -> str:
    return f"/api/mail-drafts/{draft_id}/files/{quote(name)}"


def make_draft(conn: sqlite3.Connection | None, raw: bytes, key: str, state: dict[str, Any]) -> dict[str, Any]:
    parsed = parse_message(raw)
    draft_id = hashlib.sha1((key or parsed["message_id"] or hashlib.sha1(raw).hexdigest()).encode("utf-8")).hexdigest()[:16]
    directory = root() / draft_id
    files = directory / "files"
    files.mkdir(parents=True, exist_ok=True)
    attachments = []
    used: set[str] = set()
    text = parsed["text"]
    for item in parsed["attachments"]:
        name = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "_", item["name"]).strip(" .") or "첨부"
        name = name[:120]
        stem, dot, ext = name.rpartition(".")
        candidate, n = name, 2
        while candidate in used:
            candidate = f"{stem or name}-{n}{dot}{ext}" if dot else f"{name}-{n}"
            n += 1
        used.add(candidate)
        (files / candidate).write_bytes(item["data"])
        attachments.append({"name": candidate, "size": item["size"], "content_type": item["content_type"],
                            "inline": item["inline"], "in_body": item["in_body"],
                            "include": not (item["inline"] or item["small_image"]) and not item["in_body"]})
        if item["in_body"]:          # 509 — 본문 속 그림 자리를 초안함의 그 파일 주소로(저장할 때 일지의 첨부 링크로 바뀐다)
            alt = candidate.replace("[", "(").replace("]", ")")
            text = text.replace(f"![{item['name']}](cid:{item['token']})", f"![{alt}]({file_url(draft_id, candidate)})")
    body, cut = clean_body(text, forward=parsed["flags"]["forward"], reply=parsed["flags"]["reply"])
    for item in attachments:         # 걷어 낸 부분(인용 · 서명)에만 있던 그림은 본문 속 그림이 아니다
        item["in_body"] = item["in_body"] and file_url(draft_id, item["name"]) in body
    found = candidates(conn, parsed, state) if conn is not None else []
    draft = {
        "id": draft_id, "key": key, "message_id": parsed["message_id"], "in_reply_to": parsed["in_reply_to"],
        "references": parsed["references"][-20:], "fetched_at": clock.now().isoformat(timespec="seconds"),
        "date": parsed["date"], "from": parsed["from"], "to": parsed["to"][:50], "cc": parsed["cc"][:50],
        "subject": parsed["subject"], "title": clean_subject(parsed["subject"])[:100],
        "original": text[:BODY_MAX], "cut": cut, "body": draft_body(parsed, body), "format": FORMAT, "source": parsed["source"],
        "attachments": attachments, "candidates": found, "project_id": found[0]["project_id"] if found else "",
        "status": "new", "decided_at": None, "entry_id": None, "features": _features(parsed),
    }
    sender = parsed["from"]["address"]
    if sender and sender in state.get("muted", {}):
        # 511 — 막은 보낸 사람: 가져오되 바로 '관련 없음'(관련 없음 칸에서 보고 되살릴 수 있다). 사람의 결정이 아니므로 분류 기록에는 넣지 않는다
        draft.update(status="ignored", decided_at=clock.now().isoformat(timespec="seconds"), muted=True)
        fresh = _state()
        fresh["seen"][key] = {"status": "ignored", "at": draft["decided_at"], "muted": True}
        _save_state(fresh)
    _save(draft)
    return draft


# ── 가져오기 ──────────────────────────────────────────────────────────

def _since(days: int) -> datetime:
    return clock.now().astimezone(timezone.utc) - timedelta(days=days)


def _head_date(raw_head: bytes) -> datetime | None:
    head = email.message_from_bytes(raw_head)
    try:
        when = parsedate_to_datetime(head.get("Date"))
        return when if when.tzinfo else when.replace(tzinfo=timezone.utc)
    except (TypeError, ValueError, IndexError):
        return None


def _known(state: dict[str, Any], key: str) -> bool:
    return key in state["seen"] or (root() / hashlib.sha1(key.encode("utf-8")).hexdigest()[:16]).exists()


# ── 가져오기 작업(481 — 뒤에서 돌고 화면이 진행을 1초마다 받는다) ─────────────────

_jobs: dict[str, dict[str, Any]] = {}


def _cur_job() -> dict[str, Any]:
    return _jobs.setdefault(current_owner(), {"running": False})
_job_lock = threading.Lock()


def _progress(**fields: Any) -> bool:
    """진행을 적고, [멈추기]를 눌렀으면 True."""
    with _job_lock:
        _cur_job().update(fields)
        return bool(_cur_job().get("cancel"))


def job_status() -> dict[str, Any]:
    with _job_lock:
        out = dict(_cur_job())
    if out.get("started"):
        out["elapsed_s"] = round((out.get("finished") or time.time()) - out["started"], 1)
    return out


def start_fetch(owner: str, days: int, connect_db) -> dict[str, Any]:
    """[새 메일 가져오기] — 설정을 확인한 뒤 뒤에서 돈다. 이미 돌고 있으면 그 진행을 돌려준다."""
    _check(owner, days)
    with _job_lock:
        if _cur_job().get("running"):
            return dict(_cur_job())
        _cur_job().clear()
        _cur_job().update(running=True, stage="연결 중", days=days, total=None, scanned=0, found=0, fetched=0, made=0, already=0,
                    cancel=False, started=time.time(), finished=None, result=None, error=None, cancelled=False)

    def run() -> None:
        try:
            result = fetch(owner, days, connect_db, progress=_progress)
            _progress(running=False, stage="끝", result=result, finished=time.time(), cancelled=bool(result.get("cancelled")))
        except MailDraftError as exc:
            _progress(running=False, stage="실패", error=str(exc), finished=time.time())
        except Exception as exc:  # noqa: BLE001
            _progress(running=False, stage="실패", error=f"{type(exc).__name__}: {exc}", finished=time.time())

    context = contextvars.copy_context()   # 502 — 뒤에서 도는 동안에도 같은 사람의 초안함
    threading.Thread(target=context.run, args=(run,), name="mail-fetch", daemon=True).start()
    return job_status()


def cancel_fetch() -> dict[str, Any]:
    _progress(cancel=True)
    return job_status()


def _check(owner: str, days: int) -> dict[str, Any]:
    if not 1 <= days <= MAX_DAYS:
        raise MailDraftError(f"기간은 1 ~ {MAX_DAYS}일 사이로 골라 주세요.")
    account = mailbox.load(owner)
    if not account["host"] or not account["user"] or not account["password"]:
        raise MailDraftError("메일 서버 설정이 없습니다 — 서버 PC 의 설정 › 시험 › 메일 서버 연결에서 먼저 적고 [연결 시험] 해 주세요.")
    return account


def fetch(owner: str, days: int, connect_db, progress=None) -> dict[str, Any]:
    """받은편지함에서 기간 안의 **새** 메일을 초안으로. 메일 서버는 읽기만(지우지 않음 · 읽음 표시 안 바꿈).
    connect_db — 과제 후보를 셀 때만 짧게 여는 DB 연결(쓰기 줄을 잡지 않는다).
    progress(**칸) — 진행을 알리고, True 를 돌려주면 멈춘다(그때까지 받은 메일은 초안으로 넣는다).
    초안함 잠금은 상태를 적는 순간에만 — 가져오는 동안에도 다른 초안을 고치고 저장할 수 있다."""
    account = _check(owner, days)
    report = progress or (lambda **_: False)
    started = time.perf_counter()
    since = _since(days)
    state = _state()
    if account["protocol"] == "pop3":
        raws, scanned, already, more, cancelled = _fetch_pop3(account, since, state, report)
    else:
        raws, scanned, already, more, cancelled = _fetch_imap(account, since, state, report)
    made = 0
    errors: list[str] = []
    report(stage="초안 만드는 중", found=len(raws))
    conn = connect_db()
    try:
        for key, raw in raws:
            try:
                with _lock:
                    make_draft(conn, raw, key, state)
                made += 1
            except Exception as exc:  # noqa: BLE001 — 한 통이 깨져도 나머지는 넣는다
                errors.append(f"{type(exc).__name__}: {str(exc)[:120]}")
            report(made=made)
    finally:
        conn.close()
    last = {"at": clock.now().isoformat(timespec="seconds"), "days": days, "new": made, "already": already,
            "scanned": scanned, "more": more or cancelled, "errors": len(errors), "protocol": account["protocol"], "cancelled": cancelled}
    with _lock:
        fresh = _state()
        fresh["last_fetch"] = last
        _save_state(fresh)
        cleanup()
    _log({"event": "fetch", **last})
    return {**last, "elapsed_ms": round((time.perf_counter() - started) * 1000), "error_samples": errors[:3]}


def _fetch_pop3(account: dict[str, Any], since: datetime, state: dict[str, Any], report):
    try:
        client = mailbox._connect_pop(account)
    except Exception as exc:  # noqa: BLE001
        raise MailDraftError(str(mailbox._explain(exc, account)), 502) from exc
    raws: list[tuple[str, bytes]] = []
    scanned = already = 0
    more = cancelled = False
    try:
        report(stage="로그인")
        try:
            client.user(account["user"])
            client.pass_(account["password"])
        except mailbox.poplib.error_proto as exc:
            raise MailDraftError(f"메일 서버 로그인에 실패했습니다: {exc}", 502) from exc
        total, _ = client.stat()
        report(stage="받은편지함 훑는 중", total=total)
        try:
            uids = {int(line.split()[0]): line.split()[1].decode("ascii", errors="replace")
                    for line in client.uidl()[1] if len(line.split()) >= 2}
        except mailbox.poplib.error_proto:
            uids = {}
        older = 0
        for number in range(total, 0, -1):          # 새 것부터 거슬러
            if report(scanned=scanned, found=len(raws), already=already):
                cancelled = True
                break
            if scanned >= MAX_SCAN:
                more = True
                break
            scanned += 1
            key = f"pop3:{uids.get(number) or number}"
            _resp, lines, _ = client.top(number, 0)
            when = _head_date(b"\r\n".join(lines) + b"\r\n\r\n")
            if when is not None and when < since:
                older += 1
                if older >= OLDER_STREAK_STOP:
                    break
                continue
            older = 0
            if _known(state, key):
                already += 1
                continue
            if len(raws) >= MAX_NEW_PER_FETCH:
                more = True
                break
            report(stage="새 메일 받는 중")
            _resp, lines, _ = client.retr(number)     # 지우지 않는다(DELE 없음)
            raws.append((key, b"\r\n".join(lines) + b"\r\n"))
            report(stage="받은편지함 훑는 중", fetched=len(raws))
        report(scanned=scanned, found=len(raws), already=already)
        return raws, scanned, already, more, cancelled
    except MailDraftError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise MailDraftError(str(mailbox._explain(exc, account)), 502) from exc
    finally:
        try:
            client.quit()
        except Exception:  # noqa: BLE001
            pass


def _fetch_imap(account: dict[str, Any], since: datetime, state: dict[str, Any], report):
    try:
        client = mailbox._connect(account)
        client.login(account["user"], account["password"])
    except Exception as exc:  # noqa: BLE001
        raise MailDraftError(str(mailbox._explain(exc, account)), 502) from exc
    raws: list[tuple[str, bytes]] = []
    scanned = already = 0
    more = cancelled = False
    try:
        status, info = client.select(mailbox._quote(mailbox.encode_folder("INBOX")), readonly=True)
        if status != "OK":
            raise MailDraftError("받은편지함을 열 수 없습니다.", 502)
        validity = ""
        try:
            validity = (client.response("UIDVALIDITY")[1] or [b""])[0].decode() if client.response("UIDVALIDITY")[1] else ""
        except Exception:  # noqa: BLE001
            validity = ""
        status, data = client.uid("search", None, "SINCE", since.strftime("%d-%b-%Y"))
        uids = (data[0] or b"").split() if status == "OK" and data else []
        report(stage="새 메일 받는 중", total=len(uids))
        for uid in reversed(uids):
            if report(scanned=scanned, found=len(raws), fetched=len(raws), already=already):
                cancelled = True
                break
            scanned += 1
            key = f"imap:{validity}:{uid.decode()}"
            if _known(state, key):
                already += 1
                continue
            if len(raws) >= MAX_NEW_PER_FETCH:
                more = True
                break
            status, rows = client.uid("fetch", uid, "(BODY.PEEK[])")
            for row in rows or []:
                if isinstance(row, tuple) and len(row) >= 2:
                    raws.append((key, row[1]))
                    break
        return raws, scanned, already, more, cancelled
    finally:
        try:
            client.logout()
        except Exception:  # noqa: BLE001
            pass


def import_eml(raw: bytes, connect_db) -> dict[str, Any]:
    """`.eml` 한 통을 초안으로(메일 서버에 못 닿을 때의 길 · 시험). 같은 메일(Message-ID)은 두 번 넣지 않는다."""
    with _lock:
        state = _state()
        parsed_id = parse_message(raw)["message_id"]
        key = f"eml:{parsed_id or hashlib.sha1(raw).hexdigest()}"
        if _known(state, key):
            raise MailDraftError("이미 초안함에 넣었거나 처리한 메일입니다.", 409)
        conn = connect_db()
        try:
            return public(make_draft(conn, raw, key, state))
        finally:
            conn.close()


def _retr(account: dict[str, Any], key: str) -> bytes:
    """초안 한 통의 원문을 메일 서버에서 다시 읽는다(읽기만 — 지우지 않음 · 읽음 표시 안 바꿈)."""
    kind, _, rest = key.partition(":")
    try:
        if kind == "pop3":
            client = mailbox._connect_pop(account)
            try:
                client.user(account["user"])
                client.pass_(account["password"])
                number = 0
                for line in client.uidl()[1]:
                    parts = line.split()
                    if len(parts) >= 2 and parts[1].decode("ascii", errors="replace") == rest:
                        number = int(parts[0])
                        break
                if not number:
                    raise MailDraftError("메일 서버에 이 메일이 더는 없습니다(지워졌거나 옮겨짐) — 지금 초안을 그대로 쓰세요.", 404)
                _resp, lines, _ = client.retr(number)
                return b"\r\n".join(lines) + b"\r\n"
            finally:
                try:
                    client.quit()
                except Exception:  # noqa: BLE001
                    pass
        if kind == "imap":
            _validity, _, uid = rest.partition(":")
            client = mailbox._connect(account)
            try:
                client.login(account["user"], account["password"])
                status, _info = client.select(mailbox._quote(mailbox.encode_folder("INBOX")), readonly=True)
                if status != "OK":
                    raise MailDraftError("받은편지함을 열 수 없습니다.", 502)
                status, rows = client.uid("fetch", uid.encode(), "(BODY.PEEK[])")
                for row in rows or []:
                    if isinstance(row, tuple) and len(row) >= 2:
                        return row[1]
                raise MailDraftError("메일 서버에 이 메일이 더는 없습니다(지워졌거나 옮겨짐) — 지금 초안을 그대로 쓰세요.", 404)
            finally:
                try:
                    client.logout()
                except Exception:  # noqa: BLE001
                    pass
    except MailDraftError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise MailDraftError(str(mailbox._explain(exc, account)), 502) from exc
    raise MailDraftError("파일(.eml)로 넣은 초안은 다시 읽을 수 없습니다 — 그 파일을 다시 넣어 주세요.", 409)


def reread(owner: str, draft_id: str, connect_db) -> dict[str, Any]:
    """509 — 예전 모양(글자만)으로 만든 초안을 메일 서버에서 다시 읽어 새 모양(표 · 그림 · 전달 내용)으로.
    고른 과제 · 상태는 그대로, **제목 · 본문 · 첨부 고름은 새로 만든 것으로 바뀐다**(화면이 먼저 묻는다)."""
    old = _load(draft_id)
    if old["status"] in ("saved", "already"):
        raise MailDraftError("이미 진행일지로 넘긴 초안입니다.", 409)
    account = mailbox.load(owner)
    if not account["host"] or not account["user"] or not account["password"]:
        raise MailDraftError("메일 서버 설정이 없습니다.")
    raw = _retr(account, old["key"])
    if parse_message(raw)["message_id"] != old.get("message_id", ""):
        raise MailDraftError("메일 서버의 메일이 초안과 다릅니다(번호가 바뀜) — 지금 초안을 그대로 쓰세요.", 409)
    conn = connect_db()
    try:
        with _lock:
            shutil.rmtree(_draft_dir(draft_id) / "files", ignore_errors=True)
            fresh = make_draft(conn, raw, old["key"], _state())
            for key in ("status", "decided_at", "fetched_at"):
                fresh[key] = old.get(key)
            if old.get("project_id"):
                fresh["project_id"] = old["project_id"]
            _save(fresh)
            return public(fresh)
    finally:
        conn.close()


# ── 보기 · 고치기 · 저장 ───────────────────────────────────────────────

def summary(draft: dict[str, Any]) -> dict[str, Any]:
    first = draft["candidates"][0] if draft.get("candidates") else None
    return {"id": draft["id"], "date": draft["date"], "from": draft["from"], "subject": draft["subject"], "title": draft["title"],
            "status": draft["status"], "status_label": STATUS_LABELS.get(draft["status"], draft["status"]),
            "project_id": draft.get("project_id") or "", "suggested": first,
            "attachments": sum(1 for a in draft["attachments"] if not a["inline"]),
            "entry_id": draft.get("entry_id"), "decided_at": draft.get("decided_at"), "muted": bool(draft.get("muted"))}


def public(draft: dict[str, Any]) -> dict[str, Any]:
    out = {key: value for key, value in draft.items() if key not in ("key",)}
    out["status_label"] = STATUS_LABELS.get(draft["status"], draft["status"])
    return out


def list_drafts(status: str = "", q: str = "", project: str = "") -> dict[str, Any]:
    items = []
    base = root()
    if base.exists():
        for child in base.iterdir():
            if not child.is_dir():
                continue
            data = _read_json(child / "draft.json", None)
            if isinstance(data, dict) and data.get("id"):
                items.append(data)
    counts = {key: sum(1 for d in items if d["status"] == key) for key in STATUSES}
    if status in STATUSES:
        items = [d for d in items if d["status"] == status]
    elif status != "all":
        items = [d for d in items if d["status"] in ("new", "later")]
    if q.strip():
        needle = q.strip().lower()
        items = [d for d in items if needle in (d["subject"] + " " + d["from"]["name"] + " " + d["from"]["address"]).lower()]
    if project:
        items = [d for d in items if d.get("project_id") == project or any(c["project_id"] == project for c in d.get("candidates", []))]
    items.sort(key=lambda d: d["date"], reverse=True)
    state = _state()
    muted = [{"address": address, **info} for address, info in sorted(state["muted"].items())]
    return {"items": [summary(d) for d in items], "counts": counts, "last_fetch": state.get("last_fetch"), "muted": muted}


def get(draft_id: str) -> dict[str, Any]:
    return public(_load(draft_id))


def update(draft_id: str, changes: dict[str, Any]) -> dict[str, Any]:
    with _lock:
        draft = _load(draft_id)
        if draft["status"] in ("saved", "already"):
            raise MailDraftError("이미 진행일지로 저장한 초안입니다.", 409)
        for key in ("title", "body", "project_id"):
            if changes.get(key) is not None:
                draft[key] = str(changes[key])
        if changes.get("include") is not None:
            include = set(changes["include"])
            for item in draft["attachments"]:
                item["include"] = item["name"] in include
        _save(draft)
        return public(draft)


def assign(ids: list[str], project_id: str) -> int:
    with _lock:
        n = 0
        for draft_id in ids:
            draft = _load(draft_id)
            if draft["status"] in ("new", "later"):
                draft["project_id"] = project_id
                _save(draft)
                n += 1
        return n


def decide(draft_id: str, status: str, who: str) -> dict[str, Any]:
    """나중에 · 관련 없음 · 다시 새로 — 사람의 결정은 분류 기록에."""
    if status not in ("new", "later", "ignored"):
        raise MailDraftError("상태가 올바르지 않습니다.")
    with _lock:
        draft = _load(draft_id)
        if draft["status"] in ("saved", "already"):
            raise MailDraftError("이미 진행일지로 저장한 초안입니다.", 409)
        draft["status"] = status
        draft["decided_at"] = clock.now().isoformat(timespec="seconds") if status == "ignored" else None
        _save(draft)
        state = _state()
        if status == "ignored":
            state["seen"][draft["key"]] = {"status": "ignored", "at": draft["decided_at"]}
        else:
            state["seen"].pop(draft["key"], None)
        _save_state(state)
    _log_decision(draft, {"later": "나중에", "ignored": "관련 없음", "new": "다시 새로"}[status], who)
    return public(draft)


def decide_many(ids: list[str], status: str, who: str) -> dict[str, Any]:
    """511 — 고른 여러 건을 한 번에 나중에 · 관련 없음 · 다시 새로. 이미 저장한 것은 건너뛴다."""
    if status not in ("new", "later", "ignored"):
        raise MailDraftError("상태가 올바르지 않습니다.")
    changed: list[str] = []
    skipped = 0
    for draft_id in dict.fromkeys(ids):
        try:
            draft = _load(draft_id)
        except MailDraftError:
            skipped += 1
            continue
        if draft["status"] in ("saved", "already") or draft["status"] == status:
            skipped += 1
            continue
        decide(draft_id, status, who)
        changed.append(draft_id)
    return {"changed": len(changed), "ids": changed, "skipped": skipped}


def mute(addresses: list[str], on: bool, who: str) -> dict[str, Any]:
    """511 — 보낸 사람 막기 · 풀기. 막으면 그 주소의 새로 · 나중에 초안도 관련 없음으로(사람의 결정이므로 분류 기록에)."""
    wanted = sorted({a.strip().lower() for a in addresses if a and "@" in a})
    if not wanted:
        raise MailDraftError("막을 보낸 사람 주소가 없습니다.")
    with _lock:
        state = _state()
        for address in wanted:
            if on:
                state["muted"][address] = {"at": clock.now().isoformat(timespec="seconds"), "who": who}
            else:
                state["muted"].pop(address, None)
        _save_state(state)
    ignored: list[str] = []
    if on:
        base = root()
        for child in (base.iterdir() if base.exists() else []):
            data = _read_json(child / "draft.json", None) if child.is_dir() else None
            if isinstance(data, dict) and data.get("status") in ("new", "later") and data["from"]["address"] in wanted:
                ignored.append(data["id"])
        if ignored:
            decide_many(ignored, "ignored", who)
    _log({"event": "mute" if on else "unmute", "count": len(wanted)})
    return {"muted": [{"address": a, **i} for a, i in sorted(_state()["muted"].items())], "ignored": len(ignored), "ids": ignored}


def _finish_saved(draft: dict[str, Any], target_id: str, entry_id: Any, links: int) -> int:
    """저장 뒤 공통 — 상태 · 학습(스레드 · 보낸 사람). `_lock` 안에서 부른다. 몇 번째 후보였나를 돌려준다."""
    rank = next((i + 1 for i, c in enumerate(draft.get("candidates", [])) if c["project_id"] == target_id), 0)
    draft.update(status="saved", decided_at=clock.now().isoformat(timespec="seconds"), entry_id=entry_id, project_id=target_id,
                 saved_rank=rank, saved_attachments=links)
    _save(draft)
    state = _state()
    state["seen"][draft["key"]] = {"status": "saved", "at": draft["decided_at"], "project_id": target_id, "entry_id": entry_id}
    if draft.get("message_id"):
        state["threads"][draft["message_id"]] = target_id
    if draft["from"]["address"]:
        state["senders"][draft["from"]["address"]] = target_id
    _save_state(state)
    return rank


def _place_link(body: str, url: str, link: str) -> str:
    """509 — 초안함 주소로 적힌 본문 속 그림(`![이름](/api/mail-drafts/…)`)을 저장한 첨부의 링크로 바꾼다."""
    swapped = re.sub(r"!?\[[^\]\n]*\]\(<?" + re.escape(url) + r">?\)", lambda _: link, body)
    target = link[link.index("](") + 2:-1] if "](" in link else url
    return swapped.replace(url, target.strip("<>"))


def _save_to_intake(conn: sqlite3.Connection, draft: dict[str, Any], intake_id: str, title: str, body: str, date: str,
                    include: set[str], author: str) -> dict[str, Any]:
    """490 — 검토 중인 접수의 **검토기록**으로: 메일 1통 = 기록 1개(날짜 = 메일 날짜, 작성자 = 저장한 사람), 고른 첨부는 그 접수의 첨부로."""
    from . import intakes as intake_svc

    try:
        name = intake_svc.create_log(conn, intake_id, {"date": date, "title": title, "body": body, "author": author})
        links = []
        placed = 0
        for item in draft["attachments"]:
            url = file_url(draft["id"], item["name"])
            in_body = url in body
            if item["name"] not in include and not in_body:
                continue
            path = _draft_dir(draft["id"]) / "files" / item["name"]
            if not path.is_file():
                continue
            with path.open("rb") as source:
                saved = intake_svc.save_attachment(conn, intake_id, item["name"], source)
            if in_body:
                body = _place_link(body, url, saved["markdown_log"])
                placed += 1
            else:
                links.append(saved["markdown_log"])
        if links or placed:
            tail = "\n\n**첨부**\n\n" + "\n".join(f"- {link}" for link in links) + "\n" if links else "\n"
            intake_svc.update_log(conn, intake_id, name, {"body": body.rstrip() + tail})
    except (ValueError, KeyError, intake_svc.IntakeClosedError) as exc:
        raise MailDraftError(f"검토기록을 만들지 못했습니다: {exc}") from exc
    rank = _finish_saved(draft, intake_id, name, len(links) + placed)
    _log_decision(draft, "진행일지로 저장", author)
    return {"entry_id": name, "project_id": intake_id, "attachments": len(links) + placed, "rank": rank, "kind": "intake"}


def mark_already(draft_id: str, project_id: str, who: str) -> dict[str, Any]:
    """485 [이미 진행일지 반영 완료] — 진행일지는 만들지 않고 넘긴다. 고른 과제는 바르게 맞힌 경우로 분류 기록 · 학습(스레드 · 보낸 사람)에."""
    if not project_id:
        raise MailDraftError("반영한 과제를 골라 주세요.")
    with _lock:
        draft = _load(draft_id)
        if draft["status"] in ("saved", "already"):
            raise MailDraftError("이미 진행일지로 저장한 초안입니다.", 409)
        rank = next((i + 1 for i, c in enumerate(draft.get("candidates", [])) if c["project_id"] == project_id), 0)
        draft.update(status="already", decided_at=clock.now().isoformat(timespec="seconds"), entry_id=None,
                     project_id=project_id, saved_rank=rank, saved_attachments=0)
        _save(draft)
        state = _state()
        state["seen"][draft["key"]] = {"status": "already", "at": draft["decided_at"], "project_id": project_id}
        if draft.get("message_id"):
            state["threads"][draft["message_id"]] = project_id
        if draft["from"]["address"]:
            state["senders"][draft["from"]["address"]] = project_id
        _save_state(state)
    _log_decision(draft, "이미 진행일지 반영", who)
    return public(draft)


def undo_already(draft_id: str, who: str) -> dict[str, Any]:
    """492 [되돌리기] — [이미 진행일지 반영 완료]로 넘긴 초안을 다시 "새로"로. 진행일지를 만들지 않은 결정이라 지울 것이 없다.
    그때 배운 것(이 메일의 스레드 · 보낸 사람 → 그 과제)도 걷어 내고, 분류 기록에는 "되돌림"(맞힘률은 마지막 결정만 셈)."""
    with _lock:
        draft = _load(draft_id)
        if draft["status"] != "already":
            raise MailDraftError("[이미 반영]으로 넘긴 초안만 되돌릴 수 있습니다.", 409)
        wrong = draft.get("project_id") or ""
        draft.update(status="new", decided_at=None, saved_rank=None, saved_attachments=None)
        _save(draft)
        state = _state()
        state["seen"].pop(draft["key"], None)
        if draft.get("message_id") and state["threads"].get(draft["message_id"]) == wrong:
            state["threads"].pop(draft["message_id"], None)
        address = draft["from"]["address"]
        if address and state["senders"].get(address) == wrong:
            state["senders"].pop(address, None)
        _save_state(state)
    _log_decision(draft, "되돌림", who)
    return public(draft)


def attachment_path(draft_id: str, name: str) -> Path:
    draft = _load(draft_id)
    if name not in {a["name"] for a in draft["attachments"]}:
        raise MailDraftError("첨부를 찾을 수 없습니다.", 404)
    return _draft_dir(draft_id) / "files" / name


def save_to_entry(conn: sqlite3.Connection, draft_id: str, payload: dict[str, Any], author: str) -> dict[str, Any]:
    """[진행일지로 저장] — 메일 1통 = 진행일지 1개(474). 날짜 = 메일 날짜, 작성자 = 팀장(저장한 사람), 고른 첨부를 그 일지에."""
    from . import attachments as attach_svc
    from . import entries as entry_svc

    with _lock:
        draft = _load(draft_id)
        if draft["status"] in ("saved", "already"):
            raise MailDraftError(f"이미 진행일지로 저장한 메일입니다(일지 {draft.get('entry_id')}).", 409)
        project_id = str(payload.get("project_id") or draft.get("project_id") or "").strip()
        kind = target_kind(conn, project_id)
        if kind is None:
            raise MailDraftError("저장할 과제(또는 검토 중인 접수)를 골라 주세요.")
        title = str(payload.get("title") or draft["title"]).strip()[:100] or "메일"
        body = str(payload.get("body") if payload.get("body") is not None else draft["body"])
        # 날짜 = 메일 날짜. 메일 서버 시각이 앞서 오늘보다 뒤면 오늘로(진행일지는 오늘보다 뒤일 수 없다)
        date = min(str(payload.get("date") or draft["date"][:10])[:10], clock.today().isoformat())
        include = set(payload["include"]) if payload.get("include") is not None else {a["name"] for a in draft["attachments"] if a["include"]}
        if kind == "intake":
            return _save_to_intake(conn, draft, project_id, title, body, date, include, author)
        try:
            entry_id = entry_svc.create_entry(conn, project_id, {"date": date, "title": title, "body": body, "author": author})
        except ValueError as exc:
            raise MailDraftError(f"진행일지를 만들지 못했습니다: {exc}") from exc
        entry = conn.execute("SELECT date FROM entry WHERE id = ?", (entry_id,)).fetchone()
        links = []
        placed = 0
        for item in draft["attachments"]:
            url = file_url(draft_id, item["name"])
            in_body = url in body            # 509 — 본문에 자리가 있는 그림은 체크와 상관없이 함께 넣는다
            if item["name"] not in include and not in_body:
                continue
            path = _draft_dir(draft_id) / "files" / item["name"]
            if not path.is_file():
                continue
            with path.open("rb") as source:
                saved = attach_svc.save_attachment(conn, project_id=project_id, filename=item["name"], source=source,
                                                   bucket_rel=f"assets/{entry['date']}", doc_dir=attach_svc.ENTRY_DOC_DIR,
                                                   entry_id=entry_id, content_type=item["content_type"])
            link = attach_svc.markdown_link(saved["rel_path"], saved["orig_name"], attach_svc.ENTRY_DOC_DIR,
                                            attach_svc.is_image(saved["mime"]))
            if in_body:
                body = _place_link(body, url, link)
                placed += 1
            else:
                links.append(link)
        if links or placed:
            tail = "\n\n**첨부**\n\n" + "\n".join(f"- {link}" for link in links) + "\n" if links else "\n"
            entry_svc.update_entry(conn, entry_id, {"body": body.rstrip() + tail})
        rank = next((i + 1 for i, c in enumerate(draft.get("candidates", [])) if c["project_id"] == project_id), 0)
        draft.update(status="saved", decided_at=clock.now().isoformat(timespec="seconds"), entry_id=entry_id, project_id=project_id,
                     saved_rank=rank, saved_attachments=len(links) + placed)
        _save(draft)
        state = _state()
        state["seen"][draft["key"]] = {"status": "saved", "at": draft["decided_at"], "project_id": project_id, "entry_id": entry_id}
        if draft.get("message_id"):
            state["threads"][draft["message_id"]] = project_id
        if draft["from"]["address"]:
            state["senders"][draft["from"]["address"]] = project_id
        _save_state(state)
    _log_decision(draft, "진행일지로 저장", author)
    return {"entry_id": entry_id, "project_id": project_id, "attachments": len(links) + placed, "rank": rank}


# ── 분류 기록 ─────────────────────────────────────────────────────────

def _log_path() -> Path:
    return get_settings().logs_dir / LOG_FILE


def _log(line: dict[str, Any]) -> None:
    path = _log_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with _lock, path.open("a", encoding="utf-8") as out:
            out.write(json.dumps({"at": clock.now().isoformat(timespec="seconds"), "owner": current_owner(), **line}, ensure_ascii=False) + "\n")
    except OSError:
        pass


def _log_decision(draft: dict[str, Any], decision: str, who: str) -> None:
    cands = draft.get("candidates", [])
    chosen = draft.get("project_id") if decision in MAPPED_DECISIONS else ""
    _log({"event": "decision", "decision": decision, "who": who, "draft": draft["id"], "mail_date": draft["date"],
          "subject": draft["subject"], **draft.get("features", {}),
          "candidates": [{"project_id": c["project_id"], "score": c["score"], "reasons": c["reasons"], "parts": c.get("parts") or {}} for c in cands],
          "chosen_project": chosen, "chosen_rank": draft.get("saved_rank", 0) if chosen else None,
          "attachments_saved": draft.get("saved_attachments"), "ai_used": draft.get("ai_used") or ""})


def log_rows() -> list[dict[str, Any]]:
    rows = []
    try:
        lines = _log_path().read_text(encoding="utf-8").splitlines()
    except OSError:
        return rows
    for line in lines:
        try:
            item = json.loads(line)
        except ValueError:
            continue
        if item.get("event") == "decision" and (item.get("owner") or default_owner()) == current_owner():   # 502 — 내 기록만
            rows.append(item)
    return rows


CSV_FIELDS = ["at", "decision", "who", "mail_date", "from_address", "from_domain", "from_name", "subject", "subject_words",
              "to_count", "cc_count", "to_domains", "has_attachments", "attachment_count", "inline_count",
              "is_reply", "is_forward", "is_auto", "is_list", "is_invite", "size",
              "candidate1", "candidate1_reasons", "candidate2", "candidate3", "chosen_project", "chosen_rank", "attachments_saved"]


def log_csv() -> str:
    out = io.StringIO()
    writer = csv.DictWriter(out, fieldnames=CSV_FIELDS, extrasaction="ignore")
    writer.writeheader()
    for row in log_rows():
        cands = row.get("candidates") or []
        flat = dict(row)
        for i in range(3):
            flat[f"candidate{i + 1}"] = cands[i]["project_id"] if i < len(cands) else ""
        flat["candidate1_reasons"] = " / ".join(cands[0]["reasons"]) if cands else ""
        flat["subject_words"] = " ".join(row.get("subject_words") or [])
        flat["to_domains"] = " ".join(row.get("to_domains") or [])
        writer.writerow(flat)
    return "﻿" + out.getvalue()      # 엑셀이 한글을 바로 읽게(BOM)


def log_stats() -> dict[str, Any]:
    rows = log_rows()
    decided = [r for r in rows if r["decision"] in (*MAPPED_DECISIONS, "관련 없음")]
    saved = [r for r in decided if r["decision"] in MAPPED_DECISIONS]
    by_sender: dict[str, dict[str, int]] = {}
    for r in decided:
        key = r.get("from_address") or "(없음)"
        slot = by_sender.setdefault(key, {"saved": 0, "ignored": 0})
        slot["saved" if r["decision"] in MAPPED_DECISIONS else "ignored"] += 1
    senders = sorted(({"address": k, **v, "total": v["saved"] + v["ignored"]} for k, v in by_sender.items()),
                     key=lambda x: (-x["total"], x["address"]))[:30]
    first_hit = sum(1 for r in saved if r.get("chosen_rank") == 1)
    # 484-1 — 맞힘률: 과제를 고른 결정(저장 · 이미 반영) 가운데 1순위 · 3개 안 · 후보 밖. 같은 초안을 여러 번 정했으면 마지막 것만
    last: dict[str, dict[str, Any]] = {}
    for r in rows:
        last[r.get("draft") or str(len(last))] = r
    mapped = [r for r in last.values() if r["decision"] in MAPPED_DECISIONS and r.get("chosen_project")]
    top1 = sum(1 for r in mapped if r.get("chosen_rank") == 1)
    top3 = sum(1 for r in mapped if (r.get("chosen_rank") or 0) >= 1)
    rate = (lambda n: round(n / len(mapped), 2) if mapped else None)
    misses = []
    for r in sorted((r for r in mapped if r.get("chosen_rank") != 1), key=lambda x: x.get("at", ""), reverse=True)[:10]:
        cands = r.get("candidates") or []
        misses.append({"at": r.get("at", ""), "mail_date": r.get("mail_date", ""), "subject": r.get("subject", ""),
                       "from_address": r.get("from_address", ""), "chosen_project": r["chosen_project"], "chosen_rank": r.get("chosen_rank") or 0,
                       "top_project": cands[0]["project_id"] if cands else "", "top_reasons": cands[0]["reasons"] if cands else []})
    return {"decisions": len(rows), "saved": len(saved), "ignored": len(decided) - len(saved),
            "first_candidate_hit": first_hit, "first_candidate_rate": round(first_hit / len(saved), 2) if saved else None,
            "senders": senders,
            "hit": {"mapped": len(mapped), "top1": top1, "top3": top3, "outside": len(mapped) - top3,
                    "top1_rate": rate(top1), "top3_rate": rate(top3), "outside_rate": rate(len(mapped) - top3), "misses": misses}}


# ── 498 사내 LLM 요약 + 확인 필요사항 ─────────────────────────────────────────────────────────
AI_BODY_LIMIT = 12000   # 메일 본문은 이만큼까지(다듬은 본문 — 회신 인용 · 서명 걷은 것)
AI_SYSTEM = ("너는 제조 AX 팀의 팀장을 돕는 비서다. 메일을 읽고 한국어 개조식으로 짧게 정리한다. "
             "메일에 없는 사실 · 숫자 · 기한은 지어내지 않는다. 근거가 없으면 '없음'이라고 쓴다.")


def mark_ai_used(draft_id: str, detail: bool) -> None:
    """분류 기록에 "요약을 썼는지"만 남기려고 초안에 표시(내용은 남기지 않음)."""
    with _lock:
        try:
            draft = _load(draft_id)
        except MailDraftError:
            return
        draft["ai_used"] = "detail" if detail else "summary"
        _save(draft)


def ai_prompt(draft_id: str, detail: bool = False, body: str | None = None) -> str:
    """498 — 고른 메일의 요약 프롬프트. 첨부는 이름만(내용은 보내지 않음). 보낸 글 · 받은 답은 어디에도 남기지 않는다."""
    draft = _load(draft_id)
    people = lambda rows: ", ".join(p.get("name") or p.get("address") for p in rows[:8])   # noqa: E731
    files = ", ".join(a["name"] for a in draft.get("attachments", []) if not a.get("inline")) or "없음"
    # 509 — 화면에서 고친 본문이 오면 그것으로(저장 전이라도). 그림은 이름만 — 주소 · 내용은 보내지 않는다.
    text = body if body is not None and body.strip() else (draft.get("body") or "")
    text = re.sub(r"!\[([^\]\n]*)\]\([^)\n]*\)", lambda m: f"[그림: {m.group(1) or '이름 없음'}]", text)
    body = text[:AI_BODY_LIMIT]
    summary_rule = ("## 요약 — 핵심 사실 · 숫자 · 요청 · 기한 · 할 일을 빠짐없이 **최대 20줄** 개조식으로"
                    if detail else "## 요약 — **5줄 내외** 개조식(무엇이 · 어떻게 되었고 · 다음은 무엇인지)")
    return "\n".join([
        "아래 메일을 정리해 주세요. 두 단락만 쓰고 다른 말은 덧붙이지 마세요.",
        "",
        summary_rule,
        "## 확인 필요사항 — **최대 5개**, 한 줄씩. 앞에 [팀장] 또는 [경영진 질문]을 붙인다.",
        "- [팀장] 팀장으로서 챙길 것(기한 · 결정할 것 · 담당 · 리스크)",
        "- [경영진 질문] 경영진이 물을 만한 질문(효과 · 비용 · 일정 · 근거)",
        "- 메일에 근거가 없으면 '없음' 한 줄만.",
        "",
        "---",
        f"제목: {draft.get('subject', '')}",
        f"보낸 사람: {draft['from'].get('name') or ''} <{draft['from'].get('address') or ''}>",
        f"받는 사람: {people(draft.get('to', []))}" + (f" / 참조: {people(draft.get('cc', []))}" if draft.get("cc") else ""),
        f"날짜: {draft.get('date', '')[:16].replace('T', ' ')}",
        f"첨부(이름만): {files}",
        "",
        "본문:",
        body,
    ])


# ── 499 후보 규칙 점검 — 반출 없이 앱 안에서 집계 · 규칙 후보를 쌓인 기록에 다시 매겨 비교 ─────────────────────

def _units(candidate: dict[str, Any]) -> dict[str, float]:
    """후보 하나의 까닭 종류별 개수 — 499 이후 기록은 parts 그대로, 그 전 기록은 까닭 글에서 되짚는다."""
    if candidate.get("parts"):
        return {k: float(v) for k, v in candidate["parts"].items()}
    out: dict[str, float] = {}
    for reason in candidate.get("reasons") or []:
        prefixes = [(k, p) for k, p, _ in REASON_KINDS] + list(REASON_PREFIX_NEW.items())
        for kind, prefix in sorted(prefixes, key=lambda x: -len(x[1])):
            if reason.startswith(prefix):
                n = 1
                if kind in ("subject_words", "body_words", "tag"):
                    n = max(1, len(reason[len(prefix):].split(" · ")))
                out[kind] = out.get(kind, 0) + n
                break
    return out


def _last_decisions() -> list[dict[str, Any]]:
    last: dict[str, dict[str, Any]] = {}
    for row in log_rows():
        last[row.get("draft") or str(len(last))] = row
    return list(last.values())


def _replay(rows: list[dict[str, Any]], weights: dict[str, float], threshold: float) -> dict[str, Any]:
    """기록된 후보(최대 3)를 이 규칙으로 다시 매긴다 — 1순위가 고른 과제면 맞힘, 문턱 아래면 "후보 없음"."""
    mapped = top1 = none = none_was_wrong = 0
    for row in rows:
        if row["decision"] not in MAPPED_DECISIONS or not row.get("chosen_project"):
            continue
        mapped += 1
        scored = sorted(((sum(weights.get(k, 0) * n for k, n in _units(c).items()), c["project_id"]) for c in row.get("candidates") or []),
                        key=lambda x: -x[0])
        if not scored or scored[0][0] < threshold or scored[0][0] <= 0:
            none += 1
            if row.get("chosen_rank") != 1:
                none_was_wrong += 1
            continue
        if scored[0][1] == row["chosen_project"]:
            top1 += 1
    return {"mapped": mapped, "top1": top1, "top1_rate": round(top1 / mapped, 2) if mapped else None,
            "none": none, "none_was_wrong": none_was_wrong}


def rule_check() -> dict[str, Any]:
    rows = _last_decisions()
    mapped = [r for r in rows if r["decision"] in MAPPED_DECISIONS and r.get("chosen_project")]
    # A1 — 까닭별: 1순위 후보가 그 까닭을 가졌을 때 몇 번 · 몇 번 맞았나
    kinds = {kind: {"kind": kind, "label": label, "seen": 0, "hit": 0} for kind, _, label in REASON_KINDS}
    for r in mapped:
        cands = r.get("candidates") or []
        if not cands:
            continue
        for kind in _units(cands[0]):
            if kind in kinds:
                kinds[kind]["seen"] += 1
                kinds[kind]["hit"] += 1 if r.get("chosen_rank") == 1 else 0
    by_reason = [{**v, "rate": round(v["hit"] / v["seen"], 2) if v["seen"] else None} for v in kinds.values() if v["seen"]]
    by_reason.sort(key=lambda x: (x["rate"] if x["rate"] is not None else 1, -x["seen"]))
    # A2 — 자주 헷갈리는 짝(과제 번호만)
    pairs: dict[tuple[str, str], int] = {}
    for r in mapped:
        cands = r.get("candidates") or []
        top = cands[0]["project_id"] if cands else "(후보 없음)"
        if top != r["chosen_project"]:
            pairs[(top, r["chosen_project"])] = pairs.get((top, r["chosen_project"]), 0) + 1
    confusions = [{"suggested": a, "chosen": b, "count": n} for (a, b), n in sorted(pairs.items(), key=lambda x: -x[1])[:10]]
    # A3 — 관련 없음 유형
    ignored = [r for r in rows if r["decision"] == "관련 없음"]
    flags = {"is_list": "메일링(List-Id)", "is_auto": "자동 발송", "is_invite": "회의 초대", "is_reply": "회신", "is_forward": "전달"}
    ignored_types = [{"key": k, "label": label, "count": sum(1 for r in ignored if r.get(k))} for k, label in flags.items()]
    domains: dict[str, int] = {}
    for r in ignored:
        d = r.get("from_domain") or "(없음)"
        domains[d] = domains.get(d, 0) + 1
    # B — 규칙 후보 다시 매기기
    current = rules()
    variants = []
    for v in RULE_VARIANTS:
        weights = dict(DEFAULT_WEIGHTS) if v["key"] != "current" else dict(current["weights"])
        weights.update(v.get("weights") or {})
        threshold = v.get("threshold", current["threshold"] if v["key"] == "current" else 0)
        variants.append({"key": v["key"], "label": v["label"], "applied": current["variant"] == v["key"] or (v["key"] == "current"),
                         **_replay(rows, weights, threshold)})
    return {"decisions": len(rows), "mapped": len(mapped), "by_reason": by_reason, "confusions": confusions,
            "ignored": len(ignored), "ignored_types": ignored_types,
            "ignored_domains": [{"domain": d, "count": n} for d, n in sorted(domains.items(), key=lambda x: -x[1])[:8]],
            "variants": variants, "rule": current}


def apply_rule(key: str) -> dict[str, Any]:
    """[이 규칙 쓰기] — 고른 규칙 후보를 앞으로의 후보 계산에 쓴다("default" 면 처음 규칙으로)."""
    if key == "default":
        _write_json(_rules_path(), {"variant": "default"})
        return rules()
    found = next((v for v in RULE_VARIANTS if v["key"] == key and key != "current"), None)
    if not found:
        raise MailDraftError("규칙 후보가 올바르지 않습니다.")
    weights = dict(DEFAULT_WEIGHTS)
    weights.update(found.get("weights") or {})
    _write_json(_rules_path(), {"variant": key, "weights": weights, "threshold": found.get("threshold", 0),
                                "at": clock.now().isoformat(timespec="seconds")})
    return rules()


# ── 정리 ──────────────────────────────────────────────────────────────

def cleanup() -> int:
    """저장 · 관련 없음 처리 뒤 30일 지난 초안(첨부 사본 포함)을 지운다. 본 메일 번호(seen)는 남긴다. 분류 기록은 3개월."""
    removed = 0
    base = root()
    limit = (clock.now() - timedelta(days=KEEP_DONE_DAYS)).isoformat(timespec="seconds")
    if base.exists():
        for child in base.iterdir():
            if not child.is_dir():
                continue
            data = _read_json(child / "draft.json", None)
            if isinstance(data, dict) and data.get("status") in ("saved", "already", "ignored") and (data.get("decided_at") or "9") < limit:
                shutil.rmtree(child, ignore_errors=True)
                removed += 1
    try:
        path = _log_path()
        if path.exists():
            cut = (clock.now() - timedelta(days=LOG_KEEP_DAYS)).isoformat(timespec="seconds")
            lines = path.read_text(encoding="utf-8").splitlines()
            kept = [line for line in lines if line[8:27] >= cut[:19] or not line.startswith('{"at": "')]
            if len(kept) != len(lines):
                path.write_text("\n".join(kept) + ("\n" if kept else ""), encoding="utf-8")
    except OSError:
        pass
    return removed


# ── 가져오기 방식(474 6절 — 수동 기본, 자동은 옵션만) ─────────────────────

INTERVALS = (15, 30, 60, 120, 240)


def options(owner: str) -> dict[str, Any]:
    data = {**(mailbox._load_all()["accounts"].get(owner) or {}), **mailbox.load(owner)}   # 501 — 공통 칸 + 그 사람 칸
    mode = data.get("fetch_mode") if data.get("fetch_mode") in ("manual", "auto") else "manual"
    interval = data.get("interval_min") if data.get("interval_min") in INTERVALS else 30
    days = data.get("days_default") if isinstance(data.get("days_default"), int) and 1 <= data["days_default"] <= MAX_DAYS else DEFAULT_DAYS
    return {"fetch_mode": mode, "interval_min": interval, "days_default": days, "intervals": list(INTERVALS),
            "auto_ready": True, "configured": bool(data.get("host") and data.get("user") and data.get("password")),
            "protocol": data.get("protocol") or "imap", "work_hours": list(WORK_HOURS),
            "auto": auto_status(owner) if mode == "auto" else None}


# ── 500 자동 가져오기(일정 주기) ─────────────────────────────────────────────────
# 서버 PC 의 프로그램이 1분마다 살펴(`auto_tick`) — 방식이 "자동"이고 메일 설정이 있고 **평일 근무 시간**이면,
# 지난 자동 가져오기에서 주기가 지났을 때 [새 메일 가져오기]와 같은 일을 뒤에서 한다(새 메일만 · 읽기만).
# 손으로 가져오는 중이면 그 회차는 건너뛴다. 결과 · 실패는 메모리에(껐다 켜면 처음부터 — 마지막 가져오기는 state.json 에 남음).
WORK_HOURS = (8, 19)          # 08:00 ~ 18:59
_autos: dict[str, dict[str, Any]] = {}


def _cur_auto() -> dict[str, Any]:
    return _autos.setdefault(current_owner(), {"last_at": None, "last_job": None, "fails": 0, "last_error": None, "last_new": None})


def default_owner() -> str:
    from .settings import leader_name

    return leader_name() or "팀장"


def _in_work_hours(now: datetime) -> bool:
    return now.weekday() < 5 and WORK_HOURS[0] <= now.hour < WORK_HOURS[1]


def _next_auto(now: datetime, interval_min: int) -> datetime:
    """다음 자동 가져오기 시각 — 지난 회차 + 주기, 근무 시간 밖이면 다음 근무일 시작."""
    last = _cur_auto()["last_at"]
    nxt = max(now, last + timedelta(minutes=interval_min)) if last else now
    for _ in range(8):
        if _in_work_hours(nxt):
            return nxt.replace(second=0, microsecond=0)
        start = nxt.replace(hour=WORK_HOURS[0], minute=0, second=0, microsecond=0)
        nxt = start if nxt < start else start + timedelta(days=1)
    return nxt


def _collect_auto_result() -> None:
    """지난 자동 회차가 끝났으면 결과를 거둔다(실패 수 · 새 메일 수)."""
    job_id = _cur_auto().get("last_job")
    if not job_id:
        return
    with _job_lock:
        job = dict(_cur_job())
    if job.get("started") != job_id or job.get("running"):
        return
    if job.get("error"):
        _cur_auto().update(fails=_cur_auto()["fails"] + 1, last_error=job["error"])
    else:
        _cur_auto().update(fails=0, last_error=None, last_new=(job.get("result") or {}).get("new"))
    _cur_auto()["last_job"] = None


def auto_status(owner: str) -> dict[str, Any]:
    _collect_auto_result()
    data = mailbox._load_all()["accounts"].get(owner) or {}
    interval = data.get("interval_min") if data.get("interval_min") in INTERVALS else 30
    now = clock.now().replace(tzinfo=None)   # 자동 가져오기는 이 PC 의 벽시계로 셈(시간대 없이)
    return {"next_at": _next_auto(now, interval).isoformat(timespec="minutes"),
            "last_at": _cur_auto()["last_at"].isoformat(timespec="minutes") if _cur_auto()["last_at"] else None,
            "last_new": _cur_auto()["last_new"], "fails": _cur_auto()["fails"], "last_error": _cur_auto()["last_error"],
            "in_work_hours": _in_work_hours(now)}


def auto_owners() -> list[str]:
    """502 — 자동 가져오기를 살필 사람: 팀장 + 방식을 "자동"으로 둔 사람."""
    names = [default_owner()]
    for name, row in mailbox._load_all()["accounts"].items():
        if isinstance(row, dict) and row.get("fetch_mode") == "auto" and name not in names:
            names.append(name)
    return names


def auto_tick(connect_db, now: datetime | None = None) -> str:
    """1분마다 — 사람마다(502) 할 때가 되었으면 자동 가져오기를 시작한다. 팀장 초안함의 결과를 짧게 돌려준다(시험 · 기록용)."""
    first = ""
    for name in auto_owners():
        token = use_owner(name)
        try:
            result = _auto_tick_one(connect_db, now)
        except Exception as exc:  # noqa: BLE001 — 한 사람의 실패가 다른 사람을 막지 않게
            result = f"error:{exc}"
        finally:
            _owner_var.reset(token)
        first = first or result
    return first


def _auto_tick_one(connect_db, now: datetime | None = None) -> str:
    _collect_auto_result()
    owner = current_owner()
    opts = options(owner)
    if opts["fetch_mode"] != "auto":
        return "manual"
    if not opts["configured"]:
        return "not-configured"
    now = (now or clock.now()).replace(tzinfo=None)
    if not _in_work_hours(now):
        return "off-hours"
    last = _cur_auto()["last_at"]
    if last and now - last < timedelta(minutes=opts["interval_min"]):
        return "wait"
    with _job_lock:
        busy = bool(_cur_job().get("running"))
    if busy:
        return "busy"
    _cur_auto()["last_at"] = now
    try:
        job = start_fetch(owner, opts["days_default"], connect_db)
    except MailDraftError as exc:
        _cur_auto().update(fails=_cur_auto()["fails"] + 1, last_error=str(exc))
        return "error"
    with _job_lock:
        _cur_auto()["last_job"] = _cur_job().get("started")
    return "started" if job.get("running") or job.get("finished") else "started"


def save_options(owner: str, changes: dict[str, Any]) -> dict[str, Any]:
    everything = mailbox._load_all()
    account = everything["accounts"].setdefault(owner, {})
    if changes.get("fetch_mode") is not None:
        if changes["fetch_mode"] not in ("manual", "auto"):
            raise MailDraftError("가져오기 방식은 수동 · 자동 중 하나입니다.")
        account["fetch_mode"] = changes["fetch_mode"]
    if changes.get("interval_min") is not None:
        if changes["interval_min"] not in INTERVALS:
            raise MailDraftError("자동 주기는 15분 · 30분 · 1시간 · 2시간 · 4시간 중 하나입니다(최소 15분).")
        account["interval_min"] = changes["interval_min"]
    if changes.get("days_default") is not None:
        days = int(changes["days_default"])
        if not 1 <= days <= MAX_DAYS:
            raise MailDraftError(f"기간은 1 ~ {MAX_DAYS}일 사이로 골라 주세요.")
        account["days_default"] = days
    mailbox._write(everything)
    return options(owner)
