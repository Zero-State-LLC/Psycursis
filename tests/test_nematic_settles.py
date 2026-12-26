"""Nematic dispersion must settle: repeated steps may not push cursors away without limit."""

from __future__ import annotations

import asyncio
import math
from typing import Any
from unittest.mock import patch

import pytest

from psycursis.backends.mock import MockMultiCursorBackend
from psycursis.coordinator import MultiCursorCoordinator
from psycursis.models import RegionBounds
from psycursis.native_bridge import nematic_dispersion_step

Point = tuple[float, float]


def _axes(points: list[Point]) -> tuple[float, float]:
    """RMS spread along the short and the long axis."""
    n = len(points)
    mx, my = sum(p[0] for p in points) / n, sum(p[1] for p in points) / n
    xx = sum((p[0] - mx) ** 2 for p in points) / n
    yy = sum((p[1] - my) ** 2 for p in points) / n
    xy = sum((p[0] - mx) * (p[1] - my) for p in points) / n
    mid, half = (xx + yy) / 2.0, math.hypot(xx - yy, 2.0 * xy) / 2.0
    return math.sqrt(max(0.0, mid - half)), math.sqrt(mid + half)


def _row(n: int = 12) -> list[Point]:
    return [(100.0 + 100.0 * i, 360.0 + i % 3) for i in range(n)]


@pytest.mark.parametrize("force_python", [False, True])
def test_repeated_steps_widen_the_short_axis_and_stop(force_python: bool) -> None:
    points, headings = _row(), [0.0] * 12
    _, long_start = _axes(points)
    energy = math.inf
    for _ in range(200):
        res: dict[str, Any] = nematic_dispersion_step(points, headings, strength=2.2, dt=0.4, force_python=force_python)
        points, headings = res["positions"], res["headings"]
        assert res["energy"] <= energy * (1.0 + 1e-9)
        energy = res["energy"]
    short, long = _axes(points)
    assert long == pytest.approx(long_start, rel=1e-6)
    assert short == pytest.approx(long, rel=1e-3)
    assert sum(p[0] for p in points) / 12 == pytest.approx(650.0, abs=1e-6)


@pytest.mark.parametrize("force_python", [False, True])
def test_coincident_points_spread_to_min_spread_and_stop(force_python: bool) -> None:
    points: list[Point] = [(200.0, 200.0)] * 6
    headings = [0.0] * 6
    for _ in range(200):
        res: dict[str, Any] = nematic_dispersion_step(
            points, headings, strength=2.2, dt=0.4, min_spread=27.0, force_python=force_python
        )
        points, headings = res["positions"], res["headings"]
    short, long = _axes(points)
    assert short == pytest.approx(27.0, rel=1e-3)
    assert long == pytest.approx(27.0, rel=1e-3)


def test_repeated_applied_plans_keep_the_swarm_in_place() -> None:
    async def _run() -> None:
        coord = MultiCursorCoordinator(MockMultiCursorBackend(latency_ms=0.0))
        await coord.init_pool(count=12)
        try:
            for i, slot in enumerate(coord.slots.values()):
                ang = i * math.tau / 12
                await coord.move(slot.cursor_id, 640.0 + 150.0 * math.cos(ang), 360.0 + 150.0 * math.sin(ang))
            for _ in range(20):
                await coord.swarm_physics_plan(targets=[], mode="nematic", steps=8, apply=True)
            for slot in coord.slots.values():
                assert math.hypot(slot.x - 640.0, slot.y - 360.0) == pytest.approx(150.0, abs=0.5)
        finally:
            await coord.close_pool()

    asyncio.run(_run())


class _Page:
    """Minimal stand-in for a CDP page that is 1300 x 400 px."""

    async def send(self, method: str, params: dict[str, object]) -> dict[str, object]:
        assert method == "Runtime.evaluate"
        return {"result": {"value": [1300, 400]}}

    @staticmethod
    def _extract_eval_value(resp: Any) -> Any:
        return resp["result"]["value"]

    async def move_cursor(self, slot: Any, x: float, y: float) -> dict[str, object]:
        return {"ok": True}


def test_plan_stays_inside_the_page_and_the_lease() -> None:
    async def _run() -> None:
        coord = MultiCursorCoordinator(MockMultiCursorBackend(latency_ms=0.0))
        await coord.init_pool(count=12)
        try:
            for slot, (x, y) in zip(coord.slots.values(), _row(), strict=True):
                await coord.move(slot.cursor_id, x, y - 200.0)
            coord.lease_cursor("c1", owner="tester", bounds=RegionBounds(90.0, 150.0, 40.0, 30.0))
            with patch.object(coord, "_cdp_for_cursor", return_value=_Page()):
                for _ in range(6):
                    plan: Any = await coord.swarm_physics_plan(targets=[], mode="nematic", steps=8)
                    for state in plan["final_positions"]:
                        coord.slots[state["cursor_id"]].x = state["x"]
                        coord.slots[state["cursor_id"]].y = state["y"]
                    for point in (p for step in plan["trajectory"] for p in step):
                        assert 0.0 <= point["x"] < 1300.0
                        assert 0.0 <= point["y"] < 400.0
                    first = plan["final_positions"][0]
                    assert 90.0 <= first["x"] <= 130.0
                    assert 150.0 <= first["y"] <= 180.0
            assert len({round(s.y) for s in coord.slots.values()}) > 3  # the row did open up
        finally:
            await coord.close_pool()

    asyncio.run(_run())
