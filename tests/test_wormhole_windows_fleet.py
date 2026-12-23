"""Tests for functional WormholeHub, Multi-Window layout/CDP, and Authenticated FleetMesh."""

from __future__ import annotations

import asyncio
import json
import shutil
import socket
import subprocess
import tempfile
import time
import urllib.error
from pathlib import Path
from typing import Any

import pytest
from _http_helpers import http_json

from psycursis.backends.cdp_overlay_js import _OVERLAY_RUNTIME_JS
from psycursis.backends.mock import MockMultiCursorBackend
from psycursis.browser_launcher import discover_browsers, launch_browser_cdp
from psycursis.cli import build_parser
from psycursis.coordinator import MultiCursorCoordinator
from psycursis.fleet import plan_fleet_allocation
from psycursis.http_transport import StreamableHttpMcpServer
from psycursis.mcp_server import MultiCursorMcpServer
from psycursis.models import TargetWindow
from psycursis.windows import WindowBounds, compute_facing_portal_points, compute_window_layout
from psycursis.wormhole import WormholeHub, sanitize_session_summary


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def test_wormhole_hub_typed_channels_redaction_and_work_stealing() -> None:
    hub = WormholeHub()
    assert hub.cooking_level(0) == 0.0
    assert hub.cooking_level(8) == 1.0

    # Session payload redacts raw cookie & token values in preview while preserving queue payload.
    sess = {
        "origin": "https://app.example.com",
        "cookies": [{"name": "sid", "value": "SUPER_SECRET_COOKIE_123"}],
        "local_storage": {"auth_token": "jwt.secret.token", "theme": "dark"},
        "session_storage": {"draft": "hello"},
    }
    summary = sanitize_session_summary(sess)
    assert summary["cookies"] == 1
    assert summary["cookie_names"] == ["sid"]
    assert "SUPER_SECRET_COOKIE_123" not in json.dumps(summary)

    pushed = hub.push("auth-bus", "sess_a", sess, payload_type="session", source="c1", dest="c2")
    assert pushed["payload_type"] == "session"
    assert "SUPER_SECRET_COOKIE_123" not in json.dumps(pushed["preview"])
    assert pushed["queued"] == 1

    # Form map redacts sensitive keys.
    fm = hub.push(
        "form-bus",
        "creds",
        {"username": "ada", "api_token": "tok_secret_999"},
        payload_type="form_map",
        source="c1",
        dest="c3",
    )
    assert fm["preview"]["username"] == "ada"
    assert fm["preview"]["api_token"] == "<redacted>"

    # Work-stealing pull returns full unredacted payload to consumer.
    pulled = hub.pull("auth-bus", consumer="c2", limit=1)
    assert len(pulled) == 1
    assert pulled[0]["value"]["cookies"][0]["value"] == "SUPER_SECRET_COOKIE_123"
    assert hub.pull("auth-bus", consumer="c3", limit=1) == []

    stats = hub.stats(active_cursors=6)
    assert stats["active_channels"] == 2
    assert stats["packets_transferred"] == 2
    assert stats["bytes_transferred"] > 0
    assert stats["cooking_level"] >= 0.5


def test_window_layouts_and_facing_portal_geometry() -> None:
    for count in (1, 2, 4, 6, 9, 25):
        grid = compute_window_layout(count, layout="grid", screen_width=1920, screen_height=1080)
        assert len(grid) == count
        for b in grid:
            assert b["width"] > 0 and b["height"] > 0
            assert b["left"] >= 0 and b["top"] >= 0
            assert b["left"] + b["width"] <= 1920
            assert b["top"] + b["height"] <= 1080

    sh = compute_window_layout(2, layout="split_h", screen_width=1920, screen_height=1080, gap=8)
    assert sh[0]["left"] == 0 and sh[1]["left"] > sh[0]["width"]
    sv = compute_window_layout(2, layout="split_v", screen_width=1920, screen_height=1080, gap=8)
    assert sv[0]["top"] == 0 and sv[1]["top"] > sv[0]["height"]
    fs = compute_window_layout(4, layout="focus_sidebar", screen_width=1920, screen_height=1080)
    assert fs[0]["width"] > fs[1]["width"]
    cs = compute_window_layout(5, layout="cascade", screen_width=1920, screen_height=1080)
    assert len(cs) == 5 and cs[1]["left"] > cs[0]["left"]

    # Left <-> right facing border points
    src_pt, dst_pt = compute_facing_portal_points(
        WindowBounds(0, 0, 956, 1080),
        WindowBounds(964, 0, 956, 1080),
    )
    assert src_pt[0] > 900 and dst_pt[0] < 60

    # Top <-> bottom facing border points
    src_v, dst_v = compute_facing_portal_points(
        WindowBounds(0, 0, 1920, 536),
        WindowBounds(0, 544, 1920, 536),
    )
    assert src_v[1] > 480 and dst_v[1] < 60


