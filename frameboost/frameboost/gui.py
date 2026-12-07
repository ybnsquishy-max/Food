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
from .tweaks import Tweak, TweakEngine

ACCENT = "#3B8ED0"
GREEN, AMBER, RED, MUTED = "#2FA572", "#D99A2B", "#D9534F", "#8A94A6"
CARD = ("#EDEFF3", "#1E232B")
PAGE = ("#F5F6F8", "#14181E")


class App(ctk.CTk):
    def __init__(self, engine: TweakEngine | None, backup_error: str | None, log_path: Path, demo: bool) -> None:
        super().__init__()
        ctk.set_appearance_mode("dark")
        self.engine, self.backup_error, self.log_path, self.demo = engine, backup_error, log_path, demo
        self.scan: ScanResult | None = None
        self.network: Any = None                  # last Ping & network result
        self.settings_path = log_path.parent / "settings.json"
        self.settings = updater.load_settings(self.settings_path)
        self._jobs: "queue.Queue[Callable[[], None]]" = queue.Queue()
        self.title(f"{APP_NAME} {__version__}" + ("  (demo: nothing on this PC is changed)" if demo else ""))
        self.geometry("1120x740")
        self.minsize(940, 620)
        self.configure(fg_color=PAGE)
        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, weight=1)
        self._build_sidebar()
        self.pages: dict[str, ctk.CTkFrame] = {}
        self.content = ctk.CTkFrame(self, fg_color="transparent")
        self.content.grid(row=0, column=1, sticky="nsew", padx=24, pady=20)
        self.content.grid_columnconfigure(0, weight=1)
        self.content.grid_rowconfigure(0, weight=1)
        self.after(50, self._pump)
        self.show("scan")
        if backup_error:
            self.after(300, lambda: self.alert("Backup file problem", backup_error))
        elif not demo and self.settings.get("auto_update", True):
            self.after(2500, lambda: self.check_updates(quiet=True))

    # ------------------------------------------------------------------ plumbing
    def _pump(self) -> None:
        while not self._jobs.empty():
            self._jobs.get_nowait()()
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
    def _build_sidebar(self) -> None:
        bar = ctk.CTkFrame(self, width=230, corner_radius=0, fg_color=("#E4E7EC", "#0F1217"))
        bar.grid(row=0, column=0, sticky="nsw")
        bar.grid_propagate(False)
        bar.grid_rowconfigure(18, weight=1)          # spacer: pushes the update + undo controls to the bottom
        ctk.CTkLabel(bar, text="FrameBoost", font=ctk.CTkFont(size=24, weight="bold")).grid(row=0, column=0, padx=22, pady=(26, 0), sticky="w")
        ctk.CTkLabel(bar, text="Honest, reversible tweaks", text_color=MUTED).grid(row=1, column=0, padx=22, pady=(0, 22), sticky="w")
        self.nav: dict[str, ctk.CTkButton] = {}
        items = [("scan", "System scan"), ("tweaks", "Tweaks"), ("launcher", "Game launcher"),
                 ("benchmark", "Benchmark"), ("tips", "Target FPS & tips"), ("network", "Ping & network"), ("log", "Change log")]
        for i, (key, label) in enumerate(items):
            b = ctk.CTkButton(bar, text=label, anchor="w", height=38, corner_radius=8, fg_color="transparent",
                              text_color=("#1B1F27", "#DCE1E8"), hover_color=("#D5DAE1", "#1E242D"),
                              command=lambda k=key: self.show(k))
            b.grid(row=2 + i, column=0, padx=12, pady=2, sticky="ew")
            self.nav[key] = b
        self.update_btn = ctk.CTkButton(bar, text="Check for updates", height=32, fg_color="transparent", border_width=1,
                                        border_color=("#B9C0CB", "#2B323D"), text_color=("#1B1F27", "#DCE1E8"),
                                        hover_color=("#D5DAE1", "#1E242D"), command=self.check_updates)
        self.update_btn.grid(row=19, column=0, padx=16, pady=(0, 6), sticky="ew")
        self.auto_var = ctk.BooleanVar(value=self.settings.get("auto_update", True))
        ctk.CTkSwitch(bar, text="Check on start", variable=self.auto_var, command=self._toggle_auto,
                      font=ctk.CTkFont(size=12)).grid(row=20, column=0, padx=20, pady=(0, 14), sticky="sw")
        ctk.CTkButton(bar, text="Undo all changes", height=40, fg_color="transparent", border_width=1,
                      border_color=RED, text_color=RED, hover_color=("#F4DADA", "#2A1719"),
                      command=self.undo_all).grid(row=21, column=0, padx=16, pady=(0, 10), sticky="ew")
        mode = "Demo mode" if self.demo else "Running as administrator"
        ctk.CTkLabel(bar, text=f"{mode}\nv{updater.current_label()}", text_color=MUTED, justify="left",
                     font=ctk.CTkFont(size=11)).grid(row=22, column=0, padx=22, pady=(0, 18), sticky="w")

    def show(self, key: str) -> None:
        for k, b in self.nav.items():
            b.configure(fg_color=(ACCENT if k == key else "transparent"),
                        text_color=("white" if k == key else ("#1B1F27", "#DCE1E8")))
        for p in self.pages.values():
            p.grid_forget()
        stale_scan = key == "scan" and self.scan is None          # something changed since the last scan
        if key == "launcher" and key in self.pages and self.pages[key].busy:
            pass                                                  # keep a running session's page
        elif key not in self.pages or key in ("tweaks", "log", "launcher") or stale_scan:
            if key in self.pages:
                self.pages[key].destroy()
            self.pages[key] = {"scan": ScanPage, "tweaks": TweaksPage, "log": LogPage,
                               "launcher": LauncherPage, "tips": TargetPage, "network": NetworkPage}.get(key, ComingSoonPage)(self.content, self, key)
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
    def __init__(self, master: App, title: str, message: str, ok: str, cancel: str | None) -> None:
        super().__init__(master)
        self.result = False
        self.title(title)
        self.configure(fg_color=PAGE)
        self.resizable(False, False)
        self.transient(master)
        ctk.CTkLabel(self, text=title, font=ctk.CTkFont(size=18, weight="bold")).pack(padx=26, pady=(22, 8), anchor="w")
        ctk.CTkLabel(self, text=message, justify="left", wraplength=460).pack(padx=26, pady=(0, 18), anchor="w")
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


