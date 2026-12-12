"""요청마다 새 DB 커넥션.

**하나를 돌려쓰면 안 된다.** FastAPI 는 동기 엔드포인트를 스레드 풀에서 돌리므로
요청 여러 건이 동시에 흐른다. 그때 커넥션 하나를 나눠 쓰면 두 가지가 터진다.

  · 한쪽이 커서를 훑는 도중 다른 쪽이 커밋하면 그 커서가 끊긴다
    → `sqlite3.ProgrammingError: bad parameter or other API misuse` (실사용에서 나온 500)
  · 같은 커넥션이면 **아직 커밋하지 않은 중간 상태까지 보인다.**
    재인덱싱이 과제를 지웠다 다시 넣는 사이에 다른 요청이 읽으면 빈 결과를 본다

요청마다 커넥션을 따로 열면 둘 다 사라진다. WAL 이라 읽는 쪽은 서로를 막지 않고,
각자 **마지막으로 커밋된 상태**만 본다. 여는 비용은 마이크로초 단위다.

`_conn` 은 기동 때 한 번 쓰는 것(색인 점검·재작성)과 뒤에서 도는 백업용으로만 남긴다.
"""
from __future__ import annotations

import sqlite3
import threading
from collections.abc import Iterator

from typing import Annotated

from fastapi import HTTPException, Path, Request

from .db import connect, open_index

_conn: sqlite3.Connection | None = None

# 쓰는 요청은 한 번에 하나씩만 흐르게 한다.
#
# SQLite 는 읽던 커넥션이 쓰기로 올라설 때 다른 쪽이 이미 쓰고 있으면 **기다리지 않고**
# 곧바로 "database is locked" 를 낸다 (busy_timeout 이 듣지 않는 구간이다).
# 게다가 두 쓰기가 겹치면 논리적으로도 어긋난다 — 과제를 만드는 사이에 전체 재인덱싱이
# 끼어들면, 방금 만든 과제를 "폴더에 없던 것"으로 보고 색인에서 지워 버린다.
#
# 이 도구는 한 사람이 쓴다. 쓰기를 줄 세워도 잃는 것이 없고, 이 두 가지가 함께 사라진다.
# 읽기는 그대로 동시에 흐른다 (WAL 이라 서로를 막지 않는다).
_write_lock = threading.Lock()
# 쓰기 차례를 기다리는 최대 시간(초) (TODO 206 ㉚). 네트워크 드라이브 vault 가 멎어 쓰기 하나가 영원히 잠그면
# 뒤의 쓰기들이 스레드 풀(64)을 다 채워 읽기까지 멈췄다. 기다리다 지나면 503 으로 돌려보낸다.
WRITE_LOCK_TIMEOUT = 30.0
WRITE_BUSY_DETAIL = "다른 저장이 끝나기를 기다리다 시간이 지났습니다. 잠시 뒤 다시 시도하세요."

# 읽기만 하는 메서드. 나머지는 모두 쓰기로 본다.
_READ_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})

# 읽기 계산도 한 번에 하나씩 (TODO 450 A).
#
# 파이썬 SQLite 는 줄 하나를 읽을 때마다 계산 차례(GIL)를 놓았다 다시 잡는다. 무거운 읽기 여럿이 동시에 돌면 그 주고받기가
# 일보다 커져서, 혼자 0.12초인 검색이 10개 동시면 8.5초가 됐다(차례로 10번은 0.96초). 진행일지 표를 읽기만 해도 47배.
# 줄을 세우면 큰 자료(과제 420)에서 30명 동시 p95 24.6초 → 0.9초, 모두 끝나는 시간 26.8초 → 4.5초였다(둘씩은 1.6초 — 하나가 낫다).
# 화면 파일 · 오래 흐르는 내려받기(백업 · 과제 내보내기 · 첨부)는 줄에서 뺀다 — 몇 초씩 다른 읽기를 막지 않게.
_read_gate = threading.BoundedSemaphore(1)
READ_GATE_TIMEOUT = 60.0
READ_BUSY_DETAIL = "서버가 바빠 답이 늦어졌습니다. 잠시 뒤 다시 시도하세요."
_UNGATED_PREFIXES = ("/api/backup", "/files/")


def _gated(request: Request) -> bool:
    url = getattr(request, "url", None)
    if url is None:   # 기동 · 시험이 직접 부르는 것
        return False
    path = url.path
    return not path.startswith(_UNGATED_PREFIXES) and not (path.startswith("/api/projects/") and path.endswith("/export"))


def setup() -> tuple[sqlite3.Connection, bool]:
    """기동용 커넥션. 색인 구조를 점검하고 필요하면 다시 만든다."""
    global _conn
    _conn, rebuilt = open_index()
    return _conn, rebuilt


def swap() -> sqlite3.Connection:
    """지금 설정의 색인을 **먼저 연 뒤** 바꿔 끼운다 (TODO 297 — 체험 · 내 자료 바꾸기).

    예전에는 닫고(teardown) 다시 열어(setup) 그 사이에 들어온 요청이 "DB가 초기화되지 않았습니다" 로 넘어졌다.
    """
    global _conn
    new, _ = open_index()
    old, _conn = _conn, new
    if old is not None:
        try:
            old.close()
        except Exception:  # noqa: BLE001 — 옛 연결을 닫다 실패해도 새 연결은 이미 쓰인다
            pass
    return new


def teardown() -> None:
    global _conn
    if _conn is not None:
        _conn.close()
        _conn = None


def get_db(request: Request) -> Iterator[sqlite3.Connection]:
    """이 요청만 쓰는 커넥션. 끝나면 닫는다. 쓰는 요청이면 순서를 기다린다."""
    if _conn is None:
        raise RuntimeError("DB가 초기화되지 않았습니다.")

    writing = request.method not in _READ_METHODS
    if writing and not _write_lock.acquire(timeout=WRITE_LOCK_TIMEOUT):
        raise HTTPException(status_code=503, detail=WRITE_BUSY_DETAIL)  # TODO 206 ㉚
    gated = not writing and _gated(request)
    if gated and not _read_gate.acquire(timeout=READ_GATE_TIMEOUT):
        raise HTTPException(status_code=503, detail=READ_BUSY_DETAIL)
    try:
        conn = connect()
        try:
            yield conn
        finally:
            conn.close()
    finally:
        if gated:
            _read_gate.release()
        if writing:
            _write_lock.release()


# 줄 번호(진행일지·보고·첨부·역량 기록)의 범위 (TODO 167). 스무 자리 번호가 오면 SQLite 정수 범위를
# 넘어 500 이 났다 — 화면에서는 닿지 않지만 오류 기록을 더럽힌다. 범위 밖은 422 로 돌려보낸다.
RowId = Annotated[int, Path(ge=1, le=2**63 - 1)]
