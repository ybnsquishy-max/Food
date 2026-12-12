"""Start FrameBoost.

    python FrameBoost.py           normal use (asks for administrator rights)
    python FrameBoost.py --demo    try it on a pretend PC: nothing on this computer is changed

Packaged into a single FrameBoost.exe with PyInstaller: see build.ps1.
"""
from __future__ import annotations

import argparse
import sys
import tempfile
from pathlib import Path

from frameboost import APP_NAME, __version__
from frameboost.backup import BackupError, BackupStore
from frameboost.elevation import is_admin, relaunch_as_admin
from frameboost.logs import setup_logging
from frameboost.system import IS_WINDOWS, SubprocessRunner, data_dir
from frameboost.tweaks import TweakContext, TweakEngine


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog=APP_NAME)
    ap.add_argument("--demo", action="store_true", help="use a pretend PC; change nothing on this computer")
    ap.add_argument("--self-test", action="store_true", help="scan and read every tweak's state, print the results, exit")
    ap.add_argument("--apply-undo", action="store_true",
                    help="with --self-test: really apply every tweak, undo them all, and check everything is back "
                         "(for throwaway test machines)")
    ap.add_argument("--check-update-to", metavar="FILE", help=argparse.SUPPRESS)   # used by the build to test the .exe
    args = ap.parse_args(argv)
    if args.check_update_to:
        return _check_update_to(Path(args.check_update_to))
    if args.self_test:
        return self_test(args.apply_undo, demo=args.demo or not IS_WINDOWS)
    demo = args.demo or not IS_WINDOWS

    if not demo and not is_admin():
        if relaunch_as_admin():
            return 0                       # the elevated copy takes over
        _fatal("FrameBoost needs administrator rights to make a restore point and change system settings.\n\n"
               "Start it again and choose Yes when Windows asks.")
        return 1

    if not demo:
        from frameboost.updater import cleanup_old_copy
        cleanup_old_copy()                       # remove the previous .exe left by an update

    if demo:
        from frameboost.demo import FakeWindows, demo_clean_targets, demo_registry
        data = Path(tempfile.mkdtemp(prefix="frameboost-demo-"))
        registry, runner = demo_registry(), FakeWindows()
        cleaner = demo_clean_targets()           # demo mode never deletes real files
        mouse = None                             # ...or changes the real mouse settings
        from frameboost.demo import DemoDisplay
        display = DemoDisplay()
        folders, rates, set_refresh = (lambda: [("HKCU", "Steam.lnk")]), display.rates, display.set
        from frameboost.fortnite import SAMPLE_INI
        demo_ini = data / "demo-fortnite" / "GameUserSettings.ini"   # a pretend Fortnite settings file
        demo_ini.parent.mkdir()
        demo_ini.write_text(SAMPLE_INI, encoding="utf-8")
        fortnite_ini = lambda: demo_ini                                # noqa: E731
        from frameboost.cleaner import demo_categories
        cleanup = demo_categories()                                    # sandbox files only
    else:
        from frameboost.system import WindowsRegistry
        data = data_dir()
        registry, runner = WindowsRegistry(remember=data / "locked.json"), SubprocessRunner()
        from frameboost.system import set_mouse_acceleration
        from frameboost.tweaks import clean_targets
        cleaner, mouse = clean_targets, set_mouse_acceleration       # the real system, only here
        from frameboost.startup import real_startup_folder_files
        from frameboost.system import display_refresh_rates
        from frameboost.system import set_display_refresh as set_refresh
        folders, rates = real_startup_folder_files, display_refresh_rates
        from frameboost.fortnite import default_path as fortnite_ini
        from frameboost.cleaner import real_categories as cleanup

    log_path = data / "frameboost.log"
    log = setup_logging(log_path)
    log.info("START   %s %s%s", APP_NAME, __version__, " (demo)" if demo else "")
    engine, error = None, None
    try:
        backup = BackupStore(data / "backup.json", registry, log)
        engine = TweakEngine(TweakContext(registry, runner, backup, log, clean_targets=cleaner, apply_mouse=mouse,
                                          startup_folder_files=folders, refresh_rates=rates,
                                          fortnite_ini=fortnite_ini, cleanup_categories=cleanup,
                                          set_refresh=set_refresh))
    except BackupError as exc:
        log.error("BACKUP FILE PROBLEM  %s", exc)
        error = str(exc)

    from frameboost.gui import App
    App(engine, error, log_path, demo).mainloop()
    log.info("EXIT")
    return 0


