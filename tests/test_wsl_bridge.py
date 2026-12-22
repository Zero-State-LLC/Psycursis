"""Tests for WSL2 networking detection, CDP endpoint probing, and launch command helpers."""

from __future__ import annotations

import asyncio
import json

from psycursis.wsl_bridge import (
    detect_wsl_networking_mode,
    generate_windows_launch_commands,
    is_wsl2,
    probe_cdp_endpoints,
)


def test_wsl_networking_mode_detection() -> None:
    assert is_wsl2("Linux version 6.6.87.2-microsoft-standard-WSL2+") is True
    assert is_wsl2("Linux version 6.8.0-generic (ubuntu)") is False

    mirrored = detect_wsl_networking_mode(
        proc_version_text="Linux version 6.6.87.2-microsoft-standard-WSL2+",
        resolv_conf_text="nameserver 10.255.255.254\nsearch local\n",
        route_output="",
    )
    assert mirrored["is_wsl2"] is True
    assert mirrored["networking_mode"] == "mirrored"
    assert mirrored["windows_host_candidates"][0] == "127.0.0.1"

    nat = detect_wsl_networking_mode(
        proc_version_text="Linux version 6.6.87.2-microsoft-standard-WSL2+",
        resolv_conf_text="nameserver 172.24.0.1\n",
        route_output="default via 172.24.0.1 dev eth0 proto kernel\n",
    )
    assert nat["is_wsl2"] is True
    assert nat["networking_mode"] == "nat"
    assert "172.24.0.1" in nat["windows_host_candidates"]

    nat_cmds = generate_windows_launch_commands(port=9222, networking_mode="nat")
    assert "nat_portproxy_admin_powershell" in nat_cmds
    assert "chrome_powershell" in nat_cmds
    assert "edge_powershell" in nat_cmds
    assert "cua_driver_windows_powershell" in nat_cmds


def test_probe_cdp_endpoints_finds_local_server() -> None:
    async def run() -> None:
        async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
            try:
                await reader.readuntil(b"\r\n\r\n")
                body = json.dumps(
                    {
                        "Browser": "Chrome/132.0.0.0",
                        "Protocol-Version": "1.3",
                        "webSocketDebuggerUrl": "ws://127.0.0.1:9999/devtools/browser/abc",
                    }
                ).encode("utf-8")
                writer.write(
                    b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\n"
                    + f"Content-Length: {len(body)}\r\nConnection: close\r\n\r\n".encode("ascii")
                    + body
                )
                await writer.drain()
            finally:
                writer.close()
                await writer.wait_closed()

        server = await asyncio.start_server(handle, "127.0.0.1", 0)
        port = server.sockets[0].getsockname()[1]
        try:
            found = await probe_cdp_endpoints(ports=(port,), hosts=("127.0.0.1",), timeout=1.0)
            assert len(found) == 1
            assert found[0]["port"] == port
            assert found[0]["browser"] == "Chrome/132.0.0.0"
            assert found[0]["ws_url"] == "ws://127.0.0.1:9999/devtools/browser/abc"
        finally:
            server.close()
            await server.wait_closed()

    asyncio.run(run())
