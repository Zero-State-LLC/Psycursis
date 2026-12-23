"""Unit and integration tests for Browser-Beast v9 capabilities.

Covers:
1. Compact/interactive/scoped AXTree snapshots (`ax_snapshot.py`)
2. Automated screenshot annotation steered by direct / Jev / LLM / heuristic (`annotator.py`)
3. Named snapshot & SSIM screenshot baseline store + diff engine (`diff_engine.py`)
4. Screencast CFR resampling & zero-dependency manifest export (`screencast.py`)
5. Interactive HITL `/watch` HTML (zero innerHTML) & `/control/input` forwarding (`hitl_watch.py`)
6. Persistent selector `ActionCache` & schema-typed DOM extraction (`action_cache.py`)
7. Local CLI daemon state, RPC helper, and `psycursis do` verbs (`cli_daemon.py`)
8. Deep CDP tracing & heap/DOM diagnostics (`cdp_diagnostics.py`)
9. Encrypted local auth profile store with HMAC integrity & secret redaction (`auth_profiles.py`)
10. Pluggable CDP engine routing (`browser_launcher.py` + `cli.py`)
"""

from __future__ import annotations

import asyncio
import base64
import http.server
import json
import socketserver
import threading
from pathlib import Path
from typing import Any

import pytest
from _http_helpers import http_json, http_raw

from psycursis.action_cache import ActionCache, extract_with_schema
from psycursis.annotator import plan_annotations, render_annotated_png
from psycursis.auth_profiles import AuthProfileStore
from psycursis.ax_snapshot import format_ax_snapshot, merge_ax_names_into_elements
from psycursis.backends.mock import MockMultiCursorBackend
from psycursis.browser_launcher import launch_engine_cdp
from psycursis.cdp_diagnostics import capture_cdp_heap, capture_cdp_trace
from psycursis.cli import build_parser
from psycursis.cli_daemon import call_daemon_tool, handle_do_command, read_daemon_state
from psycursis.coordinator import MultiCursorCoordinator
from psycursis.diff_engine import BaselineStore, diff_screenshots, diff_snapshots
from psycursis.hitl_watch import handle_hitl_input, render_watch_html
from psycursis.http_transport import StreamableHttpMcpServer
from psycursis.mcp_server import MultiCursorMcpServer
from psycursis.screencast import encode_frames_or_manifest, resample_frames_cfr
from psycursis.vision import decode_png_to_rgb, encode_rgb_png


def _solid_png(width: int = 320, height: int = 200, rgb: tuple[int, int, int] = (14, 22, 36)) -> bytes:
    return encode_rgb_png(bytes(rgb) * (width * height), width, height)


def test_ax_snapshot_compact_interactive_and_scoped() -> None:
    elements = [
        {"ref": "e1", "tag": "div", "role": "generic", "label": "Wrapper", "x": 10, "y": 10, "in_viewport": True},
        {
            "ref": "e2",
            "tag": "button",
            "role": "button",
            "label": "Submit Order",
            "css_path": "#checkout button.primary",
            "testid": "submit-btn",
            "x": 180,
            "y": 120,
            "in_viewport": True,
        },
        {
            "ref": "e3",
            "tag": "input",
            "role": "textbox",
            "label": "Password",
            "value": "hunter2",
            "is_password": True,
            "x": 180,
            "y": 80,
            "in_viewport": True,
        },
        {
            "ref": "e4",
            "tag": "button",
            "role": "button",
            "label": "Footer Link",
            "x": 180,
            "y": 1400,
            "in_viewport": False,
        },
    ]
    res = format_ax_snapshot(elements, interactive_only=True, compact=True, url="https://example.test", title="Shop")
    assert res["format"] == "ax_compact"
    assert res["element_count"] == 2
    assert res["est_tokens"] > 0
    assert "@e2 [button]" in res["ax_text"]
    assert "hunter2" not in res["ax_text"]
    assert "Wrapper" not in res["ax_text"]
    assert "Footer Link" not in res["ax_text"]

    # Selector scoping narrows to matching element
    scoped = format_ax_snapshot(elements, interactive_only=True, compact=True, selector="#checkout")
    assert scoped["element_count"] == 1
    assert scoped["elements"][0]["ref"] == "e2"

    # Compact mode falls back cleanly if every interactive element is offscreen
    offscreen_only = [elements[3]]
    fallback = format_ax_snapshot(offscreen_only, interactive_only=True, compact=True)
    assert fallback["element_count"] == 1
    assert fallback["elements"][0]["ref"] == "e4"

    # merge_ax_names_into_elements enriches missing ax_role
    enriched = merge_ax_names_into_elements(
        [{"ref": "e2", "label": "Submit Order", "role": "div"}],
        [{"node_id": "1", "role": "button", "name": "Submit Order"}],
    )
    assert enriched[0]["ax_role"] == "button"


