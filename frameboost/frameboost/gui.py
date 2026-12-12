"""The FrameBoost window (CustomTkinter, dark)."""
from __future__ import annotations

import os
import queue
import subprocess
import sys
import threading
from pathlib import Path
from typing import Any, Callable

import customtkinter as ctk

from . import APP_NAME, __version__, updater
from .backup import BackupError
from . import launcher as gl
from . import fortnite, network, tips
from .scan import ScanResult, run_scan
from .startup import StartupAppTweak, startup_tweaks
from .tweaks import CATEGORIES, Tweak, TweakEngine

# ---- look: deep navy background, violet accent, cyan highlights
ACCENT, ACCENT_HOVER, CYAN = "#7C5CFF", "#6845F2", "#22D3EE"
GREEN, AMBER, RED = "#22C55E", "#F59E0B", "#EF4444"
MUTED = ("#5B6475", "#8B95A7")
TEXT = ("#141821", "#E6EAF2")
BODY = ("#2A303A", "#C5CCD6")
CARD = ("#FFFFFF", "#141922")
CARD_BORDER = ("#DCE2EB", "#222A37")
CARD_HOVER = ("#F1F4F9", "#19202B")
PAGE = ("#F3F5F9", "#0B0E14")
SIDEBAR = ("#E9EDF4", "#0F131A")
TRACK = ("#DCE2EB", "#222A37")
FONT = "Segoe UI" if sys.platform == "win32" else "Roboto"


def _apply_theme() -> None:
    """Restyle CustomTkinter's defaults once, before any widget exists."""
    t = ctk.ThemeManager.theme
    t["CTkFont"]["family"] = FONT
    t["CTkButton"].update(fg_color=[ACCENT, ACCENT], hover_color=[ACCENT_HOVER, ACCENT_HOVER], corner_radius=10,
                          text_color=["#FFFFFF", "#FFFFFF"])
    t["CTkCheckBox"].update(fg_color=[ACCENT, ACCENT], hover_color=[ACCENT_HOVER, ACCENT_HOVER], corner_radius=6,
                            border_color=["#9AA4B5", "#4A5466"])
    t["CTkSwitch"].update(progress_color=[ACCENT, ACCENT])
    t["CTkProgressBar"].update(progress_color=[ACCENT, ACCENT], fg_color=list(TRACK))
    t["CTkSegmentedButton"].update(selected_color=[ACCENT, ACCENT], selected_hover_color=[ACCENT_HOVER, ACCENT_HOVER],
                                   unselected_color=["#E1E6EE", "#161C26"], unselected_hover_color=["#D3DAE5", "#1E2632"],
                                   fg_color=["#E1E6EE", "#161C26"], text_color=[TEXT[0], TEXT[1]], corner_radius=10)
    t["CTkOptionMenu"].update(fg_color=["#E1E6EE", "#1A212C"], button_color=["#D3DAE5", "#232C39"],
                              button_hover_color=["#C6CEDB", "#2B3646"], text_color=[TEXT[0], TEXT[1]], corner_radius=10)
    t["CTkEntry"].update(fg_color=["#FFFFFF", "#10151D"], border_color=list(CARD_BORDER), corner_radius=10)
    t["CTkScrollbar"].update(button_color=["#C6CEDB", "#262F3D"], button_hover_color=["#AEB8C8", "#334052"])


def short_cpu(name: str) -> str:
    import re as _re
    n = _re.sub(r"\((R|TM)\)|\s+CPU\s*@.*$|\s+\w+-Core Processor$|\s+with Radeon.*$", "", name or "").strip()
    return n or "Unknown processor"


def short_gpu(name: str) -> str:
    return (name or "Unknown graphics").replace("NVIDIA ", "").replace("(R)", "").replace("(TM)", "").strip()


class App(ctk.CTk):
    def __init__(self, engine: TweakEngine | None, backup_error: str | None, log_path: Path, demo: bool) -> None:
        _apply_theme()
        super().__init__()
        ctk.set_appearance_mode("dark")
        self.engine, self.backup_error, self.log_path, self.demo = engine, backup_error, log_path, demo
        self.scan: ScanResult | None = None
        self.network: Any = None                  # last Ping & network result
        self.settings_path = log_path.parent / "settings.json"
        self.settings = updater.load_settings(self.settings_path)
        self._jobs: "queue.Queue[Callable[[], None]]" = queue.Queue()
        self.title(f"{APP_NAME} {__version__}" + ("  (demo: nothing on this PC is changed)" if demo else ""))
        self.geometry("1240x800")
        self.minsize(1000, 660)
        self.configure(fg_color=PAGE)
        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, weight=1)
        self._build_sidebar()
        self.pages: dict[str, ctk.CTkFrame] = {}
        self.content = ctk.CTkFrame(self, fg_color="transparent")
        self.content.grid(row=0, column=1, sticky="nsew", padx=28, pady=22)
        self.content.grid_columnconfigure(0, weight=1)
        self.content.grid_rowconfigure(0, weight=1)
        self.after(50, self._pump)
        self.show("home")
        if backup_error:
            self.after(300, lambda: self.alert("Backup file problem", backup_error))
        elif not demo and self.settings.get("auto_update", True):
            self.after(2500, lambda: self.check_updates(quiet=True))

    # ------------------------------------------------------------------ plumbing
    def _pump(self) -> None:
        try:
            while not self._jobs.empty():
                job = self._jobs.get_nowait()
                try:
                    job()
                except Exception:              # one broken callback mustn't stop every later one
                    import traceback
                    traceback.print_exc()
        finally:
            self.after(50, self._pump)

    def in_background(self, work: Callable[[], Any], done: Callable[[Any], None]) -> None:
        """Run slow work off the UI thread, then call `done(result)` back on it."""
        def runner() -> None:
            try:
                result: Any = work()
            except Exception as exc:  # shown to the user rather than lost
                result = exc
            self._jobs.put(lambda: done(result))
        threading.Thread(target=runner, daemon=True).start()

    def ask_from_worker(self, title: str, message: str) -> bool:
        """Ask a yes/no question from a background thread (blocks that thread until answered)."""
        answer: dict[str, bool] = {}
        ready = threading.Event()
        self._jobs.put(lambda: (answer.__setitem__("v", self.confirm(title, message)), ready.set()))
        ready.wait()
        return answer["v"]

    def confirm(self, title: str, message: str, ok: str = "Continue", cancel: str = "Cancel") -> bool:
        return Dialog(self, title, message, ok, cancel).result

    def alert(self, title: str, message: str) -> None:
        Dialog(self, title, message, "OK", None)

    # ------------------------------------------------------------------ layout
    NAV = [("OVERVIEW", [("home", "⌂", "My PC"), ("scan", "▤", "PC specs")]),
           ("OPTIMIZE", [("tweaks", "⚙", "Tweaks"), ("clean", "✦", "Clean system")]),
           ("PLAY", [("lowlag", "⚡", "Lowest lag mode"), ("launcher", "▶", "Game launcher"), ("tips", "◎", "Target FPS & tips"), ("network", "≋", "Ping & network"),
                     ("benchmark", "◷", "Benchmark")]),
           ("HISTORY", [("log", "☰", "Change log")])]

    def _build_sidebar(self) -> None:
        bar = ctk.CTkFrame(self, width=240, corner_radius=0, fg_color=SIDEBAR)
        bar.grid(row=0, column=0, sticky="nsw")
        bar.grid_propagate(False)
        bar.grid_columnconfigure(0, weight=1)
        brand = ctk.CTkFrame(bar, fg_color="transparent")
        brand.grid(row=0, column=0, padx=20, pady=(24, 18), sticky="w")
        ctk.CTkLabel(brand, text="⚡", width=40, height=40, corner_radius=12, fg_color=ACCENT, text_color="white",
                     font=ctk.CTkFont(size=20, weight="bold")).pack(side="left")
        names = ctk.CTkFrame(brand, fg_color="transparent")
        names.pack(side="left", padx=(12, 0))
        ctk.CTkLabel(names, text="FrameBoost", font=ctk.CTkFont(size=21, weight="bold"), text_color=TEXT).pack(anchor="w")
        ctk.CTkLabel(names, text="Honest, reversible tweaks", text_color=MUTED, font=ctk.CTkFont(size=11)).pack(anchor="w")
        self.nav: dict[str, ctk.CTkButton] = {}
        row = 1
        for group, items in self.NAV:
            ctk.CTkLabel(bar, text=group, text_color=MUTED, font=ctk.CTkFont(size=10, weight="bold")).grid(
                row=row, column=0, padx=26, pady=(10, 2), sticky="w")
            row += 1
            for key, icon, label in items:
                b = ctk.CTkButton(bar, text=f"{icon}   {label}", anchor="w", height=36, corner_radius=10, fg_color="transparent",
                                  text_color=TEXT, hover_color=CARD_HOVER, font=ctk.CTkFont(size=13),
                                  command=lambda k=key: self.show(k))
                b.grid(row=row, column=0, padx=14, pady=1, sticky="ew")
                self.nav[key] = b
                row += 1
        bar.grid_rowconfigure(row, weight=1)          # spacer: pushes the update + undo controls to the bottom
        row += 1
        self.update_btn = ctk.CTkButton(bar, text="Check for updates", height=34, fg_color="transparent", border_width=1,
                                        border_color=CARD_BORDER, text_color=TEXT, hover_color=CARD_HOVER,
                                        command=self.check_updates)
        self.update_btn.grid(row=row, column=0, padx=16, pady=(0, 6), sticky="ew")
        self.auto_var = ctk.BooleanVar(value=self.settings.get("auto_update", True))
        ctk.CTkSwitch(bar, text="Check on start", variable=self.auto_var, command=self._toggle_auto, text_color=MUTED,
                      font=ctk.CTkFont(size=12)).grid(row=row + 1, column=0, padx=20, pady=(0, 12), sticky="sw")
        ctk.CTkButton(bar, text="↺   Undo all changes", height=38, fg_color="transparent", border_width=1,
                      border_color=RED, text_color=RED, hover_color=("#FBE3E3", "#2A1719"),
                      command=self.undo_all).grid(row=row + 2, column=0, padx=16, pady=(0, 10), sticky="ew")
        mode = "Demo mode" if self.demo else "Running as administrator"
        ctk.CTkLabel(bar, text=f"{mode}  ·  v{updater.current_label()}", text_color=MUTED,
                     font=ctk.CTkFont(size=11)).grid(row=row + 3, column=0, padx=20, pady=(0, 16), sticky="w")

    def fortnite_path(self) -> Path | None:
        chosen = self.settings.get("fortnite_ini")
        if chosen and not self.demo and Path(chosen).is_file():
            return Path(chosen)
        find = self.engine.ctx.fortnite_ini if self.engine else None
        return find() if find else None

    def check_display(self, results: list[Any]) -> list[Any]:
        """If the screen's refresh rate was just changed, ask to keep it; no answer in 15 s switches it back."""
        from .tweaks import ApplyResult
        r = next((r for r in results if r.tweak_id == "max_refresh" and r.ok and r.message.startswith("Screen switched")), None)
        if r is None:
            return results
        if Dialog(self, "Keep this refresh rate?", f"{r.message}\n\nDoes the picture look right? If the screen is black or "
                  "flickers, just wait: FrameBoost switches back by itself.", "Keep it", "Switch back", timeout=15).result:
            return results
        undo = self.engine.undo("max_refresh")
        back = bool(undo) and all(u.ok for u in undo)
        msg = ("Not confirmed, so the screen was switched back to its old refresh rate." if back
               else "Couldn't switch back: " + "; ".join(u.message for u in undo))
        return [ApplyResult(x.tweak_id, back, msg) if x is r else x for x in results]

    @property
    def profile(self) -> Any:
        from .pcprofile import build_profile
        return build_profile(self.scan)

    def show(self, key: str) -> None:
        for k, b in self.nav.items():
            b.configure(fg_color=(ACCENT if k == key else "transparent"), hover_color=(ACCENT_HOVER if k == key else CARD_HOVER),
                        text_color=("white" if k == key else TEXT))
        for p in self.pages.values():
            p.grid_forget()
        stale_scan = key in ("scan", "home") and self.scan is None          # something changed since the last scan
        if key == "launcher" and key in self.pages and self.pages[key].busy:
            pass                                                  # keep a running session's page
        elif key not in self.pages or key in ("tweaks", "log", "launcher", "home", "lowlag") or stale_scan:
            if key in self.pages:
                self.pages[key].destroy()
            self.pages[key] = {"home": HomePage, "scan": ScanPage, "tweaks": TweaksPage, "clean": CleanPage, "log": LogPage,
                               "launcher": LauncherPage, "tips": TargetPage, "network": NetworkPage,
                               "lowlag": LagPage}.get(key, ComingSoonPage)(self.content, self, key)
        self.pages[key].grid(row=0, column=0, sticky="nsew")

    # ------------------------------------------------------------------ updates
    def _toggle_auto(self) -> None:
        self.settings["auto_update"] = bool(self.auto_var.get())
        updater.save_settings(self.settings_path, self.settings)

    def check_updates(self, quiet: bool = False) -> None:
        """quiet=True (on start): say nothing unless there's an update."""
        self.update_btn.configure(state="disabled", text="Checking…")

        def done(result: Any) -> None:
            self.update_btn.configure(state="normal", text="Check for updates")
            if isinstance(result, Exception):
                if not quiet:
                    self.alert("Update check failed", str(result))
                return
            if result is None:
                if not quiet:
                    self.alert("You're up to date", f"FrameBoost {updater.current_label()} is the latest version.")
                return
            self.offer_update(result)
        self.in_background(updater.check, done)

    def offer_update(self, info: updater.UpdateInfo) -> None:
        notes = f"\n\nWhat's new: {info.notes}" if info.notes else ""
        if not self.confirm("Update available", f"FrameBoost {info.label} is available (you have {updater.current_label()})."
                            f"{notes}\n\nUpdate now? It downloads the new version (about 13 MB), checks it against its published "
                            "checksum, and restarts FrameBoost. Your backups and Undo history are kept.", ok="Update now", cancel="Later"):
            return
        self.update_btn.configure(state="disabled", text="Downloading…")
        dest = self.settings_path.parent / "update"

        def work() -> str:
            path = updater.download(info, dest)
            updater.install_and_restart(path)
            return "restarted"

        def done(result: Any) -> None:
            self.update_btn.configure(state="normal", text="Check for updates")
            if isinstance(result, Exception):
                self.alert("Update didn't install", str(result))
            else:
                self.destroy()                        # the new version is starting
        self.in_background(work, done)

    def describe(self, tweak_id: str) -> str:
        try:
            return self.engine.get(tweak_id).name
        except StopIteration:
            if tweak_id.startswith("startup:"):
                return f"Startup app: {tweak_id.split(':', 3)[3]}"
            if tweak_id == "fortnite_settings":
                return "Fortnite settings file"
            if tweak_id.startswith("gpu_pref:"):
                return f"High-performance GPU for {tweak_id.split(':', 1)[1]}"
            return tweak_id

    # ------------------------------------------------------------------ actions
    def undo_all(self) -> None:
        if self.engine is None:
            return self.alert("Can't undo", self.backup_error or "FrameBoost isn't ready.")
        ids = self.engine.ctx.backup.tweak_ids()
        if not ids:
            return self.alert("Nothing to undo", "FrameBoost hasn't changed anything on this PC (or it's all been undone already).")
        names = [self.describe(i) for i in ids]
        if not self.confirm("Undo all changes?", "This puts these settings back exactly as they were:\n\n• " + "\n• ".join(names),
                            ok="Undo all"):
            return
        self.in_background(self.engine.undo_all, self._after_undo)

    def _after_undo(self, results: Any) -> None:
        self.scan = None                          # settings changed: the next visit to Scan re-scans
        if isinstance(results, Exception):
            return self.alert("Undo failed", str(results))
        failed = [r for r in results if not r.ok]
        lines = [("✓ " if r.ok else "✗ ") + r.message for r in results]
        self.alert("Undo finished" if not failed else "Undo finished with problems",
                   "\n".join(lines) + ("\n\nYou can press Undo again to retry, or use the System Restore point." if failed else ""))
        if "tweaks" in self.pages:
            self.show("tweaks")


