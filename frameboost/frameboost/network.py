"""Ping & network check: measures, never changes anything.

Zero ping isn't possible: ping is the time data takes to reach the game's server and back, and most of it is distance
and the internet provider. What a PC *can* add on top is Wi-Fi delay and spikes, lost packets, a VPN, or downloads
filling the line. This finds those, by pinging the router (your own network) and a nearby internet server
(Cloudflare's 1.1.1.1, which answers from a data centre close to you), so you can tell which side a problem is on.

FrameBoost deliberately has no "ping booster" registry tweaks (Nagle, network throttling, TCP tweaks): they don't
lower ping to game servers on modern Windows, and games use UDP anyway.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from statistics import mean

from .launcher import _q
from .system import Runner, powershell

INTERNET_HOST = "1.1.1.1"
FALLBACK_HOST = "8.8.8.8"
_HOST = re.compile(r"^[A-Za-z0-9.:-]{1,253}$")
_VPN = re.compile(r"vpn|tap-|tap |wireguard|tunnel|openvpn|nordlynx|wintun|zerotier|tailscale|hamachi|proton|mullvad", re.I)

NET_PS = r"""#FB_NET
$ErrorActionPreference = 'SilentlyContinue'
$route = Get-NetRoute -DestinationPrefix '0.0.0.0/0' | Sort-Object { $_.RouteMetric + $_.InterfaceMetric } | Select-Object -First 1
$ad = $null; $wifi = ''
if ($route) { $ad = Get-NetAdapter -InterfaceIndex $route.InterfaceIndex }
if ($ad -and ([int]$ad.NdisPhysicalMedium -eq 9)) { $wifi = (netsh wlan show interfaces) -join "`n" }
[pscustomobject]@{ gateway = [string]$route.NextHop; adapter = [string]$ad.InterfaceDescription; name = [string]$ad.Name;
  link = [string]$ad.LinkSpeed; medium = [int]$ad.NdisPhysicalMedium; wifi = $wifi } | ConvertTo-Json -Compress
"""


def _ping_ps(host: str, count: int) -> str:
    return f"""#FB_PING {host}
