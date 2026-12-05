"""Game launcher: free up the PC while you play, then put everything back.

A session:
  1. closes the background apps you approved (each is asked to close; ones that don't respond in a few
     seconds, like tray apps, are ended),
  2. starts the game (or waits for you to start it from Steam/Epic/etc.),
  3. sets the game to High priority (never Realtime, which can freeze input and audio),
  4. waits for the game to close, then reopens the apps it closed.
If FrameBoost itself is closed mid-session, the list of closed apps is kept and offered next time.

Apps are reopened, and games started, through Explorer, so they run as you, not as administrator.
Protected processes (Windows itself, security software, anti-cheat, game launchers) are never closed.
"""
from __future__ import annotations

import json
import logging
import re
import threading
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path, PureWindowsPath
from typing import Any, Callable

from .system import RegValue, Runner, powershell, reg_path
from .tweaks import Risk, Tweak, TweakContext, TweakStatus

NEVER_CLOSE = {
    # Windows
    "explorer", "dwm", "csrss", "winlogon", "svchost", "lsass", "services", "smss", "wininit", "fontdrvhost", "sihost",
    "ctfmon", "taskhostw", "runtimebroker", "searchhost", "searchapp", "startmenuexperiencehost", "shellexperiencehost",
    "textinputhost", "conhost", "audiodg", "applicationframehost", "systemsettings", "lockapp", "widgets",
    # security
    "securityhealthsystray", "securityhealthservice", "msmpeng", "nissrv", "mbam", "mbamtray",
    # anti-cheat
    "vgtray", "vgc", "easyanticheat", "easyanticheat_eos", "beservice", "battleye", "faceit", "faceitclient",
    # this app
    "frameboost", "python", "pythonw",
}
LAUNCHERS = {"steam", "steamwebhelper", "epicgameslauncher", "epicwebhelper", "battle.net", "agent", "riotclientservices",
             "riotclientux", "riotclientcrashhandler", "upc", "ubisoftconnect", "eadesktop", "eabackgroundservice", "galaxyclient",
             "xboxapp", "gamingservices", "overwolf"}
_BAD_NAME = re.compile(r"[\x00-\x1f`$\"]")


def _q(name: str) -> str:
    """Quote a process name for a single-quoted PowerShell string (handles names like Assassin's Creed)."""
    if not name or len(name) > 120 or _BAD_NAME.search(name):
        raise ValueError(f"unusual process name {name!r}")
    return name.replace("'", "''")


def protected_reason(name: str) -> str | None:
    n = name.lower().removesuffix(".exe")
    if n in NEVER_CLOSE or n.startswith(("easyanticheat", "battleye", "beservice")):
        return "part of Windows, security or anti-cheat"
    if n in LAUNCHERS or n.startswith(("riotclient", "steam")):
        return "game launcher (games need it running)"
    return None


@dataclass
class RunningApp:
    name: str                  # process name without .exe
    path: str
    memory_mb: int
    count: int = 1

    @property
    def protected(self) -> str | None:
        return protected_reason(self.name)


# --------------------------------------------------------------------------- process helpers (PowerShell)

_LIST_PS = r"""#FB_PROCS
$sid = (Get-Process -Id $PID).SessionId
$items = @(Get-CimInstance Win32_Process -Filter "SessionId=$sid" | Where-Object { $_.ExecutablePath -and $_.ExecutablePath -notlike "$env:windir\*" } |
  ForEach-Object { [ordered]@{ name = [IO.Path]::GetFileNameWithoutExtension($_.Name); path = $_.ExecutablePath; mb = [math]::Round($_.WorkingSetSize / 1MB) } })
ConvertTo-Json -InputObject $items -Compress
"""


def list_running(runner: Runner, exclude: set[str] = frozenset()) -> list[RunningApp]:
    """Apps running in your session (not Windows' own), grouped by name, biggest first."""
    res = powershell(runner, _LIST_PS, timeout=60)
    try:
        items = json.loads(res.stdout.strip() or "[]")
    except ValueError:
        return []
    apps: dict[str, RunningApp] = {}
    for it in items if isinstance(items, list) else [items]:
        name = str(it.get("name") or "")
        if not name or name.lower() in exclude:
            continue
        a = apps.get(name.lower())
        if a:
            a.memory_mb += int(it.get("mb") or 0)
            a.count += 1
        else:
            apps[name.lower()] = RunningApp(name, str(it.get("path") or ""), int(it.get("mb") or 0))
    return sorted(apps.values(), key=lambda a: -a.memory_mb)