# ====================================================================================== dialogs

class Dialog(ctk.CTkToplevel):
    def __init__(self, master: App, title: str, message: str, ok: str, cancel: str | None, timeout: int | None = None) -> None:
        super().__init__(master)
        self.result = False
        self.title(title)
        self.configure(fg_color=PAGE)
        self.resizable(False, False)
        self.transient(master)
        ctk.CTkLabel(self, text=title, font=ctk.CTkFont(size=18, weight="bold")).pack(padx=26, pady=(22, 8), anchor="w")
        ctk.CTkLabel(self, text=message, justify="left", wraplength=460).pack(padx=26, pady=(0, 18), anchor="w")
        if timeout:                                   # no answer in time counts as Cancel
            self._left = timeout
            self._count = ctk.CTkLabel(self, text="", text_color=AMBER, font=ctk.CTkFont(weight="bold"))
            self._count.pack(padx=26, pady=(0, 10), anchor="w")
            self._tick()
        row = ctk.CTkFrame(self, fg_color="transparent")
        row.pack(padx=26, pady=(0, 22), fill="x")
        ctk.CTkButton(row, text=ok, width=120, command=self._ok).pack(side="right")
        if cancel:
            ctk.CTkButton(row, text=cancel, width=100, fg_color="transparent", border_width=1,
                          text_color=("#1B1F27", "#DCE1E8"), command=self.destroy).pack(side="right", padx=(0, 10))
        self.after(20, self._center)
        self.grab_set()
        self.wait_window()

    def _center(self) -> None:
        self.update_idletasks()
        m = self.master
        x = m.winfo_rootx() + (m.winfo_width() - self.winfo_width()) // 2
        y = m.winfo_rooty() + (m.winfo_height() - self.winfo_height()) // 3
        self.geometry(f"+{max(x, 0)}+{max(y, 0)}")
        self.lift()
        self.focus_force()

    def _ok(self) -> None:
        self.result = True
        self.destroy()

    def _tick(self) -> None:
        if not self.winfo_exists() or self.result:
            return
        if self._left <= 0:
            self.destroy()
            return
        self._count.configure(text=f"Switching back in {self._left} s…")
        self._left -= 1
        self.after(1000, self._tick)


# ====================================================================================== pages

def heading(parent: Any, title: str, subtitle: str = "") -> ctk.CTkFrame:
    f = ctk.CTkFrame(parent, fg_color="transparent")
    ctk.CTkLabel(f, text=title, font=ctk.CTkFont(size=28, weight="bold"), text_color=TEXT).pack(anchor="w")
    if subtitle:
        ctk.CTkLabel(f, text=subtitle, text_color=MUTED, justify="left", wraplength=820).pack(anchor="w", pady=(2, 0))
    return f


def card(parent: Any, **kw: Any) -> ctk.CTkFrame:
    kw.setdefault("fg_color", CARD)
    kw.setdefault("border_color", CARD_BORDER)
    return ctk.CTkFrame(parent, corner_radius=14, border_width=1, **kw)


def chip(parent: Any, text: str, color: Any = ACCENT, fg: Any = "white", size: int = 10) -> ctk.CTkLabel:
    """A small rounded tag."""
    return ctk.CTkLabel(parent, text=f" {text} ", fg_color=color, text_color=fg, corner_radius=7, height=20,
                        font=ctk.CTkFont(size=size, weight="bold"))


def ghost_button(parent: Any, text: str, command: Callable[[], None], width: int = 120, color: Any = None) -> ctk.CTkButton:
    return ctk.CTkButton(parent, text=text, width=width, height=32, fg_color="transparent", border_width=1,
                         border_color=color or CARD_BORDER, text_color=color or TEXT, hover_color=CARD_HOVER, command=command)


def human_size(n: float) -> str:
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1000 or unit == "TB":
            return f"{n:,.0f} {unit}" if unit in ("B", "KB", "MB") else f"{n:,.1f} {unit}"
        n /= 1000
    return f"{n:.1f} TB"


EFFECT_COLORS = {"More FPS": ("#DCFCE7", "#123524"), "Steadier FPS": ("#DCFCE7", "#123524"), "Fewer stutters": ("#DCFCE7", "#123524"),
                 "Lower input lag": ("#CFFAFE", "#0E3140"), "Steadier ping": ("#CFFAFE", "#0E3140"),
                 "Smoother, no tearing": ("#CFFAFE", "#0E3140"), "Consistent aim": ("#CFFAFE", "#0E3140")}
EFFECT_TEXT = {"More FPS": ("#166534", "#4ADE80"), "Steadier FPS": ("#166534", "#4ADE80"), "Fewer stutters": ("#166534", "#4ADE80"),
               "Lower input lag": ("#155E75", "#67E8F9"), "Steadier ping": ("#155E75", "#67E8F9"),
               "Smoother, no tearing": ("#155E75", "#67E8F9"), "Consistent aim": ("#155E75", "#67E8F9")}


