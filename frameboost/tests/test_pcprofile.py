"""PC-specific advice (built from the scan; never predicts FPS)."""
from __future__ import annotations

import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from frameboost.demo import FakeWindows, demo_registry  # noqa: E402
from frameboost.pcprofile import build_profile, cpu_info  # noqa: E402
from frameboost.scan import run_scan  # noqa: E402
from frameboost.tweaks import ALL_TWEAKS  # noqa: E402


def test_cpu_families():
    assert cpu_info("AMD Ryzen 5 2600 Six-Core Processor").family.startswith("Zen+")
    assert cpu_info("AMD Ryzen 5 2600 Six-Core Processor").ram_sensitive
    assert cpu_info("AMD Ryzen 7 5800X3D 8-Core Processor").family.startswith("Zen 3")
    assert not cpu_info("AMD Ryzen 7 5800X3D 8-Core Processor").older
    assert cpu_info("AMD Ryzen 5 2400G with Radeon Vega Graphics").family.startswith("Zen (")
    assert cpu_info("Intel(R) Core(TM) i7-8700K CPU @ 3.70GHz").older
    assert not cpu_info("13th Gen Intel(R) Core(TM) i5-13600K").older


def test_ryzen_2600_rtx_2070_profile():
    p = build_profile(run_scan(FakeWindows(), demo_registry(), date(2026, 12, 10)))
    assert "RTX 2070" in p.gpu_name and "2600" in p.cpu_name
    assert "processor is usually what limits" in p.headline
    titles = " | ".join(a.title for a in p.advice)
    assert "Faster RAM" in titles and "chipset" in titles and "AM4" in titles and "RTX 2070" in titles
    text = " ".join(a.text for a in p.advice)
    assert "Frame Generation needs an RTX 40" in text and "Reflex" in text
    assert "FPS" not in p.headline.replace("FPS (", "").replace("limits your FPS", "")    # no FPS predictions
    ids = {t.id for t in ALL_TWEAKS}
    assert set(p.recommended) <= ids and "hags" in p.recommended and "hibernate_off" in p.recommended


def test_xmp_advice_when_part_number_is_faster():
    win = FakeWindows()
    for m in win.scan["ram"]["modules"]:
        m["part"] = "CMK16GX4M2B3200C16"
    p = build_profile(run_scan(win, demo_registry(), date(2026, 12, 10)))
    assert p.advice[0].title.startswith("Turn on XMP") and "rated 3200 MHz but runs at 2666 MHz" in p.advice[0].text


def test_no_scan_is_safe():
    p = build_profile(None)
    assert p.recommended and p.cpu.vendor == "Unknown"
