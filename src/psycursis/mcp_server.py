"""Zero-dependency async JSON-RPC 2.0 MCP server over stdio."""

from __future__ import annotations

from ._types import (
    as_dict,
    as_dict_list,
    as_float,
    as_int,
    as_str_list,
    opt_dict,
    opt_dict_list,
    opt_float,
    opt_int,
    opt_str,
    opt_str_dict,
    opt_str_list,
)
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
from .mcp_stdio import handle_protocol_message, rpc_err, rpc_ok, run_stdio_loop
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

    def _ok(self, req_id: object, result: dict[str, object]) -> dict[str, object]:
        return rpc_ok(req_id, result)

    def _err(self, req_id: object, code: int, message: str) -> dict[str, object]:
        return rpc_err(req_id, code, message)

    async def _call_pool_cursor_tool(self, name: str, args: dict[str, object], target: TargetWindow | None) -> dict[str, object] | None:
        if name == "pool_init":
            return await self.coordinator.init_pool(
                count=as_int(args.get("count", 5)),
                target=target,
                conflict_policy=str(args.get("conflict_policy", "switched")),
                cdp_url=opt_str(args.get("cdp_url")),
                cdp_mode=str(args.get("cdp_mode", "pointer")),
                enable_multitouch=bool(args.get("enable_multitouch", False)),
                label_prefix=str(args.get("label_prefix", "AI-")),
                panes=opt_str_dict(args.get("panes")),
                enforce_leases=bool(args.get("enforce_leases", False)),
                allowed_hosts=opt_str_list(args.get("allowed_hosts")),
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
                x=as_float(args["x"]),
                y=as_float(args["y"]),
                steps=as_int(args.get("steps", 1)),
                duration_ms=as_int(args.get("duration_ms", 0)),
                target=target,
                owner=opt_str(args.get("owner")),
            )
        if name == "cursor_click":
            return await self.coordinator.click(
                cursor_id=str(args["cursor_id"]),
                x=opt_float(args.get("x")),
                y=opt_float(args.get("y")),
                element_token=opt_str(args.get("element_token")),
                ref=opt_str(args.get("ref")),
                button=str(args.get("button", "left")),
                clicks=as_int(args.get("clicks", 1)),
                target=target,
                owner=opt_str(args.get("owner")),
                intent=opt_str(args.get("intent")),
                verify_visual=bool(args.get("verify_visual", False)),
            )
        if name == "cursor_drag":
            return await self.coordinator.drag(
                cursor_id=str(args["cursor_id"]),
                from_x=as_float(args["from_x"]),
                from_y=as_float(args["from_y"]),
                to_x=as_float(args["to_x"]),
                to_y=as_float(args["to_y"]),
                steps=as_int(args.get("steps", 12)),
                duration_ms=as_int(args.get("duration_ms", 250)),
                button=str(args.get("button", "left")),
                target=target,
                owner=opt_str(args.get("owner")),
            )
        if name == "cursor_scroll":
            return await self.coordinator.scroll(
                cursor_id=str(args["cursor_id"]),
                x=as_float(args["x"]),
                y=as_float(args["y"]),
                dx=as_float(args.get("dx", 0.0)),
                dy=as_float(args.get("dy", 0.0)),
                target=target,
                owner=opt_str(args.get("owner")),
            )
        if name == "cursor_type":
            return await self.coordinator.type_text(
                cursor_id=str(args["cursor_id"]),
                text=str(args["text"]),
                element_token=opt_str(args.get("element_token")),
                ref=opt_str(args.get("ref")),
                x=opt_float(args.get("x")),
                y=opt_float(args.get("y")),
                target=target,
                owner=opt_str(args.get("owner")),
                intent=opt_str(args.get("intent")),
                verify_visual=bool(args.get("verify_visual", False)),
            )
        if name == "cursor_batch":
            if args.get("mode") == "tx":
                return await self.coordinator.handle_tx_batch({**args, "target": target})
            return await self.coordinator.batch(
                actions=as_dict_list(args.get("actions", [])),
                target=target,
                observe=bool(args.get("observe", False)),
            )
        if name == "cursor_parallel_drag":
            specs = [DragSpec.from_dict(item) for item in as_dict_list(args.get("drags", []))]
            return await self.coordinator.parallel_drag(
                drags=specs,
                target=target,
                preferred_tier=str(args.get("preferred_tier", "auto")),
                observe=bool(args.get("observe", False)),
            )
        if name == "cursor_lease":
            return self.coordinator.lease_cursor(
                cursor_id=opt_str(args.get("cursor_id")),
                owner=str(args["owner"]),
                pane=opt_str(args.get("pane")),
                bounds=RegionBounds.from_dict(opt_dict(args.get("bounds"))),
                target=target,
            )
        if name == "cursor_release":
            return self.coordinator.release_cursor(
                cursor_id=opt_str(args.get("cursor_id")),
                owner=opt_str(args.get("owner")),
            )
        if name == "cursor_trajectory_plan":
            return await self.coordinator.cursor_trajectory_plan(
                cursor_id=str(args["cursor_id"]),
                x=as_float(args["x"]),
                y=as_float(args["y"]),
                steps=as_int(args.get("steps", 16)),
                curvature=as_float(args.get("curvature", 0.14)),
                duration_ms=as_int(args.get("duration_ms", 180)),
                avoid_human_bubble=bool(args.get("avoid_human_bubble", True)),
                apply=bool(args.get("apply", False)),
                style=str(args.get("style", "min_jerk")),
            )
        return None

    async def _call_cdp_core_tool(self, name: str, args: dict[str, object], target: TargetWindow | None) -> dict[str, object] | None:
        if name == "window_state":
            wres = await self.coordinator.window_state(
                cursor_id=opt_str(args.get("cursor_id")),
                target=target,
                include_screenshot=bool(args.get("include_screenshot", False)),
                tree_format=str(args.get("tree_format", "elements")),
                since=opt_str(args.get("since")),
            )
            if args.get("spatial") or args.get("vision"):
                return self.coordinator.handle_spatial_view(wres, args)
            return wres
        if name == "cdp_snapshot":
            sres = await self.coordinator.cdp_snapshot(
                cursor_id=opt_str(args.get("cursor_id")),
                max_elements=as_int(args.get("max_elements", 120)),
                all_tabs=bool(args.get("all_tabs", False)),
                format=str(args.get("format", "json")),
                interactive_only=bool(args.get("interactive_only", False)),
                compact=bool(args.get("compact", False)),
                selector=opt_str(args.get("selector")),
                save_baseline=opt_str(args.get("save_baseline")),
                diff_baseline=opt_str(args.get("diff_baseline")),
                include_webmcp=bool(args.get("include_webmcp", False)),
            )
            if args.get("spatial") or args.get("vision"):
                return self.coordinator.handle_spatial_view(sres, args)
            return sres
        if name == "cdp_list_tabs":
            return await self.coordinator.cdp_list_tabs(cdp_url=opt_str(args.get("cdp_url")))
        if name == "cdp_attach_tabs":
            return await self.coordinator.cdp_attach_tabs(
                cdp_url=opt_str(args.get("cdp_url")),
                mapping=opt_str_dict(args.get("mapping")),
                mode=str(args.get("mode", "pointer")),
                isolate_contexts=bool(args.get("isolate_contexts", False)),
                url=str(args.get("url", "about:blank")),
            )
        if name == "fill_form_parallel":
            return await self.coordinator.fill_form_parallel(
                fields=as_dict_list(args.get("fields", [])),
                target=target,
                observe=bool(args.get("observe", False)),
            )
        if name == "cdp_navigate":
            return await self.coordinator.cdp_navigate(
                url=str(args["url"]),
                cursor_id=opt_str(args.get("cursor_id")),
                wait_ms=as_int(args.get("wait_ms", 8000)),
            )
        if name == "cdp_new_tab":
            return await self.coordinator.cdp_new_tab(
                url=str(args.get("url", "about:blank")),
                cdp_url=opt_str(args.get("cdp_url")),
                cursor_id=opt_str(args.get("cursor_id")),
                mode=str(args.get("mode", "hybrid")),
                isolated=bool(args.get("isolated", False)),
                context_id=opt_str(args.get("context_id")),
            )
        if name == "cdp_close_tab":
            return await self.coordinator.cdp_close_tab(
                target_id=str(args["target_id"]),
                cdp_url=opt_str(args.get("cdp_url")),
            )
        if name == "cdp_press_key":
            return await self.coordinator.cdp_press_key(
                cursor_id=str(args["cursor_id"]),
                key=str(args["key"]),
                modifiers=opt_str_list(args.get("modifiers")),
            )
        if name == "cdp_select_option":
            return await self.coordinator.cdp_select_option(
                cursor_id=str(args["cursor_id"]),
                ref=str(args["ref"]),
                value=str(args["value"]),
            )
        if name == "cdp_wait_for":
            return await self.coordinator.cdp_wait_for(
                cursor_id=opt_str(args.get("cursor_id")),
                selector=opt_str(args.get("selector")),
                text=opt_str(args.get("text")),
                timeout_ms=as_int(args.get("timeout_ms", 5000)),
                poll_ms=as_int(args.get("poll_ms", 120)),
            )
        if name == "cdp_extract":
            return await self.coordinator.cdp_extract(
                cursor_id=opt_str(args.get("cursor_id")),
                mode=str(args.get("mode", "text")),
                max_chars=as_int(args.get("max_chars", 4000)),
                schema=opt_dict(args.get("schema")),
            )
        if name == "cdp_screenshot":
            return await self.coordinator.cdp_screenshot(
                cursor_id=opt_str(args.get("cursor_id")),
                fmt=str(args.get("format", "png")),
                quality=as_int(args.get("quality", 80)),
                full_page=bool(args.get("full_page", False)),
                out_path=opt_str(args.get("out_path")),
                annotate=bool(args.get("annotate", False)),
                goal=opt_str(args.get("goal")),
                annotations=opt_dict_list(args.get("annotations")),
                annotate_strategy=str(args.get("annotate_strategy", "auto")),
                max_annotations=as_int(args.get("max_annotations", 12)),
                show_live_annotations=bool(args.get("show_live_annotations", False)),
                save_baseline=opt_str(args.get("save_baseline")),
                diff_baseline=opt_str(args.get("diff_baseline")),
            )
        return None

    async def _call_cdp_advanced_tool(self, name: str, args: dict[str, object], target: TargetWindow | None) -> dict[str, object] | None:
        if name == "cdp_layout_audit":
            return await self.coordinator.cdp_layout_audit(
                cursor_id=opt_str(args.get("cursor_id")),
                highlight=bool(args.get("highlight", True)),
            )
        if name == "cdp_windows":
            return await self.coordinator.cdp_windows(
                action=str(args.get("action", "list")),
                cdp_url=opt_str(args.get("cdp_url")),
                cdp_urls=opt_str_list(args.get("cdp_urls")),
                count=as_int(args.get("count", 2)),
                urls=opt_str_list(args.get("urls")),
                layout=str(args.get("layout", "grid")),
                screen_width=as_int(args.get("screen_width", 1920)),
                screen_height=as_int(args.get("screen_height", 1080)),
                isolated=bool(args.get("isolated", True)),
                bind_cursors=bool(args.get("bind_cursors", True)),
                mode=str(args.get("mode", "pointer")),
                window_id=opt_int(args.get("window_id")),
                bounds=opt_dict(args.get("bounds")),
                target_id=opt_str(args.get("target_id")),
            )
        if name == "cdp_network_fault":
            return await self.coordinator.cdp_network_fault(
                action=str(args.get("action", "list")),
                cursor_id=opt_str(args.get("cursor_id")),
                rules=opt_dict_list(args.get("rules")),
                target=target,
            )
        if name == "cdp_state_checkpoint":
            return await self.coordinator.cdp_state_checkpoint(
                action=str(args.get("action", "list")),
                name=opt_str(args.get("name")),
                cursor_id=opt_str(args.get("cursor_id")),
                dest_cursor_ids=opt_str_list(args.get("dest_cursor_ids")),
                target=target,
            )
        if name == "cdp_hotfix_preview":
            return await self.coordinator.cdp_hotfix_preview(
                hotfix_id=str(args["hotfix_id"]),
                css=str(args.get("css", "")),
                revert=bool(args.get("revert", False)),
                cursor_id=opt_str(args.get("cursor_id")),
                verify_audit=bool(args.get("verify_audit", True)),
                target=target,
            )
        if name == "cdp_a11y_audit":
            return await self.coordinator.cdp_a11y_audit(
                cursor_id=opt_str(args.get("cursor_id")),
                highlight=bool(args.get("highlight", True)),
                include_heatmap=bool(args.get("include_heatmap", True)),
                target=target,
            )
        if name == "cdp_perf_audit":
            return await self.coordinator.cdp_perf_audit(
                cursor_id=opt_str(args.get("cursor_id")),
                cursor_ids=opt_str_list(args.get("cursor_ids")),
                include_resources=bool(args.get("include_resources", True)),
                max_resources=as_int(args.get("max_resources", 10)),
                target=target,
                capture_trace=bool(args.get("capture_trace", False)),
                trace_duration_ms=as_int(args.get("trace_duration_ms", 1200)),
                capture_heap=bool(args.get("capture_heap", False)),
                css_selector=opt_str(args.get("css_selector")),
                include_lcp_breakdown=bool(args.get("include_lcp_breakdown", False)),
                include_network_waterfall=bool(args.get("include_network_waterfall", False)),
                include_findings=bool(args.get("include_findings", False)),
            )
        if name == "cdp_context_manage":
            return await self.coordinator.cdp_context_manage(
                action=str(args.get("action", "list")),
                context_id=opt_str(args.get("context_id")),
                label=opt_str(args.get("label")),
                cursor_id=opt_str(args.get("cursor_id")),
            )
        if name == "cdp_session_vault":
            raw_origins = opt_dict(args.get("origins"))
            origins = {str(k): as_dict(v) for k, v in raw_origins.items()} if raw_origins is not None else None
            return await self.coordinator.cdp_session_vault(
                action=str(args.get("action", "list")),
                name=opt_str(args.get("name")),
                cursor_id=opt_str(args.get("cursor_id")),
                cookies=opt_dict_list(args.get("cookies")),
                origins=origins,
                redact=bool(args.get("redact", False)),
            )
        if name == "cdp_upload_files":
            return await self.coordinator.cdp_upload_files(
                selector=str(args["selector"]),
                files=as_str_list(args["files"]),
                cursor_id=opt_str(args.get("cursor_id")),
            )
        if name == "cdp_wait_download":
            return await self.coordinator.cdp_wait_download(
                download_dir=opt_str(args.get("download_dir")),
                timeout_s=as_float(args.get("timeout_s", 10.0)),
                cursor_id=opt_str(args.get("cursor_id")),
                before_files=opt_str_list(args.get("before_files")),
            )
        if name == "cdp_network_capture":
            return await self.coordinator.cdp_network_capture(
                action=str(args.get("action", "list")),
                url_pattern=str(args.get("url_pattern", "*")),
                include_bodies=bool(args.get("include_bodies", True)),
                limit=as_int(args.get("limit", 50)),
                cursor_id=opt_str(args.get("cursor_id")),
            )
        if name == "cdp_network_mock":
            return await self.coordinator.cdp_network_mock(
                action=str(args.get("action", "list")),
                url_pattern=opt_str(args.get("url_pattern")),
                status=as_int(args.get("status", 200)),
                body=opt_str(args.get("body")),
                json_body=args.get("json_body"),
                headers=opt_str_dict(args.get("headers")),
                cursor_id=opt_str(args.get("cursor_id")),
            )
        if name == "cdp_locate_healed":
            return await self.coordinator.cdp_locate_healed(
                anchors=as_dict(args["anchors"]),
                action=str(args.get("action", "locate")),
                text=opt_str(args.get("text")),
                cursor_id=opt_str(args.get("cursor_id")),
                elements=opt_dict_list(args.get("elements")),
                domain=str(args.get("domain", "default")),
                cache_key=opt_str(args.get("cache_key")),
                use_cache=bool(args.get("use_cache", True)),
            )
        return None

    async def _call_swarm_tool(self, name: str, args: dict[str, object], target: TargetWindow | None) -> dict[str, object] | None:
        if name == "swarm_step":
            return await self.coordinator.swarm_step(
                goals=as_dict_list(args.get("goals", [])),
                confidence_threshold=as_float(args.get("confidence_threshold", 0.65)),
                allow_destructive=bool(args.get("allow_destructive", False)),
                allowed_hosts=opt_str_list(args.get("allowed_hosts")),
                target=target,
                step_index=as_int(args.get("step_index", 0)),
                coherence_dispersion=bool(args.get("coherence_dispersion", False)),
                cascade_mode=bool(args.get("cascade_mode", False)),
            )
        if name == "swarm_run":
            return await self.coordinator.swarm_run(
                goals=as_dict_list(args.get("goals", [])),
                max_steps=as_int(args.get("max_steps", 6)),
                confidence_threshold=as_float(args.get("confidence_threshold", 0.65)),
                allow_destructive=bool(args.get("allow_destructive", False)),
                allowed_hosts=opt_str_list(args.get("allowed_hosts")),
                target=target,
            )
        if name == "swarm_resume":
            return await self.coordinator.swarm_resume(
                cursor_id=str(args["cursor_id"]),
                decision=str(args["decision"]),
                override_action=opt_dict(args.get("override_action")),
                reason=opt_str(args.get("reason")),
                target=target,
            )
        if name == "swarm_fork":
            raw_mb = opt_dict(args.get("mitosis_bounds"))
            mb = {str(k): as_float(v) for k, v in raw_mb.items()} if raw_mb is not None else None
            return await self.coordinator.swarm_fork(
                branches=as_dict_list(args.get("branches", [])),
                collapse_on_win=bool(args.get("collapse_on_win", True)),
                confidence_threshold=as_float(args.get("confidence_threshold", 0.65)),
                target=target,
                split_lease=bool(args.get("split_lease", False)),
                mitosis_bounds=mb,
                seat_id=opt_str(args.get("seat_id")),
                fork_seats=bool(args.get("fork_seats", False)),
            )
        if name == "swarm_relay":
            return await self.coordinator.swarm_relay(
                stages=as_dict_list(args.get("stages", [])),
                target=target,
            )
        if name == "swarm_command":
            return await self.coordinator.swarm_command(
                utterance=str(args["utterance"]),
                x=opt_float(args.get("x")),
                y=opt_float(args.get("y")),
                target=target,
                cascade_mode=bool(args.get("cascade_mode", False)),
            )
        if name == "swarm_matrix":
            return await self.coordinator.swarm_matrix(
                realities=as_dict_list(args.get("realities", [])),
                actions=opt_dict_list(args.get("actions")),
                target=target,
                capture_ssim=bool(args.get("capture_ssim", True)),
            )
        if name == "swarm_physics_plan":
            return await self.coordinator.swarm_physics_plan(
                targets=as_dict_list(args.get("targets", [])),
                steps=as_int(args.get("steps", 4)),
                repulsion_radius=as_float(args.get("repulsion_radius", 44.0)),
                step_fraction=as_float(args.get("step_fraction", 0.4)),
                apply=bool(args.get("apply", False)),
                target=target,
                mode=str(args.get("mode", "boids")),
            )
        if name == "swarm_plan_dag":
            return await self.coordinator.swarm_plan_dag(
                nodes=as_dict_list(args.get("nodes", [])),
                title=str(args.get("title", "Swarm DAG")),
                execute=bool(args.get("execute", True)),
                sketch=bool(args.get("sketch", True)),
                target=target,
            )
        if name == "coop_set_human_bubble":
            return await self.coordinator.coop_set_human_bubble(
                x=as_float(args["x"]),
                y=as_float(args["y"]),
                radius=as_float(args.get("radius", 110.0)),
                active=bool(args.get("active", True)),
                target=target,
                human_id=opt_str(args.get("human_id")),
                room_id=opt_str(args.get("room_id")),
                display_name=opt_str(args.get("display_name")),
            )
        if name == "portal_teleport":
            return await self.coordinator.portal_teleport(
                source_cursor_id=str(args["source_cursor_id"]),
                dest_cursor_id=str(args["dest_cursor_id"]),
                key=str(args["key"]),
                value=args.get("value"),
                payload_type=str(args.get("payload_type", "auto")),
                channel=opt_str(args.get("channel")),
                dest_node=opt_str(args.get("dest_node")),
                pull_channel=bool(args.get("pull_channel", False)),
                extract_mode=opt_str(args.get("extract_mode")),
                paste_dest=bool(args.get("paste_dest", False)),
                dest_ref=opt_str(args.get("dest_ref")),
                source_path=opt_str(args.get("source_path")),
                dest_filename=opt_str(args.get("dest_filename")),
                dest_dir=opt_str(args.get("dest_dir")),
                max_file_bytes=as_int(args.get("max_file_bytes", 10 * 1024 * 1024)),
                upload_dest_ref=opt_str(args.get("upload_dest_ref")),
                target=target,
            )
        if name == "blackboard_sketch":
            return self.coordinator.blackboard_sketch(
                action=str(args.get("action", "draw")),
                title=opt_str(args.get("title")),
                nodes=opt_dict_list(args.get("nodes")),
                edges=opt_dict_list(args.get("edges")),
                callouts=opt_dict_list(args.get("callouts")),
            )
        return None

    async def _call_qa_vision_tool(self, name: str, args: dict[str, object], target: TargetWindow | None) -> dict[str, object] | None:
        if name == "qa_race_test":
            return await self.coordinator.qa_race_test(
                scenario=str(args["scenario"]),
                targets=as_dict_list(args.get("targets", [])),
                cursor_ids=opt_str_list(args.get("cursor_ids")),
                iterations=as_int(args.get("iterations", 1)),
                target=target,
                observe=bool(args.get("observe", True)),
            )
        if name == "qa_chaos_swarm":
            return await self.coordinator.qa_chaos_swarm(
                url=opt_str(args.get("url")),
                targets=opt_dict_list(args.get("targets")),
                cursor_count=as_int(args.get("cursor_count", 6)),
                duration_ms=as_int(args.get("duration_ms", 800)),
                network_chaos=bool(args.get("network_chaos", False)),
                layout_audit=bool(args.get("layout_audit", True)),
                target=target,
            )
        if name == "course_benchmark":
            return await self.coordinator.course_benchmark(
                cdp_url=opt_str(args.get("cdp_url")),
                preset=opt_str(args.get("preset")),
                target=target,
            )
        if name == "ghost_compare":
            return self.coordinator.ghost_compare(
                baseline_name=str(args["baseline_name"]),
                current_events=opt_dict_list(args.get("current_events")),
                tolerance_px=as_float(args.get("tolerance_px", 24.0)),
                tolerance_ms=as_float(args.get("tolerance_ms", 50.0)),
            )
        if name == "vision_diff_hotspots":
            return await self.coordinator.vision_diff_hotspots(
                image_a_path=opt_str(args.get("image_a_path")),
                image_b_path=opt_str(args.get("image_b_path")),
                image_a_b64=opt_str(args.get("image_a_b64")),
                image_b_b64=opt_str(args.get("image_b_b64")),
                cursor_id=opt_str(args.get("cursor_id")),
                delay_ms=as_int(args.get("delay_ms", 250)),
                threshold=as_int(args.get("threshold", 24)),
                cell_size=as_int(args.get("cell_size", 16)),
            )
        if name == "vision_locate_template":
            return await self.coordinator.vision_locate_template(
                template_path=opt_str(args.get("template_path")),
                template_b64=opt_str(args.get("template_b64")),
                screen_path=opt_str(args.get("screen_path")),
                screen_b64=opt_str(args.get("screen_b64")),
                cursor_id=opt_str(args.get("cursor_id")),
                min_score=as_float(args.get("min_score", 0.75)),
                click=bool(args.get("click", False)),
                target=target,
            )
        if name == "vision_predict_intercept":
            raw_roi = opt_dict(args.get("roi"))
            roi = {str(k): as_int(v) for k, v in raw_roi.items()} if raw_roi is not None else None
            return await self.coordinator.vision_predict_intercept(
                image_a_b64=opt_str(args.get("image_a_b64")),
                image_b_b64=opt_str(args.get("image_b_b64")),
                image_a_path=opt_str(args.get("image_a_path")),
                image_b_path=opt_str(args.get("image_b_path")),
                roi=roi,
                search_radius=as_int(args.get("search_radius", 24)),
                dt_ms=as_float(args.get("dt_ms", 100.0)),
                lead_ms=as_float(args.get("lead_ms", 100.0)),
                cursor_id=opt_str(args.get("cursor_id")),
                click=bool(args.get("click", False)),
                target=target,
            )
        if name == "vision_ssim_diff":
            return await self.coordinator.vision_ssim_diff(
                image_a_path=opt_str(args.get("image_a_path")),
                image_b_path=opt_str(args.get("image_b_path")),
                image_a_b64=opt_str(args.get("image_a_b64")),
                image_b_b64=opt_str(args.get("image_b_b64")),
            )
        if name == "vision_watch":
            watch_roi = args.get("roi")
            roi_val = [as_int(v) for v in watch_roi] if isinstance(watch_roi, list) else None
            return await self.coordinator.vision_watch(
                action=str(args.get("action", "status")),
                watcher_id=opt_str(args.get("watcher_id")),
                name=opt_str(args.get("name")),
                cursor_id=opt_str(args.get("cursor_id")),
                roi=roi_val,
                threshold=as_float(args.get("threshold", 0.08)),
                image_path=opt_str(args.get("image_path")),
                image_b64=opt_str(args.get("image_b64")),
                auto_poll=bool(args.get("auto_poll", False)),
                interval_ms=as_int(args.get("interval_ms", 500)),
            )
        if name == "overlay_render_frame":
            return self.coordinator.overlay_render_frame(
                width=as_int(args.get("width", 640)),
                height=as_int(args.get("height", 360)),
                include_png_b64=bool(args.get("include_png_b64", True)),
            )
        return None

    async def _call_ops_fleet_tool(self, name: str, args: dict[str, object], target: TargetWindow | None) -> dict[str, object] | None:
        if name == "host_bridge_status":
            raw_ports = args.get("probe_ports")
            ports = [as_int(p) for p in raw_ports] if isinstance(raw_ports, list) and raw_ports else [9222, 9223, 9229]
            return await get_host_bridge_status(probe_ports=ports)
        if name == "tuning_set":
            return self.coordinator.set_tuning(
                preset=opt_str(args.get("preset")),
                overrides=opt_dict(args.get("overrides")),
            )
        if name == "policy_set":
            if "capability_manifest" in args or "taint_enforcement" in args:
                return self.coordinator.handle_policy_extension(args)
            raw_bd = args.get("block_destructive")
            raw_rs = args.get("redact_secrets")
            return self.coordinator.set_policy(
                allowed_hosts=opt_str_list(args.get("allowed_hosts")),
                block_destructive=bool(raw_bd) if raw_bd is not None else None,
                redact_secrets=bool(raw_rs) if raw_rs is not None else None,
                default_lease_ttl_s=opt_float(args.get("default_lease_ttl_s")),
            )
        if name == "trace_control":
            action = str(args["action"])
            ext_trace = self.coordinator.trace_control(action, args)
            if ext_trace is not None:
                return ext_trace
            if action == "start":
                out = self.coordinator.tracer.start(path=opt_str(args.get("path")))
                if args.get("record_video"):
                    cdp = self.coordinator._active_cdp()
                    if cdp is not None and cdp.is_available():
                        from .screencast import CdpScreencastSession

                        sc = CdpScreencastSession(cdp, fps=as_float(args.get("video_fps", 30.0)))
                        await sc.start()
                        self._active_screencast: CdpScreencastSession | None = sc
                        self._active_video_path: str = str(args.get("video_path") or "trace_video.mp4")
                        out["recording_video"] = True
                return out
            if action == "stop":
                out = self.coordinator.tracer.stop()
                sc_active = getattr(self, "_active_screencast", None)
                if sc_active is not None:
                    vpath = getattr(self, "_active_video_path", "trace_video.mp4")
                    out["video"] = await sc_active.stop(vpath, events=self.coordinator.tracer.export_events(limit=200).get("events"))
                    self._active_screencast = None
                return out
            if action == "export":
                return self.coordinator.tracer.export_events(limit=as_int(args.get("limit", 200)))
            return self.coordinator.tracer.status()
        if name == "reflex_manage":
            return await self.coordinator.reflex_manage(
                action=str(args["action"]),
                name=opt_str(args.get("name")),
                steps=opt_dict_list(args.get("steps")),
                fallback_to_jev=bool(args.get("fallback_to_jev", True)),
                target=target,
            )
        if name == "mesh_dispatch":
            return await self.coordinator.mesh_dispatch(
                action=str(args["action"]),
                name=opt_str(args.get("name")),
                url=opt_str(args.get("url")),
                auth_token=opt_str(args.get("auth_token")),
                weight=as_int(args.get("weight", 1)),
                max_browsers=as_int(args.get("max_browsers", 10)),
                tags=opt_str_list(args.get("tags")),
                strategy=str(args.get("strategy", "capacity")),
                retry_failover=bool(args.get("retry_failover", True)),
                required_tag=opt_str(args.get("required_tag")),
                tool_name=opt_str(args.get("tool_name")),
                calls=opt_dict_list(args.get("calls")),
            )
        if name == "fleet_manage":
            return await self.coordinator.fleet_manage(
                action=str(args.get("action", "status")),
                count=opt_int(args.get("count")),
                isolation=str(args.get("isolation", "context")),
                contexts_per_browser=as_int(args.get("contexts_per_browser", 5)),
                headless=bool(args.get("headless", True)),
                base_url=str(args.get("base_url", "about:blank")),
                name=opt_str(args.get("name")),
                url=opt_str(args.get("url")),
                auth_token=opt_str(args.get("auth_token")),
                weight=as_int(args.get("weight", 1)),
                max_browsers=as_int(args.get("max_browsers", 10)),
                tags=opt_str_list(args.get("tags")),
                tool_name=opt_str(args.get("tool_name")),
                calls=opt_dict_list(args.get("calls")),
                urls=opt_str_list(args.get("urls")),
                strategy=str(args.get("strategy", "capacity")),
                retry_failover=bool(args.get("retry_failover", True)),
                extra=args,
            )
        if name == "playbook_manage":
            return await self.coordinator.playbook_manage(
                action=str(args.get("action", "list")),
                name=opt_str(args.get("name")),
                steps=opt_dict_list(args.get("steps")),
                params=opt_dict(args.get("params")),
                description=str(args.get("description", "")),
                fallback_to_jev=bool(args.get("fallback_to_jev", True)),
                target=target,
            )
        if name == "mission_control_status":
            return self.coordinator.mission_control_status()
        if name == "native_engine_status":
            return self.coordinator.native_engine_status(
                run_bench=bool(args.get("run_bench", False)),
                cursors=as_int(args.get("cursors", 64)),
                frames=as_int(args.get("frames", 40)),
            )
        if name == "memory_manage":
            return self.coordinator.memory_manage(
                action=str(args.get("action", "list")),
                domain=opt_str(args.get("domain")),
                key=opt_str(args.get("key")),
                success=bool(args.get("success", True)),
                latency_ms=as_float(args.get("latency_ms", 0.0)),
                selector=opt_str(args.get("selector")),
                note=str(args.get("note", "")),
            )
        if name == "trace_compile_playbook":
            return await self.coordinator.trace_compile_playbook(
                name=str(args["name"]),
                events=opt_dict_list(args.get("events")),
                parameterize=bool(args.get("parameterize", True)),
            )
        return None

    async def _call_checked(
        self, name: str, args: dict[str, object], target: TargetWindow | None
    ) -> dict[str, object]:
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
            cursor_id=opt_str(args.get("cursor_id")),
            target=target,
            ref=opt_str(args.get("ref")),
        )

    async def _call_tool(self, name: str, args: dict[str, object]) -> dict[str, object]:
        import time

        from .otlp_export import new_span_id, new_trace_id, record_tool_otlp

        otlp_active = getattr(self.coordinator, "_otlp_exporter", None) is not None
        start_ns = time.time_ns() if otlp_active else 0
        trace_id = new_trace_id() if otlp_active else ""
        span_id = new_span_id() if otlp_active else ""
        target = TargetWindow.from_dict(opt_dict(args.get("target")))
        try:
            if args.get("expect") is not None:
                res = await self._call_checked(name, args, target)
                if otlp_active:
                    record_tool_otlp(self.coordinator, name, args, start_ns, trace_id, span_id, result=res)
                return res
            for dispatcher in (
                self._call_pool_cursor_tool,
                self._call_cdp_core_tool,
                self._call_cdp_advanced_tool,
                self._call_swarm_tool,
                self._call_qa_vision_tool,
                self._call_ops_fleet_tool,
            ):
                dispatched = await dispatcher(name, args, target)
                if dispatched is not None:
                    if otlp_active:
                        record_tool_otlp(self.coordinator, name, args, start_ns, trace_id, span_id, result=dispatched)
                    return dispatched
            raise KeyError(f"Unknown tool: {name!r}")
        except Exception as exc:
            if otlp_active:
                record_tool_otlp(self.coordinator, name, args, start_ns, trace_id, span_id, error_message=str(exc))
            raise

    def _read_resource(self, uri: str) -> dict[str, object]:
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
    ) -> dict[str, object]:
        """Build an MCP notifications/progress payload."""
        params: dict[str, object] = {"progressToken": token, "progress": progress}
        if total is not None:
            params["total"] = total
        if message is not None:
            params["message"] = message
        return {"jsonrpc": "2.0", "method": "notifications/progress", "params": params}

    async def handle_message(self, msg: dict[str, object]) -> dict[str, object] | None:
        """Process one decoded JSON-RPC 2.0 request or notification."""
        return await handle_protocol_message(
            msg,
            tools=self._tools,
            read_resource=self._read_resource,
            call_tool=self._call_tool,
        )

    async def run_stdio(self) -> None:
        """Serve newline-delimited JSON-RPC 2.0 messages on stdin/stdout."""
        await run_stdio_loop(self.handle_message)
