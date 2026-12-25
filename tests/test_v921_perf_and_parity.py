"""v9.2.1 performance & parity regression tests (lazy imports, FFI cache, coalescing, /watch bytes)."""

from __future__ import annotations

import asyncio
import math
import subprocess
import sys
from typing import Any

from psycursis.backends.mock import MockMultiCursorBackend
from psycursis.coordinator import MultiCursorCoordinator
from psycursis.hitl_watch import render_watch_html, render_watch_html_bytes
from psycursis.native_bridge import (
    EXPECTED_ABI_VERSION,
    beltrami_abc_3d,
    plan_swarm_step,
    smooth_trajectory,
)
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
