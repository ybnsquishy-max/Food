"""Tests for writing Fortnite's GameUserSettings.ini, undoing it, and settings profiles."""
from __future__ import annotations

import json
import logging
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from frameboost import fortnite  # noqa: E402
from frameboost.backup import BackupStore  # noqa: E402
from frameboost.demo import FakeWindows  # noqa: E402
from frameboost.fortnite import FortniteSettingsTweak, read_values, set_existing, wanted_values  # noqa: E402
from frameboost.system import MemoryRegistry  # noqa: E402
from frameboost.tweaks import TweakContext, TweakEngine  # noqa: E402

LOG = logging.getLogger("frameboost.test")
YES = lambda msg: True  # noqa: E731


def setup(tmp_path, text=fortnite.SAMPLE_INI, newline="\r\n"):
    ini = tmp_path / "GameUserSettings.ini"
    ini.write_bytes(text.replace("\n", newline).encode("utf-8"))
    reg, win = MemoryRegistry({}), FakeWindows()
    engine = TweakEngine(TweakContext(reg, win, BackupStore(tmp_path / "backup.json", reg, LOG), LOG))
    return ini, win, engine


def test_changes_only_existing_settings_and_keeps_the_rest_byte_for_byte(tmp_path):
    ini, _, engine = setup(tmp_path)
    before = ini.read_bytes()
    t = FortniteSettingsTweak(ini, wanted_values("competitive", 141))
    engine.add([t])
    [r] = engine.apply({t.id: None}, YES)
    assert r.ok, r.message
    after = ini.read_bytes()
    v = read_values(after)
    assert v["FrameRateLimit"] == "141.000000" and v["sg.ShadowQuality"] == "0" and v["bUseVSync"] == "False"
    assert v["PreferredRHI"] == "dx11" and v["PreferredFeatureLevel"] == "es31"
    assert after.count(b"\r\n") == before.count(b"\r\n") and after.count(b"\n") == before.count(b"\n")  # CRLF kept
    # lines FrameBoost doesn't manage are untouched
    for line in (b"sg.ResolutionQuality=100.000000", b"ResolutionSizeX=1920", b"bShowGrass=True", b"FullscreenMode=1"):
        assert line in after
    assert len(after.splitlines()) == len(before.splitlines())


def test_undo_restores_the_original_file(tmp_path):
    ini, _, engine = setup(tmp_path)
    before = ini.read_bytes()
    t = FortniteSettingsTweak(ini, wanted_values("competitive", 141))
    engine.add([t])
    engine.apply({t.id: None}, YES)
    assert ini.read_bytes() != before
    assert all(r.ok for r in engine.undo(t.id))
    assert ini.read_bytes() == before


def test_undo_keeps_what_fortnite_saved_since(tmp_path):
    ini, _, engine = setup(tmp_path)
    t = FortniteSettingsTweak(ini, wanted_values("balanced", 144))
    engine.add([t])
    engine.apply({t.id: None}, YES)
    ini.write_bytes(ini.read_bytes().replace(b"ResolutionSizeX=1920", b"ResolutionSizeX=2560"))  # player changed it
    engine.undo_all()
    after = ini.read_bytes()
    assert b"ResolutionSizeX=2560" in after
    assert read_values(after)["FrameRateLimit"] == "0.000000" and read_values(after)["sg.ShadowQuality"] == "3"


def test_applying_twice_keeps_the_true_original(tmp_path):
    ini, _, engine = setup(tmp_path)
    before = ini.read_bytes()
    a = FortniteSettingsTweak(ini, wanted_values("balanced", 144))
    engine.add([a])
    engine.apply({a.id: None}, YES)
    b = FortniteSettingsTweak(ini, wanted_values("competitive", 237))   # different FPS and preset
    engine.add([b])
    engine.apply({b.id: None}, YES)
    assert read_values(ini.read_bytes())["FrameRateLimit"] == "237.000000"
    engine.undo(b.id)
    assert ini.read_bytes() == before