def test_overlay_wormhole_js_valid_and_zero_innerhtml() -> None:
    assert ".innerHTML" not in _OVERLAY_RUNTIME_JS
    for sym in ("setWormholeNexus", "wormholePulse", "wormholeState", "drawSpinningWormhole"):
        assert sym in _OVERLAY_RUNTIME_JS
    if shutil.which("node"):
        with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False, encoding="utf-8") as fh:
            fh.write(_OVERLAY_RUNTIME_JS)
            js_path = fh.name
        try:
            proc = subprocess.run(["node", "--check", js_path], capture_output=True, text=True)
            assert proc.returncode == 0, f"node --check failed: {proc.stderr}"
        finally:
            Path(js_path).unlink(missing_ok=True)


def test_plan_fleet_allocation_30_browsers_across_3_hosts() -> None:
    nodes = [
        {"name": "workstation", "weight": 3, "max_browsers": 15},
        {"name": "laptop", "weight": 2, "max_browsers": 10},
        {"name": "mini", "weight": 1, "max_browsers": 5},
    ]
    alloc = plan_fleet_allocation(30, nodes)
    assert sum(alloc.values()) == 30
    assert alloc == {"workstation": 15, "laptop": 10, "mini": 5}

    # Capped overflow respects max_browsers.
    alloc_small = plan_fleet_allocation(40, nodes)
    assert sum(alloc_small.values()) == 30


def test_cli_worker_and_fleet_flags() -> None:
    parser = build_parser()
    args = parser.parse_args(
        [
            "--worker",
            "--browsers", "10",
            "--browser-isolation", "context",
            "--contexts-per-browser", "5",
            "--fleet", "http://10.0.0.1:8790,http://10.0.0.2:8790",
            "--auth-token", "fleet-secret",
        ]
    )
    assert args.worker is True
    assert args.browsers == 10
    assert args.browser_isolation == "context"
    assert args.contexts_per_browser == 5
    assert args.fleet == "http://10.0.0.1:8790,http://10.0.0.2:8790"
    assert args.auth_token == "fleet-secret"


def test_fleet_mesh_url_validation_and_ssrf_guards() -> None:
    from psycursis.mesh import FleetMesh

    mesh = FleetMesh()
    for bad_url in (
        "file:///etc/passwd",
        "ftp://127.0.0.1:8790",
        "http://user:pass@127.0.0.1:8790",
        "http://",
    ):
        with pytest.raises(ValueError):
            mesh.register_node("bad", bad_url)

    # Plaintext remote http:// with Bearer token is blocked by default
    with pytest.raises(ValueError, match="plaintext http://"):
        mesh.register_node("remote-http", "http://10.0.0.5:8790", auth_token="secret-tok")

    # Allowed over https:// or loopback http:// or explicit opt-in
    n_https = mesh.register_node("remote-https", "https://worker.example.com:8790", auth_token="secret-tok")
    assert n_https["has_auth"] is True
    n_local = mesh.register_node("local-http", "http://127.0.0.1:8790", auth_token="secret-tok")
    assert n_local["has_auth"] is True
    n_optin = mesh.register_node(
        "remote-optin",
        "http://10.0.0.5:8790",
        auth_token="secret-tok",
        allow_insecure_remote_token=True,
    )
    assert n_optin["url"] == "http://10.0.0.5:8790"

    # SSRF host allowlist blocks unlisted hosts
    guarded = FleetMesh(allowed_hosts={"127.0.0.1", "worker-a.internal"})
    guarded.register_node("ok", "https://worker-a.internal:8790", auth_token="tok")
    with pytest.raises(ValueError, match="allowed_fleet_hosts"):
        guarded.register_node("blocked", "https://evil.example.com:8790", auth_token="tok")


