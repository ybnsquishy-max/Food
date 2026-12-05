"""Write Target FPS settings straight into Fortnite's settings file (GameUserSettings.ini), and carry the same
settings to other PCs with a small profile file.

GameUserSettings.ini is your own settings file in %LOCALAPPDATA%, the same file Fortnite's Settings menu writes.
It isn't one of Fortnite's program files, so Easy Anti-Cheat doesn't check it. Rules:
  * Fortnite must be closed (it rewrites the file when it exits);
  * only settings that are already in the file are changed: nothing is added, and the rest of the file
    (layout, other settings, other sections) is left exactly as it was;
  * the original value of every setting FrameBoost changes is saved in backup.json first, so Undo puts back
    just those settings (anything Fortnite saved since, like your sensitivity or resolution, is kept).
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any

from .system import IS_WINDOWS
from .tweaks import Risk, Tweak, TweakContext, TweakStatus

INI_RELATIVE = Path("FortniteGame") / "Saved" / "Config" / "WindowsClient" / "GameUserSettings.ini"
GAME_PROCESS = "FortniteClient-Win64-Shipping"
TWEAK_ID = "fortnite_settings"
BACKUP_KIND = "fortnite_ini"
PROFILE_KIND = "frameboost-fortnite-profile"

# Unreal Engine scalability levels: 0 Low, 1 Medium, 2 High, 3 Epic (View Distance: Near, Medium, Far, Epic).
# View distance stays Far: enemies stay visible, and it costs little.
PRESETS: dict[str, dict[str, str]] = {
    "competitive": {"sg.ViewDistanceQuality": "2", "sg.ShadowQuality": "0", "sg.GlobalIlluminationQuality": "0",
                    "sg.ReflectionQuality": "0", "sg.AntiAliasingQuality": "0", "sg.PostProcessQuality": "0",
                    "sg.EffectsQuality": "0", "sg.FoliageQuality": "0", "sg.ShadingQuality": "0", "sg.TextureQuality": "1",
                    "bUseVSync": "False", "bMotionBlur": "False",
                    # Rendering Mode: Performance (only written if your file already has both lines)
                    "PreferredRHI": "dx11", "PreferredFeatureLevel": "es31"},
    "balanced": {"sg.ViewDistanceQuality": "2", "sg.ShadowQuality": "1", "sg.GlobalIlluminationQuality": "0",
                 "sg.ReflectionQuality": "0", "sg.AntiAliasingQuality": "1", "sg.PostProcessQuality": "0",
                 "sg.EffectsQuality": "0", "sg.FoliageQuality": "0", "sg.ShadingQuality": "1", "sg.TextureQuality": "2",
                 "bUseVSync": "False", "bMotionBlur": "False"},     # Rendering Mode left as you have it
}
RHI_KEYS = ("PreferredRHI", "PreferredFeatureLevel")             # always changed together, or not at all
MANAGED_KEYS = sorted(set(PRESETS["competitive"]) | {"FrameRateLimit"})
LABELS = {"sg.ViewDistanceQuality": "View distance", "sg.ShadowQuality": "Shadows",
          "sg.GlobalIlluminationQuality": "Global illumination (Lumen)", "sg.ReflectionQuality": "Reflections",
          "sg.AntiAliasingQuality": "Anti-aliasing", "sg.PostProcessQuality": "Post processing",
          "sg.EffectsQuality": "Effects", "sg.FoliageQuality": "Foliage", "sg.ShadingQuality": "Shading",
          "sg.TextureQuality": "Textures", "bUseVSync": "V-Sync", "bMotionBlur": "Motion blur",
          "FrameRateLimit": "Frame rate limit", "PreferredRHI": "Rendering mode",
          "PreferredFeatureLevel": "Rendering mode (feature level)"}
_SAFE_VALUE = re.compile(r"^[A-Za-z0-9._-]{1,32}$")


def default_path() -> Path | None:
    """Fortnite's settings file for the signed-in Windows user, if it exists. Only the real app calls this."""
    base = os.environ.get("LOCALAPPDATA")
    if not IS_WINDOWS or not base:
        return None
    p = Path(base) / INI_RELATIVE
    return p if p.is_file() else None


def wanted_values(preset: str, fps_cap: int | None) -> dict[str, str]:
    values = dict(PRESETS[preset])
    values["FrameRateLimit"] = f"{float(fps_cap or 0):.6f}"
    return values


