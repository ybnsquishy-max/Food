"""Clean system: find and delete junk files, category by category, showing the size first.

Only known junk locations are ever touched (temp folders, caches, crash dumps, error reports, logs, the Recycle Bin,
the Delivery Optimization cache). Rules, the same as the original temp-file cleaner:
  * the list of folders comes from a function the real app connects (`ctx.cleanup_categories`); tests and demo mode
    get a sandbox, so they can never delete real files;
  * links/junctions are never followed, files in use are skipped, and temp files younger than a day are kept
    (an installer may be using them);
  * browser caches are only cleaned while that browser is closed.

Honest note shown in the app: cleaning frees disk space and fixes problems caused by a full drive or a corrupt cache.
It doesn't make games run faster by itself.
"""
from __future__ import annotations

import fnmatch
import os
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from .system import IS_WINDOWS, powershell


@dataclass
class Folder:
    path: Path
    min_age_h: float = 0.0
    pattern: str = "*"            # only files whose name matches


@dataclass
class CleanCategory:
    id: str
    label: str
    what: str                     # one line, shown in the app
    folders: list[Folder] = field(default_factory=list)
    default_on: bool = True
    note: str = ""
    close_first: list[str] = field(default_factory=list)     # process names that must not be running
    special: str = ""             # "recycle" or "delivery_opt": handled by a Windows command


@dataclass
class CleanResult:
    id: str
    files: int = 0
    bytes: int = 0
    skipped: int = 0
    message: str = ""
    ok: bool = True


def _walk(folder: Folder):
    cutoff = time.time() - folder.min_age_h * 3600
    if not folder.path.is_dir():
        return
    for dirpath, dirnames, filenames in os.walk(folder.path, topdown=True, followlinks=False):
        dirnames[:] = [d for d in dirnames if not os.path.islink(os.path.join(dirpath, d))]   # never follow links
        for f in filenames:
            if not fnmatch.fnmatch(f.lower(), folder.pattern.lower()):
                continue
            p = os.path.join(dirpath, f)
            try:
                st = os.lstat(p)
            except OSError:
                continue
            if not os.path.islink(p) and st.st_mtime <= cutoff:
                yield p, st.st_size


# ------------------------------------------------------------------ Recycle Bin and Delivery Optimization (Windows commands)

RECYCLE_SIZE_PS = """#FB_RECYCLE_SIZE
$s = 0; $n = 0
foreach ($i in (New-Object -ComObject Shell.Application).Namespace(10).Items()) { $s += [int64]$i.ExtendedProperty('Size'); $n++ }
"$n,$s"
"""
RECYCLE_CLEAR_PS = "#FB_RECYCLE_CLEAR\nClear-RecycleBin -Force -ErrorAction SilentlyContinue; 'ok'"
DO_SIZE_PS = """#FB_DO_SIZE
$c = Get-DeliveryOptimizationStatus -ErrorAction SilentlyContinue | Measure-Object -Property FileSize -Sum
"$($c.Count),$([int64]$c.Sum)"
"""
DO_CLEAR_PS = "#FB_DO_CLEAR\nDelete-DeliveryOptimizationCache -Force -ErrorAction SilentlyContinue; 'ok'"


def _pair(text: str) -> tuple[int, int]:
    try:
        a, b = text.strip().splitlines()[-1].split(",")
        return int(a or 0), int(b or 0)
    except (ValueError, IndexError):
        return 0, 0


def measure(ctx: Any, cat: CleanCategory) -> tuple[int, int]:
    """(files, bytes) that cleaning this category would remove."""
    if cat.special == "recycle":
        return _pair(powershell(ctx.runner, RECYCLE_SIZE_PS, timeout=60).stdout)
    if cat.special == "delivery_opt":
        return _pair(powershell(ctx.runner, DO_SIZE_PS, timeout=60).stdout)
    files = size = 0
    for folder in cat.folders:
        for _p, s in _walk(folder):
            files += 1
            size += s
    return files, size


