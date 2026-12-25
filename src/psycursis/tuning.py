"""Named tuning presets and benchmark-driven tuning recommendations."""

from __future__ import annotations

from .models import SwarmTuning

TUNING_PRESETS: dict[str, SwarmTuning] = {
    "turbo": SwarmTuning(
        preset="turbo",
        confidence_threshold=0.55,
        stuck_threshold=2,
        drag_steps=6,
        drag_duration_ms=80,
        move_steps=1,
        move_duration_ms=0,
        snapshot_ttl_ms=150,
        max_actions_per_cursor=10,
        max_elements_per_snapshot=100,
        wait_poll_ms=60,
    ),
    "balanced": SwarmTuning(
        preset="balanced",
        confidence_threshold=0.65,
        stuck_threshold=3,
        drag_steps=12,
        drag_duration_ms=250,
        move_steps=1,
        move_duration_ms=0,
        snapshot_ttl_ms=100,
        max_actions_per_cursor=12,
        max_elements_per_snapshot=120,
        wait_poll_ms=120,
    ),
    "careful": SwarmTuning(
        preset="careful",
        confidence_threshold=0.80,
        stuck_threshold=2,
        drag_steps=16,
        drag_duration_ms=350,
        move_steps=4,
        move_duration_ms=120,
        snapshot_ttl_ms=50,
        max_actions_per_cursor=12,
        max_elements_per_snapshot=140,
        wait_poll_ms=150,
    ),
    "showcase": SwarmTuning(
        preset="showcase",
        confidence_threshold=0.65,
        stuck_threshold=3,
        drag_steps=20,
        drag_duration_ms=480,
        move_steps=8,
        move_duration_ms=220,
        snapshot_ttl_ms=100,
        max_actions_per_cursor=12,
        max_elements_per_snapshot=120,
        wait_poll_ms=120,
    ),
}


def resolve_tuning(
    current: SwarmTuning,
    preset: str | None = None,
    overrides: dict[str, object] | None = None,
) -> SwarmTuning:
    """Apply an optional preset name and/or field overrides onto `current`."""
    base = current
    if preset is not None:
        key = preset.strip().lower()
        if key not in TUNING_PRESETS:
            raise ValueError(
                f"Unknown tuning preset {preset!r}. Choose from: {list(TUNING_PRESETS.keys())}"
            )
        base = TUNING_PRESETS[key]
    if overrides:
        base = base.merged(overrides)
    return base


def recommend_tuning(scorecard: dict[str, object]) -> list[str]:
    """Emit actionable tuning suggestions from a `course_benchmark` scorecard."""
    recs: list[str] = []
    raw_stages = scorecard.get("stages")
    stages = {s.get("stage"): s for s in (raw_stages if isinstance(raw_stages, list) else []) if isinstance(s, dict)}
    raw_tuning = scorecard.get("tuning")
    tuning = raw_tuning if isinstance(raw_tuning, dict) else {}

    drag_stage = stages.get("parallel_multi_drag")
    if drag_stage and drag_stage.get("details", {}).get("execution_mode") == "serialized_fallback":
        recs.append(
            "Parallel drags used serialized_fallback; attach a CDP Chromium/Electron target "
            "(hybrid/pointer/touch) or enable Linux X11 MPX / OS multi-touch for true concurrent drags."
        )

    snap_stage = stages.get("snapshot_coalescing")
    if snap_stage:
        evals = int(snap_stage.get("details", {}).get("snapshot_eval_count", 0))
        calls = int(snap_stage.get("details", {}).get("requests", 0))
        if evals > 1 and calls > 1:
            recs.append(
                f"Snapshot coalescing ran {evals} DOM walks for {calls} concurrent requests; "
                "increase snapshot_ttl_ms (e.g. 120-200ms) for better same-tab throughput."
            )

    total_ms = scorecard.get("total_ms", 0)
    if (int(total_ms) if isinstance(total_ms, (int, float, str)) else 0) > 1500 and tuning.get("preset") != "turbo":
        recs.append(
            "Total benchmark exceeded 1500ms; switch to preset='turbo' (fewer drag steps & faster polling)."
        )

    guard_stage = stages.get("destructive_guardrail")
    if guard_stage and not guard_stage.get("passed"):
        recs.append(
            "Destructive guardrail stage failed; ensure allow_destructive=False and review confidence_threshold."
        )

    if not recs:
        recs.append("All benchmark stages are healthy and tuned well for this environment.")
    return recs
