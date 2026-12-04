"""Tests for the backup / restore logic (the part that has to be right). Run:  python -m pytest tests -q"""
from __future__ import annotations

import json
import logging
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from frameboost.backup import BackupError, BackupStore, create_restore_point  # noqa: E402
from frameboost.demo import FakeWindows  # noqa: E402
from frameboost.system import MemoryRegistry, RegValue  # noqa: E402
from frameboost.tweaks import (BALANCED, HIGH_PERFORMANCE, GameModeTweak, PowerPlanTweak,  # noqa: E402
                               TweakContext, TweakEngine)

GB = r"Software\Microsoft\GameBar"
LOG = logging.getLogger("frameboost.test")
YES = lambda msg: True   # noqa: E731
NO = lambda msg: False   # noqa: E731


def make(tmp_path: Path, reg: MemoryRegistry | None = None, win: FakeWindows | None = None):
    reg = reg if reg is not None else MemoryRegistry()
    win = win or FakeWindows()
    store = BackupStore(tmp_path / "backup.json", reg, LOG)
    engine = TweakEngine(TweakContext(reg, win, store, LOG))
    return reg, win, store, engine


# ------------------------------------------------------------------ registry snapshots

def test_snapshot_records_existing_value_and_restores_it(tmp_path):
    reg = MemoryRegistry({("HKCU", GB, "AutoGameModeEnabled"): RegValue(0, "REG_DWORD")})
    store = BackupStore(tmp_path / "b.json", reg, LOG)
    store.snapshot_registry("t", "HKCU", GB, "AutoGameModeEnabled")
    reg.write("HKCU", GB, "AutoGameModeEnabled", RegValue(1, "REG_DWORD"))
    [r] = store.restore("t")
    assert r.ok and reg.read("HKCU", GB, "AutoGameModeEnabled") == RegValue(0, "REG_DWORD")
    assert store.entries == []


def test_value_that_did_not_exist_is_deleted_on_undo_and_new_key_removed(tmp_path):
    reg = MemoryRegistry()
    store = BackupStore(tmp_path / "b.json", reg, LOG)
    store.snapshot_registry("t", "HKCU", r"Software\FrameBoostTest", "X")
    reg.write("HKCU", r"Software\FrameBoostTest", "X", RegValue(5, "REG_DWORD"))
    store.restore("t")
    assert reg.read("HKCU", r"Software\FrameBoostTest", "X") is None
    assert not reg.key_exists("HKCU", r"Software\FrameBoostTest")      # the key FrameBoost created is gone too


def test_existing_key_is_never_deleted(tmp_path):
    reg = MemoryRegistry({("HKCU", GB, "Other"): RegValue("keep", "REG_SZ")})
    store = BackupStore(tmp_path / "b.json", reg, LOG)
    store.snapshot_registry("t", "HKCU", GB, "New")
    reg.write("HKCU", GB, "New", RegValue(1, "REG_DWORD"))
    store.restore("t")
    assert reg.read("HKCU", GB, "Other") == RegValue("keep", "REG_SZ") and reg.key_exists("HKCU", GB)


def test_reapplying_never_overwrites_the_true_original(tmp_path):
    reg = MemoryRegistry({("HKCU", GB, "V"): RegValue(0, "REG_DWORD")})
    store = BackupStore(tmp_path / "b.json", reg, LOG)
    store.snapshot_registry("t", "HKCU", GB, "V")
    reg.write("HKCU", GB, "V", RegValue(1, "REG_DWORD"))
    store.snapshot_registry("t", "HKCU", GB, "v")          # second apply (and case-insensitive)
    assert len(store.entries) == 1 and store.entries[0]["original"]["value"] == 0
    store.restore("t")
    assert reg.read("HKCU", GB, "V").value == 0


@pytest.mark.parametrize("value", [RegValue("a string", "REG_SZ"), RegValue(b"\x90\x12\x03\x80", "REG_BINARY"),
                                   RegValue(["one", "two"], "REG_MULTI_SZ"), RegValue(2**40, "REG_QWORD"),
                                   RegValue(r"%TEMP%\x", "REG_EXPAND_SZ")])
