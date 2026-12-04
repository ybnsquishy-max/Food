"""Tests for the second batch of tweaks: apply, status, undo, and when they're unavailable."""
from __future__ import annotations

import logging
import os
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from frameboost.backup import BackupStore  # noqa: E402
from frameboost.demo import FakeWindows  # noqa: E402
from frameboost.system import MemoryRegistry, RegValue  # noqa: E402
from frameboost.demo import demo_clean_targets  # noqa: E402
from frameboost.tweaks import TweakContext, TweakEngine, WindowedOptimizationsTweak, clean_targets  # noqa: E402

LOG = logging.getLogger("frameboost.test")
YES = lambda msg: True  # noqa: E731
CV = r"SOFTWARE\Microsoft\Windows NT\CurrentVersion"


def make(tmp_path, values=None, build="26100"):
    reg = MemoryRegistry(values or {})
    reg.write("HKLM", CV, "CurrentBuildNumber", RegValue(build, "REG_SZ"))
    snapshot = dict(reg.values)
    eng = TweakEngine(TweakContext(reg, FakeWindows(), BackupStore(tmp_path / "b.json", reg, LOG), LOG))
    return reg, eng, snapshot


@pytest.mark.parametrize("tid", ["game_dvr", "windowed_opt", "hags", "visual_effects", "mouse_accel"])
def test_each_tweak_applies_then_undo_leaves_registry_exactly_as_before(tmp_path, tid):
    reg, eng, before = make(tmp_path, {
        ("HKCU", r"Control Panel\Desktop", "UserPreferencesMask"): RegValue(bytes.fromhex("9e1e078012000000"), "REG_BINARY"),
        ("HKCU", r"Control Panel\Mouse", "MouseSpeed"): RegValue("1", "REG_SZ"),
        ("HKCU", r"Control Panel\Mouse", "MouseThreshold1"): RegValue("6", "REG_SZ"),
        ("HKCU", r"Control Panel\Mouse", "MouseThreshold2"): RegValue("10", "REG_SZ"),
    })
    before = dict(reg.values)
    tweak = eng.get(tid)
    assert tweak.status(eng.ctx).applied is False
    [r] = eng.apply({tid: None}, YES)
    assert r.ok, r.message
    assert tweak.status(eng.ctx).applied is True
    assert reg.values != before
    assert all(x.ok for x in eng.undo(tid))
    assert reg.values == before and tweak.status(eng.ctx).applied is False and eng.ctx.backup.entries == []


def test_game_dvr_writes_only_what_is_needed(tmp_path):
    reg, eng, _ = make(tmp_path)
    eng.apply({"game_dvr": None}, YES)
    names = {n for (_h, _p, n) in reg.values}
    assert {"GameDVR_Enabled", "AppCaptureEnabled"} <= names
    assert "HistoricalCaptureEnabled" not in names            # already off by default: left alone


def test_windowed_optimizations_keeps_other_directx_settings(tmp_path):
    key = ("HKCU", WindowedOptimizationsTweak.PATH, WindowedOptimizationsTweak.NAME)
    reg, eng, _ = make(tmp_path, {key: RegValue("VRROptimizeEnable=0;SwapEffectUpgradeEnable=0;", "REG_SZ")})
    eng.apply({"windowed_opt": None}, YES)
    assert reg.read(*key).value == "VRROptimizeEnable=0;SwapEffectUpgradeEnable=1;"
    eng.undo("windowed_opt")
    assert reg.read(*key).value == "VRROptimizeEnable=0;SwapEffectUpgradeEnable=0;"


@pytest.mark.parametrize("tid,build,text", [("windowed_opt", "19045", "Windows 11"), ("hags", "18363", "2004")])
def test_unavailable_on_older_windows(tmp_path, tid, build, text):
    reg, eng, before = make(tmp_path, build=build)
    assert text in eng.get(tid).available(eng.ctx)
    [r] = eng.apply({tid: None}, YES)
    assert not r.ok and "Not available" in r.message and reg.values == before


def test_hags_is_moderate_and_needs_restart(tmp_path):
    reg, eng, _ = make(tmp_path)
    t = eng.get("hags")
    assert t.risk == "moderate" and "restart" in t.note
    eng.apply({"hags": None}, YES)
    assert reg.read("HKLM", r"SYSTEM\CurrentControlSet\Control\GraphicsDrivers", "HwSchMode").value == 2


