"""The tweaks, and the engine that applies and undoes them.

Rules every tweak follows:
  * it says plainly what it changes and how risky it is (safe / moderate);
  * nothing runs unless the user ticked it;
  * the original state is saved by BackupStore *before* anything changes, so Undo always works;
  * nothing here touches Windows Defender, Windows Update, CPU security mitigations, or anything
    anti-cheat software (Vanguard, EAC, BattlEye) watches: no drivers, services, kernel or
    memory settings, and no game files.
"""
from __future__ import annotations

import logging
import re
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Callable, Literal

from .backup import BackupStore, RestoreResult, create_restore_point
import os
from pathlib import Path

from .system import ProtectedSettingError, Registry, RegValue, Runner, reg_path, windows_build

Risk = Literal["safe", "moderate"]


@dataclass
class TweakStatus:
    applied: bool | None          # None = couldn't tell
    detail: str


@dataclass
class TweakContext:
    registry: Registry
    runner: Runner
    backup: BackupStore
    log: logging.Logger
    # Actions that touch the real system outside the registry/command layer. They're switched OFF (None)
    # unless the real app connects them, so tests and demo mode can never delete files or move the mouse
    # settings of the machine they run on.
    clean_targets: "Callable[[bool], list[tuple[str, Path, float]]] | None" = None   # folders cleaning may touch
    apply_mouse: "Callable[[int, int, int], bool] | None" = None                     # apply mouse settings live
    startup_folder_files: "Callable[[], list[tuple[str, str]]] | None" = None        # list the Startup folders
    refresh_rates: "Callable[[], tuple[int, int] | None] | None" = None              # read the display's refresh rates
    fortnite_ini: "Callable[[], Path | None] | None" = None                          # find Fortnite's settings file
    cleanup_categories: "Callable[[], list[Any]] | None" = None                     # Clean system: folders it may clean
    set_refresh: "Callable[[int], bool] | None" = None                               # switch the screen's refresh rate


class Tweak(ABC):
    id: str
    name: str
    what_it_does: str
    risk: Risk = "safe"
    note: str = ""                                   # e.g. "Takes effect after you sign out"
    options: dict[str, str] = {}                     # value -> label, for tweaks with a choice
    default_option: str | None = None
    reversible: bool = True                          # False only for deleting temp files
    category: str = "Performance"                    # tab on the Tweaks page
    brief: str = ""                                  # one line, always shown
    effect: str = ""                                 # honest label: what you'll actually notice

    def available(self, ctx: TweakContext) -> str | None:
        """None if this tweak can be used on this PC, otherwise the reason it can't."""
        return None

    def done_by_hand(self, ctx: TweakContext, locked: bool = False) -> str | None:
        """When Windows locks this tweak: what you've already done yourself instead (e.g. in Settings), if anything.
        `locked` says Windows has just refused the change, so there's no need to check for the lock again."""
        return None

    def other_windows(self, ctx: TweakContext) -> bool:
        """True if this tweak is made for the other Windows version (10 vs 11). Those are left out of the lists."""
        return False

    def after_undo(self, ctx: TweakContext) -> None:
        """Called after this tweak's settings were restored (e.g. to apply them live)."""

    @abstractmethod
    def status(self, ctx: TweakContext) -> TweakStatus: ...

    @abstractmethod
    def apply(self, ctx: TweakContext, option: str | None = None) -> str:
        """Make the change (after backing up). Returns a human-readable summary."""

    def register_restore(self, backup: BackupStore, ctx: TweakContext) -> None:
        """Tweaks that change non-registry state register how to undo it here."""


# ---------------------------------------------------------------------------------------------
# Registry-based tweaks
# ---------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class RegSetting:
    hive: str
    path: str
    name: str
    value: RegValue
    windows_default: Any = None        # what Windows behaves like when the value isn't set