class ScanPage(ctk.CTkFrame):
    """PC specs: exactly what's in this PC, plus anything holding games back. Only reads; never changes anything."""

    def __init__(self, master: Any, app: App, key: str) -> None:
        super().__init__(master, fg_color="transparent")
        self.app = app
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(2, weight=1)
        top = ctk.CTkFrame(self, fg_color="transparent")
        top.grid(row=0, column=0, sticky="ew")
        top.grid_columnconfigure(0, weight=1)
        heading(top, "PC specs", "Exactly what's in this PC and how Windows is set up. Scanning only reads; it never changes anything."
                ).grid(row=0, column=0, sticky="w")
        btns = ctk.CTkFrame(top, fg_color="transparent")
        btns.grid(row=0, column=1, sticky="ne")
        self.copy_btn = ghost_button(btns, "Copy specs", self.copy, 110)
        self.copy_btn.pack(side="left", padx=(0, 8))
        self.button = ctk.CTkButton(btns, text="Scan again", width=120, height=32, command=self.run)
        self.button.pack(side="left")
        self.status = ctk.CTkLabel(self, text="", text_color=MUTED)
        self.status.grid(row=1, column=0, sticky="w", pady=(8, 4))
        self.body = ctk.CTkScrollableFrame(self, fg_color="transparent")
        self.body.grid(row=2, column=0, sticky="nsew")
        self.body.grid_columnconfigure((0, 1), weight=1, uniform="c")
        if app.scan:
            self.render(app.scan)
        else:
            self.run()

    def run(self) -> None:
        self.button.configure(state="disabled")
        self.status.configure(text="Scanning… (a few seconds)")
        eng = self.app.engine
        if eng is None:
            self.status.configure(text=self.app.backup_error or "Not ready.")
            return
        self.app.in_background(lambda: run_scan(eng.ctx.runner, eng.ctx.registry, refresh_rates=eng.ctx.refresh_rates), self.done)

    def done(self, result: Any) -> None:
        self.button.configure(state="normal")
        if isinstance(result, Exception):
            self.status.configure(text=f"Scan failed: {result}", text_color=RED)
            return
        self.app.scan = result
        self.render(result)

    # ---- the spec sheet, as (section, icon, rows) with rows of (label, value)
    def sections(self, r: ScanResult) -> list[tuple[str, str, list[tuple[str, str]]]]:
        g = lambda *k, d="—": r.get(*k, default=d) if r.get(*k, default=None) not in (None, "") else d  # noqa: E731
        from .pcprofile import cpu_info
        cpu_name = g("cpu", "name")
        fam = cpu_info(cpu_name).family
        l2, l3 = r.get("cpu", "l2_kb"), r.get("cpu", "l3_kb")
        cpu_rows = [("Model", short_cpu(cpu_name)), ("Generation", fam if fam != "Unknown" else "—"),
                    ("Cores / threads", f"{g('cpu', 'cores')} / {g('cpu', 'threads')}"),
                    ("Base clock", f"{g('cpu', 'max_mhz') / 1000:.2f} GHz" if isinstance(r.get("cpu", "max_mhz"), int) else "—"),
                    ("Cache", " · ".join(x for x in (f"L2 {l2 / 1024:g} MB" if isinstance(l2, int) and l2 else "",
                                                       f"L3 {l3 / 1024:g} MB" if isinstance(l3, int) and l3 else "") if x) or "—"),
                    ("Socket", g("cpu", "socket"))]
        gpus = r.get("gpus", default=[]) or []
        gpu_rows: list[tuple[str, str]] = []
        for i, gp in enumerate(gpus):
            pre = "" if len(gpus) == 1 else f"#{i + 1} "
            gpu_rows += [(f"{pre}Model", gp.get("name") or "—"),
                         (f"{pre}Graphics memory", f"{gp['vram_gb']:g} GB" if gp.get("vram_gb") else "—"),
                         (f"{pre}Driver", f"{gp.get('driver_version') or '—'}  ({gp.get('driver_date') or 'date unknown'})")]
            if gp.get("refresh_hz"):
                gpu_rows.append((f"{pre}Output", f"{gp.get('resolution')} at {gp.get('refresh_hz')} Hz"))
        ram = r.raw.get("ram") or {}
        speed = ram.get("speed_mhz")
        if isinstance(speed, int) and ram.get("type") in (26, 34) and speed < (2000 if ram.get("type") == 26 else 4000):
            speed *= 2
        kind = {26: "DDR4", 34: "DDR5", 24: "DDR3"}.get(ram.get("type"), "")
        mods = ram.get("modules") or []
        ram_rows = [("Total", f"{g('ram', 'total_gb')} GB {kind}".strip()), ("Speed", f"{speed} MHz" if speed else "—"),
                    ("Slots used", f"{ram.get('sticks', len(mods))} of {ram.get('slots') or '?'}"
                     + ("  (dual-channel)" if ram.get("sticks") in (2, 4) else "  (single-channel)" if ram.get("sticks") == 1 else ""))]
        for m in mods:
            ram_rows.append((m.get("slot") or "Stick", f"{m.get('capacity_gb', '?')} GB  ·  {m.get('maker') or ''} {m.get('part') or ''}".strip()))
        board = r.raw.get("board") or {}
        makers = {"ASUSTeK COMPUTER INC.": "ASUS", "Micro-Star International Co., Ltd.": "MSI", "Gigabyte Technology Co., Ltd.": "Gigabyte",
                  "ASRock": "ASRock"}
        maker = makers.get(str(board.get("maker", "")).strip(), board.get("maker", ""))
        model = str(r.get("model", default="") or "")
        if not model or any(x in model for x in ("System manufacturer", "System Product", "To Be Filled", "Default string")):
            model = "Custom-built PC"
        board_rows = [("Motherboard", f"{maker} {board.get('product', '')}".strip() or "—"),
                      ("BIOS", f"{board.get('bios') or '—'}" + (f"  ({board['bios_date']})" if board.get("bios_date") else "")),
                      ("PC model", model)]
        disk_rows = [(d.get("name") or "Drive", f"{'NVMe SSD' if str(d.get('bus', '')).lower() == 'nvme' else d.get('media') or '?'}  ·  "
                      f"{d.get('size_gb', '?')} GB" + ("  ·  Windows" if d.get("system") else "")) for d in r.raw.get("disks") or []]
        disk_rows += [(f"Drive {v['drive']}", f"{v.get('free_gb')} GB free of {v.get('size_gb')} GB" + (f"  ({v['label']})" if v.get("label") else ""))
                      for v in r.raw.get("volumes") or []]
        hz = r.raw.get("display_hz") or {}
        mons = r.raw.get("monitors") or []
        disp_rows = [(f"Screen {i + 1}" if len(mons) > 1 else "Screen", f"{m.get('name') or 'Unknown'}" + (f"  ({m['maker']}, {m['year']})" if m.get("year") else ""))
                     for i, m in enumerate(mons)]
        if gpus and gpus[0].get("resolution"):
            disp_rows.append(("Resolution", gpus[0]["resolution"]))
        if hz.get("current"):
            disp_rows.append(("Refresh rate", f"{hz['current']} Hz" + (f" (screen supports {hz['max']} Hz)" if hz.get("max", 0) > hz["current"] else "")))
        os_rows = [("Edition", g("os", "caption").replace("Microsoft ", "")),
                   ("Version", f"{g('os', 'display_version', d='')} (build {g('os', 'build')}.{g('os', 'ubr', d='')})".strip()),
                   ("Type", g("os", "arch")), ("Installed", g("os", "installed")), ("Last restart", g("os", "booted")),
                   ("Power plan", r.power_plan), ("Game Mode", {True: "On", False: "Off", None: "Unknown"}[r.game_mode_on]),
                   ("Startup apps", str(r.raw.get("startup_apps", "—")))]
        net_rows = [(n.get("name") or "Adapter", f"{n.get('adapter')}  ·  {n.get('speed')}" + ("  ·  Wi-Fi" if n.get("wifi") else ""))
                    for n in r.raw.get("network") or []]
        out = [("Processor", "◆", cpu_rows), ("Graphics", "▣", gpu_rows or [("Model", "—")]), ("Memory", "▥", ram_rows),
               ("Motherboard", "▦", board_rows), ("Storage", "◫", disk_rows or [("Drives", "—")]),
               ("Display", "▭", disp_rows or [("Screen", "—")]), ("Windows", "⊞", os_rows), ("Network", "≋", net_rows or [("Adapters", "—")])]
        if r.is_laptop:
            b = r.raw.get("battery") or {}
            out.append(("Battery", "▯", [("Charge", f"{b.get('percent', '?')}%"), ("Power", "On battery" if r.on_battery else "Plugged in")]))
        return out

    def render(self, r: ScanResult) -> None:
        for w in self.body.winfo_children():
            w.destroy()
        self.status.configure(text=f"{short_cpu(r.get('cpu', 'name', default=''))}  ·  "
                                   f"{short_gpu(((r.get('gpus', default=[]) or [{}])[0]).get('name', ''))}  ·  "
                                   f"{r.get('ram', 'total_gb', default='?')} GB RAM", text_color=MUTED)
        row = 0
        if r.warnings or r.errors:
            box = card(self.body)
            box.grid(row=row, column=0, columnspan=2, sticky="ew", padx=4, pady=(0, 10))
            hdr = ctk.CTkFrame(box, fg_color="transparent")
            hdr.pack(fill="x", padx=18, pady=(14, 4))
            ctk.CTkLabel(hdr, text="Worth a look", font=ctk.CTkFont(size=16, weight="bold"), text_color=TEXT).pack(side="left")
            chip(hdr, f"{len(r.warnings) + len(r.errors)}", AMBER).pack(side="left", padx=8)
            for e in r.errors:
                self._warning_row(box, "✗", RED, e, "")
            for w in r.warnings:
                hint = {"power_plan": "Fix it in Tweaks", "game_mode": "Fix it in Tweaks",
                        "startup_apps": "See Startup apps in Tweaks", "launcher": "Use Game launcher"}.get(w.fix, w.fix)
                self._warning_row(box, "!" if w.severity == "warning" else "i", AMBER if w.severity == "warning" else ACCENT, w.message, hint)
            ctk.CTkFrame(box, height=10, fg_color="transparent").pack()
            row += 1
        for i, (title, icon, rows) in enumerate(self.sections(r)):
            c = card(self.body)
            c.grid(row=row + i // 2, column=i % 2, sticky="nsew", padx=4, pady=4)
            c.grid_columnconfigure(1, weight=1)
            hdr = ctk.CTkFrame(c, fg_color="transparent")
            hdr.grid(row=0, column=0, columnspan=2, sticky="w", padx=16, pady=(14, 6))
            ctk.CTkLabel(hdr, text=icon, width=28, height=28, corner_radius=8, fg_color=("#EDE9FE", "#221B45"), text_color=ACCENT,
                         font=ctk.CTkFont(size=14, weight="bold")).pack(side="left")
            ctk.CTkLabel(hdr, text=title, font=ctk.CTkFont(size=15, weight="bold"), text_color=TEXT).pack(side="left", padx=10)
            for j, (label, value) in enumerate(rows, start=1):
                ctk.CTkLabel(c, text=label, text_color=MUTED, anchor="w").grid(row=j, column=0, sticky="nw", padx=(18, 12), pady=2)
                ctk.CTkLabel(c, text=value, text_color=TEXT, anchor="w", justify="left", wraplength=230,
                             font=ctk.CTkFont(weight="bold")).grid(row=j, column=1, sticky="w", padx=(0, 16), pady=2)
            ctk.CTkFrame(c, height=10, width=1, fg_color="transparent").grid(row=99, column=0)

    def copy(self) -> None:
        r = self.app.scan
        if not r:
            return
        lines = []
        for title, _icon, rows in self.sections(r):
            lines.append(title.upper())
            lines += [f"  {a}: {b}" for a, b in rows]
        self.clipboard_clear()
        self.clipboard_append("\n".join(lines))
        self.copy_btn.configure(text="Copied ✓")
        self.after(1500, lambda: self.copy_btn.configure(text="Copy specs"))

    def _warning_row(self, box: Any, icon: str, color: str, text: str, hint: str) -> None:
        f = ctk.CTkFrame(box, fg_color="transparent")
        f.pack(fill="x", padx=18, pady=4)
        ctk.CTkLabel(f, text=icon, width=22, height=22, corner_radius=11, fg_color=color, text_color="white",
                     font=ctk.CTkFont(weight="bold")).pack(side="left", anchor="n")
        col = ctk.CTkFrame(f, fg_color="transparent")
        col.pack(side="left", fill="x", expand=True, padx=10)
        ctk.CTkLabel(col, text=text, justify="left", anchor="w", wraplength=820, text_color=TEXT).pack(anchor="w")
        if hint:
            ctk.CTkLabel(col, text="→ " + hint, text_color=MUTED, justify="left", anchor="w", wraplength=820).pack(anchor="w")


class HomePage(ctk.CTkFrame):
    """My PC: a dashboard built around this exact PC."""

    def __init__(self, master: Any, app: App, key: str) -> None:
        super().__init__(master, fg_color="transparent")
        self.app = app
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(0, weight=1)
        self.body = ctk.CTkScrollableFrame(self, fg_color="transparent")
        self.body.grid(row=0, column=0, sticky="nsew")
        self.body.grid_columnconfigure((0, 1, 2), weight=1, uniform="t")
        eng = app.engine
        if eng is None:
            heading(self.body, "My PC", app.backup_error or "FrameBoost isn't ready.").grid(row=0, column=0, columnspan=3, sticky="w")
            return
        ctk.CTkLabel(self.body, text="Reading your PC…", text_color=MUTED).grid(row=0, column=0, sticky="w", pady=20)

        def load() -> Any:
            scan = app.scan or run_scan(eng.ctx.runner, eng.ctx.registry, refresh_rates=eng.ctx.refresh_rates)
            from .pcprofile import build_profile
            prof = build_profile(scan)
            done = total = 0
            for tid in prof.recommended:
                try:
                    t = eng.get(tid)
                except StopIteration:
                    continue
                if t.available(eng.ctx):
                    if t.done_by_hand(eng.ctx):            # Windows locks it, but you did it in Settings
                        total += 1
                        done += 1
                    continue
                total += 1
                st = t.status(eng.ctx)
                done += bool(st.applied)
            return scan, prof, done, total
        app.in_background(load, self.render)

    def render(self, result: Any) -> None:
        for w in self.body.winfo_children():
            w.destroy()
        if isinstance(result, Exception):
            heading(self.body, "My PC", f"Couldn't read this PC: {result}").grid(row=0, column=0, columnspan=3, sticky="w")
            return
        scan, prof, done, total = result
        self.app.scan = scan
        # ---- hero
        hero = card(self.body, fg_color=("#EEF0FF", "#15132B"), border_color=("#D5D0FF", "#2C2560"))
        hero.grid(row=0, column=0, columnspan=3, sticky="ew", padx=4, pady=(0, 10))
        hero.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(hero, text="YOUR GAMING PC", text_color=ACCENT, font=ctk.CTkFont(size=11, weight="bold")).grid(
            row=0, column=0, sticky="w", padx=22, pady=(18, 0))
        ctk.CTkLabel(hero, text=f"{short_cpu(prof.cpu_name)}  +  {short_gpu(prof.gpu_name)}", text_color=TEXT,
                     font=ctk.CTkFont(size=26, weight="bold")).grid(row=1, column=0, sticky="w", padx=22, pady=(2, 8))
        chips = ctk.CTkFrame(hero, fg_color="transparent")
        chips.grid(row=2, column=0, sticky="w", padx=20)
        os_name = str(scan.get("os", "caption", default="") or "").replace("Microsoft ", "")
        vram = next((g.get("vram_gb") for g in scan.get("gpus", default=[]) or [] if g.get("vram_gb")), None)
        cores, threads = scan.get("cpu", "cores", default=None), scan.get("cpu", "threads", default=None)
        for text in (f"{cores} cores / {threads} threads" if cores else "", f"{vram:g} GB graphics memory" if vram else "",
                     f"{prof.ram_gb:g} GB RAM" if prof.ram_gb else "", os_name):
            if text:
                chip(chips, text, ("#DDD7FF", "#251F4A"), ("#3B2F99", "#C4B5FD"), 11).pack(side="left", padx=(0, 6))
        ctk.CTkLabel(hero, text=prof.headline, text_color=BODY, justify="left", anchor="w", wraplength=860).grid(
            row=3, column=0, sticky="w", padx=22, pady=(12, 18))
        # ---- three tiles
        warn = len(scan.warnings) + len(scan.errors)
        tiles = [("Tweaks for this PC", f"{done} of {total}", "picked for your PC are in place",
                  "Review tweaks", lambda: self._open_tweaks(), done / total if total else 1.0),
                 ("Worth a look", str(warn), "things in your setup holding games back" if warn else "nothing holding games back",
                  "See PC specs", lambda: self.app.show("scan"), None),
                 ("Clean system", "✦", "clear temp files, crash dumps and old caches", "Clean up", lambda: self.app.show("clean"), None)]
        for i, (title, big, sub, btn, cmd, prog) in enumerate(tiles):
            t = card(self.body)
            t.grid(row=1, column=i, sticky="nsew", padx=4, pady=4)
            ctk.CTkLabel(t, text=title.upper(), text_color=MUTED, font=ctk.CTkFont(size=11, weight="bold")).pack(anchor="w", padx=18, pady=(16, 0))
            col = (GREEN if prog is not None and prog >= 1 else TEXT) if prog is not None else (AMBER if title == "Worth a look" and warn else TEXT)
            ctk.CTkLabel(t, text=big, text_color=col, font=ctk.CTkFont(size=30, weight="bold")).pack(anchor="w", padx=18)
            ctk.CTkLabel(t, text=sub, text_color=MUTED, wraplength=250, justify="left").pack(anchor="w", padx=18)
            if prog is not None:
                bar = ctk.CTkProgressBar(t, height=8, progress_color=GREEN if prog >= 1 else ACCENT)
                bar.set(prog)
                bar.pack(fill="x", padx=18, pady=(10, 0))
            ghost_button(t, btn + "  →", cmd, 150).pack(anchor="w", padx=18, pady=(12, 16))
        # ---- advice
        ctk.CTkLabel(self.body, text="What actually helps on this PC", text_color=TEXT, font=ctk.CTkFont(size=18, weight="bold")).grid(
            row=2, column=0, columnspan=3, sticky="w", padx=6, pady=(16, 4))
        levels = {"do": ("DO THIS", GREEN), "upgrade": ("UPGRADE", ACCENT), "info": ("GOOD TO KNOW", ("#64748B", "#475569"))}
        for i, a in enumerate(prof.advice):
            c = card(self.body)
            c.grid(row=3 + i, column=0, columnspan=3, sticky="ew", padx=4, pady=3)
            c.grid_columnconfigure(1, weight=1)
            label, color = levels.get(a.level, levels["info"])
            chip(c, label, color).grid(row=0, column=0, sticky="nw", padx=(16, 10), pady=(15, 0))
            ctk.CTkLabel(c, text=a.title, text_color=TEXT, anchor="w", font=ctk.CTkFont(size=14, weight="bold")).grid(
                row=0, column=1, sticky="w", pady=(12, 0))
            desc = ctk.CTkLabel(c, text=a.text, text_color=BODY, anchor="w", justify="left", wraplength=700)
            desc.grid(row=1, column=1, sticky="w", pady=(2, 12))
            if a.page:
                ghost_button(c, "Open  →", lambda p=a.page: self.app.show(p), 90).grid(row=0, column=2, rowspan=2, padx=16)
        # ---- quick actions
        n = 3 + len(prof.advice)
        ctk.CTkLabel(self.body, text="Quick actions", text_color=TEXT, font=ctk.CTkFont(size=18, weight="bold")).grid(
            row=n, column=0, columnspan=3, sticky="w", padx=6, pady=(16, 4))
        acts = [("▶", "Set up Fortnite", "competitive settings + input-lag tweaks in one click", "tips"),
                ("⚡", "Lowest ping & delay", "one click: every lag tweak, full refresh rate, Fortnite settings, ping test", "lowlag"),
                ("◎", "Launch a game", "close background apps while you play, reopen after", "launcher")]
        for i, (icon, title, sub, page) in enumerate(acts):
            c = card(self.body)
            c.grid(row=n + 1, column=i, sticky="nsew", padx=4, pady=(4, 12))
            ctk.CTkLabel(c, text=icon, width=36, height=36, corner_radius=10, fg_color=("#EDE9FE", "#221B45"), text_color=ACCENT,
                         font=ctk.CTkFont(size=16, weight="bold")).pack(anchor="w", padx=18, pady=(16, 6))
            ctk.CTkLabel(c, text=title, text_color=TEXT, font=ctk.CTkFont(size=14, weight="bold")).pack(anchor="w", padx=18)
            ctk.CTkLabel(c, text=sub, text_color=MUTED, wraplength=250, justify="left").pack(anchor="w", padx=18)
            ctk.CTkButton(c, text="Go", width=70, height=30, command=lambda p=page: self.app.show(p)).pack(anchor="w", padx=18, pady=(10, 16))

    def _open_tweaks(self) -> None:
        self.app.show("tweaks")
        page = self.app.pages.get("tweaks")
        if page is not None:
            page.tab.set("For my PC")


class TweaksPage(ctk.CTkFrame):
    """All the tweaks, by category. Nothing is pre-ticked and nothing changes until Apply."""
    TABS = ["For my PC", "All"] + CATEGORIES + ["Startup apps"]

    # Tweaks that shorten the delay between your input and the screen (all reversible).
    LOW_LAG = {"power_plan": "the CPU stays at full speed instead of waking up from power saving",
               "game_mode": "Windows gives the game priority and holds back updates and notifications",
               "game_dvr": "no background recording competing with the game",
               "windowed_opt": "borderless/windowed games get the same low-delay path as fullscreen",
               "mouse_accel": "the same hand movement always moves your aim the same amount"}
    FEWER_INTERRUPTIONS = ["notifications_off", "gamebar_tips", "gamebar_controller", "sticky_keys", "filter_keys", "toggle_keys",
                           "narrator_shortcut", "language_hotkey", "welcome_experience", "finish_setup_nag", "tips_off"]

    def __init__(self, master: Any, app: App, key: str) -> None:
        super().__init__(master, fg_color="transparent")
        self.app = app
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(3, weight=1)
        self.checks: dict[str, ctk.BooleanVar] = {}
        self.choices: dict[str, ctk.StringVar] = {}
        self.rows: dict[str, ctk.CTkFrame] = {}
        self.statuses: dict[str, tuple[Any, str | None]] = {}
        self.recommended: list[str] = []
        self.startup: list[StartupAppTweak] = []
        self.startup_card: ctk.CTkFrame | None = None
        self.shown: list[Any] = []
        n = len(app.engine.tweaks) if app.engine else 0
        heading(self, "Tweaks", f"{n} free tweaks, each with what it does and what you'll actually notice. Nothing changes until you tick "
                "it and press Apply; every original setting is backed up first so each one can be undone. None of them touch Windows "
                "Defender, Windows Update, CPU security protections or anything anti-cheat software checks.").grid(row=0, column=0, sticky="w")
        bar = ctk.CTkFrame(self, fg_color="transparent")
        bar.grid(row=1, column=0, sticky="ew", pady=(12, 6))
        bar.grid_columnconfigure(0, weight=1)
        self.tab = ctk.CTkSegmentedButton(bar, values=self.TABS, command=lambda _v: self.refresh(), height=32)
        self.tab.set("For my PC")
        self.tab.grid(row=0, column=0, sticky="w")
        picks = ctk.CTkFrame(self, fg_color="transparent")
        picks.grid(row=2, column=0, sticky="ew", pady=(0, 6))
        picks.grid_columnconfigure(5, weight=1)
        ctk.CTkLabel(picks, text="Quick picks:", text_color=MUTED).grid(row=0, column=0, padx=(2, 8))
        for i, (text, fn) in enumerate((("★  Recommended for my PC", lambda: self.pick(self.recommended, "recommended")),
                                        ("◎  Lowest input lag", lambda: self.pick(list(self.LOW_LAG), "input-lag")),
                                        ("☾  Fewer interruptions", lambda: self.pick(self.FEWER_INTERRUPTIONS, "interruption")),
                                        ("Clear", self.clear)), start=1):
            ghost_button(picks, text, fn, {"Clear": 70}.get(text, 170)).grid(row=0, column=i, padx=(0, 6))
        self.search = ctk.CTkEntry(picks, placeholder_text="⌕  Search tweaks…", width=180, height=32)
        self.search.grid(row=0, column=6, sticky="e")
        self.search.bind("<KeyRelease>", lambda _e: self.refresh())
        self.list = ctk.CTkScrollableFrame(self, fg_color="transparent")
        self.list.grid(row=3, column=0, sticky="nsew", pady=(4, 8))
        self.list.grid_columnconfigure(0, weight=1)
        bottom = card(self)
        bottom.grid(row=4, column=0, sticky="ew")
        bottom.grid_columnconfigure(0, weight=1)
        self.summary = ctk.CTkLabel(bottom, text="", text_color=MUTED, justify="left", anchor="w", wraplength=680)
        self.summary.grid(row=0, column=0, sticky="w", padx=18, pady=12)
        self.apply_btn = ctk.CTkButton(bottom, text="Apply selected", width=170, height=40, command=self.apply,
                                       font=ctk.CTkFont(size=14, weight="bold"))
        self.apply_btn.grid(row=0, column=1, sticky="e", padx=12, pady=10)
        if app.engine is None:
            self.apply_btn.configure(state="disabled")
            self.summary.configure(text=app.backup_error or "", text_color=RED)
            return
        for t in app.engine.tweaks:                      # never pre-ticked; kept across tabs
            self.checks[t.id] = ctk.BooleanVar(value=False)
            if t.options:
                self.choices[t.id] = ctk.StringVar(value=t.options[t.default_option or next(iter(t.options))])
        self.summary.configure(text="Reading the current settings on this PC…")
        eng = app.engine

        def load() -> Any:
            eng.add(startup_tweaks(eng.ctx))
            scan = app.scan or run_scan(eng.ctx.runner, eng.ctx.registry, refresh_rates=eng.ctx.refresh_rates)
            from .pcprofile import build_profile
            every = eng.tweaks + [t for t in eng.extra if isinstance(t, StartupAppTweak)]
            statuses = {}
            for t in every:
                unavailable = t.available(eng.ctx)
                statuses[t.id] = (None if unavailable else t.status(eng.ctx), unavailable)
            return scan, build_profile(scan), statuses
        app.in_background(load, self.loaded)

    def loaded(self, result: Any) -> None:
        if isinstance(result, Exception):
            self.summary.configure(text=f"Couldn't read settings: {result}", text_color=RED)
            return
        scan, prof, self.statuses = result
        self.app.scan = scan
        ids = {t.id for t in self.app.engine.tweaks}
        self.recommended = [tid for tid in prof.recommended if tid in ids]
        self.cpu_gpu = f"{short_cpu(prof.cpu_name)} + {short_gpu(prof.gpu_name)}"
        self.startup = [t for t in self.app.engine.extra if isinstance(t, StartupAppTweak)]
        for t in self.startup:
            self.checks[t.id] = ctk.BooleanVar(value=False)
        self.update_summary()
        self.refresh()

    # ---- what's visible
    def visible(self) -> list[Tweak]:
        eng = self.app.engine
        mine = [t for t in eng.tweaks if not t.other_windows(eng.ctx)]     # Windows 10-only tweaks aren't shown on 11, and back
        q = self.search.get().strip().lower()
        if q:
            return [t for t in mine if q in f"{t.name} {t.brief} {t.category} {t.what_it_does}".lower()]
        tab = self.tab.get()
        if tab == "All":
            return mine
        if tab == "For my PC":
            return [t for t in (eng.get(tid) for tid in self.recommended) if not t.other_windows(eng.ctx)]
        return [t for t in mine if t.category == tab]

    def refresh(self) -> None:
        if not self.statuses:
            return
        for w in self.shown:
            w.grid_forget()
        self.shown = []
        row = 0
        q = self.search.get().strip()
        if self.tab.get() == "Startup apps" and not q:
            if self.startup_card is None:
                self.startup_card = self._startup_card(self.startup, self.statuses)
            self.startup_card.grid(row=0, column=0, sticky="ew", padx=2, pady=4)
            self.shown.append(self.startup_card)
            self.list._parent_canvas.yview_moveto(0)
            return
        if self.tab.get() == "For my PC" and not q:
            intro = getattr(self, "_intro", None) or self._intro_card()
            intro.grid(row=row, column=0, sticky="ew", padx=2, pady=(0, 6))
            self.shown.append(intro)
            row += 1
        items = self.visible()
        if not items:
            empty = getattr(self, "_empty", None)
            if empty is None:
                empty = self._empty = ctk.CTkLabel(self.list, text="No tweaks match.", text_color=MUTED)
            empty.grid(row=row, column=0, sticky="w", padx=8, pady=20)
            self.shown.append(empty)
        for t in items:
            r = self.rows.get(t.id) or self._row(t)
            r.grid(row=row, column=0, sticky="ew", padx=2, pady=3)
            self.shown.append(r)
            row += 1
        self.list._parent_canvas.yview_moveto(0)

    def _intro_card(self) -> ctk.CTkFrame:
        c = self._intro = card(self.list, fg_color=("#EEF0FF", "#15132B"), border_color=("#D5D0FF", "#2C2560"))
        ctk.CTkLabel(c, text=f"Picked for your {self.cpu_gpu}", text_color=TEXT, font=ctk.CTkFont(size=15, weight="bold")).pack(
            anchor="w", padx=18, pady=(14, 2))
        ctk.CTkLabel(c, text="These are the tweaks worth having on this PC: they keep the processor free for the game, stop background "
                     "recording and updates, and remove pop-ups and shortcuts that can interrupt a match. Press ★ Recommended for my PC "
                     "to tick them all, or tick just the ones you want. Honest note: most of them make games steadier and Windows "
                     "quieter rather than adding FPS; the labels on each one say what to expect.", text_color=BODY,
                     wraplength=820, justify="left").pack(anchor="w", padx=18, pady=(0, 14))
        return c

    def _row(self, t: Tweak) -> ctk.CTkFrame:
        eng = self.app.engine
        status, unavailable = self.statuses.get(t.id, (None, None))
        hand = t.done_by_hand(eng.ctx) if unavailable else None     # locked by Windows, but you did it in Settings
        c = card(self.list)
        c.grid_columnconfigure(1, weight=1)
        box = ctk.CTkCheckBox(c, text="", variable=self.checks[t.id], width=24, command=self.update_summary)
        box.grid(row=0, column=0, rowspan=2, padx=(16, 8), pady=(14, 0), sticky="nw")
        top = ctk.CTkFrame(c, fg_color="transparent")
        top.grid(row=0, column=1, sticky="ew", pady=(12, 0))
        dim = MUTED if unavailable and not hand else TEXT
        ctk.CTkLabel(top, text=t.name, text_color=dim, font=ctk.CTkFont(size=14, weight="bold")).pack(side="left")
        if t.effect:
            chip(top, t.effect.upper(), EFFECT_COLORS.get(t.effect, ("#E5E7EB", "#1F2633")),
                 EFFECT_TEXT.get(t.effect, ("#475569", "#9AA4B5"))).pack(side="left", padx=(10, 0))
        chip(top, t.risk.upper(), ("#DCFCE7", "#123524") if t.risk == "safe" else ("#FEF3C7", "#3A2A0B"),
             ("#166534", "#4ADE80") if t.risk == "safe" else ("#92400E", "#FBBF24")).pack(side="left", padx=(6, 0))
        when = {"restart": "RESTART", "sign out": "SIGN OUT", "immediately": "INSTANT"}
        tag = next((v for k, v in when.items() if k in t.note.lower()), None)
        if tag:
            chip(top, tag, ("#E5E7EB", "#1F2633"), ("#475569", "#9AA4B5")).pack(side="left", padx=(6, 0))
        if not t.reversible:
            chip(top, "CAN'T BE UNDONE", "transparent", AMBER).pack(side="left", padx=(6, 0))
        right = ctk.CTkFrame(c, fg_color="transparent", width=1, height=1)       # sized by what's packed in it
        right.grid(row=0, column=2, rowspan=2, sticky="ne", padx=(8, 14), pady=(12, 0))
        if eng.ctx.backup.has_backup(t.id):
            ctk.CTkButton(right, text="Undo", width=70, height=28, fg_color="transparent", border_width=1, border_color=RED,
                          text_color=RED, hover_color=("#F4DADA", "#2A1719"), command=lambda: self.undo(t)).pack(side="right")
        if t.options:
            ctk.CTkOptionMenu(right, values=list(t.options.values()), variable=self.choices[t.id], width=180, height=28).pack(
                side="right", padx=(0, 8))
        ctk.CTkLabel(c, text=t.brief or t.what_it_does, text_color=MUTED if unavailable and not hand else BODY, anchor="w", justify="left",
                     wraplength=640).grid(row=1, column=1, sticky="w", pady=(2, 0))
        foot = ctk.CTkFrame(c, fg_color="transparent")
        foot.grid(row=2, column=1, columnspan=2, sticky="ew", padx=(0, 14), pady=(2, 10))
        if hand:
            box.configure(state="disabled")
            state, col = f"✓ Done in Windows Settings  ·  {hand}", GREEN
        elif unavailable:
            box.configure(state="disabled")
            state, col = f"Not available on this PC: {unavailable}", AMBER
        elif status and status.applied:
            state, col = f"✓ Already in place  ·  {status.detail}", GREEN
        else:
            state, col = f"Now: {status.detail if status else 'unknown'}", MUTED
        ctk.CTkLabel(foot, text=state, text_color=col, anchor="w", justify="left", wraplength=640,
                     font=ctk.CTkFont(size=12)).pack(side="left")
        details = ctk.CTkLabel(c, text=t.what_it_does + (f"\n{t.note}" if t.note else ""), text_color=BODY, anchor="w",
                               justify="left", wraplength=760)
        def toggle(b: Any = None) -> None:
            if details.winfo_ismapped():
                details.grid_forget()
                link.configure(text="Details ▾")
            else:
                details.grid(row=3, column=1, columnspan=2, sticky="w", padx=(0, 16), pady=(0, 12))
                link.configure(text="Hide ▴")
        link = ctk.CTkButton(foot, text="Details ▾", width=70, height=22, fg_color="transparent", text_color=ACCENT,
                             hover_color=CARD_HOVER, font=ctk.CTkFont(size=12), command=toggle)
        link.pack(side="left", padx=(10, 0))
        self.rows[t.id] = c
        return c

    # ---- quick picks
    def pick(self, ids: list[str], what: str) -> None:
        if not self.statuses:
            return
        ticked = 0
        for tid in ids:
            status, unavailable = self.statuses.get(tid, (None, None))
            if tid in self.checks and not unavailable and not (status and status.applied) and not self.checks[tid].get():
                self.checks[tid].set(True)
                ticked += 1
        if "power_plan" in ids and "power_plan" in self.choices:
            self.choices["power_plan"].set(self.app.engine.get("power_plan").options["high"])
        self.update_summary()
        if not ticked:
            self.summary.configure(text=f"All the {what} tweaks are already in place (or ticked) on this PC.")

    def clear(self) -> None:
        for v in self.checks.values():
            v.set(False)
        self.update_summary()

    def _startup_card(self, items: list[StartupAppTweak], statuses: dict) -> ctk.CTkFrame:
        c = card(self.list)
        c.grid_columnconfigure(1, weight=1)
        ctk.CTkLabel(c, text="Startup apps", font=ctk.CTkFont(size=15, weight="bold")).grid(row=0, column=0, columnspan=4, sticky="w", padx=16, pady=(12, 0))
        ctk.CTkLabel(c, text="Tick apps you don't need to start with Windows. Fewer startup apps means more free memory and CPU "
                     "while you play. Nothing is deleted (it's the same switch as Task Manager's Startup tab) and you can still open "
                     "them yourself. Takes effect the next time you sign in.", wraplength=760, justify="left",
                     text_color=BODY).grid(row=1, column=0, columnspan=4, sticky="w", padx=16, pady=(4, 8))
        if not items:
            ctk.CTkLabel(c, text="No startup apps found.", text_color=MUTED).grid(row=2, column=0, sticky="w", padx=16, pady=(0, 12))
            return c
        eng = self.app.engine
        for i, t in enumerate(items, start=2):
            status, locked = statuses.get(t.id, (None, None))
            box = ctk.CTkCheckBox(c, text="", variable=self.checks[t.id], width=24, command=self.update_summary)
            box.grid(row=i, column=0, padx=(16, 4), pady=3, sticky="w")
            ctk.CTkLabel(c, text=t.entry.name, font=ctk.CTkFont(weight="bold"), anchor="w").grid(row=i, column=1, sticky="w")
            if locked:
                box.configure(state="disabled")
                text, col = locked.replace("kept on: ", "Kept on: "), AMBER
            else:
                text, col = (status.detail if status else "") + f"  ·  {t.entry.where}", MUTED
            ctk.CTkLabel(c, text=text, text_color=col, anchor="e").grid(row=i, column=2, sticky="e", padx=8)
            if eng.ctx.backup.has_backup(t.id):
                ctk.CTkButton(c, text="Undo", width=64, height=24, fg_color="transparent", border_width=1, border_color=RED,
                              text_color=RED, hover_color=("#F4DADA", "#2A1719"),
                              command=lambda t=t: self.undo(t)).grid(row=i, column=3, padx=(0, 16))
        ctk.CTkFrame(c, height=8, width=1, fg_color="transparent").grid(row=len(items) + 2, column=0, columnspan=4)
        return c

    def selected(self) -> dict[str, str | None]:
        out: dict[str, str | None] = {}
        for tid, var in self.checks.items():
            if var.get():
                t = self.app.engine.get(tid)
                label = self.choices[tid].get() if tid in self.choices else None
                out[tid] = next((k for k, v in t.options.items() if v == label), None) if label else None
        return out

    def update_summary(self) -> None:
        sel = self.selected()
        n = len(sel)
        if not n:
            done = sum(1 for s, u in self.statuses.values() if s and s.applied)
            self.summary.configure(text=f"Tick what you want, then press Apply selected.   {done} tweaks are already in place on this PC.",
                                   text_color=MUTED)
            return
        restart = any(any(k in self.app.engine.get(tid).note.lower() for k in ("restart", "sign out")) for tid in sel)
        self.summary.configure(text=f"{n} tweak{'s' if n != 1 else ''} selected." + ("  Some need a restart or sign-out to take effect."
                               if restart else ""), text_color=TEXT)

    def apply(self) -> None:
        sel = self.selected()
        if not sel:
            return self.app.alert("Nothing selected", "Tick at least one tweak first.")
        eng = self.app.engine
        lines = []
        for tid, opt in sel.items():
            t = eng.get(tid)
            lines.append(f"• {t.name}" + (f" ({t.options[opt]})" if opt else "") + f"  [{t.risk}]"
                         + ("  ⚠ can't be undone: deletes files" if not t.reversible else ""))
        if len(lines) > 18:
            lines = lines[:16] + [f"• …and {len(lines) - 16} more"]
        if not self.app.confirm("Apply these tweaks?", "\n".join(lines) + "\n\nFirst a System Restore point is made (this can take up "
                                "to a minute), then each original setting is saved so you can undo it.", ok="Apply"):
            return
        self.apply_btn.configure(state="disabled", text="Working…")
        self.summary.configure(text="Making a System Restore point and backing up settings…", text_color=MUTED)
        ask = lambda msg: self.app.ask_from_worker("No restore point", msg + "\n\nFrameBoost's own backup still lets you undo "  # noqa: E731
                                                   "every tweak. Continue without a new restore point?")
        self.app.in_background(lambda: eng.apply(sel, ask), self.applied)

    def applied(self, results: Any) -> None:
        if isinstance(results, Exception):
            self.app.alert("Something went wrong", str(results))
        else:
            results = self.app.check_display(results)
            ok = all(r.ok for r in results)
            bad = [r for r in results if not r.ok]
            lines = [("✓ " if r.ok else "✗ ") + f"{self.app.describe(r.tweak_id)}: {r.message}" for r in results]
            if len(lines) > 18:
                lines = [("✗ " + f"{self.app.describe(r.tweak_id)}: {r.message}") for r in bad] + \
                        [f"✓ {len(results) - len(bad)} tweaks applied."]
            self.app.alert("Done" if ok else "Finished with problems", "\n".join(lines) + "\n\nEvery change is listed in the Change log.")
        tab = self.tab.get()
        self.app.scan = None
        self.app.show("tweaks")
        self.app.pages["tweaks"].tab.set(tab)

    def undo(self, t: Tweak) -> None:
        if not self.app.confirm(f"Undo “{t.name}”?", "This puts the original settings back.", ok="Undo"):
            return
        self.app.in_background(lambda: self.app.engine.undo(t.id), self.app._after_undo)


class CleanPage(ctk.CTkFrame):
    """Clean system: measure junk, let the user tick what goes, delete only that."""

    def __init__(self, master: Any, app: App, key: str) -> None:
        super().__init__(master, fg_color="transparent")
        self.app = app
        self.vars: dict[str, ctk.BooleanVar] = {}
        self.sizes: dict[str, tuple[int, int]] = {}
        self.cats: list[Any] = []
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(2, weight=1)
        top = ctk.CTkFrame(self, fg_color="transparent")
        top.grid(row=0, column=0, sticky="ew")
        top.grid_columnconfigure(0, weight=1)
        heading(top, "Clean system", "Finds files Windows and your apps leave behind (temp files, crash dumps, old logs and caches) "
                "and deletes only the ones you tick. Files in use are skipped, and nothing outside these folders is ever touched."
                ).grid(row=0, column=0, sticky="w")
        self.rescan = ghost_button(top, "Measure again", self.measure, 130)
        self.rescan.grid(row=0, column=1, sticky="ne")
        note = card(self, fg_color=("#FFF7E6", "#1C1709"), border_color=("#F6DFAE", "#3A2E10"))
        note.grid(row=1, column=0, sticky="ew", pady=(12, 8))
        ctk.CTkLabel(note, text="Honest note: cleaning frees disk space and fixes slowdowns caused by a nearly full drive, but it doesn't "
                     "raise FPS by itself. Deleted files can't be brought back (they're junk Windows recreates when needed).",
                     text_color=BODY, wraplength=860, justify="left").pack(anchor="w", padx=16, pady=10)
        self.list = ctk.CTkScrollableFrame(self, fg_color="transparent")
        self.list.grid(row=2, column=0, sticky="nsew", pady=(0, 8))
        self.list.grid_columnconfigure(0, weight=1)
        bottom = card(self)
        bottom.grid(row=3, column=0, sticky="ew")
        bottom.grid_columnconfigure(0, weight=1)
        self.total = ctk.CTkLabel(bottom, text="", text_color=MUTED, font=ctk.CTkFont(size=14, weight="bold"), anchor="w")
        self.total.grid(row=0, column=0, sticky="w", padx=18, pady=12)
        self.clean_btn = ctk.CTkButton(bottom, text="Clean selected", width=170, height=40, command=self.clean,
                                       font=ctk.CTkFont(size=14, weight="bold"))
        self.clean_btn.grid(row=0, column=1, padx=12, pady=10)
        eng = app.engine
        if eng is None or eng.ctx.cleanup_categories is None:
            self.clean_btn.configure(state="disabled")
            self.total.configure(text=app.backup_error or "Cleaning isn't available here.", text_color=RED)
            return
        self.measure()

    def measure(self) -> None:
        from . import cleaner
        eng = self.app.engine
        self.clean_btn.configure(state="disabled")
        self.rescan.configure(state="disabled")
        self.total.configure(text="Measuring… (this can take a little while on a full drive)", text_color=MUTED)

        def work() -> Any:
            cats = eng.ctx.cleanup_categories()
            return cats, {c.id: cleaner.measure(eng.ctx, c) for c in cats}
        self.app.in_background(work, self.render)

    def render(self, result: Any) -> None:
        self.rescan.configure(state="normal")
        for w in self.list.winfo_children():
            w.destroy()
        if isinstance(result, Exception):
            self.total.configure(text=f"Couldn't measure: {result}", text_color=RED)
            return
        self.cats, self.sizes = result
        old = {k: v.get() for k, v in self.vars.items()}
        self.vars = {}
        grand = sum(b for _f, b in self.sizes.values())
        head = card(self.list, fg_color=("#EEF0FF", "#15132B"), border_color=("#D5D0FF", "#2C2560"))
        head.grid(row=0, column=0, sticky="ew", padx=2, pady=(0, 6))
        ctk.CTkLabel(head, text="FOUND ON THIS PC", text_color=ACCENT, font=ctk.CTkFont(size=11, weight="bold")).pack(anchor="w", padx=18, pady=(14, 0))
        ctk.CTkLabel(head, text=human_size(grand), text_color=TEXT, font=ctk.CTkFont(size=30, weight="bold")).pack(anchor="w", padx=18)
        ctk.CTkLabel(head, text=f"in {sum(f for f, _b in self.sizes.values()):,} files across {len(self.cats)} places", text_color=MUTED).pack(
            anchor="w", padx=18, pady=(0, 14))
        for i, c in enumerate(self.cats, start=1):
            files, size = self.sizes.get(c.id, (0, 0))
            var = ctk.BooleanVar(value=old.get(c.id, c.default_on) and size > 0)
            self.vars[c.id] = var
            r = card(self.list)
            r.grid(row=i, column=0, sticky="ew", padx=2, pady=3)
            r.grid_columnconfigure(1, weight=1)
            box = ctk.CTkCheckBox(r, text="", variable=var, width=24, command=self.update_total)
            box.grid(row=0, column=0, rowspan=3, padx=(16, 8), pady=14, sticky="nw")
            if size == 0:
                box.configure(state="disabled")
            ctk.CTkLabel(r, text=c.label, text_color=TEXT if size else MUTED, anchor="w", font=ctk.CTkFont(size=14, weight="bold")).grid(
                row=0, column=1, sticky="w", pady=(12, 0))
            ctk.CTkLabel(r, text=c.what, text_color=BODY, anchor="w", justify="left", wraplength=620).grid(row=1, column=1, sticky="w")
            if c.note:
                ctk.CTkLabel(r, text=c.note, text_color=AMBER, anchor="w", justify="left", wraplength=620, font=ctk.CTkFont(size=12)).grid(
                    row=2, column=1, sticky="w", pady=(2, 0))
            ctk.CTkFrame(r, height=8, fg_color="transparent").grid(row=3, column=1)
            side = ctk.CTkFrame(r, fg_color="transparent")
            side.grid(row=0, column=2, rowspan=3, sticky="e", padx=18)
            ctk.CTkLabel(side, text=human_size(size) if size else "Nothing to clean", text_color=TEXT if size else MUTED,
                         font=ctk.CTkFont(size=15, weight="bold")).pack(anchor="e")
            if files:
                ctk.CTkLabel(side, text=f"{files:,} file{'s' if files != 1 else ''}", text_color=MUTED,
                             font=ctk.CTkFont(size=12)).pack(anchor="e")
        self.update_total()

    def update_total(self) -> None:
        picked = [c for c in self.cats if self.vars.get(c.id) and self.vars[c.id].get()]
        size = sum(self.sizes.get(c.id, (0, 0))[1] for c in picked)
        self.total.configure(text=f"{human_size(size)} selected in {len(picked)} place{'s' if len(picked) != 1 else ''}" if picked
                             else "Tick what you want to clean.", text_color=TEXT if picked else MUTED)
        self.clean_btn.configure(state="normal" if picked else "disabled")

    def clean(self) -> None:
        from . import cleaner
        picked = [c for c in self.cats if self.vars[c.id].get()]
        if not picked:
            return
        lines = [f"• {c.label}  ({human_size(self.sizes.get(c.id, (0, 0))[1])})" for c in picked]
        if not self.app.confirm("Clean these?", "\n".join(lines) + "\n\nThese files are deleted for good (they're leftovers that "
                                "Windows and your apps make again when they need them). Files in use are skipped.", ok="Clean"):
            return
        self.clean_btn.configure(state="disabled", text="Cleaning…")
        eng = self.app.engine
        self.app.in_background(lambda: [cleaner.clean(eng.ctx, c) for c in picked], self.cleaned)

    def cleaned(self, results: Any) -> None:
        self.clean_btn.configure(text="Clean selected")
        if isinstance(results, Exception):
            self.app.alert("Cleaning failed", str(results))
        else:
            labels = {c.id: c.label for c in self.cats}
            freed = sum(r.bytes for r in results if r.ok)
            lines = [("✓ " if r.ok else "✗ ") + f"{labels.get(r.id, r.id)}: {r.message}" for r in results]
            self.app.alert(f"Freed {human_size(freed)}", "\n".join(lines) + "\n\nEvery deletion is listed in the Change log.")
        self.measure()


class LogPage(ctk.CTkFrame):
    def __init__(self, master: Any, app: App, key: str) -> None:
        super().__init__(master, fg_color="transparent")
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=1)
        top = ctk.CTkFrame(self, fg_color="transparent")
        top.grid(row=0, column=0, sticky="ew")
        top.grid_columnconfigure(0, weight=1)
        heading(top, "Change log", f"Every backup, change and undo, in plain text: {app.log_path}").grid(row=0, column=0, sticky="w")
        ctk.CTkButton(top, text="Open folder", width=120, command=lambda: open_folder(app.log_path.parent)).grid(row=0, column=1, sticky="ne")
        box = ctk.CTkTextbox(self, font=ctk.CTkFont(family="Consolas", size=12), wrap="none")
        box.grid(row=1, column=0, sticky="nsew", pady=(14, 0))
        try:
            lines = app.log_path.read_text(encoding="utf-8").splitlines()[-400:]
            box.insert("1.0", "\n".join(lines) or "Nothing logged yet.")
        except OSError:
            box.insert("1.0", "Nothing logged yet.")
        box.configure(state="disabled")
        box.see("end")
        box.xview_moveto(0)                       # start of the line, not the end of the longest one


