"""Live integration test against the installed `cua-driver` Python SDK (if present)."""

from __future__ import annotations

import asyncio

import pytest

pytest.importorskip("cua_driver")

from psycursis import MultiCursorCoordinator, TargetWindow
from psycursis.backends.cua_driver import CuaDriverBackend


def test_live_cua_driver_sdk_pool_lifecycle() -> None:
    async def run() -> None:
        backend = CuaDriverBackend(transport="sdk")
        assert backend.is_available() is True
        coord = MultiCursorCoordinator(backend)

        init_res = await coord.init_pool(
            count=5,
            target=TargetWindow(pid=1, window_id=1),
            label_prefix="AI-",
        )
        assert init_res["count"] == 5
        assert [c["label"] for c in init_res["cursors"]] == [f"AI-{i:02d}" for i in range(1, 6)]

        tools = backend.list_tools()
        assert len(tools) >= 50
        for expected in ("move_cursor", "click", "drag", "scroll", "set_agent_cursor_badge", "parallel_mouse_drag"):
            assert expected in tools

        caps = coord.capabilities()
        assert "cua_driver" in caps.available_tiers
        assert "linux_mpx" in caps.available_tiers
        assert caps.parallel_drag_mode == "x11_mpx"

        close_res = await coord.close_pool()
        assert close_res["closed"] is True
        assert close_res["cursors_released"] == 5

    asyncio.run(run())