class RegistryTweak(Tweak):
    settings: tuple[RegSetting, ...] = ()
    manual_hint: str = ""             # where to change it by hand if Windows locks the setting

    def blocked(self, ctx: TweakContext) -> str | None:
        """The reason, if Windows locks one of this tweak's settings so no app may change it (checked without changing anything)."""
        check = getattr(ctx.registry, "can_write", None)
        if check is None or self._already(ctx):
            return None
        for s in self.settings:
            try:
                ok = check(s.hive, s.path)
            except Exception:
                ok = True
            if not ok:
                return "Windows locks this setting on your PC, so apps can't change it" + (f". {self.manual_hint}" if self.manual_hint else "")
        return None

    def _already(self, ctx: TweakContext) -> bool:
        try:
            return all(self._effective(ctx, s) == s.value.value for s in self.settings)
        except Exception:
            return False

    def available(self, ctx: TweakContext) -> str | None:
        return self.blocked(ctx)

    def _effective(self, ctx: TweakContext, s: RegSetting) -> Any:
        cur = ctx.registry.read(s.hive, s.path, s.name)
        return cur.value if cur is not None else s.windows_default

    def status(self, ctx: TweakContext) -> TweakStatus:
        try:
            effective = [self._effective(ctx, s) for s in self.settings]
        except Exception as exc:
            return TweakStatus(None, f"Couldn't read the current setting: {exc}")
        applied = all(v == s.value.value for v, s in zip(effective, self.settings))
        return TweakStatus(applied, self.describe_state(applied))

    def describe_state(self, applied: bool) -> str:
        return "On" if applied else "Off"

    def apply(self, ctx: TweakContext, option: str | None = None) -> str:
        changed = []
        for s in self.settings:
            if self._effective(ctx, s) == s.value.value:
                continue                                     # already as wanted: change nothing
            ctx.backup.snapshot_registry(self.id, s.hive, s.path, s.name)
            before = ctx.registry.read(s.hive, s.path, s.name)
            ctx.registry.write(s.hive, s.path, s.name, s.value)
            ctx.log.info("APPLY   %s: %s  %s -> %r (%s)", self.id, reg_path(s.hive, s.path, s.name),
                         "(not set)" if before is None else repr(before.value), s.value.value, s.value.type)
            changed.append(s.name)
        return f"Changed {', '.join(changed)}." if changed else "Already set, nothing changed."


class GameModeTweak(RegistryTweak):
    id = "game_mode"
    category = "Gaming"
    brief = "Lets Windows put your game first and hold back updates while you play."
    effect = "Fewer stutters"
    name = "Turn on Game Mode"
    what_it_does = ("Turns on Windows Game Mode, which gives the game you're playing priority over background "
                    "work such as Windows Update installs and driver installs. It's on by default in Windows 10 "
                    "and 11; this switches it back on if it was turned off.")
    risk: Risk = "safe"
    settings = (
        RegSetting("HKCU", r"Software\Microsoft\GameBar", "AutoGameModeEnabled", RegValue(1, "REG_DWORD"), windows_default=1),
        RegSetting("HKCU", r"Software\Microsoft\GameBar", "AllowAutoGameMode", RegValue(1, "REG_DWORD"), windows_default=1),
    )


# ---------------------------------------------------------------------------------------------
# Power plan
# ---------------------------------------------------------------------------------------------

BALANCED = "381b4222-f694-41f0-9685-3c3a4ec6fa65"
HIGH_PERFORMANCE = "8c5e7fda-e8bf-4a96-9a85-a6e23a8c635c"
ULTIMATE_PERFORMANCE = "e9a42b02-d5df-448d-aa00-03f14749eb61"
POWER_SAVER = "a1841308-3541-4fab-bc81-f71556f20b4a"

_SCHEME = re.compile(r"([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})\s+\((.*?)\)\s*(\*)?\s*$", re.I | re.M)


@dataclass
class PowerScheme:
    guid: str
    name: str
    active: bool = False


def list_schemes(runner: Runner) -> list[PowerScheme]:
    """Parse `powercfg /list`. Works in any Windows language (it only relies on the GUID and brackets)."""
    res = runner.run(["powercfg", "/list"])
    if not res.ok:
        raise RuntimeError(f"powercfg /list failed: {res.stderr.strip() or res.stdout.strip()}")
    return [PowerScheme(g.lower(), n.strip(), bool(star)) for g, n, star in _SCHEME.findall(res.stdout)]


def active_scheme(runner: Runner) -> PowerScheme | None:
    res = runner.run(["powercfg", "/getactivescheme"])
    m = _SCHEME.search(res.stdout) if res.ok else None
    return PowerScheme(m.group(1).lower(), m.group(2).strip(), True) if m else None