def close_app(runner: Runner, name: str) -> tuple[bool, str]:
    """Ask every process with this name to close; end the ones that don't within 4 seconds."""
    if protected_reason(name):
        return False, f"{name} is protected"
    try:
        qn = _q(name)
    except ValueError as exc:
        return False, str(exc)
    ps = f"""#FB_CLOSE {name}
$out = @()
foreach ($p in @(Get-Process -Name '{qn}' -ErrorAction SilentlyContinue)) {{
  $asked = $false
  try {{ $asked = $p.CloseMainWindow() }} catch {{}}
  if ($asked) {{ $null = $p.WaitForExit(4000) }}
  $p.Refresh(); $forced = $false
  if (-not $p.HasExited) {{ Stop-Process -Id $p.Id -Force -ErrorAction SilentlyContinue; $forced = $true }}
  $out += [ordered]@{{ pid = $p.Id; forced = $forced }}
}}
ConvertTo-Json -InputObject $out -Compress
"""
    res = powershell(runner, ps, timeout=60)
    try:
        done = json.loads(res.stdout.strip() or "[]")
    except ValueError:
        return False, (res.stderr or res.stdout).strip()[:200]
    if not done:
        return False, "wasn't running"
    forced = sum(1 for d in done if d.get("forced"))
    return True, f"closed{' (ended ' + str(forced) + ' that didn’t respond)' if forced else ''}"


def is_running(runner: Runner, name: str) -> bool:
    res = powershell(runner, f"#FB_RUNNING {name}\n@(Get-Process -Name '{_q(name)}' -ErrorAction SilentlyContinue).Count", timeout=30)
    try:
        return int(res.stdout.strip().splitlines()[-1]) > 0
    except (ValueError, IndexError):
        return False


def set_high_priority(runner: Runner, name: str) -> tuple[bool, str]:
    """High, never Realtime. Some anti-cheat blocks this; that's fine, the game just runs at Normal."""
    ps = f"""#FB_PRIORITY {name}
$r = @()
foreach ($p in @(Get-Process -Name '{_q(name)}' -ErrorAction SilentlyContinue)) {{
  try {{ $p.PriorityClass = 'High'; $r += 'ok' }} catch {{ $r += ('denied: ' + $_.Exception.Message) }}
}}
$r -join "`n"
"""
    out = powershell(runner, ps, timeout=30).stdout.strip()
    if out and all(line == "ok" for line in out.splitlines()):
        return True, "set to High priority"
    if "denied" in out:
        return False, "the game (or its anti-cheat) didn't allow a priority change, so it stays at Normal. That's fine."
    return False, "the game wasn't found"


def launch_as_user(runner: Runner, path: str) -> None:
    """Start a program through Explorer so it runs as you, not as administrator."""
    runner.run(["explorer.exe", path], timeout=15)


# --------------------------------------------------------------------------- per-game GPU choice

GPU_PREFS = r"Software\Microsoft\DirectX\UserGpuPreferences"


class GpuPreferenceTweak(Tweak):
    """Windows Settings → System → Display → Graphics → (game) → High performance."""
    risk: Risk = "safe"

    def __init__(self, game_path: str) -> None:
        self.game_path = game_path
        self.id = f"gpu_pref:{game_path.lower()}"
        self.name = f"Use the high-performance GPU for {PureWindowsPath(game_path).name}"
        self.what_it_does = ("On PCs with two graphics chips (most gaming laptops), makes this game always use the fast one "
                             "instead of the built-in chip. Same as Windows Settings → Display → Graphics → High performance.")

    def status(self, ctx: TweakContext) -> TweakStatus:
        v = ctx.registry.read("HKCU", GPU_PREFS, self.game_path)
        on = bool(v and "GpuPreference=2" in str(v.value))
        return TweakStatus(on, "High performance GPU" if on else "Let Windows decide")

    def apply(self, ctx: TweakContext, option: str | None = None) -> str:
        if self.status(ctx).applied:
            return "Already set, nothing changed."
        ctx.backup.snapshot_registry(self.id, "HKCU", GPU_PREFS, self.game_path)
        cur = ctx.registry.read("HKCU", GPU_PREFS, self.game_path)
        parts = [p for p in str(cur.value if cur else "").split(";") if p and not p.startswith("GpuPreference=")]
        value = "GpuPreference=2;" + "".join(p + ";" for p in parts)
        ctx.registry.write("HKCU", GPU_PREFS, self.game_path, RegValue(value, "REG_SZ"))
        ctx.log.info("APPLY   %s: %s = %r", self.id, reg_path("HKCU", GPU_PREFS, self.game_path), value)
        return "This game will use the high-performance GPU (restart it if it's running)."


# --------------------------------------------------------------------------- saved choices

