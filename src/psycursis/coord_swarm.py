"""Swarm orchestration, Jev loop, fork/relay, reflex, DAG, memory, and mesh mixin."""

from __future__ import annotations

import asyncio
import json
import logging
import math
import time
from typing import TYPE_CHECKING, Any

from ._types import as_dict, as_dict_list, as_float, as_int, opt_dict, opt_str, opt_str_dict
from .backends.cdp import CdpMultiPointerBackend
from .conductor import parse_swarm_command
from .conformal_observability import (
    InterferenceMode,
    TransferFailureKind,
    build_conformal_sightline_set,
)
from .jev import build_legal_action_table
from .models import CursorSlot, RegionBounds, TargetWindow
from .native_bridge import evaluate_swarm_coherence, nematic_dispersion_step
from .parcel_sightlines import (
    ClearanceTier,
    MitosisShard,
    ParcelSeal,
    TrueingFailure,
    directive_for_trueing_failure,
    merge_mitosis,
    score_sightlines_seeded,
    split_mitosis,
)
from .singularity import dag_to_sketch, plan_dag_waves
from .swarm_ops import HumanBubble, deflect_point

logger = logging.getLogger(__name__)


class CoordinatorSwarmMixin:
    """High-level multi-cursor swarm orchestration mixed into MultiCursorCoordinator."""

    conformal_action: str
    coherence_state: dict[str, object]

    if TYPE_CHECKING:
        def __getattr__(self, name: str) -> Any: ...

    async def swarm_step(
        self,
        goals: list[dict[str, object]],
        confidence_threshold: float | None = None,
        allow_destructive: bool = False,
        allowed_hosts: list[str] | None = None,
        target: TargetWindow | None = None,
        step_index: int = 0,
        coherence_dispersion: bool = False,
        cascade_mode: bool = False,
    ) -> dict[str, object]:
        """Run one parallel System-1 Jev decision + execution cycle across multiple cursors."""
        if not self.slots:
            raise RuntimeError("Cursor pool is empty — call pool_init first")
        resolved = self._resolve_target(target)
        effective_hosts = allowed_hosts if allowed_hosts is not None else self.allowed_hosts
        eff_conf = (
            self.tuning.confidence_threshold
            if confidence_threshold is None
            else float(confidence_threshold)
        )
        t0 = time.monotonic()
        shared_win_cache: dict[str, dict[str, object]] = {}
        shared_win_lock = asyncio.Lock()

        async def _step_one(idx: int, spec: dict[str, object]) -> dict[str, object]:
            cursor_ids = list(self.slots.keys())
            cid = str(spec.get("cursor_id") or cursor_ids[idx % len(cursor_ids)])
            slot = self._resolve_slot(cid)
            prev_x, prev_y = float(slot.x), float(slot.y)
            goal = str(spec["goal"])
            lease = self.leases.get(slot.cursor_id)
            pane = opt_str(spec.get("pane")) or (lease.pane if lease else slot.pane)
            bounds = RegionBounds.from_dict(opt_dict(spec.get("bounds"))) or (lease.bounds if lease else None)
            preset_values = opt_str_dict(spec.get("preset_values"))
            cdp = self._cdp_for_cursor(slot, resolved)
            scroll_info: dict[str, object] | None = None
            page_excerpt: str | None = None
            page_url = ""

            if cdp is not None:
                snap = await cdp.snapshot_dom(
                    max_elements=as_int(spec.get("max_elements", self.tuning.max_elements_per_snapshot)),
                    ttl_ms=self.tuning.snapshot_ttl_ms,
                )
                raw_elems = snap.get("elements")
                elements = as_dict_list(raw_elems) if isinstance(raw_elems, list) else []
                raw_scroll = snap.get("scroll")
                scroll_info = raw_scroll if isinstance(raw_scroll, dict) else None
                page_url = str(snap.get("url", ""))
                state_summary = (
                    f"url={page_url} title={snap.get('title', '')} "
                    f"pane={pane or 'all'} scroll={scroll_info or {}}"
                )
                try:
                    ex = await cdp.extract(mode="text", max_chars=600)
                    if isinstance(ex, dict) and isinstance(ex.get("text"), str):
                        page_excerpt = ex["text"]
                except Exception:
                    page_excerpt = None
            else:
                win_key = resolved.window_key()
                async with shared_win_lock:
                    cached_snap = shared_win_cache.get(win_key)
                    if cached_snap is None:
                        cached_snap = await self.window_state(
                            cursor_id=slot.cursor_id, target=resolved, include_screenshot=False
                        )
                        shared_win_cache[win_key] = cached_snap
                snap = cached_snap
                raw_elems = snap.get("elements")
                elements = as_dict_list(raw_elems) if isinstance(raw_elems, list) else []
                state_summary = f"window={win_key} pane={pane or 'all'}"

            actions = build_legal_action_table(
                elements=elements,
                goal=goal,
                pane=pane,
                bounds=bounds,
                preset_values=preset_values,
                scroll_info=scroll_info,
                allowed_hosts=effective_hosts,
                max_actions=as_int(spec.get("max_actions", self.tuning.max_actions_per_cursor)),
            )
            by_id = {a.action_id: a for a in actions}
            decision = await self.jev_client.decide_action(
                goal=goal,
                state_summary=state_summary,
                actions=actions,
                last_delta=spec.get("last_delta"),
                action_history=spec.get("action_history"),
                page_excerpt=page_excerpt,
                confidence_threshold=eff_conf,
                allow_destructive=allow_destructive,
                step_index=step_index,
            )
            chosen = by_id.get(decision.chosen_id)
            sightline_cands = [
                {
                    "id": aid,
                    "label": by_id[aid].description if aid in by_id else str(aid),
                    "base_score": float(prob),
                    "denied": bool(
                        aid in by_id
                        and by_id[aid].destructive
                        and self.policy.block_destructive
                        and not allow_destructive
                    ),
                    "rule": (
                        "destructive_guard"
                        if (
                            aid in by_id
                            and by_id[aid].destructive
                            and self.policy.block_destructive
                            and not allow_destructive
                        )
                        else ""
                    ),
                }
                for aid, prob in decision.probabilities.items()
            ]
            if sightline_cands:
                seed = int(step_index) ^ int(idx) ^ 0x9F2A
                branches = score_sightlines_seeded(sightline_cands, seed=seed)
                raw_cals = getattr(self, "_cal_residuals", None)
                cal_res = (
                    tuple(float(v) for v in raw_cals)
                    if raw_cals
                    else (0.05, 0.12, 0.22, 0.35, 0.48)
                )
                conformal_set = build_conformal_sightline_set(branches, cal_res, alpha=0.20)
                self.conformal_action = conformal_set.action
                self.event_bus.publish(
                    "sightlines",
                    {
                        "cursor_id": slot.cursor_id,
                        "seed": seed,
                        "conformal_action": conformal_set.action,
                        "conformal_set_size": conformal_set.set_size,
                        "conformal_quantile": conformal_set.quantile,
                        "branches": [b.to_dict() for b in branches],
                    },
                )

            if cdp is not None:
                top_sorted = sorted(
                    [
                        (aid, p)
                        for aid, p in decision.probabilities.items()
                        if aid in by_id and by_id[aid].bounds is not None
                    ],
                    key=lambda kv: kv[1],
                    reverse=True,
                )[:3]
                candidates_payload = [
                    {
                        "bounds": by_id[aid].bounds,
                        "probability": prob,
                        "chosen": aid == decision.chosen_id,
                    }
                    for aid, prob in top_sorted
                ]
                if candidates_payload:
                    await cdp.show_candidates(slot, candidates_payload)
                badge_state = (
                    "escalated"
                    if decision.escalated
                    else ("done" if decision.chosen_id == "done" else "running")
                )
                await cdp.set_cursor_meta(
                    slot,
                    {
                        "state": badge_state,
                        "confidence": decision.confidence,
                        "latency_ms": decision.latency_ms,
                    },
                )

            exec_result: dict[str, object] | None = None
            status = "escalated" if decision.escalated else (
                "done" if decision.chosen_id == "done" else "acted"
            )
            if status == "acted" and chosen is not None:
                if chosen.kind == "type":
                    exec_result = await self.type_text(
                        slot.cursor_id,
                        text=chosen.text or "",
                        element_token=chosen.element_token,
                        ref=chosen.ref,
                        x=chosen.x,
                        y=chosen.y,
                        target=resolved,
                        owner=slot.owner,
                    )
                elif chosen.kind == "click":
                    exec_result = await self.click(
                        slot.cursor_id,
                        x=chosen.x,
                        y=chosen.y,
                        element_token=chosen.element_token,
                        ref=chosen.ref,
                        target=resolved,
                        owner=slot.owner,
                    )
                elif chosen.kind == "scroll":
                    exec_result = await self.scroll(
                        slot.cursor_id,
                        x=slot.x or 400.0,
                        y=slot.y or 300.0,
                        dx=0.0,
                        dy=float(chosen.dy or 500.0),
                        target=resolved,
                        owner=slot.owner,
                    )

            if status == "escalated":
                self._escalations[slot.cursor_id] = {
                    "cursor_id": slot.cursor_id,
                    "label": slot.label,
                    "goal": goal,
                    "pane": pane,
                    "url": page_url,
                    "chosen_action": chosen.to_dict() if chosen else None,
                    "reason": decision.escalation_reason,
                    "created_at": time.time(),
                }
                self.heatmap.record(slot.x, slot.y, weight=3.0, kind="esc", cursor_id=slot.cursor_id)
                reason_str = str(decision.escalation_reason or "").lower()
                if "policy" in reason_str or "destructive" in reason_str:
                    failure = TrueingFailure.POLICY_DENIED
                    esc_transfer = TransferFailureKind.POLICY_MISMATCH.value
                elif "lease" in reason_str or "expired" in reason_str:
                    failure = TrueingFailure.LEASE_EXPIRED
                    esc_transfer = TransferFailureKind.DISTRIBUTION_SHIFT.value
                elif "occlud" in reason_str:
                    failure = TrueingFailure.OCCLUDED
                    self.interference_mode = InterferenceMode.SPATIAL.value
                    esc_transfer = TransferFailureKind.DOM_DRIFT.value
                elif "focus" in reason_str:
                    failure = TrueingFailure.OCCLUDED
                    self.interference_mode = InterferenceMode.FOCUS_STEAL.value
                    esc_transfer = TransferFailureKind.DOM_DRIFT.value
                elif "modal" in reason_str:
                    failure = TrueingFailure.OCCLUDED
                    self.interference_mode = InterferenceMode.MODAL.value
                    esc_transfer = TransferFailureKind.DOM_DRIFT.value
                elif "drift" in reason_str:
                    failure = TrueingFailure.DRIFTED
                    esc_transfer = TransferFailureKind.DOM_DRIFT.value
                else:
                    failure = TrueingFailure.RATCHET_TRIPPED
                    esc_transfer = TransferFailureKind.DISTRIBUTION_SHIFT.value
                dx = (
                    float(chosen.x) - float(slot.x)
                    if (chosen is not None and chosen.x is not None)
                    else float(slot.x) - prev_x
                )
                dy = (
                    float(chosen.y) - float(slot.y)
                    if (chosen is not None and chosen.y is not None)
                    else float(slot.y) - prev_y
                )
                ratchet_count = int(getattr(self, "_ratchet_count", 0))
                if failure == TrueingFailure.RATCHET_TRIPPED:
                    ratchet_count += 1
                    self._ratchet_count = ratchet_count
                tooth = max(0, int(step_index)) if step_index else ratchet_count
                directive = directive_for_trueing_failure(
                    failure,
                    dx=dx,
                    dy=dy,
                    cursor_id=slot.cursor_id,
                    tooth=tooth,
                    reason=str(decision.escalation_reason or failure.value),
                )
                self.transfer_status = esc_transfer
                self.event_bus.publish(
                    "trueing",
                    {
                        "cursor_id": slot.cursor_id,
                        "failure": failure.value,
                        "directive": directive.to_dict(),
                    },
                )
                if cdp is not None:
                    d_payload = directive.to_dict()
                    if hasattr(cdp, "_pointer_id"):
                        d_payload["pointer_id"] = cdp._pointer_id(slot)
                    js_expr = (
                        "window.__psycursis && typeof window.__psycursis.applyDirective === 'function' "
                        f"&& window.__psycursis.applyDirective({json.dumps(d_payload)})"
                    )
                    try:
                        if hasattr(cdp, "_eval_runtime"):
                            await cdp._eval_runtime(js_expr)
                        elif hasattr(cdp, "evaluate"):
                            await cdp.evaluate(js_expr)
                    except (OSError, TimeoutError, RuntimeError, ValueError, TypeError, AttributeError) as exc:
                        logger.debug("applyDirective overlay dispatch failed: %s", exc)
            else:
                self._escalations.pop(slot.cursor_id, None)
            step_ok = status != "escalated" and not (isinstance(exec_result, dict) and exec_result.get("ok") is False)
            recorder = getattr(self, "_record_calibration_outcome", None)
            if callable(recorder):
                recorder(
                    confidence=float(decision.confidence),
                    ok=step_ok,
                    transfer_status=(
                        TransferFailureKind.OK.value
                        if step_ok
                        else getattr(self, "transfer_status", TransferFailureKind.DISTRIBUTION_SHIFT.value)
                    ),
                    latency_ms=float(decision.latency_ms),
                )
            self.event_bus.publish(
                "swarm_step",
                {
                    "cursor_id": slot.cursor_id,
                    "label": slot.label,
                    "color": slot.color,
                    "status": status,
                    "confidence": decision.confidence,
                    "goal": goal[:80],
                    "x": slot.x,
                    "y": slot.y,
                },
            )
            self.tracer.record(
                "swarm_step",
                {
                    "cursor_id": slot.cursor_id,
                    "step_index": step_index,
                    "status": status,
                    "chosen_id": decision.chosen_id,
                    "confidence": decision.confidence,
                },
            )
            step_velocities[idx] = (float(slot.x) - prev_x, float(slot.y) - prev_y)
            return {
                "cursor_id": slot.cursor_id,
                "label": slot.label,
                "pane": pane,
                "url": page_url,
                "goal": goal,
                "status": status,
                "chosen_action": chosen.to_dict() if chosen else None,
                "decision": decision.to_dict(),
                "execution": exec_result,
            }

        step_velocities: dict[int, tuple[float, float]] = {}
        results = list(await asyncio.gather(*(_step_one(i, g) for i, g in enumerate(goals))))
        ordered_vels = [step_velocities.get(i, (0.0, 0.0)) for i in range(len(results))]
        dispersion_info: dict[str, object] | None = None
        if any(vx != 0.0 or vy != 0.0 for vx, vy in ordered_vels):
            weights = [max(0.0, as_float(as_dict(r["decision"]).get("confidence", 1.0))) for r in results]
            order_param, coherence_pr, alert = evaluate_swarm_coherence(ordered_vels, weights)
            self.coherence_state = {
                "coherence_pr": float(coherence_pr),
                "order_param": float(order_param),
                "alert": bool(alert),
            }
            if alert:
                self.interference_mode = InterferenceMode.SPATIAL.value
                if coherence_dispersion and len(results) >= 2:
                    positions = [
                        (float(self.slots[str(r["cursor_id"])].x), float(self.slots[str(r["cursor_id"])].y))
                        for r in results
                    ]
                    headings = [math.atan2(vy, vx) for vx, vy in ordered_vels]
                    disp = nematic_dispersion_step(positions, headings, strength=1.0, dt=0.1)
                    disp_positions: list[dict[str, object]] = []
                    disp_pos_raw = disp["positions"]
                    disp_pos_list = disp_pos_raw if isinstance(disp_pos_raw, list) else []
                    for r, pt in zip(results, disp_pos_list, strict=False):
                        nx, ny = (float(pt[0]), float(pt[1]))
                        slot_obj = self.slots[str(r["cursor_id"])]
                        slot_obj.x = nx
                        slot_obj.y = ny
                        disp_positions.append({"cursor_id": r["cursor_id"], "x": nx, "y": ny})
                    disp_energy = as_float(disp["energy"])
                    dispersion_info = {
                        "dispersion_applied": True,
                        "backend": str(disp["backend"]),
                        "energy": disp_energy,
                        "positions": disp_positions,
                    }
                    self.coherence_state["dispersion_applied"] = True
                    self.coherence_state["dispersion_energy"] = disp_energy
                    self.event_bus.publish(
                        "coherence_dispersion",
                        {
                            "step_index": step_index,
                            "dispersion_applied": True,
                            "order_param": float(order_param),
                            "coherence_pr": float(coherence_pr),
                            "energy": disp_energy,
                            "backend": str(disp["backend"]),
                        },
                    )
            elif all(r["status"] != "escalated" for r in results):
                self.interference_mode = InterferenceMode.NONE.value
        else:
            self.coherence_state = {"coherence_pr": 0.0, "order_param": 0.0, "alert": False}
            if all(r["status"] != "escalated" for r in results):
                self.interference_mode = InterferenceMode.NONE.value
        elapsed_ms = round((time.monotonic() - t0) * 1000.0, 2)
        s1_count = sum(1 for r in results if r["status"] in {"acted", "done"})
        esc_count = sum(1 for r in results if r["status"] == "escalated")
        avg_lat = round(
            sum(as_float(as_dict(r["decision"])["latency_ms"]) for r in results) / max(len(results), 1), 2
        )
        hz = round(len(results) / max(elapsed_ms / 1000.0, 0.001), 2)
        ticker = [
            f"{r['label']} -> {as_dict(r['decision'])['chosen_id']} [{as_float(as_dict(r['decision'])['confidence']):.2f}] {str(r['status']).upper()}"
            for r in results
        ]

        hud_stats = {
            "hz": hz,
            "avg_latency_ms": avg_lat,
            "system1_actions": s1_count,
            "escalations": esc_count,
            "ticker": ticker,
        }
        cdp_targets: list[CdpMultiPointerBackend] = []
        if self._cdp_active_for(resolved) and self.cdp_backend is not None:
            cdp_targets.append(self.cdp_backend)
        for b in self.cdp_pool.all_backends():
            if b not in cdp_targets:
                cdp_targets.append(b)
        if cdp_targets:
            await asyncio.gather(*(b.update_hud(hud_stats) for b in cdp_targets))

        out_step: dict[str, object] = {
            "step_index": step_index,
            "provider": self.jev_client.active_provider(),
            "elapsed_ms": elapsed_ms,
            "hz": hz,
            "system1_actions": s1_count,
            "escalations": esc_count,
            "avg_jev_latency_ms": avg_lat,
            "results": results,
        }
        if dispersion_info is not None:
            out_step["dispersion_applied"] = True
            out_step["dispersion"] = dispersion_info
        if cascade_mode:
            out_step["cascade"] = self.handle_cascade_status({"cascade_mode": True, "utterance": goals[0]["goal"] if goals else "status"})
        return out_step

    async def swarm_run(
        self,
        goals: list[dict[str, object]],
        max_steps: int = 6,
        confidence_threshold: float = 0.65,
        allow_destructive: bool = False,
        allowed_hosts: list[str] | None = None,
        target: TargetWindow | None = None,
        pause_wait_s: float = 15.0,
    ) -> dict[str, object]:
        """Run parallel System-1 Jev loops with history memory and stuck-loop escalation."""
        if not goals:
            return {
                "steps_run": 0,
                "total_actions": 0,
                "system1_actions": 0,
                "escalations": 0,
                "completed_cursors": [],
                "escalated_cursors": [],
                "remaining_cursors": [],
                "avg_jev_latency_ms": 0.0,
                "timeline": [],
            }

        cursor_ids = list(self.slots.keys())
        active = [
            {
                **g,
                "cursor_id": str(g.get("cursor_id") or cursor_ids[i % len(cursor_ids)]),
            }
            for i, g in enumerate(goals)
        ]
        histories: dict[str, list[str]] = {str(g["cursor_id"]): [] for g in active}
        last_signature: dict[str, tuple[str, str]] = {}
        stuck_counts: dict[str, int] = {}
        completed: list[str] = []
        escalated: list[str] = []
        timeline: list[dict[str, object]] = []
        total_actions = 0
        s1_total = 0
        esc_total = 0
        latencies: list[float] = []

        paused_stopped = False
        for step_idx in range(max(1, int(max_steps))):
            if not active:
                break
            if self.paused:
                resumed = await self._wait_if_paused(timeout_s=float(pause_wait_s))
                if not resumed:
                    paused_stopped = True
                    break
            step_goals = [
                {**g, "action_history": list(histories.get(str(g["cursor_id"]), []))}
                for g in active
            ]
            step_res = await self.swarm_step(
                goals=step_goals,
                confidence_threshold=confidence_threshold,
                allow_destructive=allow_destructive,
                allowed_hosts=allowed_hosts,
                target=target,
                step_index=step_idx,
            )
            timeline.append(step_res)
            step_results = as_dict_list(step_res["results"])
            total_actions += len(step_results)
            s1_total += as_int(step_res["system1_actions"])
            esc_total += as_int(step_res["escalations"])
            latencies.extend(as_float(as_dict(r["decision"])["latency_ms"]) for r in step_results)

            next_active: list[dict[str, object]] = []
            for spec, res in zip(active, step_results):
                cid = str(res["cursor_id"])
                chosen_id = str(as_dict(res["decision"])["chosen_id"])
                histories.setdefault(cid, []).append(chosen_id)
                sig = (str(res.get("url", "")), str(chosen_id))
                if res["status"] == "done":
                    completed.append(cid)
                elif res["status"] == "escalated":
                    escalated.append(cid)
                else:
                    if last_signature.get(cid) == sig and chosen_id != "scroll_down":
                        stuck_counts[cid] = stuck_counts.get(cid, 1) + 1
                    else:
                        stuck_counts[cid] = 1
                    last_signature[cid] = sig
                    if stuck_counts[cid] >= self.tuning.stuck_threshold:
                        res["status"] = "escalated"
                        dec = as_dict(res["decision"])
                        dec["escalated"] = True
                        dec["escalation_reason"] = (
                            f"Stuck loop detected (repeated {chosen_id!r} on {sig[0]!r})"
                        )
                        esc_total += 1
                        escalated.append(cid)
                    else:
                        next_active.append(spec)
            active = next_active

        return {
            "steps_run": len(timeline),
            "provider": self.jev_client.active_provider(),
            "total_actions": total_actions,
            "system1_actions": s1_total,
            "escalations": esc_total,
            "completed_cursors": completed,
            "escalated_cursors": escalated,
            "remaining_cursors": [g["cursor_id"] for g in active],
            "paused_stopped": paused_stopped,
            "avg_jev_latency_ms": round(sum(latencies) / max(len(latencies), 1), 2),
            "timeline": timeline,
        }

    async def swarm_resume(
        self,
        cursor_id: str,
        decision: str = "abort",
        override_action: dict[str, object] | None = None,
        reason: str | None = None,
        target: TargetWindow | None = None,
    ) -> dict[str, object]:
        """Resolve an ESC-paused cursor via approve, override, or abort."""
        if decision not in {"approve", "override", "abort"}:
            raise ValueError(
                f"Invalid swarm_resume decision {decision!r} (expected approve|override|abort)"
            )
        slot = self._resolve_slot(cursor_id)
        resolved = self._resolve_target(target)
        pending = self._escalations.pop(slot.cursor_id, None)
        exec_result: dict[str, object] | None = None

        if decision == "approve":
            chosen = (pending or {}).get("chosen_action")
            if isinstance(chosen, dict):
                if chosen.get("kind") == "type":
                    exec_result = await self.type_text(
                        slot.cursor_id,
                        text=str(chosen.get("text") or ""),
                        element_token=chosen.get("element_token"),
                        ref=chosen.get("ref"),
                        x=chosen.get("x"),
                        y=chosen.get("y"),
                        target=resolved,
                        owner=slot.owner,
                    )
                elif chosen.get("kind") == "click":
                    old_block = self.policy.block_destructive
                    self.policy.block_destructive = False
                    try:
                        exec_result = await self.click(
                            slot.cursor_id,
                            x=chosen.get("x"),
                            y=chosen.get("y"),
                            element_token=chosen.get("element_token"),
                            ref=chosen.get("ref"),
                            target=resolved,
                            owner=slot.owner,
                        )
                    finally:
                        self.policy.block_destructive = old_block
        elif decision == "override" and override_action is not None:
            action = {**override_action, "cursor_id": slot.cursor_id}
            exec_result = await self._dispatch_action(action, resolved)

        cdp = self._cdp_for_cursor(slot, resolved)
        if cdp is not None:
            try:
                await cdp.set_cursor_meta(
                    slot,
                    {"state": "done" if decision == "abort" else "running"},
                )
            except (OSError, TimeoutError, RuntimeError, ValueError, TypeError, KeyError, AttributeError) as exc:
                logger.debug("set_cursor_meta failed for %s: %s", slot.cursor_id, exc)

        outcome = {
            "cursor_id": slot.cursor_id,
            "decision": decision,
            "had_pending_escalation": pending is not None,
            "reason": reason,
            "execution": exec_result,
        }
        self.tracer.record("swarm_resume", outcome)
        return outcome

    async def swarm_fork(
        self,
        branches: list[dict[str, object]],
        collapse_on_win: bool = True,
        confidence_threshold: float = 0.65,
        target: TargetWindow | None = None,
        split_lease: bool = False,
        mitosis_bounds: dict[str, float] | None = None,
        seat_id: str | None = None,
        fork_seats: bool = False,
    ) -> dict[str, object]:
        """Speculatively race N hypothesis branches concurrently and collapse losers on win."""
        if not self.slots:
            raise RuntimeError("Cursor pool is empty — call pool_init first")
        if not branches:
            raise ValueError("branches must contain at least one entry")
        resolved = self._resolve_target(target)
        cursor_ids = list(self.slots.keys())
        t0 = time.monotonic()

        goals = [
            {
                **b,
                "cursor_id": str(b.get("cursor_id") or cursor_ids[i % len(cursor_ids)]),
                "goal": str(b.get("goal") or f"Branch {i + 1}"),
            }
            for i, b in enumerate(branches)
        ]

        mitosis_pair: tuple[MitosisShard, MitosisShard] | None = None
        if split_lease:
            parent_cid = goals[0]["cursor_id"]
            right_cid = goals[1]["cursor_id"] if len(goals) > 1 else f"{parent_cid}:right"
            existing_lease = self.leases.get(parent_cid)
            if isinstance(mitosis_bounds, dict):
                parent_rect = dict(mitosis_bounds)
            elif existing_lease is not None and existing_lease.bounds is not None:
                parent_rect = existing_lease.bounds.to_dict()
            else:
                parent_rect = {"x": 0.0, "y": 0.0, "width": 1280.0, "height": 720.0}
            parent_epoch = int(getattr(existing_lease, "epoch", 0) or 0)
            has_net = bool(getattr(getattr(self, "policy", None), "allowed_hosts", None))
            clearance: ClearanceTier = "NET" if has_net else ("PAGE" if self._cdp_active_for(resolved) else "PURE")
            parent_seal = ParcelSeal(
                lease_id=f"mitosis:{parent_cid}:{parent_epoch}",
                cursor_id=str(parent_cid),
                rect=parent_rect,
                clearance=clearance,
                epoch=parent_epoch,
            )
            mitosis_pair = split_mitosis(parent_seal, str(parent_cid), str(right_cid))

        step_res = await self.swarm_step(
            goals=goals,
            confidence_threshold=confidence_threshold,
            target=resolved,
        )
        branch_results: list[dict[str, object]] = []
        for idx, res in enumerate(as_dict_list(step_res["results"])):
            status = str(res.get("status", ""))
            raw_dec = res.get("decision")
            conf = as_float(raw_dec.get("confidence", 0.0)) if isinstance(raw_dec, dict) else 0.0
            rank_score = (2.0 if status == "done" else (1.0 if status == "acted" else 0.0)) + conf
            entry: dict[str, object] = {
                "branch_index": idx,
                "cursor_id": res["cursor_id"],
                "label": res["label"],
                "goal": res["goal"],
                "status": status,
                "confidence": conf,
                "rank_score": round(rank_score, 4),
                "result": res,
            }
            if mitosis_pair is not None and idx < 2:
                entry["mitosis_shard"] = mitosis_pair[idx].to_dict()
            branch_results.append(entry)
        ranked = sorted(branch_results, key=lambda b: as_float(b["rank_score"]), reverse=True)
        winner = ranked[0]
        collapsed_count = 0
        if collapse_on_win:
            for item in ranked[1:]:
                item["collapsed"] = True
                collapsed_count += 1
        outcome: dict[str, object] = {
            "winner": winner,
            "winning_cursor": winner["cursor_id"],
            "collapsed_count": collapsed_count,
            "elapsed_ms": round((time.monotonic() - t0) * 1000.0, 2),
            "branches": ranked,
        }
        ev_payload: dict[str, object] = {
            "winning_cursor": winner["cursor_id"],
            "branch_count": len(ranked),
            "collapsed_count": collapsed_count,
            "elapsed_ms": outcome["elapsed_ms"],
        }
        if mitosis_pair is not None:
            merged_seal = merge_mitosis(mitosis_pair[0], mitosis_pair[1])
            outcome["mitosis_shards"] = [mitosis_pair[0].to_dict(), mitosis_pair[1].to_dict()]
            outcome["merged_seal"] = merged_seal.to_dict()
            ev_payload["split_lease"] = True
            ev_payload["merged_epoch"] = merged_seal.epoch
        if fork_seats and seat_id:
            if not any(s.seat_id == seat_id for s in self.seat_fabric.list_seats(include_retired=True)):
                self.seat_fabric.provision_seat(seat_id)
            snap = self.seat_fabric.snapshot_seat(seat_id)
            f_ids = [self.seat_fabric.fork_seat(snap.snapshot_id, f"{seat_id}-b{i}").seat_id for i in range(len(ranked))]
            outcome["forked_seats"] = f_ids
            if collapse_on_win and len(f_ids) > 1:
                win_idx = max(0, min(len(f_ids) - 1, as_int(winner.get("branch_index", 0))))
                self.seat_fabric.collapse_fork(f_ids[win_idx], [f for i, f in enumerate(f_ids) if i != win_idx])
        self.tracer.record(
            "swarm_fork",
            {
                "winning_cursor": winner["cursor_id"],
                "branch_count": len(ranked),
                "collapsed_count": collapsed_count,
            },
        )
        self.event_bus.publish("swarm_fork", ev_payload)
        return outcome

    async def swarm_relay(
        self,
        stages: list[dict[str, object]],
        target: TargetWindow | None = None,
    ) -> dict[str, object]:
        """Run a producer->consumer relay pipeline passing values via the Swarm Blackboard."""
        if not self.slots:
            raise RuntimeError("Cursor pool is empty — call pool_init first")
        if not stages:
            raise ValueError("stages must contain at least one stage")
        resolved = self._resolve_target(target)
        cursor_ids = list(self.slots.keys())
        handoffs: list[dict[str, object]] = []
        results: list[dict[str, object]] = []
        prev_slot: CursorSlot | None = None

        for idx, stage in enumerate(stages):
            cid = str(stage.get("cursor_id") or cursor_ids[idx % len(cursor_ids)])
            slot = self._resolve_slot(cid)
            bb_keys = self.blackboard.snapshot()["keys"]

            def _interp(val: Any, _bb_keys: dict[str, object] = bb_keys) -> Any:
                if not isinstance(val, str):
                    return val
                out = val
                for k, v in _bb_keys.items():
                    out = out.replace("{" + k + "}", str(v))
                return out

            stage_res: dict[str, object]
            if stage.get("action") == "extract":
                stage_res = await self.cdp_extract(
                    cursor_id=slot.cursor_id,
                    mode=str(stage.get("mode", "text")),
                    max_chars=as_int(stage.get("max_chars", 600)),
                )
                extracted_val = stage_res.get("text") if isinstance(stage_res, dict) else str(stage_res)
            elif stage.get("action") == "type":
                text_val = str(_interp(stage.get("text", "")))
                stage_res = await self.type_text(
                    slot.cursor_id,
                    text=text_val,
                    element_token=opt_str(stage.get("element_token")),
                    ref=opt_str(stage.get("ref")),
                    x=as_float(stage["x"]) if stage.get("x") is not None else None,
                    y=as_float(stage["y"]) if stage.get("y") is not None else None,
                    target=resolved,
                )
                extracted_val = text_val
            elif stage.get("action") == "click":
                stage_res = await self.click(
                    slot.cursor_id,
                    x=as_float(stage["x"]) if stage.get("x") is not None else None,
                    y=as_float(stage["y"]) if stage.get("y") is not None else None,
                    element_token=opt_str(stage.get("element_token")),
                    ref=opt_str(stage.get("ref")),
                    target=resolved,
                )
                extracted_val = stage.get("value", "clicked")
            else:
                goal = str(_interp(stage.get("goal", f"Relay stage {idx + 1}")))
                step = await self.swarm_step(
                    goals=[{"cursor_id": slot.cursor_id, "goal": goal}],
                    target=resolved,
                    step_index=idx,
                )
                stage_res = as_dict_list(step["results"])[0]
                extracted_val = stage.get("value", stage_res.get("status"))

            pub_key = stage.get("publish_key")
            if pub_key:
                pub_val = _interp(stage["value"]) if "value" in stage and stage.get("action") != "extract" else extracted_val
                entry = self.blackboard.publish(str(pub_key), pub_val, publisher=slot.cursor_id)
                if prev_slot is not None:
                    handoffs.append({"from": prev_slot.cursor_id, "to": slot.cursor_id, "key": str(pub_key)})
                    cdp = self._cdp_for_cursor(slot, resolved)
                    if cdp is not None:
                        try:
                            await cdp.emit_data_packet(prev_slot, slot, label=str(pub_key), color=slot.color)
                        except (OSError, TimeoutError, RuntimeError, ValueError, TypeError, KeyError, AttributeError) as exc:
                            logger.debug("emit_data_packet failed for %s: %s", slot.cursor_id, exc)
                results.append({"stage": idx, "cursor_id": slot.cursor_id, "published": entry, "result": stage_res})
            else:
                if prev_slot is not None:
                    handoffs.append({"from": prev_slot.cursor_id, "to": slot.cursor_id, "key": "handoff"})
                results.append({"stage": idx, "cursor_id": slot.cursor_id, "result": stage_res})
            prev_slot = slot

        return {
            "stages_completed": len(results),
            "handoffs": handoffs,
            "blackboard": self.blackboard.snapshot(),
            "results": results,
        }

    async def coop_set_human_bubble(
        self,
        x: float,
        y: float,
        radius: float = 110.0,
        active: bool = True,
        target: TargetWindow | None = None,
        human_id: str | None = None,
        room_id: str | None = None,
        display_name: str | None = None,
    ) -> dict[str, object]:
        """Configure the human operator's moving personal force-field bubble for co-op play."""
        resolved = self._resolve_target(target)
        self.human_bubble = HumanBubble(
            x=float(x),
            y=float(y),
            radius=max(24.0, float(radius)),
            active=bool(active),
            updated_at=time.time(),
        )
        cdp = self.cdp_backend if self._cdp_active_for(resolved) else None
        if cdp is not None:
            await cdp.set_human_bubble(
                self.human_bubble.x,
                self.human_bubble.y,
                self.human_bubble.radius,
                self.human_bubble.active,
            )
        sample_x, sample_y = deflect_point(self.human_bubble.x, self.human_bubble.y, self.human_bubble)
        base_out = {**self.human_bubble.to_dict(), "deflected_sample": {"x": sample_x, "y": sample_y}}
        return self.handle_room_bubble({"x": x, "y": y, "radius": radius, "active": active, "human_id": human_id, "room_id": room_id, "display_name": display_name}, base_out)

    async def reflex_manage(
        self,
        action: str,
        name: str | None = None,
        steps: list[dict[str, object]] | None = None,
        fallback_to_jev: bool = True,
        target: TargetWindow | None = None,
    ) -> dict[str, object]:
        """Compile, list, delete, or replay zero-token muscle-memory reflexes with Jev self-healing."""
        if action == "list":
            return {"count": len(self.reflexes.list_reflexes()), "reflexes": self.reflexes.list_reflexes()}
        if action == "compile":
            if not name:
                raise ValueError("reflex_manage compile requires 'name'")
            source = steps if steps is not None else self.tracer.events
            compiled = self.reflexes.compile(name, source)
            return {"compiled": True, "reflex": compiled.to_dict()}
        if action == "delete":
            if not name:
                raise ValueError("reflex_manage delete requires 'name'")
            return {"deleted": self.reflexes.delete(name), "name": name}
        if action == "run":
            if not name:
                raise ValueError("reflex_manage run requires 'name'")
            reflex = self.reflexes.get(name)
            if reflex is None:
                raise KeyError(f"Unknown reflex: {name!r}")
            resolved = self._resolve_target(target)
            cursor_ids = list(self.slots.keys())
            if not cursor_ids:
                raise RuntimeError("Cursor pool is empty — call pool_init first")
            results: list[dict[str, object]] = []
            self_healed = 0
            for idx, step in enumerate(reflex.steps):
                spec = {**step, "cursor_id": str(step.get("cursor_id") or cursor_ids[idx % len(cursor_ids)])}
                try:
                    res = await self._dispatch_action(spec, resolved)
                    results.append({"step": idx, "mode": "reflex_fast_path", "result": res})
                except Exception as exc:
                    if not fallback_to_jev:
                        raise
                    if isinstance(spec.get("anchors"), dict):
                        try:
                            healed = await self.cdp_locate_healed(
                                anchors=spec["anchors"],
                                action=str(spec.get("action") or "click"),
                                text=spec.get("text"),
                                cursor_id=spec["cursor_id"],
                                elements=spec.get("elements"),
                            )
                            if healed.get("found"):
                                self_healed += 1
                                reflex.self_heals += 1
                                results.append(
                                    {
                                        "step": idx,
                                        "mode": "anchor_self_heal",
                                        "strategy_used": healed.get("strategy_used"),
                                        "error": str(exc),
                                        "result": healed,
                                    }
                                )
                                continue
                        except (OSError, TimeoutError, RuntimeError, ValueError, TypeError, KeyError, AttributeError) as heal_exc:
                            logger.debug("Anchor self-heal failed for step %s: %s", idx, heal_exc)
                    self_healed += 1
                    reflex.self_heals += 1
                    heal = await self.swarm_step(
                        goals=[{"cursor_id": spec["cursor_id"], "goal": f"Recover failed step: {exc}"}],
                        target=resolved,
                        step_index=idx,
                    )
                    results.append({"step": idx, "mode": "jev_self_heal", "error": str(exc), "result": as_dict_list(heal["results"])[0]})
            reflex.hit_count += 1
            return {
                "name": reflex.name,
                "steps_run": len(results),
                "self_healed_steps": self_healed,
                "hit_count": reflex.hit_count,
                "results": results,
            }
        raise ValueError(f"Unsupported reflex_manage action: {action!r} (expected compile|list|run|delete)")

    async def swarm_command(
        self,
        utterance: str,
        x: float | None = None,
        y: float | None = None,
        target: TargetWindow | None = None,
        cascade_mode: bool = False,
    ) -> dict[str, object]:
        """Parse and execute a natural-language voice or text command."""
        parsed = parse_swarm_command(utterance, x=x, y=y)
        intent = parsed["intent"]
        params = as_dict(parsed["params"])
        if intent == "preset":
            result: dict[str, object] = self.set_tuning(preset=opt_str(params["preset"]))
        elif intent == "coop_shield":
            result = await self.coop_set_human_bubble(
                x=as_float(params["x"]), y=as_float(params["y"]), active=bool(params["active"]), target=target
            )
        elif intent == "chaos":
            result = await self.qa_chaos_swarm(cursor_count=as_int(params["cursor_count"]), target=target)
        elif intent == "layout_audit":
            result = await self.cdp_layout_audit(highlight=bool(params["highlight"]))
        elif intent == "fork":
            if not self.slots:
                await self.init_pool(count=3, target=target)
            result = await self.swarm_fork(branches=as_dict_list(params["branches"]), target=target)
        elif intent == "policy_lock":
            result = self.set_policy(block_destructive=bool(params["block_destructive"]))
        elif intent == "reflex":
            result = await self.reflex_manage(action=str(params["action"]), target=target)
        elif intent == "a11y_audit":
            result = await self.cdp_a11y_audit(highlight=bool(params.get("highlight", True)))
        elif intent == "auto_heal":
            result = await self.cdp_hotfix_preview(hotfix_id="voice-heal", css="button{min-height:28px;}")
        elif intent == "sketch":
            result = self.blackboard_sketch(action=str(params.get("action", "get")))
        elif intent == "matrix":
            result = await self.swarm_matrix(realities=as_dict_list(params.get("realities", [])), target=target)
        elif intent == "checkpoint":
            result = await self.cdp_state_checkpoint(action=str(params.get("action", "list")), name="latest")
        elif intent == "fault":
            result = await self.cdp_network_fault(action=str(params.get("action", "list")))
        elif intent == "playbook":
            result = await self.playbook_manage(action=str(params.get("action", "list")), target=target)
        elif intent == "native":
            result = self.native_engine_status(run_bench=bool(params.get("run_bench", False)))
        elif intent == "physics":
            result = await self.swarm_physics_plan(targets=as_dict_list(params.get("targets", [])), apply=False, target=target)
        elif intent == "vision":
            result = self.native_engine_status(run_bench=True)
        elif intent == "dag":
            result = dict(self._last_dag) if self._last_dag else {"waves": [], "note": "Pass nodes to swarm_plan_dag"}
        elif intent == "memory":
            result = self.memory_manage(action="list")
        elif intent == "overlay":
            result = self.overlay_render_frame(width=640, height=360, include_png_b64=False)
        else:
            result = self.status()
        self.tracer.record("swarm_command", {"utterance": utterance, "intent": intent})
        out: dict[str, object] = {"intent": intent, "parsed": parsed, "result": result}
        if cascade_mode:
            out["cascade_mode"] = True
            out["cascade"] = self.handle_cascade_status({"cascade_mode": True, "utterance": utterance})
        return out

    async def swarm_plan_dag(
        self,
        nodes: list[dict[str, object]],
        title: str = "Swarm DAG",
        execute: bool = True,
        sketch: bool = True,
        target: TargetWindow | None = None,
        pause_wait_s: float = 15.0,
    ) -> dict[str, object]:
        """Layer a task DAG into parallel topological waves, execute across cursors, and sketch it."""
        waves = plan_dag_waves(nodes)
        resolved = self._resolve_target(target)
        cursor_ids = list(self.slots.keys())
        node_results: dict[str, dict[str, object]] = {}
        paused_stopped = False

        if execute:
            if not cursor_ids:
                raise RuntimeError("Cursor pool is empty — call pool_init first")
            for wi, wave in enumerate(waves):
                if self.paused:
                    resumed = await self._wait_if_paused(timeout_s=float(pause_wait_s))
                    if not resumed:
                        paused_stopped = True
                        break
                async def _run_node(
                    idx: int,
                    node: dict[str, object],
                    _wi: int = wi,
                ) -> tuple[str, dict[str, object]]:
                    nid = str(node["id"])
                    cid = str(node.get("cursor_id") or cursor_ids[idx % len(cursor_ids)])
                    t0 = time.monotonic()
                    try:
                        if isinstance((raw_act := node.get("action")), dict):
                            act = {**raw_act, "cursor_id": cid}
                            out = await self._dispatch_action(act, resolved)
                        else:
                            step = await self.swarm_step(
                                goals=[{"cursor_id": cid, "goal": str(node.get("goal") or node.get("label") or nid)}],
                                target=resolved,
                                step_index=_wi,
                            )
                            out = as_dict_list(step["results"])[0]
                        dt = round((time.monotonic() - t0) * 1000.0, 2)
                        self.blackboard.publish(f"dag:{nid}", out.get("status", "ok"), publisher=cid)
                        self.memory.record("dag", nid, success=True, latency_ms=dt, note=title)
                        return nid, {"ok": True, "cursor_id": cid, "wave": _wi + 1, "elapsed_ms": dt, "output": out}
                    except Exception as exc:
                        dt = round((time.monotonic() - t0) * 1000.0, 2)
                        self.memory.record("dag", nid, success=False, latency_ms=dt, note=str(exc))
                        return nid, {"ok": False, "cursor_id": cid, "wave": _wi + 1, "elapsed_ms": dt, "error": str(exc)}

                wave_out = await asyncio.gather(*(_run_node(i, n) for i, n in enumerate(wave)))
                for nid, nres in wave_out:
                    node_results[nid] = nres

        sketch_snap = None
        if sketch:
            sk = dag_to_sketch(title, waves, node_results)
            sketch_snap = self.blackboard_sketch(
                action="draw",
                title=sk["title"],
                nodes=sk["nodes"],
                edges=sk["edges"],
                callouts=sk["callouts"],
            )

        summary = {
            "title": title,
            "node_count": sum(len(w) for w in waves),
            "wave_count": len(waves),
            "executed": bool(execute),
            "paused_stopped": paused_stopped,
            "waves": [[n["id"] for n in w] for w in waves],
            "results": node_results,
            "sketch": sketch_snap,
        }
        self._last_dag = summary
        self.event_bus.publish(
            "swarm_dag",
            {"title": title, "wave_count": len(waves), "node_count": summary["node_count"]},
        )
        return summary

    def memory_manage(
        self,
        action: str = "list",
        domain: str | None = None,
        key: str | None = None,
        success: bool = True,
        latency_ms: float = 0.0,
        selector: str | None = None,
        note: str = "",
    ) -> dict[str, object]:
        """Record, query, list, or clear persistent episodic SwarmMemory entries."""
        if action == "list":
            return self.memory.snapshot()
        if action == "query":
            if not domain:
                raise ValueError("memory_manage query requires 'domain'")
            return self.memory.query(domain, key=key)
        if action == "record":
            if not domain or not key:
                raise ValueError("memory_manage record requires 'domain' and 'key'")
            entry = self.memory.record(
                domain=domain,
                key=key,
                success=success,
                latency_ms=latency_ms,
                selector=selector,
                note=note,
            )
            self.event_bus.publish("memory_update", {"domain": domain, "key": key, "success_rate": entry["success_rate"]})
            return {"recorded": True, "entry": entry}
        if action == "clear":
            return self.memory.clear(domain=domain)
        raise ValueError(f"Unsupported memory_manage action: {action!r} (expected record|query|list|clear)")
