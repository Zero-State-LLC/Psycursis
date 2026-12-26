"""CDP tab, DOM, network, context, session, and self-healing locator mixin for MultiCursorCoordinator."""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import time
from collections.abc import Awaitable, Callable
from typing import TYPE_CHECKING, Any

from ._types import as_dict_list, as_float, as_int, opt_dict
from .action_cache import ActionCache, extract_with_schema
from .action_checks import Expectation, check_page_first, parse_expect, run_checked
from .annotator import plan_annotations, push_live_annotations, render_annotated_png
from .auth_profiles import AuthProfileStore
from .ax_snapshot import fetch_cdp_ax_tree, format_ax_snapshot, merge_ax_names_into_elements
from .backends.cdp import (
    CdpMultiPointerBackend,
    close_cdp_tab,
    create_cdp_tab,
    create_cdp_window,
    create_isolated_cdp_tab,
    list_cdp_targets,
    list_cdp_windows,
    send_browser_cdp,
    set_window_bounds,
)
from .backends.cdp_extensions import (
    get_env_download_dir,
    summarize_download_dir,
    validate_upload_files,
    wait_for_download_file,
)
from .browser_launcher import discover_all_running_cdp
from .diff_engine import BaselineStore, diff_screenshots, diff_snapshots
from .healer import ElementFingerprint, resolve_against_elements
from .models import CursorSlot, TargetWindow
from .policy import enforce_url_policy, redact_sensitive_data
from .windows import compute_window_layout

logger = logging.getLogger(__name__)


