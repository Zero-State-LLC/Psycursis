"""System-0 Rust native, physics, vision, watchers, overlay, and window state mixin."""

from __future__ import annotations

import asyncio
import base64
import contextlib
import logging
import math
import time
from typing import TYPE_CHECKING, Any

from ._types import as_float, as_int, as_list
from .models import CursorSlot, TargetWindow
from .native_bridge import (
    beltrami_abc_3d,
    native_status,
    nematic_dispersion_step,
    run_native_benchmark,
)
from .native_bridge import frame_diff_hotspots as native_frame_diff
from .native_bridge import locate_template as native_locate_template
from .native_bridge import optical_flow_predict as native_optical_flow
from .native_bridge import plan_swarm_step as native_plan_step
from .native_bridge import render_overlay_rgba as native_render_overlay
from .native_bridge import smooth_trajectory as native_smooth_trajectory
from .native_bridge import ssim_diff as native_ssim_diff
from .screencast import extract_viewport_from_metadata, resolve_viewport

logger = logging.getLogger(__name__)

# High-contrast accessible palette for up to 16 simultaneous cursors (cycles for up to 64).
DEFAULT_CURSOR_COLORS = [
    "#E53935",  # red
    "#1E88E5",  # blue
    "#43A047",  # green
    "#FB8C00",  # orange
    "#8E24AA",  # purple
    "#00ACC1",  # cyan
    "#D81B60",  # pink
    "#6D4C41",  # brown
    "#FDD835",  # yellow
    "#3949AB",  # indigo
    "#00897B",  # teal
    "#C0CA33",  # lime
    "#F4511E",  # deep orange
    "#5E35B1",  # deep purple
    "#039BE5",  # light blue
    "#7CB342",  # light green
]