def test_annotator_jev_heuristic_direct_and_llm_mock_steering() -> None:
    elements = [
        {
            "ref": "e1",
            "tag": "button",
            "role": "button",
            "label": "Save Changes",
            "x": 120,
            "y": 80,
            "bounds": {"x": 80, "y": 64, "width": 80, "height": 32},
        },
        {
            "ref": "e2",
            "tag": "button",
            "role": "button",
            "label": "Delete Account",
            "x": 240,
            "y": 80,
            "bounds": {"x": 200, "y": 64, "width": 96, "height": 32},
        },
    ]

    class _MockLlmHandler(http.server.BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            length = int(self.headers.get("Content-Length") or 0)
            _ = self.rfile.read(length)
            reply = json.dumps(
                {
                    "choices": [
                        {
                            "message": {
                                "content": json.dumps(
                                    [
                                        {"ref": "e1", "reason": "commits edited record", "priority": 0.94, "intent": "primary"},
                                        {"ref": "e2", "reason": "irreversible deletion trap", "priority": 0.75, "intent": "guard"},
                                    ]
                                )
                            }
                        }
                    ]
                }
            ).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(reply)))
            self.end_headers()
            self.wfile.write(reply)

        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            return

    socketserver.TCPServer.allow_reuse_address = True
    httpd = socketserver.TCPServer(("127.0.0.1", 0), _MockLlmHandler)
    port = httpd.server_address[1]
    t = threading.Thread(target=httpd.serve_forever, daemon=True)
    t.start()

    try:
        async def _run() -> None:
            direct = await plan_annotations(
                elements,
                annotations=[{"ref": "e1", "reason": "pinned by caller", "priority": 0.9}],
            )
            assert direct["strategy_used"] == "direct"
            assert direct["count"] == 1
            assert direct["annotations"][0]["ref"] == "e1"

            jev_plan = await plan_annotations(elements, goal="save changes safely", strategy="heuristic")
            assert jev_plan["count"] == 2
            by_ref = {a["ref"]: a for a in jev_plan["annotations"]}
            assert by_ref["e2"]["destructive"] is True
            assert by_ref["e2"]["color"] == "#ef4444"

            llm_plan = await plan_annotations(
                elements,
                goal="save changes safely",
                strategy="llm",
                llm_url=f"http://127.0.0.1:{port}/v1/chat/completions",
            )
            assert llm_plan["strategy_used"] == "llm"
            assert llm_plan["count"] == 2
            assert llm_plan["annotations"][0]["reason"] == "commits edited record"

        asyncio.run(_run())
    finally:
        httpd.shutdown()
        httpd.server_close()


def test_annotator_renders_valid_png_with_boxes_and_legend() -> None:
    base_png = _solid_png(320, 200)
    assert render_annotated_png(base_png, []) == base_png

    anns = [
        {
            "ref": "e1",
            "label": "Save",
            "reason": "primary action",
            "priority": 0.92,
            "color": "#10b981",
            "bounds": {"x": 40, "y": 40, "width": 80, "height": 30},
        },
        {
            "ref": "e2",
            "label": "Delete",
            "reason": "destructive trap",
            "priority": 0.80,
            "color": "#ef4444",
            "bounds": {"x": 160, "y": 40, "width": 80, "height": 30},
        },
    ]
    out_png = render_annotated_png(base_png, anns, show_legend=True)
    raw_base, bw, bh = decode_png_to_rgb(base_png)
    raw_out, ow, oh = decode_png_to_rgb(out_png)
    assert (ow, oh) == (bw, bh) == (320, 200)
    assert raw_out != raw_base
    # Legend strip at bottom row should differ from solid background
    assert raw_out[(oh - 12) * ow * 3 :] != raw_base[(bh - 12) * bw * 3 :]


