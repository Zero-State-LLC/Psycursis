"""Tests for Psycursis v7.1.0 live autonomy upgrades and module decomposition."""

from __future__ import annotations

import asyncio
import base64
import io

from PIL import Image

from psycursis.backends.mock import MockMultiCursorBackend
from psycursis.coord_cdp import CoordinatorCdpMixin
from psycursis.coord_swarm import CoordinatorSwarmMixin
from psycursis.coord_vision import CoordinatorVisionMixin
from psycursis.coordinator import MultiCursorCoordinator
from psycursis.mcp_schemas import TOOL_DEFINITIONS as SCHEMA_TOOLS
from psycursis.mcp_server import TOOL_DEFINITIONS as SERVER_TOOLS
from psycursis.orbital import compute_matrix_diff


def _make_png_b64(color: tuple[int, int, int], size: tuple[int, int] = (32, 32)) -> str:
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, format="PNG")
    return base64.b64encode(buf.getvalue()).decode("ascii")


def test_coordinator_mixin_mro_and_schema_reexport() -> None:
    assert issubclass(MultiCursorCoordinator, CoordinatorCdpMixin)
    assert issubclass(MultiCursorCoordinator, CoordinatorSwarmMixin)
    assert issubclass(MultiCursorCoordinator, CoordinatorVisionMixin)
    assert SCHEMA_TOOLS is SERVER_TOOLS
    assert len(SERVER_TOOLS) == 71


def test_swarm_run_honors_pause_gate_and_resumes() -> None:
    async def _run() -> None:
        coord = MultiCursorCoordinator(primary_backend=MockMultiCursorBackend())
        await coord.init_pool(count=2)
        try:
            # Timeout while paused stops cleanly with paused_stopped=True
            coord.set_paused(True)
            stopped = await coord.swarm_run(
                goals=[{"cursor_id": "c1", "goal": "click submit", "candidates": [{"id": "btn", "kind": "click", "label": "submit"}]}],
                max_steps=2,
                pause_wait_s=0.12,
            )
            assert stopped["paused_stopped"] is True
            assert stopped["steps_run"] == 0

            # Resume unblocks an in-flight paused swarm_run
            async def _unpause_later() -> None:
                await asyncio.sleep(0.1)
                coord.set_paused(False)

            task = asyncio.create_task(_unpause_later())
            resumed = await coord.swarm_run(
                goals=[{"cursor_id": "c1", "goal": "click submit", "candidates": [{"id": "btn", "kind": "click", "label": "submit"}]}],
                max_steps=1,
                pause_wait_s=2.0,
            )
            await task
            assert resumed["paused_stopped"] is False
            assert resumed["steps_run"] == 1
        finally:
            coord.set_paused(False)
            await coord.close_pool()

    asyncio.run(_run())


def test_vision_watch_auto_poll_fires_event_and_cancels_on_close() -> None:
    frames = [
        _make_png_b64((0, 0, 0)),
        _make_png_b64((255, 255, 255)),
        _make_png_b64((255, 255, 255)),
    ]
    idx = {"i": 0}

    async def _run() -> None:
        coord = MultiCursorCoordinator(primary_backend=MockMultiCursorBackend())
        await coord.init_pool(count=1)

        async def _fake_screenshot(cursor_id=None, **_kwargs):
            frame = frames[min(idx["i"], len(frames) - 1)]
            idx["i"] += 1
            return {"format": "png", "data": frame}

        coord.cdp_screenshot = _fake_screenshot  # type: ignore[method-assign]
        try:
            started = await coord.vision_watch(
                action="start",
                name="auto-hero",
                threshold=0.05,
                auto_poll=True,
                interval_ms=50,
            )
            assert started["watcher"]["auto_poll"] is True
            assert started["polling_tasks"] == 1

            await asyncio.sleep(0.28)
            status = await coord.vision_watch(action="status")
            assert len(status["recent_alerts"]) >= 1
            assert status["recent_alerts"][0]["watcher_id"] == "auto-hero"
            events = coord.event_bus.recent(limit=20)
            assert any(e.get("type") == "vision_watch_triggered" for e in events)
        finally:
            await coord.close_pool()
            assert coord._watcher_tasks == {}

    asyncio.run(_run())


def test_swarm_matrix_computes_ssim_and_visual_drift() -> None:
    img_a = _make_png_b64((15, 23, 42), size=(64, 64))
    img_b = _make_png_b64((15, 23, 42), size=(64, 64))
    img_c = _make_png_b64((240, 240, 240), size=(64, 64))

    async def _run() -> None:
        coord = MultiCursorCoordinator(primary_backend=MockMultiCursorBackend())
        await coord.init_pool(count=1)
        try:
            diff = await coord.swarm_matrix(
                realities=[
                    {"label": "desktop-dark", "width": 1280, "height": 800, "simulated_image_b64": img_a},
                    {"label": "desktop-same", "width": 1280, "height": 800, "simulated_image_b64": img_b},
                    {"label": "desktop-flash", "width": 1280, "height": 800, "simulated_image_b64": img_c},
                ],
                capture_ssim=True,
            )
            assert diff["realities"][0]["ssim"] == 1.0
            assert diff["realities"][1]["ssim"] >= 0.99
            assert diff["realities"][2]["ssim"] < 0.92
            assert any(d["kind"] == "visual_ssim_drift" and d["reality"] == "desktop-flash" for d in diff["divergences"])
        finally:
            await coord.close_pool()

    asyncio.run(_run())

    no_drift = compute_matrix_diff([
        {"label": "a", "ssim": 1.0},
        {"label": "b", "ssim": 0.98},
    ])
    assert no_drift["verdict"] == "consistent"
