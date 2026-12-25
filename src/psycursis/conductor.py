"""Zero-dependency natural-language swarm conductor and Ghost Fleet regression differ."""

from __future__ import annotations

import math
import re

from ._types import as_float


def parse_swarm_command(
    utterance: str,
    x: float | None = None,
    y: float | None = None,
) -> dict[str, object]:
    """Parse a natural-language voice or text command into a structured swarm intent."""
    text = str(utterance or "").strip().lower()
    if not text:
        return {"intent": "status", "raw": utterance, "params": {}}

    if re.search(r"\b(turbo|fastest|blazing|max speed)\b", text):
        return {"intent": "preset", "raw": utterance, "params": {"preset": "turbo"}}
    if re.search(r"\b(showcase|promo|demo|cinematic)\b", text):
        return {"intent": "preset", "raw": utterance, "params": {"preset": "showcase"}}
    if re.search(r"\b(careful|slow|safe speed|cautious)\b", text):
        return {"intent": "preset", "raw": utterance, "params": {"preset": "careful"}}
    if re.search(r"\b(balanced|normal|default)\b", text):
        return {"intent": "preset", "raw": utterance, "params": {"preset": "balanced"}}

    if re.search(r"\b(shield|co-?op|bubble|force.?field)\b", text):
        active = not bool(re.search(r"\b(off|disable|stop|down|hide)\b", text))
        return {
            "intent": "coop_shield",
            "raw": utterance,
            "params": {
                "active": active,
                "x": float(x if x is not None else 480.0),
                "y": float(y if y is not None else 360.0),
            },
        }

    if re.search(r"\b(gremlins?|chaos|fuzz|stress|break it)\b", text):
        return {"intent": "chaos", "raw": utterance, "params": {"cursor_count": 6}}

    if re.search(r"\b(a11y|accessibility|contrast|wcag)\b", text):
        return {"intent": "a11y_audit", "raw": utterance, "params": {"highlight": True}}

    if re.search(r"\b(auto.?heal|hotfix|weld)\b", text):
        return {"intent": "auto_heal", "raw": utterance, "params": {}}

    if re.search(r"\b(radar|layout|overlap|clipped|audit)\b", text):
        return {"intent": "layout_audit", "raw": utterance, "params": {"highlight": True}}

    if re.search(r"\b(fork|race|parallel universe|beam)\b", text):
        return {
            "intent": "fork",
            "raw": utterance,
            "params": {
                "branches": [
                    {"goal": "Hypothesis A"},
                    {"goal": "Hypothesis B"},
                    {"goal": "Hypothesis C"},
                ]
            },
        }

    if re.search(r"\b(lock destructive|safe mode|guardrails? on|protect)\b", text):
        return {"intent": "policy_lock", "raw": utterance, "params": {"block_destructive": True}}

    if re.search(r"\b(reflex|fast path|muscle memory)\b", text):
        return {"intent": "reflex", "raw": utterance, "params": {"action": "list"}}

    if re.search(r"\b(sketch|whiteboard|diagram|blueprint)\b", text):
        return {"intent": "sketch", "raw": utterance, "params": {"action": "get"}}

    if re.search(r"\b(matrix|realit(?:y|ies)|responsive)\b", text):
        return {
            "intent": "matrix",
            "raw": utterance,
            "params": {
                "realities": [
                    {"label": "desktop", "width": 1440, "height": 900, "color_scheme": "dark"},
                    {"label": "mobile", "width": 390, "height": 844, "mobile": True, "color_scheme": "dark"},
                ]
            },
        }

    if re.search(r"\b(checkpoint|save.?scum|restore)\b", text):
        action = "list"
        if "restore" in text:
            action = "restore"
        elif "save" in text:
            action = "save"
        return {"intent": "checkpoint", "raw": utterance, "params": {"action": action}}

    if re.search(r"\b(fault|503|chaos proxy)\b", text):
        action = "clear" if "clear" in text or "off" in text else "list"
        return {"intent": "fault", "raw": utterance, "params": {"action": action}}

    if re.search(r"\b(playbook|playbooks)\b", text):
        return {"intent": "playbook", "raw": utterance, "params": {"action": "list"}}

    if re.search(r"\b(rust|native|bench|benchmark)\b", text):
        return {"intent": "native", "raw": utterance, "params": {"run_bench": "bench" in text}}

    if re.search(r"\b(boids?|physics|repel|separate)\b", text):
        return {"intent": "physics", "raw": utterance, "params": {"targets": []}}

    if re.search(r"\b(vision|lidar|sys.?0|template|hotspot)\b", text):
        return {"intent": "vision", "raw": utterance, "params": {}}

    if re.search(r"\b(dag|pipeline graph|topolog)\b", text):
        return {"intent": "dag", "raw": utterance, "params": {}}

    if re.search(r"\b(memory|remember|episodic)\b", text):
        return {"intent": "memory", "raw": utterance, "params": {}}

    if re.search(r"\b(overlay|compositor|singularity|webgl|warp)\b", text):
        return {"intent": "overlay", "raw": utterance, "params": {}}

    return {"intent": "status", "raw": utterance, "params": {}}


