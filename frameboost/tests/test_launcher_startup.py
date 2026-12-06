"""Tests for Startup apps, the Game launcher, per-game GPU choice and the new scan checks."""
from __future__ import annotations

import logging
import sys
from datetime import date
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from frameboost import launcher  # noqa: E402
from frameboost.backup import BackupStore  # noqa: E402
from frameboost.demo import FakeWindows  # noqa: E402
from frameboost.scan import ScanResult, find_warnings  # noqa: E402
from frameboost.startup import APPROVED, StartupAppTweak, is_enabled, list_entries, startup_tweaks  # noqa: E402
from frameboost.system import MemoryRegistry, RegValue  # noqa: E402
from frameboost.tweaks import TweakContext, TweakEngine  # noqa: E402

LOG = logging.getLogger("frameboost.test")
YES = lambda msg: True  # noqa: E731
RUN = r"Software\Microsoft\Windows\CurrentVersion\Run"


def ctx_with(tmp_path, values=None, win=None):
    reg = MemoryRegistry(values or {})
    win = win or FakeWindows()
    ctx = TweakContext(reg, win, BackupStore(tmp_path / "b.json", reg, LOG), LOG)
    return reg, win, TweakEngine(ctx)


# ------------------------------------------------------------------ startup apps

STARTUP = {("HKCU", RUN, "Discord"): RegValue(r'"C:\Discord\Update.exe" --processStart Discord.exe', "REG_SZ"),
           ("HKCU", RUN, "Spotify"): RegValue(r'"C:\Spotify\Spotify.exe" /minimized', "REG_SZ"),
           ("HKLM", r"SOFTWARE\Microsoft\Windows\CurrentVersion\Run", "SecurityHealth"): RegValue(r"%windir%\system32\SecurityHealthSystray.exe", "REG_EXPAND_SZ"),
           ("HKLM", r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Run", "Riot Vanguard"): RegValue(r'"C:\Program Files\Riot Vanguard\vgtray.exe"', "REG_SZ"),
           ("HKCU", APPROVED + r"\Run", "Spotify"): RegValue(bytes.fromhex("030000000000000000000000"), "REG_BINARY")}


def test_lists_entries_and_reads_task_manager_state(tmp_path):
    reg, win, eng = ctx_with(tmp_path, STARTUP)
    entries = {e.name: e for e in list_entries(eng.ctx)}
    assert set(entries) == {"Discord", "Spotify", "SecurityHealth", "Riot Vanguard"}
    assert is_enabled(eng.ctx, entries["Discord"]) and not is_enabled(eng.ctx, entries["Spotify"])
    assert entries["Riot Vanguard"].approved_key == "Run32"


def test_disabling_writes_the_task_manager_flag_and_undo_puts_it_back(tmp_path):
    reg, win, eng = ctx_with(tmp_path, STARTUP)
    before = dict(reg.values)
    eng.add(startup_tweaks(eng.ctx))
    [r] = eng.apply({"startup:HKCU:Run:Discord": None}, YES)
    assert r.ok
    flag = reg.read("HKCU", APPROVED + r"\Run", "Discord").value
    assert flag[0] == 3 and len(flag) == 12
    assert reg.read("HKCU", RUN, "Discord") is not None                     # the entry itself is untouched
    eng.undo("startup:HKCU:Run:Discord")
    assert reg.values == before


def test_security_and_anti_cheat_entries_are_locked(tmp_path):
    reg, win, eng = ctx_with(tmp_path, STARTUP)
    eng.add(startup_tweaks(eng.ctx))
    for tid, why in [("startup:HKLM:Run:SecurityHealth", "security"), ("startup:HKLM:Run32:Riot Vanguard", "Vanguard")]:
        assert why in eng.get(tid).available(eng.ctx)
        [r] = eng.apply({tid: None}, YES)
        assert not r.ok
    assert reg.read("HKLM", APPROVED + r"\Run", "SecurityHealth") is None


def test_startup_folder_only_listed_when_connected(tmp_path):
    reg, win, eng = ctx_with(tmp_path)
    assert list_entries(eng.ctx) == []
    eng.ctx.startup_folder_files = lambda: [("HKCU", "Steam.lnk")]
    [e] = list_entries(eng.ctx)
    assert (e.name, e.approved_key) == ("Steam.lnk", "StartupFolder")


# ------------------------------------------------------------------ launcher

def plan(win, game="cs2", close=("Discord", "chrome", "steam", "MsMpEng"), start=True):
    apps = {a.name: a for a in launcher.list_running(win)}
    return launcher.SessionPlan(rf"C:\Games\{game}.exe", [apps[n] for n in close if n in apps], start_game=start)


def run_session(tmp_path, win, p, **kw):
    state = launcher.LauncherState()
    statuses = []
    s = launcher.Session(p, win, state, tmp_path / "launcher.json", LOG, statuses.append, poll=0, sleep=lambda _: None, **kw)
    return s, s.run(), state, statuses


def test_full_session_closes_starts_prioritises_and_reopens(tmp_path):
    win = FakeWindows()
    s, result, state, statuses = run_session(tmp_path, win, plan(win))
    assert "cs2 closed" in result and "Reopened 2 apps" in result
    assert win.launched[0] == r"C:\Games\cs2.exe"                        # started as the user, via Explorer
    assert win.priority_set == ["cs2"]
    assert set(s.reopened) == {"Discord", "chrome"}                      # steam + Defender were never closed
    assert "steam" in win.processes and "MsMpEng" in win.processes
    assert state.pending_reopen == []
    assert any("running" in t for t in statuses)


def test_priority_refused_by_anti_cheat_is_fine(tmp_path):
    win = FakeWindows(deny_priority={"valorant"})
    s, result, state, statuses = run_session(tmp_path, win, plan(win, "VALORANT"))
    assert "stays at Normal" in " ".join(statuses) and "Reopened" in result


def test_game_that_never_starts_still_reopens_apps(tmp_path):
    win = FakeWindows(games=set())                                     # explorer "launches" but the game never shows up
    win._explorer = lambda path: (win.launched.append(path), __import__("frameboost.system", fromlist=["x"]).CommandResult(1, ""))[1]
    s, result, state, _ = run_session(tmp_path, win, plan(win), start_timeout=0)
    assert "didn't start" in result and set(s.reopened) == {"Discord", "chrome"}


def test_pending_reopen_is_saved_while_playing(tmp_path):
    win = FakeWindows()
    p = plan(win)
    state = launcher.LauncherState()
    seen = []
    def sleep(_):
        seen.append(launcher.LauncherState.load(tmp_path / "launcher.json").pending_reopen)
    launcher.Session(p, win, state, tmp_path / "launcher.json", LOG, lambda t: None, poll=0, sleep=sleep).run()
    assert any({a["name"] for a in snap} == {"Discord", "chrome"} for snap in seen)    # on disk during the game
    assert launcher.LauncherState.load(tmp_path / "launcher.json").pending_reopen == []


def test_reopen_pending_after_crash(tmp_path):
    win = FakeWindows()
    state = launcher.LauncherState(pending_reopen=[{"name": "Discord", "path": r"C:\Discord\Discord.exe"}])
    assert launcher.reopen_pending(win, state, tmp_path / "l.json") == ["Discord"]
    assert win.launched == [r"C:\Discord\Discord.exe"] and state.pending_reopen == []


@pytest.mark.parametrize("name", ["explorer", "MsMpEng", "vgc", "EasyAntiCheat_EOS", "steam", "FrameBoost", "RiotClientServices"])
def test_never_closes_protected(name):
    assert launcher.protected_reason(name)


def test_names_with_quotes_are_escaped_and_odd_names_refused():
    assert launcher._q("Assassin's Creed") == "Assassin''s Creed"
    for bad in ["x`whoami`", "a$b", "a\nb", ""]:
        with pytest.raises(ValueError):
            launcher._q(bad)


def test_gpu_preference_apply_and_undo_keeps_other_settings(tmp_path):
    game = r"C:\Games\cs2.exe"
    reg, win, eng = ctx_with(tmp_path, {("HKCU", launcher.GPU_PREFS, game): RegValue("AutoHDREnable=1;", "REG_SZ")})
    eng.add([launcher.GpuPreferenceTweak(game)])
    [r] = eng.apply({f"gpu_pref:{game.lower()}": None}, YES)
    assert r.ok and reg.read("HKCU", launcher.GPU_PREFS, game).value == "GpuPreference=2;AutoHDREnable=1;"
    eng.undo(f"gpu_pref:{game.lower()}")
    assert reg.read("HKCU", launcher.GPU_PREFS, game).value == "AutoHDREnable=1;"


# ------------------------------------------------------------------ new scan checks

def warn(raw):
    return " | ".join(w.message for w in find_warnings(ScanResult(raw=raw), date(2026, 12, 5)))


def test_refresh_rate_ram_and_hybrid_gpu_warnings():
    assert "supports 165 Hz but is set to 60 Hz" in warn({"display_hz": {"current": 60, "max": 165}})
    assert "Hz" not in warn({"display_hz": {"current": 144, "max": 144}})
    assert "DDR4 RAM is running at 2133 MHz" in warn({"ram": {"speed_mhz": 2133, "type": 26, "sticks": 2}})
    assert "RAM" not in warn({"ram": {"speed_mhz": 3600, "type": 26, "sticks": 2}})
    assert "single-channel" in warn({"ram": {"speed_mhz": 3200, "type": 26, "sticks": 1}})
    # some PCs report half the speed (the memory clock): DDR4-2666 shows as 1333, DDR4-3200 as 1600
    assert "DDR4 RAM is running at 2666 MHz" in warn({"ram": {"speed_mhz": 1333, "type": 26, "sticks": 2}})
    assert "RAM" not in warn({"ram": {"speed_mhz": 1600, "type": 26, "sticks": 2}})      # DDR4-3200
    assert "DDR5 RAM is running at 4800 MHz" in warn({"ram": {"speed_mhz": 2400, "type": 34, "sticks": 2}})
    assert "two graphics chips" in warn({"gpus": [{"name": "Intel(R) UHD Graphics 620"}, {"name": "NVIDIA GeForce RTX 4060 Laptop GPU"}]})
    assert "two graphics chips" not in warn({"gpus": [{"name": "NVIDIA GeForce RTX 3060"}, {"name": "Parsec Virtual Display Adapter"}]})
