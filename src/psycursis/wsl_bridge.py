"""WSL2 -> Windows host bridge detection and CDP endpoint probing."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import subprocess
import urllib.parse
import urllib.request
from collections.abc import Sequence
from pathlib import Path

logger = logging.getLogger(__name__)

_WINDOWS_BROWSER_PATHS = (
    "/mnt/c/Program Files/Google/Chrome/Application/chrome.exe",
    "/mnt/c/Program Files (x86)/Google/Chrome/Application/chrome.exe",
    "/mnt/c/Program Files/Microsoft/Edge/Application/msedge.exe",
    "/mnt/c/Program Files (x86)/Microsoft/Edge/Application/msedge.exe",
)


def is_wsl2(proc_version_text: str | None = None) -> bool:
    """Return True if running inside WSL2."""
    text = proc_version_text
    if text is None:
        try:
            text = Path("/proc/version").read_text(encoding="utf-8", errors="replace")
        except OSError:
            return False
    lower = text.lower()
    return "microsoft" in lower or "wsl2" in lower


def _read_resolv_conf() -> str:
    try:
        return Path("/etc/resolv.conf").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def _read_default_route() -> str:
    try:
        out = subprocess.check_output(
            ["ip", "route", "show", "default"],
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=1.5,
        )
        return out
    except Exception:
        return ""


def _detect_windows_browsers() -> list[str]:
    found = [p for p in _WINDOWS_BROWSER_PATHS if os.path.exists(p)]
    # Check per-user LocalAppData Chrome/Edge installs if /mnt/c/Users exists.
    users_dir = Path("/mnt/c/Users")
    if users_dir.is_dir():
        try:
            for user_entry in users_dir.iterdir():
                if not user_entry.is_dir():
                    continue
                for rel in (
                    "AppData/Local/Google/Chrome/Application/chrome.exe",
                    "AppData/Local/Microsoft/Edge/Application/msedge.exe",
                ):
                    candidate = user_entry / rel
                    if candidate.exists():
                        found.append(str(candidate))
        except OSError as exc:
            logger.debug("Scanning WSL2 Windows browser dirs failed: %s", exc)
    return found


def detect_wsl_networking_mode(
    proc_version_text: str | None = None,
    resolv_conf_text: str | None = None,
    route_output: str | None = None,
) -> dict[str, object]:
    """Detect WSL2 networking mode (mirrored vs nat) and Windows host IP candidates."""
    wsl = is_wsl2(proc_version_text)
    if not wsl:
        return {
            "is_wsl2": False,
            "networking_mode": "non_wsl",
            "windows_host_candidates": ["127.0.0.1"],
            "detected_windows_browsers": [],
        }

    resolv = resolv_conf_text if resolv_conf_text is not None else _read_resolv_conf()
    route = route_output if route_output is not None else _read_default_route()

    nameservers = re.findall(r"^\s*nameserver\s+([0-9.]+)", resolv, flags=re.MULTILINE)
    gateways = re.findall(r"default\s+via\s+([0-9.]+)", route)

    # WSL2 mirrored networking uses DNS proxy 10.255.255.254 and shares localhost (127.0.0.1).
    if "10.255.255.254" in nameservers:
        mode = "mirrored"
        candidates = ["127.0.0.1"]
        for ip in gateways:
            if ip not in candidates:
                candidates.append(ip)
    else:
        mode = "nat"
        candidates = []
        for ip in (*gateways, *nameservers):
            if ip and ip not in candidates:
                candidates.append(ip)
        if "127.0.0.1" not in candidates:
            candidates.append("127.0.0.1")

    return {
        "is_wsl2": True,
        "networking_mode": mode,
        "windows_host_candidates": candidates,
        "detected_windows_browsers": _detect_windows_browsers(),
    }


def _probe_one_cdp(host: str, port: int, timeout: float) -> dict[str, object] | None:
    url = f"http://{host}:{port}"
    version_url = f"{url}/json/version"
    try:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(version_url, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        return {
            "url": url,
            "host": host,
            "port": port,
            "browser": data.get("Browser"),
            "protocol_version": data.get("Protocol-Version"),
            "ws_url": data.get("webSocketDebuggerUrl"),
        }
    except Exception:
        return None


async def probe_cdp_endpoints(
    ports: Sequence[int] = (9222, 9223, 9229),
    hosts: Sequence[str] | None = None,
    timeout: float = 0.4,
) -> list[dict[str, object]]:
    """Probe candidate hosts and ports concurrently for live Chromium/Electron CDP endpoints."""
    raw_candidates = detect_wsl_networking_mode()["windows_host_candidates"]
    target_hosts = list(hosts) if hosts is not None else (list(raw_candidates) if isinstance(raw_candidates, list) else [])
    tasks = [
        asyncio.to_thread(_probe_one_cdp, host, int(port), timeout)
        for host in target_hosts
        for port in ports
    ]
    results = await asyncio.gather(*tasks)
    return [r for r in results if r is not None]


def generate_windows_launch_commands(
    port: int = 9222,
    networking_mode: str = "mirrored",
) -> dict[str, str]:
    """Return ready-to-run PowerShell commands for launching Windows CDP/cua-driver targets."""
    cmds = {
        "chrome_powershell": (
            f'& "$env:ProgramFiles\\Google\\Chrome\\Application\\chrome.exe" '
            f"--remote-debugging-port={port} --remote-debugging-address=127.0.0.1 "
            f'--user-data-dir="$env:TEMP\\cua-chrome-profile"'
        ),
        "edge_powershell": (
            f'& "$env:ProgramFiles(x86)\\Microsoft\\Edge\\Application\\msedge.exe" '
            f"--remote-debugging-port={port} --remote-debugging-address=127.0.0.1 "
            f'--user-data-dir="$env:TEMP\\cua-edge-profile"'
        ),
        "cua_driver_windows_powershell": (
            'irm https://cua.ai/driver/install.ps1 | iex; cua-driver serve'
        ),
    }
    if networking_mode == "nat":
        cmds["nat_portproxy_admin_powershell"] = (
            f"netsh interface portproxy add v4tov4 listenaddress=0.0.0.0 listenport={port} "
            f"connectaddress=127.0.0.1 connectport={port}"
        )
    return cmds


async def get_host_bridge_status(
    probe_ports: Sequence[int] = (9222, 9223, 9229),
    timeout: float = 0.4,
) -> dict[str, object]:
    """Collect full WSL2/host bridge diagnostics and live CDP endpoint discovery."""
    net = detect_wsl_networking_mode()
    raw_cands = net["windows_host_candidates"]
    endpoints = await probe_cdp_endpoints(
        ports=probe_ports,
        hosts=[str(h) for h in raw_cands] if isinstance(raw_cands, list) else None,
        timeout=timeout,
    )
    primary_port = int(probe_ports[0]) if probe_ports else 9222
    return {
        **net,
        "probed_ports": [int(p) for p in probe_ports],
        "probed_cdp_endpoints": endpoints,
        "launch_commands": generate_windows_launch_commands(
            port=primary_port,
            networking_mode=str(net["networking_mode"]),
        ),
    }
