"""Unit tests for MultiCursorCoordinator."""

from __future__ import annotations

import asyncio

from psycursis import ConflictPolicy, DragSpec, MultiCursorCoordinator, TargetWindow
from psycursis.backends.cdp import CdpMultiPointerBackend
from psycursis.backends.mock import MockMultiCursorBackend


def test_pool_init_labels_panes_and_aliases() -> None:
    async def run() -> None:
        mock = MockMultiCursorBackend(latency_ms=0.0)
        coord = MultiCursorCoordinator(mock)
        res = await coord.init_pool(
            count=10,
            target=TargetWindow(pid=4242, window_id=99),
            panes={"c1": "Book1", "AI-02": "Graph1"},
        )
        assert res["count"] == 10
        labels = [c["label"] for c in res["cursors"]]
        assert labels == [f"AI-{i:02d}" for i in range(1, 11)]
        assert len({c["session_name"] for c in res["cursors"]}) == 10
        assert res["cursors"][0]["pane"] == "Book1"
        assert res["cursors"][1]["pane"] == "Graph1"

        # Alias resolution by label (case-insensitive)
        await coord.move("AI-01", 100, 200)
        assert coord.slots["c1"].x == 100
        assert coord.slots["c1"].y == 200
        await coord.move("ai-10", 50, 75, steps=4, duration_ms=0)
        assert coord.slots["c10"].x == 50
        assert coord.slots["c10"].y == 75
        move_events = [e for e in mock.events if e["action"] == "move" and e["cursor_id"] == "c10"]
        assert len(move_events) == 4
        await coord.close_pool()

    asyncio.run(run())


def test_concurrent_ax_clicks_run_in_parallel() -> None:
    async def run() -> None:
        mock = MockMultiCursorBackend(latency_ms=25.0)
        coord = MultiCursorCoordinator(mock)
        win = TargetWindow(pid=100, window_id=1)
        await coord.init_pool(count=5, target=win, conflict_policy=ConflictPolicy.SWITCHED)

        await asyncio.gather(
            *(coord.click(f"c{i}", element_token=f"el_{i}") for i in range(1, 6))
        )
        assert mock.max_concurrent_ax_ops >= 2
        assert mock.max_concurrent_pixel_ops == 0
        await coord.close_pool()

    asyncio.run(run())


def test_switched_policy_serializes_same_window_pixel_clicks_but_parallelizes_different_windows() -> None:
    async def run() -> None:
        # Same window -> strictly mutually exclusive
        mock_same = MockMultiCursorBackend(latency_ms=25.0)
        coord_same = MultiCursorCoordinator(mock_same)
        same_win = TargetWindow(pid=200, window_id=10)
        await coord_same.init_pool(count=5, target=same_win, conflict_policy=ConflictPolicy.SWITCHED)

        await asyncio.gather(
            *(coord_same.click(f"c{i}", x=10 * i, y=20) for i in range(1, 6))
        )
        assert mock_same.max_concurrent_pixel_ops == 1
        await coord_same.close_pool()

        # Different windows -> concurrent across windows
        mock_diff = MockMultiCursorBackend(latency_ms=25.0)
        coord_diff = MultiCursorCoordinator(mock_diff)
        await coord_diff.init_pool(count=2, conflict_policy=ConflictPolicy.SWITCHED)
        win_a = TargetWindow(pid=301, window_id=1)
        win_b = TargetWindow(pid=302, window_id=2)
        await asyncio.gather(
            coord_diff.click("c1", x=10, y=10, target=win_a),
            coord_diff.click("c2", x=20, y=20, target=win_b),
        )
        assert mock_diff.max_concurrent_pixel_ops >= 2
        await coord_diff.close_pool()

    asyncio.run(run())


