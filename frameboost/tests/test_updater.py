"""Tests for auto-update: version check, checksum verification and the file swap."""
from __future__ import annotations

import hashlib
import json
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from frameboost import updater  # noqa: E402

EXE = b"MZ new FrameBoost build"


def fake_fetch(build: int, sha: str | None = None, exe: bytes = EXE):
    def fetch(url: str, timeout: float) -> bytes:
        if url == updater.VERSION_URL:
            return json.dumps({"version": "0.3.0", "build": build, "sha256": sha or hashlib.sha256(exe).hexdigest()}).encode()
        if url == updater.EXE_URL:
            return exe
        raise AssertionError(f"unexpected URL {url}")
    return fetch


def test_newer_build_is_offered_and_same_build_is_not():
    info = updater.check(fake_fetch(12), current_build=11)
    assert info and info.build == 12 and info.label == "0.3.0 (build 12)"
    assert updater.check(fake_fetch(12), current_build=12) is None
    assert updater.check(fake_fetch(12), current_build=13) is None


def test_check_failure_is_a_clear_error():
    def offline(url, timeout):
        raise OSError("no internet")
    with pytest.raises(updater.UpdateError, match="Couldn't check"):
        updater.check(offline, current_build=1)


def test_download_verifies_checksum(tmp_path):
    info = updater.check(fake_fetch(5), current_build=1)
    path = updater.download(info, tmp_path, fake_fetch(5))
    assert path.read_bytes() == EXE


def test_tampered_download_is_rejected_and_not_saved(tmp_path):
    info = updater.check(fake_fetch(5), current_build=1)
    with pytest.raises(updater.UpdateError, match="doesn't match"):
        updater.download(info, tmp_path, fake_fetch(5, exe=b"MZ something else"))
    assert not (tmp_path / "FrameBoost-new.exe").exists()


def test_swap_keeps_old_copy(tmp_path):
    cur, new = tmp_path / "FrameBoost.exe", tmp_path / "FrameBoost-new.exe"
    cur.write_bytes(b"old"); new.write_bytes(b"new")
    old = updater.swap_in(new, cur)
    assert cur.read_bytes() == b"new" and old.read_bytes() == b"old" and not new.exists()


def test_swap_rolls_back_if_new_file_cant_be_moved(tmp_path, monkeypatch):
    cur, new = tmp_path / "FrameBoost.exe", tmp_path / "missing-new.exe"
    cur.write_bytes(b"old")
    with pytest.raises(OSError):
        updater.swap_in(new, cur)
    assert cur.read_bytes() == b"old"                      # original back in place


def test_from_source_points_to_download_page(tmp_path):
    with pytest.raises(updater.UpdateError, match="from source"):
        updater.install_and_restart(tmp_path / "x.exe")


def test_restart_starts_a_separate_program(tmp_path, monkeypatch):
    """The new copy must not reuse this copy's PyInstaller temp folder ("Failed to remove temporary directory")."""
    from frameboost import updater
    exe = tmp_path / "FrameBoost.exe"
    exe.write_bytes(b"old")
    new = tmp_path / "FrameBoost-new.exe"
    new.write_bytes(b"new")
    started = {}
    monkeypatch.setattr(updater.sys, "frozen", True, raising=False)
    monkeypatch.setattr(updater.sys, "executable", str(exe))
    monkeypatch.setattr(updater.subprocess, "Popen", lambda args, **kw: started.update(args=args, **kw))
    updater.install_and_restart(new)
    assert exe.read_bytes() == b"new"
    assert started["env"]["PYINSTALLER_RESET_ENVIRONMENT"] == "1"
