"""A pretend Windows PC: used by the tests and by `FrameBoost.py --demo` (to try the UI safely,
or on a non-Windows machine). Nothing here touches the real system."""
from __future__ import annotations

import json
import os
import tempfile
import time
from pathlib import Path
from dataclasses import dataclass, field
from typing import Callable

from .system import CommandResult, MemoryRegistry, RegValue
from .tweaks import BALANCED, HIGH_PERFORMANCE, POWER_SAVER, ULTIMATE_PERFORMANCE

DEMO_SCAN = {    # a PC like the owner's: Ryzen 5 2600, RTX 2070, 16 GB DDR4
    "os": {"caption": "Microsoft Windows 11 Home", "version": "10.0.26100", "build": 26100, "display_version": "24H2", "ubr": 2605,
           "arch": "64-bit", "installed": "2024-03-02", "booted": "2026-12-09"},
    "cpu": {"name": "AMD Ryzen 5 2600 Six-Core Processor", "cores": 6, "threads": 12, "max_mhz": 3400, "socket": "AM4",
            "l2_kb": 3072, "l3_kb": 16384, "maker": "AuthenticAMD"},
    "ram": {"total_gb": 15.9, "speed_mhz": 1333, "sticks": 2, "type": 26, "slots": 4,
            "modules": [{"slot": "DIMM 1", "capacity_gb": 8, "rated_mhz": 2666, "configured_mhz": 1333, "maker": "Corsair",
                         "part": "CMK16GX4M2A2666C16"},
                        {"slot": "DIMM 3", "capacity_gb": 8, "rated_mhz": 2666, "configured_mhz": 1333, "maker": "Corsair",
                         "part": "CMK16GX4M2A2666C16"}]},
    "gpus": [{"name": "NVIDIA GeForce RTX 2070", "driver_version": "32.0.15.6094", "driver_date": "2026-10-15",
              "refresh_hz": 144, "resolution": "1920x1080", "vram_gb": 8.0, "maker": "NVIDIA"}],
    "board": {"maker": "ASUSTeK COMPUTER INC.", "product": "PRIME B450M-A", "bios": "3211", "bios_date": "2021-08-11"},
    "monitors": [{"name": "VG248QG", "maker": "AUS", "year": 2020}],
    "volumes": [{"drive": "C:", "label": "", "fs": "NTFS", "size_gb": 465.1, "free_gb": 92.4},
                {"drive": "D:", "label": "Games", "fs": "NTFS", "size_gb": 1863.0, "free_gb": 611.8}],
    "network": [{"name": "Ethernet", "adapter": "Realtek PCIe GbE Family Controller", "speed": "1 Gbps", "wifi": False}],
    "disks": [{"name": "Samsung SSD 860 EVO 500GB", "media": "SSD", "bus": "SATA", "size_gb": 466, "system": True},
              {"name": "ST2000DM008-2FR102", "media": "HDD", "bus": "SATA", "size_gb": 1863, "system": False}],
    "system_free_gb": 92.4, "system_size_gb": 465.1,
    "battery": {"present": False},
    "startup_apps": 14,
    "model": "System manufacturer System Product Name",
}