class CoordinatorVisionMixin:
    """Native System-0 vision, physics, overlay, and watcher ops mixed into MultiCursorCoordinator."""

    if TYPE_CHECKING:
        def __getattr__(self, name: str) -> Any: ...

    def native_engine_status(
        self, run_bench: bool = False, cursors: int = 64, frames: int = 40
    ) -> dict[str, object]:
        """Return Rust native `libpsycursis_core` status and optional micro-benchmark."""
        if run_bench:
            res = run_native_benchmark(cursors=cursors, frames=frames)
            self.event_bus.publish(
                "native_bench",
                {
                    "backend": res.get("backend"),
                    "boids_us_per_step": res.get("boids_us_per_step"),
                    "frame_diff_us": res.get("frame_diff_us"),
                },
            )
            return res
        return native_status()

    async def _disperse_cursors(
        self,
        slots: list[CursorSlot],
        headings: list[float],
        target: TargetWindow,
        *,
        steps: int = 1,
        spacing: float = 44.0,
        strength: float = 1.0,
        dt: float = 0.1,
    ) -> tuple[list[list[tuple[float, float]]], list[float], float, str]:
        """Run nematic dispersion steps, keeping each cursor inside its page and lease.

        Returns `(positions_per_step, headings, energy, backend)`.
        """
        pages = [self._cdp_for_cursor(s, target) for s in slots]
        sizes: dict[int, tuple[int, int] | None] = {}
        for cdp in pages:
            if cdp is None or id(cdp) in sizes:
                continue
            size: object = None
            with contextlib.suppress(Exception):
                resp = await cdp.send("Runtime.evaluate", {"expression": "[innerWidth, innerHeight]", "returnByValue": True})
                size = cdp._extract_eval_value(resp)
            sizes[id(cdp)] = extract_viewport_from_metadata(size) or resolve_viewport(cdp)
        boxes: list[tuple[float, float, float, float]] = []
        for s, cdp in zip(slots, pages, strict=True):
            vp = sizes.get(id(cdp))
            # Without a page the window size is unknown, so only the top and left edges are certain.
            x0, y0, x1, y1 = 0.0, 0.0, vp[0] - 1.0 if vp else math.inf, vp[1] - 1.0 if vp else math.inf
            lease = self.leases.get(s.cursor_id)
            if lease is not None and lease.bounds is not None and not lease.is_expired():
                b = lease.bounds
                x0, y0, x1, y1 = b.x, b.y, b.x + b.width, b.y + b.height
            boxes.append((x0, y0, x1, y1))

        positions = [(float(s.x), float(s.y)) for s in slots]
        # Even spacing over a disc of n cursors has this RMS spread along each axis.
        min_spread = max(1.0, spacing * math.sqrt(len(slots)) / 4.0)
        path: list[list[tuple[float, float]]] = []
        energy, backend = 0.0, "python_fallback"
        for _ in range(steps):
            res = nematic_dispersion_step(positions, headings, strength=strength, dt=dt, min_spread=min_spread)
            raw_pos, raw_hd = res["positions"], res["headings"]
            if isinstance(raw_pos, list) and isinstance(raw_hd, list):
                positions = [
                    (min(max(float(px), x0), x1), min(max(float(py), y0), y1))
                    for (px, py), (x0, y0, x1, y1) in zip(raw_pos, boxes, strict=True)
                ]
                headings = [float(h) for h in raw_hd]
            energy, backend = as_float(res["energy"]), str(res["backend"])
            path.append(positions)
        return path, headings, energy, backend

    async def swarm_physics_plan(
        self,
        targets: list[dict[str, object]],
        steps: int = 4,
        repulsion_radius: float = 44.0,
        step_fraction: float = 0.4,
        apply: bool = False,
        target: TargetWindow | None = None,
        mode: str = "boids",
    ) -> dict[str, object]:
        """Plan collision-free Boids (or opt-in nematic dispersion) cursor trajectories."""
        if not self.slots:
            raise RuntimeError("Cursor pool is empty — call pool_init first")
        norm_mode = str(mode or "boids").strip().lower()
        if norm_mode not in {"boids", "nematic"}:
            raise ValueError(f"Unsupported swarm_physics_plan mode: {mode!r} (expected 'boids' or 'nematic')")
        resolved = self._resolve_target(target)
        slots = list(self.slots.values())
        cur_state: list[dict[str, object]] = []
        for s in slots:
            lease = self.leases.get(s.cursor_id)
            lb = lease.bounds.to_dict() if (lease is not None and lease.bounds is not None and not lease.is_expired()) else None
            cur_state.append({"cursor_id": s.cursor_id, "x": s.x, "y": s.y, "lease_bounds": lb})

        bubble = {
            "x": self.human_bubble.x,
            "y": self.human_bubble.y,
            "radius": self.human_bubble.radius,
            "active": self.human_bubble.active,
        }
        total_steps = max(1, min(32, int(steps)))
        backend = "python_fallback"
        trajectory: list[list[dict[str, float]]] = []
        nematic_energy = 0.0
        nematic_headings: list[float] = []
        if norm_mode == "nematic":
            positions = [(as_float(s["x"]), as_float(s["y"])) for s in cur_state]
            nematic_headings = [
                math.atan2(
                    as_float(targets[i].get("y", positions[i][1])) - positions[i][1],
                    as_float(targets[i].get("x", positions[i][0])) - positions[i][0],
                )
                if i < len(targets) and isinstance(targets[i], dict)
                else 0.0
                for i in range(len(positions))
            ]
            path, nematic_headings, nematic_energy, backend = await self._disperse_cursors(
                slots,
                nematic_headings,
                resolved,
                steps=total_steps,
                spacing=float(repulsion_radius),
                strength=max(1.0, float(repulsion_radius) * 0.05),
                dt=max(0.05, min(0.5, float(step_fraction))),
            )
            trajectory = [[{"x": px, "y": py} for px, py in points] for points in path]
            for state, (px, py) in zip(cur_state, path[-1], strict=True):
                state["x"], state["y"] = px, py
        else:
            for _ in range(total_steps):
                step_res = native_plan_step(
                    cur_state,
                    targets=targets,
                    bubble=bubble,
                    repulsion_radius=repulsion_radius,
                    step_fraction=step_fraction,
                )
                backend = str(step_res["backend"])
                raw_p = step_res["positions"]
                pos = [p for p in as_list(raw_p) if isinstance(p, dict)] if isinstance(raw_p, list) else []
                trajectory.append([{str(k): as_float(v) for k, v in p.items()} for p in pos])
                for i, p in enumerate(pos):
                    cur_state[i]["x"] = p["x"]
                    cur_state[i]["y"] = p["y"]

        if apply:
            await asyncio.gather(
                *(
                    self.move(cur_state[i]["cursor_id"], cur_state[i]["x"], cur_state[i]["y"], target=resolved)
                    for i in range(len(cur_state))
                )
            )
        final_positions = [
            {"cursor_id": cur_state[i]["cursor_id"], "x": cur_state[i]["x"], "y": cur_state[i]["y"]}
            for i in range(len(cur_state))
        ]
        ev_data: dict[str, object] = {
            "backend": backend,
            "cursor_count": len(cur_state),
            "steps": total_steps,
            "applied": bool(apply),
        }
        out: dict[str, object] = {
            "backend": backend,
            "cursor_count": len(cur_state),
            "steps": total_steps,
            "applied": bool(apply),
            "final_positions": final_positions,
            "trajectory": trajectory,
        }
        if norm_mode == "nematic":
            ev_data["mode"] = "nematic"
            ev_data["energy"] = nematic_energy
            out["mode"] = "nematic"
            out["energy"] = nematic_energy
            out["headings"] = nematic_headings
        self.event_bus.publish("physics_plan", ev_data)
        return out

    async def _capture_frame_png_b64(
        self,
        cursor_id: str | None = None,
        *,
        max_age_s: float = 0.0,
    ) -> str:
        """Capture a PNG frame via CDP if attached, else via primary_backend if supported."""
        if getattr(self, "cdp_backend", None) is not None:
            shot = await self.cdp_screenshot(cursor_id=cursor_id, fmt="png")
            return str(shot.get("data") or "")
        capture_fn = getattr(getattr(self, "primary_backend", None), "capture_screenshot_png", None)
        if callable(capture_fn):
            try:
                png = await capture_fn(max_age_s=max_age_s)
            except TypeError:
                png = await capture_fn()
            return base64.b64encode(png).decode("ascii")
        shot = await self.cdp_screenshot(cursor_id=cursor_id, fmt="png")
        return str(shot.get("data") or "")

    async def vision_diff_hotspots(
        self,
        image_a_path: str | None = None,
        image_b_path: str | None = None,
        image_a_b64: str | None = None,
        image_b_b64: str | None = None,
        cursor_id: str | None = None,
        delay_ms: int = 250,
        threshold: int = 24,
        cell_size: int = 16,
    ) -> dict[str, object]:
        """Detect System-0 visual motion hotspots between two PNG frames or live CDP screenshots."""
        from .vision import load_image_rgb

        if image_a_path or image_a_b64:
            rgb_a, wa, ha = load_image_rgb(path=image_a_path, b64_png=image_a_b64)
            rgb_b, wb, hb = load_image_rgb(path=image_b_path, b64_png=image_b_b64)
        else:
            shot_a_b64 = await self._capture_frame_png_b64(cursor_id=cursor_id, max_age_s=1.0)
            await asyncio.sleep(max(20, int(delay_ms)) / 1000.0)
            shot_b_b64 = await self._capture_frame_png_b64(cursor_id=cursor_id, max_age_s=0.0)
            rgb_a, wa, ha = load_image_rgb(b64_png=shot_a_b64)
            rgb_b, wb, hb = load_image_rgb(b64_png=shot_b_b64)

        if (wa, ha) != (wb, hb):
            raise ValueError(f"Frame dimensions must match: {(wa, ha)} != {(wb, hb)}")
        res = native_frame_diff(rgb_a, rgb_b, wa, ha, threshold=threshold, cell_size=cell_size)
        res["width"] = wa
        res["height"] = ha
        self.event_bus.publish(
            "vision_diff",
            {"backend": res["backend"], "hotspot_count": res["hotspot_count"], "elapsed_ms": res["elapsed_ms"]},
        )
        return res

    async def vision_locate_template(
        self,
        template_path: str | None = None,
        template_b64: str | None = None,
        screen_path: str | None = None,
        screen_b64: str | None = None,
        cursor_id: str | None = None,
        min_score: float = 0.75,
        click: bool = False,
        target: TargetWindow | None = None,
    ) -> dict[str, object]:
        """Locate a visual template patch inside a screen frame (Rust-accelerated) and optionally click it."""
        from .vision import load_image_rgb

        tpl_rgb, tw, th = load_image_rgb(path=template_path, b64_png=template_b64)
        if screen_path or screen_b64:
            scr_rgb, sw, sh = load_image_rgb(path=screen_path, b64_png=screen_b64)
        else:
            shot_b64 = await self._capture_frame_png_b64(cursor_id=cursor_id, max_age_s=1.0)
            scr_rgb, sw, sh = load_image_rgb(b64_png=shot_b64)

        res = native_locate_template(scr_rgb, sw, sh, tpl_rgb, tw, th)
        res["matched"] = bool(res.get("found")) and as_float(res.get("score", 0.0)) >= float(min_score)
        res["clicked"] = False
        if click and res["matched"]:
            cid = cursor_id or (next(iter(self.slots.keys()), None))
            if cid is not None:
                res["click_result"] = await self.click(cid, x=as_float(res["cx"]), y=as_float(res["cy"]), target=target)
                res["clicked"] = True
        self.event_bus.publish(
            "vision_locate",
            {"backend": res.get("backend"), "matched": res["matched"], "score": res.get("score")},
        )
        return res

    async def vision_predict_intercept(
        self,
        image_a_b64: str | None = None,
        image_b_b64: str | None = None,
        image_a_path: str | None = None,
        image_b_path: str | None = None,
        roi: dict[str, int] | None = None,
        search_radius: int = 24,
        dt_ms: float = 100.0,
        lead_ms: float = 100.0,
        cursor_id: str | None = None,
        click: bool = False,
        target: TargetWindow | None = None,
    ) -> dict[str, object]:
        """Predict future intercept coordinates of a moving visual patch via Rust optical flow."""
        from .vision import load_image_rgb

        rgb_a, wa, ha = load_image_rgb(path=image_a_path, b64_png=image_a_b64)
        rgb_b, wb, hb = load_image_rgb(path=image_b_path, b64_png=image_b_b64)
        if (wa, ha) != (wb, hb):
            raise ValueError(f"Frame dimensions must match: {(wa, ha)} != {(wb, hb)}")
        r = roi or {"x": wa // 4, "y": ha // 4, "w": min(16, wa // 2), "h": min(16, ha // 2)}
        res = native_optical_flow(
            rgb_a,
            rgb_b,
            wa,
            ha,
            int(r.get("x", 0)),
            int(r.get("y", 0)),
            int(r.get("w", 12)),
            int(r.get("h", 12)),
            search_radius=int(search_radius),
            dt_ms=float(dt_ms),
            lead_ms=float(lead_ms),
        )
        res["clicked"] = False
        if click and res.get("found"):
            cid = cursor_id or next(iter(self.slots.keys()), None)
            if cid is not None:
                res["click_result"] = await self.click(
                    cid, x=as_float(res["pred_x"]), y=as_float(res["pred_y"]), target=target
                )
                res["clicked"] = True
        self.event_bus.publish(
            "vision_intercept",
            {"backend": res.get("backend"), "pred_x": res.get("pred_x"), "pred_y": res.get("pred_y")},
        )
        return res

    def overlay_render_frame(
        self,
        width: int = 640,
        height: int = 360,
        include_png_b64: bool = True,
    ) -> dict[str, object]:
        """Composite all active cursors + Co-Op Shield to a transparent PNG via Rust RGBA compositor."""
        from .vision import encode_rgba_png

        cursors = [
            {
                "x": s.x,
                "y": s.y,
                "color": s.color,
                "is_esc": s.cursor_id in self._escalations,
            }
            for s in self.slots.values()
        ]
        bubble = {
            "x": self.human_bubble.x,
            "y": self.human_bubble.y,
            "radius": self.human_bubble.radius,
            "active": self.human_bubble.active,
        }
        rendered = native_render_overlay(width, height, cursors, bubble=bubble)
        rgba_raw = rendered["rgba_bytes"]
        rgba = rgba_raw if isinstance(rgba_raw, (bytes, bytearray)) else b""
        png = encode_rgba_png(bytes(rgba), as_int(rendered["width"]), as_int(rendered["height"]))
        out: dict[str, object] = {
            "backend": rendered["backend"],
            "width": rendered["width"],
            "height": rendered["height"],
            "cursor_count": rendered["cursor_count"],
            "png_bytes": len(png),
            "elapsed_ms": rendered["elapsed_ms"],
        }
        if include_png_b64:
            out["png_b64"] = base64.b64encode(png).decode("ascii")
        return out

    async def window_state(
        self,
        cursor_id: str | None = None,
        target: TargetWindow | None = None,
        include_screenshot: bool = False,
        tree_format: str = "elements",
        since: str | None = None,
    ) -> dict[str, object]:
        resolved = self._resolve_target(target)
        if cursor_id is not None:
            slot = self._resolve_slot(cursor_id)
        elif self.slots:
            slot = next(iter(self.slots.values()))
        else:
            slot = CursorSlot(
                cursor_id="c1",
                index=0,
                session_name="psycursis-c1",
                color=DEFAULT_CURSOR_COLORS[0],
                label="AI-01",
            )
        return await self.primary_backend.get_window_state(
            slot,
            resolved,
            include_screenshot=include_screenshot,
            tree_format=tree_format,
            since=since,
        )

    async def vision_ssim_diff(
        self,
        image_a_path: str | None = None,
        image_b_path: str | None = None,
        image_a_b64: str | None = None,
        image_b_b64: str | None = None,
    ) -> dict[str, object]:
        from .vision import load_image_rgb

        if image_a_path or image_a_b64:
            rgb_a, wa, ha = load_image_rgb(path=image_a_path, b64_png=image_a_b64)
        else:
            rgb_a, wa, ha = load_image_rgb(b64_png=await self._capture_frame_png_b64())
        if image_b_path or image_b_b64:
            rgb_b, wb, hb = load_image_rgb(path=image_b_path, b64_png=image_b_b64)
        else:
            rgb_b, wb, hb = load_image_rgb(b64_png=await self._capture_frame_png_b64())
        if (wa, ha) != (wb, hb):
            raise ValueError(f"Image dimensions must match for SSIM: {(wa, ha)} vs {(wb, hb)}")
        return {"width": wa, "height": ha, **native_ssim_diff(rgb_a, rgb_b, wa, ha)}

    async def _stop_watcher_tasks(self, watcher_id: str | None = None) -> int:
        if watcher_id:
            task = self._watcher_tasks.pop(watcher_id, None)
            if task is None:
                return 0
            task.cancel()
            try:
                await task
            except (asyncio.CancelledError, OSError, TimeoutError, RuntimeError, ValueError, TypeError, KeyError, AttributeError) as exc:
                logger.debug("Watcher task cancel failed for %s: %s", watcher_id, exc)
            return 1
        tasks = list(self._watcher_tasks.values())
        self._watcher_tasks.clear()
        for task in tasks:
            task.cancel()
        for task in tasks:
            try:
                await task
            except (asyncio.CancelledError, OSError, TimeoutError, RuntimeError, ValueError, TypeError, KeyError, AttributeError) as exc:
                logger.debug("Watcher task cancel failed during stop_all: %s", exc)
        return len(tasks)

    async def _watcher_poll_loop(
        self,
        watcher_id: str,
        cursor_id: str | None,
        interval_s: float,
    ) -> None:
        from .vision import load_image_rgb

        try:
            while True:
                snap = self.watchers.snapshot()
                entry = next((w for w in snap["watchers"] if w["id"] == watcher_id), None)
                if entry is None or not entry.get("active"):
                    break
                try:
                    shot = await self.cdp_screenshot(cursor_id=cursor_id)
                    b64 = shot.get("data") or shot.get("data_base64") or shot.get("b64_png")
                    if isinstance(b64, str) and b64:
                        rgb, w, h = load_image_rgb(b64_png=b64)
                        res = self.watchers.feed_frame(watcher_id, rgb, w, h)
                        if res.get("triggered") and res.get("alert"):
                            self.event_bus.publish("vision_watch_triggered", res["alert"])
                except asyncio.CancelledError:
                    raise
                except (OSError, TimeoutError, RuntimeError, ValueError, TypeError, KeyError, AttributeError) as exc:
                    logger.debug("Watcher poll iteration failed for %s: %s", watcher_id, exc)
                await asyncio.sleep(interval_s)
        except asyncio.CancelledError:
            raise
        finally:
            self._watcher_tasks.pop(watcher_id, None)

    async def vision_watch(
        self,
        action: str = "status",
        watcher_id: str | None = None,
        name: str | None = None,
        cursor_id: str | None = None,
        roi: list[int] | None = None,
        threshold: float = 0.08,
        image_path: str | None = None,
        image_b64: str | None = None,
        auto_poll: bool = False,
        interval_ms: int = 500,
    ) -> dict[str, object]:
        from .vision import load_image_rgb

        act = str(action or "status").lower()
        if act == "start":
            w = self.watchers.start(
                name=name or watcher_id,
                cursor_id=cursor_id,
                roi=roi,
                threshold=threshold,
                auto_poll=auto_poll,
                interval_ms=interval_ms,
            )
            wid = w["id"]
            if auto_poll:
                await self._stop_watcher_tasks(wid)
                interval_s = max(0.05, int(interval_ms) / 1000.0)
                self._watcher_tasks[wid] = asyncio.create_task(
                    self._watcher_poll_loop(wid, cursor_id, interval_s)
                )
            self.event_bus.publish("vision_watch_started", w)
            return {"ok": True, "watcher": w, "polling_tasks": len(self._watcher_tasks)}
        if act == "stop":
            target_id = watcher_id or name
            stopped_tasks = await self._stop_watcher_tasks(target_id)
            res = self.watchers.stop(watcher_id=target_id)
            return {**res, "stopped_tasks": stopped_tasks}
        if act == "poll":
            wid = watcher_id or name
            if not wid:
                raise ValueError("watcher_id is required for action='poll'")
            rgb, w, h = load_image_rgb(path=image_path, b64_png=image_b64)
            res = self.watchers.feed_frame(wid, rgb, w, h)
            if res.get("triggered") and res.get("alert"):
                self.event_bus.publish("vision_watch_triggered", res["alert"])
            return {"ok": True, **res}
        return {"ok": True, "polling_tasks": len(self._watcher_tasks), **self.watchers.snapshot()}

    async def cursor_trajectory_plan(
        self,
        cursor_id: str,
        x: float,
        y: float,
        steps: int = 16,
        curvature: float = 0.14,
        duration_ms: int = 180,
        avoid_human_bubble: bool = True,
        apply: bool = False,
        target: TargetWindow | None = None,
        style: str = "min_jerk",
    ) -> dict[str, object]:
        """Plan (and optionally execute) a minimum-jerk or Beltrami 3D-projected curved trajectory."""
        norm_style = str(style or "min_jerk").strip().lower()
        if norm_style not in {"min_jerk", "beltrami"}:
            raise ValueError(f"Unsupported trajectory style: {style!r} (expected 'min_jerk' or 'beltrami')")
        slot = self._resolve_slot(cursor_id)
        start_x, start_y = float(slot.x), float(slot.y)
        end_x, end_y = float(x), float(y)
        use_bubble = bool(avoid_human_bubble and self.human_bubble.active)
        ax = float(self.human_bubble.x) if use_bubble else 0.0
        ay = float(self.human_bubble.y) if use_bubble else 0.0
        ar = float(self.human_bubble.radius) if use_bubble else 0.0

        if norm_style == "beltrami":
            t0 = time.perf_counter()
            n_pts = max(2, min(512, int(steps)))
            dist = math.hypot(end_x - start_x, end_y - start_y)
            amp = max(4.0, dist * abs(float(curvature))) if dist > 1e-6 else 0.0
            dt = 1.0 / float(n_pts - 1)
            z_phase = 0.0
            waypoints: list[dict[str, float]] = []
            avoided_bubble = False
            for i in range(n_pts):
                t = float(i) * dt
                env = math.sin(math.pi * t)
                if i == 0:
                    wx, wy = start_x, start_y
                elif i == n_pts - 1:
                    wx, wy = end_x, end_y
                else:
                    bx = start_x + (end_x - start_x) * t
                    by = start_y + (end_y - start_y) * t
                    u, v, w_comp = beltrami_abc_3d(math.tau * t, math.tau * t * 0.5, z_phase, 1.0)
                    z_phase += w_comp * dt
                    wx = bx + u * amp * env * 0.5
                    wy = by + v * amp * env * 0.5
                    if use_bubble and ar > 0.0:
                        dx_b = wx - ax
                        dy_b = wy - ay
                        d_b = math.hypot(dx_b, dy_b)
                        if d_b < ar:
                            avoided_bubble = True
                            if d_b < 1e-6:
                                wx, wy = ax + ar, ay
                            else:
                                s_b = ar / d_b
                                wx, wy = ax + dx_b * s_b, ay + dy_b * s_b
                waypoints.append({"x": round(wx, 3), "y": round(wy, 3), "t": round(t, 4)})
            path_len = sum(
                math.hypot(waypoints[i]["x"] - waypoints[i - 1]["x"], waypoints[i]["y"] - waypoints[i - 1]["y"])
                for i in range(1, len(waypoints))
            )
            plan: dict[str, object] = {
                "backend": "beltrami_abc_3d",
                "abi_version": None,
                "steps": n_pts,
                "path_length_px": round(path_len, 3),
                "avoided_bubble": avoided_bubble,
                "elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 3),
                "waypoints": waypoints,
            }
        else:
            plan = native_smooth_trajectory(
                start_x,
                start_y,
                end_x,
                end_y,
                steps=steps,
                curvature=curvature,
                avoid_x=ax,
                avoid_y=ay,
                avoid_radius=ar,
            )
        raw_wp = plan["waypoints"]
        waypoints = [w for w in raw_wp if isinstance(w, dict)] if isinstance(raw_wp, list) else []
        applied = False
        if apply and waypoints:
            resolved = self._resolve_target(target)
            delay_s = (max(0, int(duration_ms)) / 1000.0) / max(1, len(waypoints) - 1)
            for idx, wp in enumerate(waypoints[1:], start=1):
                await self.move(cursor_id, float(wp["x"]), float(wp["y"]), target=resolved)
                if delay_s > 0.0 and idx < len(waypoints) - 1:
                    await asyncio.sleep(min(delay_s, 0.05))
            applied = True

        result: dict[str, object] = {
            "ok": True,
            "cursor_id": cursor_id,
            "start": {"x": round(start_x, 3), "y": round(start_y, 3)},
            "target": {"x": round(end_x, 3), "y": round(end_y, 3)},
            "backend": plan["backend"],
            "abi_version": plan["abi_version"],
            "steps": plan["steps"],
            "path_length_px": plan["path_length_px"],
            "avoided_bubble": plan["avoided_bubble"],
            "elapsed_ms": plan["elapsed_ms"],
            "applied": applied,
            "waypoints": waypoints,
        }
        if norm_style == "beltrami":
            result["style"] = "beltrami"
        self.event_bus.publish(
            "cursor_trajectory_plan",
            {
                "cursor_id": cursor_id,
                "steps": plan["steps"],
                "path_length_px": plan["path_length_px"],
                "avoided_bubble": plan["avoided_bubble"],
                "applied": applied,
                "backend": plan["backend"],
            },
        )
        return result