def self_test(apply_undo: bool, demo: bool) -> int:
    """Check FrameBoost against the real system and print what it sees. Used by the Windows build."""
    import json
    from frameboost.scan import run_scan
    from frameboost.system import RegValue
    if demo:
        from frameboost.demo import FakeWindows, demo_registry
        registry, runner = demo_registry(), FakeWindows()
    else:
        from frameboost.system import WindowsRegistry
        registry, runner = WindowsRegistry(), SubprocessRunner()
    data = Path(tempfile.mkdtemp(prefix="frameboost-selftest-"))
    log = setup_logging(data / "frameboost.log")
    problems: list[str] = []

    scan = run_scan(runner, registry)
    print("SCAN raw:", json.dumps(scan.raw, indent=1)[:3000])
    print(f"SCAN power plan: {scan.power_plan} ({scan.power_plan_guid}) | game mode: {scan.game_mode_on} | storage: {scan.storage_type}")
    for w in scan.warnings:
        print(f"SCAN warning [{w.severity}]: {w.message}")
    problems += [f"scan: {e}" for e in scan.errors]
    if not scan.raw.get("cpu", {}).get("name"):
        problems.append("scan: no CPU name")
    if not scan.power_plan_guid:
        problems.append("scan: power plan not read")

    # The self-test connects the live mouse setting (it's undone again below) but never the file cleaner.
    live_mouse = None
    if not demo:
        from frameboost.system import set_mouse_acceleration as live_mouse
    engine = TweakEngine(TweakContext(registry, runner, BackupStore(data / "backup.json", registry, log), log, apply_mouse=live_mouse))
    before = {t.id: t.status(engine.ctx) for t in engine.tweaks}
    for tid, st in before.items():
        print(f"STATUS {tid}: applied={st.applied} ({st.detail})")
        if st.applied is None and not engine.get(tid).available(engine.ctx):
            problems.append(f"status {tid}: {st.detail}")
    for t in engine.tweaks:
        reason = t.available(engine.ctx)
        if reason:
            print(f"UNAVAILABLE {t.id}: {reason}")

    if apply_undo:
        # Really apply every reversible tweak, undo them all, and check the registry and power plan are exactly as before.
        from frameboost.tweaks import RegistryTweak, WindowedOptimizationsTweak, active_scheme
        watched = {(s.hive, s.path, s.name) for t in engine.tweaks if isinstance(t, RegistryTweak) for s in t.settings}
        watched.add((WindowedOptimizationsTweak.HIVE, WindowedOptimizationsTweak.PATH, WindowedOptimizationsTweak.NAME))
        game_bar = r"Software\Microsoft\GameBar"
        orig_game_mode = registry.read("HKCU", game_bar, "AutoGameModeEnabled")
        registry.write("HKCU", game_bar, "AutoGameModeEnabled", RegValue(0, "REG_DWORD"))   # start from "off" so there's something to change
        before_reg = {k: registry.read(*k) for k in watched}
        orig_plan = active_scheme(runner)
        reversible = [t for t in engine.tweaks if t.reversible]
        for opt in ("high", "ultimate"):
            selected = {t.id: (opt if t.id == "power_plan" else None) for t in reversible}
            for r in engine.apply(selected, lambda msg: (print("RESTORE POINT:", msg), True)[1]):
                print(f"APPLY {r.tweak_id} ({opt}): ok={r.ok} {r.message}")
                if not r.ok and "Not available" not in r.message and "Windows blocked this change" not in r.message:
                    problems.append(f"apply {r.tweak_id} ({opt}): {r.message}")
            for t in reversible:
                st = t.status(engine.ctx)
                print(f"AFTER APPLY {t.id}: applied={st.applied} ({st.detail})")
                if not st.applied and not t.available(engine.ctx):
                    problems.append(f"{t.id} not applied after apply ({opt})")
            for r in engine.undo_all():
                print(f"UNDO {r.tweak_id}: ok={r.ok} {r.message}")
                if not r.ok:
                    problems.append(f"undo {r.tweak_id}: {r.message}")
            now = active_scheme(runner)
            if not now or now.guid != orig_plan.guid:
                problems.append(f"power plan not restored after {opt}: {now} vs {orig_plan}")
            for k, v in before_reg.items():
                if registry.read(*k) != v:
                    where = "\\".join(k)
                    problems.append(f"{where} not restored: {registry.read(*k)} vs {v}")
            if engine.ctx.backup.entries:
                problems.append(f"backup not empty after undo: {engine.ctx.backup.entries}")
        # leave the test machine as we found it
        registry.write("HKCU", game_bar, "AutoGameModeEnabled", orig_game_mode) if orig_game_mode else registry.delete("HKCU", game_bar, "AutoGameModeEnabled")
        problems += _self_test_fortnite(engine, data)
        if not demo:
            problems += _self_test_startup_and_launcher(registry, runner, engine, data, log)
        print("LOG:\n" + (data / "frameboost.log").read_text(encoding="utf-8"))

    if not demo:
        from frameboost import cleaner
        try:       # sizes only: the self-test never deletes anything on the machine it runs on
            for cat in cleaner.real_categories():
                files, size = cleaner.measure(engine.ctx, cat)
                print(f"CLEAN {cat.id}: {files} files, {size / 1e6:.1f} MB in {[str(f.path) for f in cat.folders]}")
        except Exception as exc:
            problems.append(f"clean sizes: {exc}")
        from frameboost.pcprofile import build_profile
        prof = build_profile(scan)
        print("PROFILE", prof.cpu.family, "|", prof.gpu_label, "|", prof.headline)
        for a in prof.advice:
            print(f"PROFILE advice [{a.level}]: {a.title}")
    from frameboost import network
    try:       # reads and pings only; cloud test machines often block pings, so only a crash counts as a problem
        net = network.run_check(runner, count=5)
        print(f"NETWORK {net.connection}  router={net.router and net.router.samples}  internet={net.internet and net.internet.samples}")
        for f in net.findings:
            print(f"NETWORK finding [{f.severity}]: {f.message}")
    except Exception as exc:
        problems.append(f"network check: {exc}")
    if not demo:
        from frameboost import updater
        try:
            info = updater.check(current_build=0)
            print("UPDATE CHECK ok:", info.label if info else None)
        except Exception as exc:
            problems.append(f"update check: {exc}")
    print("SELF-TEST", "PASSED" if not problems else "FAILED")
    for p_ in problems:
        print("PROBLEM:", p_)
    return 0 if not problems else 1