def is_performance_plan(s: PowerScheme, created: str | None = None) -> bool:
    return s.guid in (HIGH_PERFORMANCE, ULTIMATE_PERFORMANCE) or s.guid == created or \
        bool(re.search(r"high performance|ultimate performance", s.name, re.I))


class PowerPlanTweak(Tweak):
    id = "power_plan"
    category = "Performance"
    brief = "Keeps the CPU at full speed instead of saving power between frames."
    effect = "Steadier FPS"
    name = "High performance power plan"
    what_it_does = ("Switches Windows to the High Performance (or Ultimate Performance) power plan, so the CPU "
                    "doesn't slow itself down to save power while you play. Your PC uses more electricity and "
                    "runs a little warmer; on a laptop the battery drains faster. Undo switches back to your old plan.")
    risk: Risk = "safe"
    options = {"high": "High Performance", "ultimate": "Ultimate Performance"}
    default_option = "high"

    def status(self, ctx: TweakContext) -> TweakStatus:
        try:
            cur = active_scheme(ctx.runner)
        except Exception as exc:
            return TweakStatus(None, f"Couldn't read the power plan: {exc}")
        if cur is None:
            return TweakStatus(None, "Couldn't read the power plan")
        created = next((e.get("created_guid") for e in ctx.backup.entries_for(self.id)), None)
        return TweakStatus(is_performance_plan(cur, created), f"Current plan: {cur.name}")

    def apply(self, ctx: TweakContext, option: str | None = None) -> str:
        option = option or self.default_option
        base = ULTIMATE_PERFORMANCE if option == "ultimate" else HIGH_PERFORMANCE
        label = self.options[option]
        cur = active_scheme(ctx.runner)
        if cur is None:
            raise RuntimeError("Couldn't read the current power plan, so nothing was changed.")
        entry = ctx.backup.record(self.id, "power_plan", {"previous_guid": cur.guid, "previous_name": cur.name,
                                                          "created_guid": None})
        schemes = list_schemes(ctx.runner)
        target = next((s for s in schemes if s.guid == base), None) or \
            next((s for s in schemes if re.search(label, s.name, re.I)), None)
        if target is None:
            # Hidden on this PC (common on laptops and for Ultimate): make a copy from the Windows template.
            res = ctx.runner.run(["powercfg", "/duplicatescheme", base])
            m = _SCHEME.search(res.stdout) if res.ok else None
            if not m:
                raise RuntimeError(f"Windows couldn't create the {label} plan: {(res.stderr or res.stdout).strip()}")
            target = PowerScheme(m.group(1).lower(), m.group(2).strip())
            ctx.backup.update(entry, created_guid=target.guid)        # so Undo deletes it again
            ctx.log.info("APPLY   %s: created power plan %s (%s)", self.id, target.name, target.guid)
        if cur.guid == target.guid:
            return f"Already using {target.name}, nothing changed."
        res = ctx.runner.run(["powercfg", "/setactive", target.guid])
        if not res.ok:
            raise RuntimeError(f"Couldn't switch power plan: {(res.stderr or res.stdout).strip()}")
        ctx.log.info("APPLY   %s: power plan %s -> %s", self.id, cur.name, target.name)
        return f"Switched power plan from {cur.name} to {target.name}."

    def register_restore(self, backup: BackupStore, ctx: TweakContext) -> None:
        def restore(e: dict[str, Any]) -> str:
            known = {s.guid for s in list_schemes(ctx.runner)}
            prev = e["previous_guid"] if e["previous_guid"] in known else BALANCED
            now = active_scheme(ctx.runner)
            if now is None or now.guid != prev:                  # only switch if we're not already there
                res = ctx.runner.run(["powercfg", "/setactive", prev])
                if not res.ok:
                    raise RuntimeError(f"Couldn't switch back to {e['previous_name']}: {(res.stderr or res.stdout).strip()}")
            msg = f"power plan back to {e['previous_name'] if prev == e['previous_guid'] else 'Balanced'}"
            created = e.get("created_guid")
            if created and created != prev and created in known:
                ctx.runner.run(["powercfg", "/delete", created])
                msg += " (and removed the plan FrameBoost created)"
            return msg
        backup.register_handler("power_plan", restore)


