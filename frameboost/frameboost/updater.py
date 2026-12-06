"""Auto-update from FrameBoost's GitHub release.

How it works, all over HTTPS from one fixed address:
  1. Read version.json from the latest release: {"version", "build", "sha256", "notes"}.
  2. If its build number is newer than this copy's, ask the user (nothing downloads without a yes).
  3. Download FrameBoost.exe and check its SHA256 matches version.json; otherwise throw it away.
  4. Swap the files: the running .exe is renamed to FrameBoost.old.exe (Windows allows renaming a running
     program), the new one takes its name, and it's started. If any step fails, the old .exe is put back.
     The leftover .old.exe is deleted the next time FrameBoost starts.

The checksum guards against a broken or tampered download in transit; it comes from the same release,
so it isn't a code signature.
"""
from __future__ import annotations

import hashlib
import json
import os
import ssl
import subprocess
import sys
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from . import __version__

try:
    from ._build import BUILD
except ImportError:  # running from source
    BUILD = 0

RELEASE_BASE = "https://github.com/ybnsquishy-max/Food/releases/download/frameboost-latest"
VERSION_URL = f"{RELEASE_BASE}/version.json"
EXE_URL = f"{RELEASE_BASE}/FrameBoost.exe"
DOWNLOAD_PAGE = "https://github.com/ybnsquishy-max/Food/releases/tag/frameboost-latest"
USER_AGENT = f"FrameBoost/{__version__} (update check)"

Fetch = Callable[[str, float], bytes]


class UpdateError(Exception):
    pass


@dataclass
class UpdateInfo:
    version: str
    build: int
    sha256: str
    notes: str = ""

    @property
    def label(self) -> str:
        return f"{self.version} (build {self.build})"


def current_label() -> str:
    return f"{__version__} (build {BUILD})" if BUILD else f"{__version__} (from source)"


def tls_context() -> ssl.SSLContext:
    """Certificates are always checked. Trust Windows' own list (needed behind some company networks) plus the
    standard list bundled with FrameBoost (certifi): Windows only downloads some root certificates when a
    browser first needs them, so on many PCs its list alone can't verify GitHub's download server."""
    ctx = ssl.create_default_context()
    try:
        import certifi
        ctx.load_verify_locations(certifi.where())
    except Exception:          # certifi missing: Windows' list still works on most PCs
        pass
    return ctx


def _fetch(url: str, timeout: float = 10) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout, context=tls_context()) as r:   # follows GitHub's redirect
        return r.read()


def check(fetch: Fetch = _fetch, current_build: int | None = None) -> UpdateInfo | None:
    """Return the newer release, or None if this copy is up to date. Raises UpdateError if the check fails."""
    try:
        data = json.loads(fetch(VERSION_URL, 10).decode("utf-8"))
        info = UpdateInfo(str(data["version"]), int(data["build"]), str(data["sha256"]).lower(), str(data.get("notes", "")))
    except Exception as exc:
        raise UpdateError(f"Couldn't check for updates ({exc}).") from exc
    if len(info.sha256) != 64:
        raise UpdateError("The update information looks wrong (bad checksum).")
    return info if info.build > (BUILD if current_build is None else current_build) else None


def download(info: UpdateInfo, dest_dir: Path, fetch: Fetch = _fetch) -> Path:
    """Download the new .exe and verify its checksum. Returns the verified file."""
    dest_dir.mkdir(parents=True, exist_ok=True)
    try:
        blob = fetch(EXE_URL, 120)
    except Exception as exc:
        raise UpdateError(f"The download failed ({exc}).") from exc
    digest = hashlib.sha256(blob).hexdigest()
    if digest != info.sha256:
        raise UpdateError("The downloaded file doesn't match its published checksum, so it was thrown away. "
                          "Try again later.")
    path = dest_dir / "FrameBoost-new.exe"
    path.write_bytes(blob)
    return path


def swap_in(new_exe: Path, current_exe: Path) -> Path:
    """Put new_exe where current_exe is, keeping the old one as *.old.exe. Rolls back on failure.
    Returns the path of the old copy."""
    old = current_exe.with_name(current_exe.stem + ".old" + current_exe.suffix)
    if old.exists():
        old.unlink()
    os.replace(current_exe, old)                 # works even while it's running
    try:
        os.replace(new_exe, current_exe)
    except OSError:
        os.replace(old, current_exe)             # put the original back
        raise
    return old


def install_and_restart(new_exe: Path) -> None:
    """Swap the files and start the new version. Only for the packaged .exe."""
    if not getattr(sys, "frozen", False):
        raise UpdateError(f"You're running FrameBoost from source. Get the new version here: {DOWNLOAD_PAGE}")
    current = Path(sys.executable)
    swap_in(new_exe, current)
    # We're already elevated, so the new copy starts elevated without another UAC prompt.
    subprocess.Popen([str(current)], close_fds=True, env=restart_env(),
                     creationflags=getattr(subprocess, "DETACHED_PROCESS", 0))


def restart_env() -> dict[str, str]:
    """Environment for starting the new copy as a separate program. Without PYINSTALLER_RESET_ENVIRONMENT the new
    .exe inherits this one's PyInstaller settings and keeps using this copy's temporary _MEI folder, so when this
    copy closes Windows shows "Failed to remove temporary directory"."""
    return {**os.environ, "PYINSTALLER_RESET_ENVIRONMENT": "1"}


def cleanup_old_copy() -> None:
    """Delete the FrameBoost.old.exe left behind by the last update."""
    if getattr(sys, "frozen", False):
        exe = Path(sys.executable)
        old = exe.with_name(exe.stem + ".old" + exe.suffix)
        try:
            if old.exists():
                old.unlink()
        except OSError:
            pass


# --------------------------------------------------------------------------- settings

def load_settings(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save_settings(path: Path, settings: dict) -> None:
    try:
        path.write_text(json.dumps(settings, indent=2), encoding="utf-8")
    except OSError:
        pass
