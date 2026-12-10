"""System scan: what's in the PC, how Windows is set up, and anything holding games back.

One PowerShell call gathers the hardware facts as JSON (fast, and it works in any Windows language);
the power plan and Game Mode are read directly. Turning that into warnings is plain Python, so it's
easy to test.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any, Callable, Literal

from .system import Registry, Runner, powershell
from .tweaks import POWER_SAVER, active_scheme, is_performance_plan

Severity = Literal["info", "warning"]

SCAN_PS = r"""
$ErrorActionPreference = 'SilentlyContinue'
function D($d) { if ($d) { $d.ToString('yyyy-MM-dd') } else { $null } }
$os  = Get-CimInstance Win32_OperatingSystem
$cs  = Get-CimInstance Win32_ComputerSystem
$cpu = Get-CimInstance Win32_Processor | Select-Object -First 1
$cv  = Get-ItemProperty 'HKLM:\SOFTWARE\Microsoft\Windows NT\CurrentVersion'
$sysDiskNumber = $null
try { $sysDiskNumber = (Get-Partition -DriveLetter $env:SystemDrive.Substring(0,1) | Get-Disk).Number } catch {}
$disks = @(Get-PhysicalDisk | ForEach-Object { [ordered]@{
    name = $_.FriendlyName; media = "$($_.MediaType)"; bus = "$($_.BusType)";
    size_gb = [math]::Round($_.Size / 1GB); system = ("$($_.DeviceId)" -eq "$sysDiskNumber") } })
$sysVol = Get-CimInstance Win32_LogicalDisk -Filter "DeviceID='$($env:SystemDrive)'"
$batt = Get-CimInstance Win32_Battery | Select-Object -First 1
$bb = Get-CimInstance Win32_BaseBoard | Select-Object -First 1
$bios = Get-CimInstance Win32_BIOS | Select-Object -First 1
$vram = @{}
Get-ChildItem 'HKLM:\SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}' | ForEach-Object {
  $p = Get-ItemProperty -Path $_.PSPath
  $q = $p.'HardwareInformation.qwMemorySize'
  if (-not $q -and $p.'HardwareInformation.MemorySize' -is [byte[]]) { $q = [BitConverter]::ToUInt32($p.'HardwareInformation.MemorySize', 0) }
  elseif (-not $q) { $q = $p.'HardwareInformation.MemorySize' }
  if ($p.DriverDesc -and $q) { $vram["$($p.DriverDesc)"] = [math]::Round([double]$q / 1GB, 1) }
}
function Txt($a) { if ($a) { (($a | Where-Object { $_ -ne 0 } | ForEach-Object { [char]$_ }) -join '').Trim() } else { '' } }
$mons = @(Get-CimInstance -Namespace root\wmi -ClassName WmiMonitorID | ForEach-Object { [ordered]@{
          name = (Txt $_.UserFriendlyName); maker = (Txt $_.ManufacturerName); year = $_.YearOfManufacture } })
$vols = @(Get-Volume | Where-Object { $_.DriveLetter -and $_.Size -gt 0 } | Sort-Object DriveLetter | ForEach-Object { [ordered]@{
          drive = "$($_.DriveLetter):"; label = $_.FileSystemLabel; fs = $_.FileSystem;
          size_gb = [math]::Round($_.Size / 1GB, 1); free_gb = [math]::Round($_.SizeRemaining / 1GB, 1) } })
$nets = @(Get-NetAdapter -Physical | Where-Object Status -eq 'Up' | ForEach-Object { [ordered]@{
          name = $_.Name; adapter = $_.InterfaceDescription; speed = "$($_.LinkSpeed)"; wifi = ([int]$_.NdisPhysicalMedium -eq 9) } })
$mods = @(Get-CimInstance Win32_PhysicalMemory | ForEach-Object { [ordered]@{
          slot = $_.DeviceLocator; capacity_gb = [math]::Round($_.Capacity / 1GB); rated_mhz = $_.Speed;
          configured_mhz = $_.ConfiguredClockSpeed; maker = "$($_.Manufacturer)".Trim(); part = "$($_.PartNumber)".Trim() } })