class GameDVRTweak(RegistryTweak):
    id = "game_dvr"
    category = "Gaming"
    brief = "Stops Game Bar secretly recording your gameplay in the background."
    effect = "More FPS"
    name = "Turn off Game Bar background capture"
    what_it_does = ("Stops Xbox Game Bar from recording gameplay in the background (Game DVR / \"Record what happened\"). "
                    "That recording costs GPU and disk time while you play; switching it off can recover a few FPS and "
                    "reduce stutter, mostly on mid- and low-end PCs. The Game Bar overlay (Win+G) still opens, but its "
                    "screen recording is off until you undo this.")
    risk: Risk = "safe"
    settings = (
        RegSetting("HKCU", r"System\GameConfigStore", "GameDVR_Enabled", RegValue(0, "REG_DWORD"), windows_default=1),
        RegSetting("HKCU", r"Software\Microsoft\Windows\CurrentVersion\GameDVR", "AppCaptureEnabled", RegValue(0, "REG_DWORD"), windows_default=1),
        RegSetting("HKCU", r"Software\Microsoft\Windows\CurrentVersion\GameDVR", "HistoricalCaptureEnabled", RegValue(0, "REG_DWORD"), windows_default=0),
    )

    def describe_state(self, applied: bool) -> str:
        return "Background capture off" if applied else "Background capture allowed"


class DxGlobalSettingTweak(Tweak):
    """One entry inside DirectXUserGlobalSettings ("Key=1;Other=0;"). Several tweaks share that one registry value,
    so each one backs up and restores only its own entry, keeping the others as they are."""
    HIVE, PATH, NAME = "HKCU", r"Software\Microsoft\DirectX\UserGpuPreferences", "DirectXUserGlobalSettings"
    KEY = ""
    MIN_BUILD = 0
    BUILD_TEXT = ""

    @staticmethod
    def parse(text: str) -> dict[str, str]:
        out: dict[str, str] = {}
        for part in (text or "").split(";"):
            if "=" in part:
                k, v = part.split("=", 1)
                out[k.strip()] = v.strip()
        return out

    def available(self, ctx: TweakContext) -> str | None:
        build = windows_build(ctx.registry)
        return None if build is None or build >= self.MIN_BUILD else self.BUILD_TEXT

    def status(self, ctx: TweakContext) -> TweakStatus:
        cur = ctx.registry.read(self.HIVE, self.PATH, self.NAME)
        on = self.parse(cur.value if cur else "").get(self.KEY) == "1"
        return TweakStatus(on, "On" if on else "Off")

    def apply(self, ctx: TweakContext, option: str | None = None) -> str:
        cur = ctx.registry.read(self.HIVE, self.PATH, self.NAME)
        values = self.parse(cur.value if cur else "")
        if values.get(self.KEY) == "1":
            return "Already on, nothing changed."
        ctx.backup.record(self.id, "dx_global", {"key": self.KEY, "original": values.get(self.KEY),
                                                  "value_existed": cur is not None, "key_existed": ctx.registry.key_exists(self.HIVE, self.PATH)})
        values[self.KEY] = "1"                                  # keep any other DirectX settings as they are
        new = "".join(f"{k}={v};" for k, v in values.items())
        ctx.registry.write(self.HIVE, self.PATH, self.NAME, RegValue(new, "REG_SZ"))
        ctx.log.info("APPLY   %s: %s  %r -> %r", self.id, reg_path(self.HIVE, self.PATH, self.NAME), cur.value if cur else None, new)
        return "Turned on. Restart any game that's already running."

    def register_restore(self, backup: BackupStore, ctx: TweakContext) -> None:
        register_dx_restore(backup, ctx)