def test_local_browser_fleet_heal_and_worker_join(monkeypatch: pytest.MonkeyPatch) -> None:
    import psycursis.fleet as fleet_mod
    from psycursis.fleet import LocalBrowserFleet, register_with_hub

    seq = {"pid": 1000, "tid": 0}

    class _FakeProc:
        def __init__(self, pid: int) -> None:
            self.pid = pid
            self.exit_code: int | None = None

        def poll(self) -> int | None:
            return self.exit_code

        def terminate(self) -> None:
            self.exit_code = -15

        def wait(self, timeout: float = 3.0) -> int:
            return self.exit_code if self.exit_code is not None else 0

        def kill(self) -> None:
            self.exit_code = -9

    def _fake_launch(port: int, url: str = "about:blank", headless: bool = True, binary: str | None = None) -> dict[str, Any]:
        seq["pid"] += 1
        p = _FakeProc(seq["pid"])
        return {
            "pid": p.pid,
            "process": p,
            "cdp_url": f"http://127.0.0.1:{port}",
            "user_data_dir": tempfile.mkdtemp(prefix="psy-fake-fleet-"),
        }

    async def _fake_ready(_cdp_url: str, timeout_s: float = 12.0) -> bool:
        return True

    async def _fake_create_tab(cdp_url: str, url: str = "about:blank") -> dict[str, Any]:
        seq["tid"] += 1
        return {
            "target_id": f"tgt-{seq['tid']}",
            "browser_context_id": f"ctx-{seq['tid']}",
            "ws_url": f"ws://127.0.0.1/devtools/page/tgt-{seq['tid']}",
            "url": url,
        }

    monkeypatch.setattr(fleet_mod, "launch_browser_cdp", _fake_launch)
    monkeypatch.setattr(fleet_mod, "_wait_cdp_ready", _fake_ready)
    monkeypatch.setattr(fleet_mod, "create_isolated_cdp_tab", _fake_create_tab)

    async def _run() -> None:
        fleet = LocalBrowserFleet(max_browsers=6, max_processes=2)
        st = await fleet.spawn(count=4, isolation="context", contexts_per_browser=2)
        assert st["total_browsers"] == 4
        assert st["process_count"] == 2
        assert st["alive_processes"] == 2

        # Exceeding max_processes in process mode raises RuntimeError cleanly
        with pytest.raises(RuntimeError, match="max_processes"):
            await fleet.spawn(count=5, isolation="process", contexts_per_browser=1)

        # Simulate first Chromium process crashing (SIGKILL 137)
        crashed_proc = fleet._processes[0]["process"]
        crashed_proc.exit_code = 137
        mid = fleet.status()
        assert mid["dead_processes"] == 1
        assert mid["alive_processes"] == 1

        # check_and_heal() reaps dead process and respawns lost browser slots
        healed = await fleet.check_and_heal()
        assert healed["checked"] is True
        assert healed["reaped_processes"] == 1
        assert healed["dead_processes"] == 0
        assert healed["healed_browsers"] == 2
        assert healed["total_browsers"] == 4
        assert healed["alive_processes"] == 2
        await fleet.shutdown_all()

        # Verify live worker register_with_hub() against authenticated StreamableHttpMcpServer
        token = "join-secret-123"
        hub = MultiCursorCoordinator(MockMultiCursorBackend(latency_ms=0.0))
        hub_srv = StreamableHttpMcpServer(MultiCursorMcpServer(hub), host="127.0.0.1", port=0, auth_token=token)
        h_host, h_port = await hub_srv.start()
        try:
            resp = await register_with_hub(
                f"http://{h_host}:{h_port}",
                worker_name="auto-w1",
                advertise_url="http://127.0.0.1:9999",
                max_browsers=8,
                auth_token=token,
                tags=["gpu"],
            )
            assert "result" in resp
            nodes = hub.mesh.list_nodes()
            assert len(nodes) == 1
            assert nodes[0]["name"] == "auto-w1"
            assert nodes[0]["max_browsers"] == 8
            assert nodes[0]["tags"] == ["gpu"]
        finally:
            await hub_srv.stop()
            await hub.close_pool()

    asyncio.run(_run())

    args = build_parser().parse_args(
        [
            "--worker",
            "--join", "http://127.0.0.1:8790",
            "--worker-name", "node-alpha",
            "--advertise-url", "http://127.0.0.1:8791",
            "--heartbeat-interval", "15",
        ]
    )
    assert args.join == "http://127.0.0.1:8790"
    assert args.worker_name == "node-alpha"
    assert args.advertise_url == "http://127.0.0.1:8791"
    assert args.heartbeat_interval == 15.0


