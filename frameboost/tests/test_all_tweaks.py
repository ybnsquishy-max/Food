"""Every tweak: has a description and category, applies, and Undo puts the registry back exactly."""
from __future__ import annotations

import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from frameboost.backup import BackupStore  # noqa: E402
from frameboost.demo import FakeWindows, demo_registry  # noqa: E402
from frameboost.system import MemoryRegistry, RegValue  # noqa: E402
from frameboost.tweaks import ALL_TWEAKS, CATEGORIES, TweakContext, TweakEngine  # noqa: E402

LOG = logging.getLogger("frameboost.test")
YES = lambda msg: True  # noqa: E731


def engine(tmp_path, reg=None, win=None):
    reg = reg or demo_registry()
    win = win or FakeWindows()
    return reg, win, TweakEngine(TweakContext(reg, win, BackupStore(tmp_path / "b.json", reg, LOG), LOG))


def test_at_least_50_tweaks_each_described():
    assert len(ALL_TWEAKS) >= 50
    assert len({t.id for t in ALL_TWEAKS}) == len(ALL_TWEAKS)
    for t in ALL_TWEAKS:
        assert t.name and t.brief and t.what_it_does and t.effect, t.id
        assert t.category in CATEGORIES, t.id
        assert t.risk in ("safe", "moderate"), t.id
        assert len(t.brief) <= 110, f"{t.id}: brief should be one short line"


def test_nothing_forbidden_is_touched():
    banned = ("defender", "windowsupdate", "\\wuauserv", "featuresettingsoverride", "mitigation", "vanguard", "easyanticheat",
              "battleye", "\\services\\")
    for t in ALL_TWEAKS:
        for s in getattr(t, "settings", ()):
            where = f"{s.hive}\\{s.path}\\{s.name}".lower()
            assert not any(b in where for b in banned), (t.id, where)


def test_apply_all_then_undo_all_restores_registry_exactly(tmp_path):
    reg, win, eng = engine(tmp_path)
    before_values, before_keys = dict(reg.values), set(reg.keys)
    reversible = [t for t in eng.tweaks if t.reversible and not t.available(eng.ctx)]
    assert len(reversible) >= 45
    results = eng.apply({t.id: ("high" if t.id == "power_plan" else None) for t in reversible}, YES)
    assert all(r.ok for r in results), [(r.tweak_id, r.message) for r in results if not r.ok]
    for t in reversible:
        assert t.status(eng.ctx).applied, t.id
    assert not win.hibernate
    undo = eng.undo_all()
    assert all(r.ok for r in undo), [r.message for r in undo if not r.ok]
    assert reg.values == before_values
    assert reg.keys == before_keys          # keys FrameBoost created (policies) are removed again
    assert win.hibernate                    # powercfg /hibernate on ran again
    assert eng.ctx.backup.entries == []


def test_each_tweak_undoes_on_its_own(tmp_path):
    for t in ALL_TWEAKS:
        if not t.reversible:
            continue
        sub = tmp_path / t.id
        sub.mkdir()
        reg, win, eng = engine(sub)
        if eng.get(t.id).available(eng.ctx):
            continue
        before = dict(reg.values)
        [r] = eng.apply({t.id: "high" if t.id == "power_plan" else None}, YES)
        assert r.ok, (t.id, r.message)
        assert all(x.ok for x in eng.undo(t.id)), t.id
        assert reg.values == before, t.id


def test_two_directx_tweaks_share_one_value_and_undo_separately(tmp_path):
    key = ("HKCU", r"Software\Microsoft\DirectX\UserGpuPreferences", "DirectXUserGlobalSettings")
    reg = demo_registry()
    reg.write(*key, RegValue("AutoHDREnable=1;", "REG_SZ"))
    reg, _, eng = engine(tmp_path, reg)
    eng.apply({"windowed_opt": None, "vrr_windowed": None}, YES)
    assert reg.read(*key).value == "AutoHDREnable=1;SwapEffectUpgradeEnable=1;VRROptimizeEnable=1;"
    eng.undo("windowed_opt")
    assert reg.read(*key).value == "AutoHDREnable=1;VRROptimizeEnable=1;"
    eng.undo("vrr_windowed")
    assert reg.read(*key).value == "AutoHDREnable=1;"


