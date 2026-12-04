"""Administrator rights. The packaged .exe asks for them through its manifest (PyInstaller --uac-admin);
when run from source, FrameBoost relaunches itself through the normal Windows UAC prompt."""
from __future__ import annotations

import ctypes
import subprocess
import sys

from .system import IS_WINDOWS


def is_admin() -> bool:
    if not IS_WINDOWS:
        return False
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def relaunch_as_admin() -> bool:
    """Show the UAC prompt and start an elevated copy. Returns True if the copy was started."""
    if not IS_WINDOWS:
        return False
    if getattr(sys, "frozen", False):          # the packaged .exe
        exe, params = sys.executable, sys.argv[1:]
    else:
        exe, params = sys.executable, [sys.argv[0], *sys.argv[1:]]
    rc = ctypes.windll.shell32.ShellExecuteW(None, "runas", exe, subprocess.list2cmdline(params), None, 1)
    return rc > 32                              # ShellExecute returns > 32 on success