def test_batch_with_ten_cursors() -> None:
    async def run() -> None:
        mock = MockMultiCursorBackend(latency_ms=5.0)
        coord = MultiCursorCoordinator(mock)
        win = TargetWindow(pid=500, window_id=7)
        await coord.init_pool(count=10, target=win, conflict_policy=ConflictPolicy.SWITCHED)

        actions = [
            {"cursor_id": "c1", "action": "move", "x": 100, "y": 100, "steps": 3},
            {"cursor_id": "AI-02", "action": "move", "x": 200, "y": 120},
            {"cursor_id": "c3", "action": "click", "element_token": "btn_3"},
            {"cursor_id": "c4", "action": "click", "element_token": "btn_4"},
            {"cursor_id": "c5", "action": "click", "x": 300, "y": 300},
            {"cursor_id": "c6", "action": "click", "x": 350, "y": 300},
            {"cursor_id": "c7", "action": "scroll", "x": 400, "y": 200, "dy": -120},
            {"cursor_id": "c8", "action": "type_text", "text": "hello", "element_token": "input_8"},
            {"cursor_id": "c9", "action": "move", "x": 600, "y": 400},
            {"cursor_id": "c10", "action": "drag", "from_x": 10, "from_y": 10, "to_x": 90, "to_y": 90, "steps": 2, "duration_ms": 0},
        ]
        res = await coord.batch(actions)
        assert res["count"] == 10
        assert len(res["results"]) == 10
        assert coord.slots["c1"].x == 100
        assert coord.slots["c2"].x == 200
        assert coord.slots["c10"].x == 90
        await coord.close_pool()

    asyncio.run(run())


class _FakeCdp(CdpMultiPointerBackend):
    def __init__(self) -> None:
        super().__init__(cdp_url="ws://127.0.0.1:9222/fake", mode="pointer")
        self.called = False

    def is_available(self) -> bool:
        return True

    async def parallel_drag(self, slots_and_drags, target):  # type: ignore[override]
        self.called = True
        return {
            "tier": "cdp_browser",
            "execution_mode": "cdp_pointer",
            "contacts": len(slots_and_drags),
        }

    async def close(self) -> None:
        return None


def test_parallel_drag_tier_escalation() -> None:
    async def run() -> None:
        drags = [
            DragSpec(cursor_id=f"c{i}", from_x=10 * i, from_y=10, to_x=10 * i + 50, to_y=80, steps=2, duration_ms=0)
            for i in range(1, 6)
        ]

        # 1. CDP takes priority
        mock_cdp = MockMultiCursorBackend(simulate_parallel_drag=True, latency_ms=0.0)
        fake_cdp = _FakeCdp()
        coord_cdp = MultiCursorCoordinator(mock_cdp, cdp_backend=fake_cdp)
        await coord_cdp.init_pool(count=5)
        res_cdp = await coord_cdp.parallel_drag(drags)
        assert res_cdp["execution_mode"] == "cdp_pointer"
        assert fake_cdp.called is True
        await coord_cdp.close_pool()

        # 2. X11 MPX when no CDP
        mock_mpx = MockMultiCursorBackend(simulate_parallel_drag=True, latency_ms=0.0)
        coord_mpx = MultiCursorCoordinator(mock_mpx)
        await coord_mpx.init_pool(count=5)
        res_mpx = await coord_mpx.parallel_drag(drags)
        assert res_mpx["execution_mode"] == "x11_mpx"
        assert res_mpx["count"] == 5
        await coord_mpx.close_pool()

        # 3. Serialized fallback with warning when neither CDP, MPX, nor multi-touch
        mock_fb = MockMultiCursorBackend(simulate_parallel_drag=False, latency_ms=0.0)
        coord_fb = MultiCursorCoordinator(mock_fb)
        await coord_fb.init_pool(count=5)
        res_fb = await coord_fb.parallel_drag(drags)
        assert res_fb["execution_mode"] == "serialized_fallback"
        assert "warning" in res_fb
        assert res_fb["count"] == 5
        await coord_fb.close_pool()

    asyncio.run(run())