def describe(key: str, value: str) -> str:
    """A setting's value as Fortnite's menu shows it."""
    if key == "FrameRateLimit":
        try:
            v = float(value or 0)
        except ValueError:
            return value
        return "Unlimited" if v == 0 else f"{v:g} FPS"
    if key == "sg.ViewDistanceQuality":
        return {"0": "Near", "1": "Medium", "2": "Far", "3": "Epic"}.get(value, value)
    if key.startswith("sg."):
        return {"0": "Low", "1": "Medium", "2": "High", "3": "Epic"}.get(value, value)
    if key == "PreferredRHI":
        return {"dx11": "DirectX 11 / Performance", "dx12": "DirectX 12"}.get(value.lower(), value)
    if key == "PreferredFeatureLevel":
        return {"es31": "Performance", "sm5": "DirectX 11", "sm6": "DirectX 12"}.get(value.lower(), value)
    return {"true": "On", "false": "Off"}.get(value.lower(), value)


# --------------------------------------------------------------------------- editing the file without disturbing it

_LINE = re.compile(r"^(\s*)([^=;#\[\s][^=]*?)(\s*=\s*)(.*?)(\r?\n)?$")


def _decode(raw: bytes) -> tuple[str, str]:
    if raw.startswith(b"\xff\xfe") or raw.startswith(b"\xfe\xff"):
        return raw.decode("utf-16"), "utf-16"
    if raw.startswith(b"\xef\xbb\xbf"):
        return raw[3:].decode("utf-8"), "utf-8-sig"
    try:
        return raw.decode("utf-8"), "utf-8"
    except UnicodeDecodeError:
        return raw.decode("cp1252"), "cp1252"


def _encode(text: str, enc: str) -> bytes:
    if enc == "utf-16":
        return text.encode("utf-16")
    if enc == "utf-8-sig":
        return b"\xef\xbb\xbf" + text.encode("utf-8")
    return text.encode(enc)


def read_values(raw: bytes, keys: list[str] | None = None) -> dict[str, str]:
    """The current value of each setting FrameBoost manages (first occurrence wins, like Unreal)."""
    keys = MANAGED_KEYS if keys is None else keys
    text, _ = _decode(raw)
    out: dict[str, str] = {}
    for line in text.splitlines(keepends=True):
        m = _LINE.match(line)
        if m and m.group(2) in keys and m.group(2) not in out:
            out[m.group(2)] = m.group(4).strip()
    return out


def set_existing(raw: bytes, values: dict[str, str]) -> tuple[bytes, list[str], list[str]]:
    """Change only settings already in the file. Returns (new bytes, changed keys, keys not in the file)."""
    text, enc = _decode(raw)
    lines = text.splitlines(keepends=True)
    changed: list[str] = []
    seen: set[str] = set()
    for i, line in enumerate(lines):
        m = _LINE.match(line)
        if not m or m.group(2) not in values or m.group(2) in seen:
            continue
        key = m.group(2)
        seen.add(key)
        if not _same(m.group(4), values[key]):
            lines[i] = f"{m.group(1)}{key}{m.group(3)}{values[key]}{m.group(5) or ''}"
            changed.append(key)
    missing = [k for k in values if k not in seen]
    return _encode("".join(lines), enc), changed, missing


def _same(a: str, b: str) -> bool:
    try:
        return float(a) == float(b)
    except ValueError:
        return a.strip().lower() == b.strip().lower()


def _usable(values: dict[str, str], current: dict[str, str]) -> dict[str, str]:
    """Only managed keys with plain values; the two Rendering Mode lines only as a pair that's in the file."""
    out = {k: v for k, v in values.items() if k in MANAGED_KEYS and _SAFE_VALUE.match(v)}
    if not all(k in current for k in RHI_KEYS) or not all(k in out for k in RHI_KEYS):
        for k in RHI_KEYS:
            out.pop(k, None)
    return out


# --------------------------------------------------------------------------- the tweak (backed up, undoable)