def compare_ghost_traces(
    baseline_steps: list[dict[str, object]],
    current_events: list[dict[str, object]],
    tolerance_px: float = 24.0,
    tolerance_ms: float = 50.0,
) -> dict[str, object]:
    """Compare a baseline reflex/trace against live execution events for drift/regressions."""
    action_events = [
        ev
        for ev in current_events
        if isinstance(ev, dict)
        and str(ev.get("type") or "") in {"click", "type", "type_text", "move", "scroll"}
    ]
    step_diffs: list[dict[str, object]] = []
    matched = 0
    missing = 0
    drift_max_px = 0.0
    self_heals = 0

    for idx, base in enumerate(baseline_steps):
        if idx >= len(action_events):
            missing += 1
            step_diffs.append(
                {
                    "step": idx,
                    "status": "missing",
                    "baseline_action": base.get("action"),
                }
            )
            continue

        cur_ev = action_events[idx]
        raw_payload = cur_ev.get("payload")
        payload: dict[str, object] = raw_payload if isinstance(raw_payload, dict) else cur_ev
        bx, by = base.get("x"), base.get("y")
        cx, cy = payload.get("x"), payload.get("y")
        dist_px = 0.0
        if bx is not None and by is not None and cx is not None and cy is not None:
            dist_px = round(math.hypot(as_float(cx) - as_float(bx), as_float(cy) - as_float(by)), 2)
            drift_max_px = max(drift_max_px, dist_px)

        if payload.get("mode") == "jev_self_heal":
            self_heals += 1

        lat_delta = 0.0
        if base.get("latency_ms") is not None and payload.get("latency_ms") is not None:
            lat_delta = round(as_float(payload["latency_ms"]) - as_float(base["latency_ms"]), 2)

        drifted = dist_px > tolerance_px or lat_delta > tolerance_ms
        matched += 1
        step_diffs.append(
            {
                "step": idx,
                "status": "drift" if drifted else "ok",
                "baseline_action": base.get("action"),
                "current_type": cur_ev.get("type"),
                "dist_px": dist_px,
                "latency_delta_ms": lat_delta,
            }
        )

    if missing > 0 or self_heals > 0:
        verdict = "regression"
    elif any(d["status"] == "drift" for d in step_diffs):
        verdict = "drift_warning"
    else:
        verdict = "pass"

    return {
        "verdict": verdict,
        "baseline_steps": len(baseline_steps),
        "current_steps": len(action_events),
        "matched_steps": matched,
        "missing_steps": missing,
        "self_heals": self_heals,
        "drift_max_px": round(drift_max_px, 2),
        "tolerance_px": tolerance_px,
        "tolerance_ms": tolerance_ms,
        "step_diffs": step_diffs,
    }