[ordered]@{
  os = [ordered]@{ caption = $os.Caption; version = $os.Version; build = [int]$os.BuildNumber;
                   display_version = $cv.DisplayVersion; ubr = $cv.UBR; arch = $os.OSArchitecture;
                   installed = (D $os.InstallDate); booted = (D $os.LastBootUpTime) }
  cpu = [ordered]@{ name = "$($cpu.Name)".Trim(); cores = $cpu.NumberOfCores; threads = $cpu.NumberOfLogicalProcessors;
                    max_mhz = $cpu.MaxClockSpeed; socket = $cpu.SocketDesignation; l2_kb = $cpu.L2CacheSize;
                    l3_kb = $cpu.L3CacheSize; maker = $cpu.Manufacturer }
  ram = [ordered]@{ total_gb = [math]::Round($cs.TotalPhysicalMemory / 1GB, 1);
                    speed_mhz = (Get-CimInstance Win32_PhysicalMemory | Measure-Object -Property ConfiguredClockSpeed -Maximum).Maximum;
                    sticks = @(Get-CimInstance Win32_PhysicalMemory).Count;
                    type = (Get-CimInstance Win32_PhysicalMemory | Select-Object -First 1).SMBIOSMemoryType;
                    slots = (Get-CimInstance Win32_PhysicalMemoryArray | Measure-Object -Property MemoryDevices -Sum).Sum;
                    modules = $mods }
  gpus = @(Get-CimInstance Win32_VideoController | ForEach-Object { [ordered]@{
           name = $_.Name; driver_version = $_.DriverVersion; driver_date = (D $_.DriverDate);
           refresh_hz = $_.CurrentRefreshRate; resolution = "$($_.CurrentHorizontalResolution)x$($_.CurrentVerticalResolution)";
           vram_gb = $vram["$($_.Name)"]; maker = $_.AdapterCompatibility } })
  board = [ordered]@{ maker = "$($bb.Manufacturer)".Trim(); product = "$($bb.Product)".Trim(); bios = "$($bios.SMBIOSBIOSVersion)".Trim();
                      bios_date = (D $bios.ReleaseDate) }
  monitors = $mons
  volumes = $vols
  network = $nets
  disks = $disks
  system_free_gb = [math]::Round($sysVol.FreeSpace / 1GB, 1)
  system_size_gb = [math]::Round($sysVol.Size / 1GB, 1)
  battery = if ($batt) { [ordered]@{ present = $true; status = $batt.BatteryStatus; percent = $batt.EstimatedChargeRemaining } } else { [ordered]@{ present = $false } }
  startup_apps = @(Get-CimInstance Win32_StartupCommand).Count
  model = "$($cs.Manufacturer) $($cs.Model)".Trim()
} | ConvertTo-Json -Depth 5 -Compress
"""


@dataclass
class Warning_:
    severity: Severity
    message: str
    fix: str = ""                      # tweak id or advice


@dataclass
class ScanResult:
    raw: dict[str, Any] = field(default_factory=dict)
    power_plan: str = "Unknown"
    power_plan_guid: str | None = None
    game_mode_on: bool | None = None
    warnings: list[Warning_] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    # handy accessors for the GUI
    def get(self, *keys: str, default: Any = None) -> Any:
        cur: Any = self.raw
        for k in keys:
            if not isinstance(cur, dict) or k not in cur:
                return default
            cur = cur[k]
        return cur

    @property
    def on_battery(self) -> bool:
        b = self.raw.get("battery") or {}
        return bool(b.get("present")) and b.get("status") == 1        # 1 = discharging

    @property
    def is_laptop(self) -> bool:
        return bool((self.raw.get("battery") or {}).get("present"))

    @property
    def system_disk(self) -> dict[str, Any] | None:
        disks = self.raw.get("disks") or []
        return next((d for d in disks if d.get("system")), disks[0] if len(disks) == 1 else None)

    @property
    def storage_type(self) -> str:
        d = self.system_disk
        if not d:
            return "Unknown"
        if str(d.get("bus", "")).lower() == "nvme":
            return "NVMe SSD"
        media = str(d.get("media", ""))
        return {"SSD": "SSD", "HDD": "Hard drive (HDD)"}.get(media, media or "Unknown")


def run_scan(runner: Runner, registry: Registry, today: date | None = None,
             refresh_rates: "Callable[[], tuple[int, int] | None] | None" = None) -> ScanResult:
    """`refresh_rates` reads the display's current and best refresh rate (only connected in the real app)."""
    result = ScanResult()
    res = powershell(runner, SCAN_PS, timeout=120)
    try:
        result.raw = json.loads(res.stdout.strip().splitlines()[-1]) if res.stdout.strip() else {}
        if not result.raw:
            raise ValueError(res.stderr.strip()[:300] or "no output")
    except ValueError as exc:
        result.errors.append(f"Hardware details couldn't be read: {exc}")
    try:
        plan = active_scheme(runner)
        if plan:
            result.power_plan, result.power_plan_guid = plan.name, plan.guid
    except Exception as exc:
        result.errors.append(f"Power plan couldn't be read: {exc}")
    try:
        v = registry.read("HKCU", r"Software\Microsoft\GameBar", "AutoGameModeEnabled")
        result.game_mode_on = True if v is None else bool(v.value)            # missing = Windows default (on)
    except Exception as exc:
        result.errors.append(f"Game Mode setting couldn't be read: {exc}")
    if refresh_rates:
        try:
            rates = refresh_rates()
            if rates:
                result.raw["display_hz"] = {"current": rates[0], "max": rates[1]}
        except Exception as exc:
            result.errors.append(f"Display refresh rate couldn't be read: {exc}")
    result.warnings = find_warnings(result, today or date.today())
    return result


