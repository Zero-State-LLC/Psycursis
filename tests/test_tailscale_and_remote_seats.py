"""Tests for Tailscale Host/WireGuard helpers and RemoteMeshSeatProvider over Tailscale RPC."""

from __future__ import annotations

import pytest

from psycursis.http_security import is_host_allowed, is_tailscale_host
from psycursis.mesh import FleetMesh
from psycursis.seat_fabric import RemoteMeshSeatProvider


def test_is_tailscale_host_ranges_and_spoofing_guards() -> None:
    # RFC 6598 Tailscale IPv4 CGNAT range: 100.64.0.0/10
    assert is_tailscale_host("100.64.0.1")
    assert is_tailscale_host("100.100.100.100")
    assert is_tailscale_host("100.127.255.254")
    assert not is_tailscale_host("100.63.255.255")
    assert not is_tailscale_host("100.128.0.0")
    assert not is_tailscale_host("10.0.0.1")
    assert not is_tailscale_host("192.168.1.10")
    assert not is_tailscale_host("100.64.0.999")

    # Tailscale IPv6 ULA prefix: fd7a:115c:a1e0::/48
    assert is_tailscale_host("fd7a:115c:a1e0::1")
    assert is_tailscale_host("[fd7a:115c:a1e0::cafe]")
    assert not is_tailscale_host("fd00::1")
    assert not is_tailscale_host("fe80::1")

    # MagicDNS *.ts.net (opt-out with allow_magic_dns=False)
    assert is_tailscale_host("worker-01.tail1234.ts.net")
    assert is_tailscale_host("worker-01.tail1234.ts.net.")
    assert not is_tailscale_host("worker-01.tail1234.ts.net", allow_magic_dns=False)
    assert not is_tailscale_host("ts.net")
    assert not is_tailscale_host(".ts.net")
    assert not is_tailscale_host("evil-ts.net")

    # Reject userinfo, paths, CTL bytes, and non-ASCII
    assert not is_tailscale_host("100.64.0.1@evil.com")
    assert not is_tailscale_host("100.64.0.1/path")
    assert not is_tailscale_host("worker.tail1234.ts.net\r\nX-Test: 1")
    assert not is_tailscale_host("bücher.ts.net")


def test_is_host_allowed_honors_explicit_allowed_origins_for_tailscale_serve() -> None:
    origins = frozenset({"https://box-a.tail1234.ts.net"})
    assert is_host_allowed("127.0.0.1:8790", "127.0.0.1")
    assert not is_host_allowed("box-a.tail1234.ts.net", "127.0.0.1")
    assert is_host_allowed("box-a.tail1234.ts.net", "127.0.0.1", allowed_origins=origins)
    assert is_host_allowed("box-a.tail1234.ts.net:443", "127.0.0.1", allowed_origins=origins)
    # Unlisted hosts remain blocked against DNS rebinding
    assert not is_host_allowed("attacker.example", "127.0.0.1", allowed_origins=origins)
    assert not is_host_allowed("evil.tail1234.ts.net", "127.0.0.1", allowed_origins=origins)

    # Malformed / wildcard / userinfo entries in allowed_origins are ignored
    bad_origins = frozenset(
        {
            "https://*.ts.net",
            "https://user:pass@box-b.tail1234.ts.net",
            "javascript://box-c.tail1234.ts.net",
            "https://box-d.tail1234.ts.net/extra",
        }
    )
    assert not is_host_allowed("box-b.tail1234.ts.net", "127.0.0.1", allowed_origins=bad_origins)
    assert not is_host_allowed("box-c.tail1234.ts.net", "127.0.0.1", allowed_origins=bad_origins)
    assert not is_host_allowed("box-d.tail1234.ts.net", "127.0.0.1", allowed_origins=bad_origins)


def test_fleet_mesh_tailscale_wireguard_policy() -> None:
    # Default fail-closed: refuses plaintext http:// with Bearer token even on 100.64.x.y
    strict_mesh = FleetMesh()
    with pytest.raises(ValueError, match="plaintext http://"):
        strict_mesh.register_node("ts-win", "http://100.64.10.5:8790", auth_token="secret-tok")

    # Opt-in trust_tailscale_wireguard allows 100.64.0.0/10 & fd7a:115c:a1e0::/48 only
    ts_mesh = FleetMesh(trust_tailscale_wireguard=True)
    n1 = ts_mesh.register_node("ts-win", "http://100.64.10.5:8790", auth_token="secret-tok")
    assert n1["has_auth"] is True
    assert n1["url"] == "http://100.64.10.5:8790"

    n2 = ts_mesh.register_node("ts-mac6", "http://[fd7a:115c:a1e0::7]:8790", auth_token="secret-tok")
    assert n2["has_auth"] is True

    # MagicDNS over plaintext HTTP still requires HTTPS (prevents DNS misdirection of bearer tokens)
    with pytest.raises(ValueError, match="plaintext http://"):
        ts_mesh.register_node("ts-dns", "http://win-box.tail1234.ts.net:8790", auth_token="secret-tok")

    # HTTPS MagicDNS always succeeds
    n3 = ts_mesh.register_node("ts-https", "https://win-box.tail1234.ts.net", auth_token="secret-tok")
    assert n3["url"] == "https://win-box.tail1234.ts.net"

    # Arbitrary public or RFC1918 plaintext HTTP remains blocked
    for bad_url in ("http://example.com:8790", "http://192.168.1.50:8790", "http://100.128.0.5:8790"):
        with pytest.raises(ValueError, match="plaintext http://"):
            ts_mesh.register_node("bad", bad_url, auth_token="secret-tok")


def test_remote_mesh_seat_provider_tailscale_lifecycle() -> None:
    calls: list[tuple[str, str, dict[str, object]]] = []

    def fake_rpc(node_name: str, tool: str, payload: dict[str, object]) -> dict[str, object]:
        calls.append((node_name, tool, dict(payload)))
        action = str(payload.get("action"))
        if action == "seat_provision":
            return {"ok": True, "seat": {"seat_id": payload["seat_id"], "provider": "bwrap-overlay", "state": "running"}}
        if action == "seat_snapshot":
            return {"ok": True, "snapshot": {"snapshot_id": payload["snapshot_id"], "seat_id": payload["seat_id"], "provider": "bwrap-overlay"}}
        if action == "seat_fork":
            return {"ok": True, "seat": {"seat_id": payload["new_seat_id"], "provider": "bwrap-overlay", "state": "running", "snapshot_id": payload["snapshot_id"]}}
        if action == "seat_list":
            return {"ok": True, "seats": [{"seat_id": "ts-seat-1", "state": "running"}]}
        return {"ok": True}

    provider = RemoteMeshSeatProvider(fake_rpc, node_name="ts-linux-box")
    seat = provider.provision({"seat_id": "ts-seat-1", "labels": {"net": "tailscale"}})
    assert seat.seat_id == "ts-seat-1"
    snap = provider.snapshot(seat, "snap-1")
    assert snap.snapshot_id == "snap-1"
    forked = provider.fork(snap, "ts-seat-2")
    assert forked.seat_id == "ts-seat-2"
    assert provider.status(seat) == "running"
    provider.retire(seat)
    assert [c[2]["action"] for c in calls] == [
        "seat_provision",
        "seat_snapshot",
        "seat_fork",
        "seat_list",
        "seat_retire",
    ]
