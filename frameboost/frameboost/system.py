"""Thin layer over the Windows registry and command line.

Everything that touches the system goes through `Registry` and `Runner`, so the logic on top
(backup, restore, tweaks, scan) can be tested without Windows using the in-memory versions.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, NamedTuple, Protocol

from . import APP_NAME

IS_WINDOWS = sys.platform == "win32"

REG_TYPES: dict[str, int] = {"REG_SZ": 1, "REG_EXPAND_SZ": 2, "REG_BINARY": 3, "REG_DWORD": 4,
                             "REG_MULTI_SZ": 7, "REG_QWORD": 11}
REG_TYPE_NAMES: dict[int, str] = {v: k for k, v in REG_TYPES.items()}
HIVES = ("HKCU", "HKLM")


class SystemError_(Exception):
    """A registry or command operation failed."""


class ProtectedSettingError(SystemError_):
    """Windows refused the change even though FrameBoost runs as administrator (the setting is locked by Windows)."""


def protected_message(where: str) -> str:
    return (f"Windows blocked this change. {where} is locked by Windows on this PC, so no app can change it, even as "
            "administrator. Nothing was changed.")


@dataclass(frozen=True)
class RegValue:
    value: Any
    type: str = "REG_DWORD"

    def to_json(self) -> dict:
        v = self.value.hex() if isinstance(self.value, (bytes, bytearray)) else self.value
        return {"value": v, "type": self.type}

    @classmethod
    def from_json(cls, d: dict) -> "RegValue":
        v = bytes.fromhex(d["value"]) if d["type"] == "REG_BINARY" else d["value"]
        return cls(v, d["type"])


def reg_path(hive: str, path: str, name: str) -> str:
    return f"{hive}\\{path}\\{name}"


class Registry(Protocol):
    def read(self, hive: str, path: str, name: str) -> RegValue | None: ...
    def write(self, hive: str, path: str, name: str, value: RegValue) -> None: ...
    def delete(self, hive: str, path: str, name: str) -> None: ...
    def key_exists(self, hive: str, path: str) -> bool: ...
    def delete_key_if_empty(self, hive: str, path: str) -> bool: ...
    def list_values(self, hive: str, path: str) -> dict[str, RegValue]: ...


class LockMemory:
    """Registry keys Windows refused to let FrameBoost change, remembered between runs (locked.json).

    Some settings are locked by Windows in a way that only shows when a change is actually tried, so after one refusal
    FrameBoost greys the tweak out instead of offering it again and again. The list is tied to the Windows build:
    after a Windows update, FrameBoost forgets it and checks again."""

    def __init__(self, path: Path, build: str | None) -> None:
        self.path, self.build = path, str(build or "")
        self.keys: set[tuple[str, str]] = set()
        try:
            d = json.loads(path.read_text(encoding="utf-8"))
            if str(d.get("windows_build", "")) == self.build:
                self.keys = {(h, p.lower()) for h, p in d.get("locked", [])}
        except Exception:
            pass

    def add(self, hive: str, path: str) -> None:
        self.keys.add((hive, path.lower()))
        try:
            self.path.write_text(json.dumps({"windows_build": self.build, "locked": sorted(self.keys)}, indent=1), encoding="utf-8")
        except Exception:
            pass


class WindowsRegistry:
    """The real registry (64-bit view)."""

    def __init__(self, remember: Path | None = None) -> None:
        import winreg  # only exists on Windows
        self._w = winreg
        self._hives = {"HKCU": winreg.HKEY_CURRENT_USER, "HKLM": winreg.HKEY_LOCAL_MACHINE}
        self._view = winreg.KEY_WOW64_64KEY
        self.denied: set[tuple[str, str]] = set()     # keys Windows refused to let us write
        self._memory: LockMemory | None = None
        if remember is not None:
            try:
                b = self.read("HKLM", r"SOFTWARE\Microsoft\Windows NT\CurrentVersion", "CurrentBuildNumber")
            except Exception:
                b = None
            self._memory = LockMemory(remember, b.value if b else None)
            self.denied |= self._memory.keys

    def _open(self, hive: str, path: str, access: int):
        return self._w.OpenKey(self._hives[hive], path, 0, access | self._view)

    def read(self, hive: str, path: str, name: str) -> RegValue | None:
        try:
            with self._open(hive, path, self._w.KEY_READ) as k:
                value, t = self._w.QueryValueEx(k, name)
        except FileNotFoundError:
            return None
        except OSError as exc:
            raise SystemError_(f"Can't read {reg_path(hive, path, name)}: {exc}") from exc
        return RegValue(value, REG_TYPE_NAMES.get(t, str(t)))

    def write(self, hive: str, path: str, name: str, value: RegValue) -> None:
        try:
            with self._w.CreateKeyEx(self._hives[hive], path, 0, self._w.KEY_SET_VALUE | self._view) as k:
                self._w.SetValueEx(k, name, 0, REG_TYPES[value.type], value.value)
        except PermissionError as exc:
            self.denied.add((hive, path.lower()))
            if self._memory is not None:
                self._memory.add(hive, path)
            raise ProtectedSettingError(protected_message(reg_path(hive, path, name))) from exc
        except OSError as exc:
            raise SystemError_(f"Can't write {reg_path(hive, path, name)}: {exc}") from exc

    def can_write(self, hive: str, path: str) -> bool:
        """False if Windows would refuse to let us change values in this key. Only opens keys; never changes anything."""
        if (hive, path.lower()) in self.denied:
            return False
        parts = path.split("\\")
        for depth in range(len(parts), 0, -1):          # the key itself, or the nearest parent that exists
            sub = "\\".join(parts[:depth])
            access = self._w.KEY_SET_VALUE if depth == len(parts) else self._w.KEY_CREATE_SUB_KEY
            try:
                with self._open(hive, sub, access):
                    return True
            except FileNotFoundError:
                continue
            except PermissionError:
                return False
            except OSError:
                return True                             # unknown: let the real write report it
        return True

    def delete(self, hive: str, path: str, name: str) -> None:
        try:
            with self._open(hive, path, self._w.KEY_SET_VALUE) as k:
                self._w.DeleteValue(k, name)
        except FileNotFoundError:
            return
        except OSError as exc:
            raise SystemError_(f"Can't delete {reg_path(hive, path, name)}: {exc}") from exc

    def key_exists(self, hive: str, path: str) -> bool:
        try:
            with self._open(hive, path, self._w.KEY_READ):
                return True
        except FileNotFoundError:
            return False

    def delete_key_if_empty(self, hive: str, path: str) -> bool:
        try:
            with self._open(hive, path, self._w.KEY_READ) as k:
                subkeys, values, _ = self._w.QueryInfoKey(k)
            if subkeys or values:
                return False
            self._w.DeleteKeyEx(self._hives[hive], path, self._view, 0)
            return True
        except FileNotFoundError:
            return False
        except OSError:
            return False


def _win_values(self: "WindowsRegistry", hive: str, path: str) -> dict[str, RegValue]:
    out: dict[str, RegValue] = {}
    try:
        with self._open(hive, path, self._w.KEY_READ) as k:
            i = 0
            while True:
                try:
                    name, value, t = self._w.EnumValue(k, i)
                except OSError:
                    break
                out[name] = RegValue(value, REG_TYPE_NAMES.get(t, str(t)))
                i += 1
    except FileNotFoundError:
        pass
    return out


WindowsRegistry.list_values = _win_values  # type: ignore[attr-defined]


class MemoryRegistry:
    """An in-memory registry for tests and the demo mode."""

    def __init__(self, values: dict[tuple[str, str, str], RegValue] | None = None, keys: set[tuple[str, str]] | None = None) -> None:
        self.values: dict[tuple[str, str, str], RegValue] = dict(values or {})
        self.keys: set[tuple[str, str]] = set(keys or set()) | {(h, p) for h, p, _ in self.values}
        self.fail_writes: set[tuple[str, str, str]] = set()      # make specific writes fail (tests)
        self.protected: set[tuple[str, str]] = set()             # keys Windows locks (tests): (hive, lower-case path)

    def can_write(self, hive: str, path: str) -> bool:
        return (hive, path.lower()) not in self.protected

    def read(self, hive: str, path: str, name: str) -> RegValue | None:
        return self._get(hive, path, name)          # Windows registry names are case-insensitive

    def _norm(self, hive: str, path: str, name: str = "") -> tuple[str, str, str]:
        return hive, path.lower(), name.lower()

    def _get(self, hive: str, path: str, name: str) -> RegValue | None:
        for (h, p, n), v in self.values.items():
            if (h, p.lower(), n.lower()) == self._norm(hive, path, name):
                return v
        return None

    def write(self, hive: str, path: str, name: str, value: RegValue) -> None:
        if (hive, path, name) in self.fail_writes:
            raise SystemError_(f"Access denied: {reg_path(hive, path, name)}")
        if (hive, path.lower()) in self.protected:
            raise ProtectedSettingError(protected_message(reg_path(hive, path, name)))
        for key in list(self.values):
            if self._norm(*key) == self._norm(hive, path, name):
                del self.values[key]
        self.values[(hive, path, name)] = value
        self.keys.add((hive, path))

    def delete(self, hive: str, path: str, name: str) -> None:
        for key in list(self.values):
            if self._norm(*key) == self._norm(hive, path, name):
                del self.values[key]

    def key_exists(self, hive: str, path: str) -> bool:
        return any((h, p.lower()) == (hive, path.lower()) for h, p in self.keys)

    def list_values(self, hive: str, path: str) -> dict[str, RegValue]:
        return {n: v for (h, p, n), v in self.values.items() if (h, p.lower()) == (hive, path.lower())}

    def delete_key_if_empty(self, hive: str, path: str) -> bool:
        if any((h, p.lower()) == (hive, path.lower()) for h, p, _ in self.values):
            return False
        before = len(self.keys)
        self.keys = {(h, p) for h, p in self.keys if (h, p.lower()) != (hive, path.lower())}
        return len(self.keys) < before


class CommandResult(NamedTuple):
    returncode: int
    stdout: str
    stderr: str = ""

    @property
    def ok(self) -> bool:
        return self.returncode == 0


class Runner(Protocol):
    def run(self, args: list[str], timeout: float = 60) -> CommandResult: ...


class SubprocessRunner:
    """Runs real commands without flashing console windows."""

    def run(self, args: list[str], timeout: float = 60) -> CommandResult:
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        try:
            # stdin=DEVNULL matters for the windowed .exe, which has no console for child processes to inherit
            p = subprocess.run(args, stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8",
                               errors="replace", timeout=timeout, creationflags=flags)
        except FileNotFoundError as exc:
            return CommandResult(127, "", f"{args[0]} not found: {exc}")
        except subprocess.TimeoutExpired:
            return CommandResult(124, "", f"{args[0]} timed out after {timeout:.0f}s")
        except OSError as exc:
            return CommandResult(1, "", f"{args[0]} couldn't run: {exc}")
        return CommandResult(p.returncode, p.stdout or "", p.stderr or "")


def powershell(runner: Runner, script: str, timeout: float = 90) -> CommandResult:
    """Run a Windows PowerShell 5.1 script with UTF-8 output."""
    prefix = "[Console]::OutputEncoding = [System.Text.Encoding]::UTF8; $ProgressPreference = 'SilentlyContinue'; "
    return runner.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                       "-Command", prefix + script], timeout=timeout)


def data_dir() -> Path:
    """Where FrameBoost keeps its backup, log and history: %ProgramData%\\FrameBoost on Windows."""
    override = os.getenv("FRAMEBOOST_DATA")
    if override:
        base = Path(override)
    elif IS_WINDOWS:
        base = Path(os.getenv("ProgramData", r"C:\ProgramData")) / APP_NAME
    else:
        base = Path.home() / ".frameboost"
    base.mkdir(parents=True, exist_ok=True)
    return base


def set_mouse_acceleration(threshold1: int, threshold2: int, speed: int) -> bool:
    """Apply mouse acceleration settings immediately (the registry alone needs a sign-out).
    Returns False where that isn't possible (not Windows, or no desktop session)."""
    if not IS_WINDOWS:
        return False
    import ctypes
    params = (ctypes.c_int * 3)(threshold1, threshold2, speed)
    SPI_SETMOUSE, SPIF_UPDATEINIFILE_SENDCHANGE = 0x0004, 0x0003
    return bool(ctypes.windll.user32.SystemParametersInfoW(SPI_SETMOUSE, 0, params, SPIF_UPDATEINIFILE_SENDCHANGE))


