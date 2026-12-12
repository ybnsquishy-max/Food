"""Lowest ping & delay mode: what one click does, and the screen refresh-rate tweak.

Zero ping and zero delay aren't physically possible (distance to the server; mouse, PC and screen each take a few
milliseconds). This module only collects the changes that really shorten them, every one reversible, and the steps a
program can't do for you (plugging in a cable, picking a server region, NVIDIA Reflex in the game).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .tweaks import Risk, Tweak, TweakContext, TweakStatus


class RefreshRateTweak(Tweak):
    """Run the main screen at the highest refresh rate Windows lists for it at the current resolution."""
    id = "max_refresh"
    name = "Use your screen's full refresh rate"
    category = "Gaming"
    brief = "Runs your screen at the highest refresh rate it supports (for example 144 Hz instead of 60 Hz)."
    effect = "Lower input lag"
    what_it_does = ("Windows often leaves a high-refresh screen at 60 Hz. At its full rate each new frame reaches your eyes sooner "
                    "(at 144 Hz a new picture every 7 ms instead of every 17 ms) and motion looks smoother. Only rates Windows "
                    "lists for your screen at its current resolution are used, and FrameBoost asks you to confirm the picture "
                    "looks right: if you don't answer within 15 seconds it switches back by itself.")
    risk: Risk = "safe"
    note = "Takes effect immediately"

    def _rates(self, ctx: TweakContext) -> tuple[int, int] | None:
        try:
            return ctx.refresh_rates() if ctx.refresh_rates else None
        except Exception:
            return None

    def available(self, ctx: TweakContext) -> str | None:
        if ctx.refresh_rates is None or ctx.set_refresh is None:
            return "FrameBoost can't change the screen settings here"
        if self._rates(ctx) is None:
            return "couldn't read your screen's refresh rates"
        return None

    def status(self, ctx: TweakContext) -> TweakStatus:
        r = self._rates(ctx)
        if not r:
            return TweakStatus(None, "Couldn't read the refresh rate")
        cur, best = r
        if cur >= best:
            return TweakStatus(True, f"{cur} Hz, the highest your screen supports")
        return TweakStatus(False, f"{cur} Hz (your screen supports {best} Hz)")

    def apply(self, ctx: TweakContext, option: str | None = None) -> str:
        r = self._rates(ctx)
        if not r or ctx.set_refresh is None:
            raise RuntimeError("Couldn't read your screen's refresh rates.")
        cur, best = r
        if cur >= best:
            return f"Already at {cur} Hz, nothing changed."
        ctx.backup.record(self.id, "refresh_rate", {"hz": cur})
        if not ctx.set_refresh(best):
            raise RuntimeError(f"Windows didn't accept {best} Hz for this screen, so it stays at {cur} Hz.")
        ctx.log.info("APPLY   %s: screen refresh rate %d Hz -> %d Hz", self.id, cur, best)
        return f"Screen switched from {cur} Hz to {best} Hz."

    def register_restore(self, backup: Any, ctx: TweakContext) -> None:
        def restore(e: dict[str, Any]) -> str:
            if ctx.set_refresh is None:
                raise RuntimeError("FrameBoost can't change the screen settings here")
            r = self._rates(ctx)
            if r and r[0] == e["hz"]:
                return f"screen already at {e['hz']} Hz"
            if not ctx.set_refresh(int(e["hz"])):
                raise RuntimeError(f"Windows didn't accept {e['hz']} Hz")
            return f"screen back to {e['hz']} Hz"
        backup.register_handler("refresh_rate", restore)


# What one click changes, in order, with why each one shortens ping or delay.
STEPS: dict[str, str] = {
    "power_plan": "the processor stays at full speed instead of waking up from power saving between frames",
    "game_mode": "Windows gives the game priority and holds back updates and notifications",
    "game_dvr": "no background recording competing with the game",
    "windowed_opt": "borderless games get the same low-delay path as fullscreen",
    "mouse_accel": "the same hand movement always moves your aim the same amount",
    "max_refresh": "each new frame reaches your eyes sooner",
    "delivery_optimization": "Windows stops uploading updates to other PCs over your internet while you play",
    "store_autoupdate": "Store apps stop downloading updates in the middle of a match",
    "edge_background": "Edge stops running (and using the internet) after you close it",
    "chrome_background": "Chrome stops running (and using the internet) after you close it",
    "background_apps": "Store apps can't keep running and using the internet in the background",
    "background_apps_11": "Store apps can't keep running and using the internet in the background",
}


@dataclass
class Step:
    id: str
    label: str
    why: str
    state: str                    # "todo", "done" (already in place) or "skip" (not on this PC)
    detail: str = ""


@dataclass
class Plan:
    steps: list[Step] = field(default_factory=list)
    selected: dict[str, str | None] = field(default_factory=dict)      # what to pass to TweakEngine.apply
    fortnite: Any = None                                               # FortniteSettingsTweak, if it has changes
    fortnite_changes: list[tuple[str, str, str]] = field(default_factory=list)

    @property
    def todo(self) -> int:
        return sum(1 for s in self.steps if s.state == "todo")


def make_plan(engine: Any, fortnite_path: Any = None) -> Plan:
    """Work out what one click would change on this PC. Only reads."""
    from . import fortnite
    ctx, plan = engine.ctx, Plan()
    for tid, why in STEPS.items():
        try:
            t = engine.get(tid)
        except StopIteration:
            continue
        if t.other_windows(ctx):                  # made for the other Windows version: not worth listing
            continue
        reason = t.available(ctx)
        if reason:
            plan.steps.append(Step(tid, t.name, why, "skip", reason))
            continue
        st = t.status(ctx)
        if st.applied:
            plan.steps.append(Step(tid, t.name, why, "done", st.detail))
        else:
            plan.steps.append(Step(tid, t.name, why, "todo", st.detail))
            plan.selected[tid] = "high" if tid == "power_plan" else None
    label = "Fortnite: competitive settings"
    why = "Performance rendering mode, V-Sync and motion blur off, low shadows and effects: more FPS and less delay on your processor"
    if fortnite_path is None:
        plan.steps.append(Step("fortnite_settings", label, why, "skip", "Fortnite's settings file wasn't found (start Fortnite once)"))
    else:
        ft = fortnite.FortniteSettingsTweak(fortnite_path, dict(fortnite.PRESETS["competitive"]))   # FPS limit left as you have it
        try:
            changes = ft.preview()
        except Exception as exc:
            plan.steps.append(Step("fortnite_settings", label, why, "skip", f"Couldn't read Fortnite's settings: {exc}"))
        else:
            if changes:
                plan.fortnite, plan.fortnite_changes = ft, changes
                plan.steps.append(Step("fortnite_settings", label, why, "todo", f"{len(changes)} setting{'s' if len(changes) != 1 else ''} to change"))
            else:
                plan.steps.append(Step("fortnite_settings", label, why, "done", "already set"))
    return plan


def manual_steps(report: Any, nvidia: bool, game: str = "Fortnite") -> list[tuple[str, str]]:
    """What only the player can do, as (do this, why). Most important first."""
    out: list[tuple[str, str]] = []
    if report is not None:
        for f in report.findings:
            if f.severity in ("warning", "info") and f.fix:
                out.append((f.fix, f.message))
    if nvidia:
        out.append((f"In {game}: turn on NVIDIA Reflex Low Latency: On + Boost",
                    "The biggest single cut in input delay there is. It's in the game's video/graphics settings."))
    out.append((f"In {game}: pick the Matchmaking Region with the lowest ping",
                "Ping is mostly distance to the server, so the nearest region is the only way to really lower it."))
    out.append(("Pause downloads on every device at home while you play",
                "Steam/Epic updates, consoles, streaming and phones backing up all share your connection and cause ping spikes."))
    out.append(("Set your mouse's polling rate to 1000 Hz",
                "In your mouse's own software, if it has one. The mouse then reports every 1 ms instead of every 8 ms."))
    return out
