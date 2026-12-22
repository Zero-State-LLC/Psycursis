"""Tests for Psycursis v7.0.0 ('Apex') features across all 6 milestones."""

from __future__ import annotations

import asyncio
import base64
import tempfile
import threading
import time
from pathlib import Path

from _http_helpers import http_json, http_request

from psycursis import __version__
from psycursis.backends.cdp import CdpMultiPointerBackend
from psycursis.backends.cdp_extensions import (
    NetworkCaptureBuffer,
    NetworkMockRegistry,
    SessionVault,
    validate_upload_files,
    wait_for_download_file,
)
from psycursis.backends.mock import MockMultiCursorBackend
from psycursis.browser_launcher import discover_browsers
from psycursis.coordinator import MultiCursorCoordinator
from psycursis.healer import ElementFingerprint, compile_trace_to_playbook, resolve_against_elements
from psycursis.http_transport import StreamableHttpMcpServer
from psycursis.mcp_server import TOOL_DEFINITIONS, MultiCursorMcpServer
from psycursis.native_bridge import EXPECTED_ABI_VERSION, roi_delta, ssim_diff
from psycursis.vision import encode_rgb_png


def _make_rgb(w: int, h: int, fill: tuple[int, int, int]) -> bytes:
    return bytes(fill) * (w * h)


def _paint_rect(buf: bytes, w: int, h: int, x0: int, y0: int, x1: int, y1: int, color: tuple[int, int, int]) -> bytes:
    arr = bytearray(buf)
    for y in range(max(0, y0), min(h, y1)):
        for x in range(max(0, x0), min(w, x1)):
            i = (y * w + x) * 3
            arr[i], arr[i + 1], arr[i + 2] = color
    return bytes(arr)


def test_version_and_abi_750() -> None:
    from pathlib import Path

    assert __version__ == (Path(__file__).resolve().parent.parent / "VERSION").read_text(encoding="utf-8").strip()
    assert EXPECTED_ABI_VERSION == 750
    assert len(TOOL_DEFINITIONS) == 73


def test_browser_discovery_finds_playwright_or_native() -> None:
    browsers = discover_browsers()
    assert isinstance(browsers, list)
    if browsers:
        assert any(not b["is_snap_stub"] for b in browsers)
        assert any(b["platform"] in {"linux", "darwin", "win32", "playwright"} for b in browsers)


def test_cdp_contexts_session_vault_and_uploads() -> None:
    with tempfile.TemporaryDirectory() as td:
        vault = SessionVault(Path(td) / "sessions.json")
        saved = vault.save(
            "admin",
            cookies=[
                {"name": "session_id", "value": "abc"},
                {"name": "auth_token", "value": "super-secret-jwt"},
            ],
            origins={"https://app.example.com": {"apiKey": "sk-12345", "theme": "dark"}},
            url="https://app.example.com",
            redact=True,
        )
        assert saved["ok"] is True
        loaded = vault.load("admin")
        assert loaded is not None
        tok = [c for c in loaded["cookies"] if c["name"] == "auth_token"][0]
        assert tok["value"] == "REDACTED"
        assert vault.list()["count"] == 1
        assert vault.delete("admin")["ok"] is True
        assert vault.list()["count"] == 0

        # Upload validation
        f = Path(td) / "report.csv"
        f.write_text("a,b\n1,2\n", encoding="utf-8")
        assert validate_upload_files([str(f)]) == [str(f.resolve())]

        # Download watcher
        dl_dir = Path(td) / "dl"
        dl_dir.mkdir()
        before = set()

        def _drop_file() -> None:
            time.sleep(0.1)
            (dl_dir / "export.part").write_text("partial", encoding="utf-8")
            time.sleep(0.1)
            (dl_dir / "export.csv").write_text("ok", encoding="utf-8")

        threading.Thread(target=_drop_file, daemon=True).start()
        res = asyncio.run(wait_for_download_file(dl_dir, before, timeout_s=2.0, poll_s=0.05))
        assert res["completed"] is True
        assert res["filename"] == "export.csv"


def test_network_capture_and_deterministic_mock() -> None:
    mocks = NetworkMockRegistry()
    mocks.add("*/api/checkout", status=201, json_body={"order_id": "ORD-7"})
    hit = mocks.match("https://shop.test/api/checkout")
    assert hit is not None and hit["status"] == 201 and hit["hits"] == 1
    assert mocks.match("https://shop.test/api/other") is None

    cap = NetworkCaptureBuffer(max_entries=10)
    cap.start("*/api/*", include_bodies=True)
    cap.on_request({"requestId": "r1", "request": {"method": "POST", "url": "https://shop.test/api/login"}, "type": "XHR"})
    entry = cap.on_response({"requestId": "r1", "response": {"url": "https://shop.test/api/login", "status": 200, "mimeType": "application/json"}, "type": "XHR"})
    assert entry is not None
    cap.attach_body(entry, '{"token":"sk-live-secret-abcdef123456"}')
    listed = cap.list()
    assert listed["count"] == 1
    assert "sk-live-secret-abcdef123456" not in str(listed["entries"][0]["body_preview"])


