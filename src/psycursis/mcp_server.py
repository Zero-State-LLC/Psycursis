"""Zero-dependency async JSON-RPC 2.0 MCP server over stdio."""

from __future__ import annotations

import asyncio
import json
import sys
from typing import Any

from ._version import __version__
from .coordinator import MultiCursorCoordinator
from .mcp_schemas import (
    _PROMPT_DEFINITIONS,
    _RESOURCE_DEFINITIONS,
    _SUPPORTED_PROTOCOLS,
    CHECKED_TOOLS,
    TOOL_DEFINITIONS,
    TOOL_PROFILES,
    _render_prompt,
    filter_tools,
    validate_tool_arguments,
)
from .models import DragSpec, RegionBounds, TargetWindow
from .wsl_bridge import get_host_bridge_status

__all__ = [
    "MultiCursorMcpServer",
    "TOOL_DEFINITIONS",
    "TOOL_PROFILES",
    "_PROMPT_DEFINITIONS",
    "_RESOURCE_DEFINITIONS",
    "_SUPPORTED_PROTOCOLS",
    "_render_prompt",
    "filter_tools",
    "validate_tool_arguments",
]

class MultiCursorMcpServer:
    """MCP server exposing the MultiCursorCoordinator over JSON-RPC 2.0."""

    def __init__(
        self,
        coordinator: MultiCursorCoordinator,
        *,
        tool_profile: str = "full",
    ) -> None:
        self.coordinator = coordinator
        self.tool_profile = tool_profile
        self._tools = filter_tools(TOOL_DEFINITIONS, tool_profile)

    def _ok(self, req_id: Any, result: dict[str, Any]) -> dict[str, Any]:
        return {"jsonrpc": "2.0", "id": req_id, "result": result}

    def _err(self, req_id: Any, code: int, message: str) -> dict[str, Any]:
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "error": {"code": code, "message": message},
        }

    async def _call_pool_cursor_tool(self, name: str, args: dict[str, Any], target: TargetWindow | None) -> dict[str, Any] | None:
        if name == "pool_init":
            return await self.coordinator.init_pool(
                count=int(args.get("count", 5)),
                target=target,
                conflict_policy=str(args.get("conflict_policy", "switched")),
                cdp_url=args.get("cdp_url"),
                cdp_mode=str(args.get("cdp_mode", "pointer")),
                enable_multitouch=bool(args.get("enable_multitouch", False)),
                label_prefix=str(args.get("label_prefix", "AI-")),
                panes=args.get("panes"),
                enforce_leases=bool(args.get("enforce_leases", False)),
                allowed_hosts=args.get("allowed_hosts"),
            )
        if name == "pool_status":
            return self.coordinator.status()
        if name == "pool_capabilities":
            return self.coordinator.capabilities(target=target).to_dict()
        if name == "pool_close":
            return await self.coordinator.close_pool()
        if name == "cursor_move":
            return await self.coordinator.move(
                cursor_id=str(args["cursor_id"]),
                x=float(args["x"]),
                y=float(args["y"]),
                steps=int(args.get("steps", 1)),
                duration_ms=int(args.get("duration_ms", 0)),
                target=target,
                owner=args.get("owner"),
            )
        if name == "cursor_click":
            return await self.coordinator.click(
                cursor_id=str(args["cursor_id"]),
                x=float(args["x"]) if args.get("x") is not None else None,
                y=float(args["y"]) if args.get("y") is not None else None,
                element_token=args.get("element_token"),
                ref=args.get("ref"),
                button=str(args.get("button", "left")),
                clicks=int(args.get("clicks", 1)),
                target=target,
                owner=args.get("owner"),
            )
        if name == "cursor_drag":
            return await self.coordinator.drag(
                cursor_id=str(args["cursor_id"]),
                from_x=float(args["from_x"]),
                from_y=float(args["from_y"]),
                to_x=float(args["to_x"]),
                to_y=float(args["to_y"]),
                steps=int(args.get("steps", 12)),
                duration_ms=int(args.get("duration_ms", 250)),
                button=str(args.get("button", "left")),
                target=target,
                owner=args.get("owner"),
            )
        if name == "cursor_scroll":
            return await self.coordinator.scroll(
                cursor_id=str(args["cursor_id"]),
                x=float(args["x"]),
                y=float(args["y"]),
                dx=float(args.get("dx", 0.0)),
                dy=float(args.get("dy", 0.0)),
                target=target,
                owner=args.get("owner"),
            )
        if name == "cursor_type":
            return await self.coordinator.type_text(
                cursor_id=str(args["cursor_id"]),
                text=str(args["text"]),
                element_token=args.get("element_token"),
                ref=args.get("ref"),
                x=float(args["x"]) if args.get("x") is not None else None,
                y=float(args["y"]) if args.get("y") is not None else None,
                target=target,
                owner=args.get("owner"),
            )
        if name == "cursor_batch":
            return await self.coordinator.batch(
                actions=list(args.get("actions", [])),
                target=target,
                observe=bool(args.get("observe", False)),
            )
        if name == "cursor_parallel_drag":
            specs = [DragSpec.from_dict(item) for item in args.get("drags", [])]
            return await self.coordinator.parallel_drag(
                drags=specs,
                target=target,
                preferred_tier=str(args.get("preferred_tier", "auto")),
                observe=bool(args.get("observe", False)),
            )
        if name == "cursor_lease":
            return self.coordinator.lease_cursor(
                cursor_id=args.get("cursor_id"),
                owner=str(args["owner"]),
                pane=args.get("pane"),
                bounds=RegionBounds.from_dict(args.get("bounds")),
                target=target,
            )
        if name == "cursor_release":
            return self.coordinator.release_cursor(
                cursor_id=args.get("cursor_id"),
                owner=args.get("owner"),
            )
        if name == "cursor_trajectory_plan":
            return await self.coordinator.cursor_trajectory_plan(
                cursor_id=str(args["cursor_id"]),
                x=float(args["x"]),
                y=float(args["y"]),
                steps=int(args.get("steps", 16)),
                curvature=float(args.get("curvature", 0.14)),
                duration_ms=int(args.get("duration_ms", 180)),
                avoid_human_bubble=bool(args.get("avoid_human_bubble", True)),
                apply=bool(args.get("apply", False)),
            )
        return None

    async def _call_cdp_core_tool(self, name: str, args: dict[str, Any], target: TargetWindow | None) -> dict[str, Any] | None:
        if name == "window_state":
            return await self.coordinator.window_state(
                cursor_id=args.get("cursor_id"),
                target=target,
                include_screenshot=bool(args.get("include_screenshot", False)),
                tree_format=str(args.get("tree_format", "elements")),
                since=args.get("since"),
            )
        if name == "cdp_snapshot":
            return await self.coordinator.cdp_snapshot(
                cursor_id=args.get("cursor_id"),
                max_elements=int(args.get("max_elements", 120)),
                all_tabs=bool(args.get("all_tabs", False)),
                format=str(args.get("format", "json")),
                interactive_only=bool(args.get("interactive_only", False)),
                compact=bool(args.get("compact", False)),
                selector=args.get("selector"),
                save_baseline=args.get("save_baseline"),
                diff_baseline=args.get("diff_baseline"),
            )
        if name == "cdp_list_tabs":
            return await self.coordinator.cdp_list_tabs(cdp_url=args.get("cdp_url"))
        if name == "cdp_attach_tabs":
            return await self.coordinator.cdp_attach_tabs(
                cdp_url=args.get("cdp_url"),
                mapping=args.get("mapping"),
                mode=str(args.get("mode", "pointer")),
                isolate_contexts=bool(args.get("isolate_contexts", False)),
                url=str(args.get("url", "about:blank")),
            )
        if name == "fill_form_parallel":
            return await self.coordinator.fill_form_parallel(
                fields=list(args.get("fields", [])),
                target=target,
                observe=bool(args.get("observe", False)),
            )
        if name == "cdp_navigate":
            return await self.coordinator.cdp_navigate(
                url=str(args["url"]),
                cursor_id=args.get("cursor_id"),
                wait_ms=int(args.get("wait_ms", 8000)),
            )
        if name == "cdp_new_tab":
            return await self.coordinator.cdp_new_tab(
                url=str(args.get("url", "about:blank")),
                cdp_url=args.get("cdp_url"),
                cursor_id=args.get("cursor_id"),
                mode=str(args.get("mode", "hybrid")),
                isolated=bool(args.get("isolated", False)),
                context_id=args.get("context_id"),
            )
        if name == "cdp_close_tab":
            return await self.coordinator.cdp_close_tab(
                target_id=str(args["target_id"]),
                cdp_url=args.get("cdp_url"),
            )
        if name == "cdp_press_key":
            return await self.coordinator.cdp_press_key(
                cursor_id=str(args["cursor_id"]),
                key=str(args["key"]),
                modifiers=args.get("modifiers"),
            )
        if name == "cdp_select_option":
            return await self.coordinator.cdp_select_option(
                cursor_id=str(args["cursor_id"]),
                ref=str(args["ref"]),
                value=str(args["value"]),
            )
        if name == "cdp_wait_for":
            return await self.coordinator.cdp_wait_for(
                cursor_id=args.get("cursor_id"),
                selector=args.get("selector"),
                text=args.get("text"),
                timeout_ms=int(args.get("timeout_ms", 5000)),
                poll_ms=int(args.get("poll_ms", 120)),
            )
        if name == "cdp_extract":
            return await self.coordinator.cdp_extract(
                cursor_id=args.get("cursor_id"),
                mode=str(args.get("mode", "text")),
                max_chars=int(args.get("max_chars", 4000)),
                schema=args.get("schema"),
            )
        if name == "cdp_screenshot":
            return await self.coordinator.cdp_screenshot(
                cursor_id=args.get("cursor_id"),
                fmt=str(args.get("format", "png")),
                quality=int(args.get("quality", 80)),
                full_page=bool(args.get("full_page", False)),
                out_path=args.get("out_path"),
                annotate=bool(args.get("annotate", False)),
                goal=args.get("goal"),
                annotations=args.get("annotations"),
                annotate_strategy=str(args.get("annotate_strategy", "auto")),
                max_annotations=int(args.get("max_annotations", 12)),
                show_live_annotations=bool(args.get("show_live_annotations", False)),
                save_baseline=args.get("save_baseline"),
                diff_baseline=args.get("diff_baseline"),
            )
        return None

    async def _call_cdp_advanced_tool(self, name: str, args: dict[str, Any], target: TargetWindow | None) -> dict[str, Any] | None:
        if name == "cdp_layout_audit":
            return await self.coordinator.cdp_layout_audit(
                cursor_id=args.get("cursor_id"),
                highlight=bool(args.get("highlight", True)),
            )
        if name == "cdp_windows":
            return await self.coordinator.cdp_windows(
                action=str(args.get("action", "list")),
                cdp_url=args.get("cdp_url"),
                cdp_urls=args.get("cdp_urls"),
                count=int(args.get("count", 2)),
                urls=args.get("urls"),
                layout=str(args.get("layout", "grid")),
                screen_width=int(args.get("screen_width", 1920)),
                screen_height=int(args.get("screen_height", 1080)),
                isolated=bool(args.get("isolated", True)),
                bind_cursors=bool(args.get("bind_cursors", True)),
                mode=str(args.get("mode", "pointer")),
                window_id=int(args["window_id"]) if args.get("window_id") is not None else None,
                bounds=args.get("bounds"),
                target_id=args.get("target_id"),
            )
        if name == "cdp_network_fault":
            return await self.coordinator.cdp_network_fault(
                action=str(args.get("action", "list")),
                cursor_id=args.get("cursor_id"),
                rules=args.get("rules"),
                target=target,
            )
        if name == "cdp_state_checkpoint":
            return await self.coordinator.cdp_state_checkpoint(
                action=str(args.get("action", "list")),
                name=args.get("name"),
                cursor_id=args.get("cursor_id"),
                dest_cursor_ids=args.get("dest_cursor_ids"),
                target=target,
            )
        if name == "cdp_hotfix_preview":
            return await self.coordinator.cdp_hotfix_preview(
                hotfix_id=str(args["hotfix_id"]),
                css=str(args.get("css", "")),
                revert=bool(args.get("revert", False)),
                cursor_id=args.get("cursor_id"),
                verify_audit=bool(args.get("verify_audit", True)),
                target=target,
            )
        if name == "cdp_a11y_audit":
            return await self.coordinator.cdp_a11y_audit(
                cursor_id=args.get("cursor_id"),
                highlight=bool(args.get("highlight", True)),
                include_heatmap=bool(args.get("include_heatmap", True)),
                target=target,
            )
        if name == "cdp_perf_audit":
            return await self.coordinator.cdp_perf_audit(
                cursor_id=args.get("cursor_id"),
                cursor_ids=args.get("cursor_ids"),
                include_resources=bool(args.get("include_resources", True)),
                max_resources=int(args.get("max_resources", 10)),
                target=target,
                capture_trace=bool(args.get("capture_trace", False)),
                trace_duration_ms=int(args.get("trace_duration_ms", 1200)),
                capture_heap=bool(args.get("capture_heap", False)),
            )
        if name == "cdp_context_manage":
            return await self.coordinator.cdp_context_manage(
                action=str(args.get("action", "list")),
                context_id=args.get("context_id"),
                label=args.get("label"),
                cursor_id=args.get("cursor_id"),
            )
        if name == "cdp_session_vault":
            return await self.coordinator.cdp_session_vault(
                action=str(args.get("action", "list")),
                name=args.get("name"),
                cursor_id=args.get("cursor_id"),
                cookies=args.get("cookies"),
                origins=args.get("origins"),
                redact=bool(args.get("redact", True)),
            )
        if name == "cdp_upload_files":
            return await self.coordinator.cdp_upload_files(
                selector=str(args["selector"]),
                files=list(args["files"]),
                cursor_id=args.get("cursor_id"),
            )
        if name == "cdp_wait_download":
            return await self.coordinator.cdp_wait_download(
                download_dir=args.get("download_dir"),
                timeout_s=float(args.get("timeout_s", 10.0)),
                cursor_id=args.get("cursor_id"),
                before_files=args.get("before_files"),
            )
        if name == "cdp_network_capture":
            return await self.coordinator.cdp_network_capture(
                action=str(args.get("action", "list")),
                url_pattern=str(args.get("url_pattern", "*")),
                include_bodies=bool(args.get("include_bodies", True)),
                limit=int(args.get("limit", 50)),
                cursor_id=args.get("cursor_id"),
            )
        if name == "cdp_network_mock":
            return await self.coordinator.cdp_network_mock(
                action=str(args.get("action", "list")),
                url_pattern=args.get("url_pattern"),
                status=int(args.get("status", 200)),
                body=args.get("body"),
                json_body=args.get("json_body"),
                headers=args.get("headers"),
                cursor_id=args.get("cursor_id"),
            )
        if name == "cdp_locate_healed":
            return await self.coordinator.cdp_locate_healed(
                anchors=dict(args["anchors"]),
                action=str(args.get("action", "locate")),
                text=args.get("text"),
                cursor_id=args.get("cursor_id"),
                elements=args.get("elements"),
                domain=str(args.get("domain", "default")),
                cache_key=args.get("cache_key"),
                use_cache=bool(args.get("use_cache", True)),
            )
        return None

    async def _call_swarm_tool(self, name: str, args: dict[str, Any], target: TargetWindow | None) -> dict[str, Any] | None:
        if name == "swarm_step":
            return await self.coordinator.swarm_step(
                goals=list(args.get("goals", [])),
                confidence_threshold=float(args.get("confidence_threshold", 0.65)),
                allow_destructive=bool(args.get("allow_destructive", False)),
                allowed_hosts=args.get("allowed_hosts"),
                target=target,
                step_index=int(args.get("step_index", 0)),
            )
        if name == "swarm_run":
            return await self.coordinator.swarm_run(
                goals=list(args.get("goals", [])),
                max_steps=int(args.get("max_steps", 6)),
                confidence_threshold=float(args.get("confidence_threshold", 0.65)),
                allow_destructive=bool(args.get("allow_destructive", False)),
                allowed_hosts=args.get("allowed_hosts"),
                target=target,
            )
        if name == "swarm_resume":
            return await self.coordinator.swarm_resume(
                cursor_id=str(args["cursor_id"]),
                decision=str(args["decision"]),
                override_action=args.get("override_action"),
                reason=args.get("reason"),
                target=target,
            )
        if name == "swarm_fork":
            return await self.coordinator.swarm_fork(
                branches=list(args.get("branches", [])),
                collapse_on_win=bool(args.get("collapse_on_win", True)),
                confidence_threshold=float(args.get("confidence_threshold", 0.65)),
                target=target,
            )
        if name == "swarm_relay":
            return await self.coordinator.swarm_relay(
                stages=list(args.get("stages", [])),
                target=target,
            )
        if name == "swarm_command":
            return await self.coordinator.swarm_command(
                utterance=str(args["utterance"]),
                x=float(args["x"]) if args.get("x") is not None else None,
                y=float(args["y"]) if args.get("y") is not None else None,
                target=target,
            )
        if name == "swarm_matrix":
            return await self.coordinator.swarm_matrix(
                realities=list(args.get("realities", [])),
                actions=args.get("actions"),
                target=target,
                capture_ssim=bool(args.get("capture_ssim", True)),
            )
        if name == "swarm_physics_plan":
            return await self.coordinator.swarm_physics_plan(
                targets=list(args.get("targets", [])),
                steps=int(args.get("steps", 4)),
                repulsion_radius=float(args.get("repulsion_radius", 44.0)),
                step_fraction=float(args.get("step_fraction", 0.4)),
                apply=bool(args.get("apply", False)),
                target=target,
            )
        if name == "swarm_plan_dag":
            return await self.coordinator.swarm_plan_dag(
                nodes=list(args.get("nodes", [])),
                title=str(args.get("title", "Swarm DAG")),
                execute=bool(args.get("execute", True)),
                sketch=bool(args.get("sketch", True)),
                target=target,
            )
        if name == "coop_set_human_bubble":
            return await self.coordinator.coop_set_human_bubble(
                x=float(args["x"]),
                y=float(args["y"]),
                radius=float(args.get("radius", 110.0)),
                active=bool(args.get("active", True)),
                target=target,
            )
        if name == "portal_teleport":
            return await self.coordinator.portal_teleport(
                source_cursor_id=str(args["source_cursor_id"]),
                dest_cursor_id=str(args["dest_cursor_id"]),
                key=str(args["key"]),
                value=args.get("value"),
                payload_type=str(args.get("payload_type", "auto")),
                channel=args.get("channel"),
                dest_node=args.get("dest_node"),
                pull_channel=bool(args.get("pull_channel", False)),
                extract_mode=args.get("extract_mode"),
                paste_dest=bool(args.get("paste_dest", False)),
                dest_ref=args.get("dest_ref"),
                source_path=args.get("source_path"),
                dest_filename=args.get("dest_filename"),
                dest_dir=args.get("dest_dir"),
                max_file_bytes=int(args.get("max_file_bytes", 10 * 1024 * 1024)),
                upload_dest_ref=args.get("upload_dest_ref"),
                target=target,
            )
        if name == "blackboard_sketch":
            return self.coordinator.blackboard_sketch(
                action=str(args.get("action", "draw")),
                title=args.get("title"),
                nodes=args.get("nodes"),
                edges=args.get("edges"),
                callouts=args.get("callouts"),
            )
        return None

    async def _call_qa_vision_tool(self, name: str, args: dict[str, Any], target: TargetWindow | None) -> dict[str, Any] | None:
        if name == "qa_race_test":
            return await self.coordinator.qa_race_test(
                scenario=str(args["scenario"]),
                targets=list(args.get("targets", [])),
                cursor_ids=args.get("cursor_ids"),
                iterations=int(args.get("iterations", 1)),
                target=target,
                observe=bool(args.get("observe", True)),
            )
        if name == "qa_chaos_swarm":
            return await self.coordinator.qa_chaos_swarm(
                url=args.get("url"),
                targets=args.get("targets"),
                cursor_count=int(args.get("cursor_count", 6)),
                duration_ms=int(args.get("duration_ms", 800)),
                network_chaos=bool(args.get("network_chaos", False)),
                layout_audit=bool(args.get("layout_audit", True)),
                target=target,
            )
        if name == "course_benchmark":
            return await self.coordinator.course_benchmark(
                cdp_url=args.get("cdp_url"),
                preset=args.get("preset"),
                target=target,
            )
        if name == "ghost_compare":
            return self.coordinator.ghost_compare(
                baseline_name=str(args["baseline_name"]),
                current_events=args.get("current_events"),
                tolerance_px=float(args.get("tolerance_px", 24.0)),
                tolerance_ms=float(args.get("tolerance_ms", 50.0)),
            )
        if name == "vision_diff_hotspots":
            return await self.coordinator.vision_diff_hotspots(
                image_a_path=args.get("image_a_path"),
                image_b_path=args.get("image_b_path"),
                image_a_b64=args.get("image_a_b64"),
                image_b_b64=args.get("image_b_b64"),
                cursor_id=args.get("cursor_id"),
                delay_ms=int(args.get("delay_ms", 250)),
                threshold=int(args.get("threshold", 24)),
                cell_size=int(args.get("cell_size", 16)),
            )
        if name == "vision_locate_template":
            return await self.coordinator.vision_locate_template(
                template_path=args.get("template_path"),
                template_b64=args.get("template_b64"),
                screen_path=args.get("screen_path"),
                screen_b64=args.get("screen_b64"),
                cursor_id=args.get("cursor_id"),
                min_score=float(args.get("min_score", 0.75)),
                click=bool(args.get("click", False)),
                target=target,
            )
        if name == "vision_predict_intercept":
            return await self.coordinator.vision_predict_intercept(
                image_a_b64=args.get("image_a_b64"),
                image_b_b64=args.get("image_b_b64"),
                image_a_path=args.get("image_a_path"),
                image_b_path=args.get("image_b_path"),
                roi=args.get("roi"),
                search_radius=int(args.get("search_radius", 24)),
                dt_ms=float(args.get("dt_ms", 100.0)),
                lead_ms=float(args.get("lead_ms", 100.0)),
                cursor_id=args.get("cursor_id"),
                click=bool(args.get("click", False)),
                target=target,
            )
        if name == "vision_ssim_diff":
            return await self.coordinator.vision_ssim_diff(
                image_a_path=args.get("image_a_path"),
                image_b_path=args.get("image_b_path"),
                image_a_b64=args.get("image_a_b64"),
                image_b_b64=args.get("image_b_b64"),
            )
        if name == "vision_watch":
            return await self.coordinator.vision_watch(
                action=str(args.get("action", "status")),
                watcher_id=args.get("watcher_id"),
                name=args.get("name"),
                cursor_id=args.get("cursor_id"),
                roi=args.get("roi"),
                threshold=float(args.get("threshold", 0.08)),
                image_path=args.get("image_path"),
                image_b64=args.get("image_b64"),
                auto_poll=bool(args.get("auto_poll", False)),
                interval_ms=int(args.get("interval_ms", 500)),
            )
        if name == "overlay_render_frame":
            return self.coordinator.overlay_render_frame(
                width=int(args.get("width", 640)),
                height=int(args.get("height", 360)),
                include_png_b64=bool(args.get("include_png_b64", True)),
            )
        return None

    async def _call_ops_fleet_tool(self, name: str, args: dict[str, Any], target: TargetWindow | None) -> dict[str, Any] | None:
        if name == "host_bridge_status":
            ports = args.get("probe_ports") or [9222, 9223, 9229]
            return await get_host_bridge_status(probe_ports=[int(p) for p in ports])
        if name == "tuning_set":
            return self.coordinator.set_tuning(
                preset=args.get("preset"),
                overrides=args.get("overrides"),
            )
        if name == "policy_set":
            return self.coordinator.set_policy(
                allowed_hosts=args.get("allowed_hosts"),
                block_destructive=args.get("block_destructive"),
                redact_secrets=args.get("redact_secrets"),
                default_lease_ttl_s=args.get("default_lease_ttl_s"),
            )
        if name == "trace_control":
            action = str(args["action"])
            if action == "start":
                out = self.coordinator.tracer.start(path=args.get("path"))
                if args.get("record_video"):
                    cdp = self.coordinator._active_cdp()
                    if cdp is not None and cdp.is_available():
                        from .screencast import CdpScreencastSession

                        sc: Any = CdpScreencastSession(cdp, fps=float(args.get("video_fps", 30.0)))
                        await sc.start()
                        self._active_screencast: Any = sc
                        self._active_video_path: str = str(args.get("video_path") or "trace_video.mp4")
                        out["recording_video"] = True
                return out
            if action == "stop":
                out = self.coordinator.tracer.stop()
                sc_active: Any = getattr(self, "_active_screencast", None)
                if sc_active is not None:
                    vpath = getattr(self, "_active_video_path", "trace_video.mp4")
                    out["video"] = await sc_active.stop(vpath, events=self.coordinator.tracer.export_events(limit=200).get("events"))
                    self._active_screencast = None
                return out
            if action == "export":
                return self.coordinator.tracer.export_events(limit=int(args.get("limit", 200)))
            return self.coordinator.tracer.status()
        if name == "reflex_manage":
            return await self.coordinator.reflex_manage(
                action=str(args["action"]),
                name=args.get("name"),
                steps=args.get("steps"),
                fallback_to_jev=bool(args.get("fallback_to_jev", True)),
                target=target,
            )
        if name == "mesh_dispatch":
            return await self.coordinator.mesh_dispatch(
                action=str(args["action"]),
                name=args.get("name"),
                url=args.get("url"),
                auth_token=args.get("auth_token"),
                weight=int(args.get("weight", 1)),
                max_browsers=int(args.get("max_browsers", 10)),
                tags=args.get("tags"),
                strategy=str(args.get("strategy", "capacity")),
                retry_failover=bool(args.get("retry_failover", True)),
                required_tag=args.get("required_tag"),
                tool_name=args.get("tool_name"),
                calls=args.get("calls"),
            )
        if name == "fleet_manage":
            return await self.coordinator.fleet_manage(
                action=str(args.get("action", "status")),
                count=int(args["count"]) if args.get("count") is not None else None,
                isolation=str(args.get("isolation", "context")),
                contexts_per_browser=int(args.get("contexts_per_browser", 5)),
                headless=bool(args.get("headless", True)),
                base_url=str(args.get("base_url", "about:blank")),
                name=args.get("name"),
                url=args.get("url"),
                auth_token=args.get("auth_token"),
                weight=int(args.get("weight", 1)),
                max_browsers=int(args.get("max_browsers", 10)),
                tags=args.get("tags"),
                tool_name=args.get("tool_name"),
                calls=args.get("calls"),
                urls=args.get("urls"),
                strategy=str(args.get("strategy", "capacity")),
                retry_failover=bool(args.get("retry_failover", True)),
            )
        if name == "playbook_manage":
            return await self.coordinator.playbook_manage(
                action=str(args.get("action", "list")),
                name=args.get("name"),
                steps=args.get("steps"),
                params=args.get("params"),
                description=str(args.get("description", "")),
                fallback_to_jev=bool(args.get("fallback_to_jev", True)),
                target=target,
            )
        if name == "mission_control_status":
            return self.coordinator.mission_control_status()
        if name == "native_engine_status":
            return self.coordinator.native_engine_status(
                run_bench=bool(args.get("run_bench", False)),
                cursors=int(args.get("cursors", 64)),
                frames=int(args.get("frames", 40)),
            )
        if name == "memory_manage":
            return self.coordinator.memory_manage(
                action=str(args.get("action", "list")),
                domain=args.get("domain"),
                key=args.get("key"),
                success=bool(args.get("success", True)),
                latency_ms=float(args.get("latency_ms", 0.0)),
                selector=args.get("selector"),
                note=str(args.get("note", "")),
            )
        if name == "trace_compile_playbook":
            return await self.coordinator.trace_compile_playbook(
                name=str(args["name"]),
                events=args.get("events"),
                parameterize=bool(args.get("parameterize", True)),
            )
        return None

    async def _call_checked(
        self, name: str, args: dict[str, Any], target: TargetWindow | None
    ) -> dict[str, Any]:
        """Run a tool that was given `expect`, and report whether the page showed it."""
        if name not in CHECKED_TOOLS:
            raise ValueError(
                f"{name} does not support expect, so nothing was done. Supported: "
                f"{', '.join(sorted(CHECKED_TOOLS))}, and each action of cursor_batch."
            )
        plain = {k: v for k, v in args.items() if k != "expect"}
        return await self.coordinator.act_and_check(
            lambda: self._call_tool(name, plain),
            args["expect"],
            kind=name,
            cursor_id=args.get("cursor_id"),
            target=target,
            ref=args.get("ref"),
        )

    async def _call_tool(self, name: str, args: dict[str, Any]) -> dict[str, Any]:
        target = TargetWindow.from_dict(args.get("target"))
        if args.get("expect") is not None:
            return await self._call_checked(name, args, target)
        for dispatcher in (
            self._call_pool_cursor_tool,
            self._call_cdp_core_tool,
            self._call_cdp_advanced_tool,
            self._call_swarm_tool,
            self._call_qa_vision_tool,
            self._call_ops_fleet_tool,
        ):
            res = await dispatcher(name, args, target)
            if res is not None:
                return res
        raise KeyError(f"Unknown tool: {name!r}")

    def _read_resource(self, uri: str) -> dict[str, Any]:
        if uri == "psycursis://status":
            return self.coordinator.status()
        if uri == "psycursis://capabilities":
            return self.coordinator.capabilities().to_dict()
        if uri == "psycursis://tuning":
            return self.coordinator.get_tuning()
        if uri == "psycursis://trace/latest":
            return self.coordinator.tracer.export_events(limit=200)
        if uri == "psycursis://blackboard":
            return self.coordinator.blackboard.snapshot()
        if uri == "psycursis://reflexes":
            return {"reflexes": self.coordinator.reflexes.list_reflexes()}
        if uri == "psycursis://mesh":
            return {"nodes": self.coordinator.mesh.list_nodes()}
        if uri == "psycursis://sketch":
            return self.coordinator.sketch_board.snapshot()
        if uri == "psycursis://playbooks":
            return {"playbooks": self.coordinator.playbooks.list_playbooks()}
        if uri == "psycursis://heatmap":
            return self.coordinator.heatmap.snapshot()
        if uri == "psycursis://native":
            return self.coordinator.native_engine_status(run_bench=False)
        if uri == "psycursis://memory":
            return self.coordinator.memory.snapshot()
        if uri == "psycursis://dag":
            return dict(self.coordinator._last_dag)
        if uri == "psycursis://watchers":
            return self.coordinator.watchers.snapshot()
        raise KeyError(f"Unknown resource URI: {uri!r}")

    def notify_progress(
        self, token: str | int, progress: float, total: float | None = None, message: str | None = None
    ) -> dict[str, Any]:
        """Build an MCP notifications/progress payload."""
        params: dict[str, Any] = {"progressToken": token, "progress": progress}
        if total is not None:
            params["total"] = total
        if message is not None:
            params["message"] = message
        return {"jsonrpc": "2.0", "method": "notifications/progress", "params": params}

    async def handle_message(self, msg: dict[str, Any]) -> dict[str, Any] | None:
        """Process one decoded JSON-RPC 2.0 request or notification."""
        if not isinstance(msg, dict):
            return self._err(None, -32600, "Invalid Request: expected JSON object")
        method = msg.get("method")
        req_id = msg.get("id")
        params = msg.get("params") or {}

        # Notifications have no id and produce no response.
        if (isinstance(method, str) and method.startswith("notifications/")) or req_id is None:
            return None

        if method == "initialize":
            requested = str(params.get("protocolVersion", _SUPPORTED_PROTOCOLS[-1]))
            protocol = requested if requested in _SUPPORTED_PROTOCOLS else _SUPPORTED_PROTOCOLS[-1]
            return self._ok(
                req_id,
                {
                    "protocolVersion": protocol,
                    "capabilities": {"tools": {}, "resources": {}, "prompts": {}},
                    "serverInfo": {
                        "name": "psycursis",
                        "version": __version__,
                    },
                },
            )

        if method == "ping":
            return self._ok(req_id, {})

        if method == "tools/list":
            return self._ok(req_id, {"tools": self._tools})

        if method == "prompts/list":
            return self._ok(req_id, {"prompts": _PROMPT_DEFINITIONS})

        if method == "prompts/get":
            prompt_name = params.get("name")
            if not isinstance(prompt_name, str):
                return self._err(req_id, -32602, "prompts/get requires string 'name'")
            prompt_args = params.get("arguments") or {}
            if not isinstance(prompt_args, dict):
                return self._err(req_id, -32602, "prompts/get 'arguments' must be an object")
            try:
                return self._ok(req_id, _render_prompt(prompt_name, prompt_args))
            except KeyError as exc:
                return self._err(req_id, -32602, str(exc))

        if method == "resources/list":
            return self._ok(req_id, {"resources": _RESOURCE_DEFINITIONS})

        if method == "resources/read":
            uri = params.get("uri")
            if not isinstance(uri, str):
                return self._err(req_id, -32602, "resources/read requires string 'uri'")
            try:
                data = self._read_resource(uri)
                return self._ok(
                    req_id,
                    {
                        "contents": [
                            {
                                "uri": uri,
                                "mimeType": "application/json",
                                "text": json.dumps(data, indent=2),
                            }
                        ]
                    },
                )
            except KeyError as exc:
                return self._err(req_id, -32602, str(exc))

        if method == "tools/call":
            tool_name = params.get("name")
            tool_args = params.get("arguments") or {}
            if not isinstance(tool_name, str):
                return self._err(req_id, -32602, "tools/call requires string 'name'")
            validation_error = validate_tool_arguments(tool_name, tool_args)
            if validation_error is not None:
                return self._ok(
                    req_id,
                    {
                        "content": [
                            {
                                "type": "text",
                                "text": json.dumps(
                                    {
                                        "error": validation_error,
                                        "code": "invalid_arguments",
                                        "tool": tool_name,
                                    },
                                    indent=2,
                                ),
                            }
                        ],
                        "isError": True,
                    },
                )
            try:
                result = await self._call_tool(tool_name, tool_args)
                return self._ok(
                    req_id,
                    {
                        "content": [
                            {"type": "text", "text": json.dumps(result, indent=2)}
                        ],
                        "isError": False,
                    },
                )
            except Exception as exc:
                return self._ok(
                    req_id,
                    {
                        "content": [
                            {
                                "type": "text",
                                "text": json.dumps({"error": str(exc)}, indent=2),
                            }
                        ],
                        "isError": True,
                    },
                )

        return self._err(req_id, -32601, f"Method not found: {method!r}")

    async def run_stdio(self) -> None:
        """Serve newline-delimited JSON-RPC 2.0 messages on stdin/stdout."""
        loop = asyncio.get_running_loop()
        while True:
            line = await loop.run_in_executor(None, sys.stdin.readline)
            if not line:
                break
            raw = line.strip()
            if not raw:
                continue
            try:
                msg = json.loads(raw)
            except json.JSONDecodeError as exc:
                sys.stderr.write(f"[psycursis] invalid JSON: {exc}\n")
                resp = self._err(None, -32700, f"Parse error: {exc}")
                sys.stdout.write(json.dumps(resp) + "\n")
                sys.stdout.flush()
                continue
            maybe_resp = await self.handle_message(msg)
            if maybe_resp is not None:
                sys.stdout.write(json.dumps(maybe_resp) + "\n")
                sys.stdout.flush()