def test_diff_engine_snapshot_and_screenshot_baselines(tmp_path: Path) -> None:
    store = BaselineStore(base_dir=tmp_path / "baselines")
    base_elems = [
        {"ref": "e1", "testid": "save", "label": "Save", "x": 100, "y": 80},
        {"ref": "e2", "testid": "old", "label": "Old", "x": 200, "y": 80},
        {"ref": "e3", "testid": "rename", "label": "Beta", "x": 300, "y": 80},
    ]
    curr_elems = [
        {"ref": "e1", "testid": "save", "label": "Save", "x": 130, "y": 80},
        {"ref": "e3", "testid": "rename", "label": "GA", "x": 300, "y": 80},
        {"ref": "e4", "testid": "new", "label": "New", "x": 400, "y": 80},
    ]
    store.save_snapshot("home", base_elems, url="https://example.test")
    loaded = store.load_snapshot("home")
    assert loaded is not None and len(loaded["elements"]) == 3
    assert diff_snapshots(base_elems, base_elems)["changed"] is False

    sdiff = diff_snapshots(base_elems, curr_elems)
    assert sdiff["changed"] is True
    assert sdiff["added_count"] == 1
    assert sdiff["removed_count"] == 1
    assert sdiff["moved_count"] == 1
    assert sdiff["label_changed_count"] == 1

    # Screenshot baselines + SSIM + hotspot box rendering
    w, h = 128, 96
    png_a = _solid_png(w, h, (10, 14, 24))
    buf_b = bytearray(bytes((10, 14, 24)) * (w * h))
    for y in range(16, 48):
        for x in range(16, 48):
            idx = (y * w + x) * 3
            buf_b[idx : idx + 3] = b"\xff\x80\x20"
    png_b = encode_rgb_png(bytes(buf_b), w, h)

    store.save_screenshot("page", png_a)
    assert store.load_screenshot("page") == png_a

    same = diff_screenshots(png_a, png_a)
    assert same["changed"] is False
    assert same["ssim"] == 1.0

    changed = diff_screenshots(png_a, png_b, render_diff_png=True)
    assert changed["changed"] is True
    assert changed["hotspot_count"] >= 1
    assert "diff_png_base64" in changed
    _, dw, dh = decode_png_to_rgb(base64.b64decode(changed["diff_png_base64"]))
    assert (dw, dh) == (w, h)

    mismatch = diff_screenshots(png_a, _solid_png(64, 64))
    assert mismatch["changed"] is True
    assert mismatch["reason"] == "dimension_mismatch"


def test_screencast_resampling_and_manifest_export(tmp_path: Path) -> None:
    frames = [(0.0, b"f0"), (0.08, b"f1"), (0.20, b"f2")]
    cfr = resample_frames_cfr(0.0, 0.30, frames, fps=10.0)
    assert len(cfr) == 3
    assert cfr[0] == b"f0"
    assert cfr[1] == b"f1"
    assert cfr[2] == b"f2"
    assert resample_frames_cfr(0.0, 1.0, [], fps=30.0) == []

    manifest_path = tmp_path / "rec.json"
    out = encode_frames_or_manifest(
        0.0,
        0.30,
        frames,
        manifest_path,
        fps=10.0,
        events=[{"kind": "click", "x": 10, "y": 20}],
    )
    assert out["ok"] is True
    assert out["format"] == "manifest"
    assert manifest_path.is_file()
    saved = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert saved["unique_captured_frames"] == 3
    assert saved["resampled_frame_count"] == 3
    assert saved["event_count"] == 1
    assert Path(saved["keyframe_path"]).is_file()