_SPEEDS = (2133, 2400, 2666, 2933, 3000, 3200, 3333, 3466, 3600, 3733, 3866, 4000, 4133, 4266, 4400, 4600, 4800,
           5200, 5600, 6000, 6200, 6400, 6600, 6800, 7200, 7600, 8000)


def rated_speed_from_parts(modules: list[dict]) -> int | None:
    """Most RAM kits put their rated (XMP/EXPO) speed in the part number: Corsair CMK16GX4M2B3200C16, G.Skill
    F4-3600C16D-16GVKC, Kingston KF436C17BBK2 (436 = 3600). Returns the slowest stick's rating, or None if unknown."""
    found = []
    for m in modules:
        part = str(m.get("part") or "").upper()
        hit = next((sp for sp in _SPEEDS if str(sp) in part), None)
        if hit is None:
            k = re.search(r"^KF[45](\d\d)C", part)         # Kingston Fury: KF436C17 = DDR4-3600, KF560C36 = DDR5-6000
            if k:
                guess = int(k.group(1)) * 100
                hit = next((sp for sp in _SPEEDS if abs(sp - guess) <= 70), None)
        if hit is None:
            return None                   # one unknown stick: don't guess
        found.append(hit)
    return min(found) if found else None


def find_warnings(r: ScanResult, today: date) -> list[Warning_]:
    w: list[Warning_] = []
    from .tweaks import PowerScheme
    if r.power_plan_guid and not is_performance_plan(PowerScheme(r.power_plan_guid, r.power_plan)):
        if r.power_plan_guid == POWER_SAVER or "saver" in r.power_plan.lower():
            w.append(Warning_("warning", f"Running on the {r.power_plan} power plan: the CPU is held back to save energy.", "power_plan"))
        else:
            w.append(Warning_("info", f"Running on the {r.power_plan} power plan. It lets the CPU slow down between bursts of work, "
                                      "which can cost a little performance in games.", "power_plan"))
    if r.on_battery:
        pct = (r.raw.get("battery") or {}).get("percent")
        w.append(Warning_("warning", f"Laptop is on battery{f' ({pct}%)' if pct is not None else ''}: Windows and the GPU limit "
                                     "performance until you plug in.", "Plug in the charger while gaming."))
    if r.game_mode_on is False:
        w.append(Warning_("warning", "Game Mode is off.", "game_mode"))
    ram = r.get("ram", "total_gb")
    if isinstance(ram, (int, float)) and ram < 7.5:
        w.append(Warning_("warning", f"Only {ram:g} GB of RAM: most current games want 16 GB, and 8 GB is the bare minimum."))
    if r.storage_type == "Hard drive (HDD)":
        w.append(Warning_("warning", "Windows is installed on a hard drive (HDD): loading and stutter will be worse than on an SSD."))
    free, size = r.raw.get("system_free_gb"), r.raw.get("system_size_gb")
    if isinstance(free, (int, float)) and isinstance(size, (int, float)) and size and (free < 20 or free / size < 0.1):
        w.append(Warning_("warning", f"Only {free:g} GB free on the system drive. Windows and games need room for updates and shader caches."))
    startup = r.raw.get("startup_apps")
    if isinstance(startup, int) and startup > 10:
        w.append(Warning_("info", f"{startup} apps start with Windows. Disabling ones you don't need frees memory and CPU.", "startup_apps"))
    hz = r.raw.get("display_hz") or {}
    if isinstance(hz.get("current"), int) and isinstance(hz.get("max"), int) and hz["max"] >= hz["current"] + 10 and hz["current"] > 1:
        w.append(Warning_("warning", f"Your screen supports {hz['max']} Hz but is set to {hz['current']} Hz. Switching up makes every game "
                                     "look and feel smoother, and is free.",
                          "Settings → System → Display → Advanced display → Choose a refresh rate"))
    ram = r.raw.get("ram") or {}
    speed, mtype = ram.get("speed_mhz"), ram.get("type")
    if isinstance(speed, int) and mtype in (26, 34):
        # Some PCs report the memory clock, which is half the speed RAM is sold and shown at (DDR4-2666 shows as 1333).
        # Gaming PCs' DDR4 runs at 2133 or more and DDR5 at 4800 or more, so a number well below that is the half value.
        if speed < (2000 if mtype == 26 else 4000):
            speed *= 2
    rated = rated_speed_from_parts(ram.get("modules") or [])
    if isinstance(speed, int) and rated and rated > speed + 50 and mtype in (26, 34):
        kind = "DDR4" if mtype == 26 else "DDR5"
        w.append(Warning_("warning", f"Your {kind} RAM is rated for {rated} MHz (it says so in its part number) but runs at "
                                     f"{speed} MHz, because its XMP/EXPO profile is off. Switching it on is free and is one of "
                                     "the biggest FPS gains there is, especially on AMD Ryzen.",
                          "Restart → press Del or F2 → find XMP / EXPO / DOCP / A-XMP → Profile 1 → save and exit (F10)"))
    elif isinstance(speed, int) and not rated and speed > 0 and ((mtype == 26 and speed <= 2666) or (mtype == 34 and speed <= 4800)):
        kind = "DDR4" if mtype == 26 else "DDR5"
        typical = "3200–3600" if mtype == 26 else "6000"
        w.append(Warning_("info", f"Your {kind} RAM is running at {speed} MHz (Task Manager → Performance → Memory shows the same "
                                  f"number). Many gaming RAM kits are rated faster ({typical} MHz), but only run at that speed once "
                                  "their XMP/EXPO profile is switched on in the BIOS. If yours is rated faster, switching it on can "
                                  "raise FPS noticeably (often 5–15% on AMD Ryzen). If it's rated at "
                                  f"{speed} MHz, it's already at full speed.",
                          "Find your RAM's rated speed (on the stick's label or the PC's spec sheet). If it's higher, turn on "
                          "XMP/EXPO in the BIOS"))
    if ram.get("sticks") == 1:
        w.append(Warning_("info", "Only one RAM stick (single-channel). A second matching stick (dual-channel) can raise FPS in CPU-heavy "
                                  "games, and a lot if you use built-in graphics."))
    real_gpus = [g.get("name") or "" for g in r.raw.get("gpus") or []
                 if not _is_virtual_adapter(g.get("name") or "") and not _is_basic_adapter(g.get("name") or "")]
    if len(real_gpus) >= 2 and any(_is_integrated(n) for n in real_gpus) and any(not _is_integrated(n) for n in real_gpus):
        w.append(Warning_("info", "This PC has two graphics chips. Make sure games use the fast one: in Game launcher, tick "
                                  "\"Use the high-performance GPU\" for each game.", "launcher"))
    for gpu in r.raw.get("gpus") or []:
        d = _parse_date(gpu.get("driver_date"))
        name = gpu.get("name") or "GPU"
        if _is_virtual_adapter(name):
            continue
        if d and (today - d).days > 180 and not _is_basic_adapter(name):
            months = (today - d).days // 30
            w.append(Warning_("info", f"{name} driver is about {months} months old ({d:%b %Y}). Newer drivers often fix game performance issues.",
                              "See Drivers & tips."))
        if _is_basic_adapter(name):
            w.append(Warning_("warning", "Windows is using its basic display driver: install your graphics card's driver.", "See Drivers & tips."))
    return w


def _is_integrated(name: str) -> bool:
    n = name.lower()
    return ("intel" in n and any(x in n for x in ("uhd", "iris", "hd graphics"))) or \
        ("radeon" in n and "graphics" in n and not any(x in n for x in ("rx ", "pro ", "vii"))) or "vega" in n and "rx" not in n


def _is_basic_adapter(name: str) -> bool:
    return "basic display" in name.lower() or "basic render" in name.lower()


_VIRTUAL = ("hyper-v", "virtual", "remote display", "remote desktop", "parsec", "vmware", "virtualbox",
            "citrix", "spacedesk", "displaylink", "idd", "meta ")


def _is_virtual_adapter(name: str) -> bool:
    """Virtual/remote display adapters (Remote Desktop, Hyper-V, streaming apps): not a real GPU, so their
    driver age and refresh rate mean nothing for gaming."""
    n = name.lower()
    return any(v in n for v in _VIRTUAL)


def _parse_date(s: Any) -> date | None:
    if not isinstance(s, str):
        return None
    try:
        return datetime.strptime(s[:10], "%Y-%m-%d").date()
    except ValueError:
        return None