def test_wormhole_file_artifact_teleport_and_security() -> None:
    import hashlib
    from pathlib import Path

    from psycursis.backends.cdp_overlay_js import _OVERLAY_RUNTIME_JS
    from psycursis.wormhole import (
        encode_file_artifact,
        materialize_file_artifact,
        sanitize_artifact_filename,
    )

    # WebGL2 gravity-well coupling present & zero .innerHTML preserved
    assert "window.PsyWebGL.setWells" in _OVERLAY_RUNTIME_JS
    assert "window.PsyWebGL.clearExternalWells" in _OVERLAY_RUNTIME_JS
    assert ".innerHTML" not in _OVERLAY_RUNTIME_JS

    # Filename traversal sanitization
    assert sanitize_artifact_filename("../../etc/passwd") == "passwd"
    assert sanitize_artifact_filename(r"C:\tmp\evil.txt") == "evil.txt"
    with pytest.raises(ValueError):
        sanitize_artifact_filename("../../../")

    src_dir = Path(tempfile.mkdtemp(prefix="psy-wh-src-"))
    dst_dir = Path(tempfile.mkdtemp(prefix="psy-wh-dst-"))
    try:
        payload = b"psycursis-wormhole-binary-\x00\xff" * 4000  # >100 KiB multi-chunk
        src_file = src_dir / "artifact.bin"
        src_file.write_bytes(payload)
        expected_sha = hashlib.sha256(payload).hexdigest()

        art = encode_file_artifact(src_file, max_bytes=1024 * 1024, chunk_bytes=32 * 1024)
        assert art["chunk_count"] >= 4
        assert art["sha256"] == expected_sha

        # Oversized rejection
        with pytest.raises(ValueError, match="max_file_bytes"):
            encode_file_artifact(src_file, max_bytes=1024)

        # Tampered SHA-256 rejection
        bad_art = {**art, "sha256": "0" * 64}
        with pytest.raises(ValueError, match="SHA-256 mismatch"):
            materialize_file_artifact(bad_art, dest_dir=dst_dir)

        # Malicious traversal filename neutralized on receipt
        trav_art = {**art, "filename": "../../escape.bin"}
        mat = materialize_file_artifact(trav_art, dest_dir=dst_dir)
        assert mat["verified"] is True
        assert Path(mat["path"]).parent == dst_dir.resolve()
        assert Path(mat["path"]).name == "escape.bin"
        assert Path(mat["path"]).read_bytes() == payload

        # Live local + cross-node portal_teleport file transfer
        async def _run() -> None:
            hub = MultiCursorCoordinator(MockMultiCursorBackend(latency_ms=0.0))
            await hub.init_pool(count=2, target=TargetWindow(pid=10))
            worker = MultiCursorCoordinator(MockMultiCursorBackend(latency_ms=0.0))
            await worker.init_pool(count=2, target=TargetWindow(pid=11))
            token = "file-wh-tok"
            wsrv = StreamableHttpMcpServer(
                MultiCursorMcpServer(worker), host="127.0.0.1", port=0, auth_token=token
            )
            w_host, w_port = await wsrv.start()
            remote_dst = dst_dir / "remote"
            try:
                # Local file teleportation
                local_res = await hub.portal_teleport(
                    source_cursor_id="c1",
                    dest_cursor_id="c2",
                    key="local_blob",
                    source_path=str(src_file),
                    dest_dir=str(dst_dir / "local"),
                    dest_filename="copied.bin",
                )
                assert local_res["teleported"] is True
                assert local_res["payload_type"] == "file"
                assert "chunks" not in local_res["value"]  # preview must omit raw base64 chunks
                assert local_res["value"]["sha256"] == expected_sha
                assert Path(local_res["file_materialized"]["path"]).read_bytes() == payload

                # Remote cross-node file relay
                hub.mesh.register_node("w-file", f"http://{w_host}:{w_port}", auth_token=token)
                relay_res = await hub.portal_teleport(
                    source_cursor_id="c1",
                    dest_cursor_id="c1",
                    key="remote_blob",
                    source_path=str(src_file),
                    dest_node="w-file",
                    dest_dir=str(remote_dst),
                    dest_filename="landed.bin",
                )
                assert relay_res["teleported"] is True
                assert relay_res["relay_result"]["relayed"] is True
                assert (remote_dst / "landed.bin").read_bytes() == payload
            finally:
                await wsrv.stop()
                await worker.close_pool()
                await hub.close_pool()

        asyncio.run(_run())
    finally:
        shutil.rmtree(src_dir, ignore_errors=True)
        shutil.rmtree(dst_dir, ignore_errors=True)