@dataclass
class LauncherState:
    games: list[str] = field(default_factory=list)            # recent game .exe paths
    close_apps: list[str] = field(default_factory=list)       # app names the user approved closing
    pending_reopen: list[dict[str, str]] = field(default_factory=list)   # closed by a session that didn't finish

    @classmethod
    def load(cls, path: Path) -> "LauncherState":
        try:
            d = json.loads(path.read_text(encoding="utf-8"))
            return cls(list(d.get("games", [])), list(d.get("close_apps", [])), list(d.get("pending_reopen", [])))
        except (OSError, ValueError):
            return cls()

    def save(self, path: Path) -> None:
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(asdict(self), indent=2), encoding="utf-8")
        tmp.replace(path)


# --------------------------------------------------------------------------- session

@dataclass
class SessionPlan:
    game_path: str
    close: list[RunningApp]
    start_game: bool = True
    high_priority: bool = True


class Session:
    """Runs one play session in a background thread. `status(text)` is called as things happen."""

    def __init__(self, plan: SessionPlan, runner: Runner, state: LauncherState, state_path: Path,
                 log: logging.Logger, status: Callable[[str], None], poll: float = 3.0,
                 start_timeout: float = 180.0, sleep: Callable[[float], None] = time.sleep) -> None:
        self.plan, self.runner, self.state, self.state_path = plan, runner, state, state_path
        self.log, self.status, self.poll, self.start_timeout, self.sleep = log, status, poll, start_timeout, sleep
        self.stop = threading.Event()
        self.game_name = PureWindowsPath(plan.game_path).stem     # game paths are always Windows paths
        self.reopened: list[str] = []

    def run(self) -> str:
        closed = self._close_apps()
        try:
            if self.plan.start_game:
                self.status(f"Starting {self.game_name}…")
                launch_as_user(self.runner, self.plan.game_path)
            else:
                self.status(f"Waiting for you to start {self.game_name} (from Steam, Epic, the desktop…)")
            if not self._wait(lambda: is_running(self.runner, self.game_name), self.start_timeout if self.plan.start_game else None):
                return f"{self.game_name} didn't start. " + self._reopen(closed)
            note = ""
            if self.plan.high_priority:
                self.sleep(min(self.poll, 2.0))                    # let it finish starting
                ok, note = set_high_priority(self.runner, self.game_name)
                self.log.info("LAUNCH  %s priority: %s", self.game_name, note)
            self.status(f"{self.game_name} is running" + (f" ({note})" if note else "") + ". Close the game when you're done.")
            self._wait(lambda: not is_running(self.runner, self.game_name), None)
            return f"{self.game_name} closed. " + self._reopen(closed)
        except Exception as exc:
            self.log.error("LAUNCH  session failed: %s", exc)
            return f"Something went wrong ({exc}). " + self._reopen(closed)

    def _close_apps(self) -> list[dict[str, str]]:
        closed: list[dict[str, str]] = []
        for app in self.plan.close:
            if app.protected or app.name.lower() == self.game_name.lower():
                continue
            self.status(f"Closing {app.name}…")
            ok, msg = close_app(self.runner, app.name)
            self.log.info("LAUNCH  close %s: %s", app.name, msg)
            if ok:
                closed.append({"name": app.name, "path": app.path})
                self.state.pending_reopen = closed[:]                 # saved in case FrameBoost is closed mid-game
                self.state.save(self.state_path)
        return closed

    def _wait(self, condition: Callable[[], bool], timeout: float | None) -> bool:
        waited = 0.0
        while not self.stop.is_set():
            if condition():
                return True
            if timeout is not None and waited >= timeout:
                return False
            self.sleep(self.poll)
            waited += self.poll or 1.0          # count every check, even with no pause between them
        return False

    def _reopen(self, closed: list[dict[str, str]]) -> str:
        for app in closed:
            if app.get("path"):
                launch_as_user(self.runner, app["path"])
                self.reopened.append(app["name"])
                self.log.info("LAUNCH  reopened %s", app["name"])
        self.state.pending_reopen = []
        self.state.save(self.state_path)
        return f"Reopened {len(self.reopened)} app{'s' if len(self.reopened) != 1 else ''}." if closed else "Nothing to reopen."


def reopen_pending(runner: Runner, state: LauncherState, state_path: Path) -> list[str]:
    names = []
    for app in state.pending_reopen:
        if app.get("path"):
            launch_as_user(runner, app["path"])
            names.append(app["name"])
    state.pending_reopen = []
    state.save(state_path)
    return names


def summary(apps: list[RunningApp]) -> dict[str, Any]:
    return {"count": len(apps), "memory_mb": sum(a.memory_mb for a in apps)}