def register_dx_restore(backup: BackupStore, ctx: TweakContext) -> None:
    H, P, N = DxGlobalSettingTweak.HIVE, DxGlobalSettingTweak.PATH, DxGlobalSettingTweak.NAME

    def restore(e: dict[str, Any]) -> str:
        cur = ctx.registry.read(H, P, N)
        values = DxGlobalSettingTweak.parse(cur.value if cur else "")
        if e.get("original") is None:
            values.pop(e["key"], None)
        else:
            values[e["key"]] = e["original"]
        if not values and not e.get("value_existed", True):
            ctx.registry.delete(H, P, N)
            if not e.get("key_existed", True):
                ctx.registry.delete_key_if_empty(H, P)
        else:
            ctx.registry.write(H, P, N, RegValue("".join(f"{k}={v};" for k, v in values.items()), "REG_SZ"))
        return f"{e['key']} put back in {reg_path(H, P, N)}"
    backup.register_handler("dx_global", restore)


class WindowedOptimizationsTweak(DxGlobalSettingTweak):
    id = "windowed_opt"
    category = "Gaming"
    brief = "Borderless games get the same fast, low-lag path as fullscreen."
    effect = "Lower input lag"
    name = "Optimizations for windowed games"
    what_it_does = ("Turns on Windows 11's \"Optimizations for windowed games\", which lets DirectX 10/11 games in borderless or "
                    "windowed mode use the same fast presentation path as full screen: lower input lag and often smoother frame "
                    "pacing. Games already in exclusive full screen aren't affected.")
    risk: Risk = "safe"
    KEY = "SwapEffectUpgradeEnable"
    MIN_BUILD = 22621
    BUILD_TEXT = "needs Windows 11 version 22H2 or newer"


class HardwareGPUSchedulingTweak(RegistryTweak):
    id = "hags"
    category = "Performance"
    brief = "Your graphics card schedules its own work (needed for DLSS Frame Generation)."
    effect = "Lower input lag"
    name = "Hardware-accelerated GPU scheduling"
    what_it_does = ("Lets the graphics card schedule its own work instead of Windows doing it. It can lower latency slightly and "
                    "is required for NVIDIA DLSS Frame Generation. Results vary by GPU, driver and game (a few see small drops), "
                    "so compare with the benchmark. Needs an NVIDIA GTX 10-series / AMD RX 5000 / Intel Arc or newer GPU; "
                    "on older ones Windows ignores it.")
    risk: Risk = "moderate"
    note = "Takes effect after a restart"
    settings = (RegSetting("HKLM", r"SYSTEM\CurrentControlSet\Control\GraphicsDrivers", "HwSchMode", RegValue(2, "REG_DWORD"),
                           windows_default=1),)

    def available(self, ctx: TweakContext) -> str | None:
        build = windows_build(ctx.registry)
        if build is not None and build < 19041:
            return "needs Windows 10 version 2004 or newer"
        return self.blocked(ctx)

    def describe_state(self, applied: bool) -> str:
        return "On" if applied else "Off"


class VisualEffectsTweak(RegistryTweak):
    id = "visual_effects"
    category = "Performance"
    brief = "Turns off Windows animations and shadows for a snappier desktop."
    effect = "Snappier Windows"
    name = "Visual effects: best performance"
    what_it_does = ("Turns off Windows animations, fades, shadows and transparency peeks, the same as \"Adjust for best performance\" "
                    "in System Properties, but keeps smooth text and picture thumbnails. Windows feels snappier and it frees a little "
                    "GPU time on older PCs, but don't expect more FPS inside full-screen games.")
    risk: Risk = "safe"
    note = "Sign out and back in to see all of it"
    settings = (
        RegSetting("HKCU", r"Software\Microsoft\Windows\CurrentVersion\Explorer\VisualEffects", "VisualFXSetting", RegValue(3, "REG_DWORD"), windows_default=0),
        RegSetting("HKCU", r"Control Panel\Desktop", "UserPreferencesMask", RegValue(bytes.fromhex("9012038010000000"), "REG_BINARY")),
        RegSetting("HKCU", r"Control Panel\Desktop\WindowMetrics", "MinAnimate", RegValue("0", "REG_SZ"), windows_default="1"),
        RegSetting("HKCU", r"Software\Microsoft\Windows\CurrentVersion\Explorer\Advanced", "TaskbarAnimations", RegValue(0, "REG_DWORD"), windows_default=1),
        RegSetting("HKCU", r"Software\Microsoft\Windows\CurrentVersion\Explorer\Advanced", "ListviewAlphaSelect", RegValue(0, "REG_DWORD"), windows_default=1),
        RegSetting("HKCU", r"Software\Microsoft\Windows\CurrentVersion\Explorer\Advanced", "ListviewShadow", RegValue(0, "REG_DWORD"), windows_default=1),
        RegSetting("HKCU", r"Software\Microsoft\Windows\DWM", "EnableAeroPeek", RegValue(0, "REG_DWORD"), windows_default=1),
    )

    def describe_state(self, applied: bool) -> str:
        return "Best performance" if applied else "Windows default effects"