class CoordinatorCdpMixin:
    """Browser/CDP operations mixed into MultiCursorCoordinator."""

    if TYPE_CHECKING:
        def __getattr__(self, name: str) -> Any: ...

    async def cdp_list_tabs(self, cdp_url: str | None = None) -> dict[str, object]:
        """List open Chromium/Electron targets at `cdp_url`."""
        url = cdp_url or self.default_target.cdp_url or (
            self.cdp_backend.cdp_url if self.cdp_backend else None
        )
        if not url:
            raise ValueError("cdp_url is required (no active CDP endpoint configured)")
        tabs = await list_cdp_targets(url)
        return {"cdp_url": url, "count": len(tabs), "tabs": tabs}

    async def cdp_attach_tabs(
        self,
        cdp_url: str | None = None,
        mapping: dict[str, str] | None = None,
        mode: str = "pointer",
        isolate_contexts: bool = False,
        url: str = "about:blank",
    ) -> dict[str, object]:
        """Attach pool cursors to individual browser tabs (1 cursor = 1 tab, optionally isolated contexts)."""
        if not self.slots:
            raise RuntimeError("Cursor pool is empty — call pool_init first")
        base_url = cdp_url or self.default_target.cdp_url or (
            self.cdp_backend.cdp_url if self.cdp_backend else None
        )
        if not base_url:
            raise ValueError("cdp_url is required (no active CDP endpoint configured)")

        cursor_ids = list(self.slots.keys())
        if isolate_contexts:
            if url and url != "about:blank":
                self._assert_url_allowed(url)
            assignments: list[dict[str, object]] = []
            for cid in cursor_ids:
                meta = await create_isolated_cdp_tab(base_url, url=url)
                ctx_id = str(meta["browser_context_id"])
                self.context_registry.register(
                    ctx_id,
                    label=cid,
                    cursor_ids=[cid],
                    isolated=True,
                )
                self._auto_isolated_contexts.append((base_url, ctx_id))
                await self.cdp_pool.attach_single_cursor(cid, meta, mode=mode)
                self.slots[cid].cdp_target_id = meta["target_id"]
                assignments.append(
                    {
                        "cursor_id": cid,
                        "target_id": meta["target_id"],
                        "browser_context_id": ctx_id,
                        "isolated": True,
                        "title": meta.get("title", ""),
                        "url": meta.get("url", url),
                    }
                )
            return {
                "cdp_url": base_url,
                "mode": mode,
                "isolated": True,
                "attached_tabs": len(assignments),
                "assignments": assignments,
            }

        resolved_mapping: dict[str, str] | None = None
        if mapping:
            resolved_mapping = {
                self._resolve_slot(k).cursor_id: str(v) for k, v in mapping.items()
            }
        result = await self.cdp_pool.attach_tabs(
            cdp_url=base_url,
            cursor_ids=cursor_ids,
            mapping=resolved_mapping,
            mode=mode,
        )
        for item in result["assignments"]:
            cid = item["cursor_id"]
            if cid in self.slots:
                self.slots[cid].cdp_target_id = item["target_id"]
        return result

    def _assert_url_allowed(self, url: str, allowed_hosts: list[str] | None = None) -> None:
        hosts = allowed_hosts if allowed_hosts is not None else (self.policy.allowed_hosts or self.allowed_hosts)
        enforce_url_policy(url, hosts)

    def _require_cdp(
        self, cursor_id: str | None = None
    ) -> tuple[CursorSlot | None, CdpMultiPointerBackend]:
        slot: CursorSlot | None = None
        if cursor_id is not None:
            slot = self._resolve_slot(cursor_id)
            cdp = self._cdp_for_cursor(slot, self.default_target)
        elif self.cdp_backend is not None and self.cdp_backend.is_available():
            cdp = self.cdp_backend
        elif self.cdp_pool.all_backends():
            cdp = self.cdp_pool.all_backends()[0]
        else:
            cdp = None
        if cdp is None:
            raise RuntimeError(
                "No active CDP backend. Pass cdp_url to pool_init or call cdp_attach_tabs."
            )
        return slot, cdp

    async def _ensure_cdp(
        self, cursor_id: str | None = None
    ) -> tuple[CursorSlot | None, CdpMultiPointerBackend]:
        pooled = self.cdp_pool.backend_for_cursor(cursor_id) if cursor_id is not None else None
        if (
            pooled is None
            and self.cdp_backend is not None
            and not self.cdp_backend.is_available()
            and getattr(self.cdp_backend, "_ws", None) is None
            and getattr(self.cdp_backend, "_reader_task", None) is None
            and not getattr(self.cdp_backend, "_lost", "")
            and callable(getattr(self.cdp_backend, "start", None))
        ):
            await self.cdp_backend.start()
        return self._require_cdp(cursor_id)

    def _active_cdp(self, cursor_id: str | None = None, target: TargetWindow | None = None) -> CdpMultiPointerBackend | None:
        resolved = self._resolve_target(target)
        if cursor_id is not None:
            slot = self._resolve_slot(cursor_id)
            return self._cdp_for_cursor(slot, resolved)
        if self._cdp_active_for(resolved):
            return self.cdp_backend
        pooled = self.cdp_pool.all_backends()
        return pooled[0] if pooled else None

    def _prepare_check(
        self, expect: object, cursor_id: str | None, target: TargetWindow | None
    ) -> tuple[Expectation, CdpMultiPointerBackend]:
        """Validate `expect` and find the page to watch. Raises before anything is done."""
        wanted = parse_expect(expect)
        cdp = self._active_cdp(cursor_id, target)
        if cdp is None:
            raise RuntimeError(
                "expect needs a browser page, so nothing was done. "
                "Pass cdp_url to pool_init or call cdp_attach_tabs, or leave out expect."
            )
        return wanted, cdp

    async def _prepare_batch_checks(
        self, actions: list[dict[str, object]], target: TargetWindow | None
    ) -> None:
        """Check every `expect` of a batch against its page. Raises before anything is done."""
        pages: dict[int, tuple[CdpMultiPointerBackend, list[Expectation]]] = {}
        for act in actions:
            if act.get("expect") is not None:
                own_target = TargetWindow.from_dict(opt_dict(act.get("target"))) or target
                wanted, cdp = self._prepare_check(act["expect"], str(act["cursor_id"]), own_target)
                pages.setdefault(id(cdp), (cdp, []))[1].append(wanted)
        await asyncio.gather(*(check_page_first(cdp, wanted) for cdp, wanted in pages.values()))

    async def act_and_check(
        self,
        act: Callable[[], Awaitable[dict[str, object]]],
        expect: object,
        *,
        kind: str,
        cursor_id: str | None = None,
        target: TargetWindow | None = None,
        ref: str | None = None,
    ) -> dict[str, object]:
        """Run one action and add a `check` that says whether the page showed the expected result."""
        wanted, cdp = self._prepare_check(expect, cursor_id, target)
        result, check = await run_checked(
            cdp, wanted, act, ref=ref, leaves_page=kind == "cdp_navigate"
        )
        if self.policy.redact_secrets:
            check = redact_sensitive_data(check)
        self.tracer.record(
            "check",
            {
                "cursor_id": cursor_id,
                "action": kind,
                "ok": check["ok"],
                "expected": sorted(wanted.conditions),
                "missing": check.get("missing", {}),
                "waited_ms": check["waited_ms"],
            },
        )
        return {**result, "check": check}

    async def cdp_navigate(
        self,
        url: str,
        cursor_id: str | None = None,
        wait_ms: int = 8000,
    ) -> dict[str, object]:
        self._assert_url_allowed(url)
        _slot, cdp = self._require_cdp(cursor_id)
        return await cdp.navigate(url, wait_ms=wait_ms)

    async def cdp_new_tab(
        self,
        url: str = "about:blank",
        cdp_url: str | None = None,
        cursor_id: str | None = None,
        mode: str = "hybrid",
        isolated: bool = False,
        context_id: str | None = None,
    ) -> dict[str, object]:
        self._assert_url_allowed(url)
        base_url = cdp_url or self.default_target.cdp_url or (
            self.cdp_backend.cdp_url if self.cdp_backend else None
        )
        if not base_url:
            raise ValueError("cdp_url is required (no active CDP endpoint configured)")
        if isolated or context_id:
            meta = await create_isolated_cdp_tab(
                base_url, url=url, browser_context_id=context_id
            )
            ctx_id = str(meta["browser_context_id"])
            self.context_registry.register(
                ctx_id,
                label=cursor_id or ctx_id,
                cursor_ids=[cursor_id] if cursor_id else [],
                isolated=True,
            )
            if meta.get("created_context"):
                self._auto_isolated_contexts.append((base_url, ctx_id))
        else:
            meta = await create_cdp_tab(base_url, url=url)
        if cursor_id is not None:
            slot = self._resolve_slot(cursor_id)
            await self.cdp_pool.attach_single_cursor(slot.cursor_id, meta, mode=mode)
            slot.cdp_target_id = meta["target_id"]
        return {**meta, "bound_cursor": cursor_id}

    async def cdp_close_tab(
        self, target_id: str, cdp_url: str | None = None
    ) -> dict[str, object]:
        base_url = cdp_url or self.default_target.cdp_url or (
            self.cdp_backend.cdp_url if self.cdp_backend else None
        )
        if not base_url:
            raise ValueError("cdp_url is required (no active CDP endpoint configured)")
        await self.cdp_pool.detach_target(target_id)
        for slot in self.slots.values():
            if slot.cdp_target_id == target_id:
                slot.cdp_target_id = None
        return await close_cdp_tab(base_url, target_id)

    async def cdp_press_key(
        self,
        cursor_id: str,
        key: str,
        modifiers: list[str] | None = None,
    ) -> dict[str, object]:
        slot, cdp = self._require_cdp(cursor_id)
        assert slot is not None
        return await cdp.press_key(key, modifiers=modifiers)

    async def cdp_select_option(
        self, cursor_id: str, ref: str, value: str
    ) -> dict[str, object]:
        slot, cdp = self._require_cdp(cursor_id)
        assert slot is not None
        return await cdp.select_option(slot, ref, value)

    async def cdp_wait_for(
        self,
        cursor_id: str | None = None,
        selector: str | None = None,
        text: str | None = None,
        timeout_ms: int = 5000,
        poll_ms: int = 120,
    ) -> dict[str, object]:
        _slot, cdp = self._require_cdp(cursor_id)
        return await cdp.wait_for(
            selector=selector, text=text, timeout_ms=timeout_ms, poll_ms=poll_ms
        )

    async def cdp_extract(
        self,
        cursor_id: str | None = None,
        mode: str = "text",
        max_chars: int = 4000,
        schema: dict[str, object] | None = None,
    ) -> dict[str, object]:
        _slot, cdp = self._require_cdp(cursor_id)
        data = await cdp.extract(mode=mode, max_chars=max_chars)
        if schema and isinstance(schema, dict):
            snap = await cdp.snapshot_dom(max_elements=120)
            extracted = extract_with_schema(
                as_dict_list(snap["elements"]) if isinstance(snap.get("elements"), list) else [],
                str(data.get("text") or ""),
                schema,
            )
            data = {**data, "structured": extracted}
        return redact_sensitive_data(data) if self.policy.redact_secrets else data

    async def cdp_screenshot(
        self,
        cursor_id: str | None = None,
        fmt: str = "png",
        quality: int = 80,
        full_page: bool = False,
        out_path: str | None = None,
        annotate: bool = False,
        goal: str | None = None,
        annotations: list[dict[str, object]] | None = None,
        annotate_strategy: str = "auto",
        max_annotations: int = 12,
        show_live_annotations: bool = False,
        save_baseline: str | None = None,
        diff_baseline: str | None = None,
    ) -> dict[str, object]:
        slot, cdp = await self._ensure_cdp(cursor_id)
        res = await cdp.screenshot(
            fmt=fmt, quality=quality, full_page=full_page, out_path=out_path
        )
        raw_b64 = res.get("data_base64")
        raw_bytes = base64.b64decode(raw_b64) if isinstance(raw_b64, str) and raw_b64 else None
        if raw_bytes is None and out_path:
            from pathlib import Path

            p = Path(out_path)
            if p.is_file():
                raw_bytes = p.read_bytes()
        is_png = str(fmt or "png").lower() == "png"
        if raw_bytes is not None and is_png and (save_baseline or diff_baseline):
            store = BaselineStore()
            if save_baseline:
                store.save_screenshot(save_baseline, raw_bytes)
                res["baseline_saved"] = save_baseline
            if diff_baseline:
                base_png = store.load_screenshot(diff_baseline)
                if base_png is not None:
                    res["diff"] = diff_screenshots(base_png, raw_bytes)
                else:
                    res["diff"] = {"changed": False, "error": f"baseline_not_found:{diff_baseline}"}
        if (annotate or show_live_annotations) and raw_bytes is not None and is_png:
            snap = await cdp.snapshot_dom(max_elements=120)
            plan = await plan_annotations(
                as_dict_list(snap["elements"]) if isinstance(snap.get("elements"), list) else [],
                goal=goal,
                annotations=annotations,
                strategy=annotate_strategy,
                max_annotations=max_annotations,
                jev_client=getattr(self, "jev_client", None),
            )
            items = as_dict_list(plan["annotations"]) if isinstance(plan.get("annotations"), list) else []
            res["annotation_plan"] = plan
            if show_live_annotations:
                push_live_annotations(cdp, slot, items)
            if annotate and items:
                annotated_png = render_annotated_png(raw_bytes, items, show_legend=True)
                res["data_base64"] = base64.b64encode(annotated_png).decode("ascii")
                res["annotated"] = True
                if out_path:
                    from pathlib import Path

                    Path(out_path).write_bytes(annotated_png)
        return res

    async def cdp_snapshot(
        self,
        cursor_id: str | None = None,
        max_elements: int = 120,
        all_tabs: bool = False,
        format: str = "json",
        interactive_only: bool = False,
        compact: bool = False,
        selector: str | None = None,
        save_baseline: str | None = None,
        diff_baseline: str | None = None,
        include_webmcp: bool = False,
    ) -> dict[str, object]:
        """Return interactive DOM elements stamped with `data-cua-ref='e1..eN'` (single tab or all attached tabs)."""
        if all_tabs:
            cursor_ids = list(self.slots.keys())
            targets: list[tuple[str, CdpMultiPointerBackend]] = []
            for cid in cursor_ids:
                b = self.cdp_pool.backend_for_cursor(cid)
                if b is not None:
                    targets.append((cid, b))
            if (
                not targets
                and self.cdp_backend is not None
                and not self.cdp_backend.is_available()
                and getattr(self.cdp_backend, "_ws", None) is None
                and getattr(self.cdp_backend, "_reader_task", None) is None
                and not getattr(self.cdp_backend, "_lost", "")
                and callable(getattr(self.cdp_backend, "start", None))
            ):
                await self.cdp_backend.start()
            if not targets and self.cdp_backend is not None and self.cdp_backend.is_available():
                targets.append(("default", self.cdp_backend))
            if not targets:
                raise RuntimeError("No active CDP backend. Pass cdp_url to pool_init or call cdp_attach_tabs.")

            async def _snap_one(cid: str, backend: CdpMultiPointerBackend) -> tuple[str, dict[str, object]]:
                try:
                    return cid, await backend.snapshot_dom(max_elements=max_elements)
                except Exception as exc:
                    return cid, {"ok": False, "error": str(exc)}

            results = await asyncio.gather(*(_snap_one(cid, b) for cid, b in targets))
            tabs = dict(results)
            return {"all_tabs": True, "count": len(tabs), "tabs": tabs}

        _slot, cdp = await self._ensure_cdp(cursor_id)
        snap = await cdp.snapshot_dom(max_elements=max_elements)
        raw_elems = snap.get("elements")
        elems = list(raw_elems) if isinstance(raw_elems, list) else []
        if save_baseline or diff_baseline:
            store = BaselineStore()
            if save_baseline:
                store.save_snapshot(save_baseline, elems, url=str(snap.get("url") or ""))
                snap["baseline_saved"] = save_baseline
            if diff_baseline:
                prev = store.load_snapshot(diff_baseline)
                if prev is not None:
                    snap["diff"] = diff_snapshots(as_dict_list(prev["elements"]) if isinstance(prev.get("elements"), list) else [], elems)
                else:
                    snap["diff"] = {"changed": False, "error": f"baseline_not_found:{diff_baseline}"}
        fmt = str(format or "json").lower()
        if fmt == "webmcp":
            from .webmcp import discover_webmcp_tools

            webmcp_res = await discover_webmcp_tools(cdp)
            return {"ok": True, "format": "webmcp", "url": str(snap.get("url") or ""), **webmcp_res}
        if fmt == "ax_compact" or interactive_only or compact or selector:
            ax_nodes = await fetch_cdp_ax_tree(cdp)
            merge_ax_names_into_elements(elems, ax_nodes)
            ax = format_ax_snapshot(
                elems,
                interactive_only=bool(interactive_only or fmt == "ax_compact"),
                compact=bool(compact or fmt == "ax_compact"),
                selector=selector,
                max_elements=max_elements,
                url=str(snap.get("url") or ""),
                title=str(snap.get("title") or ""),
            )
            snap.update(ax)
        if include_webmcp:
            from .webmcp import discover_webmcp_tools

            snap["webmcp"] = await discover_webmcp_tools(cdp)
        return snap

    async def cdp_discover_webmcp(self, cursor_id: str | None = None) -> dict[str, object]:
        """Discover imperative (`navigator.modelContext`) and declarative (`form[toolname]`) WebMCP tools."""
        from .webmcp import discover_webmcp_tools

        _slot, cdp = self._require_cdp(cursor_id)
        if cdp is None:
            return {"ok": True, "tool_count": 0, "imperative_count": 0, "declarative_count": 0, "tools": []}
        return await discover_webmcp_tools(cdp)

    async def cdp_call_webmcp(
        self,
        cursor_id: str | None = None,
        tool_name: str = "",
        arguments: dict[str, object] | None = None,
        allow_destructive: bool = False,
    ) -> dict[str, object]:
        """Invoke a discovered W3C WebMCP tool with SecurityPolicy checks and visual feedback."""
        from .webmcp import call_webmcp_tool

        slot, cdp = self._require_cdp(cursor_id)
        if cdp is None:
            return {"ok": False, "tool_name": tool_name, "error": "No active CDP backend"}
        res = await call_webmcp_tool(
            cdp,
            tool_name,
            arguments or {},
            policy=self.policy,
            allow_destructive=allow_destructive,
        )
        if slot is not None:
            try:
                cdp.send_visual_signal(
                    slot,
                    {
                        "intent": f"webmcp:{tool_name}",
                        "confidence": 1.0 if res.get("ok") else 0.0,
                        "ttl_ms": 1400,
                    },
                )
            except (OSError, RuntimeError, ValueError, TypeError, AttributeError) as exc:
                logger.debug("webmcp_call visual signal failed: %s", exc)
        self.tracer.record("webmcp_call", {"cursor_id": slot.cursor_id if slot else None, "tool_name": tool_name, "ok": bool(res.get("ok"))})
        self.event_bus.publish("webmcp_call", {"cursor_id": slot.cursor_id if slot else None, "tool_name": tool_name, "ok": bool(res.get("ok"))})
        return res

    async def cdp_layout_audit(
        self, cursor_id: str | None = None, highlight: bool = True
    ) -> dict[str, object]:
        """Run spatial overlap, clipped-text, and offscreen geometry audit."""
        try:
            _slot, cdp = self._require_cdp(cursor_id)
        except RuntimeError:
            return {
                "source": "no_cdp_backend",
                "overlap_count": 0,
                "clipped_count": 0,
                "offscreen_count": 0,
                "overlaps": [],
                "clipped": [],
                "offscreen": [],
            }
        audit = await cdp.layout_audit(highlight=highlight)
        self.tracer.record(
            "layout_audit",
            {
                "overlap_count": audit.get("overlap_count", 0),
                "clipped_count": audit.get("clipped_count", 0),
                "offscreen_count": audit.get("offscreen_count", 0),
            },
        )
        return {"source": "cdp_layout_radar", **audit}

    async def cdp_network_fault(
        self,
        action: str = "list",
        cursor_id: str | None = None,
        rules: list[dict[str, object]] | None = None,
        target: TargetWindow | None = None,
    ) -> dict[str, object]:
        """Inject, list, or clear CDP Fetch fault-injection rules (503, delay, offline drops)."""
        cdp = self._active_cdp(cursor_id=cursor_id, target=target)
        if cdp is None:
            return {"active": False, "rule_count": 0, "total_hits": 0, "rules": [], "cdp_attached": False}
        if action == "set":
            res = await cdp.set_network_faults(list(rules or []))
            cdp.send_visual_signal(None, {"fault_level": 0.45 if res["active"] else 0.0, "ttl_ms": 3000})
        elif action == "clear":
            res = await cdp.clear_network_faults()
            cdp.send_visual_signal(None, {"fault_level": 0.0})
        elif action == "list":
            res = cdp.list_network_faults()
        else:
            raise ValueError(f"Unsupported cdp_network_fault action: {action!r} (expected set|clear|list)")
        res["cdp_attached"] = True
        self.event_bus.publish("network_fault", {"action": action, "active": res["active"], "rule_count": res["rule_count"]})
        return res

    async def cdp_state_checkpoint(
        self,
        action: str = "list",
        name: str | None = None,
        cursor_id: str | None = None,
        dest_cursor_ids: list[str] | None = None,
        target: TargetWindow | None = None,
    ) -> dict[str, object]:
        """Save, restore, clone, list, or delete named browser state checkpoints."""
        if action == "list":
            items = self.checkpoints.list_checkpoints()
            return {"count": len(items), "checkpoints": items}
        if action == "delete":
            if not name:
                raise ValueError("cdp_state_checkpoint delete requires 'name'")
            return {"deleted": self.checkpoints.delete(name), "name": name}
        if action == "save":
            if not name:
                raise ValueError("cdp_state_checkpoint save requires 'name'")
            cdp = self._active_cdp(cursor_id=cursor_id, target=target)
            if cdp is not None:
                state = await cdp.capture_state()
            else:
                state = {
                    "url": str(self.default_target.cdp_url or "mock://local"),
                    "title": "Psycursis Session",
                    "cookies": [],
                    "local_storage": dict(self.blackboard.snapshot().get("keys") or {}),
                    "session_storage": {},
                    "scroll": {"x": 0, "y": 0},
                    "forms": [],
                }
            summary = self.checkpoints.save(name, state)
            self.event_bus.publish("checkpoint", {"action": "save", "name": name})
            return {"saved": True, "checkpoint": summary}
        if action in {"restore", "clone"}:
            if not name:
                raise ValueError(f"cdp_state_checkpoint {action} requires 'name'")
            snap = self.checkpoints.get(name)
            if snap is None:
                raise KeyError(f"Unknown checkpoint: {name!r}")
            targets = (
                list(dest_cursor_ids)
                if dest_cursor_ids
                else ([cursor_id] if cursor_id else [None])
            )
            results: list[dict[str, object]] = []
            for cid in targets:
                cdp = self._active_cdp(cursor_id=cid, target=target)
                if cdp is not None:
                    res = await cdp.restore_state(snap)
                else:
                    res = {"ok": True, "mode": "simulated", "restored_fields": len(snap.get("forms") or [])}
                results.append({"cursor_id": cid, "result": res})
            self.event_bus.publish("checkpoint", {"action": action, "name": name, "targets": len(results)})
            return {"restored": True, "name": name, "count": len(results), "results": results}
        if action in {"save_profile", "load_profile", "list_profiles", "delete_profile"}:
            pstore = AuthProfileStore()
            if action == "list_profiles":
                items = pstore.list_profiles()
                return {"count": len(items), "profiles": items}
            if not name:
                raise ValueError(f"cdp_state_checkpoint {action} requires 'name'")
            if action == "delete_profile":
                return {"deleted": pstore.delete_profile(name), "profile_name": name}
            if action == "save_profile":
                cdp = self._active_cdp(cursor_id=cursor_id, target=target)
                state = await cdp.capture_state() if cdp is not None else {"origin": str(self.default_target.cdp_url or "mock://local"), "cookies": [], "local_storage": {}, "session_storage": {}}
                return pstore.save_profile(name, state)
            loaded = pstore.load_profile(name)
            cdp = self._active_cdp(cursor_id=cursor_id, target=target)
            if cdp is not None:
                await cdp.restore_state(loaded)
            raw_ck = loaded.get("cookies")
            return {"loaded": True, "profile_name": name, "cookie_count": len(raw_ck) if isinstance(raw_ck, list) else 0, "encrypted": True}
        raise ValueError(
            f"Unsupported cdp_state_checkpoint action: {action!r} (expected save|restore|clone|list|delete|save_profile|load_profile|list_profiles|delete_profile)"
        )

    async def cdp_hotfix_preview(
        self,
        hotfix_id: str,
        css: str = "",
        revert: bool = False,
        cursor_id: str | None = None,
        verify_audit: bool = True,
        target: TargetWindow | None = None,
    ) -> dict[str, object]:
        """Inject or revert a live CSS hotfix preview and optionally verify layout/a11y delta."""
        cdp = self._active_cdp(cursor_id=cursor_id, target=target)
        if cdp is None:
            return {
                "ok": True,
                "hotfix_id": str(hotfix_id),
                "active": not revert,
                "reverted": bool(revert),
                "cdp_attached": False,
                "patch_preview": "" if revert else f"/* {hotfix_id} */\n{css}",
            }
        before = await cdp.layout_audit(highlight=False) if verify_audit and not revert else None
        applied = await cdp.apply_hotfix(hotfix_id, css_text=css, revert=revert)
        after = await cdp.layout_audit(highlight=False) if verify_audit and not revert else None
        out = {
            **applied,
            "cdp_attached": True,
            "before_layout": before,
            "after_layout": after,
            "patch_preview": "" if revert else f"/* {hotfix_id} */\n{css}",
        }
        self.event_bus.publish("hotfix_preview", {"hotfix_id": hotfix_id, "active": not revert})
        return out

    async def cdp_a11y_audit(
        self,
        cursor_id: str | None = None,
        highlight: bool = True,
        include_heatmap: bool = True,
        target: TargetWindow | None = None,
    ) -> dict[str, object]:
        """Run WCAG contrast, missing accessible name, touch target, and focus audit."""
        cdp = self._active_cdp(cursor_id=cursor_id, target=target)
        if cdp is not None:
            audit = await cdp.a11y_audit(highlight=highlight)
        else:
            audit = {
                "issue_count": 0,
                "missing_name_count": 0,
                "contrast_fail_count": 0,
                "small_target_count": 0,
                "tabindex_hazard_count": 0,
                "score": 100,
                "issues": [],
                "cdp_attached": False,
            }
        if include_heatmap:
            audit["heatmap"] = self.heatmap.snapshot()
        self.event_bus.publish("a11y_audit", {"score": audit.get("score", 100), "issue_count": audit.get("issue_count", 0)})
        return audit

    async def cdp_context_manage(
        self,
        action: str = "list",
        context_id: str | None = None,
        label: str | None = None,
        cursor_id: str | None = None,
    ) -> dict[str, object]:
        act = str(action or "list").lower()
        if act == "list":
            return self.context_registry.list()
        if act == "create":
            cid = str(context_id or f"ctx-{int(time.time() * 1000) % 1000000}")
            isolated = False
            if self.cdp_backend is not None and self.cdp_backend.is_available():
                try:
                    res = await send_browser_cdp(self.cdp_backend.cdp_url, "Target.createBrowserContext", {})
                except Exception:
                    try:
                        res = await self.cdp_backend.send("Target.createBrowserContext", {})
                    except Exception:
                        res = {}
                if res.get("browserContextId"):
                    cid = str(res["browserContextId"])
                    isolated = True
            entry = self.context_registry.register(
                cid,
                label=label or cid,
                cursor_ids=[cursor_id] if cursor_id else [],
                isolated=isolated,
            )
            self.event_bus.publish("cdp_context_created", entry)
            return {"ok": True, "context": entry}
        if act == "bind":
            if not context_id or not cursor_id:
                raise ValueError("context_id and cursor_id are required for action='bind'")
            return {"ok": True, "context": self.context_registry.bind(context_id, cursor_id)}
        if act == "dispose":
            if not context_id:
                raise ValueError("context_id is required for action='dispose'")
            if self.cdp_backend is not None and self.cdp_backend.is_available():
                try:
                    await send_browser_cdp(
                        self.cdp_backend.cdp_url,
                        "Target.disposeBrowserContext",
                        {"browserContextId": context_id},
                    )
                except Exception:
                    try:
                        await self.cdp_backend.send("Target.disposeBrowserContext", {"browserContextId": context_id})
                    except (OSError, TimeoutError, RuntimeError, AttributeError) as exc:
                        logger.debug("Target.disposeBrowserContext fallback failed: %s", exc)
            return self.context_registry.remove(context_id)
        raise ValueError(f"Unsupported cdp_context_manage action: {action!r}")

    async def cdp_session_vault(
        self,
        action: str = "list",
        name: str | None = None,
        cursor_id: str | None = None,
        cookies: list[dict[str, object]] | None = None,
        origins: dict[str, dict[str, object]] | None = None,
        redact: bool = False,
    ) -> dict[str, object]:
        act = str(action or "list").lower()
        if act == "list":
            return self.session_vault.list()
        if not name:
            raise ValueError(f"name is required for cdp_session_vault action={act!r}")
        if act == "delete":
            return self.session_vault.delete(name)
        if act == "save":
            ck = list(cookies or [])
            url = None
            if not ck and self.cdp_backend is not None and self.cdp_backend.is_available():
                _s, cdp = self._require_cdp(cursor_id)
                ck = await cdp.get_all_cookies()
                url = cdp.cdp_url
            return self.session_vault.save(name, cookies=ck, origins=origins, url=url, redact=redact)
        if act == "load":
            entry = self.session_vault.load(name)
            if entry is None:
                return {"ok": False, "error": f"Unknown session: {name}"}
            applied = 0
            origins_map = entry.get("origins") if isinstance(entry.get("origins"), dict) else {}
            origins_applied = 0
            if self.cdp_backend is not None and self.cdp_backend.is_available():
                try:
                    _s, cdp = self._require_cdp(cursor_id)
                    res = await cdp.set_cookies(as_dict_list(entry["cookies"]) if isinstance(entry.get("cookies"), list) else [])
                    applied = as_int(res.get("set_count", 0))
                    if origins_map:
                        restore_js = (
                            "(() => {"
                            f" const origins = {json.dumps(origins_map)};"
                            " const cur = (typeof location !== 'undefined' && location.origin) ? location.origin : '';"
                            " let n = 0;"
                            " for (const [orig, store] of Object.entries(origins)) {"
                            "   if (!store || typeof store !== 'object') continue;"
                            "   if (orig !== '*' && cur && orig !== cur) continue;"
                            "   const hasNested = (store.localStorage && typeof store.localStorage === 'object') || (store.sessionStorage && typeof store.sessionStorage === 'object');"
                            "   const ls = (store.localStorage && typeof store.localStorage === 'object') ? store.localStorage : (hasNested ? {} : store);"
                            "   const ss = (store.sessionStorage && typeof store.sessionStorage === 'object') ? store.sessionStorage : {};"
                            "   for (const [k, v] of Object.entries(ls)) { try { localStorage.setItem(k, String(v)); n++; } catch (_) {} }"
                            "   for (const [k, v] of Object.entries(ss)) { try { sessionStorage.setItem(k, String(v)); n++; } catch (_) {} }"
                            " }"
                            " return n;"
                            "})()"
                        )
                        ev: object = None
                        if hasattr(cdp, "send"):
                            ev = await cdp.send("Runtime.evaluate", {"expression": restore_js, "returnByValue": True})
                        elif hasattr(cdp, "_eval_runtime"):
                            ev = await cdp._eval_runtime(restore_js)
                        if isinstance(ev, dict):
                            val = (ev.get("result") or {}).get("value") if isinstance(ev.get("result"), dict) else None
                            if isinstance(val, (int, float)) and not isinstance(val, bool):
                                origins_applied = int(val)
                except (OSError, TimeoutError, RuntimeError, ValueError, TypeError, AttributeError) as exc:
                    logger.debug("cdp_session_vault restore failed: %s", exc)
            return {
                "ok": True,
                "name": name,
                "cookies_loaded": len(entry.get("cookies") or []),
                "cookies_applied": applied,
                "origins_loaded": len(origins_map),
                "origins_applied": origins_applied,
                "redacted": entry.get("redacted"),
            }
        raise ValueError(f"Unsupported cdp_session_vault action: {action!r}")

    async def cdp_upload_files(
        self,
        selector: str,
        files: list[str],
        cursor_id: str | None = None,
    ) -> dict[str, object]:

        if self.cdp_backend is not None and self.cdp_backend.is_available():
            _s, cdp = self._require_cdp(cursor_id)
            return await cdp.set_file_input_files(selector, files)
        resolved = validate_upload_files(files)
        return {"ok": True, "mock": True, "selector": selector, "files": resolved, "count": len(resolved)}

    async def cdp_wait_download(
        self,
        download_dir: str | None = None,
        timeout_s: float = 10.0,
        cursor_id: str | None = None,
        before_files: list[str] | None = None,
    ) -> dict[str, object]:
        ddir = download_dir or get_env_download_dir()
        if self.cdp_backend is not None and self.cdp_backend.is_available():
            try:
                _s, cdp = self._require_cdp(cursor_id)
                await cdp.send(
                    "Browser.setDownloadBehavior",
                    {"behavior": "allowAndName", "downloadPath": ddir, "eventsEnabled": True},
                )
            except (OSError, TimeoutError, RuntimeError, AttributeError) as exc:
                logger.debug("Browser.setDownloadBehavior failed: %s", exc)
        seen = set(before_files) if before_files is not None else summarize_download_dir(ddir)
        return await wait_for_download_file(ddir, seen, timeout_s=timeout_s)

    async def cdp_network_capture(
        self,
        action: str = "list",
        url_pattern: str = "*",
        include_bodies: bool = True,
        limit: int = 50,
        cursor_id: str | None = None,
    ) -> dict[str, object]:
        cdp = self.cdp_backend
        if cursor_id and self.cdp_pool.backend_for_cursor(cursor_id) is not None:
            cdp = self.cdp_pool.backend_for_cursor(cursor_id)
        if cdp is None:
            return {"ok": False, "error": "No CDP backend configured", "entries": []}
        act = str(action or "list").lower()
        if act == "start":
            return {"ok": True, **cdp.capture_buffer.start(url_pattern=url_pattern, include_bodies=include_bodies)}
        if act == "stop":
            return {"ok": True, **cdp.capture_buffer.stop()}
        if act == "clear":
            return {"ok": True, **cdp.capture_buffer.clear()}
        return {"ok": True, **cdp.capture_buffer.list(url_pattern=url_pattern if url_pattern != "*" else None, limit=limit)}

    async def cdp_network_mock(
        self,
        action: str = "list",
        url_pattern: str | None = None,
        status: int = 200,
        body: str | None = None,
        json_body: object = None,
        headers: dict[str, str] | None = None,
        cursor_id: str | None = None,
    ) -> dict[str, object]:
        cdp = self.cdp_backend
        if cursor_id and self.cdp_pool.backend_for_cursor(cursor_id) is not None:
            cdp = self.cdp_pool.backend_for_cursor(cursor_id)
        if cdp is None:
            return {"ok": False, "error": "No CDP backend configured", "rules": []}
        act = str(action or "list").lower()
        if act == "add":
            if not url_pattern:
                raise ValueError("url_pattern is required for action='add'")
            rule = cdp.mock_registry.add(url_pattern, status=status, body=body, json_body=json_body, headers=headers)
            if cdp.is_available():
                await cdp.sync_fetch_interception()
            return {"ok": True, "rule": rule, **cdp.mock_registry.list()}
        if act == "clear":
            cdp.mock_registry.clear()
            if cdp.is_available():
                await cdp.sync_fetch_interception()
            return {"ok": True, **cdp.mock_registry.list()}
        return {"ok": True, **cdp.mock_registry.list()}

    def _show_located_element(
        self, resolved: dict[str, object], elems: list[dict[str, object]], cursor_id: str
    ) -> None:
        """Highlight a located element and its nearest alternatives in the overlay."""
        if resolved.get("x") is None or resolved.get("y") is None:
            return
        slot = self._resolve_slot(cursor_id)
        cdp = self._active_cdp(cursor_id=cursor_id)
        if cdp is None or not cdp._runtime_injected:
            return
        conf = as_float(resolved.get("confidence", 0.95))
        rx, ry = as_float(resolved["x"]), as_float(resolved["y"])
        raw_b = resolved.get("bounds")
        c_bounds = raw_b if isinstance(raw_b, dict) else {"x": rx - 32.0, "y": ry - 16.0, "width": 64.0, "height": 32.0}
        cands: list[dict[str, object]] = [
            {"bounds": c_bounds, "probability": conf, "chosen": True, "label": str(resolved.get("strategy_used") or "locate")}
        ]
        for el in elems:
            if len(cands) >= 3:
                break
            if el.get("ref") == resolved.get("ref"):
                continue
            eb = el.get("bounds")
            if isinstance(eb, dict):
                cands.append({"bounds": eb, "probability": 0.18, "chosen": False, "label": str(el.get("label") or el.get("ref") or "alt")[:18]})
        cdp._enqueue_visual(
            f"window.__psycursis && typeof window.__psycursis.showCandidates === 'function' "
            f"&& window.__psycursis.showCandidates({cdp._pointer_id(slot)}, {json.dumps(slot.color)}, {json.dumps(cands)})"
        )
        cdp.send_visual_signal(
            slot,
            {
                "kind": "heal" if resolved.get("healed") else "inspect",
                "confidence": conf,
                "healed": bool(resolved.get("healed")),
                "ttl_ms": 1800,
            },
        )

    async def cdp_locate_healed(
        self,
        anchors: dict[str, object],
        action: str = "locate",
        text: str | None = None,
        cursor_id: str | None = None,
        elements: list[dict[str, object]] | None = None,
        domain: str = "default",
        cache_key: str | None = None,
        use_cache: bool = True,
    ) -> dict[str, object]:
        fp = ElementFingerprint.from_dict(anchors or {})
        elems = elements
        if elems is None:
            snap = await self.cdp_snapshot(cursor_id=cursor_id)
            elems = as_dict_list(snap["elements"]) if isinstance(snap.get("elements"), list) else []
        mem_key = str(cache_key or fp.testid or fp.label or fp.ref or "locator")
        acache = ActionCache() if use_cache else None
        cached_entry = acache.lookup(domain, mem_key) if acache is not None else None
        cache_hit = False
        mem_hits = self.memory.query(domain=domain, key=mem_key)
        mem_sel = str(cached_entry.get("selector") or "") or None if cached_entry else None
        if not mem_sel and mem_hits.get("found") and isinstance(mem_hits.get("entry"), dict):
            mem_sel = str(mem_hits["entry"].get("best_selector") or "") or None
        resolved = resolve_against_elements(elems, fp, memory_selector=mem_sel)
        if cached_entry and resolved.get("found") and resolved.get("strategy_used") == "memory_selector":
            cache_hit = True
        resolved["cache_hit"] = cache_hit
        if resolved.get("found") and acache is not None:
            try:
                acache.record(
                    domain,
                    mem_key,
                    selector=str(resolved.get("css_path") or ""),
                    testid=str(resolved.get("testid") or ""),
                    label=str(resolved.get("label") or ""),
                    healed=bool(resolved.get("healed")),
                )
            except OSError as exc:
                logger.debug("ActionCache record failed: %s", exc)
        if resolved.get("found") and cursor_id:
            try:
                self._show_located_element(resolved, elems, cursor_id)
            except Exception as exc:  # visuals are optional; the lookup result is not
                logger.debug("locate visuals skipped: %s", exc)
        if resolved.get("found") and resolved.get("healed"):
            self.memory.record(
                domain=domain,
                key=mem_key,
                success=True,
                selector=str(resolved.get("css_path") or resolved.get("testid") or ""),
            )
        act = str(action or "locate").lower()
        if resolved.get("found") and act in {"click", "type"} and cursor_id:
            if act == "click":
                await self.click(cursor_id=cursor_id, x=as_float(resolved["x"]), y=as_float(resolved["y"]))
            elif act == "type" and text is not None:
                await self.type_text(cursor_id=cursor_id, text=text, x=as_float(resolved["x"]), y=as_float(resolved["y"]))
            resolved["action_executed"] = act
        return resolved

    async def cdp_windows(
        self,
        action: str = "list",
        cdp_url: str | None = None,
        cdp_urls: list[str] | None = None,
        count: int = 2,
        urls: list[str] | None = None,
        layout: str = "grid",
        screen_width: int = 1920,
        screen_height: int = 1080,
        isolated: bool = True,
        bind_cursors: bool = True,
        mode: str = "pointer",
        window_id: int | None = None,
        bounds: dict[str, object] | None = None,
        target_id: str | None = None,
    ) -> dict[str, object]:
        """Manage real separate browser windows across 1 or many CDP endpoints."""
        act = str(action or "list").strip().lower()
        base_single = cdp_url or self.default_target.cdp_url or (
            self.cdp_backend.cdp_url if self.cdp_backend else None
        )
        all_urls = [str(u).rstrip("/") for u in (cdp_urls or []) if str(u).strip()]
        if not all_urls and base_single:
            all_urls = [base_single.rstrip("/")]

        if act == "list":
            if not all_urls:
                all_urls = [str(d["cdp_url"]) for d in discover_all_running_cdp()]
            if not all_urls:
                return {"cdp_urls": [], "count": 0, "windows": []}
            wins = await list_cdp_windows(all_urls)
            return {"cdp_urls": all_urls, "count": len(wins), "windows": wins}

        if act == "attach":
            if not all_urls:
                all_urls = [str(d["cdp_url"]) for d in discover_all_running_cdp()]
            if not all_urls:
                raise ValueError("No CDP URLs configured or discovered for cdp_windows attach")
            if not self.slots:
                raise RuntimeError("Cursor pool is empty — call pool_init first")
            res = await self.cdp_pool.attach_windows(all_urls, list(self.slots.keys()), mode=mode)
            for item in res["assignments"]:
                cid = item["cursor_id"]
                if cid in self.slots:
                    self.slots[cid].cdp_target_id = item["target_id"]
            return res

        if not base_single:
            raise ValueError("cdp_url is required (no active CDP endpoint configured)")

        if act == "spawn":
            n = max(1, int(count))
            planned = compute_window_layout(
                n, layout=layout, screen_width=screen_width, screen_height=screen_height
            )
            spawn_urls = list(urls or [])
            cursor_ids = list(self.slots.keys())
            created: list[dict[str, object]] = []
            for idx in range(n):
                u = str(spawn_urls[idx]) if idx < len(spawn_urls) else "about:blank"
                if u and u != "about:blank":
                    self._assert_url_allowed(u)
                meta = await create_cdp_window(
                    base_single,
                    url=u,
                    bounds=planned[idx],
                    isolated=bool(isolated),
                )
                ctx_id = meta.get("browser_context_id")
                if ctx_id and meta.get("created_context"):
                    self._auto_isolated_contexts.append((base_single, str(ctx_id)))
                bound_cid: str | None = None
                if bind_cursors and idx < len(cursor_ids):
                    cid = cursor_ids[idx]
                    await self.cdp_pool.attach_single_cursor(cid, meta, mode=mode)
                    self.cdp_pool.update_window_meta(
                        str(meta["target_id"]),
                        cdp_url=base_single,
                        window_id=meta.get("window_id"),
                        bounds=meta.get("bounds"),
                    )
                    self.slots[cid].cdp_target_id = str(meta["target_id"])
                    bound_cid = cid
                if ctx_id:
                    self.context_registry.register(
                        str(ctx_id),
                        label=bound_cid or f"win-{idx + 1}",
                        cursor_ids=[bound_cid] if bound_cid else [],
                        isolated=bool(isolated),
                    )
                created.append({**meta, "bound_cursor": bound_cid, "planned_bounds": planned[idx]})
            return {
                "cdp_url": base_single,
                "layout": layout,
                "spawned": len(created),
                "windows": created,
            }

        if act == "arrange":
            wins = await list_cdp_windows(all_urls or [base_single])
            real_wins = [w for w in wins if isinstance(w.get("window_id"), int)]
            planned = compute_window_layout(
                max(1, len(real_wins)),
                layout=layout,
                screen_width=screen_width,
                screen_height=screen_height,
            )
            arranged: list[dict[str, object]] = []
            for idx, w in enumerate(real_wins):
                w_url = str(w["cdp_url"])
                wid = as_int(w["window_id"])
                b = planned[idx]
                ok = True
                err: str | None = None
                try:
                    await set_window_bounds(w_url, wid, b)
                except Exception as exc:
                    ok = False
                    err = str(exc)
                raw_tgts = w.get("targets")
                for tgt in (raw_tgts if isinstance(raw_tgts, list) else []):
                    self.cdp_pool.update_window_meta(
                        str(tgt["target_id"]), cdp_url=w_url, window_id=wid, bounds=b
                    )
                arranged.append({"cdp_url": w_url, "window_id": wid, "bounds": b, "ok": ok, "error": err})
            return {"layout": layout, "arranged": len(arranged), "windows": arranged}

        if act == "bounds":
            if window_id is None or not isinstance(bounds, dict):
                raise ValueError("cdp_windows bounds requires 'window_id' and 'bounds'")
            return await set_window_bounds(base_single, int(window_id), bounds)

        if act == "focus":
            if not target_id:
                raise ValueError("cdp_windows focus requires 'target_id'")
            await send_browser_cdp(base_single, "Target.activateTarget", {"targetId": str(target_id)})
            return {"focused": True, "target_id": str(target_id)}

        if act == "close":
            if not target_id:
                raise ValueError("cdp_windows close requires 'target_id'")
            return await self.cdp_close_tab(str(target_id), cdp_url=base_single)

        raise ValueError(f"Unsupported cdp_windows action: {action!r}")