def test_multi_node_authenticated_fleet_failover_and_wormhole_relay() -> None:
    async def _run() -> None:
        token = "test-fleet-token-xyz"
        workers: list[tuple[str, MultiCursorCoordinator, StreamableHttpMcpServer, str]] = []
        for idx in range(3):
            wc = MultiCursorCoordinator(MockMultiCursorBackend(latency_ms=0.0))
            await wc.init_pool(count=2, target=TargetWindow(pid=idx + 1))
            wsrv = StreamableHttpMcpServer(
                MultiCursorMcpServer(wc),
                host="127.0.0.1",
                port=0,
                auth_token=token,
            )
            host, port = await wsrv.start()
            workers.append((f"w{idx + 1}", wc, wsrv, f"http://{host}:{port}"))

        hub = MultiCursorCoordinator(MockMultiCursorBackend(latency_ms=0.0))
        await hub.init_pool(count=2, target=TargetWindow(pid=99))
        try:
            # Verify unauthenticated /mcp returns HTTP 401.
            with pytest.raises(urllib.error.HTTPError) as exc_info:
                await asyncio.to_thread(
                    http_json,
                    f"{workers[0][3]}/mcp",
                    "POST",
                    {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}},
                )
            assert exc_info.value.code == 401

            # Register all 3 workers on hub with Bearer token; list_nodes must NOT leak token.
            for name, _wc, _wsrv, url in workers:
                reg = await hub.fleet_manage(
                    action="register_node",
                    name=name,
                    url=url,
                    auth_token=token,
                    weight=2 if name == "w1" else 1,
                    max_browsers=10,
                    tags=["linux"],
                )
                assert reg["node"]["has_auth"] is True
                assert "auth_token" not in reg["node"]
            assert all("auth_token" not in n for n in hub.mesh.list_nodes())

            hc = await hub.fleet_manage(action="health")
            assert hc["healthy_nodes"] == 3

            # Cross-node authenticated wormhole relay from hub -> w2!
            wh = await hub.portal_teleport(
                source_cursor_id="c1",
                dest_cursor_id="c2",
                key="shared_token",
                value="fleet-payload-42",
                payload_type="text",
                dest_node="w2",
            )
            assert wh["teleported"] is True
            assert wh["relay_result"]["relayed"] is True
            bb_entries = {
                e["key"]: e["value"] for e in workers[1][1].blackboard.snapshot()["entries"]
            }
            assert bb_entries["shared_token"] == "fleet-payload-42"

            # Stop w1 and verify automatic failover succeeds on w2/w3!
            await workers[0][2].stop()
            res = await hub.fleet_manage(
                action="fanout",
                tool_name="pool_status",
                calls=[{}, {}, {}],
                strategy="round_robin",
                retry_failover=True,
            )
            assert res["errors"] == 0
            assert res["failovers"] >= 1
        finally:
            await hub.close_pool()
            for _name, wc, wsrv, _url in workers:
                await wsrv.stop()
                await wc.close_pool()

    asyncio.run(_run())