def test_version_specific_tweaks(tmp_path):
    reg = demo_registry()
    reg.write("HKLM", r"SOFTWARE\Microsoft\Windows NT\CurrentVersion", "CurrentBuildNumber", RegValue("19045", "REG_SZ"))
    _, _, eng = engine(tmp_path, reg)
    assert eng.get("widgets_off").available(eng.ctx)            # Windows 11 only
    assert not eng.get("news_interests").available(eng.ctx)     # Windows 10 only
    assert not eng.get("background_apps").available(eng.ctx)


def test_hibernate_not_offered_when_unsupported(tmp_path):
    reg = MemoryRegistry({})
    _, _, eng = engine(tmp_path, reg)
    assert eng.get("hibernate_off").available(eng.ctx)


def test_setting_locked_by_windows_is_greyed_out_with_a_hint(tmp_path):
    """Windows 11 can lock HKLM\\...\\Dsh (Widgets) so even administrators get Access denied."""
    from frameboost.demo import FakeWindows, demo_registry
    from frameboost.backup import BackupStore
    from frameboost.logs import setup_logging
    reg = demo_registry()
    log = setup_logging(tmp_path / "l.log")
    eng = TweakEngine(TweakContext(reg, FakeWindows(), BackupStore(tmp_path / "b.json", reg, log), log))
    t = eng.get("widgets_off")
    assert t.available(eng.ctx) is None
    reg.protected.add(("HKLM", r"software\policies\microsoft\dsh"))
    reason = t.available(eng.ctx)
    assert reason and "locks this setting" in reason and "Settings > Personalization > Taskbar" in reason
    res = eng.apply({"widgets_off": None}, lambda msg: True)[0]
    assert not res.ok and res.message.startswith("Not available on this PC")


def test_locked_setting_found_only_at_apply_time_explains_itself(tmp_path):
    from frameboost.demo import FakeWindows, demo_registry
    from frameboost.backup import BackupStore
    from frameboost.logs import setup_logging
    from frameboost.system import ProtectedSettingError, protected_message

    reg = demo_registry()
    log = setup_logging(tmp_path / "l.log")
    eng = TweakEngine(TweakContext(reg, FakeWindows(), BackupStore(tmp_path / "b.json", reg, log), log))
    orig = reg.write

    def write(hive, path, name, value):
        if name == "AllowNewsAndInterests":
            raise ProtectedSettingError(protected_message(name))
        orig(hive, path, name, value)
    reg.write = write
    res = eng.apply({"widgets_off": None}, lambda msg: True)[0]
    assert not res.ok and "Windows blocked this change" in res.message and "Settings > Personalization" in res.message
    assert not eng.ctx.backup.has_backup("widgets_off")


def test_widgets_locked_but_button_hidden_in_settings_counts_as_done_by_hand(tmp_path):
    """Windows locks the Widgets policy, but the user turned the Widgets button off in Settings themselves."""
    from frameboost.demo import FakeWindows, demo_registry
    from frameboost.backup import BackupStore
    from frameboost.logs import setup_logging
    from frameboost.system import RegValue
    reg = demo_registry()
    log = setup_logging(tmp_path / "l.log")
    eng = TweakEngine(TweakContext(reg, FakeWindows(), BackupStore(tmp_path / "b.json", reg, log), log))
    t = eng.get("widgets_off")
    adv = r"Software\Microsoft\Windows\CurrentVersion\Explorer\Advanced"

    reg.write("HKCU", adv, "TaskbarDa", RegValue(0, "REG_DWORD"))
    assert t.done_by_hand(eng.ctx) is None                     # not locked: FrameBoost can do the real thing
    assert t.available(eng.ctx) is None

    reg.protected.add(("HKLM", r"software\policies\microsoft\dsh"))
    hand = t.done_by_hand(eng.ctx)
    assert hand and "Settings" in hand and "nothing more to do" in hand
    assert t.available(eng.ctx)                                 # still can't be ticked or applied
    res = eng.apply({"widgets_off": None}, lambda msg: True)[0]
    assert not res.ok
    assert reg.read("HKCU", adv, "TaskbarDa").value == 0       # FrameBoost only reads the user's own choice

    reg.write("HKCU", adv, "TaskbarDa", RegValue(1, "REG_DWORD"))
    assert t.done_by_hand(eng.ctx) is None                     # button still showing: keep the hint
    assert "Settings > Personalization > Taskbar" in t.available(eng.ctx)
    reg.delete("HKCU", adv, "TaskbarDa")
    assert t.done_by_hand(eng.ctx) is None
