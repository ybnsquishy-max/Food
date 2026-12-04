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
    args = ap.parse_args(argv)
    if args.self_test:
        return self_test(args.apply_undo, demo=args.demo or not IS_WINDOWS)
    demo = args.demo or not IS_WINDOWS

    if not demo and not is_admin():
        if relaunch_as_admin():
            return 0                       # the elevated copy takes over
        _fatal("FrameBoost needs administrator rights to make a restore point and change system settings.\n\n"
               "Start it again and choose Yes when Windows asks.")
        return 1

    if demo:
        from frameboost.demo import FakeWindows, demo_registry
        data = Path(tempfile.mkdtemp(prefix="frameboost-demo-"))
        registry, runner = demo_registry(), FakeWindows()
    else:
        from frameboost.system import WindowsRegistry
        data = data_dir()
        registry, runner = WindowsRegistry(), SubprocessRunner()

    log_path = data / "frameboost.log"
    log = setup_logging(log_path)
    log.info("START   %s %s%s", APP_NAME, __version__, " (demo)" if demo else "")
    engine, error = None, None
    try:
        backup = BackupStore(data / "backup.json", registry, log)
        engine = TweakEngine(TweakContext(registry, runner, backup, log))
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

    engine = TweakEngine(TweakContext(registry, runner, BackupStore(data / "backup.json", registry, log), log))
    before = {t.id: t.status(engine.ctx) for t in engine.tweaks}
    for tid, st in before.items():
        print(f"STATUS {tid}: applied={st.applied} ({st.detail})")
        if st.applied is None:
            problems.append(f"status {tid}: {st.detail}")

    if apply_undo:
        from frameboost.tweaks import active_scheme
        game_bar = r"Software\Microsoft\GameBar"
        orig_plan = active_scheme(runner)
        orig_reg = {n: registry.read("HKCU", game_bar, n) for n in ("AutoGameModeEnabled", "AllowAutoGameMode")}
        registry.write("HKCU", game_bar, "AutoGameModeEnabled", RegValue(0, "REG_DWORD"))   # start from "off" so there's something to change
        for opt in ("high", "ultimate"):
            results = engine.apply({"power_plan": opt, "game_mode": None}, lambda msg: (print("RESTORE POINT:", msg), True)[1])
            for r in results:
                print(f"APPLY {r.tweak_id} ({opt}): ok={r.ok} {r.message}")
                if not r.ok:
                    problems.append(f"apply {r.tweak_id} ({opt}): {r.message}")
            for t in engine.tweaks:
                st = t.status(engine.ctx)
                print(f"AFTER APPLY {t.id}: applied={st.applied} ({st.detail})")
                if not st.applied:
                    problems.append(f"{t.id} not applied after apply ({opt})")
            for r in engine.undo_all():
                print(f"UNDO {r.tweak_id}: ok={r.ok} {r.message}")
                if not r.ok:
                    problems.append(f"undo {r.tweak_id}: {r.message}")
            now = active_scheme(runner)
            if not now or now.guid != orig_plan.guid:
                problems.append(f"power plan not restored after {opt}: {now} vs {orig_plan}")
            if registry.read("HKCU", game_bar, "AutoGameModeEnabled").value != 0:
                problems.append("Game Mode value not restored")
            if engine.ctx.backup.entries:
                problems.append(f"backup not empty after undo: {engine.ctx.backup.entries}")
        for n, v in orig_reg.items():                 # leave the test machine as we found it
            registry.write("HKCU", game_bar, n, v) if v is not None else registry.delete("HKCU", game_bar, n)
        print("LOG:\n" + (data / "frameboost.log").read_text(encoding="utf-8"))

    print("SELF-TEST", "PASSED" if not problems else "FAILED")
    for p_ in problems:
        print("PROBLEM:", p_)
    return 0 if not problems else 1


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