class MouseAccelerationTweak(RegistryTweak):
    id = "mouse_accel"
    category = "Input"
    brief = "Same hand movement, same cursor movement: consistent aim."
    effect = "Consistent aim"
    name = "Turn off mouse acceleration"
    what_it_does = ("Turns off \"Enhance pointer precision\", so the cursor moves the same distance for the same hand movement "
                    "however fast you move. It doesn't add FPS, but it makes aim consistent. Most shooters use raw input "
                    "and ignore this anyway; it matters in menus, older games and on the desktop.")
    risk: Risk = "safe"
    note = "Takes effect immediately"
    settings = (
        RegSetting("HKCU", r"Control Panel\Mouse", "MouseSpeed", RegValue("0", "REG_SZ"), windows_default="1"),
        RegSetting("HKCU", r"Control Panel\Mouse", "MouseThreshold1", RegValue("0", "REG_SZ"), windows_default="6"),
        RegSetting("HKCU", r"Control Panel\Mouse", "MouseThreshold2", RegValue("0", "REG_SZ"), windows_default="10"),
    )

    def describe_state(self, applied: bool) -> str:
        return "Off (1:1 movement)" if applied else "On (Enhance pointer precision)"

    def _apply_live(self, ctx: TweakContext) -> bool:
        def num(name: str, default: int) -> int:
            v = ctx.registry.read("HKCU", r"Control Panel\Mouse", name)
            try:
                return int(v.value) if v else default
            except (TypeError, ValueError):
                return default
        if ctx.apply_mouse is None:
            return False
        return ctx.apply_mouse(num("MouseThreshold1", 6), num("MouseThreshold2", 10), num("MouseSpeed", 1))

    def apply(self, ctx: TweakContext, option: str | None = None) -> str:
        msg = super().apply(ctx, option)
        if "nothing changed" not in msg and not self._apply_live(ctx):
            msg += " It will take effect after you sign out."
        return msg

    def after_undo(self, ctx: TweakContext) -> None:
        self._apply_live(ctx)


def _env_dir(var: str, *parts: str) -> Path | None:
    base = os.environ.get(var)
    return Path(base, *parts) if base else None


def clean_targets(include_shaders: bool, allow_non_windows: bool = False) -> list[tuple[str, Path, float]]:
    """(label, folder, minimum file age in hours). Temp files younger than a day are left alone (installers in progress).
    Off Windows this returns nothing: there, "TEMP" can point at folders that aren't Windows temp folders at all."""
    from .system import IS_WINDOWS
    if not IS_WINDOWS and not allow_non_windows:
        return []
    targets = [("Your temp folder", _env_dir("TEMP"), 24.0), ("Windows temp folder", _env_dir("SystemRoot", "Temp"), 24.0)]
    if include_shaders:
        local = "LOCALAPPDATA"
        targets += [("DirectX shader cache", _env_dir(local, "D3DSCache"), 0.0),
                    ("NVIDIA shader cache", _env_dir(local, "NVIDIA", "DXCache"), 0.0),
                    ("NVIDIA OpenGL cache", _env_dir(local, "NVIDIA", "GLCache"), 0.0),
                    ("AMD shader cache", _env_dir(local, "AMD", "DxCache"), 0.0),
                    ("AMD DX12 shader cache", _env_dir(local, "AMD", "DxcCache"), 0.0),
                    ("AMD Vulkan shader cache", _env_dir(local, "AMD", "VkCache"), 0.0),
                    ("AMD OpenGL cache", _env_dir(local, "AMD", "GLCache"), 0.0),
                    ("Intel shader cache", _env_dir("USERPROFILE", "AppData", "LocalLow", "Intel", "ShaderCache"), 0.0)]
    seen: set[str] = set()
    out = []
    for label, path, age in targets:
        if path and path.is_dir() and str(path).lower() not in seen:
            seen.add(str(path).lower())
            out.append((label, path, age))
    return out