def test_hitl_watch_html_xss_safe_and_control_input_route() -> None:
    html = render_watch_html(["c1", "c2"], auth_required=True)
    assert ".innerHTML" not in html
    assert "/control/input" in html
    assert "/control/pause" in html
    assert "/control/resume" in html

    class _FakeCdp:
        def __init__(self) -> None:
            self.sent: list[tuple[str, dict[str, Any]]] = []
            self.bubbles: list[tuple[float, float, float, bool]] = []

        def is_available(self) -> bool:
            return True

        async def set_human_bubble(self, x: float, y: float, radius: float, active: bool) -> None:
            self.bubbles.append((x, y, radius, active))

        async def send(self, method: str, params: dict[str, Any]) -> dict[str, Any]:
            self.sent.append((method, params))
            return {}

        async def close(self) -> None:
            return

    async def _run() -> None:
        coord = MultiCursorCoordinator(MockMultiCursorBackend(latency_ms=0.0))
        fake_cdp = _FakeCdp()
        coord.cdp_backend = fake_cdp  # type: ignore[assignment]
        mcp = MultiCursorMcpServer(coord, tool_profile="full")
        srv = StreamableHttpMcpServer(mcp, host="127.0.0.1", port=0)
        host, port = await srv.start()
        try:
            st, hdrs, body = await asyncio.to_thread(http_raw, f"http://{host}:{port}/watch")
            assert st == 200
            assert "text/html" in hdrs.get("content-type", "")
            assert b"HITL WATCH" in body

            click_res = await asyncio.to_thread(
                http_json,
                f"http://{host}:{port}/control/input",
                "POST",
                {"cursor_id": "c1", "type": "click", "x": 150, "y": 240},
            )
            assert click_res["ok"] is True
            assert fake_cdp.bubbles == [(150.0, 240.0, 96.0, True)]
            assert [m for m, _ in fake_cdp.sent] == [
                "Input.dispatchMouseEvent",
                "Input.dispatchMouseEvent",
                "Input.dispatchMouseEvent",
            ]

            assert (await handle_hitl_input(coord, {"type": "scroll", "dy": 120}))["ok"] is True
            assert (await handle_hitl_input(coord, {"type": "type", "text": "hello"}))["ok"] is True
            assert (await handle_hitl_input(coord, {"type": "key", "key": "Enter"}))["ok"] is True
            assert (await handle_hitl_input(coord, {"type": "invalid_op"}))["ok"] is False
        finally:
            await srv.stop()
            await coord.close_pool()

    asyncio.run(_run())