def test_live_chromium_multi_window_spawn_and_session_wormhole() -> None:
    import http.server
    import socketserver
    import threading

    runnable = [
        b
        for b in discover_browsers()
        if not b["is_snap_stub"] and b["platform"] != "wsl_host"
    ]
    if not runnable:
        pytest.skip("No runnable local Chromium binary found")

    class _Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            body = b"<!doctype html><html><head><title>MW</title></head><body><h1>Win</h1></body></html>"
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            return

    class _Srv(socketserver.ThreadingTCPServer):
        allow_reuse_address = True
        daemon_threads = True

    page_srv = _Srv(("127.0.0.1", 0), _Handler)
    page_url = f"http://127.0.0.1:{page_srv.server_address[1]}/"
    threading.Thread(target=page_srv.serve_forever, daemon=True).start()

    port = _free_port()
    profile_dir = tempfile.mkdtemp(prefix="psycursis-mw-e2e-")
    info = launch_browser_cdp(
        port=port,
        url=page_url,
        headless=True,
        binary=str(runnable[0]["path"]),
        user_data_dir=profile_dir,
    )
    proc = info["process"]
    cdp_url = str(info["cdp_url"])

    async def _run() -> None:
        deadline = time.monotonic() + 15.0
        ready = False
        while time.monotonic() < deadline:
            if proc.poll() is not None:
                pytest.skip("Headless Chromium exited early in this environment")
            try:
                ver = await asyncio.to_thread(http_json, f"{cdp_url}/json/version", "GET", None, None, 1.0)
                if isinstance(ver, dict) and ver.get("webSocketDebuggerUrl"):
                    ready = True
                    break
            except Exception:
                await asyncio.sleep(0.15)
        if not ready:
            pytest.skip("CDP endpoint did not become ready")

        coord = MultiCursorCoordinator(MockMultiCursorBackend(latency_ms=0.0))
        try:
            await coord.init_pool(count=2, target=TargetWindow(cdp_url=cdp_url), cdp_url=cdp_url)
            spawn = await coord.cdp_windows(
                action="spawn",
                cdp_url=cdp_url,
                count=2,
                urls=[page_url, page_url],
                layout="split_h",
                isolated=True,
                bind_cursors=True,
                mode="pointer",
            )
            c1_cdp = coord.cdp_pool.backend_for_cursor("c1")
            c2_cdp = coord.cdp_pool.backend_for_cursor("c2")
            assert spawn["spawned"] == 2
            assert c1_cdp is not None and c2_cdp is not None

            # Wait for both isolated windows to finish navigating off about:blank
            for _b in (c1_cdp, c2_cdp):
                nav_deadline = time.monotonic() + 10.0
                while time.monotonic() < nav_deadline:
                    href_resp = await _b._eval_runtime("location.href + '|' + document.readyState")
                    href_val = str(_b._extract_eval_value(href_resp) or "")
                    if href_val.startswith("http://127.0.0.1:") and href_val.endswith("|complete"):
                        break
                    await asyncio.sleep(0.1)

            await c1_cdp.set_wormhole_nexus(True, 320.0, 240.0, {"label": "MW-NEXUS"})
            wh = await coord.portal_teleport(
                source_cursor_id="c1",
                dest_cursor_id="c2",
                key="auth_bundle",
                value={
                    "origin": page_url.rstrip("/"),
                    "cookies": [{"name": "demo", "value": "val123", "url": page_url}],
                    "local_storage": {"wormhole_key": "teleported_ok"},
                },
                payload_type="session",
            )
            assert wh["teleported"] is True
            assert "val123" not in json.dumps(wh["value"])
            # Confirm destination isolated window ACTUALLY received localStorage payload!
            dest_check = await c2_cdp._eval_runtime("localStorage.getItem('wormhole_key')")
            assert c2_cdp._extract_eval_value(dest_check) == "teleported_ok"
            ws = await c1_cdp.wormhole_state()
            assert ws.get("active") is True
            assert int(ws.get("packets", 0)) >= 1
        finally:
            await coord.close_pool()

    try:
        asyncio.run(_run())
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=4.0)
        except Exception:
            proc.kill()
        shutil.rmtree(profile_dir, ignore_errors=True)
        page_srv.shutdown()
        page_srv.server_close()