def _self_test_fortnite(engine, data: Path) -> list[str]:
    """Apply settings to a sample Fortnite file (UTF-16, CRLF, like Windows), undo, check it's byte-for-byte back.
    The real Fortnite file, if this PC has one, is only read."""
    from frameboost import fortnite
    problems: list[str] = []
    real = fortnite.default_path()
    print("FORTNITE real settings file:", real, fortnite.read_values(real.read_bytes()) if real else "")
    ini = data / "GameUserSettings.ini"
    ini.write_bytes(fortnite.SAMPLE_INI.replace("\n", "\r\n").encode("utf-16"))
    original = ini.read_bytes()
    t = fortnite.FortniteSettingsTweak(ini, fortnite.wanted_values("competitive", 141))
    engine.add([t])
    for r in engine.apply({t.id: None}, lambda msg: True):
        print(f"FORTNITE apply: ok={r.ok} {r.message}")
        if not r.ok:
            problems.append(f"fortnite apply: {r.message}")
    if fortnite.read_values(ini.read_bytes()).get("FrameRateLimit") != "141.000000":
        problems.append("fortnite: frame rate limit not written")
    for r in engine.undo(t.id):
        print(f"FORTNITE undo: ok={r.ok} {r.message}")
    if ini.read_bytes() != original:
        problems.append("fortnite: file not restored byte-for-byte")
    return problems


