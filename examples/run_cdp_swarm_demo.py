"""Demo script driving 8 simultaneous cursors (AI-01..AI-08) across the 2x2 swarm playground."""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from psycursis import DragSpec, MultiCursorCoordinator, TargetWindow
from psycursis.backends.cdp import CdpMultiPointerBackend
from psycursis.backends.mock import MockMultiCursorBackend


async def run_demo(cdp_url: str | None, cdp_mode: str, dry_run: bool) -> dict:
    primary = MockMultiCursorBackend(latency_ms=0.0)
    cdp_backend = (
        CdpMultiPointerBackend(cdp_url, mode=cdp_mode) if (cdp_url and not dry_run) else None
    )
    coord = MultiCursorCoordinator(primary_backend=primary, cdp_backend=cdp_backend)

    panes = {
        "AI-01": "Book1",
        "AI-02": "Book1",
        "AI-03": "Book2",
        "AI-04": "Book2",
        "AI-05": "Graph1",
        "AI-06": "Graph1",
        "AI-07": "Graph2",
        "AI-08": "Graph2",
    }
    target = TargetWindow(cdp_url=cdp_url) if (cdp_url and not dry_run) else TargetWindow(pid=1, window_id=1)

    init_res = await coord.init_pool(
        count=8,
        target=target,
        cdp_url=None if dry_run else cdp_url,
        cdp_mode=cdp_mode,
        label_prefix="AI-",
        panes=panes,
    )

    # Phase 1: Fan out 8 cursors to their assigned panes with smooth interpolated glides.
    move_actions = [
        {"cursor_id": "AI-01", "action": "move", "x": 120, "y": 140, "steps": 6, "duration_ms": 0 if dry_run else 180},
        {"cursor_id": "AI-02", "action": "move", "x": 360, "y": 210, "steps": 6, "duration_ms": 0 if dry_run else 180},
        {"cursor_id": "AI-03", "action": "move", "x": 130, "y": 460, "steps": 6, "duration_ms": 0 if dry_run else 180},
        {"cursor_id": "AI-04", "action": "move", "x": 360, "y": 540, "steps": 6, "duration_ms": 0 if dry_run else 180},
        {"cursor_id": "AI-05", "action": "move", "x": 820, "y": 160, "steps": 6, "duration_ms": 0 if dry_run else 180},
        {"cursor_id": "AI-06", "action": "move", "x": 1020, "y": 160, "steps": 6, "duration_ms": 0 if dry_run else 180},
        {"cursor_id": "AI-07", "action": "move", "x": 1080, "y": 520, "steps": 6, "duration_ms": 0 if dry_run else 180},
        {"cursor_id": "AI-08", "action": "move", "x": 760, "y": 450, "steps": 6, "duration_ms": 0 if dry_run else 180},
    ]
    batch_res = await coord.batch(move_actions)

    # Phase 2: Simultaneous 8-cursor parallel drags across all 4 panes.
    steps = 3 if dry_run else 14
    duration = 0 if dry_run else 420
    drags = [
        DragSpec("AI-01", 120, 140, 320, 260, steps=steps, duration_ms=duration),
        DragSpec("AI-02", 360, 210, 560, 310, steps=steps, duration_ms=duration),
        DragSpec("AI-03", 130, 460, 310, 590, steps=steps, duration_ms=duration),
        DragSpec("AI-04", 360, 540, 550, 650, steps=steps, duration_ms=duration),
        DragSpec("AI-05", 820, 160, 740, 160, steps=steps, duration_ms=duration),
        DragSpec("AI-06", 1020, 160, 1120, 160, steps=steps, duration_ms=duration),
        DragSpec("AI-07", 1080, 520, 1080, 430, steps=steps, duration_ms=duration),
        DragSpec("AI-08", 760, 450, 860, 560, steps=steps, duration_ms=duration),
    ]
    drag_res = await coord.parallel_drag(drags)

    # Phase 3: Click toolbar / controls concurrently.
    click_res = await coord.batch(
        [
            {"cursor_id": "AI-01", "action": "click", "x": 200, "y": 24},
            {"cursor_id": "AI-05", "action": "click", "x": 360, "y": 24},
            {"cursor_id": "AI-08", "action": "click", "x": 740, "y": 415},
        ]
    )

    await coord.close_pool()
    return {
        "cursors": init_res["count"],
        "dry_run": dry_run,
        "moves_dispatched": batch_res["count"],
        "parallel_drag_mode": drag_res["execution_mode"],
        "parallel_drag_count": len(drags),
        "clicks_dispatched": click_res["count"],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Run the 8-cursor swarm demo.")
    parser.add_argument("--cdp-url", default="http://127.0.0.1:9222", help="CDP endpoint URL.")
    parser.add_argument("--cdp-mode", choices=["pointer", "touch"], default="pointer")
    parser.add_argument("--dry-run", action="store_true", help="Run offline with mock backend.")
    args = parser.parse_args()

    summary = asyncio.run(run_demo(args.cdp_url, args.cdp_mode, args.dry_run))
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