@dataclass
class FakeWindows:
    """Simulates the commands FrameBoost runs (powercfg, the scan, restore points)."""
    schemes: dict[str, str] = field(default_factory=lambda: {BALANCED: "Balanced", POWER_SAVER: "Power saver"})
    active: str = BALANCED
    scan: dict = field(default_factory=lambda: json.loads(json.dumps(DEMO_SCAN)))
    restore_point: str = "created"          # "created" | "daily_limit" | "disabled"
    calls: list[list[str]] = field(default_factory=list)
    fail: set[str] = field(default_factory=set)   # e.g. {"setactive"}
    _dup: int = 0
    # pretend running apps: name -> (path, MB). Games start when "launched" and quit after `game_runs_for` checks.
    processes: dict[str, tuple[str, int]] = field(default_factory=lambda: {
        "Discord": (r"C:\Users\Alex\AppData\Local\Discord\app-1.0.9187\Discord.exe", 410),
        "chrome": (r"C:\Program Files\Google\Chrome\Application\chrome.exe", 1830),
        "Spotify": (r"C:\Users\Alex\AppData\Roaming\Spotify\Spotify.exe", 290),
        "OneDrive": (r"C:\Program Files\Microsoft OneDrive\OneDrive.exe", 120),
        "steam": (r"C:\Program Files (x86)\Steam\steam.exe", 230),
        "vgtray": (r"C:\Program Files\Riot Vanguard\vgtray.exe", 15),
        "MsMpEng": (r"C:\ProgramData\Microsoft\Windows Defender\Platform\MsMpEng.exe", 180)})
    games: set[str] = field(default_factory=lambda: {"cs2", "valorant", "fortniteclient-win64-shipping"})
    game_runs_for: int = 3
    tray_apps: set[str] = field(default_factory=lambda: {"discord", "onedrive"})   # ignore "please close"
    deny_priority: set[str] = field(default_factory=set)
    launched: list[str] = field(default_factory=list)
    priority_set: list[str] = field(default_factory=list)
    _game_left: dict[str, int] = field(default_factory=dict)
    hibernate: bool = True
    recycle: tuple[int, int] = (37, 1_240_000_000)          # items, bytes in the Recycle Bin
    do_cache: tuple[int, int] = (12, 2_300_000_000)         # Delivery Optimization cache
    # Ping & network: a laptop on 2.4 GHz Wi-Fi with a so-so signal, and a spiky connection
    network: dict = field(default_factory=lambda: {
        "gateway": "192.168.1.1", "adapter": "Intel(R) Wi-Fi 6 AX201 160MHz", "name": "Wi-Fi", "link": "144 Mbps", "medium": 9,
        "wifi": "Name : Wi-Fi\nState : connected\nRadio type : 802.11n\nBand : 2.4 GHz\nChannel : 6\nSignal : 54%"})
    pings: dict = field(default_factory=lambda: {
        "192.168.1.1": [3, 2, 9, 2, 31, 3, 2, 4, 18, 2, 3, -1, 2, 6, 3, 2, 27, 3, 2, 3],
        "1.1.1.1": [18, 17, 25, 18, 49, 19, 17, 22, 36, 18, 19, -1, 18, 24, 19, 18, 44, 19, 18, 20]})

    def run(self, args: list[str], timeout: float = 60) -> CommandResult:
        self.calls.append(args)
        if args[0] == "powercfg":
            return self._powercfg(args[1].lower(), args[2:])
        if args[0] == "explorer.exe":
            return self._explorer(args[1])
        if args[0].startswith("powershell"):
            script = args[-1]
            for marker in ("#FB_PROCS", "#FB_CLOSE", "#FB_RUNNING", "#FB_PRIORITY"):
                if marker in script:
                    return self._process_cmd(marker, script)
            for marker in ("#FB_RECYCLE_SIZE", "#FB_DO_SIZE"):
                if marker in script:
                    n, b = self.recycle if "RECYCLE" in marker else self.do_cache
                    return CommandResult(0, f"{n},{b}")
            if "#FB_RECYCLE_CLEAR" in script:
                self.recycle = (0, 0)
                return CommandResult(0, "ok")
            if "#FB_DO_CLEAR" in script:
                self.do_cache = (0, 0)
                return CommandResult(0, "ok")
            if "#FB_NET" in script:
                return CommandResult(0, json.dumps(self.network))
            if "#FB_PING" in script:
                host = script.split("#FB_PING", 1)[1].split()[0]
                return CommandResult(0, ",".join(str(x) for x in self.pings.get(host, [-1] * 20)))
            if "Checkpoint-Computer" in script:
                return self._restore_point()
            if "Win32_OperatingSystem" in script:
                return CommandResult(0, json.dumps(self.scan))
        return CommandResult(1, "", f"unknown command {args[0]}")

    def _explorer(self, path: str) -> CommandResult:
        self.launched.append(path)
        name = Path(path.replace("\\", "/")).stem
        if name.lower() in self.games:
            self._game_left[name.lower()] = self.game_runs_for
        self.processes[name] = (path, 100)
        return CommandResult(1, "")                    # explorer.exe really does return 1 even when it worked

    def _process_cmd(self, marker: str, script: str) -> CommandResult:
        name = script.split(marker, 1)[1].split("\n", 1)[0].strip()
        key = next((k for k in self.processes if k.lower() == name.lower()), None)
        if marker == "#FB_PROCS":
            return CommandResult(0, json.dumps([{"name": n, "path": p, "mb": mb} for n, (p, mb) in self.processes.items()]))
        if marker == "#FB_CLOSE":
            if not key:
                return CommandResult(0, "[]")
            del self.processes[key]
            return CommandResult(0, json.dumps([{"pid": 1234, "forced": key.lower() in self.tray_apps}]))
        if marker == "#FB_RUNNING":
            if key and key.lower() in self._game_left:
                self._game_left[key.lower()] -= 1
                if self._game_left[key.lower()] < 0:          # the player quit
                    del self.processes[key]
                    del self._game_left[key.lower()]
                    return CommandResult(0, "0")
            return CommandResult(0, "1" if key else "0")
        if marker == "#FB_PRIORITY":
            if not key:
                return CommandResult(0, "")
            if key.lower() in self.deny_priority:
                return CommandResult(0, "denied: Access is denied")
            self.priority_set.append(key)
            return CommandResult(0, "ok")
        return CommandResult(1, "", "?")

    def _line(self, guid: str) -> str:
        return f"Power Scheme GUID: {guid}  ({self.schemes[guid]}){' *' if guid == self.active else ''}"

    def _powercfg(self, cmd: str, rest: list[str]) -> CommandResult:
        if cmd.strip("/-") in self.fail:
            return CommandResult(1, "", f"powercfg {cmd} failed (simulated)")
        if cmd == "/list":
            return CommandResult(0, "Existing Power Schemes (* Active)\n-----------------------------------\n"
                                 + "\n".join(self._line(g) for g in self.schemes))
        if cmd == "/getactivescheme":
            return CommandResult(0, self._line(self.active))
        if cmd == "/setactive":
            if rest[0] not in self.schemes:
                return CommandResult(1, "", "Unable to perform operation. An unexpected error (0x65b) has occurred")
            self.active = rest[0]
            return CommandResult(0, "")
        if cmd == "/duplicatescheme":
            names = {HIGH_PERFORMANCE: "High performance", ULTIMATE_PERFORMANCE: "Ultimate Performance"}
            self._dup += 1
            new = f"0000000{self._dup}-1111-2222-3333-444444444444"
            self.schemes[new] = names.get(rest[0], "Copy")
            return CommandResult(0, f"Power Scheme GUID: {new}  ({self.schemes[new]})")
        if cmd in ("/hibernate", "/h"):
            self.hibernate = rest[0].lower() == "on"
            return CommandResult(0, "")
        if cmd == "/delete":
            if rest[0] == self.active:
                return CommandResult(1, "", "can't delete the active scheme")
            self.schemes.pop(rest[0], None)
            return CommandResult(0, "")
        return CommandResult(1, "", f"unknown powercfg {cmd}")

    def _restore_point(self) -> CommandResult:
        info = {"created": {"created": True, "warning": "", "error": ""},
                "daily_limit": {"created": False, "error": "", "warning": "A new system restore point cannot be created because one "
                                "has already been created within the past 1440 minutes."},
                "disabled": {"created": False, "warning": "", "error": "The service cannot be started, either because it is disabled."},
                }[self.restore_point]
        return CommandResult(0, json.dumps(info))


