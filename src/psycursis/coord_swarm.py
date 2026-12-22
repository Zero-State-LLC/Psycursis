"""Swarm orchestration, Jev loop, fork/relay, reflex, DAG, memory, and mesh mixin."""

from __future__ import annotations

import asyncio
import time
from typing import TYPE_CHECKING, Any

from .backends.cdp import CdpMultiPointerBackend
from .conductor import parse_swarm_command
from .fleet import plan_fleet_allocation
from .jev import build_legal_action_table
from .models import CursorSlot, RegionBounds, TargetWindow
from .singularity import dag_to_sketch, plan_dag_waves
from .swarm_ops import HumanBubble, deflect_point
from .windows import compute_facing_portal_points


class CoordinatorSwarmMixin:
    """High-level multi-cursor swarm orchestration mixed into MultiCursorCoordinator."""

    if TYPE_CHECKING:
        def __getattr__(self, name: str) -> Any: ...

    async def swarm_step(
        self,
        goals: list[dict[str, Any]],
        confidence_threshold: float | None = None,
        allow_destructive: bool = False,
        allowed_hosts: list[str] | None = None,
        target: TargetWindow | None = None,
        step_index: int = 0,
    ) -> dict[str, Any]:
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

        async def _step_one(idx: int, spec: dict[str, Any]) -> dict[str, Any]:
            cursor_ids = list(self.slots.keys())
            cid = str(spec.get("cursor_id") or cursor_ids[idx % len(cursor_ids)])
            slot = self._resolve_slot(cid)
            goal = str(spec["goal"])
            lease = self.leases.get(slot.cursor_id)
            pane = spec.get("pane") or (lease.pane if lease else slot.pane)
            bounds = RegionBounds.from_dict(spec.get("bounds")) or (lease.bounds if lease else None)
            preset_values = spec.get("preset_values")
            cdp = self._cdp_for_cursor(slot, resolved)
            scroll_info: dict[str, Any] | None = None
            page_excerpt: str | None = None
            page_url = ""

            if cdp is not None:
                snap = await cdp.snapshot_dom(
                    max_elements=int(spec.get("max_elements", self.tuning.max_elements_per_snapshot)),
                    ttl_ms=self.tuning.snapshot_ttl_ms,
                )
                elements = list(snap.get("elements", []))
                scroll_info = snap.get("scroll") if isinstance(snap.get("scroll"), dict) else None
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
                snap = await self.window_state(
                    cursor_id=slot.cursor_id, target=resolved, include_screenshot=False
                )
                elements = list(snap.get("elements", []))
                state_summary = f"window={resolved.window_key()} pane={pane or 'all'}"

            actions = build_legal_action_table(
                elements=elements,
                goal=goal,
                pane=pane,
                bounds=bounds,
                preset_values=preset_values,
                scroll_info=scroll_info,
                allowed_hosts=effective_hosts,
                max_actions=int(spec.get("max_actions", self.tuning.max_actions_per_cursor)),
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

            exec_result: dict[str, Any] | None = None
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
            else:
                self._escalations.pop(slot.cursor_id, None)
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

        results = list(await asyncio.gather(*(_step_one(i, g) for i, g in enumerate(goals))))
        elapsed_ms = round((time.monotonic() - t0) * 1000.0, 2)
        s1_count = sum(1 for r in results if r["status"] in {"acted", "done"})
        esc_count = sum(1 for r in results if r["status"] == "escalated")
        avg_lat = round(
            sum(r["decision"]["latency_ms"] for r in results) / max(len(results), 1), 2
        )
        hz = round(len(results) / max(elapsed_ms / 1000.0, 0.001), 2)
        ticker = [
            f"{r['label']} -> {r['decision']['chosen_id']} [{r['decision']['confidence']:.2f}] {r['status'].upper()}"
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

        return {
            "step_index": step_index,
            "provider": self.jev_client.active_provider(),
            "elapsed_ms": elapsed_ms,
            "hz": hz,
            "system1_actions": s1_count,
            "escalations": esc_count,
            "avg_jev_latency_ms": avg_lat,
            "results": results,
        }

    async def swarm_run(
        self,
        goals: list[dict[str, Any]],
        max_steps: int = 6,
        confidence_threshold: float = 0.65,
        allow_destructive: bool = False,
        allowed_hosts: list[str] | None = None,
        target: TargetWindow | None = None,
        pause_wait_s: float = 15.0,
    ) -> dict[str, Any]:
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
        histories: dict[str, list[str]] = {g["cursor_id"]: [] for g in active}
        last_signature: dict[str, tuple[str, str]] = {}
        stuck_counts: dict[str, int] = {}
        completed: list[str] = []
        escalated: list[str] = []
        timeline: list[dict[str, Any]] = []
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
                {**g, "action_history": list(histories.get(g["cursor_id"], []))}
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
            total_actions += len(step_res["results"])
            s1_total += step_res["system1_actions"]
            esc_total += step_res["escalations"]
            latencies.extend(r["decision"]["latency_ms"] for r in step_res["results"])

            next_active: list[dict[str, Any]] = []
            for spec, res in zip(active, step_res["results"]):
                cid = res["cursor_id"]
                chosen_id = res["decision"]["chosen_id"]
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
                        res["decision"]["escalated"] = True
                        res["decision"]["escalation_reason"] = (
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
        override_action: dict[str, Any] | None = None,
        reason: str | None = None,
        target: TargetWindow | None = None,
    ) -> dict[str, Any]:
        """Resolve an ESC-paused cursor via approve, override, or abort."""
        if decision not in {"approve", "override", "abort"}:
            raise ValueError(
                f"Invalid swarm_resume decision {decision!r} (expected approve|override|abort)"
            )
        slot = self._resolve_slot(cursor_id)
        resolved = self._resolve_target(target)
        pending = self._escalations.pop(slot.cursor_id, None)
        exec_result: dict[str, Any] | None = None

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
            except Exception:
                pass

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
        branches: list[dict[str, Any]],
        collapse_on_win: bool = True,
        confidence_threshold: float = 0.65,
        target: TargetWindow | None = None,
    ) -> dict[str, Any]:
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
        step_res = await self.swarm_step(
            goals=goals,
            confidence_threshold=confidence_threshold,
            target=resolved,
        )
        branch_results: list[dict[str, Any]] = []
        for idx, res in enumerate(step_res["results"]):
            status = str(res.get("status", ""))
            conf = float((res.get("decision") or {}).get("confidence", 0.0))
            rank_score = (2.0 if status == "done" else (1.0 if status == "acted" else 0.0)) + conf
            branch_results.append(
                {
                    "branch_index": idx,
                    "cursor_id": res["cursor_id"],
                    "label": res["label"],
                    "goal": res["goal"],
                    "status": status,
                    "confidence": conf,
                    "rank_score": round(rank_score, 4),
                    "result": res,
                }
            )
        ranked = sorted(branch_results, key=lambda b: b["rank_score"], reverse=True)
        winner = ranked[0]
        collapsed_count = 0
        if collapse_on_win:
            for item in ranked[1:]:
                item["collapsed"] = True
                collapsed_count += 1
        outcome = {
            "winner": winner,
            "winning_cursor": winner["cursor_id"],
            "collapsed_count": collapsed_count,
            "elapsed_ms": round((time.monotonic() - t0) * 1000.0, 2),
            "branches": ranked,
        }
        self.tracer.record(
            "swarm_fork",
            {
                "winning_cursor": winner["cursor_id"],
                "branch_count": len(ranked),
                "collapsed_count": collapsed_count,
            },
        )
        self.event_bus.publish(
            "swarm_fork",
            {
                "winning_cursor": winner["cursor_id"],
                "branch_count": len(ranked),
                "collapsed_count": collapsed_count,
                "elapsed_ms": outcome["elapsed_ms"],
            },
        )
        return outcome

    async def swarm_relay(
        self,
        stages: list[dict[str, Any]],
        target: TargetWindow | None = None,
    ) -> dict[str, Any]:
        """Run a producer->consumer relay pipeline passing values via the Swarm Blackboard."""
        if not self.slots:
            raise RuntimeError("Cursor pool is empty — call pool_init first")
        if not stages:
            raise ValueError("stages must contain at least one stage")
        resolved = self._resolve_target(target)
        cursor_ids = list(self.slots.keys())
        handoffs: list[dict[str, Any]] = []
        results: list[dict[str, Any]] = []
        prev_slot: CursorSlot | None = None

        for idx, stage in enumerate(stages):
            cid = str(stage.get("cursor_id") or cursor_ids[idx % len(cursor_ids)])
            slot = self._resolve_slot(cid)
            bb_keys = self.blackboard.snapshot()["keys"]

            def _interp(val: Any) -> Any:
                if not isinstance(val, str):
                    return val
                out = val
                for k, v in bb_keys.items():
                    out = out.replace("{" + k + "}", str(v))
                return out

            stage_res: dict[str, Any]
            if stage.get("action") == "extract":
                stage_res = await self.cdp_extract(
                    cursor_id=slot.cursor_id,
                    mode=str(stage.get("mode", "text")),
                    max_chars=int(stage.get("max_chars", 600)),
                )
                extracted_val = stage_res.get("text") if isinstance(stage_res, dict) else str(stage_res)
            elif stage.get("action") == "type":
                text_val = str(_interp(stage.get("text", "")))
                stage_res = await self.type_text(
                    slot.cursor_id,
                    text=text_val,
                    element_token=stage.get("element_token"),
                    ref=stage.get("ref"),
                    x=float(stage["x"]) if stage.get("x") is not None else None,
                    y=float(stage["y"]) if stage.get("y") is not None else None,
                    target=resolved,
                )
                extracted_val = text_val
            elif stage.get("action") == "click":
                stage_res = await self.click(
                    slot.cursor_id,
                    x=float(stage["x"]) if stage.get("x") is not None else None,
                    y=float(stage["y"]) if stage.get("y") is not None else None,
                    element_token=stage.get("element_token"),
                    ref=stage.get("ref"),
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
                stage_res = step["results"][0]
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
                        except Exception:
                            pass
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
    ) -> dict[str, Any]:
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
        return {
            **self.human_bubble.to_dict(),
            "deflected_sample": {"x": sample_x, "y": sample_y},
        }

    async def reflex_manage(
        self,
        action: str,
        name: str | None = None,
        steps: list[dict[str, Any]] | None = None,
        fallback_to_jev: bool = True,
        target: TargetWindow | None = None,
    ) -> dict[str, Any]:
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
            results: list[dict[str, Any]] = []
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
                        except Exception:
                            pass
                    self_healed += 1
                    reflex.self_heals += 1
                    heal = await self.swarm_step(
                        goals=[{"cursor_id": spec["cursor_id"], "goal": f"Recover failed step: {exc}"}],
                        target=resolved,
                        step_index=idx,
                    )
                    results.append({"step": idx, "mode": "jev_self_heal", "error": str(exc), "result": heal["results"][0]})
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
    ) -> dict[str, Any]:
        """Parse and execute a natural-language voice or text command."""
        parsed = parse_swarm_command(utterance, x=x, y=y)
        intent = parsed["intent"]
        params = parsed["params"]
        if intent == "preset":
            result: dict[str, Any] = self.set_tuning(preset=params["preset"])
        elif intent == "coop_shield":
            result = await self.coop_set_human_bubble(
                x=params["x"], y=params["y"], active=params["active"], target=target
            )
        elif intent == "chaos":
            result = await self.qa_chaos_swarm(cursor_count=params["cursor_count"], target=target)
        elif intent == "layout_audit":
            result = await self.cdp_layout_audit(highlight=params["highlight"])
        elif intent == "fork":
            if not self.slots:
                await self.init_pool(count=3, target=target)
            result = await self.swarm_fork(branches=params["branches"], target=target)
        elif intent == "policy_lock":
            result = self.set_policy(block_destructive=params["block_destructive"])
        elif intent == "reflex":
            result = await self.reflex_manage(action=params["action"], target=target)
        elif intent == "a11y_audit":
            result = await self.cdp_a11y_audit(highlight=bool(params.get("highlight", True)))
        elif intent == "auto_heal":
            result = await self.cdp_hotfix_preview(hotfix_id="voice-heal", css="button{min-height:28px;}")
        elif intent == "sketch":
            result = self.blackboard_sketch(action=str(params.get("action", "get")))
        elif intent == "matrix":
            result = await self.swarm_matrix(realities=list(params.get("realities", [])), target=target)
        elif intent == "checkpoint":
            result = await self.cdp_state_checkpoint(action=str(params.get("action", "list")), name="latest")
        elif intent == "fault":
            result = await self.cdp_network_fault(action=str(params.get("action", "list")))
        elif intent == "playbook":
            result = await self.playbook_manage(action=str(params.get("action", "list")), target=target)
        elif intent == "native":
            result = self.native_engine_status(run_bench=bool(params.get("run_bench", False)))
        elif intent == "physics":
            result = await self.swarm_physics_plan(targets=list(params.get("targets", [])), apply=False, target=target)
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
        return {"intent": intent, "parsed": parsed, "result": result}

    async def portal_teleport(
        self,
        source_cursor_id: str,
        dest_cursor_id: str,
        key: str,
        value: Any = None,
        payload_type: str = "auto",
        channel: str | None = None,
        dest_node: str | None = None,
        pull_channel: bool = False,
        extract_mode: str | None = None,
        paste_dest: bool = False,
        dest_ref: str | None = None,
        target: TargetWindow | None = None,
    ) -> dict[str, Any]:
        """Open a wormhole between cursors, windows, or fleet nodes and teleport typed payloads."""
        src = self._resolve_slot(source_cursor_id)
        dst = self._resolve_slot(dest_cursor_id)
        resolved = self._resolve_target(target)
        src_cdp = self._cdp_for_cursor(src, resolved)
        dst_cdp = self._cdp_for_cursor(dst, resolved)
        ch_id = str(channel or f"{src.cursor_id}->{dest_node or dst.cursor_id}")
        ptype = str(payload_type or "auto").lower()

        if pull_channel:
            pulled = self.wormholes.pull(ch_id, consumer=dst.cursor_id, limit=1)
            payload_val = pulled[0]["value"] if pulled else value
            if pulled and ptype == "auto":
                ptype = str(pulled[0].get("payload_type") or "auto")
        else:
            payload_val = value

        if ptype == "session" and payload_val is None and src_cdp is not None:
            payload_val = await src_cdp.export_session_state()
        elif payload_val is None and extract_mode:
            extracted = await self.cdp_extract(cursor_id=src.cursor_id, mode=extract_mode, max_chars=400)
            payload_val = extracted.get("text") if isinstance(extracted, dict) else extracted

        wh_pkt = self.wormholes.push(
            ch_id, key, payload_val, payload_type=ptype,
            source=src.cursor_id, dest=dst.cursor_id, dest_node=dest_node,
        )
        ptype = str(wh_pkt["payload_type"])
        entry = self.blackboard.publish(key, wh_pkt["preview"], publisher=src.cursor_id)

        # Compute edge-facing portal points when source & dest live in separate OS windows.
        sx, sy = float(src.x or 180.0), float(src.y or 180.0)
        dx, dy = float(dst.x or 600.0), float(dst.y or 300.0)
        sm = self.cdp_pool.window_meta_for_cursor(src.cursor_id)
        dm = self.cdp_pool.window_meta_for_cursor(dst.cursor_id)
        if (
            sm.get("bounds")
            and dm.get("bounds")
            and sm.get("window_id") != dm.get("window_id")
            and not dest_node
        ):
            (sx, sy), (dx, dy) = compute_facing_portal_points(sm["bounds"], dm["bounds"])

        wh_stats = self.wormholes.stats(active_cursors=len(self.slots))
        if src_cdp is not None:
            try:
                await src_cdp.open_portal(sx, sy, "out", f"OUT:{key}", "#a78bfa")
                await src_cdp.set_wormhole_nexus(
                    True, sx, sy, {"label": f"WH:{ch_id}", "packets": wh_stats["packets_transferred"], "links": wh_stats["active_links"]}
                )
            except Exception:
                pass

        relay_result: dict[str, Any] | None = None
        session_imported: dict[str, Any] | None = None
        pasted = False
        paste_res: dict[str, Any] | None = None

        if dest_node:
            relay_result = await self.mesh.relay_wormhole(
                dest_node=str(dest_node), key=str(key), value=payload_val, payload_type=ptype,
                source_cursor_id=src.cursor_id, dest_cursor_id=dst.cursor_id,
                channel=ch_id, paste_dest=paste_dest, dest_ref=dest_ref,
            )
        else:
            if dst_cdp is not None:
                try:
                    await dst_cdp.open_portal(dx, dy, "in", f"IN:{key}", "#22d3ee")
                    if src_cdp is dst_cdp:
                        await dst_cdp.wormhole_pulse(sx, sy, dx, dy, label=f"WH:{key}", color="#a78bfa")
                except Exception:
                    pass
            if ptype == "session" and isinstance(payload_val, dict) and dst_cdp is not None:
                session_imported = await dst_cdp.import_session_state(payload_val)
            elif ptype == "form_map" and paste_dest and isinstance(payload_val, dict):
                fields = [
                    {"cursor_id": dst.cursor_id, "ref": str(k), "value": str(v)}
                    for k, v in payload_val.items()
                ]
                paste_res = await self.fill_form_parallel(fields, target=resolved)
                pasted = True
            elif paste_dest:
                paste_res = await self.type_text(
                    dst.cursor_id, text=str(payload_val if payload_val is not None else entry["value"]),
                    ref=dest_ref, target=resolved,
                )
                pasted = True

        outcome = {
            "teleported": True,
            "key": str(key),
            "channel": ch_id,
            "payload_type": ptype,
            "source_cursor_id": src.cursor_id,
            "dest_cursor_id": dst.cursor_id,
            "dest_node": dest_node,
            "value": wh_pkt["preview"],
            "bytes": wh_pkt["bytes"],
            "session_imported": session_imported,
            "relay_result": relay_result,
            "pasted": pasted,
            "paste_result": paste_res,
            "wormhole_stats": wh_stats,
        }
        self.tracer.record("portal_teleport", outcome)
        self.event_bus.publish(
            "portal_teleport",
            {"key": str(key), "channel": ch_id, "payload_type": ptype, "dest_node": dest_node,
             "source_cursor_id": src.cursor_id, "dest_cursor_id": dst.cursor_id},
        )
        return outcome

    async def mesh_dispatch(
        self,
        action: str,
        name: str | None = None,
        url: str | None = None,
        auth_token: str | None = None,
        weight: int = 1,
        max_browsers: int = 10,
        tags: list[str] | None = None,
        strategy: str = "capacity",
        retry_failover: bool = True,
        required_tag: str | None = None,
        tool_name: str | None = None,
        calls: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """Manage or fan out authenticated capacity-weighted calls across FleetMesh."""
        if action == "register":
            if not name or not url:
                raise ValueError("mesh_dispatch register requires 'name' and 'url'")
            node = self.mesh.register_node(
                name, url, weight=weight, auth_token=auth_token,
                max_browsers=max_browsers, tags=tags,
            )
            return {"registered": True, "node": node}
        if action == "remove":
            if not name:
                raise ValueError("mesh_dispatch remove requires 'name'")
            return {"removed": self.mesh.remove_node(name), "name": name}
        if action == "list":
            nodes = self.mesh.list_nodes()
            return {"count": len(nodes), "nodes": nodes}
        if action == "health":
            return await self.mesh.health_check()
        if action == "dispatch":
            if not tool_name:
                raise ValueError("mesh_dispatch dispatch requires 'tool_name'")
            return await self.mesh.dispatch_tool(
                tool_name, arguments_list=calls, strategy=strategy,
                retry_failover=retry_failover, required_tag=required_tag,
            )
        raise ValueError(f"Unsupported mesh_dispatch action: {action!r}")

    async def fleet_manage(
        self,
        action: str = "status",
        count: int | None = None,
        isolation: str = "context",
        contexts_per_browser: int = 5,
        headless: bool = True,
        base_url: str = "about:blank",
        name: str | None = None,
        url: str | None = None,
        auth_token: str | None = None,
        weight: int = 1,
        max_browsers: int = 10,
        tags: list[str] | None = None,
        tool_name: str | None = None,
        calls: list[dict[str, Any]] | None = None,
        urls: list[str] | None = None,
        strategy: str = "capacity",
        retry_failover: bool = True,
    ) -> dict[str, Any]:
        """Provision, scale, health-check, and fan out across 20-30+ browsers on 1..N machines."""
        act = str(action or "status").strip().lower()
        if act == "status":
            return {
                "local_fleet": self.local_fleet.status(),
                "nodes": self.mesh.list_nodes(),
                "wormholes": self.wormholes.stats(active_cursors=len(self.slots)),
            }
        if act == "spawn_local":
            return await self.local_fleet.spawn(
                count=int(count or 4), isolation=isolation,
                contexts_per_browser=int(contexts_per_browser),
                headless=bool(headless), base_url=base_url,
            )
        if act == "scale_local":
            return await self.local_fleet.scale(
                count=int(count if count is not None else 0), isolation=isolation,
                contexts_per_browser=int(contexts_per_browser),
                headless=bool(headless), base_url=base_url,
            )
        if act == "shutdown_local":
            return await self.local_fleet.shutdown_all()
        if act == "register_node":
            if not name or not url:
                raise ValueError("fleet_manage register_node requires 'name' and 'url'")
            node = self.mesh.register_node(
                name, url, weight=weight, auth_token=auth_token,
                max_browsers=max_browsers, tags=tags,
            )
            return {"registered": True, "node": node}
        if act == "remove_node":
            if not name:
                raise ValueError("fleet_manage remove_node requires 'name'")
            return {"removed": self.mesh.remove_node(name), "name": name}
        if act == "health":
            return await self.mesh.health_check()
        if act == "provision_fleet":
            nodes = self.mesh.list_nodes()
            total = max(1, int(count or 20))
            if not nodes:
                return await self.local_fleet.spawn(
                    count=total, isolation=isolation,
                    contexts_per_browser=int(contexts_per_browser),
                    headless=bool(headless), base_url=base_url,
                )
            alloc = plan_fleet_allocation(total, nodes)
            dispatch_res = await self.mesh.dispatch_tool(
                "fleet_manage",
                arguments_list=[
                    {"action": "spawn_local", "count": alloc[n["name"]],
                     "isolation": isolation, "contexts_per_browser": int(contexts_per_browser),
                     "headless": bool(headless), "base_url": base_url}
                    for n in nodes if alloc.get(n["name"], 0) > 0
                ],
                strategy="round_robin",
                retry_failover=False,
            )
            return {"requested_browsers": total, "allocation": alloc, "dispatch": dispatch_res}
        if act == "fanout":
            tname = tool_name or ("cdp_navigate" if urls else "pool_status")
            arg_list: list[dict[str, Any]] = (
                calls if calls is not None else ([{"url": u} for u in urls] if urls else [{}])
            )
            return await self.mesh.dispatch_tool(
                tname, arguments_list=arg_list, strategy=strategy, retry_failover=retry_failover
            )
        raise ValueError(f"Unsupported fleet_manage action: {action!r}")

    async def swarm_plan_dag(
        self,
        nodes: list[dict[str, Any]],
        title: str = "Swarm DAG",
        execute: bool = True,
        sketch: bool = True,
        target: TargetWindow | None = None,
        pause_wait_s: float = 15.0,
    ) -> dict[str, Any]:
        """Layer a task DAG into parallel topological waves, execute across cursors, and sketch it."""
        waves = plan_dag_waves(nodes)
        resolved = self._resolve_target(target)
        cursor_ids = list(self.slots.keys())
        node_results: dict[str, dict[str, Any]] = {}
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
                async def _run_node(idx: int, node: dict[str, Any]) -> tuple[str, dict[str, Any]]:
                    nid = str(node["id"])
                    cid = str(node.get("cursor_id") or cursor_ids[idx % len(cursor_ids)])
                    t0 = time.monotonic()
                    try:
                        if isinstance(node.get("action"), dict):
                            act = {**node["action"], "cursor_id": cid}
                            out = await self._dispatch_action(act, resolved)
                        else:
                            step = await self.swarm_step(
                                goals=[{"cursor_id": cid, "goal": str(node.get("goal") or node.get("label") or nid)}],
                                target=resolved,
                                step_index=wi,
                            )
                            out = step["results"][0]
                        dt = round((time.monotonic() - t0) * 1000.0, 2)
                        self.blackboard.publish(f"dag:{nid}", out.get("status", "ok"), publisher=cid)
                        self.memory.record("dag", nid, success=True, latency_ms=dt, note=title)
                        return nid, {"ok": True, "cursor_id": cid, "wave": wi + 1, "elapsed_ms": dt, "output": out}
                    except Exception as exc:
                        dt = round((time.monotonic() - t0) * 1000.0, 2)
                        self.memory.record("dag", nid, success=False, latency_ms=dt, note=str(exc))
                        return nid, {"ok": False, "cursor_id": cid, "wave": wi + 1, "elapsed_ms": dt, "error": str(exc)}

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
    ) -> dict[str, Any]:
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