def _walk_files(root: Path, min_age_h: float):
    import time as _t
    cutoff = _t.time() - min_age_h * 3600
    for dirpath, dirnames, filenames in os.walk(root, topdown=True, followlinks=False):
        dirnames[:] = [d for d in dirnames if not os.path.islink(os.path.join(dirpath, d))]   # never follow links/junctions
        for f in filenames:
            p = os.path.join(dirpath, f)
            try:
                st = os.lstat(p)
            except OSError:
                continue
            if not os.path.islink(p) and st.st_mtime <= cutoff:
                yield p, st.st_size


class TempCleanTweak(Tweak):
    id = "temp_clean"
    category = "Cleanup"
    brief = "Deletes old temporary files and, optionally, shader caches."
    effect = "Disk space"
    name = "Clean temporary files"
    what_it_does = ("Deletes leftover temporary files (older than a day) from your temp folder and Windows' temp folder, and "
                    "optionally the graphics shader caches. Frees disk space. It does not raise FPS. Clearing shader caches only "
                    "helps if a cache is corrupted; games stutter for a while as they rebuild them. Close your games first. "
                    "Files in use are skipped.")
    risk: Risk = "safe"
    reversible = False
    options = {"temp": "Temp files only", "temp_shaders": "Temp files + shader caches"}
    default_option = "temp"

    @staticmethod
    def _targets(ctx: TweakContext, include_shaders: bool) -> list[tuple[str, Path, float]]:
        return ctx.clean_targets(include_shaders) if ctx.clean_targets else []

    def status(self, ctx: TweakContext) -> TweakStatus:
        total = 0
        for _label, path, age in self._targets(ctx, True):
            total += sum(size for _p, size in _walk_files(path, age))
        return TweakStatus(False, f"About {total / 1e6:,.0f} MB could be cleaned (temp + shader caches)")

    def apply(self, ctx: TweakContext, option: str | None = None) -> str:
        freed = removed = skipped = 0
        for label, path, age in self._targets(ctx, option == "temp_shaders"):
            f_bytes = f_count = f_skip = 0
            for p, size in list(_walk_files(path, age)):
                try:
                    os.remove(p)
                    f_bytes += size
                    f_count += 1
                except OSError:
                    f_skip += 1                         # in use or protected: leave it
            for dirpath, dirnames, _files in os.walk(path, topdown=False, followlinks=False):
                for d in dirnames:
                    full = os.path.join(dirpath, d)
                    if not os.path.islink(full):
                        try:
                            os.rmdir(full)              # only removes folders that are now empty
                        except OSError:
                            pass
            ctx.log.info("CLEAN   %s: %s — deleted %d files (%.1f MB), skipped %d in use", self.id, path, f_count, f_bytes / 1e6, f_skip)
            freed, removed, skipped = freed + f_bytes, removed + f_count, skipped + f_skip
        return f"Deleted {removed:,} files and freed {freed / 1e6:,.0f} MB" + (f"; skipped {skipped:,} in use." if skipped else ".")


# ---------------------------------------------------------------------------------------------
# Engine
# ---------------------------------------------------------------------------------------------

ALL_TWEAKS: list[Tweak] = [PowerPlanTweak(), GameModeTweak(), GameDVRTweak(), WindowedOptimizationsTweak(),
                           HardwareGPUSchedulingTweak(), VisualEffectsTweak(), MouseAccelerationTweak(), TempCleanTweak()]


@dataclass
class ApplyResult:
    tweak_id: str
    ok: bool
    message: str