def demo_registry() -> MemoryRegistry:
    """Game Mode switched off, as some 'optimizer' guides tell people to do."""
    return MemoryRegistry({
        ("HKCU", r"Software\Microsoft\GameBar", "AutoGameModeEnabled"): RegValue(0, "REG_DWORD"),
        ("HKLM", r"SOFTWARE\Microsoft\Windows NT\CurrentVersion", "CurrentBuildNumber"): RegValue("26100", "REG_SZ"),
        ("HKLM", r"SYSTEM\CurrentControlSet\Control\Power", "HibernateEnabled"): RegValue(1, "REG_DWORD"),
        ("HKCU", r"Control Panel\Mouse", "MouseSpeed"): RegValue("1", "REG_SZ"),
        ("HKCU", r"Control Panel\Mouse", "MouseThreshold1"): RegValue("6", "REG_SZ"),
        ("HKCU", r"Control Panel\Mouse", "MouseThreshold2"): RegValue("10", "REG_SZ"),
        ("HKCU", r"Control Panel\Desktop", "UserPreferencesMask"): RegValue(bytes.fromhex("9e1e078012000000"), "REG_BINARY"),
        # startup apps
        ("HKCU", r"Software\Microsoft\Windows\CurrentVersion\Run", "Discord"): RegValue(r'"C:\Users\Alex\AppData\Local\Discord\Update.exe" --processStart Discord.exe', "REG_SZ"),
        ("HKCU", r"Software\Microsoft\Windows\CurrentVersion\Run", "Spotify"): RegValue(r'"C:\Users\Alex\AppData\Roaming\Spotify\Spotify.exe" /minimized', "REG_SZ"),
        ("HKCU", r"Software\Microsoft\Windows\CurrentVersion\Run", "OneDrive"): RegValue(r'"C:\Program Files\Microsoft OneDrive\OneDrive.exe" /background', "REG_SZ"),
        ("HKCU", r"Software\Microsoft\Windows\CurrentVersion\Run", "EpicGamesLauncher"): RegValue(r'"C:\Program Files (x86)\Epic Games\Launcher\Portal\Binaries\Win32\EpicGamesLauncher.exe" -silent', "REG_SZ"),
        ("HKLM", r"SOFTWARE\Microsoft\Windows\CurrentVersion\Run", "SecurityHealth"): RegValue(r"%windir%\system32\SecurityHealthSystray.exe", "REG_EXPAND_SZ"),
        ("HKLM", r"SOFTWARE\Microsoft\Windows\CurrentVersion\Run", "RtkAudUService"): RegValue(r'"C:\Windows\System32\DriverStore\FileRepository\realtek\RtkAudUService64.exe" -background', "REG_SZ"),
        ("HKLM", r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Run", "Riot Vanguard"): RegValue(r'"C:\Program Files\Riot Vanguard\vgtray.exe"', "REG_SZ"),
    })


def demo_clean_targets() -> "Callable[[bool], list[tuple[str, Path, float]]]":
    """A sandbox of fake temp and shader-cache files for demo mode, so cleaning never touches real files."""
    root = Path(tempfile.mkdtemp(prefix="frameboost-demo-files-"))
    old = time.time() - 3 * 86400
    layout = {"Temp": [("setup_8213.log", 120_000), ("old-installer.cab", 42_000_000), ("cache/thumb.db", 3_500_000)],
              "D3DSCache": [("5ad1/f00.idx", 18_000_000)], "NVIDIA/DXCache": [("ab12.toc", 64_000_000)]}
    for folder, files in layout.items():
        for name, size in files:
            p = root / folder / name
            p.parent.mkdir(parents=True, exist_ok=True)
            with open(p, "wb") as f:
                f.truncate(size)                     # sparse: takes no real disk space
            os.utime(p, (old, old))

    def targets(include_shaders: bool) -> list[tuple[str, Path, float]]:
        out = [("Your temp folder (demo)", root / "Temp", 24.0)]
        if include_shaders:
            out += [("DirectX shader cache (demo)", root / "D3DSCache", 0.0), ("NVIDIA shader cache (demo)", root / "NVIDIA/DXCache", 0.0)]
        return [t for t in out if t[1].is_dir()]
    return targets


class DemoDisplay:
    """A pretend 144 Hz screen left at 60 Hz, so demo mode can show the refresh-rate tweak without touching the real one."""

    def __init__(self, hz: int = 60, best: int = 144) -> None:
        self.hz, self.best = hz, best

    def rates(self) -> tuple[int, int]:
        return self.hz, self.best

    def set(self, hz: int) -> bool:
        if hz not in (60, 100, 120, self.best):
            return False
        self.hz = hz
        return True
