"""v9.2.1 performance & parity regression tests (lazy imports, FFI cache, coalescing, /watch bytes)."""

from __future__ import annotations

import asyncio
import http.client
import json
import math
import subprocess
import sys
from typing import Any

from psycursis.backends.mock import MockMultiCursorBackend
from psycursis.coordinator import MultiCursorCoordinator
from psycursis.hitl_watch import render_watch_html, render_watch_html_bytes
from psycursis.http_transport import StreamableHttpMcpServer
from psycursis.mcp_server import MultiCursorMcpServer
from psycursis.native_bridge import (
    EXPECTED_ABI_VERSION,
    beltrami_abc_3d,
    paired_bootstrap_ci,
    plan_swarm_step,
    smooth_trajectory,
)
from psycursis.policy import redact_sensitive_data, redact_sensitive_text
from psycursis.watch_ui import build_watch_html_bytes


def test_lazy_imports_keep_cli_startup_light() -> None:
    code = (
        "import sys, psycursis, psycursis.cli; "
        "assert 'psycursis.coordinator' not in sys.modules; "
        "assert 'psycursis.http_transport' not in sys.modules; "
        "assert 'psycursis.native_bridge' not in sys.modules; "
        "parser = psycursis.cli.build_parser(); "
        "assert 'psycursis.coordinator' not in sys.modules; "
        "assert psycursis.__version__; "
        "print('ok')"
    )
    proc = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        check=True,
    )
    assert proc.stdout.strip() == "ok"

    # Explicit attribute access still resolves lazy exports cleanly.
    from psycursis import MultiCursorCoordinator as ExportedCoord

    assert ExportedCoord is MultiCursorCoordinator


def test_beltrami_abc_3d_exact_formula_parity() -> None:
    for x, y, z, lam in [
        (0.0, 0.0, 0.0, 1.0),
        (0.37, -1.12, 2.41, 0.85),
        (3.14, 1.57, -0.78, 1.5),
    ]:
        fast = beltrami_abc_3d(x, y, z, lam, force_python=False)
        py = beltrami_abc_3d(x, y, z, lam, force_python=True)
        expected = (
            math.sin(lam * y) + math.cos(lam * z),
            math.sin(lam * z) + math.cos(lam * x),
            math.sin(lam * x) + math.cos(lam * y),
        )
        assert fast == py == expected


def test_smooth_trajectory_and_plan_swarm_step_buffer_reuse() -> None:
    # Avoided bubble True & False cases still match python fallback and report rust_cdylib
    for ax, ay, ar, expect_avoid in [
        (300.0, 200.0, 60.0, True),
        (300.0, 420.0, 40.0, False),
        (0.0, 0.0, 0.0, False),
    ]:
        rs = smooth_trajectory(100.0, 200.0, 500.0, 200.0, steps=32, curvature=0.0, avoid_x=ax, avoid_y=ay, avoid_radius=ar)
        py = smooth_trajectory(100.0, 200.0, 500.0, 200.0, steps=32, curvature=0.0, avoid_x=ax, avoid_y=ay, avoid_radius=ar, force_python=True)
        assert rs["backend"] == "rust_cdylib"
        assert rs["abi_version"] == EXPECTED_ABI_VERSION
        assert rs["avoided_bubble"] is expect_avoid
        assert py["avoided_bubble"] is expect_avoid
        for wp_r, wp_p in zip(rs["waypoints"], py["waypoints"]):
            assert abs(wp_r["x"] - wp_p["x"]) < 1e-3
            assert abs(wp_r["y"] - wp_p["y"]) < 1e-3

    # Reuse TLS ctypes buffers across shrinking and growing cursor counts
    for n in (1, 64, 128, 3):
        cursors: list[dict[str, object]] = [
            {
                "x": float((i * 19) % 800),
                "y": float((i * 23) % 600),
                "lease_bounds": {"x": 0.0, "y": 0.0, "width": 900.0, "height": 700.0} if i % 2 == 0 else None,
            }
            for i in range(n)
        ]
        targets: list[dict[str, object]] = [{"x": 400.0 + i, "y": 300.0} for i in range(n)]
        rs = plan_swarm_step(cursors, targets, bubble={"x": 400.0, "y": 300.0, "radius": 50.0, "active": True})
        py = plan_swarm_step(cursors, targets, bubble={"x": 400.0, "y": 300.0, "radius": 50.0, "active": True}, force_python=True)
        assert rs["backend"] == "rust_cdylib"
        assert len(rs["positions"]) == n
        for pr, pp in zip(rs["positions"], py["positions"]):
            assert abs(pr["x"] - pp["x"]) < 0.02
            assert abs(pr["y"] - pp["y"]) < 0.02


def test_swarm_step_coalesces_shared_window_state() -> None:
    async def _run() -> None:
        coord = MultiCursorCoordinator(MockMultiCursorBackend(latency_ms=0.0))
        await coord.init_pool(count=4)
        orig_ws = coord.window_state
        calls = 0

        async def _counting_ws(*args: Any, **kwargs: Any) -> dict[str, object]:
            nonlocal calls
            calls += 1
            return await orig_ws(*args, **kwargs)

        coord.window_state = _counting_ws  # type: ignore[method-assign]
        res = await coord.swarm_fork(
            branches=[
                {"goal": "click submit"},
                {"goal": "click cancel"},
                {"goal": "open settings"},
                {"goal": "check status"},
            ]
        )
        assert len(res["branches"]) == 4
        assert calls == 1

    asyncio.run(_run())