class LauncherPage(ctk.CTkFrame):
    """Pick a game, choose which apps to close, and play. Everything is put back when the game closes."""

    def __init__(self, master: Any, app: App, key: str) -> None:
        super().__init__(master, fg_color="transparent")
        self.app, self.busy, self.session = app, False, None
        self.state_path = app.settings_path.parent / "launcher.json"
        self.state = gl.LauncherState.load(self.state_path)
        self.game = ctk.StringVar(value=self.state.games[0] if self.state.games else "")
        self.start_game = ctk.BooleanVar(value=True)
        self.priority = ctk.BooleanVar(value=True)
        self.gpu = ctk.BooleanVar(value=False)
        self.app_vars: dict[str, ctk.BooleanVar] = {}
        self.apps: list[gl.RunningApp] = []
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(3, weight=1)
        heading(self, "Game launcher", "Frees up your PC while you play: closes the apps you choose, gives the game High priority (never "
                "Realtime), and reopens everything when the game closes. Apps and games are started as you, not as administrator."
                ).grid(row=0, column=0, sticky="w")
        if self.state.pending_reopen:
            b = card(self)
            b.grid(row=1, column=0, sticky="ew", pady=(12, 0))
            names = ", ".join(a["name"] for a in self.state.pending_reopen)
            ctk.CTkLabel(b, text=f"FrameBoost closed {names} during your last game but didn't get to reopen them.",
                         wraplength=640, justify="left").pack(side="left", padx=16, pady=12)
            ctk.CTkButton(b, text="Reopen them", width=130, command=lambda: self._reopen_pending(b)).pack(side="right", padx=16)
        # game + options
        g = card(self)
        g.grid(row=2, column=0, sticky="ew", pady=12)
        g.grid_columnconfigure(1, weight=1)
        ctk.CTkLabel(g, text="GAME", text_color=MUTED, font=ctk.CTkFont(size=11, weight="bold")).grid(row=0, column=0, sticky="w", padx=16, pady=(12, 0))
        self.game_label = ctk.CTkLabel(g, text="", font=ctk.CTkFont(size=15, weight="bold"), anchor="w")
        self.game_label.grid(row=1, column=0, columnspan=2, sticky="w", padx=16)
        ctk.CTkButton(g, text="Choose game…", width=140, command=self.choose).grid(row=1, column=2, padx=16)
        opts = ctk.CTkFrame(g, fg_color="transparent")
        opts.grid(row=2, column=0, columnspan=3, sticky="w", padx=12, pady=(8, 12))
        ctk.CTkCheckBox(opts, text="Start the game for me (untick to start it yourself from Steam, Epic, Battle.net…)",
                        variable=self.start_game).pack(anchor="w", pady=2)
        ctk.CTkCheckBox(opts, text="Give the game High priority (never Realtime)", variable=self.priority).pack(anchor="w", pady=2)
        self.gpu_box = ctk.CTkCheckBox(opts, text="Use the high-performance GPU for this game (for PCs with two graphics chips; stays set, "
                                       "can be undone)", variable=self.gpu)
        self.gpu_box.pack(anchor="w", pady=2)
        # apps to close
        a = card(self)
        a.grid(row=3, column=0, sticky="nsew")
        a.grid_columnconfigure(0, weight=1)
        a.grid_rowconfigure(1, weight=1)
        top = ctk.CTkFrame(a, fg_color="transparent")
        top.grid(row=0, column=0, sticky="ew", padx=16, pady=(12, 4))
        ctk.CTkLabel(top, text="Close these apps while I play", font=ctk.CTkFont(size=15, weight="bold")).pack(side="left")
        ctk.CTkButton(top, text="Refresh", width=90, height=28, command=self.refresh).pack(side="right")
        self.app_list = ctk.CTkScrollableFrame(a, fg_color="transparent", height=180)
        self.app_list.grid(row=1, column=0, sticky="nsew", padx=8)
        self.app_list.grid_columnconfigure(1, weight=1)
        ctk.CTkLabel(a, text="Each app is asked to close; ones that don't respond within 4 seconds (like tray apps) are ended, so save your "
                     "work first. Windows, security software, anti-cheat and game launchers are never closed.", text_color=MUTED,
                     wraplength=760, justify="left").grid(row=2, column=0, sticky="w", padx=16, pady=(4, 12))
        # bottom
        bottom = ctk.CTkFrame(self, fg_color="transparent")
        bottom.grid(row=4, column=0, sticky="ew", pady=(10, 0))
        bottom.grid_columnconfigure(0, weight=1)
        self.status = ctk.CTkLabel(bottom, text="", text_color=MUTED, wraplength=640, justify="left", anchor="w")
        self.status.grid(row=0, column=0, sticky="w")
        self.go = ctk.CTkButton(bottom, text="Start", width=160, height=40, command=self.start)
        self.go.grid(row=0, column=1, sticky="e")
        self._show_game()
        self.refresh()

    def _show_game(self) -> None:
        path = self.game.get()
        if path:
            p = gl.PureWindowsPath(path)
            where = "\\".join(p.parts[-3:-1])
            self.game_label.configure(text=f"{p.name}    (…\\{where})")
        else:
            self.game_label.configure(text="No game chosen yet")
        if path and self.app.engine:
            t = gl.GpuPreferenceTweak(path)
            on = t.status(self.app.engine.ctx).applied
            self.gpu_box.configure(text="Use the high-performance GPU for this game" + (" ✓ already set" if on else
                                   " (for PCs with two graphics chips; stays set, can be undone)"))

    def choose(self) -> None:
        from tkinter import filedialog
        path = filedialog.askopenfilename(title="Choose the game's .exe", filetypes=[("Games", "*.exe")])
        if path:
            self.set_game(path.replace("/", "\\"))

    def set_game(self, path: str) -> None:
        self.game.set(path)
        self.state.games = [path] + [g for g in self.state.games if g.lower() != path.lower()][:7]
        self.state.save(self.state_path)
        self._show_game()

    def refresh(self) -> None:
        eng = self.app.engine
        if eng is None:
            return
        self.status.configure(text="Looking for running apps…")
        game = gl.PureWindowsPath(self.game.get()).stem.lower() if self.game.get() else ""
        self.app.in_background(lambda: gl.list_running(eng.ctx.runner, exclude={game} if game else set()), self._show_apps)

    def _show_apps(self, apps: Any) -> None:
        for w in self.app_list.winfo_children():
            w.destroy()
        if isinstance(apps, Exception):
            self.status.configure(text=f"Couldn't list apps: {apps}", text_color=RED)
            return
        self.apps, self.app_vars = apps, {}
        approved = {n.lower() for n in self.state.close_apps}
        for i, ap in enumerate(apps):
            var = ctk.BooleanVar(value=ap.name.lower() in approved and not ap.protected)
            self.app_vars[ap.name] = var
            box = ctk.CTkCheckBox(self.app_list, text="", variable=var, width=24)
            box.grid(row=i, column=0, padx=(8, 4), pady=2, sticky="w")
            ctk.CTkLabel(self.app_list, text=ap.name + (f"  ×{ap.count}" if ap.count > 1 else ""), anchor="w").grid(row=i, column=1, sticky="w")
            if ap.protected:
                box.configure(state="disabled")
                ctk.CTkLabel(self.app_list, text=f"Not closed: {ap.protected}", text_color=MUTED).grid(row=i, column=2, sticky="e", padx=8)
            else:
                ctk.CTkLabel(self.app_list, text=f"{ap.memory_mb:,} MB", text_color=MUTED).grid(row=i, column=2, sticky="e", padx=8)
        if getattr(self, "_result", None):
            text, color = self._result
            self._result = None
            self.status.configure(text=text, text_color=color)
        else:
            self.status.configure(text=f"{len(apps)} apps running. Tick the ones to close while you play.", text_color=MUTED)

    def start(self) -> None:
        if self.busy:
            if self.session:
                self.session.stop.set()
                self.status.configure(text="Stopping and putting things back…")
            return
        path, eng = self.game.get(), self.app.engine
        if eng is None:
            return self.app.alert("Not ready", self.app.backup_error or "FrameBoost isn't ready.")
        if not path:
            return self.app.alert("Choose a game first", "Press “Choose game…” and pick the game's .exe file.")
        close = [ap for ap in self.apps if self.app_vars.get(ap.name) and self.app_vars[ap.name].get() and not ap.protected]
        self.state.close_apps = sorted({ap.name for ap in close})
        self.state.save(self.state_path)
        lines = [f"Game: {gl.PureWindowsPath(path).name}" + (" (FrameBoost starts it)" if self.start_game.get() else " (you start it)")]
        lines.append("Close while playing: " + (", ".join(ap.name for ap in close) or "nothing"))
        if self.priority.get():
            lines.append("High priority for the game")
        if self.gpu.get():
            lines.append("High-performance GPU for this game (stays set; undo any time)")
        if not self.app.confirm("Start?", "\n".join(lines) + "\n\nEverything closed is reopened when the game closes.", ok="Start"):
            return
        plan = gl.SessionPlan(path, close, self.start_game.get(), self.priority.get())
        self.session = gl.Session(plan, eng.ctx.runner, self.state, self.state_path, eng.ctx.log,
                                  lambda text: self.app._jobs.put(lambda: self.status.configure(text=text, text_color=MUTED)))
        want_gpu = self.gpu.get()

        def work() -> str:
            gpu_note = ""
            if want_gpu:
                t = gl.GpuPreferenceTweak(path)
                eng.add([t])
                ask = lambda msg: self.app.ask_from_worker("No restore point", msg + "\n\nContinue without one?")  # noqa: E731
                [r] = eng.apply({t.id: None}, ask)
                gpu_note = "" if r.ok else f" (GPU choice: {r.message})"
            return self.session.run() + gpu_note

        self.busy = True
        self.go.configure(text="Stop & restore", fg_color=RED, hover_color="#B9443F")
        self.app.in_background(work, self._done)

    def _done(self, result: Any) -> None:
        self.busy = False
        self.go.configure(text="Start", fg_color=ACCENT, hover_color=("#36719F", "#144870"))
        self._show_game()
        self._result = (str(result), RED if isinstance(result, Exception) else GREEN)
        self.refresh()

    def _reopen_pending(self, banner: Any) -> None:
        names = gl.reopen_pending(self.app.engine.ctx.runner, self.state, self.state_path)
        banner.destroy()
        self.status.configure(text=f"Reopened {', '.join(names)}.")


