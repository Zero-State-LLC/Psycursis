"""QA, benchmark, race, chaos, matrix, playbooks, trace compiler, and whiteboard mixin."""

from __future__ import annotations

import asyncio
import hashlib
import logging
import math
import time
from typing import TYPE_CHECKING, Any

from ._types import as_float, as_int, opt_dict
from .conductor import compare_ghost_traces
from .healer import compile_trace_to_playbook
from .jev import build_legal_action_table
from .models import BackendTier, DragSpec, RegionBounds, TargetWindow
from .native_bridge import nystrom_diag0_embed
from .native_bridge import ssim_diff as native_ssim_diff
from .orbital import compute_matrix_diff
from .policy import redact_sensitive_data
from .swarm_ops import build_chaos_reproducer
from .tuning import recommend_tuning

logger = logging.getLogger(__name__)


if TYPE_CHECKING:
    from .backends.cdp import CdpMultiPointerBackend


class CoordinatorQaMixin:
    """QA, benchmarks, chaos, matrices, playbooks, and whiteboard ops mixed into MultiCursorCoordinator."""

    if TYPE_CHECKING:
        def __getattr__(self, name: str) -> Any: ...

    async def course_benchmark(
        self,
        cdp_url: str | None = None,
        preset: str | None = None,
        target: TargetWindow | None = None,
    ) -> dict[str, object]:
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

        stages: list[dict[str, object]] = []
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
        lease_details: dict[str, object] = {}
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
        scorecard: dict[str, object] = {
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
        fields: list[dict[str, object]],
        target: TargetWindow | None = None,
        observe: bool = False,
    ) -> dict[str, object]:
        """Fill/toggle multiple form fields in parallel across cursors (auto round-robin)."""
        if not self.slots:
            raise RuntimeError("Cursor pool is empty — call pool_init first")
        resolved = self._resolve_target(target)
        cursor_ids = list(self.slots.keys())
        obs_token = await self._begin_observation(resolved) if observe else None

        async def _fill_one(idx: int, field: dict[str, object]) -> dict[str, object]:
            cid = str(field.get("cursor_id") or cursor_ids[idx % len(cursor_ids)])
            slot = self._resolve_slot(cid)
            ref = field.get("ref")
            el_token = field.get("element_token")
            fx = as_float(field["x"]) if field.get("x") is not None else None
            fy = as_float(field["y"]) if field.get("y") is not None else None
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
        if self._cdp_active_for(resolved) and self.cdp_backend is not None:
            conv_fn = getattr(self.cdp_backend, "converge", None)
            if callable(conv_fn):
                await conv_fn(delay_ms=220)
        out: dict[str, object] = {"count": len(results), "results": list(results)}
        if observe:
            out["observation"] = await self._end_observation(resolved, obs_token)
        return out

    async def parallel_drag(
        self,
        drags: list[DragSpec],
        target: TargetWindow | None = None,
        preferred_tier: str = "auto",
        observe: bool = False,
    ) -> dict[str, object]:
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
            outcome: dict[str, object] | None = None

            # Tier 4: CDP browser / Electron (works across macOS, Windows, Linux)
            if preferred_tier in {"auto", BackendTier.CDP_BROWSER.value}:
                if self._cdp_active_for(resolved):
                    assert self.cdp_backend is not None
                    res = await self.cdp_backend.parallel_drag(pairs, resolved)
                    for slot, spec in pairs:
                        slot.x, slot.y = spec.to_x, spec.to_y
                    outcome = res

            if outcome is None:
                self._refuse_lost_page(resolved)

            # Tier 2: Linux X11 MPX via cua-driver's parallel_mouse_drag
            if outcome is None and preferred_tier in {"auto", BackendTier.LINUX_MPX.value}:
                if "parallel_mouse_drag" in self.primary_backend.list_tools():
                    try:
                        res = await self.primary_backend.parallel_drag(pairs, resolved)
                        for slot, spec in pairs:
                            slot.x, slot.y = spec.to_x, spec.to_y
                        outcome = {"execution_mode": "x11_mpx", **res}
                    except NotImplementedError as exc:
                        logger.debug("x11_mpx parallel_drag unavailable, falling back: %s", exc)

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

            if self._cdp_active_for(resolved) and self.cdp_backend is not None:
                conv_fn = getattr(self.cdp_backend, "converge", None)
                if callable(conv_fn):
                    await conv_fn(delay_ms=220)
            if observe:
                outcome["observation"] = await self._end_observation(resolved, obs_token)
            return outcome
        finally:
            for slot, _ in pairs:
                slot.active_drag = False

    async def qa_race_test(
        self,
        scenario: str,
        targets: list[dict[str, object]],
        cursor_ids: list[str] | None = None,
        iterations: int = 1,
        target: TargetWindow | None = None,
        observe: bool = True,
    ) -> dict[str, object]:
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
        for cid in cids:
            slot = self.slots.get(cid)
            if slot is not None:
                cdp = self._cdp_for_cursor(slot, resolved)
                if cdp is not None:
                    cdp.send_visual_signal(slot, {"stress": 0.85, "ttl_ms": 1800})
        obs_token = await self._begin_observation(resolved) if observe else None
        t0 = time.monotonic()
        all_results: list[dict[str, object]] = []
        error_count = 0
        anomalies: list[str] = []

        for it in range(total_iters):
            if scenario == "competing_drags":
                drags = [
                    DragSpec(
                        cursor_id=cids[i % len(cids)],
                        from_x=as_float(spec["from_x"]),
                        from_y=as_float(spec["from_y"]),
                        to_x=as_float(spec["to_x"]),
                        to_y=as_float(spec["to_y"]),
                        steps=as_int(spec.get("steps", 6)),
                        duration_ms=as_int(spec.get("duration_ms", 0)),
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

            async def _worker(
                idx: int,
                _it: int = it,
                _release: asyncio.Event = release,
                _total: int = total_tasks,
            ) -> dict[str, object]:
                nonlocal ready_count
                cid = cids[idx % len(cids)]
                spec = targets[idx % len(targets)]
                ready_count += 1
                if ready_count >= _total:
                    _release.set()
                await _release.wait()
                if scenario == "simultaneous_click":
                    return await self.click(
                        cid,
                        x=as_float(spec["x"]) if spec.get("x") is not None else None,
                        y=as_float(spec["y"]) if spec.get("y") is not None else None,
                        element_token=spec.get("element_token"),
                        ref=spec.get("ref"),
                        target=resolved,
                    )
                # form_storm
                if spec.get("click"):
                    return await self.click(
                        cid,
                        x=as_float(spec["x"]) if spec.get("x") is not None else None,
                        y=as_float(spec["y"]) if spec.get("y") is not None else None,
                        element_token=spec.get("element_token"),
                        ref=spec.get("ref"),
                        target=resolved,
                    )
                return await self.type_text(
                    cid,
                    text=str(spec.get("value", spec.get("text", f"race-{_it}-{idx}"))),
                    element_token=spec.get("element_token"),
                    ref=spec.get("ref"),
                    x=as_float(spec["x"]) if spec.get("x") is not None else None,
                    y=as_float(spec["y"]) if spec.get("y") is not None else None,
                    target=resolved,
                )

            batch_res = await asyncio.gather(
                *(_worker(i) for i in range(total_tasks)),
                return_exceptions=True,
            )
            iter_items: list[dict[str, object]] = []
            for item in batch_res:
                if isinstance(item, BaseException):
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

    async def qa_chaos_swarm(
        self,
        url: str | None = None,
        targets: list[dict[str, object]] | None = None,
        cursor_count: int = 6,
        duration_ms: int = 800,
        network_chaos: bool = False,
        layout_audit: bool = True,
        target: TargetWindow | None = None,
    ) -> dict[str, object]:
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
        findings: dict[str, object] = {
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
        verdict_obj = opt_dict(findings["jev_verdict"])
        verdict_val = verdict_obj.get("verdict") if verdict_obj else None
        self.tracer.record(
            "qa_chaos_swarm",
            {
                "error_count": findings["error_count"],
                "overlap_count": audit.get("overlap_count", 0),
                "verdict": verdict_val,
            },
        )
        self.event_bus.publish(
            "qa_chaos_swarm",
            {
                "error_count": findings["error_count"],
                "overlap_count": audit.get("overlap_count", 0),
                "verdict": verdict_val,
            },
        )
        return findings

    async def swarm_matrix(
        self,
        realities: list[dict[str, object]],
        actions: list[dict[str, object]] | None = None,
        target: TargetWindow | None = None,
        capture_ssim: bool = True,
    ) -> dict[str, object]:
        """Run the same flow across parallel realities (viewports/themes/URLs) and diff divergences."""
        if not realities:
            raise ValueError("swarm_matrix requires at least one reality definition")
        from .vision import load_image_rgb

        resolved = self._resolve_target(target)
        cdp = self._active_cdp(target=resolved)
        per_reality: list[dict[str, object]] = []
        base_frame: tuple[bytes, int, int] | None = None

        for idx, real in enumerate(realities):
            t0 = time.monotonic()
            label = str(real.get("label") or f"reality-{idx + 1}")
            width = as_int(real.get("width", 1440))
            height = as_int(real.get("height", 900))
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
                    ex = await cdp.extract("text", max_chars=800)
                    txt = str(ex.get("text") or "") if isinstance(ex, dict) else ""
                    extract_hash = hashlib.sha256(txt.encode("utf-8")).hexdigest()[:12] if txt else None
                    if capture_ssim:
                        shot = await cdp.screenshot(fmt="png")
                        b64 = shot.get("data") or shot.get("data_base64")
                        if isinstance(b64, str) and b64:
                            frame_data = load_image_rgb(b64_png=b64)
                except Exception:
                    ok = False
            else:
                # Deterministic dry-run/mock mode honoring optional injected test expectations
                layout_overlaps = as_int(real.get("simulated_overlaps", 0) or 0)
                a11y_issues = as_int(real.get("simulated_a11y_issues", 0) or 0)
                net_errs = as_int(real.get("simulated_network_errors", 0) or 0)
                con_errs = as_int(real.get("simulated_console_errors", 0) or 0)
                ok = bool(real.get("simulated_ok", True))
                if real.get("simulated_text") is not None:
                    extract_hash = hashlib.sha256(str(real["simulated_text"]).encode("utf-8")).hexdigest()[:12]
                if capture_ssim and real.get("simulated_image_b64"):
                    frame_data = load_image_rgb(b64_png=str(real["simulated_image_b64"]))

            entry: dict[str, object] = {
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
                    entry["ssim"] = round(as_float(sres["ssim"]), 4)
                    entry["dhash_dist"] = as_int(sres.get("dhash_dist", 0))
                    entry["changed_bbox"] = sres.get("changed_bbox")
                    entry["ssim_engine"] = sres.get("engine")

            per_reality.append(entry)

        diff = compute_matrix_diff(per_reality)
        slots = getattr(self, "slots", None) or {}
        if len(slots) >= 2:
            cids = list(slots.keys())
            coords = [(float(slots[cid].x), float(slots[cid].y)) for cid in cids]
            n = len(coords)
            dists_sq = [
                (coords[i][0] - coords[j][0]) ** 2 + (coords[i][1] - coords[j][1]) ** 2
                for i in range(n)
                for j in range(n)
            ]
            max_d2 = max(dists_sq) if dists_sq else 0.0
            two_sigma2 = max(1.0, max_d2) * 2.0
            gram_rows = [math.exp(-d2 / two_sigma2) for d2 in dists_sq]
            dim = min(2, n)
            flat = nystrom_diag0_embed(gram_rows, n=n, dim=dim)
            if len(flat) == n * dim:
                diff["topology_embeddings"] = {
                    cids[i]: [round(float(flat[i * dim + d]), 6) for d in range(dim)]
                    for i in range(n)
                }
        self.event_bus.publish(
            "swarm_matrix",
            {"verdict": diff["verdict"], "reality_count": diff["reality_count"], "divergence_count": diff["divergence_count"]},
        )
        return diff

    async def playbook_manage(
        self,
        action: str = "list",
        name: str | None = None,
        steps: list[dict[str, object]] | None = None,
        params: dict[str, object] | None = None,
        description: str = "",
        fallback_to_jev: bool = True,
        target: TargetWindow | None = None,
    ) -> dict[str, object]:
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

    def mission_control_status(self) -> dict[str, object]:
        """Return live Swarmsight telemetry summary."""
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

    async def trace_compile_playbook(
        self,
        name: str,
        events: list[dict[str, object]] | None = None,
        parameterize: bool = True,
    ) -> dict[str, object]:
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

    def blackboard_sketch(
        self,
        action: str = "draw",
        title: str | None = None,
        nodes: list[dict[str, object]] | None = None,
        edges: list[dict[str, object]] | None = None,
        callouts: list[dict[str, object]] | None = None,
    ) -> dict[str, object]:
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

    def ghost_compare(
        self,
        baseline_name: str,
        current_events: list[dict[str, object]] | None = None,
        tolerance_px: float = 24.0,
        tolerance_ms: float = 50.0,
    ) -> dict[str, object]:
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

    async def cdp_perf_audit(
        self,
        cursor_id: str | None = None,
        cursor_ids: list[str] | None = None,
        include_resources: bool = True,
        max_resources: int = 10,
        target: TargetWindow | None = None,
        capture_trace: bool = False,
        trace_duration_ms: int = 1200,
        capture_heap: bool = False,
        css_selector: str | None = None,
        include_lcp_breakdown: bool = False,
        include_network_waterfall: bool = False,
        include_findings: bool = False,
    ) -> dict[str, object]:
        """Measure parallel multi-tab Core Web Vitals and runtime perf metrics via CDP."""
        resolved = self._resolve_target(target)
        targets: list[tuple[str, CdpMultiPointerBackend]] = []

        if cursor_ids:
            for cid in cursor_ids:
                cdp = self._active_cdp(cursor_id=cid, target=resolved)
                if cdp is not None:
                    targets.append((str(cid), cdp))
        elif cursor_id:
            cdp = self._active_cdp(cursor_id=cursor_id, target=resolved)
            if cdp is not None:
                targets.append((str(cursor_id), cdp))
        else:
            seen_ids: set[int] = set()
            for cid in list(self.cdp_pool._cursor_to_target.keys()):
                pooled = self.cdp_pool.backend_for_cursor(cid)
                if pooled is not None and pooled.is_available() and id(pooled) not in seen_ids:
                    seen_ids.add(id(pooled))
                    targets.append((str(cid), pooled))
            for idx, pooled in enumerate(self.cdp_pool.all_backends()):
                if pooled is not None and pooled.is_available() and id(pooled) not in seen_ids:
                    seen_ids.add(id(pooled))
                    targets.append((f"tab-{idx + 1}", pooled))
            if self.cdp_backend is not None and self.cdp_backend.is_available() and id(self.cdp_backend) not in seen_ids:
                seen_ids.add(id(self.cdp_backend))
                targets.append(("default", self.cdp_backend))

        if not targets:
            summary: dict[str, object] = {
                "max_lcp_ms": 0.0,
                "max_cls": 0.0,
                "total_long_tasks": 0,
                "max_dom_nodes": 0,
                "total_js_heap_mb": 0.0,
                "grade": "A",
            }
            out: dict[str, object] = {
                "ok": True,
                "cdp_attached": False,
                "tab_count": 0,
                "tabs": [],
                "summary": summary,
            }
            self.tracer.record("perf_audit", {"cdp_attached": False, "tab_count": 0, "grade": "A"})
            self.event_bus.publish("perf_audit", {"cdp_attached": False, "tab_count": 0, "grade": "A"})
            return out

        limit = max(1, min(50, int(max_resources)))
        inc_res_js = "true" if include_resources else "false"
        js_expr = (
            "(() => {"
            "const r = {url:'',title:'',lcp_ms:0,cls:0,fcp_ms:0,ttfb_ms:0,"
            "dom_content_loaded_ms:0,load_event_ms:0,long_task_count:0,long_task_total_ms:0,"
            "dom_node_count:0,js_heap_used_mb:0,js_heap_total_mb:0,js_heap_limit_mb:0,"
            "resource_count:0,total_transfer_kb:0,slowest_resources:[]};"
            "try{r.url=String(location.href||'');r.title=String(document.title||'');}catch(e){}"
            "try{r.dom_node_count=document.getElementsByTagName('*').length;}catch(e){}"
            "try{const nav=performance.getEntriesByType('navigation')[0];if(nav){"
            "r.ttfb_ms=Math.max(0,+(nav.responseStart-nav.startTime).toFixed(2));"
            "r.dom_content_loaded_ms=Math.max(0,+(nav.domContentLoadedEventEnd-nav.startTime).toFixed(2));"
            "r.load_event_ms=Math.max(0,+(nav.loadEventEnd-nav.startTime).toFixed(2));}}catch(e){}"
            "try{const paints=performance.getEntriesByType('paint')||[];"
            "for(const p of paints){if(p.name==='first-contentful-paint'){"
            "r.fcp_ms=Math.max(0,+p.startTime.toFixed(2));}}}catch(e){}"
            "try{const lcps=performance.getEntriesByType('largest-contentful-paint')||[];"
            "if(lcps.length){const last=lcps[lcps.length-1];"
            "r.lcp_ms=Math.max(0,+(last.renderTime||last.loadTime||last.startTime||0).toFixed(2));}}catch(e){}"
            "try{let cls=0;const shifts=performance.getEntriesByType('layout-shift')||[];"
            "for(const s of shifts){if(!s.hadRecentInput)cls+=Number(s.value||0);}"
            "r.cls=+cls.toFixed(4);}catch(e){}"
            "try{const lts=performance.getEntriesByType('longtask')||[];"
            "r.long_task_count=lts.length;"
            "let ltTot=0;for(const t of lts)ltTot+=Number(t.duration||0);"
            "r.long_task_total_ms=+ltTot.toFixed(2);}catch(e){}"
            "try{if(performance.memory){const mb=1048576;"
            "r.js_heap_used_mb=+(performance.memory.usedJSHeapSize/mb).toFixed(2);"
            "r.js_heap_total_mb=+(performance.memory.totalJSHeapSize/mb).toFixed(2);"
            "r.js_heap_limit_mb=+(performance.memory.jsHeapSizeLimit/mb).toFixed(2);}}catch(e){}"
            "try{const res=performance.getEntriesByType('resource')||[];"
            "r.resource_count=res.length;let bytes=0;"
            "for(const e of res)bytes+=Number(e.transferSize||0);"
            "r.total_transfer_kb=+(bytes/1024).toFixed(2);"
            f"if({inc_res_js}){{r.slowest_resources=res.slice()"
            ".sort((a,b)=>(b.duration||0)-(a.duration||0))"
            f".slice(0,{limit}).map(e=>({{"
            "name:String(e.name||'').slice(0,200),"
            "initiator_type:String(e.initiatorType||''),"
            "duration_ms:+(Number(e.duration||0)).toFixed(2),"
            "transfer_kb:+(Number(e.transferSize||0)/1024).toFixed(2)"
            "}));}}catch(e){}"
            "return r;})()"
        )

        def _rate_lcp(ms: float) -> str:
            if ms <= 2500.0:
                return "good"
            if ms <= 4000.0:
                return "needs-improvement"
            return "poor"

        def _rate_cls(val: float) -> str:
            if val <= 0.1:
                return "good"
            if val <= 0.25:
                return "needs-improvement"
            return "poor"

        async def _audit_one(label: str, cdp: CdpMultiPointerBackend) -> dict[str, object]:
            resp = await cdp.send("Runtime.evaluate", {"expression": js_expr, "returnByValue": True})
            raw_res = resp.get("result") if isinstance(resp, dict) else None
            raw = raw_res.get("value") if isinstance(raw_res, dict) else None
            data = raw if isinstance(raw, dict) else {}
            lcp_ms = float(data.get("lcp_ms") or 0.0)
            cls_val = float(data.get("cls") or 0.0)
            tab: dict[str, object] = {
                "cursor_id": label,
                "url": str(data.get("url") or ""),
                "title": str(data.get("title") or ""),
                "lcp_ms": round(lcp_ms, 2),
                "lcp_rating": _rate_lcp(lcp_ms),
                "cls": round(cls_val, 4),
                "cls_rating": _rate_cls(cls_val),
                "fcp_ms": round(float(data.get("fcp_ms") or 0.0), 2),
                "ttfb_ms": round(float(data.get("ttfb_ms") or 0.0), 2),
                "dom_content_loaded_ms": round(float(data.get("dom_content_loaded_ms") or 0.0), 2),
                "load_event_ms": round(float(data.get("load_event_ms") or 0.0), 2),
                "long_task_count": int(data.get("long_task_count") or 0),
                "long_task_total_ms": round(float(data.get("long_task_total_ms") or 0.0), 2),
                "dom_node_count": int(data.get("dom_node_count") or 0),
                "js_heap_used_mb": round(float(data.get("js_heap_used_mb") or 0.0), 2),
                "js_heap_total_mb": round(float(data.get("js_heap_total_mb") or 0.0), 2),
                "js_heap_limit_mb": round(float(data.get("js_heap_limit_mb") or 0.0), 2),
                "resource_count": int(data.get("resource_count") or 0),
                "total_transfer_kb": round(float(data.get("total_transfer_kb") or 0.0), 2),
                "slowest_resources": list(data.get("slowest_resources") or []) if include_resources else [],
            }
            if css_selector or include_lcp_breakdown or include_network_waterfall or include_findings:
                from .cdp_diagnostics import (
                    analyze_lcp_and_cls,
                    build_diagnostic_findings,
                    inspect_css_cascade,
                    summarize_network_waterfall,
                )

                css_info = await inspect_css_cascade(cdp, css_selector) if css_selector else None
                lcp_cls = await analyze_lcp_and_cls(cdp) if (include_lcp_breakdown or include_findings) else None
                net_entries = list(getattr(cdp, "network_log", []) or []) or list(data.get("slowest_resources") or [])
                waterfall = summarize_network_waterfall(net_entries) if (include_network_waterfall or include_findings) else None
                if css_info is not None:
                    tab["css_cascade"] = css_info
                if lcp_cls is not None:
                    tab["cwv_breakdown"] = lcp_cls
                if waterfall is not None:
                    tab["network_waterfall"] = waterfall
                if include_findings:
                    tab["findings"] = build_diagnostic_findings(tab, css_info=css_info, lcp_cls=lcp_cls, waterfall=waterfall)
            return tab

        tabs = list(await asyncio.gather(*(_audit_one(lbl, cdp) for lbl, cdp in targets)))
        max_lcp = round(max((as_float(t["lcp_ms"]) for t in tabs), default=0.0), 2)
        max_cls = round(max((as_float(t["cls"]) for t in tabs), default=0.0), 4)
        total_long_tasks = sum(as_int(t["long_task_count"]) for t in tabs)
        max_dom_nodes = max((as_int(t["dom_node_count"]) for t in tabs), default=0)
        total_js_heap = round(sum(as_float(t["js_heap_used_mb"]) for t in tabs), 2)

        if max_lcp <= 2500.0 and max_cls <= 0.1 and total_long_tasks <= 3:
            grade = "A"
        elif max_lcp <= 4000.0 and max_cls <= 0.25:
            grade = "B"
        elif max_lcp <= 6000.0:
            grade = "C"
        else:
            grade = "D"

        summary = {
            "max_lcp_ms": max_lcp,
            "max_cls": max_cls,
            "total_long_tasks": total_long_tasks,
            "max_dom_nodes": max_dom_nodes,
            "total_js_heap_mb": total_js_heap,
            "grade": grade,
        }
        payload = {
            "ok": True,
            "cdp_attached": True,
            "tab_count": len(tabs),
            "tabs": tabs,
            "summary": summary,
        }
        if capture_trace or capture_heap or include_findings:
            from .cdp_diagnostics import build_diagnostic_findings, capture_cdp_heap, capture_cdp_trace

            primary_cdp = targets[0][1]
            if capture_trace:
                payload["trace"] = await capture_cdp_trace(primary_cdp, duration_ms=trace_duration_ms)
            if capture_heap:
                heap_res = await capture_cdp_heap(primary_cdp)
                payload["heap"] = heap_res
                if include_findings and tabs:
                    tabs[0]["findings"] = build_diagnostic_findings(
                        tabs[0],
                        css_info=opt_dict(tabs[0].get("css_cascade")),
                        lcp_cls=opt_dict(tabs[0].get("cwv_breakdown")),
                        waterfall=opt_dict(tabs[0].get("network_waterfall")),
                        heap=heap_res,
                    )
        if include_findings:
            all_findings = [
                f for t in tabs if isinstance((fs := t.get("findings")), list) for f in fs if isinstance(f, dict)
            ]
            summary["total_findings"] = len(all_findings)
            summary["critical_findings"] = sum(1 for f in all_findings if f.get("severity") == "critical")
        self.tracer.record(
            "perf_audit",
            {"cdp_attached": True, "tab_count": len(tabs), **summary},
        )
        self.event_bus.publish(
            "perf_audit",
            {"cdp_attached": True, "tab_count": len(tabs), **summary},
        )
        return payload

    def trace_control(self, action: str, params: dict[str, object]) -> dict[str, object] | None:
        """Route Wave 2 Receipt Chain and Shadow Capture trace_control actions."""
        act = action.strip().lower()
        if act in {"receipts", "verify_receipts", "export_proof"}:
            return self.handle_receipt_action(act, params)
        if act in {"shadow_start", "shadow_event", "shadow_stop", "shadow_distill", "export_dagger"}:
            return self.handle_shadow_action(act, params)
        return None