def test_undo_works_after_a_restart(tmp_path):
    ini, win, engine = setup(tmp_path)
    before = ini.read_bytes()
    t = FortniteSettingsTweak(ini, wanted_values("competitive", 141))
    engine.add([t])
    engine.apply({t.id: None}, YES)
    reg = MemoryRegistry({})       # a fresh app: the Fortnite tweak was never created this time
    fresh = TweakEngine(TweakContext(reg, win, BackupStore(tmp_path / "backup.json", reg, LOG), LOG))
    assert all(r.ok for r in fresh.undo_all())
    assert ini.read_bytes() == before


def test_refuses_while_fortnite_is_running(tmp_path):
    ini, win, engine = setup(tmp_path)
    win.processes[fortnite.GAME_PROCESS] = ("C:\\Fortnite\\FortniteClient-Win64-Shipping.exe", 4000)
    before = ini.read_bytes()
    t = FortniteSettingsTweak(ini, wanted_values("competitive", 141))
    engine.add([t])
    [r] = engine.apply({t.id: None}, YES)
    assert not r.ok and "running" in r.message
    assert ini.read_bytes() == before
    assert not engine.ctx.backup.entries_for(t.id)


def test_rendering_mode_only_changed_as_a_pair(tmp_path):
    text = fortnite.SAMPLE_INI.replace("PreferredFeatureLevel=sm6\n", "")
    ini, _, engine = setup(tmp_path, text)
    t = FortniteSettingsTweak(ini, wanted_values("competitive", 141))
    engine.add([t])
    [r] = engine.apply({t.id: None}, YES)
    assert r.ok
    assert read_values(ini.read_bytes())["PreferredRHI"] == "dx12"      # left alone


def test_missing_settings_are_not_added(tmp_path):
    ini, _, engine = setup(tmp_path, fortnite.SAMPLE_INI.replace("bMotionBlur=True\n", ""))
    t = FortniteSettingsTweak(ini, wanted_values("competitive", 141))
    engine.add([t])
    [r] = engine.apply({t.id: None}, YES)
    assert r.ok and "Motion blur" in r.message
    assert b"bMotionBlur" not in ini.read_bytes()


def test_nothing_to_change(tmp_path):
    ini, _, engine = setup(tmp_path)
    t = FortniteSettingsTweak(ini, wanted_values("competitive", 141))
    engine.add([t])
    engine.apply({t.id: None}, YES)
    assert t.status(engine.ctx).applied
    assert t.preview() == []
    [r] = engine.apply({t.id: None}, YES)
    assert r.ok and "Nothing changed" in r.message


def test_utf16_file_stays_utf16(tmp_path):
    ini = tmp_path / "GameUserSettings.ini"
    ini.write_bytes(fortnite.SAMPLE_INI.encode("utf-16"))
    new, changed, _ = set_existing(ini.read_bytes(), {"FrameRateLimit": "60.000000"})
    assert new.startswith(b"\xff\xfe") and "FrameRateLimit" in changed
    assert read_values(new)["FrameRateLimit"] == "60.000000"


def test_profile_round_trip_to_another_pc(tmp_path):
    ini, _, engine = setup(tmp_path)
    t = FortniteSettingsTweak(ini, wanted_values("competitive", 141))
    engine.add([t])
    engine.apply({t.id: None}, YES)
    profile = tmp_path / "fortnite-profile.json"
    assert fortnite.export_profile(ini, profile) > 10
    other = tmp_path / "other"
    other.mkdir()
    ini2, _, engine2 = setup(other)
    values = fortnite.load_profile(profile)
    t2 = FortniteSettingsTweak(ini2, values)
    engine2.add([t2])
    [r] = engine2.apply({t2.id: None}, YES)
    assert r.ok
    assert read_values(ini2.read_bytes()) == read_values(ini.read_bytes())


def test_bad_profiles_are_rejected(tmp_path):
    p = tmp_path / "p.json"
    p.write_text("not json")
    with pytest.raises(ValueError):
        fortnite.load_profile(p)
    p.write_text(json.dumps({"kind": "something-else", "values": {}}))
    with pytest.raises(ValueError):
        fortnite.load_profile(p)
    p.write_text(json.dumps({"kind": fortnite.PROFILE_KIND, "values": {"FrameRateLimit": "60\nEvil=1", "Unknown": "1",
                                                                       "bUseVSync": "False"}}))
    assert fortnite.load_profile(p) == {"bUseVSync": "False"}