class TargetPage(ctk.CTkFrame):
    """Pick a game and a target FPS; get the in-game settings, an FPS cap and driver tips for this PC."""

    def __init__(self, master: Any, app: App, key: str) -> None:
        super().__init__(master, fg_color="transparent")
        self.app = app
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(2, weight=1)
        heading(self, "Target FPS & tips", "Choose a game and the FPS you want. FrameBoost lists the in-game settings to use, how to "
                "lock your FPS at that number, and what to try if you're still short, matched to your graphics card. For Fortnite it "
                "can also write them into your settings file for you (backed up, with Undo). It never guesses FPS numbers.").grid(row=0, column=0, sticky="w")
        bar = ctk.CTkFrame(self, fg_color="transparent")
        bar.grid(row=1, column=0, sticky="ew", pady=12)
        self.hz = self._screen_hz()
        names = [g.name for g in tips.GAMES]
        self.game = ctk.StringVar(value=names[0])
        targets = sorted({60, 120, 144, 165, 240, 360} | ({self.hz} if self.hz else set()))
        default = self.hz if self.hz and self.hz >= 60 else 144
        targets.append(tips.UNLIMITED)                   # no limit: the highest there is
        self.target = ctk.StringVar(value=self._label(default))
        ctk.CTkLabel(bar, text="Game").pack(side="left", padx=(0, 8))
        ctk.CTkOptionMenu(bar, values=names, variable=self.game, width=190, command=lambda _: self.render()).pack(side="left")
        ctk.CTkLabel(bar, text="Target").pack(side="left", padx=(20, 8))
        ctk.CTkOptionMenu(bar, values=[self._label(t) for t in targets], variable=self.target, width=210,
                          command=lambda _: self.render()).pack(side="left")
        self.body = ctk.CTkScrollableFrame(self, fg_color="transparent")
        self.body.grid(row=2, column=0, sticky="nsew")
        self.body.grid_columnconfigure(0, weight=1)
        self.render()

    def _label(self, fps: int) -> str:
        if fps == tips.UNLIMITED:
            return "Unlimited (max FPS)"
        return f"{fps} FPS" + ("  (your screen)" if fps == self.hz else "")

    def _screen_hz(self) -> int | None:
        r = self.app.scan
        if not r:
            return None
        hz = (r.raw.get("display_hz") or {}).get("current")
        gpus = r.get("gpus", default=[]) or []
        return hz or (gpus[0].get("refresh_hz") if gpus else None)

    def _gpu(self) -> tuple[str, int | None]:
        r = self.app.scan
        if not r:
            return "", None
        from .scan import _is_basic_adapter, _is_virtual_adapter
        gpus = [g.get("name") or "" for g in r.get("gpus", default=[]) or []]
        real = [n for n in gpus if not _is_virtual_adapter(n) and not _is_basic_adapter(n)]
        best = max(real, key=lambda n: tips.gpu_info(n).tier, default="")
        return best, r.get("cpu", "threads")

    def render(self) -> None:
        for w in self.body.winfo_children():
            w.destroy()
        g = next(x for x in tips.GAMES if x.name == self.game.get())
        first = self.target.get().split()[0]
        target = int(first) if first.isdigit() else tips.UNLIMITED
        gpu, threads = self._gpu()
        p = tips.make_plan(g.key, target, gpu, self.hz, threads if isinstance(threads, int) else None)
        row = 0

        def block(title: str) -> ctk.CTkFrame:
            nonlocal row
            c = card(self.body)
            c.grid(row=row, column=0, sticky="ew", padx=2, pady=5)
            c.grid_columnconfigure(1, weight=1)
            ctk.CTkLabel(c, text=title, font=ctk.CTkFont(size=15, weight="bold")).grid(row=0, column=0, columnspan=3, sticky="w", padx=16, pady=(12, 4))
            row += 1
            return c

        def para(c: Any, r: int, text: str, color: Any = ("#2A303A", "#C5CCD6"), bullet: str = "") -> None:
            ctk.CTkLabel(c, text=(bullet + " " if bullet else "") + text, text_color=color, justify="left", anchor="w",
                         wraplength=800).grid(row=r, column=0, columnspan=3, sticky="w", padx=16, pady=1)

        if not self.app.scan:
            c = block("Run the System scan first")
            para(c, 1, "Without a scan, FrameBoost doesn't know your graphics card or screen, so this advice is generic.", AMBER)
            ctk.CTkFrame(c, height=8, fg_color="transparent").grid(row=9, column=0)
        if p.warnings:
            c = block("Your PC")
            for i, w in enumerate(p.warnings, start=1):
                para(c, i, w, bullet="•")
            ctk.CTkFrame(c, height=8, fg_color="transparent").grid(row=99, column=0)
        if g.key == "fortnite":
            self._one_click_card(block(f"One-click Fortnite setup for {'max FPS' if not target else f'{target} FPS'}"), p, target)
        c = block(f"Settings for {g.name}  ·  {'speed first' if p.preset == 'competitive' else 'balanced'}")
        para(c, 1, f"{p.reason}  Where: {g.where}.", MUTED)
        for i, (name, value, note) in enumerate(p.settings, start=2):
            ctk.CTkLabel(c, text=name, anchor="w").grid(row=i, column=0, sticky="w", padx=(16, 12), pady=2)
            ctk.CTkLabel(c, text=value, anchor="w", justify="left", wraplength=230,
                         font=ctk.CTkFont(weight="bold")).grid(row=i, column=1, sticky="w", pady=2)
            if note:
                ctk.CTkLabel(c, text=note, anchor="w", text_color=MUTED, wraplength=360, justify="left").grid(row=i, column=2, sticky="w", padx=(8, 16))
        ctk.CTkFrame(c, height=8, fg_color="transparent").grid(row=99, column=0)
        c = block("Lowest input lag")
        for i, line in enumerate(tips.LOW_LAG.get(g.key, []) + tips.LOW_LAG_GENERAL, start=1):
            para(c, i, line, bullet="•")
        ctk.CTkFrame(c, height=8, fg_color="transparent").grid(row=99, column=0)
        if g.key == "fortnite":
            self._fortnite_card(block("Apply to Fortnite's settings file"), p)
        if target == tips.UNLIMITED:
            c = block("Turn the FPS limit off")
            para(c, 1, p.cap)
            para(c, 2, "If FPS jumps around a lot, a cap just under your screen's refresh rate usually feels smoother.", MUTED)
        else:
            c = block(f"Lock your FPS at {p.cap_fps or target}")
            para(c, 1, p.cap)
            para(c, 2, "A steady cap feels smoother than FPS that jumps around, and your graphics card runs cooler.", MUTED)
        ctk.CTkFrame(c, height=8, fg_color="transparent").grid(row=99, column=0)
        c = block(f"Still short of {target} FPS? Try these, in order" if target else "Want even more FPS? Try these, in order")
        for i, step in enumerate(p.still_short, start=1):
            para(c, i, step, bullet=f"{i}.")
        ctk.CTkFrame(c, height=8, fg_color="transparent").grid(row=99, column=0)
        if p.driver:
            vendor = tips.gpu_info(gpu).vendor if gpu else "NVIDIA"
            c = block(f"{vendor if vendor != 'Unknown' else 'Graphics'} driver settings")
            for i, d in enumerate(p.driver, start=1):
                para(c, i, d, bullet="•")
            links = {"NVIDIA": "https://www.nvidia.com/en-us/software/nvidia-app/", "AMD": "https://www.amd.com/en/support/download/drivers.html",
                     "Intel": "https://www.intel.com/content/www/us/en/download/785597/intel-arc-iris-xe-graphics-windows.html"}
            if vendor in links:
                import webbrowser
                ctk.CTkButton(c, text=f"Open the {vendor} driver page", width=220,
                              command=lambda u=links[vendor]: webbrowser.open(u)).grid(row=50, column=0, columnspan=3, sticky="w", padx=16, pady=(8, 12))


    # ------------------------------------------------------------------ Fortnite's GameUserSettings.ini
    def _one_click_card(self, c: Any, p: Any, target: int) -> None:
        def text(r: int, t: str, color: Any = ("#2A303A", "#C5CCD6"), pad: int = 16) -> None:
            ctk.CTkLabel(c, text=t, text_color=color, justify="left", anchor="w", wraplength=780).grid(
                row=r, column=0, columnspan=3, sticky="w", padx=pad, pady=1)
        text(1, "Does everything FrameBoost can, in one go: writes the settings below into Fortnite's settings file (FPS limit "
                f"{'Unlimited' if not p.cap_fps else p.cap_fps}, Performance mode, V-Sync off) and applies the input-lag tweaks. "
                "It shows the full list and asks first; everything is backed up and can be undone.")
        ctk.CTkButton(c, text=f"Set up Fortnite for {'max FPS' if not target else f'{target} FPS'}", width=260, height=36,
                      state="normal" if self.app.engine else "disabled",
                      command=lambda: self._one_click(p)).grid(row=2, column=0, columnspan=3, sticky="w", padx=16, pady=(10, 8))
        text(3, "Then do these yourself (FrameBoost can't change them):", pad=16)
        steps = ["Close and reopen Fortnite.",
                 "In Fortnite: NVIDIA Reflex Low Latency → On + Boost. Settings → Display → Show FPS → On, to see your real FPS.",
                 "NVIDIA Control Panel → Manage 3D settings: Max Frame Rate → Off, Vertical sync → Off, "
                 "Power management mode → Prefer maximum performance.",
                 "Still short? Lower 3D Resolution to 85–90% in Fortnite.",
                 "Is your RAM rated faster than it runs (see System scan)? Switch on XMP/EXPO in the BIOS.",
                 "Before you play: Game launcher → pick Fortnite, so background apps are closed while you play."]
        for i, st in enumerate(steps, start=4):
            text(i, f"{i - 3}. {st}", pad=28)
        text(20, "If the FPS counter sits at one exact number, something is still capping it (V-Sync, or your screen's refresh "
                 "rate). If it moves around below your target, that's as fast as this PC runs Fortnite.", MUTED)
        ctk.CTkFrame(c, height=8, fg_color="transparent").grid(row=99, column=0)

    def _one_click(self, p: Any) -> None:
        path = self._fortnite_path()
        if path is None:
            return self.app.alert("Fortnite's settings file wasn't found", "Start Fortnite once (it creates the file), close it, "
                                  "then try again. Or use Choose file… in the Fortnite settings card below.")
        eng = self.app.engine
        ft = fortnite.FortniteSettingsTweak(path, fortnite.wanted_values(p.preset, p.cap_fps))

        def work() -> Any:
            changes = ft.preview()
            todo = []
            for tid in TweaksPage.LOW_LAG:
                t = eng.get(tid)
                if not t.available(eng.ctx) and not t.status(eng.ctx).applied:
                    todo.append(t)
            if not changes and not todo:
                return "nothing"
            lines = []
            if changes:
                lines.append("Fortnite's settings file:")
                lines += [f"   • {n}: {a} → {b}" for n, a, b in changes]
            if todo:
                lines.append("Windows tweaks:")
                lines += [f"   • {t.name}" for t in todo]
            if not self.app.ask_from_worker("Set up Fortnite?", "\n".join(lines) + "\n\nClose Fortnite first. A System Restore "
                                            "point is made first if this session hasn't made one, and every original setting "
                                            "is saved so you can undo it."):
                return None
            selected: dict[str, str | None] = {t.id: ("high" if t.id == "power_plan" else None) for t in todo}
            if changes:
                eng.add([ft])
                selected[ft.id] = None
            ask = lambda msg: self.app.ask_from_worker("No restore point", msg + "\n\nFrameBoost's own backup still lets "  # noqa: E731
                                                       "you undo everything. Continue without a new restore point?")
            return eng.apply(selected, ask)

        def done(result: Any) -> None:
            if isinstance(result, Exception):
                self.app.alert("Something went wrong", str(result))
            elif result == "nothing":
                self.app.alert("Already set up", "Fortnite's settings file and the input-lag tweaks are already set. "
                               "Now do the steps in the list yourself.")
            elif result:
                ok = all(r.ok for r in result)
                self.app.alert("Fortnite is set up" if ok else "Finished with problems",
                               "\n".join(("✓ " if r.ok else "✗ ") + f"{self.app.describe(r.tweak_id)}: {r.message}" for r in result)
                               + "\n\nNow do the steps in the list yourself, then start Fortnite.")
            self.render()
        self.app.in_background(work, done)

    def _fortnite_path(self) -> Path | None:
        return self.app.fortnite_path()

    def _fortnite_card(self, c: Any, p: Any) -> None:
        def text(r: int, t: str, color: Any = ("#2A303A", "#C5CCD6"), **kw: Any) -> None:
            ctk.CTkLabel(c, text=t, text_color=color, justify="left", anchor="w", wraplength=800, **kw).grid(
                row=r, column=0, columnspan=3, sticky="w", padx=16, pady=1)

        path = self._fortnite_path()
        busy = self.app.engine is None
        if path is None:
            text(1, "Fortnite's settings file wasn't found on this PC. Start Fortnite once (it creates the file), or "
                    "choose it yourself: it's called GameUserSettings.ini, in "
                    "%LOCALAPPDATA%\\FortniteGame\\Saved\\Config\\WindowsClient.", AMBER)
        else:
            text(1, f"File: {path}", MUTED)
            values = fortnite.wanted_values(p.preset, p.cap_fps)
            tweak = fortnite.FortniteSettingsTweak(path, values)
            try:
                changes = tweak.preview()
            except OSError as exc:
                changes, busy = [], True
                text(2, f"Couldn't read it: {exc}", RED)
            if changes:
                text(2, "FrameBoost would change these (everything else in the file stays as it is):")
                for i, (name, now, after) in enumerate(changes, start=3):
                    ctk.CTkLabel(c, text=name, anchor="w").grid(row=i, column=0, sticky="w", padx=(28, 12), pady=1)
                    ctk.CTkLabel(c, text=f"{now}  →  {after}", anchor="w", font=ctk.CTkFont(weight="bold")).grid(
                        row=i, column=1, columnspan=2, sticky="w", pady=1)
            elif not busy:
                text(2, "✓ Your Fortnite settings already match these.", GREEN)
            text(40, "Fortnite must be closed. Changes your file only (not Fortnite's program files), so Easy Anti-Cheat "
                     "isn't involved. Set Anti-Aliasing/DLSS, Nanite and NVIDIA Reflex in the game itself. "
                     + ("Rendering Mode is switched to Performance (takes effect when Fortnite starts)."
                        if any(n.startswith("Rendering mode") for n, _, _ in changes) else ""), MUTED)
        row = ctk.CTkFrame(c, fg_color="transparent")
        row.grid(row=50, column=0, columnspan=3, sticky="w", padx=16, pady=(10, 4))
        if path is not None and changes:
            ctk.CTkButton(row, text="Apply to Fortnite", width=170,
                          command=lambda: self._fortnite_apply(fortnite.FortniteSettingsTweak(path, values), changes)
                          ).pack(side="left", padx=(0, 8))
        if self.app.engine and self.app.engine.ctx.backup.entries_for(fortnite.TWEAK_ID):
            ctk.CTkButton(row, text="Undo Fortnite changes", width=180, fg_color="transparent", border_width=1,
                          text_color=("#1B1F27", "#DCE1E8"), command=self._fortnite_undo).pack(side="left", padx=(0, 8))
        ctk.CTkButton(row, text="Choose file…", width=120, fg_color="transparent", border_width=1,
                      text_color=("#1B1F27", "#DCE1E8"), command=self._fortnite_choose).pack(side="left")
        text(60, "Your other PCs: save these settings to a profile file, copy it over (USB stick, cloud drive, Discord), "
                 "then open FrameBoost there and load it. It's applied the same way: backed up, with Undo.", MUTED)
        row2 = ctk.CTkFrame(c, fg_color="transparent")
        row2.grid(row=61, column=0, columnspan=3, sticky="w", padx=16, pady=(6, 14))
        ctk.CTkButton(row2, text="Save profile for other PCs…", width=210, state="normal" if path else "disabled",
                      command=lambda: self._fortnite_export(path)).pack(side="left", padx=(0, 8))
        ctk.CTkButton(row2, text="Load a profile…", width=150, state="normal" if path else "disabled",
                      command=lambda: self._fortnite_import(path)).pack(side="left")

    def _fortnite_choose(self) -> None:
        if self.app.demo:
            return self.app.alert("Demo mode", "Demo mode uses a pretend Fortnite file and never opens real files.")
        from tkinter import filedialog
        f = filedialog.askopenfilename(title="Choose Fortnite's GameUserSettings.ini",
                                       filetypes=[("Fortnite settings", "GameUserSettings.ini"), ("Settings files", "*.ini")])
        if not f:
            return
        if not fortnite.read_values(Path(f).read_bytes()):
            return self.app.alert("Not a Fortnite settings file", "That file has no Fortnite graphics settings in it. "
                                  "Pick GameUserSettings.ini from FortniteGame\\Saved\\Config\\WindowsClient.")
        self.app.settings["fortnite_ini"] = f
        updater.save_settings(self.app.settings_path, self.app.settings)
        self.render()

    def _fortnite_apply(self, tweak: Any, changes: list[tuple[str, str, str]], title: str = "Change Fortnite's settings?") -> None:
        lines = "\n".join(f"• {n}: {a}  →  {b}" for n, a, b in changes)
        if not self.app.confirm(title, f"{lines}\n\nClose Fortnite first. The current values are saved so "
                                "you can undo this. A System Restore point is made first if this session hasn't made one.",
                                ok="Apply"):
            return
        eng = self.app.engine
        eng.add([tweak])
        ask = lambda msg: self.app.ask_from_worker("No restore point", msg + "\n\nFrameBoost's own backup still lets you "  # noqa: E731
                                                   "undo this. Continue without a new restore point?")
        self.app.in_background(lambda: eng.apply({tweak.id: None}, ask), self._fortnite_done)

    def _fortnite_done(self, results: Any) -> None:
        if isinstance(results, Exception):
            self.app.alert("Something went wrong", str(results))
        else:
            for r in results:
                self.app.alert("Done" if r.ok else "Not changed", ("✓ " if r.ok else "✗ ") + r.message)
        self.render()

    def _fortnite_undo(self) -> None:
        if not self.app.confirm("Undo Fortnite changes?", "This puts back the Fortnite settings FrameBoost changed. "
                                "Anything you changed in Fortnite since is kept. Close Fortnite first.", ok="Undo"):
            return

        def done(results: Any) -> None:
            if isinstance(results, Exception):
                self.app.alert("Undo failed", str(results))
            else:
                self.app.alert("Undo finished", "\n".join(("✓ " if r.ok else "✗ ") + r.message for r in results))
            self.render()
        self.app.in_background(lambda: self.app.engine.undo(fortnite.TWEAK_ID), done)

    def _fortnite_export(self, path: Path | None) -> None:
        from tkinter import filedialog
        f = filedialog.asksaveasfilename(title="Save Fortnite profile", defaultextension=".json",
                                         initialfile="FrameBoost-Fortnite-profile.json", filetypes=[("FrameBoost profile", "*.json")])
        if not f or path is None:
            return
        try:
            n = fortnite.export_profile(path, Path(f))
        except (OSError, ValueError) as exc:
            return self.app.alert("Couldn't save the profile", str(exc))
        self.app.engine.ctx.log.info("EXPORT  Fortnite profile (%d settings) -> %s", n, f)
        self.app.alert("Profile saved", f"Saved {n} Fortnite settings to\n{f}\n\nOn your other PC: copy this file over, open "
                       "FrameBoost → Target FPS & tips → Fortnite, and press Load a profile.")

    def _fortnite_import(self, path: Path | None) -> None:
        from tkinter import filedialog
        f = filedialog.askopenfilename(title="Load a Fortnite profile", filetypes=[("FrameBoost profile", "*.json")])
        if not f or path is None:
            return
        try:
            tweak = fortnite.FortniteSettingsTweak(path, fortnite.load_profile(Path(f)))
            changes = tweak.preview()
        except (OSError, ValueError) as exc:
            return self.app.alert("Couldn't load the profile", str(exc))
        if not changes:
            return self.app.alert("Nothing to change", "This PC's Fortnite settings already match that profile.")
        self._fortnite_apply(tweak, changes, title="Apply this profile to Fortnite?")


