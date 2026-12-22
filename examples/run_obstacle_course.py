"""Run the 6-stage Psycursis course_benchmark and print JSON scorecard + tuning advice."""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from psycursis import MultiCursorCoordinator
from psycursis.backends.mock import MockMultiCursorBackend


async def _run(cdp_url: str | None, preset: str, dry_run: bool) -> dict:
    coord = MultiCursorCoordinator(MockMultiCursorBackend(latency_ms=0.0))
    try:
        return await coord.course_benchmark(
            cdp_url=None if dry_run else cdp_url,
            preset=preset,
        )
    finally:
        await coord.close_pool()


def main() -> int:
    parser = argparse.ArgumentParser(description="Run Psycursis 6-stage course benchmark.")
    parser.add_argument("--cdp-url", default=None, help="Optional live CDP endpoint URL.")
    parser.add_argument(
        "--preset",
        choices=["turbo", "balanced", "careful", "showcase"],
        default="balanced",
    )
    parser.add_argument("--dry-run", action="store_true", help="Run offline using mock backend.")
    args = parser.parse_args()

    scorecard = asyncio.run(_run(args.cdp_url, args.preset, args.dry_run))
    print(json.dumps(scorecard, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