def test_every_value_type_round_trips_through_the_json_file(tmp_path, value):
    reg = MemoryRegistry({("HKCU", GB, "V"): value})
    BackupStore(tmp_path / "b.json", reg, LOG).snapshot_registry("t", "HKCU", GB, "V")
    reg.write("HKCU", GB, "V", RegValue(0, "REG_DWORD"))
    reloaded = BackupStore(tmp_path / "b.json", reg, LOG)            # e.g. after a restart
    reloaded.restore("t")
    assert reg.read("HKCU", GB, "V") == value


def test_backup_is_on_disk_before_the_change_happens(tmp_path):
    reg = MemoryRegistry({("HKCU", GB, "AutoGameModeEnabled"): RegValue(0, "REG_DWORD")})
    reg.fail_writes.add(("HKCU", GB, "AutoGameModeEnabled"))        # the change itself fails...
    store = BackupStore(tmp_path / "b.json", reg, LOG)
    with pytest.raises(Exception):
        GameModeTweak().apply(TweakContext(reg, FakeWindows(), store, LOG))
    saved = json.loads((tmp_path / "b.json").read_text())
    assert saved["entries"][0]["original"]["value"] == 0             # ...but the original was saved first


def test_failed_restore_keeps_the_record_so_undo_can_be_retried(tmp_path):
    reg = MemoryRegistry({("HKCU", GB, "V"): RegValue(0, "REG_DWORD")})
    store = BackupStore(tmp_path / "b.json", reg, LOG)
    store.snapshot_registry("t", "HKCU", GB, "V")
    reg.write("HKCU", GB, "V", RegValue(1, "REG_DWORD"))
    reg.fail_writes.add(("HKCU", GB, "V"))
    [r] = store.restore("t")
    assert not r.ok and "Access denied" in r.message and store.has_backup("t")
    reg.fail_writes.clear()
    [r] = store.restore("t")
    assert r.ok and reg.read("HKCU", GB, "V").value == 0 and not store.has_backup("t")


def test_damaged_backup_file_is_never_overwritten(tmp_path):
    p = tmp_path / "b.json"
    p.write_text("{ this is not json")
    with pytest.raises(BackupError, match="damaged"):
        BackupStore(p, MemoryRegistry(), LOG)
    assert p.read_text() == "{ this is not json"


def test_save_is_atomic_no_temp_file_left(tmp_path):
    store = BackupStore(tmp_path / "b.json", MemoryRegistry(), LOG)
    store.record("t", "custom", {"a": 1})
    assert (tmp_path / "b.json").exists() and not (tmp_path / "b.tmp").exists()


def test_unknown_kind_reports_error_instead_of_crashing(tmp_path):
    store = BackupStore(tmp_path / "b.json", MemoryRegistry(), LOG)
    store.record("t", "mystery", {})
    [r] = store.restore("t")
    assert not r.ok and "Don't know how to undo" in r.message


# ------------------------------------------------------------------ tweaks end to end

def test_game_mode_apply_and_undo(tmp_path):
    reg = MemoryRegistry({("HKCU", GB, "AutoGameModeEnabled"): RegValue(0, "REG_DWORD")})
    reg, win, store, engine = make(tmp_path, reg)
    tweak = engine.get("game_mode")
    assert tweak.status(engine.ctx).applied is False
    [res] = engine.apply({"game_mode": None}, YES)
    assert res.ok and tweak.status(engine.ctx).applied is True
    assert reg.read("HKCU", GB, "AutoGameModeEnabled").value == 1
    assert reg.read("HKCU", GB, "AllowAutoGameMode") is None        # Windows default was already "on": left alone
    engine.undo("game_mode")
    assert reg.read("HKCU", GB, "AutoGameModeEnabled").value == 0 and tweak.status(engine.ctx).applied is False


def test_game_mode_already_on_changes_nothing(tmp_path):
    reg, win, store, engine = make(tmp_path)
    [res] = engine.apply({"game_mode": None}, YES)
    assert res.ok and "nothing changed" in res.message and store.entries == [] and reg.values == {}


def test_power_plan_high_performance_apply_and_undo(tmp_path):
    win = FakeWindows()
    win.schemes[HIGH_PERFORMANCE] = "High performance"
    reg, win, store, engine = make(tmp_path, win=win)
    [res] = engine.apply({"power_plan": "high"}, YES)
    assert res.ok and win.active == HIGH_PERFORMANCE and "Balanced to High performance" in res.message
    assert engine.get("power_plan").status(engine.ctx).applied
    [u] = engine.undo("power_plan")
    assert u.ok and win.active == BALANCED and HIGH_PERFORMANCE in win.schemes      # Windows' own plan is kept