def test_mouse_without_live_hook_says_sign_out_and_never_touches_the_real_mouse(tmp_path):
    reg, eng, _ = make(tmp_path)                 # tests/demo: no live hook connected
    [r] = eng.apply({"mouse_accel": None}, YES)
    assert "sign out" in r.message


def test_mouse_applies_live_and_reapplies_original_on_undo(tmp_path):
    reg, eng, _ = make(tmp_path, {("HKCU", r"Control Panel\Mouse", "MouseSpeed"): RegValue("1", "REG_SZ"),
                                  ("HKCU", r"Control Panel\Mouse", "MouseThreshold1"): RegValue("6", "REG_SZ"),
                                  ("HKCU", r"Control Panel\Mouse", "MouseThreshold2"): RegValue("10", "REG_SZ")})
    calls = []
    eng.ctx.apply_mouse = lambda t1, t2, speed: calls.append((t1, t2, speed)) or True
    [r] = eng.apply({"mouse_accel": None}, YES)
    assert r.ok and "sign out" not in r.message and calls == [(0, 0, 0)]
    eng.undo("mouse_accel")
    assert calls[-1] == (6, 10, 1)


# ------------------------------------------------------------------ temp cleaning

def _file(path: Path, size: int, age_h: float) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x" * size)
    t = time.time() - age_h * 3600
    os.utime(path, (t, t))
    return path


def test_temp_clean_deletes_old_temp_files_only_and_is_not_undoable(tmp_path, monkeypatch):
    temp, local = tmp_path / "Temp", tmp_path / "Local"
    monkeypatch.setenv("TEMP", str(temp)); monkeypatch.setenv("LOCALAPPDATA", str(local))
    monkeypatch.delenv("SystemRoot", raising=False); monkeypatch.delenv("USERPROFILE", raising=False)
    old = _file(temp / "old.tmp", 1000, 48)
    nested = _file(temp / "setup123" / "old.cab", 2000, 48)
    young = _file(temp / "installer-running.msi", 500, 1)        # less than a day old: kept
    shader = _file(local / "D3DSCache" / "abc" / "cache.idx", 3000, 1)
    outside = _file(tmp_path / "Documents" / "keep.txt", 10, 100)
    (temp / "link-to-docs").symlink_to(tmp_path / "Documents", target_is_directory=True)

    reg, eng, _ = make(tmp_path)
    eng.ctx.clean_targets = lambda shaders: clean_targets(shaders, allow_non_windows=True)
    [r] = eng.apply({"temp_clean": "temp"}, YES)
    assert r.ok and "Deleted 2 files" in r.message
    assert not old.exists() and not nested.exists() and not (temp / "setup123").exists()
    assert young.exists() and shader.exists() and outside.exists()     # links are never followed
    assert eng.ctx.backup.entries == [] and not eng.get("temp_clean").reversible

    [r] = eng.apply({"temp_clean": "temp_shaders"}, YES)
    assert not shader.exists() and outside.exists() and young.exists()


def test_cleaner_does_nothing_unless_connected_to_real_folders(tmp_path, monkeypatch):
    victim = _file(tmp_path / "NotReallyTemp" / "important.doc", 100, 72)
    monkeypatch.setenv("TEMP", str(victim.parent))
    monkeypatch.setattr("frameboost.system.IS_WINDOWS", True)          # even on Windows
    reg, eng, _ = make(tmp_path)                                       # no clean_targets connected
    [r] = eng.apply({"temp_clean": "temp_shaders"}, YES)
    assert victim.exists() and "Deleted 0 files" in r.message


def test_real_cleaner_refuses_off_windows(monkeypatch):
    monkeypatch.setattr("frameboost.system.IS_WINDOWS", False)
    assert clean_targets(True) == []


def test_demo_mode_cleans_only_its_sandbox(tmp_path, monkeypatch):
    victim = _file(tmp_path / "RealTemp" / "real-file.tmp", 100, 72)
    monkeypatch.setenv("TEMP", str(victim.parent))
    monkeypatch.setattr("frameboost.system.IS_WINDOWS", True)          # even if it thinks it's on Windows
    reg, eng, _ = make(tmp_path)
    eng.ctx.clean_targets = demo_clean_targets()
    [r] = eng.apply({"temp_clean": "temp_shaders"}, YES)
    assert r.ok and "Deleted 5 files" in r.message and victim.exists()          # 3 temp + 2 cache files, all fake