def clean(ctx: Any, cat: CleanCategory) -> CleanResult:
    from .launcher import is_running
    busy = [p for p in cat.close_first if is_running(ctx.runner, p)]
    if busy:
        return CleanResult(cat.id, ok=False, message=f"Skipped: close {', '.join(busy)} first.")
    if cat.special:
        files, size = measure(ctx, cat)
        res = powershell(ctx.runner, RECYCLE_CLEAR_PS if cat.special == "recycle" else DO_CLEAR_PS, timeout=300)
        if not res.ok:
            return CleanResult(cat.id, ok=False, message=f"Windows couldn't clean it: {res.stderr.strip()[:200]}")
        ctx.log.info("CLEAN   %s: %d items, %.1f MB (Windows command)", cat.id, files, size / 1e6)
        return CleanResult(cat.id, files, size, 0, f"Freed {size / 1e6:,.0f} MB.")
    files = size = skipped = 0
    for folder in cat.folders:
        for p, s in list(_walk(folder)):
            try:
                os.remove(p)
                files += 1
                size += s
            except OSError:
                skipped += 1                  # in use or protected: leave it
        if folder.pattern == "*" and folder.path.is_dir():
            for dirpath, dirnames, _f in os.walk(folder.path, topdown=False, followlinks=False):
                for d in dirnames:
                    full = os.path.join(dirpath, d)
                    if not os.path.islink(full):
                        try:
                            os.rmdir(full)    # only removes folders that are now empty
                        except OSError:
                            pass
    ctx.log.info("CLEAN   %s: deleted %d files (%.1f MB), skipped %d in use", cat.id, files, size / 1e6, skipped)
    return CleanResult(cat.id, files, size, skipped,
                       f"Freed {size / 1e6:,.0f} MB ({files:,} file{'s' if files != 1 else ''})" + (f"; {skipped:,} in use were skipped." if skipped else "."))


# ------------------------------------------------------------------ the real list (only used by the real app)

def _env(var: str, *parts: str) -> Path | None:
    base = os.environ.get(var)
    return Path(base, *parts) if base else None


def real_categories(allow_non_windows: bool = False) -> list[CleanCategory]:
    if not IS_WINDOWS and not allow_non_windows:
        return []                       # off Windows "TEMP" may point anywhere: never clean there
    L, W, PD = "LOCALAPPDATA", "SystemRoot", "ProgramData"

    def F(var: str, *parts: str, age: float = 0.0, pattern: str = "*") -> Folder | None:
        p = _env(var, *parts)
        return Folder(p, age, pattern) if p else None

    def cat(id: str, label: str, what: str, folders: list[Folder | None], **kw: Any) -> CleanCategory:
        return CleanCategory(id, label, what, [f for f in folders if f], **kw)

    return [
        cat("user_temp", "Your temporary files", "Leftovers from installers and apps (only files older than a day).",
            [F("TEMP", age=24)]),
        cat("windows_temp", "Windows temporary files", "Windows' own temp folder (only files older than a day).",
            [F(W, "Temp", age=24)]),
        cat("thumbnails", "Thumbnail cache", "Saved picture previews; Windows remakes them when needed.",
            [F(L, "Microsoft", "Windows", "Explorer", pattern="thumbcache_*.db")]),
        cat("crash_dumps", "Crash dumps", "Memory dumps saved when apps or Windows crashed.",
            [F(L, "CrashDumps"), F(W, "Minidump")]),
        cat("error_reports", "Error reports", "Windows Error Reporting files that were already sent or queued.",
            [F(PD, "Microsoft", "Windows", "WER", "ReportArchive"), F(PD, "Microsoft", "Windows", "WER", "ReportQueue")]),
        cat("game_logs", "Game and launcher logs", "Old log files from Fortnite, Epic Games Launcher and NVIDIA.",
            [F(L, "FortniteGame", "Saved", "Logs", pattern="*.log"), F(L, "EpicGamesLauncher", "Saved", "Logs", pattern="*.log"),
             F(L, "NVIDIA Corporation", "NVIDIA app", pattern="*.log")]),
        cat("browser_cache", "Browser caches (Chrome, Edge)", "Saved website files. Sites load a bit slower the first time.",
            [F(L, "Google", "Chrome", "User Data", "Default", "Cache"), F(L, "Google", "Chrome", "User Data", "Default", "Code Cache"),
             F(L, "Microsoft", "Edge", "User Data", "Default", "Cache"), F(L, "Microsoft", "Edge", "User Data", "Default", "Code Cache")],
            default_on=False, close_first=["chrome", "msedge"], note="Close Chrome and Edge first"),
        cat("shader_cache", "Graphics shader caches", "DirectX and NVIDIA/AMD/Intel shader caches.",
            [F(L, "D3DSCache"), F(L, "NVIDIA", "DXCache"), F(L, "NVIDIA", "GLCache"), F(L, "AMD", "DxCache"), F(L, "AMD", "DxcCache"),
             F(L, "AMD", "VkCache"), F("USERPROFILE", "AppData", "LocalLow", "Intel", "ShaderCache")],
            default_on=False, note="Only if games stutter or crash after a driver update: they stutter briefly while the cache rebuilds"),
        CleanCategory("recycle_bin", "Recycle Bin", "Files you deleted. They can't be restored afterwards.", [],
                      default_on=False, special="recycle"),
        CleanCategory("delivery_opt", "Delivery Optimization cache", "Copies of updates kept to share with other PCs. "
                      "Windows Update keeps working.", [], special="delivery_opt"),
    ]


