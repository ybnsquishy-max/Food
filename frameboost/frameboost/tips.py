"""Target FPS: in-game settings to reach the FPS you want, plus driver tips.

FrameBoost recommends settings; it doesn't edit game files (games overwrite their own settings files,
their formats change with updates, and anti-cheat-protected games shouldn't be touched). The advice
is based on widely used competitive settings and how strong this PC's graphics card is. It makes no
FPS predictions: the benchmark measures the real result.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

# --------------------------------------------------------------------------- graphics card strength


@dataclass
class GpuInfo:
    vendor: str           # NVIDIA / AMD / Intel / Unknown
    tier: int             # 1 entry-level … 4 high-end
    label: str            # how we describe it


TIER_WORDS = {1: "entry-level", 2: "mid-range", 3: "upper mid-range", 4: "high-end"}

# RTX model (last two digits) -> tier, per generation. "+" = Ti / SUPER.
_RTX = {2: {50: 1, 60: 2, 70: 2, "70+": 3, 80: 3},
        3: {50: 2, 60: 2, "60+": 3, 70: 3, 80: 4, 90: 4},
        4: {50: 2, 60: 3, 70: 4, 80: 4, 90: 4},
        5: {50: 2, 60: 3, 70: 4, 80: 4, 90: 4}}


def _nvidia_tier(kind: str, num: int, plus: bool) -> int:
    if kind == "MX":
        return 1
    if kind == "GTX":
        return 2 if num in (1070, 1080, 1660) else 1
    gen, model = num // 1000, num % 100
    table = _RTX.get(gen, _RTX[5] if gen > 5 else {})
    if plus and f"{model}+" in table:
        return table[f"{model}+"]
    return table.get(model, 4 if gen > 5 else 2)


def gpu_info(name: str) -> GpuInfo:
    n = name or ""
    laptop = bool(re.search(r"laptop|mobile|max-q|\bm\b", n, re.I))
    vendor, tier = "Unknown", 2
    m = re.search(r"\b(RTX|GTX|MX)\s*(\d{3,4})\s*(Ti|SUPER)?", n, re.I)
    if "nvidia" in n.lower() or m:
        vendor = "NVIDIA"
        if m:
            kind, num, plus = m.group(1).upper(), int(m.group(2)), bool(m.group(3))
            tier = _nvidia_tier(kind, num, plus)
    elif re.search(r"radeon|\bamd\b", n, re.I):
        vendor = "AMD"
        m = re.search(r"RX\s*(\d{3,4})", n, re.I)
        if m:
            num = int(m.group(1))
            level = num % 1000 // 100 if num >= 1000 else num // 100
            tier = 4 if level >= 8 or num >= 9070 else 3 if level == 7 else 2 if level == 6 or num in (5700,) else 1
        else:
            tier = 1                                           # Radeon built-in graphics
    elif re.search(r"intel", n, re.I):
        vendor = "Intel"
        tier = 2 if re.search(r"arc(\(tm\))?\s*[ab][57]", n, re.I) else 1
    if laptop and tier > 1:
        tier -= 1
    return GpuInfo(vendor, tier, f"{TIER_WORDS[tier]}{' laptop' if laptop else ''} graphics card")


# --------------------------------------------------------------------------- games

@dataclass
class Setting:
    name: str
    competitive: str      # for the highest FPS
    balanced: str         # a bit nicer looking, still fast
    note: str = ""


@dataclass
class Game:
    key: str
    name: str
    where: str                        # where the settings are in the game
    cap: str                          # how to cap FPS in this game ({fps} is filled in)
    settings: list[Setting]
    still_short: list[str]            # next steps if the target still isn't reached
    cpu_heavy: bool = False
    reflex: str = "NVIDIA Reflex Low Latency: On + Boost"
    notes: list[str] = field(default_factory=list)


GAMES: list[Game] = [
    Game("cs2", "Counter-Strike 2", "Settings → Video → Advanced Video",
         "Open the console (enable it under Settings → Game → Enable Developer Console) and type  fps_max {fps}",
         [Setting("Boost Player Contrast", "Enabled", "Enabled", "makes players easier to see; tiny cost"),
          Setting("Wait for Vertical Sync", "Disabled", "Disabled", "V-Sync adds input lag"),
          Setting("Multisampling Anti-Aliasing Mode", "None", "2x MSAA"),
          Setting("Global Shadow Quality", "Low", "Medium"),
          Setting("Dynamic Shadows", "Sun Only", "All"),
          Setting("Model / Texture Detail", "Low", "Medium"),
          Setting("Texture Filtering Mode", "Bilinear", "Anisotropic 4x"),
          Setting("Shader Detail", "Low", "Low"),
          Setting("Particle Detail", "Low", "Low"),
          Setting("Ambient Occlusion", "Disabled", "Disabled"),
          Setting("High Dynamic Range", "Performance", "Performance"),
          Setting("FidelityFX Super Resolution", "Disabled (Highest Quality)", "Disabled (Highest Quality)",
                  "turn on (Balanced/Performance) only if you're still short; it makes the image softer"),
          Setting("NVIDIA Reflex Low Latency", "Enabled + Boost", "Enabled")],
         ["Turn FidelityFX Super Resolution to Balanced, then Performance.",
          "Play at a lower resolution (many CS2 players use 1280×960 stretched).",
          "CS2 leans hard on the CPU: close background apps with the Game launcher, and check RAM speed (XMP) in the scan."],
         cpu_heavy=True),
    Game("valorant", "VALORANT", "Settings → Video → Graphics Quality",
         "Settings → Video → General → Limit FPS Always: On, Max FPS Always: {fps}",
         [Setting("Multithreaded Rendering", "On", "On", "uses more CPU cores; big gain on most PCs"),
          Setting("Material / Texture / Detail Quality", "Low", "Medium"),
          Setting("UI Quality", "Low", "Low"),
          Setting("Vignette", "Off", "Off"),
          Setting("VSync", "Off", "Off"),
          Setting("Anti-Aliasing", "None", "MSAA 2x"),
          Setting("Anisotropic Filtering", "1x", "4x"),
          Setting("Improve Clarity", "Off", "Off"),
          Setting("Experimental Sharpening", "Off", "Off"),
          Setting("Bloom / Distortion / Cast Shadows", "Off", "Off"),
          Setting("NVIDIA Reflex Low Latency", "On + Boost", "On")],
         ["VALORANT is usually limited by the CPU, not the graphics card: close background apps with the Game launcher.",
          "Check RAM speed (XMP/EXPO) and dual-channel RAM in the scan; both matter a lot in VALORANT.",
          "Make sure the High performance power plan is on (Tweaks)."],
         cpu_heavy=True),
    Game("fortnite", "Fortnite", "Settings → Graphics (the cog in the main menu)",
         "Settings → Display → Frame Rate Limit: {fps} FPS (pick the closest value)",
         [Setting("Rendering Mode", "Performance – Lower Graphical Fidelity", "DirectX 12",
                  "Performance mode is the single biggest FPS boost in Fortnite (restart the game after changing it)"),
          Setting("Quality presets", "Low (in Performance mode: Mesh Quality Low)", "Medium"),
          Setting("View Distance", "Far", "Far", "enemies stay visible; low cost"),
          Setting("Shadows", "Off", "Low"),
          Setting("Global Illumination / Reflections (Lumen)", "Off", "Off", "Lumen costs a lot of FPS"),
          Setting("Nanite Virtualized Geometry", "Off", "Off"),
          Setting("Anti-Aliasing & Super Resolution", "Off / TSR Low", "NVIDIA DLSS Balanced (RTX cards)"),
          Setting("Effects / Post Processing", "Low", "Low"),
          Setting("V-Sync / Motion Blur", "Off / Off", "Off / Off"),
          Setting("NVIDIA Reflex Low Latency", "On + Boost", "On")],
         ["Switch Rendering Mode to Performance if you haven't (restart Fortnite).",
          "On RTX cards in DirectX 12 mode, try DLSS Performance.",
          "Lower 3D Resolution to 85–90%."]),
    Game("apex", "Apex Legends", "Settings → Video",
         "Add the launch option  +fps_max {fps}  (Steam: right-click Apex → Properties → Launch options; EA app: My Collection → Apex → View properties)",
         [Setting("Display Mode", "Full Screen", "Full Screen", "lower input lag than borderless in Apex"),
          Setting("V-Sync", "Disabled", "Disabled"),
          Setting("Adaptive Resolution FPS Target", "0 (off)", "0 (off)",
                  "or set it to your target: Apex then lowers the resolution itself when FPS drops below it"),
          Setting("Anti-aliasing", "None", "TSAA"),
          Setting("Texture Streaming Budget", "Medium (or match your VRAM)", "High (8 GB+ VRAM)"),
          Setting("Texture Filtering", "Bilinear", "Anisotropic 4x"),
          Setting("Ambient Occlusion Quality", "Disabled", "Disabled"),
          Setting("Sun Shadow Coverage / Detail", "Low / Low", "Low / Low"),
          Setting("Spot Shadow Detail", "Disabled", "Low"),
          Setting("Volumetric Lighting / Dynamic Spot Shadows", "Disabled / Disabled", "Disabled / Disabled"),
          Setting("Model / Effects Detail", "Low / Low", "Medium / Low"),
          Setting("Impact Marks / Ragdolls", "Disabled / Low", "Low / Low"),
          Setting("NVIDIA Reflex", "Enabled + Boost", "Enabled")],
         ["Set Adaptive Resolution FPS Target to your target FPS.",
          "Lower Texture Streaming Budget if your graphics card has 6 GB of VRAM or less.",
          "Close background apps with the Game launcher."]),
    Game("overwatch", "Overwatch 2", "Options → Video (Video and Graphics Quality tabs)",
         "Options → Video → Frame Rate: Custom, Frame Rate Cap: {fps}",
         [Setting("Display Mode", "Fullscreen", "Fullscreen"),
          Setting("V-Sync / Triple Buffering", "Off / Off", "Off / Off"),
          Setting("Render Scale", "100%", "100%", "lower it, or use Dynamic Render Scale, only if you're still short"),
          Setting("Graphics Quality", "Low", "Medium"),
          Setting("Texture Quality", "Medium", "High (6 GB+ VRAM)", "costs VRAM, not much FPS"),
          Setting("Shadow Detail", "Off", "Low"),
          Setting("Model / Effects / Lighting Detail", "Low", "Medium"),
          Setting("Anti-alias Quality", "Low – FXAA", "Low – FXAA"),
          Setting("Local Fog / Dynamic Reflections / Local Reflections", "Low / Off / Off", "Low / Off / Off"),
          Setting("Ambient Occlusion", "Off", "Off"),
          Setting("NVIDIA Reflex Low Latency", "Enabled + Boost", "Enabled")],
         ["Turn on Dynamic Render Scale, or lower Render Scale to 75–85%.",
          "Close background apps with the Game launcher."]),
]


def game(key: str) -> Game:
    return next(g for g in GAMES if g.key == key)


# --------------------------------------------------------------------------- the plan

@dataclass
class Plan:
    game: Game
    target: int
    preset: str                       # "competitive" or "balanced"
    reason: str
    settings: list[tuple[str, str, str]]   # name, value, note
    cap: str
    still_short: list[str]
    driver: list[str]
    warnings: list[str]
    cap_fps: int = 0                  # the number to cap at


# Lowest input lag: the in-game settings that cut the time between a click and it showing on screen.
LOW_LAG: dict[str, list[str]] = {
    "cs2": ["NVIDIA Reflex Low Latency: Enabled + Boost (Settings → Video → Advanced Video)",
            "Display Mode: Fullscreen", "Wait for Vertical Sync: Disabled"],
    "valorant": ["NVIDIA Reflex Low Latency: On + Boost (Settings → Video → Graphics Quality)",
                 "Display Mode: Fullscreen", "V-Sync: Off",
                 "Raw Input Buffer: On (Settings → General → Mouse)"],
    "fortnite": ["NVIDIA Reflex Low Latency: On + Boost (Settings → Graphics)",
                 "Window Mode: Fullscreen (Settings → Display)", "V-Sync: Off"],
    "apex": ["NVIDIA Reflex: Enabled + Boost (Settings → Video)", "Display Mode: Full Screen", "V-Sync: Disabled"],
    "overwatch": ["NVIDIA Reflex Low Latency: Enabled + Boost (Options → Video)", "Display Mode: Fullscreen",
                  "V-Sync and Triple Buffering: Off", "Reduce Buffering: On",
                  "High Precision Mouse Input: On (Options → Controls)"],
}
LOW_LAG_GENERAL = [
    "With Reflex on, leave FPS unlimited or cap a few FPS under your refresh rate: both keep delay low. "
    "A G-SYNC/FreeSync screen with a cap just under its refresh rate gives low delay without tearing.",
    "Without Reflex (or on AMD): NVIDIA Control Panel → Low Latency Mode → Ultra; AMD Software → Radeon Anti-Lag → On.",
    "Plug the monitor into the graphics card, not the motherboard, and check Windows shows its full refresh rate (the Scan warns you).",
    "Mouse: set its polling rate to 1000 Hz or more in its own app. Wired, or a 'lightspeed'/2.4 GHz dongle, not Bluetooth.",
    "On the Tweaks page, press \"Tick the input-lag tweaks\".",
]

# Lowest ping: each game's own server choice (distance to the server is most of your ping).
LOW_PING: dict[str, str] = {
    "cs2": "Settings → Game → Max Acceptable Matchmaking Ping: about 50, so matchmaking keeps you on nearby servers.",
    "valorant": "Riot picks the closest server for ranked games. To watch your ping: Settings → Video → Stats → "
                "Network Round Trip Time → Text Only.",
    "fortnite": "Settings → Game → Matchmaking Region: pick the region with the lowest ping (shown next to each) instead of Auto.",
    "apex": "On the title screen (or the lobby menu), open Data Center and pick the one with the lowest ping and 0% packet loss.",
    "overwatch": "Battle.net app → the globe icon above the Play button: pick your nearest region.",
}

UNLIMITED = 0          # target 0 = no FPS limit: as fast as the PC can go

# How to switch the FPS limit off in each game (and the game's own ceiling, where it has one).
UNCAP = {"cs2": "Open the console (enable it under Settings → Game → Enable Developer Console) and type  fps_max 0",
         "valorant": "Settings → Video → General → Limit FPS Always: Off",
         "fortnite": "Settings → Display → Frame Rate Limit: Unlimited",
         "apex": "Remove any +fps_max launch option (Apex has its own limit of about 300 FPS that can't be raised)",
         "overwatch": "Options → Video → Frame Rate: Custom, Frame Rate Cap: 600 (the highest Overwatch 2 allows)"}


def choose_preset(target: int, tier: int) -> tuple[str, str]:
    if target == UNLIMITED:
        return "competitive", "No FPS limit: every setting is tuned for speed, so your PC runs the game as fast as it can."
    if target >= 240:
        return "competitive", f"{target} FPS is a very high target, so every setting is tuned for speed."
    if target >= 144:
        if tier >= 3:
            return "balanced", f"Your graphics card is strong enough to aim for {target} FPS with slightly nicer settings."
        return "competitive", f"To hold {target} FPS on this graphics card, settings are tuned for speed."
    if tier >= 2:
        return "balanced", f"{target} FPS leaves room for nicer-looking settings on this graphics card."
    return "competitive", f"On an entry-level graphics card, speed-focused settings give the best chance of a steady {target} FPS."


def make_plan(game_key: str, target: int, gpu_name: str = "", refresh_hz: int | None = None,
              cpu_threads: int | None = None) -> Plan:
    g = game(game_key)
    info = gpu_info(gpu_name)
    preset, reason = choose_preset(target, info.tier)
    settings = [(s.name, s.competitive if preset == "competitive" else s.balanced, s.note) for s in g.settings]
    cap_fps = target
    warnings: list[str] = []
    if target == UNLIMITED:
        warnings.append("Unlimited is the highest setting there is. Even top PCs reach hundreds of FPS, not thousands, and "
                        + (f"your screen shows at most {refresh_hz} frames a second. " if refresh_hz else "screens show 60–540 frames a second. ")
                        + "Extra frames still cut input lag a little, but your graphics card runs at 100%: hotter, louder, "
                        "and FPS jumps around more. Keep NVIDIA Reflex on.")
    if refresh_hz and target > refresh_hz:
        warnings.append(f"Your screen shows at most {refresh_hz} frames a second. More FPS than that still lowers input lag a "
                        "little, but you won't see the extra frames.")
    if refresh_hz and target == refresh_hz:
        cap_fps = max(30, refresh_hz - 3)
        warnings.append(f"Capping at {cap_fps} (just under your {refresh_hz} Hz) keeps G-SYNC/FreeSync working and avoids "
                        "tearing and V-Sync lag, if your screen supports variable refresh.")
    if g.cpu_heavy and cpu_threads and cpu_threads < 8:
        warnings.append(f"{g.name} relies heavily on the CPU, and yours has {cpu_threads} threads. Graphics settings help less "
                        "than usual; closing background apps helps more.")
    if gpu_name:
        warnings.insert(0, f"Your {gpu_name} is a {info.label}.")
    driver = []
    driver_cap = (f"Prefer a driver-level cap? NVIDIA Control Panel → Manage 3D settings → Max Frame Rate → {cap_fps}. "
                  "Use either this or the in-game cap, not both." if cap_fps else
                  "NVIDIA Control Panel → Manage 3D settings → Max Frame Rate → Off, and Vertical sync → Off, so nothing limits FPS.")
    if info.vendor in ("NVIDIA", "Unknown"):
        driver = ["Keep the driver current with the NVIDIA App (nvidia.com/en-us/software/nvidia-app/) or nvidia.com/drivers.",
                  "NVIDIA Control Panel → Manage 3D settings → Program Settings → (your game): Power management mode → "
                  "Prefer maximum performance.",
                  driver_cap,
                  "If a game has no Reflex option: Low Latency Mode → On.",
                  "Shader Cache Size → Driver Default (or 10 GB), so games stutter less after updates."]
    if info.vendor == "AMD":
        driver = ["Keep the driver current with AMD Software: Adrenalin Edition (amd.com/support).",
                  "AMD Software → Gaming → (your game): Radeon Anti-Lag On; " + (f"to cap at the driver, Frame Rate Target Control → {cap_fps}."
                  if cap_fps else "Frame Rate Target Control and Radeon Chill → Off, so nothing limits FPS.")]
    if info.vendor == "Intel":
        driver = ["Keep the driver current with Intel Graphics Software / Intel Arc Control (intel.com/arc-drivers)."]
    return Plan(g, target, preset, reason, settings, (UNCAP[g.key] if target == UNLIMITED else g.cap.format(fps=cap_fps)), g.still_short, driver, warnings, cap_fps)
