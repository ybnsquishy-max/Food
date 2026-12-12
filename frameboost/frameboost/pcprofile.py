"""Advice for *this* PC: what its processor and graphics card are good at, what usually holds them back, and which
tweaks are worth ticking. Built from the scan, so it fits whatever PC FrameBoost runs on (on a Ryzen 5 2600 +
RTX 2070 it talks about exactly those).

It never predicts FPS numbers. It explains what limits a PC like this and what helps, in order of impact.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from .tips import gpu_info


@dataclass
class CpuInfo:
    vendor: str                    # "AMD", "Intel", "Unknown"
    family: str                    # "Zen+ (Ryzen 2000)", ...
    year: int | None
    older: bool                    # 2019 or earlier: usually the limit at high FPS with a modern GPU
    ram_sensitive: bool            # Ryzen 1000/2000: memory speed directly sets the CPU's internal speed


@dataclass
class Advice:
    title: str
    text: str
    level: str = "do"              # "do" (worth doing), "info", "upgrade"
    page: str = ""                 # a FrameBoost page that does it, if any


@dataclass
class Profile:
    cpu_name: str
    gpu_name: str
    ram_gb: float | None
    cpu: CpuInfo
    gpu_label: str
    headline: str
    advice: list[Advice] = field(default_factory=list)
    recommended: list[str] = field(default_factory=list)     # tweak ids worth ticking on this PC


_RYZEN = {1: ("Zen (Ryzen 1000)", 2017), 2: ("Zen+ (Ryzen 2000)", 2018), 3: ("Zen 2 (Ryzen 3000)", 2019),
          4: ("Zen 2 (Ryzen 4000)", 2020), 5: ("Zen 3 (Ryzen 5000)", 2020), 7: ("Zen 4 (Ryzen 7000)", 2022),
          8: ("Zen 4 (Ryzen 8000)", 2024), 9: ("Zen 5 (Ryzen 9000)", 2024)}
_INTEL_YEAR = {2: 2011, 3: 2012, 4: 2013, 5: 2015, 6: 2015, 7: 2017, 8: 2017, 9: 2018, 10: 2020, 11: 2021, 12: 2021,
               13: 2022, 14: 2023}


def cpu_info(name: str) -> CpuInfo:
    n = name or ""
    m = re.search(r"Ryzen\s+(?:Threadripper\s+)?\d?\s*(?:PRO\s+)?(\d)(\d)\d\d", n, re.I)
    if m:
        series = int(m.group(1))
        family, year = _RYZEN.get(series, ("Ryzen", None))
        if series in (2, 3) and re.search(r"\d{4}G", n, re.I):        # 2200G/2400G are Zen, 3200G/3400G are Zen+
            family, year = ("Zen (Ryzen 2000 G)", 2018) if series == 2 else ("Zen+ (Ryzen 3000 G)", 2019)
        return CpuInfo("AMD", family, year, older=(year or 0) <= 2019, ram_sensitive=series in (1, 2) or bool(re.search(r"\d{4}G", n)))
    m = re.search(r"i[3579]-(\d{4,5})", n, re.I)
    if m:
        digits = m.group(1)
        gen = int(digits[:2]) if len(digits) == 5 else int(digits[0])
        year = _INTEL_YEAR.get(gen)
        return CpuInfo("Intel", f"Intel Core {gen}th gen", year, older=(year or 0) <= 2019, ram_sensitive=False)
    if re.search(r"Core\s*\(?TM\)?\s*Ultra", n, re.I):
        return CpuInfo("Intel", "Intel Core Ultra", 2023, older=False, ram_sensitive=False)
    return CpuInfo("AMD" if "AMD" in n.upper() else "Intel" if "INTEL" in n.upper() else "Unknown", "Unknown", None, False, False)


def _gpu_features(name: str) -> dict[str, bool]:
    n = (name or "").upper()
    rtx = re.search(r"RTX\s*(?:A?)(\d{2})\d{2}", n)
    series = int(rtx.group(1)) if rtx else 0
    gtx = re.search(r"GTX\s*(\d{2})\d{2}", n)
    return {"dlss": bool(rtx), "frame_gen": series >= 40, "reflex": bool(rtx) or bool(gtx and int(gtx.group(1)) >= 9),
            "hags": bool(rtx) or bool(gtx and int(gtx.group(1)) >= 10) or "RX 5" in n or "RX 6" in n or "RX 7" in n
            or "RX 9" in n or "ARC" in n, "nvidia": "NVIDIA" in n or "GEFORCE" in n}


BASE_RECOMMENDED = ["power_plan", "game_mode", "game_dvr", "windowed_opt", "vrr_windowed", "mouse_accel", "power_throttling",
                    "notifications_off", "gamebar_tips", "gamebar_controller", "sticky_keys", "filter_keys", "toggle_keys",
                    "delivery_optimization", "edge_background", "chrome_background", "store_autoupdate", "background_apps", "background_apps_11",
                    "widgets_off", "news_interests", "silent_apps", "tips_off", "welcome_experience", "finish_setup_nag",
                    "end_task", "file_extensions"]


def build_profile(scan: Any) -> Profile:
    raw = scan.raw if scan is not None else {}
    cpu_name = str((raw.get("cpu") or {}).get("name") or "")
    threads = (raw.get("cpu") or {}).get("threads")
    gpus = [g for g in raw.get("gpus") or [] if g.get("name")]
    from .scan import _is_basic_adapter, _is_virtual_adapter, rated_speed_from_parts
    real = [g for g in gpus if not _is_virtual_adapter(g["name"]) and not _is_basic_adapter(g["name"])]
    gpu = max(real, key=lambda g: gpu_info(g["name"]).tier, default=gpus[0] if gpus else {})
    gpu_name = str(gpu.get("name") or "")
    ram = raw.get("ram") or {}
    ram_gb = ram.get("total_gb")
    cpu, g, feat = cpu_info(cpu_name), gpu_info(gpu_name), _gpu_features(gpu_name)
    is_laptop = bool((raw.get("battery") or {}).get("present"))

    advice: list[Advice] = []
    cpu_limited = cpu.older and g.tier >= 2      # a 2018-19 CPU with a mid-range or better GPU
    if cpu_limited:
        headline = (f"Your {gpu_name or 'graphics card'} is much stronger than your {cpu_name or 'processor'}, so in fast "
                    "competitive games (Fortnite, CS2, VALORANT, Apex) the processor is usually what limits your FPS. "
                    "Everything that takes work off the CPU helps most.")
    elif g.tier <= 2 and not cpu.older:
        headline = "Your graphics card is usually the limit on this PC: lower graphics settings and resolution help most."
    else:
        headline = "This PC is fairly balanced: both graphics settings and background apps matter."

    # ---- memory
    speed = ram.get("speed_mhz")
    mtype = ram.get("type")
    if isinstance(speed, int) and mtype in (26, 34) and speed < (2000 if mtype == 26 else 4000):
        speed *= 2                                                   # reported at half speed on some PCs
    rated = rated_speed_from_parts(ram.get("modules") or [])
    if cpu.ram_sensitive:
        why = ("On Ryzen 1000/2000 processors the link between the CPU's cores (Infinity Fabric) runs at your RAM's speed, so "
               "faster RAM makes the processor itself faster. It matters more on this CPU than on almost any other.")
        if rated and isinstance(speed, int) and rated > speed + 50:
            advice.append(Advice("Turn on XMP: your RAM is running slower than it's rated", f"{why} Your RAM is rated "
                                 f"{rated} MHz but runs at {speed} MHz. Restart, press Del or F2, set XMP / D.O.C.P. to "
                                 "Profile 1, save with F10."))
        elif isinstance(speed, int) and speed <= 2933 and mtype == 26:
            advice.append(Advice(f"Faster RAM is the best-value upgrade for this PC", f"{why} Yours runs at {speed} MHz"
                                 + (" (its rated speed)" if rated and rated <= speed + 50 else "")
                                 + ". A 2 × 8 GB DDR4-3200 CL16 kit (with XMP switched on) is a cheap, noticeable upgrade for a "
                                 "Ryzen 2000. Check your motherboard's memory support list first.", "upgrade"))
    sticks = ram.get("sticks")
    if sticks == 1:
        advice.append(Advice("Add a second RAM stick", "One stick means single-channel memory, which holds back Ryzen and "
                             "Intel CPUs alike. A matching second stick doubles memory bandwidth.", "upgrade"))

    # ---- processor
    if cpu.vendor == "AMD":
        advice.append(Advice("Install the AMD chipset driver", "Windows Update doesn't always install it. Get it from "
                             "amd.com/support → Chipsets → AMD Socket AM4 (or AM5) → your chipset (for example B450 or X470). "
                             "It includes AMD's power-management driver for Ryzen.", "do"))
    if cpu_limited:
        advice.append(Advice("Take work off the processor", "Close background apps before playing (Game launcher), use "
                             "Performance mode in Fortnite, keep the High performance power plan, and turn off Game Bar "
                             "recording. Lowering graphics settings helps less on this PC than you'd expect, because the "
                             "graphics card is waiting for the processor.", "do", "launcher"))
    if cpu.vendor == "AMD" and cpu.family.startswith(("Zen (", "Zen+")) and not is_laptop:
        advice.append(Advice("Biggest upgrade for this PC: a newer AM4 processor", "Your motherboard's socket (AM4) also takes "
                             "the Ryzen 5000 series (for example Ryzen 5 5600 or Ryzen 7 5700X3D) after a BIOS update. In "
                             "CPU-heavy games that is usually a large FPS gain, with the same RAM, board and graphics card. "
                             "Check your board maker's CPU support list for the BIOS version needed.", "upgrade"))
    if isinstance(threads, int) and threads <= 12 and cpu_limited:
        advice.append(Advice("Keep Discord, browsers and launchers closed while playing", f"With {threads} threads, every "
                             "background app competes with the game for the processor.", "do", "launcher"))

    # ---- graphics card
    if feat["nvidia"] and gpu_name:
        bits = []
        if feat["reflex"]:
            bits.append("NVIDIA Reflex (On + Boost) in every game that has it: the biggest input-lag cut there is")
        if feat["dlss"]:
            bits.append("DLSS (Super Resolution) in games that have it: more FPS for little visual loss"
                        + (" (since your processor is the usual limit, DLSS helps less in esports games)" if cpu_limited else ""))
        if feat["dlss"] and not feat["frame_gen"]:
            bits.append("DLSS Frame Generation needs an RTX 40 or 50 card, so it isn't available on yours")
        if bits:
            advice.append(Advice(f"Use what your {gpu_name.replace('NVIDIA ', '')} supports", "; ".join(bits) + ".", "do", "tips"))
    vram = gpu.get("vram_gb")
    if isinstance(vram, (int, float)) and vram >= 8:
        advice.append(Advice(f"{vram:g} GB of graphics memory is enough for High textures", "Textures cost graphics memory, "
                             "not much speed: keep them on High at 1080p and 1440p.", "info"))

    recommended = list(BASE_RECOMMENDED)
    if feat["hags"]:
        recommended.append("hags")
    if not is_laptop:
        recommended.append("hibernate_off")
    if cpu.older:
        recommended += ["transparency_off", "visual_effects"]
    order = {"do": 0, "info": 1, "upgrade": 2}
    advice.sort(key=lambda a: order.get(a.level, 3))
    return Profile(cpu_name, gpu_name, ram_gb, cpu, g.label, headline, advice, recommended)
