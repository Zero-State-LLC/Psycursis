"""Tests for region/pane cursor leases and the concurrent qa_race_test harness."""

from __future__ import annotations

import asyncio

import pytest

from psycursis import MultiCursorCoordinator, RegionBounds, TargetWindow
from psycursis.backends.mock import MockMultiCursorBackend


def test_cursor_leases_prevent_pane_and_region_collisions() -> None:
    async def run() -> None:
        mock = MockMultiCursorBackend(latency_ms=0.0)
        coord = MultiCursorCoordinator(mock)
        win = TargetWindow(pid=100, window_id=1)
        await coord.init_pool(count=4, target=win, enforce_leases=True)

        # Agent A leases c1 on pane Book1 + left half region
        l1 = coord.lease_cursor(
            cursor_id="c1",
            owner="agent-a",
            pane="Book1",
            bounds=RegionBounds(0, 0, 500, 400),
        )
        assert l1["owner"] == "agent-a"
        assert coord.slots["c1"].owner == "agent-a"

        # Agent B cannot lease same cursor
        with pytest.raises(ValueError, match="already leased"):
            coord.lease_cursor(cursor_id="c1", owner="agent-b")

        # Agent B cannot lease same pane on same window
        with pytest.raises(ValueError, match="Pane"):
            coord.lease_cursor(cursor_id="c2", owner="agent-b", pane="Book1")

        # Agent B cannot lease overlapping bounds
        with pytest.raises(ValueError, match="overlap"):
            coord.lease_cursor(
                cursor_id="c2",
                owner="agent-b",
                pane="Graph1",
                bounds=RegionBounds(400, 100, 300, 300),
            )

        # Non-overlapping lease succeeds
        l2 = coord.lease_cursor(
            cursor_id="c2",
            owner="agent-b",
            pane="Graph1",
            bounds=RegionBounds(600, 0, 500, 400),
        )
        assert l2["cursor_id"] == "c2"

        # Owner mismatch blocked
        with pytest.raises(PermissionError, match="leased by"):
            await coord.click("c1", x=100, y=100, owner="agent-b")

        # Trespassing into Agent A's leased bounds with Agent B's cursor is blocked
        with pytest.raises(PermissionError, match="region leased by"):
            await coord.click("c2", x=100, y=100, owner="agent-b")

        # Both agents can click cleanly inside their own regions
        await coord.click("c1", x=100, y=100, owner="agent-a")
        await coord.click("c2", x=700, y=100, owner="agent-b")

        # Wrong owner cannot release
        with pytest.raises(PermissionError):
            coord.release_cursor(cursor_id="c1", owner="agent-b")

        rel = coord.release_cursor(owner="agent-a")
        assert rel["released"] == ["c1"]
        assert coord.slots["c1"].owner is None

        # After release, Agent B may move into that region
        await coord.click("c2", x=100, y=100, owner="agent-b")
        await coord.close_pool()

    asyncio.run(run())


def test_qa_race_test_scenarios() -> None:
    async def run() -> None:
        mock = MockMultiCursorBackend(latency_ms=5.0)
        coord = MultiCursorCoordinator(mock)
        win = TargetWindow(pid=222, window_id=5)
        await coord.init_pool(count=6, target=win)

        # 1. Simultaneous click race across 6 cursors on same element_token
        click_res = await coord.qa_race_test(
            scenario="simultaneous_click",
            targets=[{"element_token": "btn_submit"}],
            iterations=2,
            observe=True,
        )
        assert click_res["scenario"] == "simultaneous_click"
        assert click_res["cursors_used"] == 6
        assert click_res["iterations"] == 2
        assert click_res["error_count"] == 0
        assert click_res["observation"]["source"] == "cua_driver_since_diff"
        assert mock.max_concurrent_ax_ops >= 2

        # 2. Competing drags surfaces serialized_fallback anomaly honestly on mock
        drag_res = await coord.qa_race_test(
            scenario="competing_drags",
            targets=[
                {"from_x": 10 * i, "from_y": 20, "to_x": 10 * i + 50, "to_y": 80, "steps": 2}
                for i in range(4)
            ],
            iterations=1,
            observe=False,
        )
        assert drag_res["error_count"] == 0
        assert any("serialized_fallback" in a for a in drag_res["anomalies"])

        # 3. Form storm across 6 inputs
        storm_res = await coord.qa_race_test(
            scenario="form_storm",
            targets=[{"element_token": f"input_{i}", "value": f"v{i}"} for i in range(6)],
            iterations=1,
            observe=True,
        )
        assert storm_res["error_count"] == 0
        assert len(storm_res["results"][0]["results"]) == 6

        await coord.close_pool()

    asyncio.run(run())