def test_five_anchor_self_healing_and_trace_compiler() -> None:
    elements = [
        {"ref": "e9", "testid": "btn-pay", "role": "button", "label": "Complete Order", "css_path": "#checkout > button.primary", "rel_bbox": [0.75, 0.80, 0.2, 0.06], "x": 960, "y": 640},
        {"ref": "e10", "testid": "nav-home", "role": "link", "label": "Home", "css_path": "nav > a", "rel_bbox": [0.1, 0.05, 0.08, 0.04], "x": 120, "y": 40},
    ]
    # Direct ref shifted (e1 -> e9), should heal via testid
    fp = ElementFingerprint(ref="e1", testid="btn-pay", role="button", label="Pay Now")
    res = resolve_against_elements(elements, fp)
    assert res["found"] is True and res["healed"] is True and res["strategy_used"] == "testid"
    assert res["ref"] == "e9"

    # testid changed too, should heal via role + fuzzy label
    fp2 = ElementFingerprint(ref="e99", testid="btn-pay-v2", role="button", label="Complete Order")
    res2 = resolve_against_elements(elements, fp2)
    assert res2["found"] is True and res2["healed"] is True and res2["strategy_used"] == "role_and_name"

    # Trace-to-playbook compiler skips ESC events and parameterizes typed values
    events = [
        {"kind": "cursor_type", "label": "Email", "testid": "email-input", "status": "acted", "args": {"text": "ada@zero-state.dev"}},
        {"kind": "cursor_click", "label": "Delete All", "status": "escalated"},
        {"kind": "cursor_click", "label": "Complete Order", "testid": "btn-pay", "status": "acted", "x": 960, "y": 640},
    ]
    pb = compile_trace_to_playbook(events, name="checkout_flow", parameterize=True)
    assert len(pb["steps"]) == 2
    assert pb["parameters"] == ["email"]
    assert pb["steps"][0]["args"]["text"] == "{email}"


def test_rust_ssim_and_roi_delta_parity_and_watchers() -> None:
    w, h = 32, 32
    a = _make_rgb(w, h, (20, 24, 36))
    b = _paint_rect(a, w, h, 8, 8, 24, 24, (240, 210, 60))

    r_rust = ssim_diff(a, b, w, h)
    r_py = ssim_diff(a, b, w, h, force_python=True)
    assert r_rust["engine"] == "rust_cdylib"
    assert abs(r_rust["ssim"] - r_py["ssim"]) < 1e-4
    assert r_rust["dhash_dist"] == r_py["dhash_dist"]
    assert r_rust["changed_bbox"] == r_py["changed_bbox"]
    assert r_rust["ssim"] < 0.85

    d_rust = roi_delta(a, b, w, h, 8, 8, 16, 16)
    d_py = roi_delta(a, b, w, h, 8, 8, 16, 16, force_python=True)
    assert d_rust["engine"] == "rust_cdylib"
    assert abs(d_rust["mad"] - d_py["mad"]) < 1e-4
    assert abs(d_rust["changed_ratio"] - d_py["changed_ratio"]) < 1e-4

    # Vision watcher triggers via MCP tool + resource
    async def _run() -> None:
        coord = MultiCursorCoordinator(primary_backend=MockMultiCursorBackend())
        b64_a = base64.b64encode(encode_rgb_png(a, w, h)).decode("ascii")
        b64_b = base64.b64encode(encode_rgb_png(b, w, h)).decode("ascii")
        await coord.vision_watch(action="start", name="toast", roi=[8, 8, 16, 16], threshold=0.1)
        p1 = await coord.vision_watch(action="poll", watcher_id="toast", image_b64=b64_a)
        assert p1["triggered"] is False and p1["baseline_set"] is True
        p2 = await coord.vision_watch(action="poll", watcher_id="toast", image_b64=b64_b)
        assert p2["triggered"] is True and p2["mad"] > 0.5
        snap = await coord.vision_watch(action="status")
        assert snap["watchers"][0]["triggers"] == 1
        assert await coord.vision_watch(action="stop", watcher_id="toast")

    asyncio.run(_run())


def test_bidirectional_mission_control_http_endpoints() -> None:
    async def _run() -> None:
        cdp = CdpMultiPointerBackend("http://127.0.0.1:9999", mode="hybrid")
        coord = MultiCursorCoordinator(primary_backend=MockMultiCursorBackend(), cdp_backend=cdp)
        await coord.init_pool(count=2)
        srv = MultiCursorMcpServer(coord, tool_profile="full")
        http_srv = StreamableHttpMcpServer(srv, host="127.0.0.1", port=0)
        _host, port = await http_srv.start()
        base = f"http://127.0.0.1:{port}"
        try:
            health = await asyncio.to_thread(http_json, f"{base}/health")
            from psycursis import __version__

            assert health["version"] == __version__
            assert health["tools"] == 73
            assert health["paused"] is False

            p = await asyncio.to_thread(http_json, f"{base}/control/pause", "POST", {})
            assert p["result"]["paused"] is True
            r = await asyncio.to_thread(http_json, f"{base}/control/resume", "POST", {})
            assert r["result"]["paused"] is False
            b = await asyncio.to_thread(http_json, f"{base}/control/bubble", "POST", {"x": 400, "y": 300, "radius": 80, "active": True})
            assert b["ok"] is True
            cmd = await asyncio.to_thread(http_json, f"{base}/control/command", "POST", {"text": "heatmap"})
            assert cmd["ok"] is True
            st, _hdrs, _body = await asyncio.to_thread(http_request, f"{base}/stream/c1")
            assert st == 200
        finally:
            await http_srv.stop()
            await coord.close_pool()

    asyncio.run(_run())


def test_playwright_candidates_ignores_permission_error(monkeypatch) -> None:
    from psycursis import browser_launcher

    orig_is_dir = Path.is_dir

    def _boom(self: Path) -> bool:
        if "ms-playwright" in str(self):
            raise PermissionError("simulated unreadable cache")
        return orig_is_dir(self)

    monkeypatch.setattr(Path, "is_dir", _boom)
    assert browser_launcher._playwright_candidates() == []
