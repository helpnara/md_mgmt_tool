"""503 S1 — PC 를 켜면 프로그램도 함께 켜기(서버 PC · 윈도우).

윈도우 시작프로그램 폴더(사용자 것)에 `run.bat` 을 부르는 작은 명령 파일 하나를 두고, 끄면 지운다.
레지스트리 · 예약 작업은 건드리지 않는다 — 지우기 쉽고 관리자 권한이 필요 없다. 켜져 있는지는 그 파일이 있는지로 본다.
시험(리눅스)에서는 `MD_MGMT_STARTUP_DIR` 로 폴더를 바꿔 파일을 만드는 부분까지 본다 — 실제로 PC 를 다시 켜서 뜨는지는 체크리스트.
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from ..config import REPO_ROOT

FILE_NAME = "느린나이테 켜기.cmd"


def startup_dir() -> Path | None:
    override = os.environ.get("MD_MGMT_STARTUP_DIR")
    if override:
        return Path(override)
    if os.name != "nt":
        return None
    appdata = os.environ.get("APPDATA")
    if not appdata:
        return None
    return Path(appdata) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup"


def _script() -> str:
    home = str(REPO_ROOT)
    # 창은 작게(최소화) — run.bat 이 서버를 띄운다. 경로에 빈칸 · 한글이 있어도 되게 따옴표
    return "\r\n".join(["@echo off", "chcp 65001 >nul", f'cd /d "{home}"', f'start "느린 나이테" /min "{home}\\run.bat"', ""])


def status() -> dict[str, Any]:
    folder = startup_dir()
    if folder is None:
        return {"supported": False, "enabled": False, "path": None}
    path = folder / FILE_NAME
    return {"supported": True, "enabled": path.exists(), "path": str(path)}


def set_enabled(enabled: bool) -> dict[str, Any]:
    folder = startup_dir()
    if folder is None:
        raise ValueError("윈도우 PC 에서만 켤 수 있습니다.")
    path = folder / FILE_NAME
    if enabled:
        folder.mkdir(parents=True, exist_ok=True)
        path.write_bytes(_script().encode("utf-8"))
    else:
        path.unlink(missing_ok=True)
    return status()
