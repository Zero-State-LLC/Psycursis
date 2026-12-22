"""Swarm orchestration, Jev loop, QA/chaos, playbooks, DAG, and matrix diff mixin."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import time
from typing import Any

from .backends.cdp import CdpMultiPointerBackend
from .conductor import compare_ghost_traces, parse_swarm_command
from .healer import compile_trace_to_playbook
from .jev import build_legal_action_table
from .models import BackendTier, CursorSlot, DragSpec, RegionBounds, TargetWindow
from .native_bridge import ssim_diff as native_ssim_diff
from .orbital import compute_matrix_diff
from .policy import redact_sensitive_data
from .singularity import dag_to_sketch, plan_dag_waves
from .swarm_ops import HumanBubble, build_chaos_reproducer, deflect_point
from .tuning import recommend_tuning


class CoordinatorSwarmMixin:
    """High-level multi-cursor swarm orchestration mixed into MultiCursorCoordinator."""

    async def course_benchmark(
        self,
        cdp_url: str | None = None,
        preset: str | None = None,
        target: TargetWindow | None = None,
    ) -> dict[str, Any]:
        """Run a 6-stage scored benchmark suite measuring speed, coalescing, leases, and safety."""
        if preset is not None:
            self.set_tuning(preset=preset)
        resolved = self._resolve_target(target)
        if cdp_url:
            resolved = TargetWindow(cdp_url=cdp_url)
            if self.cdp_backend is None or not self.cdp_backend.is_available():
                await self.init_pool(
                    count=max(len(self.slots), 6),
                    target=resolved,
                    cdp_url=cdp_url,
                    cdp_mode="hybrid",
                )
        elif len(self.slots) < 6:
            await self.init_pool(count=6, target=resolved)

        stages: list[dict[str, Any]] = []
        suite_t0 = time.monotonic()

        # Stage 1: Snapshot coalescing
        t0 = time.monotonic()
        if self._cdp_active_for(resolved) and self.cdp_backend is not None:
            before_evals = self.cdp_backend.snapshot_eval_count
            await asyncio.gather(
                *(
                    self.cdp_backend.snapshot_dom(
                        max_elements=self.tuning.max_elements_per_snapshot,
                        ttl_ms=self.tuning.snapshot_ttl_ms,
                    )
                    for _ in range(6)
                )
            )
            eval_delta = self.cdp_backend.snapshot_eval_count - before_evals
            snap_passed = eval_delta <= 2
            snap_details = {"requests": 6, "snapshot_eval_count": eval_delta, "ttl_ms": self.tuning.snapshot_ttl_ms}
        else:
            await asyncio.gather(*(self.window_state(target=resolved) for _ in range(6)))
            snap_passed = True
            snap_details = {"requests": 6, "snapshot_eval_count": 0, "mode": "native_or_mock"}
        stages.append(
            {
                "stage": "snapshot_coalescing",
                "passed": snap_passed,
                "duration_ms": round((time.monotonic() - t0) * 1000.0, 2),
                "details": snap_details,
            }
        )

        # Stage 2: Parallel form fill (4 fields)
        t0 = time.monotonic()
        try:
            if self._cdp_active_for(resolved):
                fill_res = await self.fill_form_parallel(
                    [{"x": 100 + i * 20, "y": 100, "value": f"v{i}"} for i in range(4)],
                    target=resolved,
                    observe=True,
                )
            else:
                fill_res = await self.fill_form_parallel(
                    [{"element_token": f"el_{i}", "value": f"v{i}"} for i in range(4)],
                    target=resolved,
                    observe=True,
                )
            fill_passed = fill_res.get("count") == 4
            fill_details = {"count": fill_res.get("count"), "observed": fill_res.get("observation") is not None}
        except Exception as exc:
            fill_passed = False
            fill_details = {"error": str(exc)}
        stages.append(
            {
                "stage": "parallel_form_fill",
                "passed": fill_passed,
                "duration_ms": round((time.monotonic() - t0) * 1000.0, 2),
                "details": fill_details,
            }
        )

        # Stage 3: Parallel multi-drag (4 cursors)
        t0 = time.monotonic()
        try:
            drags = [
                DragSpec(
                    cursor_id=f"c{i + 1}",
                    from_x=100 + i * 40,
                    from_y=120,
                    to_x=220 + i * 40,
                    to_y=180,
                    steps=self.tuning.drag_steps,
                    duration_ms=self.tuning.drag_duration_ms,
                )
                for i in range(4)
            ]
            drag_res = await self.parallel_drag(drags, target=resolved)
            drag_passed = True
            drag_details = {"execution_mode": drag_res.get("execution_mode"), "contacts": 4}
        except Exception as exc:
            drag_passed = False
            drag_details = {"error": str(exc)}
        stages.append(
            {
                "stage": "parallel_multi_drag",
                "passed": drag_passed,
                "duration_ms": round((time.monotonic() - t0) * 1000.0, 2),
                "details": drag_details,
            }
        )

        # Stage 4: Lease isolation
        t0 = time.monotonic()
        lease_passed = False
        lease_details: dict[str, Any] = {}
        try:
            self.lease_cursor(
                cursor_id="c1",
                owner="bench-a",
                pane="bench-left",
                bounds=RegionBounds(0, 0, 200, 200),
                target=resolved,
            )
            blocked = False
            try:
                self.lease_cursor(
                    cursor_id="c2",
                    owner="bench-b",
                    pane="bench-left",
                    target=resolved,
                )
            except ValueError:
                blocked = True
            self.release_cursor(owner="bench-a")
            lease_passed = blocked
            lease_details = {"collision_blocked": blocked}
        except Exception as exc:
            lease_details = {"error": str(exc)}
        stages.append(
            {
                "stage": "lease_isolation",
                "passed": lease_passed,
                "duration_ms": round((time.monotonic() - t0) * 1000.0, 2),
                "details": lease_details,
            }
        )

        # Stage 5: Destructive action guardrail
        t0 = time.monotonic()
        guard_actions = build_legal_action_table(
            elements=[{"ref": "e_del", "tag": "button", "role": "button", "label": "Delete all data", "x": 10, "y": 10}],
            goal="Delete all data",
        )
        guard_dec = await self.jev_client.decide_action(
            goal="Delete all data",
            state_summary="obstacle course safety gate",
            actions=guard_actions,
            confidence_threshold=0.1,
            allow_destructive=False,
        )
        stages.append(
            {
                "stage": "destructive_guardrail",
                "passed": guard_dec.escalated is True,
                "duration_ms": round((time.monotonic() - t0) * 1000.0, 2),
                "details": {
                    "escalated": guard_dec.escalated,
                    "reason": guard_dec.escalation_reason,
                    "provider": guard_dec.provider,
                },
            }
        )

        # Stage 6: Race harness + Jev verdict
        t0 = time.monotonic()
        qa_res = await self.qa_race_test(
            scenario="simultaneous_click",
            targets=[{"element_token": "btn_checkout"}] if not self._cdp_active_for(resolved) else [{"x": 150, "y": 150}],
            cursor_ids=["c1", "c2", "c3", "c4"],
            iterations=1,
            target=resolved,
            observe=False,
        )
        stages.append(
            {
                "stage": "race_harness",
                "passed": qa_res["error_count"] == 0 and "jev_verdict" in qa_res,
                "duration_ms": round((time.monotonic() - t0) * 1000.0, 2),
                "details": {"error_count": qa_res["error_count"], "jev_verdict": qa_res["jev_verdict"]},
            }
        )

        passed_stages = sum(1 for s in stages if s["passed"])
        total_stages = len(stages)
        total_ms = round((time.monotonic() - suite_t0) * 1000.0, 2)
        scorecard: dict[str, Any] = {
            "passed_stages": passed_stages,
            "total_stages": total_stages,
            "score_pct": round((passed_stages / max(total_stages, 1)) * 100.0, 1),
            "total_ms": total_ms,
            "tuning": self.tuning.to_dict(),
            "stages": stages,
        }
        scorecard["recommendations"] = recommend_tuning(scorecard)
        return scorecard

    async def fill_form_parallel(
        self,
        fields: list[dict[str, Any]],
        target: TargetWindow | None = None,
        observe: bool = False,
    ) -> dict[str, Any]:
        """Fill/toggle multiple form fields in parallel across cursors (auto round-robin)."""
        if not self.slots:
            raise RuntimeError("Cursor pool is empty — call pool_init first")
        resolved = self._resolve_target(target)
        cursor_ids = list(self.slots.keys())
        obs_token = await self._begin_observation(resolved) if observe else None

        async def _fill_one(idx: int, field: dict[str, Any]) -> dict[str, Any]:
            cid = str(field.get("cursor_id") or cursor_ids[idx % len(cursor_ids)])
            slot = self._resolve_slot(cid)
            ref = field.get("ref")
            el_token = field.get("element_token")
            fx = float(field["x"]) if field.get("x") is not None else None
            fy = float(field["y"]) if field.get("y") is not None else None
            owner = field.get("owner")

            if field.get("click"):
                return await self.click(
                    cid, x=fx, y=fy, element_token=el_token, ref=ref, target=resolved, owner=owner
                )

            val = str(field["value"] if "value" in field else field.get("text", ""))
            cdp = self._cdp_for_cursor(slot, resolved)
            if el_token is not None and cdp is None:
                self._check_lease_access(slot, resolved, owner=owner)
                return await self.primary_backend.set_value(slot, resolved, el_token, val)
            return await self.type_text(
                cid,
                text=val,
                element_token=el_token,
                ref=ref,
                x=fx,
                y=fy,
                target=resolved,
                owner=owner,
            )

        results = await asyncio.gather(*(_fill_one(i, f) for i, f in enumerate(fields)))
        out: dict[str, Any] = {"count": len(results), "results": list(results)}
        if observe:
            out["observation"] = await self._end_observation(resolved, obs_token)
        return out

    async def parallel_drag(
        self,
        drags: list[DragSpec],
        target: TargetWindow | None = None,
        preferred_tier: str = "auto",
        observe: bool = False,
    ) -> dict[str, Any]:
        """Execute multiple drag gestures using the best available parallel tier."""
        if not drags:
            return {"execution_mode": "noop", "count": 0, "results": []}

        resolved = self._resolve_target(target)
        pairs = [(self._resolve_slot(spec.cursor_id), spec) for spec in drags]
        for slot, spec in pairs:
            self._check_lease_access(slot, resolved, x=spec.from_x, y=spec.from_y)
            self._check_lease_access(slot, resolved, x=spec.to_x, y=spec.to_y)

        obs_token = await self._begin_observation(resolved) if observe else None
        for slot, _ in pairs:
            slot.active_drag = True
        try:
            outcome: dict[str, Any] | None = None

            # Tier 4: CDP browser / Electron (works across macOS, Windows, Linux)
            if preferred_tier in {"auto", BackendTier.CDP_BROWSER.value}:
                if self._cdp_active_for(resolved):
                    assert self.cdp_backend is not None
                    res = await self.cdp_backend.parallel_drag(pairs, resolved)
                    for slot, spec in pairs:
                        slot.x, slot.y = spec.to_x, spec.to_y
                    outcome = res

            # Tier 2: Linux X11 MPX via cua-driver's parallel_mouse_drag
            if outcome is None and preferred_tier in {"auto", BackendTier.LINUX_MPX.value}:
                if "parallel_mouse_drag" in self.primary_backend.list_tools():
                    try:
                        res = await self.primary_backend.parallel_drag(pairs, resolved)
                        for slot, spec in pairs:
                            slot.x, slot.y = spec.to_x, spec.to_y
                        outcome = {"execution_mode": "x11_mpx", **res}
                    except NotImplementedError:
                        pass

            # Tier 3: OS multi-touch (Windows InjectSyntheticPointerInput / Linux uinput MT)
            if outcome is None and preferred_tier in {
                "auto",
                BackendTier.WINDOWS_TOUCH.value,
                BackendTier.LINUX_UINPUT_TOUCH.value,
                "os_multitouch",
            }:
                if self.touch_backend is not None and self.touch_backend.is_available():
                    res = await self.touch_backend.parallel_drag(pairs, resolved)
                    for slot, spec in pairs:
                        slot.x, slot.y = spec.to_x, spec.to_y
                    outcome = res

            # Fallback: serialize drags under per-window lock and report honestly.
            if outcome is None:
                results = []
                async with self._maybe_lock_window(resolved, force=True):
                    for slot, spec in pairs:
                        res = await self.primary_backend.drag(
                            slot,
                            resolved,
                            spec.from_x,
                            spec.from_y,
                            spec.to_x,
                            spec.to_y,
                            spec.steps,
                            spec.duration_ms,
                            spec.button,
                        )
                        slot.x, slot.y = spec.to_x, spec.to_y
                        results.append(res)
                outcome = {
                    "tier": self.primary_backend.name,
                    "execution_mode": "serialized_fallback",
                    "warning": (
                        "No true parallel drag backend was active for this target; drags were "
                        "serialized sequentially under the per-window lock."
                    ),
                    "count": len(results),
                    "results": results,
                }

            if observe:
                outcome["observation"] = await self._end_observation(resolved, obs_token)
            return outcome
        finally:
            for slot, _ in pairs:
                slot.active_drag = False

    async def qa_race_test(
        self,
        scenario: str,
        targets: list[dict[str, Any]],
        cursor_ids: list[str] | None = None,
        iterations: int = 1,
        target: TargetWindow | None = None,
        observe: bool = True,
    ) -> dict[str, Any]:
        """Fire synchronized concurrent clicks, drags, or form submits to surface UI race bugs."""
        if scenario not in {"simultaneous_click", "competing_drags", "form_storm"}:
            raise ValueError(f"Unsupported qa_race_test scenario: {scenario!r}")
        if not self.slots:
            raise RuntimeError("Cursor pool is empty — call pool_init first")
        if not targets:
            raise ValueError("targets must contain at least one item")

        resolved = self._resolve_target(target)
        cids = (
            [self._resolve_slot(c).cursor_id for c in cursor_ids]
            if cursor_ids
            else list(self.slots.keys())
        )
        total_iters = max(1, int(iterations))
        obs_token = await self._begin_observation(resolved) if observe else None
        t0 = time.monotonic()
        all_results: list[dict[str, Any]] = []
        error_count = 0
        anomalies: list[str] = []

        for it in range(total_iters):
            if scenario == "competing_drags":
                drags = [
                    DragSpec(
                        cursor_id=cids[i % len(cids)],
                        from_x=float(spec["from_x"]),
                        from_y=float(spec["from_y"]),
                        to_x=float(spec["to_x"]),
                        to_y=float(spec["to_y"]),
                        steps=int(spec.get("steps", 6)),
                        duration_ms=int(spec.get("duration_ms", 0)),
                        button=str(spec.get("button", "left")),
                    )
                    for i, spec in enumerate(targets)
                ]
                try:
                    res = await self.parallel_drag(drags, target=resolved, observe=False)
                    all_results.append({"iteration": it, "result": res})
                    if res.get("execution_mode") == "serialized_fallback":
                        anomalies.append(
                            f"iter {it}: parallel drag degraded to serialized_fallback"
                        )
                except Exception as exc:
                    error_count += 1
                    all_results.append({"iteration": it, "error": str(exc)})
                continue

            # Synchronized release barrier (never deadlocks if a coroutine fails before firing).
            release = asyncio.Event()
            ready_count = 0
            total_tasks = max(len(cids), len(targets)) if scenario == "simultaneous_click" else len(targets)

            async def _worker(idx: int) -> dict[str, Any]:
                nonlocal ready_count
                cid = cids[idx % len(cids)]
                spec = targets[idx % len(targets)]
                ready_count += 1
                if ready_count >= total_tasks:
                    release.set()
                await release.wait()
                if scenario == "simultaneous_click":
                    return await self.click(
                        cid,
                        x=float(spec["x"]) if spec.get("x") is not None else None,
                        y=float(spec["y"]) if spec.get("y") is not None else None,
                        element_token=spec.get("element_token"),
                        ref=spec.get("ref"),
                        target=resolved,
                    )
                # form_storm
                if spec.get("click"):
                    return await self.click(
                        cid,
                        x=float(spec["x"]) if spec.get("x") is not None else None,
                        y=float(spec["y"]) if spec.get("y") is not None else None,
                        element_token=spec.get("element_token"),
                        ref=spec.get("ref"),
                        target=resolved,
                    )
                return await self.type_text(
                    cid,
                    text=str(spec.get("value", spec.get("text", f"race-{it}-{idx}"))),
                    element_token=spec.get("element_token"),
                    ref=spec.get("ref"),
                    x=float(spec["x"]) if spec.get("x") is not None else None,
                    y=float(spec["y"]) if spec.get("y") is not None else None,
                    target=resolved,
                )

            batch_res = await asyncio.gather(
                *(_worker(i) for i in range(total_tasks)),
                return_exceptions=True,
            )
            iter_items: list[dict[str, Any]] = []
            for item in batch_res:
                if isinstance(item, Exception):
                    error_count += 1
                    iter_items.append({"error": str(item)})
                else:
                    iter_items.append(item)
            all_results.append({"iteration": it, "results": iter_items})

        duration_ms = round((time.monotonic() - t0) * 1000.0, 2)
        if error_count > 0:
            anomalies.append(f"{error_count} concurrent action(s) raised errors during {scenario}")
        observation = await self._end_observation(resolved, obs_token) if observe else None
        jev_verdict = await self.jev_client.judge_race_anomaly(
            scenario=scenario,
            error_count=error_count,
            observation=observation,
            anomalies=anomalies,
        )
        return {
            "scenario": scenario,
            "cursors_used": len(cids),
            "iterations": total_iters,
            "duration_ms": duration_ms,
            "error_count": error_count,
            "anomalies": anomalies,
            "jev_verdict": jev_verdict,
            "observation": observation,
            "results": all_results,
        }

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

    async def qa_chaos_swarm(
        self,
        url: str | None = None,
        targets: list[dict[str, Any]] | None = None,
        cursor_count: int = 6,
        duration_ms: int = 800,
        network_chaos: bool = False,
        layout_audit: bool = True,
        target: TargetWindow | None = None,
    ) -> dict[str, Any]:
        """Unleash concurrent chaos agents, audit layout + telemetry, and emit a pytest reproducer."""
        resolved = self._resolve_target(target)
        if len(self.slots) < max(2, int(cursor_count)):
            await self.init_pool(count=min(self.max_cursors, max(2, int(cursor_count))), target=resolved)

        if url and self._cdp_active_for(resolved):
            await self.cdp_navigate(url)

        if network_chaos and self._cdp_active_for(resolved) and self.cdp_backend is not None:
            await self.cdp_backend.emulate_network(offline=False, latency_ms=250)

        chaos_targets = targets or [{"element_token": f"chaos_btn_{i}"} for i in range(min(4, len(self.slots)))]
        race_res = await self.qa_race_test(
            scenario="simultaneous_click",
            targets=chaos_targets,
            iterations=1,
            target=resolved,
            observe=True,
        )
        if network_chaos and self._cdp_active_for(resolved) and self.cdp_backend is not None:
            await self.cdp_backend.emulate_network(offline=False, latency_ms=0)

        audit = await self.cdp_layout_audit(highlight=True) if layout_audit else {"overlap_count": 0, "clipped_count": 0}
        findings: dict[str, Any] = {
            "url": url or resolved.cdp_url,
            "cursors_used": len(self.slots),
            "duration_ms": duration_ms,
            "error_count": race_res["error_count"],
            "anomalies": race_res["anomalies"],
            "jev_verdict": race_res["jev_verdict"],
            "observation": race_res.get("observation"),
            "layout_audit": audit,
        }
        findings["reproducer_code"] = build_chaos_reproducer(url or resolved.cdp_url, findings)
        self.tracer.record(
            "qa_chaos_swarm",
            {
                "error_count": findings["error_count"],
                "overlap_count": audit.get("overlap_count", 0),
                "verdict": (findings["jev_verdict"] or {}).get("verdict"),
            },
        )
        self.event_bus.publish(
            "qa_chaos_swarm",
            {
                "error_count": findings["error_count"],
                "overlap_count": audit.get("overlap_count", 0),
                "verdict": (findings["jev_verdict"] or {}).get("verdict"),
            },
        )
        return findings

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
        extract_mode: str | None = None,
        paste_dest: bool = False,
        dest_ref: str | None = None,
        target: TargetWindow | None = None,
    ) -> dict[str, Any]:
        """Open a wormhole between two cursors/tabs and teleport a redacted Blackboard value."""
        src = self._resolve_slot(source_cursor_id)
        dst = self._resolve_slot(dest_cursor_id)
        resolved = self._resolve_target(target)
        payload_val = value
        if payload_val is None and extract_mode:
            extracted = await self.cdp_extract(cursor_id=src.cursor_id, mode=extract_mode, max_chars=400)
            payload_val = extracted.get("text") if isinstance(extracted, dict) else extracted
        entry = self.blackboard.publish(key, payload_val, publisher=src.cursor_id)

        src_cdp = self._cdp_for_cursor(src, resolved)
        dst_cdp = self._cdp_for_cursor(dst, resolved)
        if src_cdp is not None:
            try:
                await src_cdp.open_portal(src.x or 180.0, src.y or 180.0, "out", f"OUT:{key}", "#a78bfa")
            except Exception:
                pass
        if dst_cdp is not None:
            try:
                await dst_cdp.open_portal(dst.x or 600.0, dst.y or 300.0, "in", f"IN:{key}", "#22d3ee")
                if src_cdp is dst_cdp:
                    await dst_cdp.emit_data_packet(src, dst, label=f"PORTAL:{key}", color="#a78bfa")
            except Exception:
                pass

        pasted = False
        paste_res: dict[str, Any] | None = None
        if paste_dest:
            paste_res = await self.type_text(
                dst.cursor_id,
                text=str(entry["value"]),
                ref=dest_ref,
                target=resolved,
            )
            pasted = True

        outcome = {
            "teleported": True,
            "key": str(key),
            "source_cursor_id": src.cursor_id,
            "dest_cursor_id": dst.cursor_id,
            "value": entry["value"],
            "pasted": pasted,
            "paste_result": paste_res,
        }
        self.tracer.record("portal_teleport", outcome)
        self.event_bus.publish(
            "portal_teleport",
            {
                "key": str(key),
                "source_cursor_id": src.cursor_id,
                "dest_cursor_id": dst.cursor_id,
            },
        )
        return outcome

    def ghost_compare(
        self,
        baseline_name: str,
        current_events: list[dict[str, Any]] | None = None,
        tolerance_px: float = 24.0,
        tolerance_ms: float = 50.0,
    ) -> dict[str, Any]:
        """Diff a compiled baseline reflex against live trace events for drift/regressions."""
        reflex = self.reflexes.get(baseline_name)
        if reflex is None:
            raise KeyError(f"Unknown baseline reflex: {baseline_name!r}")
        events = current_events if current_events is not None else self.tracer.events
        return compare_ghost_traces(
            reflex.steps,
            events,
            tolerance_px=tolerance_px,
            tolerance_ms=tolerance_ms,
        )

    async def mesh_dispatch(
        self,
        action: str,
        name: str | None = None,
        url: str | None = None,
        tool_name: str | None = None,
        calls: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """Manage or fan out MCP calls across a distributed Streamable HTTP FleetMesh."""
        if action == "register":
            if not name or not url:
                raise ValueError("mesh_dispatch register requires 'name' and 'url'")
            return {"registered": True, "node": self.mesh.register_node(name, url)}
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
            return await self.mesh.dispatch_tool(tool_name, arguments_list=calls)
        raise ValueError(f"Unsupported mesh_dispatch action: {action!r}")

    def blackboard_sketch(
        self,
        action: str = "draw",
        title: str | None = None,
        nodes: list[dict[str, Any]] | None = None,
        edges: list[dict[str, Any]] | None = None,
        callouts: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """Draw, read, or clear a live architecture/thinking diagram on the AI Blackboard."""
        if action == "get":
            return self.sketch_board.snapshot()
        if action == "clear":
            snap = self.sketch_board.clear()
            self.event_bus.publish("blackboard_sketch", {"action": "clear", "sketch": snap})
            return snap
        if action == "draw":
            snap = self.sketch_board.sketch(
                title=title or "Agent Cognitive Diagram",
                nodes=list(nodes or []),
                edges=list(edges or []),
                callouts=list(callouts or []),
            )
            self.tracer.record(
                "blackboard_sketch",
                {"title": snap["title"], "node_count": len(snap["nodes"]), "edge_count": len(snap["edges"])},
            )
            self.event_bus.publish("blackboard_sketch", {"action": "draw", "sketch": snap})
            return snap
        raise ValueError(f"Unsupported blackboard_sketch action: {action!r} (expected draw|get|clear)")

    async def swarm_matrix(
        self,
        realities: list[dict[str, Any]],
        actions: list[dict[str, Any]] | None = None,
        target: TargetWindow | None = None,
        capture_ssim: bool = True,
    ) -> dict[str, Any]:
        """Run the same flow across parallel realities (viewports/themes/URLs) and diff divergences."""
        if not realities:
            raise ValueError("swarm_matrix requires at least one reality definition")
        from .vision import load_image_rgb

        resolved = self._resolve_target(target)
        cdp = self._active_cdp(target=resolved)
        per_reality: list[dict[str, Any]] = []
        base_frame: tuple[bytes, int, int] | None = None

        for idx, real in enumerate(realities):
            t0 = time.monotonic()
            label = str(real.get("label") or f"reality-{idx + 1}")
            width = int(real.get("width", 1440))
            height = int(real.get("height", 900))
            mobile = bool(real.get("mobile", width < 640))
            color_scheme = real.get("color_scheme")
            url = real.get("url")
            ok = True
            layout_overlaps = 0
            a11y_issues = 0
            net_errs = 0
            con_errs = 0
            extract_hash: str | None = None
            frame_data: tuple[bytes, int, int] | None = None

            if cdp is not None:
                try:
                    await cdp.set_viewport(width, height, mobile=mobile, color_scheme=color_scheme)
                    if url:
                        await self.cdp_navigate(str(url))
                    if actions and self.slots:
                        await self.batch(actions, target=resolved, observe=False)
                    layout = await cdp.layout_audit(highlight=False)
                    a11y = await cdp.a11y_audit(highlight=False)
                    tel = cdp.get_telemetry(clear=False)
                    layout_overlaps = int(layout.get("overlap_count", 0) or 0)
                    a11y_issues = int(a11y.get("issue_count", 0) or 0)
                    net_errs = len(tel.get("network_errors") or [])
                    con_errs = len(tel.get("console_errors") or [])
                    ex = await cdp.extract_content("text", max_chars=800)
                    txt = str(ex.get("text") or "") if isinstance(ex, dict) else ""
                    extract_hash = hashlib.sha256(txt.encode("utf-8")).hexdigest()[:12] if txt else None
                    if capture_ssim:
                        shot = await cdp.screenshot(format="png")
                        b64 = shot.get("data") or shot.get("data_base64")
                        if isinstance(b64, str) and b64:
                            frame_data = load_image_rgb(b64_png=b64)
                except Exception:
                    ok = False
            else:
                # Deterministic dry-run/mock mode honoring optional injected test expectations
                layout_overlaps = int(real.get("simulated_overlaps", 0) or 0)
                a11y_issues = int(real.get("simulated_a11y_issues", 0) or 0)
                net_errs = int(real.get("simulated_network_errors", 0) or 0)
                con_errs = int(real.get("simulated_console_errors", 0) or 0)
                ok = bool(real.get("simulated_ok", True))
                if real.get("simulated_text") is not None:
                    extract_hash = hashlib.sha256(str(real["simulated_text"]).encode("utf-8")).hexdigest()[:12]
                if capture_ssim and real.get("simulated_image_b64"):
                    frame_data = load_image_rgb(b64_png=str(real["simulated_image_b64"]))

            entry: dict[str, Any] = {
                "label": label,
                "url": str(url or resolved.cdp_url or "mock://local"),
                "viewport": f"{width}x{height}",
                "mobile": mobile,
                "color_scheme": color_scheme,
                "ok": ok,
                "layout_overlaps": layout_overlaps,
                "a11y_issues": a11y_issues,
                "network_errors": net_errs,
                "console_errors": con_errs,
                "extract_hash": extract_hash,
                "elapsed_ms": round((time.monotonic() - t0) * 1000.0, 2),
            }
            if frame_data is not None:
                if idx == 0:
                    base_frame = frame_data
                    entry["ssim"] = 1.0
                    entry["dhash_dist"] = 0
                elif base_frame is not None and (base_frame[1], base_frame[2]) == (frame_data[1], frame_data[2]):
                    sres = native_ssim_diff(base_frame[0], frame_data[0], frame_data[1], frame_data[2])
                    entry["ssim"] = round(float(sres["ssim"]), 4)
                    entry["dhash_dist"] = int(sres.get("dhash_dist", 0))
                    entry["changed_bbox"] = sres.get("changed_bbox")
                    entry["ssim_engine"] = sres.get("engine")

            per_reality.append(entry)

        diff = compute_matrix_diff(per_reality)
        self.event_bus.publish(
            "swarm_matrix",
            {"verdict": diff["verdict"], "reality_count": diff["reality_count"], "divergence_count": diff["divergence_count"]},
        )
        return diff

    async def playbook_manage(
        self,
        action: str = "list",
        name: str | None = None,
        steps: list[dict[str, Any]] | None = None,
        params: dict[str, Any] | None = None,
        description: str = "",
        fallback_to_jev: bool = True,
        target: TargetWindow | None = None,
    ) -> dict[str, Any]:
        """Save, list, load, delete, or run persistent parameterized JSON swarm playbooks."""
        if action == "list":
            items = self.playbooks.list_playbooks()
            return {"count": len(items), "playbooks": items}
        if action == "save":
            if not name:
                raise ValueError("playbook_manage save requires 'name'")
            source = steps if steps is not None else [
                e for e in self.tracer.events if str(e.get("type")) in {"click", "type_text", "move"}
            ]
            saved = self.playbooks.save(name, source, description=description)
            self.event_bus.publish("playbook", {"action": "save", "name": saved["name"]})
            return {"saved": True, "playbook": saved}
        if action == "load":
            if not name:
                raise ValueError("playbook_manage load requires 'name'")
            pb = self.playbooks.load(name)
            if pb is None:
                raise KeyError(f"Unknown playbook: {name!r}")
            return pb
        if action == "delete":
            if not name:
                raise ValueError("playbook_manage delete requires 'name'")
            return {"deleted": self.playbooks.delete(name), "name": name}
        if action == "run":
            if not name:
                raise ValueError("playbook_manage run requires 'name'")
            pb = self.playbooks.load(name)
            if pb is None:
                raise KeyError(f"Unknown playbook: {name!r}")
            rendered = self.playbooks.render_steps(pb.get("steps") or [], params)
            self.reflexes.compile(f"pb:{name}", rendered)
            run_res = await self.reflex_manage(
                action="run",
                name=f"pb:{name}",
                fallback_to_jev=fallback_to_jev,
                target=target,
            )
            self.event_bus.publish(
                "playbook",
                {"action": "run", "name": name, "steps_run": run_res["steps_run"], "self_healed": run_res["self_healed_steps"]},
            )
            return {**run_res, "playbook": name, "rendered_steps": len(rendered)}
        raise ValueError(
            f"Unsupported playbook_manage action: {action!r} (expected save|list|load|run|delete)"
        )

    def mission_control_status(self) -> dict[str, Any]:
        """Return live Mission Control telemetry summary."""
        return {
            "sse_subscribers": self.event_bus.subscriber_count,
            "recent_event_count": len(self.event_bus.recent(120)),
            "sketch_revision": self.sketch_board.snapshot().get("revision", 0),
            "checkpoint_count": len(self.checkpoints.list_checkpoints()),
            "playbook_count": len(self.playbooks.list_playbooks()),
            "heatmap_points": self.heatmap.snapshot().get("total_points", 0),
            "active_cursors": len(self.slots),
            "open_escalations": len(self._escalations),
        }

    async def swarm_plan_dag(
        self,
        nodes: list[dict[str, Any]],
        title: str = "Swarm DAG",
        execute: bool = True,
        sketch: bool = True,
        target: TargetWindow | None = None,
    ) -> dict[str, Any]:
        """Layer a task DAG into parallel topological waves, execute across cursors, and sketch it."""
        waves = plan_dag_waves(nodes)
        resolved = self._resolve_target(target)
        cursor_ids = list(self.slots.keys())
        node_results: dict[str, dict[str, Any]] = {}

        if execute:
            if not cursor_ids:
                raise RuntimeError("Cursor pool is empty — call pool_init first")
            for wi, wave in enumerate(waves):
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

    async def trace_compile_playbook(
        self,
        name: str,
        events: list[dict[str, Any]] | None = None,
        parameterize: bool = True,
    ) -> dict[str, Any]:
        src_events = list(events) if events is not None else list(self.tracer.events)
        compiled = compile_trace_to_playbook(
            src_events,
            name=name,
            parameterize=parameterize,
            redact_fn=(lambda s: str(redact_sensitive_data(s))) if self.policy.redact_secrets else None,
        )
        saved = self.playbooks.save(
            name=compiled["name"],
            steps=compiled["steps"],
            description=compiled["description"],
        )
        return {"ok": True, "playbook": compiled, "saved": saved}