# ====================================================================================== pages

def heading(parent: Any, title: str, subtitle: str = "") -> ctk.CTkFrame:
    f = ctk.CTkFrame(parent, fg_color="transparent")
    ctk.CTkLabel(f, text=title, font=ctk.CTkFont(size=26, weight="bold")).pack(anchor="w")
    if subtitle:
        ctk.CTkLabel(f, text=subtitle, text_color=MUTED, justify="left", wraplength=760).pack(anchor="w", pady=(2, 0))
    return f


def card(parent: Any, **kw: Any) -> ctk.CTkFrame:
    return ctk.CTkFrame(parent, fg_color=CARD, corner_radius=12, **kw)


class ScanPage(ctk.CTkFrame):
    def __init__(self, master: Any, app: App, key: str) -> None:
        super().__init__(master, fg_color="transparent")
        self.app = app
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(2, weight=1)
        top = ctk.CTkFrame(self, fg_color="transparent")
        top.grid(row=0, column=0, sticky="ew")
        top.grid_columnconfigure(0, weight=1)
        heading(top, "System scan", "What's in this PC and how Windows is set up. Scanning only reads; it never changes anything.").grid(row=0, column=0, sticky="w")
        self.button = ctk.CTkButton(top, text="Scan again", width=120, command=self.run)
        self.button.grid(row=0, column=1, sticky="ne")
        self.status = ctk.CTkLabel(self, text="", text_color=MUTED)
        self.status.grid(row=1, column=0, sticky="w", pady=(10, 4))
        self.body = ctk.CTkScrollableFrame(self, fg_color="transparent")
        self.body.grid(row=2, column=0, sticky="nsew")
        self.body.grid_columnconfigure((0, 1, 2), weight=1, uniform="c")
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

    def render(self, r: ScanResult) -> None:
        for w in self.body.winfo_children():
            w.destroy()
        self.status.configure(text=r.get("model", default="") or "", text_color=MUTED)
        row = 0
        if r.warnings or r.errors:
            box = card(self.body)
            box.grid(row=row, column=0, columnspan=3, sticky="ew", padx=4, pady=(0, 12))
            ctk.CTkLabel(box, text="Worth a look", font=ctk.CTkFont(size=16, weight="bold")).pack(anchor="w", padx=16, pady=(12, 4))
            for e in r.errors:
                self._warning_row(box, "✗", RED, e, "")
            for w in r.warnings:
                hint = {"power_plan": "Fix it in Tweaks", "game_mode": "Fix it in Tweaks",
                        "startup_apps": "See Startup apps in Tweaks", "launcher": "Use Game launcher"}.get(w.fix, w.fix)
                self._warning_row(box, "!" if w.severity == "warning" else "i", AMBER if w.severity == "warning" else ACCENT, w.message, hint)
            ctk.CTkFrame(box, height=8, fg_color="transparent").pack()
            row += 1
        gpus = r.get("gpus", default=[]) or []
        tiles = [
            ("Processor", r.get("cpu", "name", default="?"),
             f"{r.get('cpu', 'cores', default='?')} cores / {r.get('cpu', 'threads', default='?')} threads"),
            ("Graphics", gpus[0]["name"] if gpus else "?",
             f"Driver {gpus[0].get('driver_version', '?')} ({gpus[0].get('driver_date') or 'date unknown'})" if gpus else ""),
            ("Memory", f"{r.get('ram', 'total_gb', default='?')} GB",
             f"{r.get('ram', 'sticks', default='?')} stick(s) at {r.get('ram', 'speed_mhz', default='?')} MHz"),
            ("Windows drive", r.storage_type, f"{r.get('system_free_gb', default='?')} GB free of {r.get('system_size_gb', default='?')} GB"),
            ("Windows", r.get("os", "caption", default="?"),
             f"{r.get('os', 'display_version', default='')} build {r.get('os', 'build', default='?')}.{r.get('os', 'ubr', default='')}"),
            ("Display", gpus[0].get("resolution", "?") if gpus else "?", f"{gpus[0].get('refresh_hz', '?')} Hz" if gpus else ""),
            ("Power plan", r.power_plan, "Performance plan" if r.power_plan_guid and not any(w.fix == "power_plan" for w in r.warnings) else ""),
            ("Game Mode", {True: "On", False: "Off", None: "Unknown"}[r.game_mode_on], ""),
            ("Startup apps", str(r.raw.get("startup_apps", "?")), "start with Windows"),
        ]
        if r.is_laptop:
            b = r.raw.get("battery") or {}
            tiles.append(("Battery", f"{b.get('percent', '?')}%", "On battery" if r.on_battery else "Plugged in"))
        for i, (label, value, sub) in enumerate(tiles):
            t = card(self.body)
            t.grid(row=row + i // 3, column=i % 3, sticky="nsew", padx=4, pady=4)
            ctk.CTkLabel(t, text=label.upper(), text_color=MUTED, font=ctk.CTkFont(size=11, weight="bold")).pack(anchor="w", padx=14, pady=(12, 0))
            ctk.CTkLabel(t, text=str(value), font=ctk.CTkFont(size=15, weight="bold"), wraplength=230, justify="left").pack(anchor="w", padx=14)
            ctk.CTkLabel(t, text=sub, text_color=MUTED, wraplength=230, justify="left").pack(anchor="w", padx=14, pady=(0, 12))
        if len(gpus) > 1:
            extra = ", ".join(f"{g['name']} (driver {g.get('driver_version', '?')})" for g in gpus[1:])
            ctk.CTkLabel(self.body, text=f"Other graphics adapters: {extra}", text_color=MUTED).grid(
                row=row + 4, column=0, columnspan=3, sticky="w", padx=6, pady=6)

    def _warning_row(self, box: Any, icon: str, color: str, text: str, hint: str) -> None:
        f = ctk.CTkFrame(box, fg_color="transparent")
        f.pack(fill="x", padx=16, pady=3)
        ctk.CTkLabel(f, text=icon, width=22, height=22, corner_radius=11, fg_color=color, text_color="white",
                     font=ctk.CTkFont(weight="bold")).pack(side="left", anchor="n")
        col = ctk.CTkFrame(f, fg_color="transparent")
        col.pack(side="left", fill="x", expand=True, padx=10)
        ctk.CTkLabel(col, text=text, justify="left", anchor="w", wraplength=780).pack(anchor="w")
        if hint:
            ctk.CTkLabel(col, text="→ " + hint, text_color=MUTED, justify="left", anchor="w", wraplength=780).pack(anchor="w")


class TweaksPage(ctk.CTkFrame):
    def __init__(self, master: Any, app: App, key: str) -> None:
        super().__init__(master, fg_color="transparent")
        self.app = app
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=1)
        heading(self, "Tweaks", "Nothing changes until you tick a tweak and press Apply. Before the first change, FrameBoost makes a "
                "System Restore point and saves every setting it will touch, so each tweak can be undone. These tweaks never touch "
                "Windows Defender, Windows Update, CPU security protections, or anything anti-cheat software checks."
                ).grid(row=0, column=0, sticky="w")
        self.list = ctk.CTkScrollableFrame(self, fg_color="transparent")
        self.list.grid(row=1, column=0, sticky="nsew", pady=(14, 8))
        self.list.grid_columnconfigure(0, weight=1)
        bottom = ctk.CTkFrame(self, fg_color="transparent")
        bottom.grid(row=2, column=0, sticky="ew")
        bottom.grid_columnconfigure(0, weight=1)
        self.summary = ctk.CTkLabel(bottom, text="", text_color=MUTED, justify="left", wraplength=640)
        self.summary.grid(row=0, column=0, sticky="w")
        self.apply_btn = ctk.CTkButton(bottom, text="Apply selected", width=160, height=40, command=self.apply)
        self.apply_btn.grid(row=0, column=1, sticky="e")
        self.checks: dict[str, ctk.BooleanVar] = {}
        self.choices: dict[str, ctk.StringVar] = {}
        if app.engine is None:
            self.apply_btn.configure(state="disabled")
            self.summary.configure(text=app.backup_error or "", text_color=RED)
            return
        self.summary.configure(text="Reading current settings…")
        eng = app.engine
        def load() -> dict:
            eng.add(startup_tweaks(eng.ctx))
            every = eng.tweaks + [t for t in eng.extra if isinstance(t, StartupAppTweak)]
            return {t.id: (t.status(eng.ctx), t.available(eng.ctx)) for t in every}
        app.in_background(load, self.render)

    def render(self, statuses: Any) -> None:
        eng = self.app.engine
        if isinstance(statuses, Exception):
            self.summary.configure(text=f"Couldn't read settings: {statuses}", text_color=RED)
            statuses = {}
        self.summary.configure(text="Tick what you want, then press Apply selected.", text_color=MUTED)
        self._low_lag_card(statuses)
        for i, tweak in enumerate(eng.tweaks, start=1):
            status, unavailable = statuses.get(tweak.id, (None, None))
            self._tweak_card(i, tweak, status, unavailable)
        self._startup_card([t for t in eng.extra if isinstance(t, StartupAppTweak)], statuses)

    # Tweaks that shorten the delay between your input and the screen (all reversible).
    LOW_LAG = {"power_plan": "the CPU stays at full speed instead of waking up from power saving",
               "game_mode": "Windows gives the game priority and holds back updates and notifications",
               "game_dvr": "no background recording competing with the game",
               "windowed_opt": "borderless/windowed games get the same low-delay path as fullscreen",
               "mouse_accel": "the same hand movement always moves your aim the same amount"}

    def _low_lag_card(self, statuses: dict) -> None:
        c = card(self.list)
        c.grid(row=0, column=0, sticky="ew", padx=2, pady=(0, 10))
        c.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(c, text="Lowest input lag", font=ctk.CTkFont(size=15, weight="bold")).grid(row=0, column=0, sticky="w", padx=16, pady=(12, 2))
        ctk.CTkLabel(c, text="Zero delay isn't possible (mouse, PC and screen each take a few milliseconds), but these cut it as far as "
                     "Windows settings can:\n" + "\n".join(f"•  {self.app.engine.get(k).name}: {why}" for k, why in self.LOW_LAG.items())
                     + "\nFor the biggest cut, turn on NVIDIA Reflex in the game (see Target FPS & tips).",
                     justify="left", anchor="w", wraplength=760, text_color=("#2A303A", "#C5CCD6")).grid(row=1, column=0, sticky="w", padx=16)
        ctk.CTkButton(c, text="Tick the input-lag tweaks", width=210, command=lambda: self._tick_low_lag(statuses)).grid(
            row=2, column=0, sticky="w", padx=16, pady=(10, 14))

    def _tick_low_lag(self, statuses: dict) -> None:
        ticked = 0
        for tid in self.LOW_LAG:
            status, unavailable = statuses.get(tid, (None, None))
            if tid in self.checks and not unavailable and not (status and status.applied):
                self.checks[tid].set(True)
                ticked += 1
        if "power_plan" in self.choices:
            self.choices["power_plan"].set(self.app.engine.get("power_plan").options.get("high", self.choices["power_plan"].get()))
        self.update_summary()
        if not ticked:
            self.summary.configure(text="All the input-lag tweaks are already in place on this PC.")
        else:
            self.summary.configure(text=f"{ticked} input-lag tweak{'s' if ticked != 1 else ''} ticked. Check them, then press Apply selected.")

    def _startup_card(self, items: list[StartupAppTweak], statuses: dict) -> None:
        c = card(self.list)
        c.grid(row=100, column=0, sticky="ew", padx=2, pady=(14, 4))
        c.grid_columnconfigure(1, weight=1)
        ctk.CTkLabel(c, text="Startup apps", font=ctk.CTkFont(size=15, weight="bold")).grid(row=0, column=0, columnspan=4, sticky="w", padx=16, pady=(12, 0))
        ctk.CTkLabel(c, text="Tick apps you don't need to start with Windows. Fewer startup apps means more free memory and CPU "
                     "while you play. Nothing is deleted (it's the same switch as Task Manager's Startup tab) and you can still open "
                     "them yourself. Takes effect the next time you sign in.", wraplength=760, justify="left",
                     text_color=("#2A303A", "#C5CCD6")).grid(row=1, column=0, columnspan=4, sticky="w", padx=16, pady=(4, 8))
        if not items:
            ctk.CTkLabel(c, text="No startup apps found.", text_color=MUTED).grid(row=2, column=0, sticky="w", padx=16, pady=(0, 12))
            return
        eng = self.app.engine
        for i, t in enumerate(items, start=2):
            status, locked = statuses.get(t.id, (None, None))
            var = ctk.BooleanVar(value=False)
            self.checks[t.id] = var
            box = ctk.CTkCheckBox(c, text="", variable=var, width=24, command=self.update_summary)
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

    def _tweak_card(self, row: int, t: Tweak, status: Any, unavailable: str | None = None) -> None:
        eng = self.app.engine
        c = card(self.list)
        c.grid(row=row, column=0, sticky="ew", padx=2, pady=4)
        c.grid_columnconfigure(1, weight=1)
        var = ctk.BooleanVar(value=False)                       # never pre-ticked
        self.checks[t.id] = var
        box = ctk.CTkCheckBox(c, text="", variable=var, width=24, command=self.update_summary)
        box.grid(row=0, column=0, padx=(16, 6), pady=(14, 0), sticky="nw")
        if unavailable:
            box.configure(state="disabled")
        # title row: name, risk badge, then the choice / Undo on the right
        top = ctk.CTkFrame(c, fg_color="transparent")
        top.grid(row=0, column=1, sticky="ew", padx=(0, 16), pady=(12, 0))
        ctk.CTkLabel(top, text=t.name, font=ctk.CTkFont(size=15, weight="bold")).pack(side="left")
        color = GREEN if t.risk == "safe" else AMBER
        badge = lambda text, bg, fg="white": ctk.CTkLabel(top, text=f" {text} ", fg_color=bg, text_color=fg,  # noqa: E731
                                                          corner_radius=6, font=ctk.CTkFont(size=11, weight="bold"))
        badge(t.risk.upper(), color).pack(side="left", padx=(10, 4))
        if not t.reversible:
            badge("CAN'T BE UNDONE", "transparent", AMBER).pack(side="left", padx=4)
        when = {"restart": "RESTART", "sign out": "SIGN OUT", "immediately": "INSTANT"}
        tag = next((v for k, v in when.items() if k in t.note.lower()), None)
        if tag:
            badge(tag, ("#D5DAE1", "#2B323D"), ("#3A4250", "#B8C1CE")).pack(side="left", padx=4)
        if eng.ctx.backup.has_backup(t.id):
            ctk.CTkButton(top, text="Undo", width=80, height=28, fg_color="transparent", border_width=1, border_color=RED,
                          text_color=RED, hover_color=("#F4DADA", "#2A1719"), command=lambda: self.undo(t)).pack(side="right")
        if t.options:
            v = ctk.StringVar(value=t.options[t.default_option or next(iter(t.options))])
            self.choices[t.id] = v
            ctk.CTkOptionMenu(top, values=list(t.options.values()), variable=v, width=190, height=28).pack(side="right", padx=(0, 8))
        # description gets the full width and re-wraps when the window is resized
        desc = ctk.CTkLabel(c, text=t.what_it_does, justify="left", anchor="w", wraplength=700, text_color=("#2A303A", "#C5CCD6"))
        desc.grid(row=1, column=1, sticky="ew", padx=(0, 16), pady=(6, 0))
        c.bind("<Configure>", lambda e, d=desc: d.configure(wraplength=max(300, e.width - 90)), add="+")
        if unavailable:
            state, col = f"Not available on this PC: {unavailable}", AMBER
        else:
            state, col = "Now: " + (status.detail if status else "unknown"), MUTED
            if status and status.applied:
                state += "  ✓ already in place"
            if t.note:
                state += f"   ·   {t.note}"
        ctk.CTkLabel(c, text=state, text_color=col, anchor="w").grid(row=2, column=1, sticky="w", pady=(4, 12))

    def selected(self) -> dict[str, str | None]:
        out: dict[str, str | None] = {}
        for tid, var in self.checks.items():
            if var.get():
                t = self.app.engine.get(tid)
                label = self.choices[tid].get() if tid in self.choices else None
                out[tid] = next((k for k, v in t.options.items() if v == label), None) if label else None
        return out

    def update_summary(self) -> None:
        n = len(self.selected())
        self.summary.configure(text=f"{n} tweak{'s' if n != 1 else ''} selected." if n else "Tick what you want, then press Apply selected.")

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
            ok = all(r.ok for r in results)
            self.app.alert("Done" if ok else "Finished with problems",
                           "\n".join(("✓ " if r.ok else "✗ ") + f"{self.app.engine.get(r.tweak_id).name}: {r.message}" for r in results)
                           + "\n\nEvery change is listed in the Change log.")
        self.app.scan = None
        self.app.show("tweaks")

    def undo(self, t: Tweak) -> None:
        if not self.app.confirm(f"Undo “{t.name}”?", "This puts the original settings back.", ok="Undo"):
            return
        self.app.in_background(lambda: self.app.engine.undo(t.id), self.app._after_undo)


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
        chosen = self.app.settings.get("fortnite_ini")
        if chosen and not self.app.demo and Path(chosen).is_file():
            return Path(chosen)
        find = self.app.engine.ctx.fortnite_ini if self.app.engine else None
        return find() if find else None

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