def windows_build(registry: "Registry") -> int | None:
    v = registry.read("HKLM", r"SOFTWARE\Microsoft\Windows NT\CurrentVersion", "CurrentBuildNumber")
    try:
        return int(v.value) if v else None
    except (TypeError, ValueError):
        return None


def _devmode() -> Any:
    import ctypes
    from ctypes import wintypes as w

    class DEVMODEW(ctypes.Structure):
        _fields_ = [("dmDeviceName", ctypes.c_wchar * 32), ("dmSpecVersion", w.WORD), ("dmDriverVersion", w.WORD),
                    ("dmSize", w.WORD), ("dmDriverExtra", w.WORD), ("dmFields", w.DWORD), ("dmPositionX", w.LONG),
                    ("dmPositionY", w.LONG), ("dmDisplayOrientation", w.DWORD), ("dmDisplayFixedOutput", w.DWORD),
                    ("dmColor", ctypes.c_short), ("dmDuplex", ctypes.c_short), ("dmYResolution", ctypes.c_short),
                    ("dmTTOption", ctypes.c_short), ("dmCollate", ctypes.c_short), ("dmFormName", ctypes.c_wchar * 32),
                    ("dmLogPixels", w.WORD), ("dmBitsPerPel", w.DWORD), ("dmPelsWidth", w.DWORD), ("dmPelsHeight", w.DWORD),
                    ("dmDisplayFlags", w.DWORD), ("dmDisplayFrequency", w.DWORD), ("dmICMMethod", w.DWORD),
                    ("dmICMIntent", w.DWORD), ("dmMediaType", w.DWORD), ("dmDitherType", w.DWORD), ("dmReserved1", w.DWORD),
                    ("dmReserved2", w.DWORD), ("dmPanningWidth", w.DWORD), ("dmPanningHeight", w.DWORD)]

    dm = DEVMODEW()
    dm.dmSize = ctypes.sizeof(DEVMODEW)
    return dm