class LagPage(ctk.CTkFrame):
    """Lowest ping & delay: one click does every change a program can make, then measures and lists what's left."""

    def __init__(self, master: Any, app: App, key: str) -> None:
        super().__init__(master, fg_color="transparent")
        self.app, self.plan, self.nvidia = app, None, False
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(2, weight=1)
        heading(self, "Lowest ping & delay", "Zero ping and zero delay aren't physically possible: ping is mostly the distance to the "
                "game's server, and your mouse, PC and screen each take a few milliseconds. One click below does everything a "
                "program can safely do to get as close as your PC and internet allow, then tests your connection and tells you "
                "what only you can do. Every change is backed up and can be undone.").grid(row=0, column=0, sticky="w")
        hero = card(self, fg_color=("#EEF0FF", "#15132B"), border_color=("#D5D0FF", "#2C2560"))
        hero.grid(row=1, column=0, sticky="ew", pady=(14, 8))
        hero.grid_columnconfigure(0, weight=1)
        self.big = ctk.CTkLabel(hero, text="Checking this PC…", text_color=TEXT, font=ctk.CTkFont(size=20, weight="bold"), anchor="w")
        self.big.grid(row=0, column=0, sticky="w", padx=22, pady=(18, 0))
        self.sub = ctk.CTkLabel(hero, text="", text_color=BODY, anchor="w", justify="left", wraplength=640)
        self.sub.grid(row=1, column=0, sticky="w", padx=22, pady=(2, 18))
        self.button = ctk.CTkButton(hero, text="⚡  Make it happen", width=210, height=48, state="disabled",
                                    font=ctk.CTkFont(size=16, weight="bold"), command=self.go)
        self.button.grid(row=0, column=1, rowspan=2, padx=22)
        self.body = ctk.CTkScrollableFrame(self, fg_color="transparent")
        self.body.grid(row=2, column=0, sticky="nsew")
        self.body.grid_columnconfigure((0, 1, 2, 3), weight=1, uniform="s")
        if app.engine is None:
            self.big.configure(text="FrameBoost isn't ready")
            self.sub.configure(text=app.backup_error or "", text_color=RED)
            return
        self.load()

    def load(self) -> None:
        from .lowlag import make_plan
        eng, path = self.app.engine, self.app.fortnite_path()

        def work() -> Any:
            scan = self.app.scan or run_scan(eng.ctx.runner, eng.ctx.registry, refresh_rates=eng.ctx.refresh_rates)
            from .pcprofile import build_profile
            return scan, "nvidia" in build_profile(scan).gpu_name.lower(), make_plan(eng, path)
        self.app.in_background(work, self.loaded)

    def loaded(self, result: Any) -> None:
        if isinstance(result, Exception):
            self.big.configure(text="Couldn't read this PC")
            self.sub.configure(text=str(result), text_color=RED)
            return
        self.app.scan, self.nvidia, self.plan = result
        n = self.plan.todo
        if n:
            self.big.configure(text=f"{n} change{'s' if n != 1 else ''} to make on this PC")
            self.sub.configure(text="You'll see the full list and confirm it first. A System Restore point is made before anything "
                               "changes. Close Fortnite before you start.")
            self.button.configure(state="normal", text="⚡  Make it happen")
        else:
            self.big.configure(text="Everything a program can do is done ✓")
            self.sub.configure(text="All the changes below are in place. Test your connection to see your ping, and do the steps "
                               "only you can do.")
            self.button.configure(state="normal", text="≋  Test my ping")
        self.render()

    def render(self) -> None:
        for w in self.body.winfo_children():
            w.destroy()
        row = 0
        report = self.app.network
        if report is not None:
            row = self._results(report, row)
        ctk.CTkLabel(self.body, text="What one click does", text_color=TEXT, font=ctk.CTkFont(size=18, weight="bold")).grid(
            row=row, column=0, columnspan=4, sticky="w", padx=6, pady=(4, 4))
        row += 1
        icons = {"done": ("✓", GREEN, "Already done"), "todo": ("●", ACCENT, "Will change"), "skip": ("–", ("#64748B", "#475569"), "Not on this PC")}
        for st in self.plan.steps:
            icon, color, word = icons[st.state]
            c = card(self.body)
            c.grid(row=row, column=0, columnspan=4, sticky="ew", padx=4, pady=3)
            c.grid_columnconfigure(1, weight=1)
            ctk.CTkLabel(c, text=icon, width=22, text_color=color,
                         font=ctk.CTkFont(size=18, weight="bold")).grid(row=0, column=0, rowspan=2, padx=(18, 12), pady=10, sticky="n")
            ctk.CTkLabel(c, text=st.label, text_color=TEXT if st.state != "skip" else MUTED, anchor="w",
                         font=ctk.CTkFont(size=14, weight="bold")).grid(row=0, column=1, sticky="w", pady=(10, 0))
            ctk.CTkLabel(c, text=st.why[0].upper() + st.why[1:] + ".", text_color=BODY if st.state != "skip" else MUTED, anchor="w",
                         justify="left", wraplength=620).grid(row=1, column=1, sticky="w", pady=(0, 10))
            side = ctk.CTkFrame(c, fg_color="transparent", width=1, height=1)
            side.grid(row=0, column=2, rowspan=2, sticky="e", padx=16)
            ctk.CTkLabel(side, text=word.upper(), text_color=color, font=ctk.CTkFont(size=11, weight="bold")).pack(anchor="e")
            ctk.CTkLabel(side, text=st.detail, text_color=MUTED, font=ctk.CTkFont(size=12), wraplength=260,
                         justify="right").pack(anchor="e")
            row += 1
        if report is None:
            row = self._manual(row, None)

    def _results(self, report: Any, row: int) -> int:
        ctk.CTkLabel(self.body, text="Your connection now", text_color=TEXT, font=ctk.CTkFont(size=18, weight="bold")).grid(
            row=row, column=0, columnspan=4, sticky="w", padx=6, pady=(0, 4))
        row += 1
        r, i = report.router, report.internet
        tiles = [("To your router", f"{r.avg:g} ms" if r and r.avg is not None else "—", "Wi-Fi" if report.connection.wifi else "Cable",
                  (r.avg or 0) <= 3 if r and r.avg is not None else None),
                 ("To the internet", f"{i.avg:g} ms" if i and i.avg is not None else "—", "ping to 1.1.1.1",
                  (i.avg or 0) <= 30 if i and i.avg is not None else None),
                 ("Spikes (jitter)", f"{i.jitter:g} ms" if i and i.jitter is not None else "—", "smaller is smoother",
                  (i.jitter or 0) <= 5 if i and i.jitter is not None else None),
                 ("Lost packets", f"{i.loss_pct:.0f}%" if i else "—", "should be 0%", i.loss_pct == 0 if i else None)]
        for col, (title, big, sub, good) in enumerate(tiles):
            t = card(self.body)
            t.grid(row=row, column=col, sticky="nsew", padx=4, pady=3)
            ctk.CTkLabel(t, text=title.upper(), text_color=MUTED, font=ctk.CTkFont(size=11, weight="bold")).pack(anchor="w", padx=16, pady=(14, 0))
            ctk.CTkLabel(t, text=big, text_color=GREEN if good else AMBER if good is False else TEXT,
                         font=ctk.CTkFont(size=26, weight="bold")).pack(anchor="w", padx=16)
            ctk.CTkLabel(t, text=sub, text_color=MUTED, font=ctk.CTkFont(size=12)).pack(anchor="w", padx=16, pady=(0, 14))
        row += 1
        ctk.CTkLabel(self.body, text="Game servers are further away than this test server, so expect your in-game ping to be a bit "
                     "higher. Fortnite shows it with Settings > Game UI > Net Debug Stats.", text_color=MUTED, wraplength=860,
                     justify="left").grid(row=row, column=0, columnspan=4, sticky="w", padx=6, pady=(2, 8))
        return self._manual(row + 1, report)

    def _manual(self, row: int, report: Any) -> int:
        from .lowlag import manual_steps
        c = card(self.body, fg_color=("#FFF7E6", "#1C1709"), border_color=("#F6DFAE", "#3A2E10"))
        c.grid(row=row, column=0, columnspan=4, sticky="ew", padx=4, pady=(6, 10))
        c.grid_columnconfigure(1, weight=1)
        ctk.CTkLabel(c, text="Only you can do these", text_color=TEXT, font=ctk.CTkFont(size=16, weight="bold")).grid(
            row=0, column=0, columnspan=2, sticky="w", padx=18, pady=(14, 6))
        for n, (do, why) in enumerate(manual_steps(report, self.nvidia), start=1):
            ctk.CTkLabel(c, text=str(n), width=24, height=24, corner_radius=12, fg_color=AMBER, text_color="white",
                         font=ctk.CTkFont(size=12, weight="bold")).grid(row=n, column=0, sticky="nw", padx=(18, 10), pady=4)
            col = ctk.CTkFrame(c, fg_color="transparent")
            col.grid(row=n, column=1, sticky="w", pady=3, padx=(0, 16))
            ctk.CTkLabel(col, text=do, text_color=TEXT, anchor="w", justify="left", wraplength=780,
                         font=ctk.CTkFont(weight="bold")).pack(anchor="w")
            ctk.CTkLabel(col, text=why, text_color=BODY, anchor="w", justify="left", wraplength=780).pack(anchor="w")
        ctk.CTkFrame(c, height=10, width=1, fg_color="transparent").grid(row=99, column=0)
        return row + 1

    def go(self) -> None:
        plan, eng = self.plan, self.app.engine
        if plan is None:
            return
        if plan.todo:
            lines = []
            for st in plan.steps:
                if st.state == "todo" and st.id != "fortnite_settings":
                    lines.append(f"• {st.label}")
            if plan.fortnite:
                lines.append("• Fortnite's settings file:")
                lines += [f"     {n}: {a} → {b}" for n, a, b in plan.fortnite_changes[:8]]
                if len(plan.fortnite_changes) > 8:
                    lines.append(f"     …and {len(plan.fortnite_changes) - 8} more")
            lines.append("• Then test your ping (about 10 seconds)")
            if not self.app.confirm("Make it happen?", "\n".join(lines) + "\n\nClose Fortnite first. A System Restore point is made "
                                    "first, and every original setting is saved so you can undo it (one by one in Tweaks, or with "
                                    "Undo all changes).", ok="Make it happen"):
                return
        self.button.configure(state="disabled", text="Working…")
        self.big.configure(text="Working…")
        self.sub.configure(text="Making a restore point and applying the changes, then testing your connection. This can take a minute.")
        selected = dict(plan.selected)
        if plan.fortnite:
            eng.add([plan.fortnite])
            selected[plan.fortnite.id] = None
        ask = lambda msg: self.app.ask_from_worker("No restore point", msg + "\n\nFrameBoost's own backup still lets you undo "  # noqa: E731
                                                   "everything. Continue without a new restore point?")

        def work() -> Any:
            results = eng.apply(selected, ask) if selected else []
            try:
                report = network.run_check(eng.ctx.runner)
            except Exception:
                report = None
            return results, report
        self.app.in_background(work, self.done)

    def done(self, result: Any) -> None:
        if isinstance(result, Exception):
            self.app.alert("Something went wrong", str(result))
            return self.load()
        results, report = result
        if report is not None:
            self.app.network = report
        if results:
            results = self.app.check_display(results)
            ok = all(r.ok for r in results)
            self.app.alert("Done" if ok else "Done, with problems",
                           "\n".join(("✓ " if r.ok else "✗ ") + f"{self.app.describe(r.tweak_id)}: {r.message}" for r in results)
                           + "\n\nYour connection test and the steps only you can do are on this page. Every change is in the Change log.")
            self.app.scan = None
        self.load()


