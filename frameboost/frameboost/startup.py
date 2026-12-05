"""Startup apps: see what starts with Windows and switch entries off the way Task Manager does.

Nothing is deleted. Windows keeps an "approved" flag for every startup entry under
...\\Explorer\\StartupApproved\\{Run, Run32, StartupFolder}: first byte 02 = enabled, 03 = disabled.
FrameBoost writes that flag (backing up the old one first), so each entry can be switched back on
with Undo, or from Task Manager's Startup tab, which shows the same flag.
"""
from __future__ import annotations

import re
import struct
import time
from dataclasses import dataclass
from typing import Callable

from .system import RegValue, reg_path
from .tweaks import Risk, Tweak, TweakContext, TweakStatus

APPROVED = r"Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved"
RUN_KEYS = [
    ("HKCU", r"Software\Microsoft\Windows\CurrentVersion\Run", "Run"),
    ("HKLM", r"SOFTWARE\Microsoft\Windows\CurrentVersion\Run", "Run"),
    ("HKLM", r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Run", "Run32"),
]

# Shown but never switched off: security software, and anti-cheat that has to start with Windows.
PROTECTED = [
    (re.compile(r"securityhealth|windows ?defender|msmpeng|antivirus|malwarebytes|norton|mcafee|avast|avg|kaspersky|bitdefender|eset", re.I),
     "security software"),
    (re.compile(r"vanguard|\bvgc\b|vgtray", re.I), "Riot Vanguard (Valorant/League won't start without it)"),
    (re.compile(r"easyanticheat|battleye|faceit|esea|ricochet", re.I), "anti-cheat software"),
]


@dataclass
class StartupEntry:
    name: str
    command: str
    hive: str
    approved_key: str           # Run, Run32 or StartupFolder
    where: str                  # human-readable location

    @property
    def protected(self) -> str | None:
        text = f"{self.name} {self.command}"
        return next((why for rx, why in PROTECTED if rx.search(text)), None)

    @property
    def approved_path(self) -> str:
        return APPROVED + "\\" + self.approved_key


def list_entries(ctx: TweakContext) -> list[StartupEntry]:
    out: list[StartupEntry] = []
    for hive, path, key in RUN_KEYS:
        who = "you" if hive == "HKCU" else "all users"
        for name, value in ctx.registry.list_values(hive, path).items():
            if name:
                out.append(StartupEntry(name, str(value.value), hive, key, f"Registry ({who})"))
    for hive, filename in (ctx.startup_folder_files() if ctx.startup_folder_files else []):
        out.append(StartupEntry(filename, filename, hive, "StartupFolder", "Startup folder"))
    return sorted(out, key=lambda e: e.name.lower())


def is_enabled(ctx: TweakContext, e: StartupEntry) -> bool:
    v = ctx.registry.read(e.hive, e.approved_path, e.name)
    if v is None or not isinstance(v.value, (bytes, bytearray)) or not v.value:
        return True
    return v.value[0] % 2 == 0          # 02/06 = enabled, 03/07 = disabled


def _disabled_flag() -> bytes:
    filetime = int((time.time() + 11644473600) * 10_000_000)   # what Task Manager stores: when it was disabled
    return b"\x03\x00\x00\x00" + struct.pack("<Q", filetime)


class StartupAppTweak(Tweak):
    risk: Risk = "safe"

    def __init__(self, entry: StartupEntry) -> None:
        self.entry = entry
        self.id = f"startup:{entry.hive}:{entry.approved_key}:{entry.name}"
        self.name = f"Don't start “{entry.name}” with Windows"
        self.what_it_does = (f"Stops {entry.name} from starting automatically. You can still open it yourself whenever you want. "
                             f"Command: {entry.command[:160]}")

    def available(self, ctx: TweakContext) -> str | None:
        why = self.entry.protected
        return f"kept on: {why}" if why else None

    def status(self, ctx: TweakContext) -> TweakStatus:
        on = is_enabled(ctx, self.entry)
        return TweakStatus(not on, "Starts with Windows" if on else "Doesn't start with Windows")

    def apply(self, ctx: TweakContext, option: str | None = None) -> str:
        e = self.entry
        if not is_enabled(ctx, e):
            return "Already off, nothing changed."
        ctx.backup.snapshot_registry(self.id, e.hive, e.approved_path, e.name)
        ctx.registry.write(e.hive, e.approved_path, e.name, RegValue(_disabled_flag(), "REG_BINARY"))
        ctx.log.info("APPLY   %s: %s -> disabled", self.id, reg_path(e.hive, e.approved_path, e.name))
        return f"{e.name} won't start with Windows any more (takes effect next sign-in)."


def startup_tweaks(ctx: TweakContext) -> list[StartupAppTweak]:
    return [StartupAppTweak(e) for e in list_entries(ctx)]


def real_startup_folder_files() -> list[tuple[str, str]]:
    """Shortcut files in the two Windows Startup folders (only connected in the real app)."""
    import os
    from pathlib import Path
    out = []
    for hive, base in (("HKCU", os.environ.get("APPDATA")), ("HKLM", os.environ.get("ProgramData"))):
        if not base:
            continue
        folder = Path(base) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup"
        if folder.is_dir():
            out += [(hive, f.name) for f in folder.iterdir() if f.is_file() and f.name.lower() != "desktop.ini"]
    return out


StartupFolderLister = Callable[[], list[tuple[str, str]]]