class FortniteSettingsTweak(Tweak):
    id = TWEAK_ID
    name = "Fortnite settings file"
    what_it_does = "Writes graphics settings and the frame rate limit into Fortnite's GameUserSettings.ini."
    risk: Risk = "safe"

    def __init__(self, path: Path | str, values: dict[str, str]) -> None:
        self.path = Path(path)
        self.values = dict(values)

    def available(self, ctx: TweakContext) -> str | None:
        if not self.path.is_file():
            return f"Fortnite's settings file wasn't found ({self.path}). Start Fortnite once, then try again."
        return None

    def status(self, ctx: TweakContext) -> TweakStatus:
        try:
            current = read_values(self.path.read_bytes())
        except OSError as exc:
            return TweakStatus(None, f"Couldn't read the file: {exc}")
        want = _usable(self.values, current)
        diff = [k for k, v in want.items() if k in current and not _same(current[k], v)]
        return TweakStatus(not diff, "Matches" if not diff else f"{len(diff)} setting(s) differ")

    def preview(self) -> list[tuple[str, str, str]]:
        """(setting, now, after) for every setting that would change."""
        current = read_values(self.path.read_bytes())
        want = _usable(self.values, current)
        return [(LABELS.get(k, k), describe(k, current[k]), describe(k, v))
                for k, v in want.items() if k in current and not _same(current[k], v)]

    def apply(self, ctx: TweakContext, option: str | None = None) -> str:
        from .launcher import is_running
        if is_running(ctx.runner, GAME_PROCESS):
            raise RuntimeError("Fortnite is running. Close it first (it rewrites this file when it exits).")
        raw = self.path.read_bytes()
        current = read_values(raw)
        want = _usable(self.values, current)
        new, changed, missing = set_existing(raw, want)
        if not changed:
            return "Fortnite already uses these settings. Nothing changed."
        # Back up the original value of each setting before changing it. The first original is kept:
        # applying again (say with a different FPS) never replaces it with FrameBoost's own value.
        entry = ctx.backup.record(self.id, BACKUP_KIND, {"path": str(self.path), "original": {}})
        if os.path.normcase(entry["path"]) != os.path.normcase(str(self.path)):
            raise RuntimeError(f"Undo the Fortnite changes made to {entry['path']} first, then use a different file.")
        originals = dict(entry["original"])
        for k in changed:
            originals.setdefault(k, current[k])
        ctx.backup.update(entry, original=originals)
        try:
            _write(self.path, new)
        except PermissionError as exc:
            raise RuntimeError("Windows didn't let FrameBoost change the file. If it's set to read-only, untick "
                               "Read-only in its Properties and try again.") from exc
        ctx.log.info("APPLY   %s: %s  %s", self.id, self.path,
                     ", ".join(f"{k}: {current[k]} -> {want[k]}" for k in changed))
        msg = f"Changed {len(changed)} Fortnite setting{'s' if len(changed) != 1 else ''}."
        left = [k for k in missing if k not in RHI_KEYS]
        if left:
            msg += f" Not in your file, so left alone: {', '.join(LABELS.get(k, k) for k in left)}."
        return msg + " Start Fortnite to use them."

    def register_restore(self, backup: Any, ctx: TweakContext) -> None:
        register_restore(backup, ctx)


def register_restore(backup: Any, ctx: TweakContext) -> None:
    """Registered at start-up (not only when the Fortnite page is used), so Undo works after a restart."""
    def restore(e: dict[str, Any]) -> str:
        from .launcher import is_running
        if is_running(ctx.runner, GAME_PROCESS):
            raise RuntimeError("Fortnite is running. Close it, then press Undo again.")
        path = Path(e["path"])
        if not path.is_file():
            return f"{path} no longer exists, so there was nothing to put back"
        new, changed, _ = set_existing(path.read_bytes(), {k: v for k, v in e["original"].items() if _SAFE_VALUE.match(v)})
        if changed:
            _write(path, new)
        return f"Fortnite settings put back in {path} ({len(changed)} changed)"
    backup.register_handler(BACKUP_KIND, restore)


def _write(path: Path, data: bytes) -> None:
    tmp = path.with_name(path.name + ".frameboost-tmp")
    tmp.write_bytes(data)
    os.replace(tmp, path)


# --------------------------------------------------------------------------- profiles for your other PCs

def export_profile(ini: Path, dest: Path) -> int:
    """Save this PC's Fortnite settings (only the ones FrameBoost manages) to a small JSON file."""
    values = read_values(Path(ini).read_bytes())
    if not values:
        raise ValueError("That file doesn't contain any Fortnite graphics settings.")
    Path(dest).write_text(json.dumps({"kind": PROFILE_KIND, "version": 1, "values": values}, indent=2), encoding="utf-8")
    return len(values)


def load_profile(src: Path) -> dict[str, str]:
    """Read a profile made by export_profile. Unknown settings and odd values are ignored."""
    try:
        data = json.loads(Path(src).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError(f"Couldn't read that profile ({exc}).") from exc
    if not isinstance(data, dict) or data.get("kind") != PROFILE_KIND or not isinstance(data.get("values"), dict):
        raise ValueError("That isn't a FrameBoost Fortnite profile.")
    values = {str(k): str(v) for k, v in data["values"].items() if k in MANAGED_KEYS and _SAFE_VALUE.match(str(v))}
    if not values:
        raise ValueError("That profile has no settings FrameBoost can use.")
    return values


SAMPLE_INI = """[ScalabilityGroups]
sg.ResolutionQuality=100.000000
sg.ViewDistanceQuality=3
sg.AntiAliasingQuality=3
sg.ShadowQuality=3
sg.GlobalIlluminationQuality=3
sg.ReflectionQuality=3
sg.PostProcessQuality=3
sg.TextureQuality=3
sg.EffectsQuality=3
sg.FoliageQuality=3
sg.ShadingQuality=3

[/Script/FortniteGame.FortGameUserSettings]
ResolutionSizeX=1920
ResolutionSizeY=1080
FrameRateLimit=0.000000
bUseVSync=True
bMotionBlur=True
bShowGrass=True
FullscreenMode=1

[D3DRHIPreference]
PreferredRHI=dx12
PreferredFeatureLevel=sm6
"""