$r = foreach ($i in 1..{count}) {{
  $p = Get-CimInstance Win32_PingStatus -Filter "Address='{_q(host)}' AND Timeout=1000"
  if ($p.StatusCode -eq 0) {{ [int]$p.ResponseTime }} else {{ -1 }}
  Start-Sleep -Milliseconds 150
}}
$r -join ','
"""


@dataclass
class PingStats:
    host: str
    samples: list[int]                    # milliseconds; -1 = no answer

    @property
    def ok(self) -> list[int]:
        return [s for s in self.samples if s >= 0]

    @property
    def loss_pct(self) -> float:
        return 100.0 * (len(self.samples) - len(self.ok)) / len(self.samples) if self.samples else 100.0

    @property
    def avg(self) -> float | None:
        return round(mean(self.ok), 1) if self.ok else None

    @property
    def jitter(self) -> float | None:
        """Average change between one ping and the next: what you feel as lag spikes."""
        ok = self.ok
        if len(ok) < 2:
            return None
        return round(mean(abs(a - b) for a, b in zip(ok, ok[1:])), 1)

    @property
    def worst(self) -> int | None:
        return max(self.ok) if self.ok else None


@dataclass
class Connection:
    adapter: str = ""
    name: str = ""
    link: str = ""
    gateway: str = ""
    wifi: bool = False
    signal: int | None = None             # %
    band: str = ""                        # "2.4 GHz", "5 GHz", "6 GHz"
    radio: str = ""                       # "802.11ax"
    vpn: bool = False


@dataclass
class Finding:
    severity: str                         # "warning" or "info" or "good"
    message: str
    fix: str = ""


@dataclass
class NetworkReport:
    connection: Connection
    router: PingStats | None
    internet: PingStats | None
    findings: list[Finding] = field(default_factory=list)


def parse_connection(data: dict) -> Connection:
    c = Connection(adapter=str(data.get("adapter") or ""), name=str(data.get("name") or ""), link=str(data.get("link") or ""),
                   gateway=str(data.get("gateway") or ""))
    c.wifi = int(data.get("medium") or 0) == 9 or bool(data.get("wifi"))
    c.vpn = bool(_VPN.search(c.adapter + " " + c.name))
    text = str(data.get("wifi") or "")
    # netsh's labels are translated on non-English Windows, so read the values by their shape instead.
    m = re.search(r"\b(\d{1,3})\s?%", text)
    c.signal = int(m.group(1)) if m else None
    m = re.search(r"\b(2[.,]4|5|6)\s?GHz", text)
    c.band = (m.group(1).replace(",", ".") + " GHz") if m else ""
    if not c.band:                        # older Windows doesn't print the band: work it out from the channel
        m = re.search(r":\s*(\d{1,3})\s*$", _line_with(text, ("Channel", "Kanal", "Canal")), re.M)
        if m:
            c.band = "2.4 GHz" if int(m.group(1)) <= 14 else "5 GHz"
    m = re.search(r"802\.11\s?(be|ax|ac|n|g|b|a)\b", text)
    c.radio = f"802.11{m.group(1)}" if m else ""
    return c


def _line_with(text: str, labels: tuple[str, ...]) -> str:
    return next((ln for ln in text.splitlines() if any(ln.strip().startswith(lb) for lb in labels)), "")


def read_connection(runner: Runner) -> Connection:
    res = powershell(runner, NET_PS, timeout=30)
    try:
        data = json.loads(res.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        data = {}
    return parse_connection(data if isinstance(data, dict) else {})


def ping(runner: Runner, host: str, count: int = 20) -> PingStats:
    if not _HOST.match(host):
        raise ValueError(f"Not a valid address: {host!r}")
    res = powershell(runner, _ping_ps(host, count), timeout=count * 3 + 30)
    samples = []
    for part in (res.stdout.strip().splitlines() or [""])[-1].split(","):
        try:
            samples.append(int(part))
        except ValueError:
            pass
    return PingStats(host, samples or [-1] * count)


def analyse(c: Connection, router: PingStats | None, internet: PingStats | None) -> list[Finding]:
    f: list[Finding] = []
    if c.vpn:
        f.append(Finding("warning", f"A VPN is carrying your internet traffic ({c.adapter or c.name}). VPNs usually add ping, "
                                    "because your data takes a detour through the VPN's server.",
                         "Turn the VPN off while you play"))
    if c.wifi:
        weak = c.signal is not None and c.signal < 60
        f.append(Finding("warning" if weak or (router and (router.loss_pct > 0 or (router.jitter or 0) > 5)) else "info",
                         "You're on Wi-Fi" + (f" with a weak signal ({c.signal}%)" if weak else "") + ". Wi-Fi adds a few "
                         "milliseconds and, worse, sudden spikes and lost packets when the air is busy. A network cable is the "
                         "single biggest ping fix.",
                         "Use an Ethernet cable to the router (or a powerline adapter if the router is far away)"))
        if c.band == "2.4 GHz":
            f.append(Finding("warning", "Your Wi-Fi is on the 2.4 GHz band, which is slower and more crowded (neighbours, "
                                        "microwaves, Bluetooth).",
                             "Connect to your router's 5 GHz network (often the same name with \"5G\" at the end)"))
    if router and router.ok:
        if router.loss_pct > 0 or (router.avg or 0) > 5 or (router.jitter or 0) > 5:
            f.append(Finding("warning", f"Your own network is adding delay: the router answers in {router.avg} ms on average "
                                        f"(worst {router.worst} ms, {router.loss_pct:.0f}% lost). On a cable it's about 1 ms.",
                             "Use a cable, move closer to the router, or restart the router"))
        else:
            f.append(Finding("good", f"Your own network is fine: the router answers in {router.avg} ms, steadily."))
    elif router:
        f.append(Finding("info", "The router didn't answer pings. Some routers ignore them, so this alone isn't a problem."))
    if internet and internet.ok:
        if internet.loss_pct >= 5:
            f.append(Finding("warning", f"{internet.loss_pct:.0f}% of pings to the internet were lost. Lost packets show up in "
                                        "games as rubber-banding and shots that don't register.",
                             "If the router is fine (above), it's your internet line: restart the router, then contact your provider"))
        if (internet.jitter or 0) > 10:
            f.append(Finding("warning", f"Your ping jumps around a lot (it changes by {internet.jitter} ms between pings). "
                                        "That's usually something downloading or streaming on your network.",
                             "Pause downloads (Steam, Epic, Windows Update, cloud sync) and streams on other devices while you play"))
        if (internet.avg or 0) > 40:
            f.append(Finding("info", f"Reaching the nearest internet hub takes {internet.avg} ms, which is slow. That part comes "
                                     "from your internet line (mobile/satellite internet, or a busy provider), not your PC.",
                             "If you can, a fibre or cable connection lowers this; pick the nearest game server region"))
        elif not any(x.severity == "warning" for x in f):
            f.append(Finding("good", f"Your internet connection is in good shape ({internet.avg} ms to the nearest hub). Your "
                                     "ping in games now mostly depends on how far away the game's server is."))
    elif internet:
        f.append(Finding("info", "Pings to the internet got no answer. A firewall may be blocking pings; that doesn't mean games "
                                 "can't connect."))
    return f


def run_check(runner: Runner, count: int = 20) -> NetworkReport:
    c = read_connection(runner)
    router = ping(runner, c.gateway, count) if c.gateway and _HOST.match(c.gateway) else None
    internet = ping(runner, INTERNET_HOST, count)
    if not internet.ok:
        internet = ping(runner, FALLBACK_HOST, count)
    return NetworkReport(c, router, internet, analyse(c, router, internet))
