"""Psycursis v4.0.0 ("Orbital") comprehensive test suite."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import struct
import urllib.request
from pathlib import Path

import pytest

from psycursis import __version__
from psycursis.backends.cdp import CdpMultiPointerBackend, _OVERLAY_RUNTIME_JS
from psycursis.backends.mock import MockMultiCursorBackend
from psycursis.conductor import parse_swarm_command
from psycursis.coordinator import MultiCursorCoordinator
from psycursis.http_transport import StreamableHttpMcpServer
from psycursis.mcp_server import MultiCursorMcpServer, TOOL_DEFINITIONS
from psycursis.orbital import PlaybookStore

ROOT = Path(__file__).resolve().parent.parent


def _http_raw(url: str, method: str = "GET", timeout: float = 4.0) -> tuple[int, dict[str, str], bytes]:
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    req = urllib.request.Request(url, method=method)
    with opener.open(req, timeout=timeout) as resp:
        return resp.status, {k.lower(): v for k, v in resp.headers.items()}, resp.read()


def test_event_bus_and_live_sse_mission_control() -> None:
    async def _run() -> None:
        coord = MultiCursorCoordinator(primary_backend=MockMultiCursorBackend())
        mcp = MultiCursorMcpServer(coord)
        srv = StreamableHttpMcpServer(mcp, host="127.0.0.1", port=0)
        _, port = await srv.start()
        try:
            # Verify CORS preflight OPTIONS
            status, headers, _ = await asyncio.to_thread(
                _http_raw, f"http://127.0.0.1:{port}/events", "OPTIONS"
            )
            assert status == 204
            assert headers.get("access-control-allow-origin") == "*"

            # Publish a redacted sketch event and check /events/recent
            coord.blackboard_sketch(
                action="draw",
                title="Secret sk-abc1234567890abcdef",
                nodes=[{"id": "a", "label": "Hub", "x": 0.5, "y": 0.5}],
                edges=[],
            )
            status, _, body = await asyncio.to_thread(
                _http_raw, f"http://127.0.0.1:{port}/events/recent", "GET"
            )
            assert status == 200
            recent = json.loads(body.decode("utf-8"))
            assert recent["ok"] is True
            assert recent["version"] == __version__
            assert "sk-abc1234567890abcdef" not in json.dumps(recent)

            # Live SSE stream receives hello + published event
            reader, writer = await asyncio.open_connection("127.0.0.1", port)
            writer.write(
                f"GET /events HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nAccept: text/event-stream\r\n\r\n".encode(
                    "ascii"
                )
            )
            await writer.drain()
            raw_head = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), timeout=3.0)
            assert b"text/event-stream" in raw_head
            hello_chunk = await asyncio.wait_for(reader.readuntil(b"\n\n"), timeout=3.0)
            assert b"event: hello" in hello_chunk

            coord.event_bus.publish("cursor_click", {"cursor_id": "c1", "x": 120, "y": 240})
            ev_chunk = await asyncio.wait_for(reader.readuntil(b"\n\n"), timeout=3.0)
            assert b"event: cursor_click" in ev_chunk
            assert b'"cursor_id": "c1"' in ev_chunk

            writer.close()
            await writer.wait_closed()
        finally:
            await srv.stop()

    asyncio.run(_run())


def test_blackboard_sketch_resources_and_mission_control_status() -> None:
    async def _run() -> None:
        coord = MultiCursorCoordinator(primary_backend=MockMultiCursorBackend())
        mcp = MultiCursorMcpServer(coord)
        await coord.init_pool(count=2)

        sketch_resp = await mcp.handle_message(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {
                    "name": "blackboard_sketch",
                    "arguments": {
                        "action": "draw",
                        "title": "Orbital Map",
                        "nodes": [
                            {"id": "n1", "label": "API", "x": 1.8, "y": -0.5},
                            {"id": "n2", "label": "DB", "x": 0.7, "y": 0.6},
                        ],
                        "edges": [{"from": "n1", "to": "n2", "label": "SQL", "fault": True}],
                        "callouts": [{"x": 0.5, "y": 0.8, "text": "Bearer abcdef1234567890"}],
                    },
                },
            }
        )
        assert sketch_resp is not None
        assert sketch_resp["result"]["isError"] is False
        sketch_data = json.loads(sketch_resp["result"]["content"][0]["text"])
        assert sketch_data["nodes"][0]["x"] == 0.96
        assert sketch_data["nodes"][0]["y"] == 0.04
        assert "abcdef1234567890" not in json.dumps(sketch_data)

        res_sketch = await mcp.handle_message(
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "resources/read",
                "params": {"uri": "psycursis://sketch"},
            }
        )
        assert res_sketch is not None
        assert "Orbital Map" in res_sketch["result"]["contents"][0]["text"]

        mc = coord.mission_control_status()
        assert mc["sketch_revision"] == 1
        assert mc["active_cursors"] == 2
        assert len(TOOL_DEFINITIONS) == 61
        await coord.close_pool()

    asyncio.run(_run())


def test_cdp_fetch_fault_injection_state_hotfix_and_a11y() -> None:
    async def _run() -> None:
        captured: list[dict] = []

        async def _ws_handler(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
            head = await reader.readuntil(b"\r\n\r\n")
            key = ""
            for line in head.decode("latin1").split("\r\n"):
                if line.lower().startswith("sec-websocket-key:"):
                    key = line.split(":", 1)[1].strip()
            accept = base64.b64encode(
                hashlib.sha1((key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode()).digest()
            ).decode("ascii")
            writer.write(
                f"HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Accept: {accept}\r\n\r\n".encode(
                    "ascii"
                )
            )
            await writer.drain()

            async def _send_json(obj: dict) -> None:
                data = json.dumps(obj).encode("utf-8")
                hdr = bytearray([0x81])
                if len(data) < 126:
                    hdr.append(len(data))
                else:
                    hdr.append(126)
                    hdr.extend(struct.pack("!H", len(data)))
                writer.write(bytes(hdr) + data)
                await writer.drain()

            try:
                while True:
                    b = await reader.readexactly(2)
                    opcode = b[0] & 0x0F
                    if opcode == 0x8:
                        break
                    masked = (b[1] & 0x80) != 0
                    ln = b[1] & 0x7F
                    if ln == 126:
                        ln = struct.unpack("!H", await reader.readexactly(2))[0]
                    elif ln == 127:
                        ln = struct.unpack("!Q", await reader.readexactly(8))[0]
                    mask = await reader.readexactly(4) if masked else b""
                    payload = bytearray(await reader.readexactly(ln))
                    if masked:
                        for i in range(ln):
                            payload[i] ^= mask[i % 4]
                    msg = json.loads(payload.decode("utf-8"))
                    captured.append(msg)
                    method = msg.get("method")
                    mid = msg.get("id")
                    if method == "Runtime.evaluate":
                        expr = (msg.get("params") or {}).get("expression", "")
                        if "captureState" in expr:
                            await _send_json({"id": mid, "result": {"result": {"value": {"url": "http://app", "title": "App", "forms": [{"id": "x", "type": "text", "value": "hi"}], "local_storage": {"k": "v"}, "session_storage": {}, "scroll": {"x": 0, "y": 50}}}}})
                        elif "a11yAudit" in expr:
                            await _send_json({"id": mid, "result": {"result": {"value": {"issue_count": 1, "contrast_fail_count": 1, "score": 94, "issues": []}}}})
                        elif "applyHotfix" in expr:
                            await _send_json({"id": mid, "result": {"result": {"value": {"ok": True, "active": True}}}})
                        elif "layoutAudit" in expr:
                            await _send_json({"id": mid, "result": {"result": {"value": {"overlap_count": 0, "clipped_count": 0}}}})
                        else:
                            await _send_json({"id": mid, "result": {"result": {"value": {"ok": True}}}})
                    elif method == "Network.getCookies":
                        await _send_json({"id": mid, "result": {"cookies": [{"name": "sid", "value": "abc"}]}})
                    else:
                        await _send_json({"id": mid, "result": {}})
                        if method == "Fetch.enable":
                            await _send_json({"method": "Fetch.requestPaused", "params": {"requestId": "r1", "request": {"url": "https://api.example/checkout"}}})
                            await _send_json({"method": "Fetch.requestPaused", "params": {"requestId": "r2", "request": {"url": "https://api.example/drop"}}})
                            await _send_json({"method": "Fetch.requestPaused", "params": {"requestId": "r3", "request": {"url": "https://cdn.example/logo.png"}}})
            except Exception:
                pass
            finally:
                writer.close()

        ws_srv = await asyncio.start_server(_ws_handler, "127.0.0.1", 0)
        ws_port = ws_srv.sockets[0].getsockname()[1]
        cdp = CdpMultiPointerBackend(f"ws://127.0.0.1:{ws_port}/devtools/page/1", mode="pointer")
        coord = MultiCursorCoordinator(primary_backend=MockMultiCursorBackend(), cdp_backend=cdp)
        try:
            await cdp.start()
            await coord.init_pool(count=2, cdp_url=cdp.cdp_url)
            res = await coord.cdp_network_fault(
                action="set",
                rules=[
                    {"url_pattern": "*/checkout*", "status": 503, "body": '{"err":"down"}'},
                    {"url_pattern": "*/drop*", "fail_reason": "Failed"},
                ],
            )
            assert res["active"] is True
            assert res["rule_count"] == 2
            await asyncio.sleep(0.15)
            methods = [m.get("method") for m in captured]
            assert "Fetch.fulfillRequest" in methods
            assert "Fetch.failRequest" in methods
            assert "Fetch.continueRequest" in methods

            cp = await coord.cdp_state_checkpoint(action="save", name="before_buy")
            assert cp["saved"] is True
            assert cp["checkpoint"]["cookie_count"] == 1
            rst = await coord.cdp_state_checkpoint(action="restore", name="before_buy")
            assert rst["restored"] is True

            hf = await coord.cdp_hotfix_preview(hotfix_id="fix1", css="button{color:#fff}")
            assert hf["active"] is True
            a11y = await coord.cdp_a11y_audit(highlight=False)
            assert a11y["score"] == 94
        finally:
            await coord.close_pool()
            await cdp.close()
            ws_srv.close()
            await ws_srv.wait_closed()

    asyncio.run(_run())


def test_swarm_matrix_diffs_and_playbooks(tmp_path: Path) -> None:
    async def _run() -> None:
        coord = MultiCursorCoordinator(primary_backend=MockMultiCursorBackend())
        coord.playbooks = PlaybookStore(storage_dir=tmp_path / "playbooks")
        await coord.init_pool(count=2)

        consistent = await coord.swarm_matrix(
            realities=[
                {"label": "desktop", "width": 1440, "height": 900, "simulated_text": "hello"},
                {"label": "tablet", "width": 768, "height": 1024, "simulated_text": "hello"},
            ]
        )
        assert consistent["verdict"] == "consistent"
        assert consistent["divergence_count"] == 0

        diverged = await coord.swarm_matrix(
            realities=[
                {"label": "desktop", "width": 1440, "height": 900, "simulated_overlaps": 0, "simulated_text": "A"},
                {"label": "mobile", "width": 390, "height": 844, "simulated_overlaps": 2, "simulated_text": "B"},
            ]
        )
        assert diverged["verdict"] == "diverged"
        kinds = {d["kind"] for d in diverged["divergences"]}
        assert "layout_divergence" in kinds
        assert "content_drift" in kinds

        # Path traversal guard
        with pytest.raises(ValueError):
            coord.playbooks.save("../escape", [])

        # Persistent save/load across store instances + {param} rendering + run
        await coord.playbook_manage(
            action="save",
            name="login_flow",
            description="Sample flow {env}",
            steps=[
                {"action": "click", "x": 120, "y": 80, "cursor_id": "c1"},
                {"action": "type", "text": "user-{env}", "cursor_id": "c1"},
            ],
        )
        fresh = PlaybookStore(storage_dir=tmp_path / "playbooks")
        loaded = fresh.load("login_flow")
        assert loaded is not None
        rendered = fresh.render_steps(loaded["steps"], {"env": "staging"})
        assert rendered[1]["text"] == "user-staging"

        run_out = await coord.playbook_manage(action="run", name="login_flow", params={"env": "prod"})
        assert run_out["steps_run"] == 2
        assert run_out["playbook"] == "login_flow"
        await coord.close_pool()

    asyncio.run(_run())


def test_conductor_orbital_intents_csp_and_assets() -> None:
    assert parse_swarm_command("run a11y contrast audit")["intent"] == "a11y_audit"
    assert parse_swarm_command("auto-heal that overlap")["intent"] == "auto_heal"
    assert parse_swarm_command("sketch the architecture diagram")["intent"] == "sketch"
    assert parse_swarm_command("run reality matrix")["intent"] == "matrix"
    assert parse_swarm_command("save checkpoint now")["intent"] == "checkpoint"
    assert parse_swarm_command("clear fault proxy")["intent"] == "fault"
    assert parse_swarm_command("list playbooks")["intent"] == "playbook"

    # Strict CSP/Trusted-Types guarantee: ZERO .innerHTML in CDP overlay runtime JS
    assert "innerHTML" not in _OVERLAY_RUNTIME_JS

    fx = (ROOT / "examples" / "psycursis_fx.js").read_text(encoding="utf-8")
    for tok in ("setHeatmapEnabled", "networkPacket", "rewindRipple", "autoHealSweep", "runA11yAudit", "connectMissionControl"):
        assert tok in fx, f"missing {tok} in psycursis_fx.js"

    bb = (ROOT / "examples" / "swarm_blackboard.js").read_text(encoding="utf-8")
    for tok in ("BLUEPRINTS", "loadSketch", "setMode"):
        assert tok in bb, f"missing {tok} in swarm_blackboard.js"

    lab = (ROOT / "examples" / "swarm_playground.html").read_text(encoding="utf-8")
    for tok in ("btn-bb-mode", "btn-heatmap", "btn-autoheal", "btn-a11y", "btn-live-sse"):
        assert tok in lab, f"missing {tok} in swarm_playground.html"

    course = (ROOT / "examples" / "obstacle_course.html").read_text(encoding="utf-8")
    for tok in ("btn-fault-proxy", "btn-checkpoint", "btn-restore", "btn-matrix", "btn-a11y"):
        assert tok in course, f"missing {tok} in obstacle_course.html"

    cinema = (ROOT / "examples" / "trace_cinema.html").read_text(encoding="utf-8")
    for tok in ("btn-save-cp", "checkpoint-orbs", "btn-heatmap"):
        assert tok in cinema, f"missing {tok} in trace_cinema.html"
