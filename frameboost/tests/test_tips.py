"""Tests for the Target FPS advice."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from frameboost.tips import GAMES, gpu_info, make_plan  # noqa: E402


@pytest.mark.parametrize("name,vendor,tier", [
    ("NVIDIA GeForce RTX 4090", "NVIDIA", 4), ("NVIDIA GeForce RTX 4070 SUPER", "NVIDIA", 4), ("NVIDIA GeForce RTX 4060", "NVIDIA", 3),
    ("NVIDIA GeForce RTX 3060 Ti", "NVIDIA", 3), ("NVIDIA GeForce RTX 3060", "NVIDIA", 2), ("NVIDIA GeForce RTX 3080", "NVIDIA", 4),
    ("NVIDIA GeForce RTX 2070 SUPER", "NVIDIA", 3), ("NVIDIA GeForce RTX 2060", "NVIDIA", 2), ("NVIDIA GeForce GTX 1660 SUPER", "NVIDIA", 2),
    ("NVIDIA GeForce GTX 1650", "NVIDIA", 1), ("NVIDIA GeForce GTX 1060 6GB", "NVIDIA", 1), ("NVIDIA GeForce RTX 5070", "NVIDIA", 4),
    ("NVIDIA GeForce RTX 4060 Laptop GPU", "NVIDIA", 2), ("NVIDIA GeForce MX450", "NVIDIA", 1),
    ("AMD Radeon RX 7800 XT", "AMD", 4), ("AMD Radeon RX 6700 XT", "AMD", 3), ("AMD Radeon RX 6600", "AMD", 2),
    ("AMD Radeon RX 580", "AMD", 1), ("AMD Radeon(TM) Graphics", "AMD", 1), ("Intel(R) Arc(TM) A750 Graphics", "Intel", 2),
    ("Intel(R) UHD Graphics 770", "Intel", 1), ("Something Unknown", "Unknown", 2)])
def test_gpu_strength(name, vendor, tier):
    info = gpu_info(name)
    assert (info.vendor, info.tier) == (vendor, tier)


def test_high_target_on_midrange_card_uses_speed_settings():
    p = make_plan("cs2", 240, "NVIDIA GeForce RTX 3060", refresh_hz=240)
    assert p.preset == "competitive" and ("Global Shadow Quality", "Low", "") in p.settings
    assert "fps_max 237" in p.cap                                   # just under 240 Hz for G-SYNC
    assert any("RTX 3060 is a mid-range" in w for w in p.warnings)
    assert any("Max Frame Rate → 237" in d for d in p.driver)


def test_strong_card_at_144_gets_balanced_and_no_fake_numbers():
    p = make_plan("fortnite", 144, "NVIDIA GeForce RTX 4070", refresh_hz=165)
    assert p.preset == "balanced" and "144" in p.cap
    text = " ".join(v for _, v, _ in p.settings) + " ".join(p.warnings)
    assert "DLSS" in text
    assert "you'll get" not in text.lower()


def test_target_above_refresh_rate_is_explained():
    p = make_plan("valorant", 360, "NVIDIA GeForce RTX 4080", refresh_hz=144, cpu_threads=6)
    assert any("at most 144 frames" in w for w in p.warnings)
    assert any("relies heavily on the CPU" in w for w in p.warnings)


def test_every_game_has_cap_and_reflex_and_next_steps():
    for g in GAMES:
        p = make_plan(g.key, 144, "NVIDIA GeForce RTX 3060")
        assert "144" in p.cap and p.still_short
        assert any("Reflex" in name for name, _, _ in p.settings)


def test_amd_card_gets_amd_driver_advice():
    p = make_plan("apex", 144, "AMD Radeon RX 6600")
    assert "AMD Software" in " ".join(p.driver) and "NVIDIA Control Panel" not in " ".join(p.driver)


def test_unlimited_target_turns_every_limit_off():
    from frameboost.tips import UNLIMITED, make_plan
    for key in ("cs2", "valorant", "fortnite", "apex", "overwatch"):
        p = make_plan(key, UNLIMITED, "NVIDIA GeForce RTX 3060", 144, 12)
        assert p.preset == "competitive" and p.cap_fps == 0
        assert "{fps}" not in p.cap and "0" in p.cap or "Off" in p.cap or "Unlimited" in p.cap or "600" in p.cap
        assert any("Unlimited is the highest" in w for w in p.warnings)
        assert any("Max Frame Rate → Off" in d for d in p.driver)


def test_unlimited_writes_no_limit_to_fortnite():
    from frameboost.fortnite import wanted_values
    assert wanted_values("competitive", 0)["FrameRateLimit"] == "0.000000"


def test_every_game_has_low_lag_settings():
    from frameboost.tips import GAMES, LOW_LAG
    for g in GAMES:
        assert any("Reflex" in line for line in LOW_LAG[g.key])
        assert any("Fullscreen" in line or "Full Screen" in line for line in LOW_LAG[g.key])


def test_low_lag_tweaks_exist_and_are_reversible():
    from frameboost.tweaks import ALL_TWEAKS
    ids = {t.id: t for t in ALL_TWEAKS}
    for tid in ("power_plan", "game_mode", "game_dvr", "windowed_opt", "mouse_accel"):
        assert ids[tid].reversible
