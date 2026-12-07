"""Tests for the Ping & network check (it only measures; it never changes anything)."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from frameboost import network  # noqa: E402
from frameboost.demo import FakeWindows  # noqa: E402
from frameboost.network import Connection, PingStats, analyse, parse_connection  # noqa: E402


def test_demo_check_finds_wifi_problems():
    win = FakeWindows()
    r = network.run_check(win)
    assert r.connection.wifi and r.connection.band == "2.4 GHz" and r.connection.signal == 54
    assert r.router.loss_pct == 5 and r.router.jitter > 5
    text = " ".join(f.message for f in r.findings)
    assert "Wi-Fi" in text and "2.4 GHz" in text and "Your own network is adding delay" in text
    # it only read and pinged: nothing else was run
    scripts = [c[-1] for c in win.calls if c and c[0].startswith("powershell")]
    assert all("#FB_NET" in s or "#FB_PING" in s for s in scripts)


def test_wired_and_healthy():
    c = Connection(adapter="Realtek PCIe 2.5GbE", gateway="192.168.0.1")
    f = analyse(c, PingStats("r", [1] * 20), PingStats("i", [12, 13, 12, 12] * 5))
    assert [x.severity for x in f] == ["good", "good"]
    assert "how far away the game's server is" in f[-1].message


def test_vpn_loss_and_spikes():
    c = Connection(adapter="TAP-NordVPN Windows Adapter V9", vpn=True)
    f = analyse(c, None, PingStats("i", [20, 80, 20, -1, 90, 20, -1, 25, 85, 20]))
    text = " ".join(x.message for x in f)
    assert "VPN" in text and "lost" in text and "jumps around" in text


def test_pings_blocked_is_not_called_a_problem():
    f = analyse(Connection(), PingStats("r", [-1] * 5), PingStats("i", [-1] * 5))
    assert all(x.severity == "info" for x in f)


def test_vpn_detection_and_wifi_parsing():
    c = parse_connection({"adapter": "WireGuard Tunnel", "medium": 0})
    assert c.vpn and not c.wifi
    # older Windows: no band line, work it out from the channel
    c = parse_connection({"medium": 9, "wifi": "Radio type : 802.11ac\nChannel : 44\nSignal : 91%"})
    assert c.band == "5 GHz" and c.signal == 91 and c.radio == "802.11ac"


def test_rejects_odd_addresses():
    with pytest.raises(ValueError):
        network.ping(FakeWindows(), "1.1.1.1'; Remove-Item x")