def test_hidden_plan_is_created_then_deleted_on_undo(tmp_path):
    reg, win, store, engine = make(tmp_path)           # High Performance hidden, as on many laptops
    [res] = engine.apply({"power_plan": "ultimate"}, YES)
    created = store.entries_for("power_plan")[0]["created_guid"]
    assert res.ok and created and win.active == created and win.schemes[created] == "Ultimate Performance"
    engine.undo("power_plan")
    assert win.active == BALANCED and created not in win.schemes


def test_power_plan_undo_survives_restart(tmp_path):
    reg, win, store, engine = make(tmp_path)
    engine.apply({"power_plan": "high"}, YES)
    # FrameBoost closed and reopened: a brand-new store and engine read the file from disk.
    store2 = BackupStore(tmp_path / "backup.json", reg, LOG)
    engine2 = TweakEngine(TweakContext(reg, win, store2, LOG))
    results = engine2.undo_all()
    assert all(r.ok for r in results) and win.active == BALANCED and store2.entries == []


def test_previous_plan_deleted_falls_back_to_balanced(tmp_path):
    win = FakeWindows()
    custom = "deadbeef-0000-0000-0000-000000000000"
    win.schemes[custom], win.active = "My plan", custom
    reg, win, store, engine = make(tmp_path, win=win)
    engine.apply({"power_plan": "high"}, YES)
    del win.schemes[custom]                            # user deleted their own plan meanwhile
    [u] = engine.undo("power_plan")
    assert u.ok and win.active == BALANCED and "Balanced" in u.message


def test_failure_mid_tweak_rolls_back(tmp_path):
    win = FakeWindows(fail={"setactive"})
    reg, win, store, engine = make(tmp_path, win=win)
    [res] = engine.apply({"power_plan": "high"}, YES)
    assert not res.ok and "Couldn't switch" in res.message
    assert not store.has_backup("power_plan") or all(e.get("created_guid") is None for e in store.entries)
    assert all("High" not in n for n in win.schemes.values())         # the copied plan was removed again


def test_undo_all_restores_everything_newest_first(tmp_path):
    reg = MemoryRegistry({("HKCU", GB, "AutoGameModeEnabled"): RegValue(0, "REG_DWORD")})
    reg, win, store, engine = make(tmp_path, reg)
    engine.apply({"power_plan": "high", "game_mode": None}, YES)
    order = [r.tweak_id for r in engine.undo_all()]
    assert order == ["game_mode", "power_plan"]
    assert win.active == BALANCED and reg.read("HKCU", GB, "AutoGameModeEnabled").value == 0 and store.entries == []


def test_nothing_ticked_means_nothing_happens(tmp_path):
    reg, win, store, engine = make(tmp_path)
    assert engine.apply({}, YES) == [] and win.calls == [] and not (tmp_path / "backup.json").exists()


# ------------------------------------------------------------------ restore point

def test_restore_point_made_once_per_session(tmp_path):
    reg, win, store, engine = make(tmp_path)
    engine.apply({"game_mode": None}, YES)
    engine.apply({"power_plan": "high"}, YES)
    assert sum("Checkpoint-Computer" in c[-1] for c in win.calls if c[0].startswith("powershell")) == 1
    assert store.data["restore_points"][0]["created"] is True


@pytest.mark.parametrize("mode,text", [("daily_limit", "one restore point per 24 hours"), ("disabled", "turned off")])
def test_no_restore_point_asks_user_and_respects_no(tmp_path, mode, text):
    reg = MemoryRegistry({("HKCU", GB, "AutoGameModeEnabled"): RegValue(0, "REG_DWORD")})
    reg, win, store, engine = make(tmp_path, reg, FakeWindows(restore_point=mode))
    asked = []
    results = engine.apply({"game_mode": None}, lambda msg: asked.append(msg) or False)
    assert text in asked[0] and not results[0].ok
    assert reg.read("HKCU", GB, "AutoGameModeEnabled").value == 0          # untouched
    results = engine.apply({"game_mode": None}, YES)                        # user says "continue anyway"
    assert results[0].ok


def test_restore_point_messages():
    assert create_restore_point(FakeWindows()).created
    assert "24 hours" in create_restore_point(FakeWindows(restore_point="daily_limit")).message