def _self_test_startup_and_launcher(registry, runner, engine, data: Path, log) -> list[str]:
    """Real-Windows checks for startup apps, the launcher's process handling and the display reading."""
    import subprocess
    import time
    from frameboost import launcher
    from frameboost.startup import APPROVED, is_enabled, list_entries, startup_tweaks
    from frameboost.system import RegValue, display_refresh_rates
    problems: list[str] = []
    rates = display_refresh_rates()
    print("DISPLAY refresh (current, max):", rates)
    if rates:                                     # asks Windows whether the mode is valid; never switches it
        from frameboost.system import set_display_refresh
        print("DISPLAY can switch to", rates[1], "Hz:", set_display_refresh(rates[1], test_only=True))

    # startup apps: a dummy entry, switched off and back on
    run_key = r"Software\Microsoft\Windows\CurrentVersion\Run"
    registry.write("HKCU", run_key, "FrameBoostSelfTest", RegValue(r"C:\Windows\notepad.exe", "REG_SZ"))
    try:
        engine.add(startup_tweaks(engine.ctx))
        entry = next((e for e in list_entries(engine.ctx) if e.name == "FrameBoostSelfTest"), None)
        tid = "startup:HKCU:Run:FrameBoostSelfTest"
        if not entry:
            problems.append("startup: dummy entry not listed")
        else:
            [r] = engine.apply({tid: None}, lambda m: True)
            print("STARTUP disable:", r.ok, r.message)
            if is_enabled(engine.ctx, entry):
                problems.append("startup: still enabled after disabling")
            engine.undo(tid)
            if registry.read("HKCU", APPROVED + r"\Run", "FrameBoostSelfTest") is not None:
                problems.append("startup: approved flag not removed by undo")
            print("STARTUP undo ok:", is_enabled(engine.ctx, entry))
    finally:
        registry.delete("HKCU", run_key, "FrameBoostSelfTest")

    # launcher: a stand-in "background app" outside the Windows folder (the launcher deliberately ignores
    # everything under C:\Windows, so Notepad can't be used), and a short ping as "the game"
    apps = launcher.list_running(runner)
    print("RUNNING apps:", [(a.name, a.memory_mb) for a in apps[:8]])
    import shutil
    stand_in = data / "FbBackgroundApp.exe"
    shutil.copy(r"C:\Windows\System32\PING.EXE", stand_in)
    note = subprocess.Popen([str(stand_in), "-n", "120", "127.0.0.1"], stdout=subprocess.DEVNULL)
    time.sleep(2)
    game = subprocess.Popen(["ping", "-n", "8", "127.0.0.1"], stdout=subprocess.DEVNULL)
    try:
        bg = next((a for a in launcher.list_running(runner) if a.name.lower() == "fbbackgroundapp"), None)
        plan = launcher.SessionPlan(r"C:\Windows\System32\PING.EXE", [bg] if bg else [], start_game=False)
        statuses: list[str] = []
        session = launcher.Session(plan, runner, launcher.LauncherState(), data / "launcher.json", log, statuses.append,
                                   poll=1.0, start_timeout=20)
        result = session.run()
        print("LAUNCH statuses:", statuses)
        print("LAUNCH result:", result)
        if not bg:
            problems.append("launcher: stand-in background app not listed")
        if note.poll() is None:
            problems.append("launcher: stand-in background app wasn't closed")
        if "Reopened 1 app" not in result:
            problems.append(f"launcher: stand-in app not reopened ({result})")
        if not any("High priority" in t for t in statuses):
            print("LAUNCH note: priority not confirmed:", statuses)
        if "closed" not in result:
            problems.append(f"launcher: unexpected result {result!r}")
    finally:
        for p in (note, game):
            if p.poll() is None:
                p.kill()
        subprocess.run(["taskkill", "/IM", "FbBackgroundApp.exe", "/F"], capture_output=True)   # the reopened copy
    return problems


def _check_update_to(path: Path) -> int:
    """Run the real update check and write the outcome to a file (the windowed .exe has no console)."""
    from frameboost import updater
    try:
        info = updater.check(current_build=0)
        path.write_text(f"OK: latest is {info.label if info else 'unknown'}", encoding="utf-8")
        return 0
    except Exception as exc:
        path.write_text(f"FAILED: {exc}", encoding="utf-8")
        return 1


def _fatal(message: str) -> None:
    try:
        import tkinter.messagebox as mb
        import tkinter as tk
        root = tk.Tk()
        root.withdraw()
        mb.showerror(APP_NAME, message)
        root.destroy()
    except Exception:
        print(message, file=sys.stderr)


if __name__ == "__main__":
    sys.exit(main())
