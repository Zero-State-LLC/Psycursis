"""Leaf mixin for CDP Fetch fault/mock interception, cookies, state checkpoints, hotfix, A11y, and viewport."""

from __future__ import annotations

import asyncio
import base64
import fnmatch
import json
import logging
from typing import TYPE_CHECKING

from .._types import as_int
from .cdp_extensions import build_fetch_fulfill_params

if TYPE_CHECKING:
    from ..models import CursorSlot
    from .cdp_extensions import NetworkMockRegistry

logger = logging.getLogger(__name__)


class CdpFaultsStateMixin:
    """One-way leaf mixin inherited by CdpMultiPointerBackend."""

    if TYPE_CHECKING:
        mock_registry: NetworkMockRegistry
        _fault_rules: list[dict[str, object]]
        _fault_hits: int
        _dialog_tasks: set[asyncio.Task[None]]

        async def send(
            self,
            method: str,
            params: dict[str, object] | None = None,
            *,
            session_id: str | None = None,
            timeout: float = 15.0,
        ) -> dict[str, object]: ...

        async def _eval_runtime(self, js_expr: str) -> dict[str, object]: ...

        @staticmethod
        def _extract_eval_value(resp: dict[str, object]) -> object: ...

        def send_visual_signal(self, slot: CursorSlot | None, signal: dict[str, object]) -> None: ...

    async def get_all_cookies(self) -> list[dict[str, object]]:
        try:
            res = await self.send("Network.getAllCookies", {})
            raw_cookies = (res or {}).get("cookies")
            return list(raw_cookies) if isinstance(raw_cookies, list) else []
        except (OSError, TimeoutError, RuntimeError) as exc:
            logger.debug("Network.getAllCookies failed: %s", exc)
            return []

    async def set_cookies(self, cookies: list[dict[str, object]]) -> dict[str, object]:
        if not cookies:
            return {"ok": True, "set_count": 0}
        await self.send("Network.setCookies", {"cookies": cookies})
        return {"ok": True, "set_count": len(cookies)}

    def _schedule_fault_handler(self, params: dict[str, object]) -> None:
        async def _handle() -> None:
            req_id = params.get("requestId")
            raw_req = params.get("request")
            req = raw_req if isinstance(raw_req, dict) else {}
            url = str(req.get("url") or "")
            if not req_id:
                return
            mock_rule = self.mock_registry.match(url)
            if mock_rule is not None:
                try:
                    await self.send("Fetch.fulfillRequest", build_fetch_fulfill_params(str(req_id), mock_rule))
                except (OSError, TimeoutError, RuntimeError) as exc:
                    logger.warning("Fetch.fulfillRequest mock failed for %s: %s", url, exc)
                return
            matched: dict[str, object] | None = None
            for rule in list(self._fault_rules):
                pattern = str(rule.get("url_pattern") or "*")
                if fnmatch.fnmatch(url, pattern):
                    matched = rule
                    break
            try:
                if matched is None:
                    await self.send("Fetch.continueRequest", {"requestId": req_id})
                    return
                matched["hits"] = as_int(matched.get("hits", 0)) + 1
                self._fault_hits += 1
                delay_ms = as_int(matched.get("delay_ms", 0) or 0)
                if delay_ms > 0:
                    await asyncio.sleep(delay_ms / 1000.0)
                fail_reason = matched.get("fail_reason")
                if fail_reason:
                    self.send_visual_signal(None, {"fault_level": 0.85, "ttl_ms": 2200})
                    await self.send(
                        "Fetch.failRequest",
                        {"requestId": req_id, "errorReason": str(fail_reason)},
                    )
                    return
                status = matched.get("status")
                if status is not None:
                    status_code = as_int(status)
                    if status_code >= 500:
                        self.send_visual_signal(None, {"fault_level": 0.85, "ttl_ms": 2200})
                    body_raw = str(matched.get("body", "")).encode("utf-8")
                    headers = [
                        {
                            "name": "Content-Type",
                            "value": str(matched.get("content_type") or "application/json"),
                        }
                    ]
                    await self.send(
                        "Fetch.fulfillRequest",
                        {
                            "requestId": req_id,
                            "responseCode": status_code,
                            "responseHeaders": headers,
                            "body": base64.b64encode(body_raw).decode("ascii"),
                        },
                    )
                    return
                await self.send("Fetch.continueRequest", {"requestId": req_id})
            except (OSError, TimeoutError, RuntimeError) as exc:
                logger.debug("Fetch fault handler failed for %s: %s", url, exc)

        task = asyncio.create_task(_handle())
        self._dialog_tasks.add(task)
        task.add_done_callback(self._dialog_tasks.discard)

    async def set_network_faults(self, rules: list[dict[str, object]]) -> dict[str, object]:
        normalized: list[dict[str, object]] = []
        for idx, r in enumerate(rules or []):
            if not isinstance(r, dict):
                continue
            normalized.append(
                {
                    "id": str(r.get("id") or f"fault-{idx + 1}"),
                    "url_pattern": str(r.get("url_pattern") or "*"),
                    "status": as_int(r["status"]) if r.get("status") is not None else None,
                    "body": str(r.get("body") or '{"error":"psycursis_injected_fault"}'),
                    "content_type": str(r.get("content_type") or "application/json"),
                    "delay_ms": max(0, as_int(r.get("delay_ms", 0) or 0)),
                    "fail_reason": str(r["fail_reason"]) if r.get("fail_reason") else None,
                    "hits": 0,
                }
            )
        self._fault_rules = normalized
        try:
            if normalized:
                await self.send("Fetch.enable", {"patterns": [{"urlPattern": "*"}]})
            else:
                await self.send("Fetch.disable", {})
        except (OSError, TimeoutError, RuntimeError) as exc:
            logger.warning("set_network_faults Fetch toggle failed: %s", exc)
        return self.list_network_faults()

    async def sync_fetch_interception(self) -> None:
        try:
            if self._fault_rules or self.mock_registry.rules:
                await self.send("Fetch.enable", {"patterns": [{"urlPattern": "*"}]})
            else:
                await self.send("Fetch.disable", {})
        except (OSError, TimeoutError, RuntimeError) as exc:
            logger.warning("sync_fetch_interception failed: %s", exc)

    async def clear_network_faults(self) -> dict[str, object]:
        self._fault_rules.clear()
        await self.sync_fetch_interception()
        return self.list_network_faults()

    def list_network_faults(self) -> dict[str, object]:
        return {
            "active": bool(self._fault_rules),
            "rule_count": len(self._fault_rules),
            "total_hits": self._fault_hits,
            "rules": list(self._fault_rules),
        }

    async def capture_state(self) -> dict[str, object]:
        resp = await self._eval_runtime("window.__psycursis.captureState()")
        data = self._extract_eval_value(resp)
        state = dict(data) if isinstance(data, dict) else {}
        cookies: list[dict[str, object]] = []
        try:
            cresp = await self.send("Network.getCookies", {})
            raw_c = cresp.get("cookies")
            if isinstance(raw_c, list):
                cookies = list(raw_c)
        except (OSError, TimeoutError, RuntimeError, AttributeError) as exc:
            logger.debug("capture_state Network.getCookies failed: %s", exc)
        state["cookies"] = cookies
        return state

    async def restore_state(self, snap: dict[str, object]) -> dict[str, object]:
        cookies = snap.get("cookies")
        if isinstance(cookies, list) and cookies:
            try:
                await self.send("Network.setCookies", {"cookies": cookies})
            except (OSError, TimeoutError, RuntimeError, AttributeError) as exc:
                logger.debug("restore_state Network.setCookies failed: %s", exc)
        dom_snap = {
            "local_storage": snap.get("local_storage") or {},
            "session_storage": snap.get("session_storage") or {},
            "scroll": snap.get("scroll") or {"x": 0, "y": 0},
            "forms": snap.get("forms") or [],
        }
        resp = await self._eval_runtime(f"window.__psycursis.restoreState({json.dumps(dom_snap)})")
        val = self._extract_eval_value(resp)
        return val if isinstance(val, dict) else {"ok": True}

    async def apply_hotfix(
        self, hotfix_id: str, css_text: str = "", revert: bool = False
    ) -> dict[str, object]:
        expr = (
            f"window.__psycursis.applyHotfix({json.dumps(hotfix_id)}, "
            f"{json.dumps(css_text)}, {json.dumps(bool(revert))})"
        )
        resp = await self._eval_runtime(expr)
        val = self._extract_eval_value(resp)
        return val if isinstance(val, dict) else {"ok": True}

    async def a11y_audit(self, highlight: bool = True) -> dict[str, object]:
        expr = f"window.__psycursis.a11yAudit({json.dumps(bool(highlight))})"
        resp = await self._eval_runtime(expr)
        val = self._extract_eval_value(resp)
        return val if isinstance(val, dict) else {"issue_count": 0, "score": 100, "issues": []}

    async def set_viewport(
        self,
        width: int,
        height: int,
        mobile: bool = False,
        color_scheme: str | None = None,
    ) -> dict[str, object]:
        out: dict[str, object] = {"width": int(width), "height": int(height), "mobile": bool(mobile)}
        self._viewport = (int(width), int(height))
        try:
            await self.send(
                "Emulation.setDeviceMetricsOverride",
                {
                    "width": int(width),
                    "height": int(height),
                    "deviceScaleFactor": 2 if mobile else 1,
                    "mobile": bool(mobile),
                },
            )
        except Exception as exc:
            out["viewport_error"] = str(exc)
        if color_scheme:
            out["color_scheme"] = str(color_scheme)
            try:
                await self.send(
                    "Emulation.setEmulatedMedia",
                    {"features": [{"name": "prefers-color-scheme", "value": str(color_scheme)}]},
                )
            except (OSError, TimeoutError, RuntimeError, AttributeError) as exc:
                logger.debug("Emulation.setEmulatedMedia failed: %s", exc)
        return out