def display_refresh_rates() -> tuple[int, int] | None:
    """(current Hz, highest Hz available at the current resolution) for the main display. Windows only."""
    if not IS_WINDOWS:
        return None
    import ctypes
    enum = ctypes.windll.user32.EnumDisplaySettingsW
    cur = _devmode()
    if not enum(None, -1, ctypes.byref(cur)):                       # ENUM_CURRENT_SETTINGS
        return None
    best, i = cur.dmDisplayFrequency, 0
    while True:
        dm = _devmode()
        if not enum(None, i, ctypes.byref(dm)):
            break
        if (dm.dmPelsWidth, dm.dmPelsHeight) == (cur.dmPelsWidth, cur.dmPelsHeight) and dm.dmBitsPerPel == cur.dmBitsPerPel:
            best = max(best, dm.dmDisplayFrequency)
        i += 1
    return int(cur.dmDisplayFrequency), int(best)


def set_display_refresh(hz: int, test_only: bool = False) -> bool:
    """Switch the main display to `hz` at its current resolution, the way Settings > Display does. Windows checks the mode
    first (CDS_TEST); only modes Windows lists for this screen are accepted. test_only=True checks without changing."""
    if not IS_WINDOWS:
        return False
    import ctypes
    user32 = ctypes.windll.user32
    dm = _devmode()
    if not user32.EnumDisplaySettingsW(None, -1, ctypes.byref(dm)):
        return False
    dm.dmDisplayFrequency = int(hz)
    dm.dmFields = 0x00400000                                        # DM_DISPLAYFREQUENCY: change only the refresh rate
    if user32.ChangeDisplaySettingsExW(None, ctypes.byref(dm), None, 0x00000002, None) != 0:   # CDS_TEST
        return False
    if test_only:
        return True
    return user32.ChangeDisplaySettingsExW(None, ctypes.byref(dm), None, 0x00000001, None) == 0  # CDS_UPDATEREGISTRY
