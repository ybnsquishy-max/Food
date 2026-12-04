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
    args = ap.parse_args(argv)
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