def test_action_cache_fast_path_and_schema_typed_extract(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    cache_path = tmp_path / "cache.json"
    cache = ActionCache(path=cache_path)
    assert cache.lookup("shop.test", "buy") is None
    cache.record("shop.test", "buy", selector="#buy-now", testid="buy", label="Buy Now", healed=False)
    cache.record("shop.test", "buy", selector="#buy-now", healed=True)

    reloaded = ActionCache(path=cache_path)
    entry = reloaded.lookup("shop.test", "buy")
    assert entry is not None
    assert entry["selector"] == "#buy-now"
    assert entry["hits"] == 2
    assert entry["heals"] == 1
    assert reloaded.stats() == {"entries": 1, "total_hits": 2, "total_heals": 1}

    elems = [
        {"ref": "e1", "label": "Total Price", "value": "$1,234.50"},
        {"ref": "e2", "label": "Item Count", "value": "7"},
        {"ref": "e3", "label": "In Stock", "value": "yes"},
    ]
    schema = {
        "properties": {
            "total_price": {"type": "float"},
            "item_count": {"type": "integer"},
            "in_stock": {"type": "boolean"},
            "plan_name": {"type": "string"},
        },
        "required": ["total_price", "item_count", "in_stock"],
    }
    ext = extract_with_schema(elems, "Plan Name: Enterprise\n", schema)
    assert ext["schema_valid"] is True
    assert ext["data"]["total_price"] == 1234.5
    assert ext["data"]["item_count"] == 7
    assert ext["data"]["in_stock"] is True
    assert ext["data"]["plan_name"] == "Enterprise"
    assert ext["field_sources"]["plan_name"] == "text:key_value"

    # Verify coord.cdp_locate_healed hits ActionCache fast path (isolated HOME)
    monkeypatch.setenv("HOME", str(tmp_path))
    async def _run() -> None:
        coord = MultiCursorCoordinator(MockMultiCursorBackend(latency_ms=0.0))
        try:
            snap_elems = [
                {"ref": "e1", "css_path": "#submit-order", "testid": "submit", "label": "Submit Order", "x": 100, "y": 50}
            ]
            r1 = await coord.cdp_locate_healed(
                {"testid": "submit", "label": "Submit Order"},
                elements=snap_elems,
                domain="shop.test",
                cache_key="submit_order",
                use_cache=True,
            )
            assert r1["found"] is True
            drifted_elems = [
                {"ref": "e9", "css_path": "#submit-order", "label": "Complete Purchase", "x": 110, "y": 55}
            ]
            r2 = await coord.cdp_locate_healed(
                {"testid": "submit_old", "label": "Submit Order"},
                elements=drifted_elems,
                domain="shop.test",
                cache_key="submit_order",
                use_cache=True,
            )
            assert r2["found"] is True
            assert r2["strategy_used"] == "memory_selector"
            assert r2["cache_hit"] is True
        finally:
            await coord.close_pool()

    asyncio.run(_run())


def test_cli_daemon_lifecycle_and_do_commands(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("PSYCURSIS_DAEMON_DIR", str(tmp_path))
    assert read_daemon_state("sess") is None

    async def _run() -> None:
        coord = MultiCursorCoordinator(MockMultiCursorBackend(latency_ms=0.0))
        await coord.init_pool(count=1)
        mcp = MultiCursorMcpServer(coord, tool_profile="full")
        token = "unit-test-token"
        srv = StreamableHttpMcpServer(mcp, host="127.0.0.1", port=0, auth_token=token)
        host, port = await srv.start()
        try:
            (tmp_path / "daemon_sess.json").write_text(
                json.dumps({"session": "sess", "host": host, "port": port, "token": token, "pid": 0}),
                encoding="utf-8",
            )
            assert read_daemon_state("sess") is not None

            listed = await asyncio.to_thread(call_daemon_tool, "sess", "pool_status", {})
            assert "cursor_count" in listed or "cursors" in listed

            assert await asyncio.to_thread(handle_do_command, ["--session", "sess", "status"]) == 0
            status_out = json.loads(capsys.readouterr().out)
            assert status_out["running"] is True
            assert status_out["port"] == port

            assert await asyncio.to_thread(handle_do_command, ["--session", "sess", "click", "120,240"]) == 0
            click_out = json.loads(capsys.readouterr().out)
            assert click_out.get("ok") is True or "cursor_id" in click_out

            assert await asyncio.to_thread(handle_do_command, ["--session", "sess", "stop"]) == 0
            assert read_daemon_state("sess") is None
        finally:
            await srv.stop()
            await coord.close_pool()

    asyncio.run(_run())


def test_cdp_diagnostics_trace_and_heap_metrics() -> None:
    class _DiagCdp:
        def __init__(self, fail_tracing: bool = False) -> None:
            self.calls = 0
            self.fail_tracing = fail_tracing

        async def send(self, method: str, params: dict[str, Any]) -> dict[str, Any]:
            if method == "Tracing.start" and self.fail_tracing:
                raise RuntimeError("tracing unsupported")
            if method == "Performance.getMetrics":
                self.calls += 1
                if self.calls == 1:
                    return {
                        "metrics": [
                            {"name": "JSHeapUsedSize", "value": 8 * 1024 * 1024},
                            {"name": "JSHeapTotalSize", "value": 16 * 1024 * 1024},
                            {"name": "Nodes", "value": 420},
                            {"name": "JSEventListeners", "value": 95},
                            {"name": "Documents", "value": 2},
                            {"name": "ScriptDuration", "value": 0.100},
                            {"name": "LayoutDuration", "value": 0.020},
                            {"name": "TaskDuration", "value": 0.150},
                        ]
                    }
                return {
                    "metrics": [
                        {"name": "ScriptDuration", "value": 0.145},
                        {"name": "LayoutDuration", "value": 0.032},
                        {"name": "TaskDuration", "value": 0.215},
                    ]
                }
            return {}

    async def _run() -> None:
        cdp = _DiagCdp()
        heap = await capture_cdp_heap(cdp, collect_gc=True)
        assert heap["ok"] is True
        assert heap["js_heap_used_mb"] == 8.0
        assert heap["js_heap_total_mb"] == 16.0
        assert heap["dom_nodes"] == 420
        assert heap["leak_warning"] is False

        cdp_t = _DiagCdp()
        trace = await capture_cdp_trace(cdp_t, duration_ms=100)
        assert trace["tracing_started"] is True
        assert trace["script_ms"] == 45.0
        assert trace["layout_ms"] == 12.0
        assert trace["task_ms"] == 65.0

        cdp_fb = _DiagCdp(fail_tracing=True)
        trace_fb = await capture_cdp_trace(cdp_fb, duration_ms=100)
        assert trace_fb["ok"] is True
        assert trace_fb["tracing_started"] is False

    asyncio.run(_run())


def test_auth_profiles_encrypted_roundtrip_and_redaction(tmp_path: Path) -> None:
    store = AuthProfileStore(base_dir=tmp_path / "auth")
    secret_val = "super-secret-session-token-XYZ987"
    session = {
        "origin": "https://app.example.test",
        "cookies": [{"name": "sid", "value": secret_val}],
        "local_storage": {"auth_jwt": secret_val},
        "session_storage": {"csrf": "abc123"},
    }
    summary = store.save_profile("work", session, passphrase="correct horse battery")
    assert summary["encrypted"] is True
    assert summary["cookie_count"] == 1
    assert secret_val not in json.dumps(summary)

    raw_file = (tmp_path / "auth" / "work.enc.json").read_text(encoding="utf-8")
    assert secret_val not in raw_file

    listed = store.list_profiles()
    assert len(listed) == 1
    assert secret_val not in json.dumps(listed)

    loaded = store.load_profile("work", passphrase="correct horse battery")
    assert loaded == session

    with pytest.raises(ValueError, match="integrity check failed"):
        store.load_profile("work", passphrase="wrong passphrase")

    # Tamper ciphertext and verify HMAC rejects it
    doc = json.loads(raw_file)
    ct = bytearray(base64.b64decode(doc["envelope"]["ciphertext"]))
    ct[0] ^= 0xFF
    doc["envelope"]["ciphertext"] = base64.b64encode(bytes(ct)).decode("ascii")
    (tmp_path / "auth" / "work.enc.json").write_text(json.dumps(doc), encoding="utf-8")
    with pytest.raises(ValueError, match="integrity check failed"):
        store.load_profile("work", passphrase="correct horse battery")

    assert store.delete_profile("work") is True
    assert store.delete_profile("work") is False


def test_engine_routing_lightpanda_and_remote_cdp(monkeypatch: pytest.MonkeyPatch) -> None:
    args = build_parser().parse_args(["--engine", "lightpanda"])
    assert args.engine == "lightpanda"

    remote = launch_engine_cdp("remote", cdp_url="http://127.0.0.1:9333/")
    assert remote["engine"] == "remote"
    assert remote["cdp_url"] == "http://127.0.0.1:9333"
    assert remote["process"] is None

    with pytest.raises(ValueError, match="requires cdp_url"):
        launch_engine_cdp("remote")

    with pytest.raises(ValueError, match="Unsupported engine"):
        launch_engine_cdp("firefox_magic")

    monkeypatch.setattr("psycursis.browser_launcher.discover_lightpanda", lambda: None)
    with pytest.raises(FileNotFoundError, match="lightpanda binary not found"):
        launch_engine_cdp("lightpanda")

    class _FakeProc:
        pid = 4242

    monkeypatch.setattr("psycursis.browser_launcher.discover_lightpanda", lambda: "/usr/local/bin/lightpanda")
    monkeypatch.setattr("psycursis.browser_launcher.subprocess.Popen", lambda *a, **k: _FakeProc())
    lp = launch_engine_cdp("lightpanda", port=9444)
    assert lp["engine"] == "lightpanda"
    assert lp["cdp_url"] == "http://127.0.0.1:9444"
    assert lp["pid"] == 4242