def demo_categories() -> Callable[[], list[CleanCategory]]:
    """Sparse fake files in a temp sandbox, so demo mode shows sizes and cleans without touching real files."""
    import tempfile
    root = Path(tempfile.mkdtemp(prefix="frameboost-demo-clean-"))
    old = time.time() - 3 * 86400
    layout = {"Temp": [("setup_8213.log", 120_000), ("old-installer.cab", 412_000_000), ("cache/thumb.tmp", 3_500_000)],
              "WinTemp": [("CBS_1.log", 88_000_000)], "Explorer": [("thumbcache_256.db", 61_000_000), ("iconcache_32.db", 2_000_000)],
              "CrashDumps": [("FortniteClient-Win64-Shipping.exe.1234.dmp", 640_000_000)], "WER": [("Report1/Report.wer", 900_000)],
              "Logs": [("FortniteGame.log", 24_000_000), ("FortniteGame-backup.log", 31_000_000)],
              "Chrome": [("Cache_Data/data_1", 310_000_000)], "D3DSCache": [("5ad1/f00.idx", 180_000_000)],
              "NVIDIA": [("DXCache/ab12.toc", 640_000_000)]}
    for folder, files in layout.items():
        for name, size in files:
            p = root / folder / name
            p.parent.mkdir(parents=True, exist_ok=True)
            with open(p, "wb") as f:
                f.truncate(size)                 # sparse: takes no real disk space
            os.utime(p, (old, old))

    def cats() -> list[CleanCategory]:
        real = {c.id: c for c in real_categories(allow_non_windows=True)}
        fold = {"user_temp": [Folder(root / "Temp", 24)], "windows_temp": [Folder(root / "WinTemp", 24)],
                "thumbnails": [Folder(root / "Explorer", 0, "thumbcache_*.db")], "crash_dumps": [Folder(root / "CrashDumps")],
                "error_reports": [Folder(root / "WER")], "game_logs": [Folder(root / "Logs", 0, "*.log")],
                "browser_cache": [Folder(root / "Chrome")], "shader_cache": [Folder(root / "D3DSCache"), Folder(root / "NVIDIA")]}
        out = []
        for cid, c in real.items():
            c.folders = fold.get(cid, [])
            out.append(c)
        return out
    return cats
