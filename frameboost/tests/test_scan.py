"""Tests for turning scan data into warnings."""
from __future__ import annotations

import json
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from frameboost.demo import FakeWindows, demo_registry  # noqa: E402
from frameboost.scan import ScanResult, find_warnings, run_scan  # noqa: E402
from frameboost.system import MemoryRegistry  # noqa: E402
from frameboost.tweaks import HIGH_PERFORMANCE  # noqa: E402

TODAY = date(2026, 12, 4)


def test_demo_scan_reads_everything_and_warns_about_plan_game_mode_startup():
    r = run_scan(FakeWindows(), demo_registry(), TODAY)
    assert not r.errors
    assert r.power_plan == "Balanced" and r.game_mode_on is False and r.storage_type == "SSD"
    assert r.get("cpu", "name").startswith("AMD Ryzen") and r.get("ram", "total_gb") == 15.9
    text = " | ".join(w.message for w in r.warnings)
    assert "Balanced power plan" in text and "Game Mode is off" in text and "14 apps start" in text
    assert "driver" not in text                                     # Oct 2026 driver is recent


def test_laptop_on_battery_hdd_low_ram_old_driver_and_full_disk():
    win = FakeWindows()
    win.scan.update(battery={"present": True, "status": 1, "percent": 63}, ram={"total_gb": 7.4},
                    disks=[{"name": "HDD", "media": "HDD", "bus": "SATA", "system": True}],
                    system_free_gb=9.5, system_size_gb=237.0, startup_apps=4)
    win.scan["gpus"][0]["driver_date"] = "2025-01-10"
    win.active = HIGH_PERFORMANCE
    win.schemes[HIGH_PERFORMANCE] = "High performance"
    r = run_scan(win, MemoryRegistry(), TODAY)
    text = " | ".join(w.message for w in r.warnings)
    assert "on battery (63%)" in text and "hard drive (HDD)" in text and "7.4 GB of RAM" in text
    assert "9.5 GB free" in text and "about 23 months old" in text
    assert "power plan" not in text and "Game Mode" not in text and "start with Windows" not in text
    assert r.is_laptop and r.on_battery


def test_basic_display_driver_is_flagged():
    r = ScanResult(raw={"gpus": [{"name": "Microsoft Basic Display Adapter", "driver_date": "2006-06-21"}]})
    msgs = [w.message for w in find_warnings(r, TODAY)]
    assert any("basic display driver" in m for m in msgs) and not any("months old" in m for m in msgs)


def test_scan_survives_powershell_failure():
    class Broken(FakeWindows):
        def run(self, args, timeout=60):
            if args[0].startswith("powershell"):
                from frameboost.system import CommandResult
                return CommandResult(1, "", "Get-CimInstance : Access denied")
            return super().run(args, timeout)
    r = run_scan(Broken(), MemoryRegistry(), TODAY)
    assert r.errors and "Access denied" in r.errors[0] and r.power_plan == "Balanced"


def test_virtual_display_adapters_are_not_flagged():
    gpus = [{"name": "Microsoft Hyper-V Video", "driver_date": "2006-06-21"},
            {"name": "Microsoft Remote Display Adapter", "driver_date": "2006-06-21"},
            {"name": "Parsec Virtual Display Adapter", "driver_date": "2021-03-01"}]
    assert find_warnings(ScanResult(raw={"gpus": gpus}), TODAY) == []


def test_ram_rated_speed_from_part_numbers():
    from frameboost.scan import rated_speed_from_parts as rated
    assert rated([{"part": "CMK16GX4M2B3200C16"}, {"part": "CMK16GX4M2B3200C16"}]) == 3200
    assert rated([{"part": "F4-3600C16D-16GVKC"}]) == 3600
    assert rated([{"part": "KF436C17BBK2/16"}]) == 3600
    assert rated([{"part": "KF560C36BBE-16"}]) == 6000
    assert rated([{"part": "M378A1K43CB2-CTD"}]) is None             # plain OEM stick: unknown, don't guess
    assert rated([{"part": "CMK16GX4M2B3200C16"}, {"part": "??"}]) is None


def test_xmp_off_is_certain_when_part_number_says_so():
    win = FakeWindows()
    for m in win.scan["ram"]["modules"]:
        m["part"] = "CMK16GX4M2B3200C16"
    text = " | ".join(w.message for w in run_scan(win, demo_registry(), TODAY).warnings)
    assert "rated for 3200 MHz" in text and "runs at 2666 MHz" in text


def test_ram_at_rated_speed_gets_no_xmp_warning():
    text = " | ".join(w.message for w in run_scan(FakeWindows(), demo_registry(), TODAY).warnings)   # 2666 kit at 2666
    assert "XMP" not in text