class NetworkPage(ctk.CTkFrame):
    """Measure ping and find what adds to it. Only reads and pings; changes nothing."""

    def __init__(self, master: Any, app: App, key: str) -> None:
        super().__init__(master, fg_color="transparent")
        self.app = app
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(2, weight=1)
        heading(self, "Ping & network", "Zero ping isn't possible: ping is the time your data takes to reach the game's server and "
                "back, and most of it is distance and your internet provider. What your PC and home network add on top (Wi-Fi, "
                "lost packets, a VPN, downloads) can be fixed. This test finds it. It only measures; nothing is changed."
                ).grid(row=0, column=0, sticky="w")
        bar = ctk.CTkFrame(self, fg_color="transparent")
        bar.grid(row=1, column=0, sticky="ew", pady=(12, 6))
        bar.grid_columnconfigure(1, weight=1)
        self.button = ctk.CTkButton(bar, text="Test my connection", width=170, command=self.run)
        self.button.grid(row=0, column=0, sticky="w")
        self.status = ctk.CTkLabel(bar, text="Takes about 10 seconds.", text_color=MUTED)
        self.status.grid(row=0, column=1, sticky="w", padx=14)
        self.body = ctk.CTkScrollableFrame(self, fg_color="transparent")
        self.body.grid(row=2, column=0, sticky="nsew")
        self.body.grid_columnconfigure(0, weight=1)
        self.render(getattr(app, "network", None))

    def run(self) -> None:
        if self.app.engine is None:
            return
        self.button.configure(state="disabled", text="Testing…")
        self.status.configure(text="Pinging your router and the internet 20 times each…", text_color=MUTED)
        self.app.in_background(lambda: network.run_check(self.app.engine.ctx.runner), self.done)

    def done(self, result: Any) -> None:
        self.button.configure(state="normal", text="Test again")
        if isinstance(result, Exception):
            self.status.configure(text=f"The test failed: {result}", text_color=RED)
            return
        self.app.network = result
        self.app.engine.ctx.log.info("NETWORK  router %s ms, internet %s ms (%s%% lost), %s",
                                     result.router.avg if result.router else "-", result.internet.avg if result.internet else "-",
                                     f"{result.internet.loss_pct:.0f}" if result.internet else "-",
                                     "Wi-Fi" if result.connection.wifi else "wired")
        self.status.configure(text="Done. Nothing was changed.", text_color=MUTED)
        self.render(result)

    def render(self, r: Any) -> None:
        for w in self.body.winfo_children():
            w.destroy()
        row = 0

        def block(title: str) -> ctk.CTkFrame:
            nonlocal row
            c = card(self.body)
            c.grid(row=row, column=0, sticky="ew", padx=2, pady=5)
            c.grid_columnconfigure(1, weight=1)
            ctk.CTkLabel(c, text=title, font=ctk.CTkFont(size=15, weight="bold")).grid(row=0, column=0, columnspan=3, sticky="w", padx=16, pady=(12, 4))
            row += 1
            return c

        def line(c: Any, r_: int, text: str, color: Any = ("#2A303A", "#C5CCD6"), pad: int = 16) -> None:
            ctk.CTkLabel(c, text=text, text_color=color, justify="left", anchor="w", wraplength=780).grid(
                row=r_, column=0, columnspan=3, sticky="w", padx=pad, pady=1)

        def end(c: Any) -> None:
            ctk.CTkFrame(c, height=8, fg_color="transparent").grid(row=99, column=0)

        if r is not None:
            cn = r.connection
            c = block("Results")
            kind = "Wi-Fi" + (f" · {cn.band}" if cn.band else "") + (f" · signal {cn.signal}%" if cn.signal is not None else "") \
                if cn.wifi else "Network cable (Ethernet)"
            line(c, 1, f"Connection: {kind}" + (f"  ·  {cn.adapter}" if cn.adapter else "") + (f"  ·  {cn.link}" if cn.link else ""))
            for i, (label, st) in enumerate((("Your router", r.router), ("The internet (nearest hub)", r.internet)), start=2):
                if st is None:
                    continue
                ctk.CTkLabel(c, text=label, anchor="w").grid(row=i, column=0, sticky="w", padx=(16, 12), pady=2)
                val = (f"{st.avg:g} ms average  ·  worst {st.worst} ms  ·  varies {st.jitter if st.jitter is not None else 0:g} ms  ·  "
                       f"{st.loss_pct:.0f}% lost") if st.ok else "no answer"
                ctk.CTkLabel(c, text=val, anchor="w", font=ctk.CTkFont(weight="bold")).grid(row=i, column=1, sticky="w", pady=2)
            end(c)
            c = block("What it found")
            colors = {"warning": AMBER, "info": ("#2A303A", "#C5CCD6"), "good": GREEN}
            n = 1
            for f in r.findings:
                line(c, n, ("✓ " if f.severity == "good" else "• ") + f.message, colors.get(f.severity))
                n += 1
                if f.fix:
                    line(c, n, f"→ {f.fix}", MUTED, pad=32)
                    n += 1
            end(c)
        c = block("Lower ping in each game: play on the nearest server")
        for i, g in enumerate(tips.GAMES, start=1):
            line(c, i, f"{g.name}: {tips.LOW_PING[g.key]}")
        end(c)
        c = block("What really lowers ping")
        for i, t in enumerate([
                "A network cable instead of Wi-Fi: steadier ping and no lost packets. If you must use Wi-Fi, use the 5 GHz "
                "network and sit close to the router.",
                "Pause downloads and streams on your network while you play (Steam and Epic downloads, Windows Update, cloud sync, "
                "4K video on other devices). The Game launcher can close OneDrive and similar apps for you.",
                "Turn off any VPN while gaming.",
                "Restart the router now and then, and keep its firmware up to date.",
                "Not included on purpose: \"ping booster\" registry tweaks (Nagle, network throttling, TCP settings). They don't lower "
                "ping to game servers on modern Windows, and games use UDP anyway."], start=1):
            line(c, i, f"• {t}")
        end(c)


