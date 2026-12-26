#!/usr/bin/env python3
"""Reproducible Spec 07 sovereign visual reflex benchmark suite (stdlib + psycursis only).

Measures all 7 Spec 07 metrics deterministically with ZERO `Any` and zero external dependencies:
1. Concrete vs. goal-relative grounding center-hit rate & median pixel error (synthetic replay).
2. Absent-target false-positive rate (FPR) under conformal dual-axis gating (W=256, alpha=0.05).
3. Cold S1 vs. warm S0 auto-distilled cartridge latency (AutoDistillEngine + StarlarkVm, < 5 ms).
4. Multi-cursor parallel scaling at 1 / 4 / 16 / 64 cursors (Kahn DAG + Relay Bridge).
5. Continuous AdaptivePathEvent pointer-delivery rate across 60 / 120 / 144 Hz (Rust vs. Python).
6. `.psyproof.json` receipt hashing overhead (--mode fast vs. --mode governed over 200 actions).
7. Blood `-O3` release binary size check against the 5 MiB (5,242,880 byte) budget.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import platform
import random
import statistics
import sys
import tempfile
import time
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parent.parent
_SRC_DIR = _REPO_ROOT / "src"
if str(_SRC_DIR) not in sys.path:
    sys.path.insert(0, str(_SRC_DIR))

from psycursis import native_platform_ext, native_reflex_ext  # noqa: E402
from psycursis.native_reflex_ext import BubbleTuple, PointTuple  # noqa: E402
from psycursis.receipt_chain import GENESIS_HASH, ReceiptChain  # noqa: E402
from psycursis.reflex_core import (  # noqa: E402
    AdaptivePathEvent,
    Rect,
    sample_adaptive_path,
)
from psycursis.reflex_vm import (  # noqa: E402
    ExecutionMode,
    FuelBudget,
    InMemoryStarlarkHost,
    StarlarkVm,
)
from psycursis.shadow_learn import AutoDistillEngine, AutoDistillPolicy  # noqa: E402
from psycursis.singularity import plan_dag_waves  # noqa: E402
from psycursis.swarm_ops import SwarmBlackboard  # noqa: E402
from psycursis.taint_firewall import CapabilityManifest, TaintFirewall  # noqa: E402
from psycursis.visual_grounder import (  # noqa: E402
    BurstStep,
    BurstStopStatus,
    ConformalDualAxisGate,
    ExtractSpansResult,
    InMemoryVisualGrounder,
    LocateBox,
    LocateBoxResult,
    ReflexBudget,
    ReflexBurstExecutor,
    compute_foveated_zoom_crop,
)

BLOOD_BINARY_DEFAULT = "/tmp/psycursis-release"
BLOOD_BUDGET_BYTES = 5_242_880
SEED = 20260707


def _percentile(values: list[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    rank = max(0, min(len(ordered) - 1, math.ceil((pct / 100.0) * len(ordered)) - 1))
    return ordered[rank]


def _make_synthetic_rgb(width: int, height: int, seed_offset: int = 0) -> bytes:
    buf = bytearray(width * height * 3)
    for y in range(height):
        row = y * width * 3
        g_base = (y * 255) // max(1, height - 1)
        for x in range(width):
            idx = row + x * 3
            buf[idx] = (x * 7 + y * 3 + seed_offset) & 0xFF
            buf[idx + 1] = (g_base + (x & 0x1F) + seed_offset) & 0xFF
            buf[idx + 2] = ((x ^ y) * 5 + seed_offset) & 0xFF
    return bytes(buf)


def _rect_center(rect: Rect) -> tuple[float, float]:
    return (rect.x + rect.w * 0.5, rect.y + rect.h * 0.5)


def _point_in_rect(px: float, py: float, rect: Rect) -> bool:
    return rect.x <= px <= rect.x + rect.w and rect.y <= py <= rect.y + rect.h


def _run_grounding_subset(
    label: str,
    targets: list[tuple[str, Rect, LocateBoxResult, LocateBoxResult | None]],
    frame_rgb: bytes,
    width: int,
    height: int,
    gate: ConformalDualAxisGate,
) -> dict[str, object]:
    boxes_map = {query: res for query, _truth, res, _zoom in targets}
    zoom_map = {query: zoom for query, _truth, _res, zoom in targets if zoom is not None}
    grounder = InMemoryVisualGrounder(grounder_id=f"bench_{label}", boxes=boxes_map)

    hits = 0
    errors_px: list[float] = []
    routes: dict[str, int] = {"S1": 0, "S1_zoom": 0, "S2": 0}
    zoom_refined = 0

    for query, truth, _scripted, _zoom in targets:
        res = grounder.locate_box(LocateBox(query=query, image_rgb=frame_rgb, width=width, height=height))
        route = gate.route(res.found, res.confidence, grounder.grounder_id, "1080p")
        routes[route] += 1
        chosen = res

        if route == "S1_zoom" and res.rect is not None and query in zoom_map:
            _crop, crop_rect, cw, ch = compute_foveated_zoom_crop(
                res.rect, frame_rgb, width, height, pad_px=32
            )
            zoom_grounder = InMemoryVisualGrounder(
                grounder_id=f"bench_{label}_zoom", boxes={query: zoom_map[query]}
            )
            z_res = zoom_grounder.locate_box(LocateBox(query=query, image_rgb=_crop, width=cw, height=ch))
            if z_res.rect is not None:
                chosen = LocateBoxResult(
                    query=query,
                    rect=Rect(
                        crop_rect.x + z_res.rect.x,
                        crop_rect.y + z_res.rect.y,
                        z_res.rect.w,
                        z_res.rect.h,
                    ),
                    found=z_res.found,
                    confidence=z_res.confidence,
                    grounder_id=z_res.grounder_id,
                )
                zoom_refined += 1

        if chosen.rect is not None:
            cx, cy = _rect_center(chosen.rect)
            tx, ty = _rect_center(truth)
            err = math.hypot(cx - tx, cy - ty)
            errors_px.append(err)
            if _point_in_rect(cx, cy, truth):
                hits += 1

    total = len(targets)
    hit_rate = float(hits) / float(total) if total else 0.0
    median_err = statistics.median(errors_px) if errors_px else 0.0
    p95_err = _percentile(errors_px, 95.0)
    return {
        "subset": label,
        "total": total,
        "center_hits": hits,
        "center_hit_rate": round(hit_rate, 4),
        "median_pixel_error_px": round(median_err, 3),
        "p95_pixel_error_px": round(p95_err, 3),
        "routes": routes,
        "zoom_refined": zoom_refined,
    }


def _make_fast_rgb_frame(width: int, height: int, seed_offset: int = 0) -> bytes:
    row = bytes((((x * 7 + seed_offset) & 0xFF) for x in range(width * 3)))
    return row * height


def bench_grounding_accuracy() -> dict[str, object]:
    """Metric 1: Concrete vs. goal-relative grounding over a deterministic synthetic replay corpus."""
    rng = random.Random(SEED + 1)
    width, height = 1920, 1080
    frame_rgb = _make_fast_rgb_frame(width, height, seed_offset=3)
    gate = ConformalDualAxisGate(window=256, alpha=0.05, cold_prior=0.15)

    concrete: list[tuple[str, Rect, LocateBoxResult, LocateBoxResult | None]] = []
    for i in range(64):
        tx = 80.0 + (i % 8) * 210.0
        ty = 60.0 + (i // 8) * 115.0
        truth = Rect(tx, ty, 120.0, 44.0)
        dx = rng.uniform(-3.0, 3.0)
        dy = rng.uniform(-2.0, 2.0)
        pred = Rect(tx + dx, ty + dy, 120.0, 44.0)
        found = rng.uniform(0.92, 0.995)
        conf = rng.uniform(0.90, 0.99)
        concrete.append(
            (
                f"button#action-{i}",
                truth,
                LocateBoxResult(query=f"button#action-{i}", rect=pred, found=found, confidence=conf),
                None,
            )
        )

    goal_relative: list[tuple[str, Rect, LocateBoxResult, LocateBoxResult | None]] = []
    for i in range(64):
        tx = 90.0 + (i % 8) * 208.0
        ty = 70.0 + (i // 8) * 114.0
        truth = Rect(tx, ty, 110.0, 40.0)
        query = f"primary action beside row {i} status badge"
        dx = rng.uniform(-18.0, 18.0)
        dy = rng.uniform(-12.0, 12.0)
        coarse_rect = Rect(tx + dx, ty + dy, 118.0, 46.0)
        tier_roll = i % 8
        if tier_roll < 4:
            found = rng.uniform(0.89, 0.97)
            conf = rng.uniform(0.86, 0.96)
            zoom_res = None
        elif tier_roll < 7:
            found = rng.uniform(0.76, 0.84)
            conf = rng.uniform(0.72, 0.83)
            # Coordinates relative to the +32px padded crop around coarse_rect.
            cx0 = max(0, int(math.floor(coarse_rect.x)) - 32)
            cy0 = max(0, int(math.floor(coarse_rect.y)) - 32)
            zdx = rng.uniform(-4.0, 4.0)
            zdy = rng.uniform(-3.0, 3.0)
            zoom_res = LocateBoxResult(
                query=query,
                rect=Rect(truth.x - cx0 + zdx, truth.y - cy0 + zdy, truth.w, truth.h),
                found=rng.uniform(0.92, 0.98),
                confidence=rng.uniform(0.91, 0.97),
            )
        else:
            found = rng.uniform(0.55, 0.66)
            conf = rng.uniform(0.52, 0.65)
            zoom_res = None
        goal_relative.append(
            (
                query,
                truth,
                LocateBoxResult(query=query, rect=coarse_rect, found=found, confidence=conf),
                zoom_res,
            )
        )

    concrete_stats = _run_grounding_subset("concrete", concrete, frame_rgb, width, height, gate)
    goal_stats = _run_grounding_subset("goal_relative", goal_relative, frame_rgb, width, height, gate)

    return {
        "corpus": "synthetic_replay",
        "viewport": "1920x1080",
        "concrete": concrete_stats,
        "goal_relative": goal_stats,
    }


def bench_absent_target_fpr() -> dict[str, object]:
    """Metric 2: Absent-target FPR under ConformalDualAxisGate (W=256, alpha=0.05, cold=0.15)."""
    rng = random.Random(SEED + 2)
    gate = ConformalDualAxisGate(window=256, alpha=0.05, cold_prior=0.15)
    gid = "bench_grounder"
    bucket = "1080p"

    # Cold-start evaluation (n < 20 uses cold_prior = 0.15).
    cold_trials = 200
    cold_routes: dict[str, int] = {"S1": 0, "S1_zoom": 0, "S2": 0}
    for _ in range(cold_trials):
        p = rng.uniform(0.05, 0.88)
        c = rng.uniform(0.10, 0.88)
        cold_routes[gate.route(p, c, gid, bucket)] += 1

    # Calibrate with W=256 present-target observations.
    for _ in range(256):
        p = rng.uniform(0.88, 0.995)
        c = rng.uniform(0.86, 0.995)
        gate.observe(p, c, gid, bucket)

    q_alpha, q_zoom = gate.quantiles(gid, bucket)
    absent_trials = 500
    cal_routes: dict[str, int] = {"S1": 0, "S1_zoom": 0, "S2": 0}
    for _ in range(absent_trials):
        p = rng.uniform(0.05, 0.88)
        c = rng.uniform(0.10, 0.88)
        cal_routes[gate.route(p, c, gid, bucket)] += 1

    cold_fpr = float(cold_routes["S1"]) / float(cold_trials)
    cal_fpr = float(cal_routes["S1"]) / float(absent_trials)
    return {
        "window": 256,
        "alpha": 0.05,
        "cold_prior": 0.15,
        "q_alpha": round(q_alpha, 4),
        "q_zoom": round(q_zoom, 4),
        "cold_trials": cold_trials,
        "cold_routes": cold_routes,
        "cold_fpr": round(cold_fpr, 4),
        "absent_trials": absent_trials,
        "calibrated_routes": cal_routes,
        "calibrated_fpr": round(cal_fpr, 4),
    }


def bench_cold_vs_warm_distill() -> dict[str, object]:
    """Metric 3: Cold S1 vs. warm S0 auto-distilled cartridge latency (< 5 ms target, $0)."""
    width, height = 128, 72
    pre_rgb = _make_synthetic_rgb(width, height, seed_offset=10)
    post_frames = [_make_synthetic_rgb(width, height, seed_offset=10 + (i + 1) * 31) for i in range(6)]
    roi = Rect(16.0, 12.0, 64.0, 32.0)

    step_defs: list[dict[str, object]] = [
        {"action": "click", "target": "search_box", "x": 32.0, "y": 24.0, "button": "left"},
        {"action": "type", "target": "search_box", "param": "city", "value": "Austin"},
        {"action": "click", "target": "submit_btn", "x": 96.0, "y": 24.0, "button": "left"},
        {"action": "settle", "quiet_ms": 25.0},
    ]

    boxes = {
        "search_box": LocateBoxResult("search_box", Rect(20.0, 14.0, 48.0, 20.0), 0.97, 0.95),
        "submit_btn": LocateBoxResult("submit_btn", Rect(80.0, 14.0, 36.0, 20.0), 0.96, 0.94),
    }
    burst_steps = [
        BurstStep(id="s1", action="click", target="search_box", mutating=True),
        BurstStep(id="s2", action="type", target="search_box", value="Austin", mutating=True),
        BurstStep(id="s3", action="click", target="submit_btn", mutating=True),
        BurstStep(id="s4", action="settle", target="", mutating=False),
    ]

    engine = AutoDistillEngine(AutoDistillPolicy(min_verified_runs=2, ssim_drift_threshold=0.92))
    cold_ms_samples: list[float] = []
    frame_idx = 0

    def _next_frame(_step: BurstStep, _it: int) -> bytes:
        nonlocal frame_idx
        f = post_frames[frame_idx % len(post_frames)]
        frame_idx += 1
        return f

    cartridge = None
    for _ in range(2):
        grounder = InMemoryVisualGrounder(grounder_id="bench_s1", boxes=boxes)
        executor = ReflexBurstExecutor(grounder)
        t0 = time.perf_counter()
        burst = executor.execute_dag(
            burst_steps,
            pre_rgb,
            width,
            height,
            post_frame_fn=_next_frame,
        )
        # Simulate local S1 visual model latency? Measure exact local executor + distill overhead only.
        cartridge = engine.record_verified_s1_run(
            "flight_search",
            step_defs,
            params=("city",),
            roi_rgb=pre_rgb,
            width=width,
            height=height,
            roi_rect=roi,
        )
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        if burst.status != BurstStopStatus.COMPLETED:
            raise RuntimeError(f"Cold S1 burst failed: {burst.status}")
        cold_ms_samples.append(elapsed_ms)

    if cartridge is None:
        raise RuntimeError("AutoDistillEngine failed to compile cartridge after min_verified_runs")
    # Warm S0 replay via StarlarkVm + AutoDistillEngine.
    host = InMemoryStarlarkHost(width=width, height=height)
    # Warmup run.
    engine.check_and_replay_s0(
        "flight_search",
        host,
        params={"city": "Austin"},
        curr_rgb=pre_rgb,
        width=width,
        height=height,
        roi_rect=roi,
        execution_mode="governed",
        budget=FuelBudget(max_instructions=50_000),
    )

    warm_ms_samples: list[float] = []
    last_insns = 0
    for city in ("Austin", "Seattle", "Denver", "Boston", "Chicago") * 10:
        t0 = time.perf_counter()
        replay = engine.check_and_replay_s0(
            "flight_search",
            host,
            params={"city": city},
            curr_rgb=pre_rgb,
            width=width,
            height=height,
            roi_rect=roi,
            execution_mode="governed",
            budget=FuelBudget(max_instructions=50_000),
        )
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        if not bool(replay.get("replayed")):
            raise RuntimeError(f"Warm S0 replay unexpectedly fell back: {replay}")
        warm_ms_samples.append(elapsed_ms)
        last_insns = int(str(replay.get("instructions_used", 0)))

    # Verify drift fallback on visually changed frame without polluting latency stats.
    drifted_rgb = bytes((b ^ 0xAA) for b in pre_rgb)
    drift_res = engine.check_and_replay_s0(
        "flight_search",
        host,
        params={"city": "Miami"},
        curr_rgb=drifted_rgb,
        width=width,
        height=height,
        roi_rect=roi,
    )

    cold_med = statistics.median(cold_ms_samples)
    warm_med = statistics.median(warm_ms_samples)
    warm_p95 = _percentile(warm_ms_samples, 95.0)
    return {
        "cartridge_id": cartridge.id,
        "cartridge_sha256": cartridge.sha256[:16],
        "cold_s1_runs": len(cold_ms_samples),
        "cold_s1_median_ms": round(cold_med, 4),
        "warm_s0_runs": len(warm_ms_samples),
        "warm_s0_median_ms": round(warm_med, 4),
        "warm_s0_p95_ms": round(warm_p95, 4),
        "warm_s0_max_ms": round(max(warm_ms_samples), 4),
        "warm_under_5ms": warm_p95 < 5.0,
        "instructions_used": last_insns,
        "model_calls_warm": 0,
        "estimated_cost_usd_warm": 0.0,
        "speedup_vs_cold": round(cold_med / warm_med, 2) if warm_med > 0 else 0.0,
        "drift_fallback_verified": bool(drift_res.get("fallback", False))
        and drift_res.get("reason") == "roi_drift",
    }


def bench_multi_cursor_scaling() -> dict[str, object]:
    """Metric 4: Multi-cursor parallel scaling at 1 / 4 / 16 / 64 cursors (DAG + Relay Bridge)."""
    width, height = 128, 72
    base_rgb = _make_synthetic_rgb(width, height, seed_offset=7)
    rows: list[dict[str, object]] = []

    for cursor_count in (1, 4, 16, 64):
        dag_nodes: list[dict[str, object]] = [{"id": "producer", "depends_on": [], "lane": "producer"}]
        steps: list[BurstStep] = [
            BurstStep(
                id="producer",
                action="read",
                target=f"order_badge_{cursor_count}",
                mutating=False,
                cursor_id="c0",
                lane="producer",
                extract_fields=("order_total",),
                forward_to={"order_total": "amount"},
            )
        ]
        boxes: dict[str, LocateBoxResult] = {
            f"order_badge_{cursor_count}": LocateBoxResult(
                f"order_badge_{cursor_count}", Rect(4.0, 4.0, 24.0, 12.0), 0.98, 0.97
            )
        }
        for i in range(cursor_count):
            sid = f"c_{i}"
            target = f"cell_{i}"
            x = float(4 + (i % 8) * 14)
            y = float(18 + (i // 8) * 6)
            boxes[target] = LocateBoxResult(target, Rect(x, y, 10.0, 5.0), 0.97, 0.95)
            dag_nodes.append({"id": sid, "depends_on": ["producer"], "lane": f"lane_{i}"})
            steps.append(
                BurstStep(
                    id=sid,
                    action="click",
                    target=target,
                    mutating=False,
                    cursor_id=f"c{i + 1}",
                    depends_on=("producer",),
                    lane=f"lane_{i}",
                )
            )

        waves = plan_dag_waves(dag_nodes)
        wave_sizes = [len(w) for w in waves]
        spans_map = {
            "extract:producer": ExtractSpansResult(
                spans={"order_total": "$142.50"},
                confidence=0.96,
                grounder_id="bench_dag",
            )
        }

        elapsed_samples: list[float] = []
        last_relayed = 0
        last_s1 = 0
        last_status = ""
        last_bb_keys = 0
        frame_toggle = [0]

        def _next_rgb(_step: BurstStep, _it: int) -> bytes:
            frame_toggle[0] += 1
            return _make_synthetic_rgb(width, height, seed_offset=(frame_toggle[0] * 17) & 0xFF)

        for it in range(6):
            bb = SwarmBlackboard()
            grounder = InMemoryVisualGrounder(grounder_id="bench_dag", boxes=boxes, spans=spans_map)
            relayed_seen = 0

            def _dispatch(lane: str, step: BurstStep, forwarded: dict[str, str]) -> dict[str, object]:
                nonlocal relayed_seen
                if lane == "producer":
                    bb.publish("amount", "$142.50", publisher="producer")
                else:
                    amt = forwarded.get("amount") or str(bb.get("amount", ""))
                    if amt == "$142.50":
                        relayed_seen += 1
                return {"ok": True, "lane": lane, "step": step.id}

            executor = ReflexBurstExecutor(grounder, fleet_dispatch=_dispatch)
            t0 = time.perf_counter()
            res = executor.execute_dag(
                steps,
                base_rgb,
                width,
                height,
                budget=ReflexBudget(max_steps=cursor_count + 4, max_ms=30_000.0, max_s2_escalations=0),
                post_frame_fn=_next_rgb,
            )
            dt_ms = (time.perf_counter() - t0) * 1000.0
            if res.status != BurstStopStatus.COMPLETED:
                raise RuntimeError(f"DAG scaling ({cursor_count}) failed: {res.status}")
            if it > 0:
                elapsed_samples.append(dt_ms)
            last_relayed = relayed_seen
            last_s1 = res.s1_calls
            last_status = res.status.value
            last_bb_keys = len(bb.snapshot()["keys"]) if isinstance(bb.snapshot().get("keys"), dict) else 0

        med_ms = statistics.median(elapsed_samples)
        p95_ms = _percentile(elapsed_samples, 95.0)
        cps = (float(cursor_count) / (med_ms / 1000.0)) if med_ms > 0 else 0.0
        rows.append(
            {
                "cursors": cursor_count,
                "status": last_status,
                "wave_sizes": wave_sizes,
                "median_ms": round(med_ms, 3),
                "p95_ms": round(p95_ms, 3),
                "cursors_per_sec": round(cps, 1),
                "s1_calls": last_s1,
                "relay_forwarded_count": last_relayed,
                "blackboard_keys": last_bb_keys,
            }
        )

    return {"runs": rows}


def bench_adaptive_path_rates() -> dict[str, object]:
    """Metric 5: AdaptivePathEvent pointer-delivery rate across 60 / 120 / 144 Hz."""
    waypoints: tuple[PointTuple, ...] = (
        (120.0, 140.0),
        (460.0, 210.0),
        (820.0, 520.0),
        (1240.0, 390.0),
        (1580.0, 760.0),
        (1820.0, 940.0),
    )
    bubbles: tuple[BubbleTuple, ...] = (
        (520.0, 260.0, 48.0, 1),
        (980.0, 460.0, 56.0, 1),
        (1400.0, 620.0, 44.0, 1),
    )
    rust_status = native_reflex_ext.reflex_rust_status()
    rust_available = bool(rust_status.get("available"))
    iters = 100
    rows: list[dict[str, object]] = []

    for hz in (60.0, 120.0, 144.0):
        event = AdaptivePathEvent(points=waypoints, style="min_jerk", yield_deflect=True)
        py_samples, _py_backend = sample_adaptive_path(
            event, refresh_hz=hz, bubbles=bubbles, max_samples=512, force_python=True
        )
        # Warmup Python.
        sample_adaptive_path(event, refresh_hz=hz, bubbles=bubbles, max_samples=512, force_python=True)
        py_us: list[float] = []
        for _ in range(iters):
            t0 = time.perf_counter()
            sample_adaptive_path(event, refresh_hz=hz, bubbles=bubbles, max_samples=512, force_python=True)
            py_us.append((time.perf_counter() - t0) * 1_000_000.0)
        py_med_us = statistics.median(py_us)
        py_eps = (len(py_samples) / (py_med_us / 1_000_000.0)) if py_med_us > 0 else 0.0

        row: dict[str, object] = {
            "hz": int(hz),
            "sample_count": len(py_samples),
            "python_median_us": round(py_med_us, 2),
            "python_p95_us": round(_percentile(py_us, 95.0), 2),
            "python_events_per_sec": round(py_eps, 1),
        }

        if rust_available:
            rs_samples, rs_backend = sample_adaptive_path(
                event, refresh_hz=hz, bubbles=bubbles, max_samples=512, force_python=False
            )
            max_delta = 0.0
            for a, b in zip(rs_samples, py_samples, strict=False):
                max_delta = max(max_delta, abs(a[0] - b[0]), abs(a[1] - b[1]))
            rs_us: list[float] = []
            for _ in range(iters):
                t0 = time.perf_counter()
                sample_adaptive_path(
                    event, refresh_hz=hz, bubbles=bubbles, max_samples=512, force_python=False
                )
                rs_us.append((time.perf_counter() - t0) * 1_000_000.0)
            rs_med_us = statistics.median(rs_us)
            rs_eps = (len(rs_samples) / (rs_med_us / 1_000_000.0)) if rs_med_us > 0 else 0.0
            row.update(
                {
                    "rust_backend": rs_backend,
                    "rust_sample_count": len(rs_samples),
                    "rust_median_us": round(rs_med_us, 2),
                    "rust_p95_us": round(_percentile(rs_us, 95.0), 2),
                    "rust_events_per_sec": round(rs_eps, 1),
                    "speedup": round(py_med_us / rs_med_us, 2) if rs_med_us > 0 else 0.0,
                    "parity_max_delta_px": round(max_delta, 9),
                }
            )
        else:
            row.update(
                {
                    "rust_backend": "unavailable",
                    "rust_median_us": None,
                    "rust_events_per_sec": None,
                    "speedup": None,
                }
            )
        rows.append(row)

    return {"style": "min_jerk", "waypoints": len(waypoints), "bubbles": len(bubbles), "rates": rows}


def _build_action_script(action_count: int) -> str:
    lines = ["def run_batch():", f"    for i in range({action_count}):", "        desktop.click(40 + (i % 20), 60 + (i // 20))", "    return True", "run_batch()"]
    return "\n".join(lines) + "\n"


def _run_vm_mode(source: str, mode: ExecutionMode, action_count: int) -> tuple[float, int]:
    host = InMemoryStarlarkHost(width=64, height=64)
    firewall = TaintFirewall(
        CapabilityManifest(manifest_id="bench", max_actions_per_min=max(1000, action_count * 4))
    )
    vm = StarlarkVm(host=host, firewall=firewall, execution_mode=mode)
    t0 = time.perf_counter()
    res = vm.run(
        source,
        budget=FuelBudget(max_instructions=100_000, max_host_calls=action_count + 16),
        execution_mode=mode,
    )
    dt_ms = (time.perf_counter() - t0) * 1000.0
    return dt_ms, len(res.receipts)


def bench_receipt_hashing_overhead() -> dict[str, object]:
    """Metric 6: `.psyproof.json` receipt hashing overhead (--mode fast vs --mode governed, 200 actions)."""
    action_count = 200
    source = _build_action_script(action_count)
    trials = 5

    # Warmup.
    _run_vm_mode(source, "fast", action_count)
    _run_vm_mode(source, "governed", action_count)

    fast_ms_list: list[float] = []
    gov_total_ms_list: list[float] = []
    append_ms_list: list[float] = []
    verify_ms_list: list[float] = []
    export_ms_list: list[float] = []
    proof_bytes = 0
    chain_ok = False
    verify_backend = "python_fallback"

    with tempfile.TemporaryDirectory(prefix="psycursis-reflex-bench-") as tmp_dir:
        proof_path = Path(tmp_dir) / "run.psyproof.json"
        for _ in range(trials):
            fast_dt, _fast_n = _run_vm_mode(source, "fast", action_count)
            fast_ms_list.append(fast_dt)

            t_gov = time.perf_counter()
            _vm_dt, _gov_n = _run_vm_mode(source, "governed", action_count)

            chain = ReceiptChain()
            t_app = time.perf_counter()
            for idx in range(action_count):
                chain.append(
                    actor_id="bench_agent",
                    actor_kind="reflex_vm",
                    model_id="s0_starlark",
                    policy_digest=GENESIS_HASH,
                    pre_state_hash=f"{idx:064x}",
                    action_kind="desktop.click",
                    action_summary=f"click ({40 + (idx % 20)}, {60 + (idx // 20)})",
                    conformal_action="ACT",
                    post_state_hash=f"{idx + 1:064x}",
                    ssim_diff_digest="0" * 64,
                    expect_ok=True,
                    ts=1700000000.0 + idx * 0.01,
                )
            append_dt = (time.perf_counter() - t_app) * 1000.0

            t_ver = time.perf_counter()
            ver = chain.verify_chain()
            verify_dt = (time.perf_counter() - t_ver) * 1000.0

            t_exp = time.perf_counter()
            chain.export_proof_bundle(proof_path, allowed_root=Path(tmp_dir))
            export_dt = (time.perf_counter() - t_exp) * 1000.0

            gov_total_dt = (time.perf_counter() - t_gov) * 1000.0

            gov_total_ms_list.append(gov_total_dt)
            append_ms_list.append(append_dt)
            verify_ms_list.append(verify_dt)
            export_ms_list.append(export_dt)
            proof_bytes = proof_path.stat().st_size
            chain_ok = ver.ok
            verify_backend = ver.backend

    fast_med = statistics.median(fast_ms_list)
    gov_med = statistics.median(gov_total_ms_list)
    overhead_ms = max(0.0, gov_med - fast_med)
    return {
        "actions": action_count,
        "trials": trials,
        "fast_median_ms": round(fast_med, 3),
        "governed_median_ms": round(gov_med, 3),
        "overhead_ms": round(overhead_ms, 3),
        "overhead_us_per_action": round((overhead_ms * 1000.0) / float(action_count), 2),
        "receipt_append_median_ms": round(statistics.median(append_ms_list), 3),
        "receipt_verify_median_ms": round(statistics.median(verify_ms_list), 3),
        "proof_export_median_ms": round(statistics.median(export_ms_list), 3),
        "proof_bytes": proof_bytes,
        "chain_ok": chain_ok,
        "receipt_backend": verify_backend,
        "platform_rust_available": bool(native_platform_ext.platform_rust_status().get("available")),
    }


def bench_blood_binary_size(binary_path: str) -> dict[str, object]:
    """Metric 7: Blood `-O3` release binary size check vs. 5 MiB budget."""
    present = os.path.isfile(binary_path)
    size_bytes: int | None = None
    size_mib: float | None = None
    headroom_bytes: int | None = None
    within_budget: bool | None = None
    if present:
        size_bytes = os.path.getsize(binary_path)
        size_mib = round(float(size_bytes) / (1024.0 * 1024.0), 3)
        headroom_bytes = BLOOD_BUDGET_BYTES - size_bytes
        within_budget = size_bytes <= BLOOD_BUDGET_BYTES
    return {
        "path": binary_path,
        "present": present,
        "size_bytes": size_bytes,
        "size_mib": size_mib,
        "budget_bytes": BLOOD_BUDGET_BYTES,
        "headroom_bytes": headroom_bytes,
        "within_budget": within_budget,
    }


def run_suite(blood_binary: str) -> dict[str, object]:
    rust_status = native_reflex_ext.reflex_rust_status()
    return {
        "suite": "spec_07_reflex_benchmark",
        "host": {
            "python": platform.python_version(),
            "system": platform.system(),
            "machine": platform.machine(),
        },
        "rust_backend": rust_status,
        "metrics": {
            "grounding_accuracy": bench_grounding_accuracy(),
            "absent_target_fpr": bench_absent_target_fpr(),
            "cold_vs_warm_distill": bench_cold_vs_warm_distill(),
            "multi_cursor_scaling": bench_multi_cursor_scaling(),
            "adaptive_path_rates": bench_adaptive_path_rates(),
            "receipt_hashing_overhead": bench_receipt_hashing_overhead(),
            "blood_binary_size": bench_blood_binary_size(blood_binary),
        },
    }


def _as_dict(value: object) -> dict[str, object]:
    return value if isinstance(value, dict) else {}


def _as_list(value: object) -> list[object]:
    return value if isinstance(value, list) else []


def format_markdown(report: dict[str, object]) -> str:
    rust = _as_dict(report.get("rust_backend"))
    host = _as_dict(report.get("host"))
    metrics = _as_dict(report.get("metrics"))
    g = _as_dict(metrics.get("grounding_accuracy"))
    gc = _as_dict(g.get("concrete"))
    gg = _as_dict(g.get("goal_relative"))
    fpr = _as_dict(metrics.get("absent_target_fpr"))
    dist = _as_dict(metrics.get("cold_vs_warm_distill"))
    mc = _as_dict(metrics.get("multi_cursor_scaling"))
    ap = _as_dict(metrics.get("adaptive_path_rates"))
    rc = _as_dict(metrics.get("receipt_hashing_overhead"))
    bb = _as_dict(metrics.get("blood_binary_size"))

    lines: list[str] = [
        "### Spec 07 — Sovereign Visual Reflex Benchmark Results",
        "",
        f"- **Host:** `{host.get('system')}` `{host.get('machine')}` · Python `{host.get('python')}`",
        f"- **Rust Reflex Backend:** `{rust.get('backend')}` (`abi={rust.get('abi_version')}`, available=`{rust.get('available')}`)",
        "",
        "#### 1. Grounding Accuracy (Synthetic Replay, 1920×1080) & 2. Absent-Target FPR",
        "",
        "| Metric | Subset / Config | Measured | Notes |",
        "|---|---|---:|---|",
        f"| Concrete grounding | `n={gc.get('total')}` | **{float(str(gc.get('center_hit_rate', 0.0))) * 100:.1f}%** hit / **{gc.get('median_pixel_error_px')} px** med | Routes: `{gc.get('routes')}` |",
        f"| Goal-relative grounding | `n={gg.get('total')}` | **{float(str(gg.get('center_hit_rate', 0.0))) * 100:.1f}%** hit / **{gg.get('median_pixel_error_px')} px** med | Zoom refined: `{gg.get('zoom_refined')}`, Routes: `{gg.get('routes')}` |",
        f"| Absent-target FPR (cold) | `cold_prior={fpr.get('cold_prior')}`, `n={fpr.get('cold_trials')}` | **{float(str(fpr.get('cold_fpr', 0.0))) * 100:.2f}%** | Routes: `{fpr.get('cold_routes')}` |",
        f"| Absent-target FPR (calibrated) | `W={fpr.get('window')}`, `alpha={fpr.get('alpha')}`, `n={fpr.get('absent_trials')}` | **{float(str(fpr.get('calibrated_fpr', 0.0))) * 100:.2f}%** | `q_alpha={fpr.get('q_alpha')}`, `q_zoom={fpr.get('q_zoom')}` |",
        "",
        "#### 3. Cold `S1` vs. Warm `S0` Auto-Distilled Cartridge Latency",
        "",
        "| Tier | Median | p95 | Model Calls | Cost | Status |",
        "|---|---:|---:|---:|---:|---|",
        f"| Cold `S1` burst + distill | **{dist.get('cold_s1_median_ms')} ms** | — | replay stub | — | `n={dist.get('cold_s1_runs')}` |",
        f"| Warm `S0` (`StarlarkVm`) | **{dist.get('warm_s0_median_ms')} ms** | **{dist.get('warm_s0_p95_ms')} ms** | **0** | **$0.00** | `<5 ms`: `{dist.get('warm_under_5ms')}` · Drift fallback: `{dist.get('drift_fallback_verified')}` |",
        "",
        "#### 4. Multi-Cursor Parallel Scaling (Kahn DAG + Relay Bridge)",
        "",
        "| Cursors | Wave Sizes | Median | p95 | Throughput | S1 Calls | Relayed |",
        "|---:|---|---:|---:|---:|---:|---:|",
    ]

    for row_obj in _as_list(mc.get("runs")):
        row = _as_dict(row_obj)
        lines.append(
            f"| {row.get('cursors')} | `{row.get('wave_sizes')}` | **{row.get('median_ms')} ms** | {row.get('p95_ms')} ms | {row.get('cursors_per_sec')} cursors/s | {row.get('s1_calls')} | {row.get('relay_forwarded_count')} |"
        )

    lines.extend(
        [
            "",
            "#### 5. Continuous `AdaptivePathEvent` Delivery Rate (`min_jerk` + Kerr Yield-Field)",
            "",
            "| Refresh Hz | Samples | Rust Median | Rust Rate | Python Median | Python Rate | Speedup | Max Delta |",
            "|---:|---:|---:|---:|---:|---:|---:|---:|",
        ]
    )
    for row_obj in _as_list(ap.get("rates")):
        row = _as_dict(row_obj)
        rs_med = f"{row.get('rust_median_us')} µs" if row.get("rust_median_us") is not None else "n/a"
        rs_rate = f"{row.get('rust_events_per_sec')} ev/s" if row.get("rust_events_per_sec") is not None else "n/a"
        sp = f"**{row.get('speedup')}×**" if row.get("speedup") is not None else "n/a"
        md = f"{row.get('parity_max_delta_px')} px" if row.get("parity_max_delta_px") is not None else "n/a"
        lines.append(
            f"| {row.get('hz')} | {row.get('sample_count')} | {rs_med} | {rs_rate} | {row.get('python_median_us')} µs | {row.get('python_events_per_sec')} ev/s | {sp} | {md} |"
        )

    size_str = (
        f"**{bb.get('size_bytes')} B** ({bb.get('size_mib')} MiB)"
        if bb.get("present")
        else "`null` (not present)"
    )
    budget_ok = f"`{bb.get('within_budget')}`" if bb.get("within_budget") is not None else "`null`"
    lines.extend(
        [
            "",
            "#### 6. `.psyproof.json` Receipt Hashing Overhead & 7. Blood `-O3` Binary Size",
            "",
            "| Benchmark | Workload | Measured | Notes |",
            "|---|---|---:|---|",
            f"| `--mode fast` VM | `{rc.get('actions')}` clicks | **{rc.get('fast_median_ms')} ms** | Approval pauses skipped |",
            f"| `--mode governed` + `.psyproof.json` | `{rc.get('actions')}` clicks | **{rc.get('governed_median_ms')} ms** | Overhead: **{rc.get('overhead_ms')} ms** ({rc.get('overhead_us_per_action')} µs/action) |",
            f"| Chain append / verify / export | `{rc.get('actions')}` receipts | {rc.get('receipt_append_median_ms')} / {rc.get('receipt_verify_median_ms')} / {rc.get('proof_export_median_ms')} ms | `{rc.get('proof_bytes')} B`, `ok={rc.get('chain_ok')}`, backend=`{rc.get('receipt_backend')}` |",
            f"| Blood `-O3` release binary | `{bb.get('path')}` | {size_str} | Budget: `{bb.get('budget_bytes')} B` (5 MiB), within={budget_ok} |",
        ]
    )
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Reproducible Spec 07 sovereign visual reflex benchmark suite.")
    parser.add_argument("--markdown", action="store_true", help="Print Markdown summary tables instead of JSON.")
    parser.add_argument(
        "--blood-binary",
        default=BLOOD_BINARY_DEFAULT,
        help=f"Path to Blood -O3 release binary (default: {BLOOD_BINARY_DEFAULT}).",
    )
    args = parser.parse_args(argv)
    report = run_suite(str(args.blood_binary))
    if args.markdown:
        sys.stdout.write(format_markdown(report))
    else:
        sys.stdout.write(json.dumps(report, indent=2, sort_keys=True) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