@dataclass
class TweakEngine:
    ctx: TweakContext
    tweaks: list[Tweak] = field(default_factory=lambda: list(ALL_TWEAKS))
    extra: list[Tweak] = field(default_factory=list)       # startup entries, per-game GPU preferences
    restore_point_done: bool = False

    def __post_init__(self) -> None:
        for t in self.tweaks:
            t.register_restore(self.ctx.backup, self.ctx)
        from .fortnite import register_restore as fortnite_restore   # so Undo works after a restart
        fortnite_restore(self.ctx.backup, self.ctx)

    def get(self, tweak_id: str) -> Tweak:
        return next(t for t in self.tweaks + self.extra if t.id == tweak_id)

    def add(self, tweaks: list[Tweak]) -> None:
        """Add tweaks found at run time (startup entries, per-game GPU choices). Replaces ones with the same id."""
        ids = {t.id for t in tweaks}
        self.extra = [t for t in self.extra if t.id not in ids] + list(tweaks)
        for t in tweaks:
            t.register_restore(self.ctx.backup, self.ctx)

    def ensure_restore_point(self, confirm_without: Callable[[str], bool]) -> bool:
        """Make a restore point once per session. If Windows won't, ask the user whether to carry on
        with FrameBoost's own backup only. Returns False if the user said no."""
        if self.restore_point_done:
            return True
        rp = create_restore_point(self.ctx.runner)
        self.ctx.log.info("RESTORE POINT  %s", rp.message)
        self.ctx.backup.note_restore_point("FrameBoost: before tweaks", rp.created, rp.message)
        if not rp.created and not confirm_without(rp.message):
            self.ctx.log.info("CANCELLED  user chose not to continue without a restore point")
            return False
        self.restore_point_done = True
        return True

    def apply(self, selected: dict[str, str | None], confirm_without: Callable[[str], bool]) -> list[ApplyResult]:
        """Apply the ticked tweaks ({tweak_id: option}). Nothing happens for unticked tweaks."""
        if not selected:
            return []
        if not self.ensure_restore_point(confirm_without):
            return [ApplyResult(t, False, "Cancelled: no restore point.") for t in selected]
        results = []
        for tweak_id, option in selected.items():
            tweak = self.get(tweak_id)
            reason = tweak.available(self.ctx)
            if reason:
                hand = tweak.done_by_hand(self.ctx)
                if hand:
                    results.append(ApplyResult(tweak_id, True, f"Nothing to change. {hand}"))
                else:
                    results.append(ApplyResult(tweak_id, False, f"Not available on this PC: {reason}"))
                continue
            try:
                msg = tweak.apply(self.ctx, option)
                results.append(ApplyResult(tweak_id, True, msg))
            except Exception as exc:
                self.ctx.log.error("FAILED  %s: %s", tweak_id, exc)
                # Put back anything this tweak managed to change before it failed.
                undo = self.ctx.backup.restore(tweak_id)
                rolled = " Partial changes were undone." if undo and all(r.ok for r in undo) else ""
                if isinstance(exc, ProtectedSettingError):         # locked by Windows: say what to do instead
                    hand = tweak.done_by_hand(self.ctx, locked=True)
                    hint = getattr(tweak, "manual_hint", "")
                    if hand:                                        # ...unless you already did it yourself
                        self.ctx.log.info("LOCKED  %s: Windows locks it; already done in Settings", tweak_id)
                        results.append(ApplyResult(tweak_id, True, f"Windows locks the full switch on this PC, but that's fine. {hand}"))
                    else:
                        results.append(ApplyResult(tweak_id, False, f"{exc}" + (f" {hint}." if hint else "")))
                else:
                    results.append(ApplyResult(tweak_id, False, f"{exc}{rolled}"))
        return results

    def undo(self, tweak_id: str) -> list[RestoreResult]:
        results = self.ctx.backup.restore(tweak_id)
        self._after_undo([tweak_id])
        return results

    def undo_all(self) -> list[RestoreResult]:
        ids = self.ctx.backup.tweak_ids()
        results = self.ctx.backup.restore_all()
        self._after_undo(ids)
        return results

    def _after_undo(self, ids: list[str]) -> None:
        for t in self.tweaks + self.extra:
            if t.id in ids:
                try:
                    t.after_undo(self.ctx)
                except Exception as exc:
                    self.ctx.log.warning("after-undo step for %s failed: %s", t.id, exc)


# The other 50 tweaks live in more_tweaks.py (imported last: it builds on the classes above).
from .more_tweaks import MORE_TWEAKS  # noqa: E402

ALL_TWEAKS.extend(MORE_TWEAKS)
from .lowlag import RefreshRateTweak  # noqa: E402

ALL_TWEAKS.insert(5, RefreshRateTweak())
CATEGORIES = ["Performance", "Gaming", "Input", "Background", "Privacy", "Windows", "Cleanup"]