class ComingSoonPage(ctk.CTkFrame):
    TEXT = {
        "launcher": ("Game launcher", "Pick a game's .exe. FrameBoost closes the background apps you've approved, sets the game to High "
                     "priority (never Realtime), and puts everything back when the game closes."),
        "benchmark": ("Benchmark", "Record 60 seconds of gameplay with PresentMon and see average FPS, 1% lows and a frame-time graph, "
                      "before and after tweaks, saved as history. Real numbers, no made-up \"boost\" claims."),
        "tips": ("Drivers & tips", "Links to the official NVIDIA, AMD and Intel driver pages, plus recommended in-game settings for CS2, "
                 "Valorant, Apex Legends, Fortnite and Overwatch 2."),
    }

    def __init__(self, master: Any, app: App, key: str) -> None:
        super().__init__(master, fg_color="transparent")
        title, text = self.TEXT.get(key, (key, ""))
        heading(self, title).pack(anchor="w")
        c = card(self)
        c.pack(fill="x", pady=16)
        ctk.CTkLabel(c, text="Coming in the next update", font=ctk.CTkFont(size=15, weight="bold")).pack(anchor="w", padx=18, pady=(14, 2))
        ctk.CTkLabel(c, text=text, justify="left", wraplength=700, text_color=MUTED).pack(anchor="w", padx=18, pady=(0, 16))


def open_folder(path: Path) -> None:
    try:
        if sys.platform == "win32":
            os.startfile(path)  # type: ignore[attr-defined]
        else:
            subprocess.Popen(["xdg-open", str(path)])
    except OSError:
        pass