def test_render_watch_html_bytes_cached_and_exact() -> None:
    build_watch_html_bytes.cache_clear()
    b1 = render_watch_html_bytes(("c1", "c2"), auth_required=False)
    b2 = render_watch_html_bytes(("c1", "c2"), auth_required=False)
    expected = render_watch_html(["c1", "c2"], auth_required=False).encode("utf-8")
    assert b1 == expected
    assert b1 is b2
    info = build_watch_html_bytes.cache_info()
    assert info.hits >= 1


def test_policy_redaction_fast_path_preserves_all_patterns() -> None:
    assert redact_sensitive_text("ok") == "ok"
    assert redact_sensitive_text("click submit button") == "click submit button"
    assert redact_sensitive_text("a\u200bb\ufeffc") == "abc"
    samples = [
        "Authorization: Bearer abcdefgh123456",
        "key=sk-1234567890abcdef",
        "tok=ghp_1234567890abcdef",
        "g=AIzaSyA1234567890abcdef",
        "aws=AKIAIOSFODNN7EXAMPLE",
        "sl=xoxb-123456-abcdef",
        "jwt=eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.dozjgNryP4J3jVmNHl0w5N_XgL0n3I9PlFUP0THsR8U",
    ]
    for s in samples:
        redacted = redact_sensitive_text(s)
        assert "[REDACTED]" in redacted, f"failed to redact {s}"
    data = redact_sensitive_data({
        "password": "secret-value",
        "api_key": 12345,
        "count": 3,
        "nested": {"authorization": "Bearer xyz123456789", "ok": True, "empty": ""},
        "items": ("ok", "sk-1234567890abcdef"),
    })
    assert data["password"] == "[REDACTED]"
    assert data["api_key"] == 12345
    assert data["count"] == 3
    assert data["nested"]["authorization"] == "[REDACTED]"
    assert data["nested"]["empty"] == ""
    assert data["items"] == ["ok", "[REDACTED]"]


def test_paired_bootstrap_ci_buffer_reuse() -> None:
    for n in (4, 32, 80, 5):
        a = [float(i) * 0.5 + 1.0 for i in range(n)]
        b = [float(i) * 0.3 for i in range(n)]
        rs = paired_bootstrap_ci(a, b, n_resamples=250, seed=77, force_python=False)
        py = paired_bootstrap_ci(a, b, n_resamples=250, seed=77, force_python=True)
        for v_r, v_p in zip(rs, py):
            assert abs(v_r - v_p) < 1e-9


def test_stream_mock_unchanged_204_parity() -> None:
    def _fetch(host: str, port: int, path: str) -> tuple[int, dict[str, str], bytes]:
        conn = http.client.HTTPConnection(host, port, timeout=2.0)
        conn.request("GET", path)
        resp = conn.getresponse()
        data = resp.read()
        hdrs = {k.lower(): v for k, v in resp.getheaders()}
        conn.close()
        return int(resp.status), hdrs, data

    async def _run() -> None:
        coord = MultiCursorCoordinator(MockMultiCursorBackend(latency_ms=0.0))
        await coord.init_pool(count=1)
        srv = StreamableHttpMcpServer(MultiCursorMcpServer(coord), host="127.0.0.1", port=0)
        host, port = await srv.start()
        try:
            st, hdrs, body = await asyncio.to_thread(_fetch, host, port, "/stream/c1?after=1&unchanged=204")
            assert st == 204
            assert body == b""
            assert hdrs["x-psycursis-viewport"] == "640x360"
            assert hdrs["x-psycursis-frame-seq"] == "1"
            assert hdrs["x-frame"] == "1"
            assert hdrs["cache-control"] == "no-store"

            st2, _hdrs2, body2 = await asyncio.to_thread(_fetch, host, port, "/stream/c1?format=jpeg")
            assert st2 == 200
            assert json.loads(body2.decode("utf-8"))["reason"] == "no_live_cdp_tab"
        finally:
            await srv.stop()
            await coord.close_pool()

    asyncio.run(_run())


def test_ensure_cdp_auto_starts_unstarted_backend_and_skips_lost() -> None:
    class _StubCdp:
        def __init__(self, *, lost: str = "") -> None:
            self.cdp_url = "http://127.0.0.1:9999"
            self._ws: object | None = None
            self._reader_task: object | None = None
            self._lost = lost
            self.starts = 0

        def is_available(self) -> bool:
            return self._ws is not None and not self._lost

        async def start(self) -> None:
            self.starts += 1
            self._ws = object()

        async def snapshot_dom(self, max_elements: int = 120) -> dict[str, object]:
            return {"url": "https://example.test", "title": "stub", "elements": [], "max_elements": max_elements}

        async def screenshot(self, **_kwargs: Any) -> dict[str, object]:
            return {"ok": True, "data_base64": ""}

        async def close(self) -> None:
            return None

    async def _run() -> None:
        coord = MultiCursorCoordinator(MockMultiCursorBackend(latency_ms=0.0))
        await coord.init_pool(count=1)
        stub = _StubCdp()
        coord.cdp_backend = stub  # type: ignore[assignment]
        snap = await coord.cdp_snapshot()
        assert snap["title"] == "stub"
        assert stub.starts == 1
        shot = await coord.cdp_screenshot()
        assert shot["ok"] is True
        assert stub.starts == 1

        # Lost backend must NOT be auto-restarted
        lost = _StubCdp(lost="target closed")
        coord.cdp_backend = lost  # type: ignore[assignment]
        try:
            await coord.cdp_snapshot()
            raise AssertionError("Expected RuntimeError for lost backend")
        except RuntimeError:
            pass
        assert lost.starts == 0
        await coord.close_pool()

    asyncio.run(_run())
