"""503 S2 · S3 — 백업을 끝까지 읽어 확인 · 30일마다 되살릴 수 있는지 점검 · 둘째 위치에 한 벌 더."""
from __future__ import annotations

import zipfile
from datetime import datetime, timedelta

import pytest

from app.services import backup


def test_verify_reads_every_member_and_catches_a_broken_body(tmp_path):
    good = tmp_path / "good.zip"
    with zipfile.ZipFile(good, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("a.md", "가" * 5000)
        archive.writestr("b.md", "나" * 5000)
    assert backup._verify_zip(good, 2) == 2
    raw = bytearray(good.read_bytes())
    start = raw.find(b"a.md") + 40          # 첫 파일 본문 한가운데를 망가뜨린다(목차는 그대로)
    raw[start:start + 20] = b"\x00" * 20
    bad = tmp_path / "bad.zip"
    bad.write_bytes(bytes(raw))
    with pytest.raises(OSError):
        backup._verify_zip(bad, 2)


def test_run_copies_to_second_and_checks_latest(client, tmp_path):
    first, second = tmp_path / "b1", tmp_path / "b2"
    first.mkdir(); second.mkdir()
    client.post("/api/projects", json={"title": "백업 시험 과제"})
    assert client.put("/api/settings", json={"backup_dir": str(first), "backup_dir2": str(second)}).status_code == 200
    assert client.put("/api/settings", json={"backup_dir2": str(first)}).status_code == 400   # 첫째와 같은 폴더
    done = client.post("/api/settings/backup/run").json()
    assert done["verified"] is True and done["second"]["ok"] is True
    assert list(second.glob("*.zip")) and [p.name for p in second.glob("*.zip")] == [p.name for p in first.glob("*.zip")]
    check = client.post("/api/settings/backup/check").json()
    assert check["ok"] is True and check["docs"] >= 1
    status = client.get("/api/settings/backup/status").json()
    assert status["check"]["ok"] is True and status["second"]["count"] == 1 and "same_disk" in status
    assert backup.check_due(datetime.now()) is False and backup.check_due(datetime.now() + timedelta(days=31)) is True


def test_autostart_file_on_and_off(client, tmp_path, monkeypatch):
    """503 S1 — 시작프로그램 폴더에 run.bat 을 부르는 파일을 만들고/지운다(실제 재부팅은 체크리스트)."""
    monkeypatch.setenv("MD_MGMT_STARTUP_DIR", str(tmp_path / "Startup"))
    assert client.get("/api/settings/autostart").json() == {"supported": True, "enabled": False, "path": str(tmp_path / "Startup" / "느린나이테 켜기.cmd")}
    on = client.put("/api/settings/autostart", json={"enabled": True}).json()
    text = (tmp_path / "Startup" / "느린나이테 켜기.cmd").read_text(encoding="utf-8")
    assert on["enabled"] is True and "run.bat" in text and "/min" in text
    assert client.put("/api/settings/autostart", json={"enabled": False}).json()["enabled"] is False
    assert not (tmp_path / "Startup" / "느린나이테 켜기.cmd").exists()


def test_verify_reports_bytes_read(tmp_path):
    """504 — 큰 백업 점검이 멈춘 듯 보이지 않게: 읽은 크기 / 전체 크기를 알린다(마지막에는 전부)."""
    path = tmp_path / "big.zip"
    with zipfile.ZipFile(path, "w", zipfile.ZIP_STORED) as archive:
        archive.writestr("a.bin", b"x" * 300_000)
        archive.writestr("b.md", "가" * 1000)
    seen = []
    backup._verify_zip(path, 2, progress=lambda done, total, b=0, bt=0: seen.append((done, total, b, bt)))
    assert seen[-1] == (2, 2, 303_000, 303_000)


def test_check_endpoint_tracks_progress(client, tmp_path):
    client.post("/api/projects", json={"title": "가"})
    target = tmp_path / "백업"
    target.mkdir()
    client.put("/api/settings", json={"backup_dir": str(target)})
    assert client.post("/api/settings/backup/run").status_code == 200
    assert client.post("/api/settings/backup/check").json()["ok"] is True
    task = client.get("/api/running", params={"key": "backup-check"}).json()["tasks"][-1]
    assert task["state"] == "done" and "끝까지 읽기" in task["phase"] and task["bytes_total"] > 0
