"""Tier 4 cross-platform Chromium/Electron CDP backend (hybrid, pointer, and touch modes)."""

from __future__ import annotations

import asyncio
import base64
import fnmatch
import json
import logging
import time
import weakref
from collections import deque
from collections.abc import Callable
from pathlib import Path
from typing import Any

from ..models import BackendTier, CursorSlot, DragSpec, TargetWindow
from .cdp_extensions import (
    CdpContextRegistry,
    NetworkCaptureBuffer,
    NetworkMockRegistry,
    build_fetch_fulfill_params,
    validate_upload_files,
)
from .cdp_overlay_js import _OVERLAY_RUNTIME_JS
from .cdp_windows import (
    close_cdp_tab,
    create_cdp_tab,
    create_cdp_window,
    create_isolated_cdp_tab,
    get_window_for_target,
    list_cdp_targets,
    list_cdp_windows,
    resolve_cdp_ws_url,
    send_browser_cdp,
    set_window_bounds,
)
from .cdp_ws import AsyncWebSocketClient, _http_get_json, _http_request, _is_local_host

logger = logging.getLogger(__name__)

__all__ = [
    "AsyncWebSocketClient",
    "CdpMultiPointerBackend",
    "CdpMultiTabPool",
    "_OVERLAY_RUNTIME_JS",
    "_http_get_json",
    "_http_request",
    "_is_local_host",
    "close_cdp_tab",
    "create_cdp_tab",
    "create_cdp_window",
    "create_isolated_cdp_tab",
    "get_window_for_target",
    "list_cdp_targets",
    "list_cdp_windows",
    "resolve_cdp_ws_url",
    "send_browser_cdp",
    "set_window_bounds",
]

# CDP key definitions for common non-printable keys.
_SPECIAL_KEYS: dict[str, tuple[str, int, str | None]] = {
    "Enter": ("Enter", 13, "\r"),
    "Return": ("Enter", 13, "\r"),
    "Tab": ("Tab", 9, "\t"),
    "Escape": ("Escape", 27, None),
    "Esc": ("Escape", 27, None),
    "Backspace": ("Backspace", 8, None),
    "Delete": ("Delete", 46, None),
    "Space": ("Space", 32, " "),
    " ": ("Space", 32, " "),
    "ArrowUp": ("ArrowUp", 38, None),
    "ArrowDown": ("ArrowDown", 40, None),
    "ArrowLeft": ("ArrowLeft", 37, None),
    "ArrowRight": ("ArrowRight", 39, None),
    "Home": ("Home", 36, None),
    "End": ("End", 35, None),
    "PageUp": ("PageUp", 33, None),
    "PageDown": ("PageDown", 34, None),
}

_MODIFIER_BITS = {"alt": 1, "ctrl": 2, "control": 2, "meta": 4, "cmd": 4, "command": 4, "shift": 8}


# A page has one real mouse and one touch surface, even when two connections drive the same page.
_MOUSE_LOCKS: weakref.WeakValueDictionary[tuple[int, str], asyncio.Lock] = weakref.WeakValueDictionary()

_BUTTONS = {"left": 0, "middle": 1, "right": 2}
# Every click of one action is sent at once, so a huge count would exhaust the server or stall the page
_MAX_CLICKS = 10


class CdpMultiPointerBackend:
    """Simultaneous multi-pointer, multi-touch, and trusted hybrid CDP backend."""

    name = BackendTier.CDP_BROWSER.value

    def __init__(
        self,
        cdp_url: str,
        mode: str = "pointer",
        auto_accept_dialogs: bool = False,
        auto_reconnect: bool = True,
        overlay_config: dict[str, Any] | None = None,
    ) -> None:
        if mode not in {"hybrid", "pointer", "touch"}:
            raise ValueError(
                f"Unsupported CDP mode: {mode!r} (expected 'hybrid', 'pointer', or 'touch')"
            )
        self.cdp_url = cdp_url
        self.mode = mode
        self.auto_accept_dialogs = bool(auto_accept_dialogs)
        self.auto_reconnect = bool(auto_reconnect)
        self.overlay_config: dict[str, Any] | None = dict(overlay_config) if overlay_config else None
        self._ws: AsyncWebSocketClient | None = None
        self._reader_task: asyncio.Task[None] | None = None
        self._pending: dict[int, asyncio.Future[dict[str, Any]]] = {}
        self._next_id = 1
        self._runtime_injected = False
        # Called after each overlay injection, because a fresh overlay has lost earlier visual state
        self.on_runtime_injected: Callable[[], None] | None = None
        self._ref_cache: dict[str, dict[str, Any]] = {}
        self._load_event = asyncio.Event()
        self._snapshot_lock = asyncio.Lock()
        self._focus_lock = asyncio.Lock()
        # Held from press to release, so cursors never mix their events. Taken after `_focus_lock`.
        self.mouse_lock = asyncio.Lock()
        self._last_snapshot: dict[str, Any] | None = None
        self._last_snapshot_ts: float = 0.0
        self.snapshot_eval_count: int = 0
        # v1.0 OOPIF sessions & live telemetry buffers
        self._oopif_sessions: dict[str, dict[str, Any]] = {}
        self.console_errors: deque[dict[str, Any]] = deque(maxlen=500)
        self.network_errors: deque[dict[str, Any]] = deque(maxlen=500)
        self.dialog_events: deque[dict[str, Any]] = deque(maxlen=500)
        self._dialog_tasks: set[asyncio.Task[Any]] = set()
        # v4.0 CDP Fetch chaos fault-injection rules
        self._fault_rules: list[dict[str, Any]] = []
        self._fault_hits: int = 0
        # v7.0 deterministic mocks, wire-level capture buffer, and contexts
        self.mock_registry = NetworkMockRegistry()
        self.capture_buffer = NetworkCaptureBuffer(max_entries=200)
        self.context_registry = CdpContextRegistry()
        # Cooldown timestamp when background tab Input.dispatchMouseEvent times out
        self._bg_input_fallback_until: float = 0.0
        # Ordered fire-and-forget visual queue (keeps real input unblocked in hybrid mode)
        self._visual_queue: asyncio.Queue[str] | None = None
        self._visual_worker_task: asyncio.Task[None] | None = None
        # Ref-counted overlay visibility guard for clean agent screenshots
        self._overlay_hide_lock = asyncio.Lock()
        self._overlay_hide_depth: int = 0

    def is_available(self) -> bool:
        return self._ws is not None and self._ws.is_connected

    async def start(self) -> None:
        if self._ws is not None and self._ws.is_connected:
            return
        ws_url = await resolve_cdp_ws_url(self.cdp_url)
        ws = AsyncWebSocketClient(ws_url)
        await ws.connect()
        page = (id(asyncio.get_running_loop()), ws_url)
        self.mouse_lock = _MOUSE_LOCKS.setdefault(page, self.mouse_lock)
        self._ws = ws
        self._reader_task = asyncio.create_task(self._read_loop())
        # Best-effort domain enables (tolerate minimal mock servers).
        for method, params in (
            ("Page.enable", {}),
            ("Runtime.enable", {}),
            ("Network.enable", {}),
            (
                "Target.setAutoAttach",
                {"autoAttach": True, "waitForDebuggerOnStart": False, "flatten": True},
            ),
        ):
            try:
                await self.send(method, params)
            except (OSError, TimeoutError, RuntimeError) as exc:
                logger.debug("Optional CDP domain enable %s failed: %s", method, exc)
        if self.mode in {"pointer", "hybrid"}:
            try:
                await self.send(
                    "Page.addScriptToEvaluateOnNewDocument",
                    {"source": _OVERLAY_RUNTIME_JS},
                )
            except (OSError, TimeoutError, RuntimeError) as exc:
                logger.debug("addScriptToEvaluateOnNewDocument overlay failed: %s", exc)
            await self.ensure_pointer_runtime()

    def _schedule_dialog_dismiss(self, accept: bool) -> None:
        async def _dismiss() -> None:
            try:
                await self.send("Page.handleJavaScriptDialog", {"accept": accept})
            except (OSError, TimeoutError, RuntimeError) as exc:
                logger.debug("handleJavaScriptDialog failed: %s", exc)

        task = asyncio.create_task(_dismiss())
        self._dialog_tasks.add(task)
        task.add_done_callback(self._dialog_tasks.discard)

    def _schedule_body_fetch(self, request_id: str, entry: dict[str, Any]) -> None:
        async def _fetch() -> None:
            try:
                res = await self.send("Network.getResponseBody", {"requestId": request_id})
                raw = res.get("body")
                if isinstance(raw, str):
                    self.capture_buffer.attach_body(entry, raw, bool(res.get("base64Encoded", False)))
            except (OSError, TimeoutError, RuntimeError) as exc:
                logger.debug("Network.getResponseBody(%s) failed: %s", request_id, exc)

        task = asyncio.create_task(_fetch())
        self._dialog_tasks.add(task)
        task.add_done_callback(self._dialog_tasks.discard)

    async def set_file_input_files(self, selector: str, files: list[str]) -> dict[str, Any]:
        resolved = validate_upload_files(files)
        doc = await self.send("DOM.getDocument", {"depth": 1})
        root_id = int(((doc or {}).get("root") or {}).get("nodeId") or 0)
        q = await self.send("DOM.querySelector", {"nodeId": root_id, "selector": selector})
        node_id = int((q or {}).get("nodeId") or 0)
        if not node_id:
            return {"ok": False, "error": f"File input not found for selector: {selector}"}
        await self.send("DOM.setFileInputFiles", {"nodeId": node_id, "files": resolved})
        return {"ok": True, "selector": selector, "files": resolved, "count": len(resolved)}

    async def get_all_cookies(self) -> list[dict[str, Any]]:
        try:
            res = await self.send("Network.getAllCookies", {})
            return list((res or {}).get("cookies") or [])
        except (OSError, TimeoutError, RuntimeError) as exc:
            logger.debug("Network.getAllCookies failed: %s", exc)
            return []

    async def set_cookies(self, cookies: list[dict[str, Any]]) -> dict[str, Any]:
        if not cookies:
            return {"ok": True, "set_count": 0}
        await self.send("Network.setCookies", {"cookies": cookies})
        return {"ok": True, "set_count": len(cookies)}

    def _schedule_fault_handler(self, params: dict[str, Any]) -> None:
        async def _handle() -> None:
            req_id = params.get("requestId")
            req = params.get("request") or {}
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
            matched: dict[str, Any] | None = None
            for rule in list(self._fault_rules):
                pattern = str(rule.get("url_pattern") or "*")
                if fnmatch.fnmatch(url, pattern):
                    matched = rule
                    break
            try:
                if matched is None:
                    await self.send("Fetch.continueRequest", {"requestId": req_id})
                    return
                matched["hits"] = int(matched.get("hits", 0)) + 1
                self._fault_hits += 1
                delay_ms = int(matched.get("delay_ms", 0) or 0)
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
                    if int(status) >= 500:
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
                            "responseCode": int(status),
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

    async def set_network_faults(self, rules: list[dict[str, Any]]) -> dict[str, Any]:
        normalized: list[dict[str, Any]] = []
        for idx, r in enumerate(rules or []):
            if not isinstance(r, dict):
                continue
            normalized.append(
                {
                    "id": str(r.get("id") or f"fault-{idx + 1}"),
                    "url_pattern": str(r.get("url_pattern") or "*"),
                    "status": int(r["status"]) if r.get("status") is not None else None,
                    "body": str(r.get("body") or '{"error":"psycursis_injected_fault"}'),
                    "content_type": str(r.get("content_type") or "application/json"),
                    "delay_ms": max(0, int(r.get("delay_ms", 0) or 0)),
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

    async def clear_network_faults(self) -> dict[str, Any]:
        self._fault_rules.clear()
        await self.sync_fetch_interception()
        return self.list_network_faults()

    def list_network_faults(self) -> dict[str, Any]:
        return {
            "active": bool(self._fault_rules),
            "rule_count": len(self._fault_rules),
            "total_hits": self._fault_hits,
            "rules": list(self._fault_rules),
        }

    async def capture_state(self) -> dict[str, Any]:
        resp = await self._eval_runtime("window.__psycursis.captureState()")
        data = self._extract_eval_value(resp)
        state = dict(data) if isinstance(data, dict) else {}
        cookies: list[dict[str, Any]] = []
        try:
            cresp = await self.send("Network.getCookies", {})
            if isinstance(cresp.get("cookies"), list):
                cookies = list(cresp["cookies"])
        except Exception:
            pass
        state["cookies"] = cookies
        return state

    async def restore_state(self, snap: dict[str, Any]) -> dict[str, Any]:
        cookies = snap.get("cookies")
        if isinstance(cookies, list) and cookies:
            try:
                await self.send("Network.setCookies", {"cookies": cookies})
            except Exception:
                pass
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
    ) -> dict[str, Any]:
        expr = (
            f"window.__psycursis.applyHotfix({json.dumps(hotfix_id)}, "
            f"{json.dumps(css_text)}, {json.dumps(bool(revert))})"
        )
        resp = await self._eval_runtime(expr)
        val = self._extract_eval_value(resp)
        return val if isinstance(val, dict) else {"ok": True}

    async def a11y_audit(self, highlight: bool = True) -> dict[str, Any]:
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
    ) -> dict[str, Any]:
        out: dict[str, Any] = {"width": int(width), "height": int(height), "mobile": bool(mobile)}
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
            except Exception:
                pass
        return out

    def get_telemetry(self, clear: bool = False) -> dict[str, Any]:
        snap = {
            "console_errors": list(self.console_errors),
            "network_errors": list(self.network_errors),
            "dialogs": list(self.dialog_events),
            "oopif_sessions": list(self._oopif_sessions.keys()),
        }
        if clear:
            self.console_errors.clear()
            self.network_errors.clear()
            self.dialog_events.clear()
        return snap

    async def _read_loop(self) -> None:
        assert self._ws is not None
        try:
            while True:
                raw = await self._ws.recv_text()
                msg = json.loads(raw)
                req_id = msg.get("id")
                if req_id is not None and req_id in self._pending:
                    fut = self._pending.pop(req_id)
                    if not fut.done():
                        if "error" in msg:
                            fut.set_exception(RuntimeError(f"CDP error: {msg['error']}"))
                        else:
                            fut.set_result(msg.get("result", {}))
                    continue

                # Server-pushed CDP events (navigation, OOPIFs, dialogs, console & network telemetry).
                method = msg.get("method")
                params = msg.get("params") or {}
                if method == "Page.frameNavigated":
                    frame = params.get("frame") or {}
                    if not frame.get("parentId"):
                        self._ref_cache.clear()
                        self._last_snapshot = None
                        self._runtime_injected = False
                elif method == "Runtime.executionContextDestroyed":
                    self._ref_cache.clear()
                    self._last_snapshot = None
                    self._runtime_injected = False
                elif method == "Page.domContentEventFired":
                    # The page may have navigated by itself (a link or a redirect). Any queued visual
                    # reloads the overlay first, which restores what this page was showing.
                    if (
                        self.mode in {"pointer", "hybrid"}
                        and not self._runtime_injected
                        and self.on_runtime_injected is not None
                    ):
                        self._enqueue_visual("undefined")
                elif method == "Page.loadEventFired":
                    self._load_event.set()
                elif method == "Target.attachedToTarget":
                    sid = params.get("sessionId")
                    tinfo = params.get("targetInfo") or {}
                    if sid:
                        self._oopif_sessions[str(sid)] = dict(tinfo)
                elif method == "Target.detachedFromTarget":
                    sid = params.get("sessionId")
                    if sid:
                        self._oopif_sessions.pop(str(sid), None)
                elif method == "Page.javascriptDialogOpening":
                    self.dialog_events.append(
                        {
                            "type": params.get("type"),
                            "message": str(params.get("message", ""))[:300],
                            "url": params.get("url"),
                        }
                    )
                    self._schedule_dialog_dismiss(self.auto_accept_dialogs)
                elif method == "Runtime.exceptionThrown":
                    details = params.get("exceptionDetails") or {}
                    text = str(details.get("text", "uncaught exception"))
                    # "Uncaught" alone says nothing: the description names the error, then lists the stack.
                    reason = str((details.get("exception") or {}).get("description") or "").split("\n")[0]
                    self.console_errors.append(
                        {
                            "text": (f"{text}: {reason}" if reason and reason not in text else text)[:300],
                            "url": details.get("url"),
                            "line": details.get("lineNumber"),
                        }
                    )
                elif method == "Network.requestWillBeSent":
                    self.capture_buffer.on_request(params)
                elif method == "Network.responseReceived":
                    resp = params.get("response") or {}
                    status = int(resp.get("status", 0) or 0)
                    if status >= 400:
                        self.network_errors.append(
                            {
                                "status": status,
                                "url": str(resp.get("url", ""))[:300],
                                "type": params.get("type"),
                            }
                        )
                    entry = self.capture_buffer.on_response(params)
                    if entry is not None and self.capture_buffer.include_bodies:
                        mime = str(resp.get("mimeType") or "").lower()
                        rid = str(params.get("requestId") or "")
                        if rid and ("json" in mime or "text" in mime or "xml" in mime):
                            self._schedule_body_fetch(rid, entry)
                elif method == "Network.loadingFailed":
                    self.network_errors.append(
                        {
                            "status": 0,
                            "error_text": str(params.get("errorText", "loading failed"))[:200],
                            "type": params.get("type"),
                        }
                    )
                elif method == "Fetch.requestPaused":
                    self._schedule_fault_handler(params)
        except Exception as exc:
            for fut in self._pending.values():
                if not fut.done():
                    fut.set_exception(exc)
            self._pending.clear()

    async def send(
        self,
        method: str,
        params: dict[str, Any] | None = None,
        session_id: str | None = None,
        timeout: float | None = None,
    ) -> dict[str, Any]:
        if self._ws is None or (self.auto_reconnect and not self._ws.is_connected):
            self._ws = None
            await self.start()
        assert self._ws is not None
        req_id = self._next_id
        self._next_id += 1
        loop = asyncio.get_running_loop()
        fut: asyncio.Future[dict[str, Any]] = loop.create_future()
        self._pending[req_id] = fut
        payload: dict[str, Any] = {"id": req_id, "method": method, "params": params or {}}
        if session_id:
            payload["sessionId"] = session_id
        await self._ws.send_text(json.dumps(payload))
        if timeout is not None:
            try:
                return await asyncio.wait_for(fut, timeout=timeout)
            except asyncio.TimeoutError:
                self._pending.pop(req_id, None)
                raise
        return await fut

    async def send_session(
        self,
        method: str,
        params: dict[str, Any] | None,
        session_id: str,
    ) -> dict[str, Any]:
        """Send a CDP command routed to a flattened OOPIF `sessionId`."""
        return await self.send(method, params, session_id=session_id)

    async def ensure_pointer_runtime(self) -> dict[str, Any]:
        if self._runtime_injected:
            return {"ok": True, "reused": True}
        result = await self.send(
            "Runtime.evaluate",
            {"expression": _OVERLAY_RUNTIME_JS, "returnByValue": True},
        )
        self._runtime_injected = True
        if self.overlay_config:
            try:
                await self.send(
                    "Runtime.evaluate",
                    {
                        "expression": (
                            "window.__psycursis && typeof window.__psycursis.setVisualConfig === 'function' && "
                            f"window.__psycursis.setVisualConfig({json.dumps(self.overlay_config)})"
                        ),
                        "returnByValue": True,
                    },
                )
            except (OSError, TimeoutError, RuntimeError) as exc:
                logger.debug("apply overlay_config failed: %s", exc)
        if self.on_runtime_injected is not None:
            self.on_runtime_injected()
        return result

    def _ensure_visual_worker(self) -> asyncio.Queue[str]:
        if self._visual_queue is None:
            self._visual_queue = asyncio.Queue(maxsize=512)
        if self._visual_worker_task is None or self._visual_worker_task.done():
            self._visual_worker_task = asyncio.create_task(self._visual_worker_loop())
        return self._visual_queue

    async def _visual_worker_loop(self) -> None:
        assert self._visual_queue is not None
        while True:
            expr = await self._visual_queue.get()
            try:
                if self._ws is None or not self._ws.is_connected:
                    continue
                await self._eval_runtime(expr)
            except asyncio.CancelledError:
                raise
            except (OSError, TimeoutError, RuntimeError, KeyError, ValueError) as exc:
                logger.debug("Fire-and-forget visual call failed: %s", exc)
            finally:
                self._visual_queue.task_done()

    def _enqueue_visual(self, js_expr: str) -> None:
        """Schedule a non-blocking, strictly ordered overlay visual update."""
        if self._ws is None or not self._ws.is_connected:
            return
        try:
            q = self._ensure_visual_worker()
        except RuntimeError:
            return
        if q.full():
            try:
                q.get_nowait()
                q.task_done()
            except asyncio.QueueEmpty:
                pass
        try:
            q.put_nowait(js_expr)
        except asyncio.QueueFull:
            logger.debug("Visual queue saturated; dropping oldest visual update")

    def _pointer_id(self, slot: CursorSlot) -> int:
        return 101 + slot.index

    def send_visual_signal(self, slot: CursorSlot | None, signal: dict[str, Any]) -> None:
        """Queue a non-blocking semantic signal update for the WebGL2 overlay."""
        if not self._runtime_injected or not self.is_available():
            return
        pid_js = "null"
        if slot is not None:
            pid_js = str(self._pointer_id(slot))
            # The overlay only knows cursors that have moved; let the signal introduce this one.
            signal = {"create": True, "color": slot.color, "label": slot.label, **signal}
        self._enqueue_visual(
            f"window.__psycursis && typeof window.__psycursis.setSignal === 'function' "
            f"&& window.__psycursis.setSignal({pid_js}, {json.dumps(signal)})"
        )

    async def _eval_runtime(self, js_expr: str) -> dict[str, Any]:
        await self.ensure_pointer_runtime()
        resp = await self.send(
            "Runtime.evaluate",
            {"expression": js_expr, "returnByValue": True},
        )
        exc = resp.get("exceptionDetails")
        if isinstance(exc, dict) and "__psycursis" in json.dumps(exc):
            self._runtime_injected = False
            await self.ensure_pointer_runtime()
            resp = await self.send(
                "Runtime.evaluate",
                {"expression": js_expr, "returnByValue": True},
            )
        return resp

    @staticmethod
    def _extract_eval_value(resp: dict[str, Any]) -> Any:
        result = resp.get("result")
        if isinstance(result, dict) and "value" in result:
            return result["value"]
        return resp

    async def snapshot_dom(
        self,
        max_elements: int = 120,
        ttl_ms: int = 0,
        force: bool = False,
        include_oopifs: bool = True,
    ) -> dict[str, Any]:
        """Scan interactive DOM elements, with optional TTL coalescing and OOPIF merging."""
        async with self._snapshot_lock:
            now = time.monotonic()
            if (
                not force
                and ttl_ms > 0
                and self._last_snapshot is not None
                and (now - self._last_snapshot_ts) * 1000.0 <= ttl_ms
            ):
                return self._last_snapshot
            resp = await self._eval_runtime(f"window.__psycursis.snapshot({int(max_elements)})")
            self.snapshot_eval_count += 1
            data = self._extract_eval_value(resp)
            if isinstance(data, dict) and isinstance(data.get("elements"), list):
                merged = list(data["elements"])
                if include_oopifs and self._oopif_sessions:
                    for sid, info in list(self._oopif_sessions.items()):
                        if str(info.get("type", "")) not in {"iframe", "page", ""}:
                            continue
                        try:
                            await self.send_session(
                                "Runtime.evaluate",
                                {"expression": _OVERLAY_RUNTIME_JS, "returnByValue": True},
                                session_id=sid,
                            )
                            sresp = await self.send_session(
                                "Runtime.evaluate",
                                {
                                    "expression": f"window.__psycursis.snapshot({max(10, int(max_elements) // 4)})",
                                    "returnByValue": True,
                                },
                                session_id=sid,
                            )
                            sdata = self._extract_eval_value(sresp)
                            if isinstance(sdata, dict) and isinstance(sdata.get("elements"), list):
                                for el in sdata["elements"]:
                                    if isinstance(el, dict) and "ref" in el:
                                        el_copy = dict(el)
                                        el_copy["oopif_session_id"] = sid
                                        el_copy["ref"] = f"oopif:{sid}:{el['ref']}"
                                        merged.append(el_copy)
                        except Exception:
                            continue
                data = dict(data)
                data["elements"] = merged
                data["count"] = len(merged)
                if self._oopif_sessions:
                    data["oopif_sessions"] = list(self._oopif_sessions.keys())
                self._ref_cache.clear()
                for el in merged:
                    if isinstance(el, dict) and "ref" in el:
                        self._ref_cache[str(el["ref"])] = el
                self._last_snapshot = data
                self._last_snapshot_ts = time.monotonic()
                return data
            return {"elements": [], "raw": data}

    async def resolve_ref(self, ref: str) -> tuple[float, float]:
        resp = await self._eval_runtime(
            f"window.__psycursis.resolveRef({json.dumps(str(ref))})"
        )
        data = self._extract_eval_value(resp)
        if isinstance(data, dict) and data.get("ok") and "x" in data and "y" in data:
            return float(data["x"]), float(data["y"])
        cached = self._ref_cache.get(str(ref))
        if cached is not None and "x" in cached and "y" in cached:
            return float(cached["x"]), float(cached["y"])
        raise KeyError(f"Unknown or detached DOM ref: {ref!r}")

    async def move_cursor(self, slot: CursorSlot, x: float, y: float) -> dict[str, Any]:
        pid = self._pointer_id(slot)
        if self.mode == "hybrid":
            self._enqueue_visual(
                f"window.__psycursis.visualMove({pid}, {x}, {y}, "
                f"{json.dumps(slot.color)}, {json.dumps(slot.label)})"
            )
            moved = None
            if time.monotonic() >= self._bg_input_fallback_until:
                moved = await self._hover(x, y, timeout=0.6)
            if moved is None:
                return {"ok": True, "mode": "hybrid_bg_pointer", "cursor_id": slot.cursor_id, "x": x, "y": y}
            return moved
        if self.mode == "pointer":
            expr = (
                f"window.__psycursis.move({pid}, {x}, {y}, "
                f"{json.dumps(slot.color)}, {json.dumps(slot.label)})"
            )
            return await self._eval_runtime(expr)
        return {"ok": True, "mode": "touch", "cursor_id": slot.cursor_id, "x": x, "y": y}

    async def _mouse_free(self) -> None:
        """Wait until no cursor holds a button down. What the caller sends next still goes out first."""
        async with self.mouse_lock:
            pass

    async def _hover(self, x: float, y: float, timeout: float) -> dict[str, Any] | None:
        """Move the real mouse. None means the tab takes no input now, for example in the background."""
        await self._mouse_free()
        try:
            return await self.send(
                "Input.dispatchMouseEvent", {"type": "mouseMoved", "x": x, "y": y}, timeout=timeout
            )
        except asyncio.TimeoutError:
            self._bg_input_fallback_until = time.monotonic() + 2.0
            return None

    async def _press_and_release(self, x: float, y: float, button: str, clicks: int) -> bool:
        """Click with the real mouse while holding `mouse_lock`. False if the page is too busy to confirm.

        Everything goes out at once, because waiting for each reply would cost every cursor a frame.
        The page then has the events queued, so a click that is not confirmed must never be repeated.
        """
        events: list[dict[str, Any]] = [{"type": "mouseMoved"}]
        for count in range(1, clicks + 1):
            events.append({"type": "mousePressed", "button": button, "clickCount": count})
            events.append({"type": "mouseReleased", "button": button, "clickCount": count})
        try:
            await asyncio.gather(
                *(
                    self.send("Input.dispatchMouseEvent", {**event, "x": x, "y": y}, timeout=1.5 * max(1, i))
                    for i, event in enumerate(events)
                )
            )
            return True
        except asyncio.TimeoutError:
            return False

    async def _page_click(
        self, slot: CursorSlot, x: float, y: float, button: str, clicks: int
    ) -> dict[str, Any]:
        return await self._eval_runtime(
            f"window.__psycursis.click({self._pointer_id(slot)}, {x}, {y}, "
            f"{json.dumps(slot.color)}, {json.dumps(slot.label)}, {_BUTTONS[button]}, {clicks})"
        )

    async def _hybrid_click(
        self, slot: CursorSlot, x: float, y: float, button: str = "left", clicks: int = 1, text: str | None = None
    ) -> dict[str, Any]:
        """Click with the real mouse, then type `text` before another cursor can take the focus."""
        self._enqueue_visual(
            f"window.__psycursis.visualClick({self._pointer_id(slot)}, {x}, {y}, "
            f"{json.dumps(slot.color)}, {json.dumps(slot.label)})"
        )
        if await self._hover(x, y, timeout=1.5) is None:
            result = await self._page_click(slot, x, y, button, clicks)
            if text is not None:
                await self.send("Input.insertText", {"text": text})
            return result
        result = {"ok": True, "mode": "hybrid", "cursor_id": slot.cursor_id, "x": x, "y": y}
        async with self.mouse_lock:
            if not await self._press_and_release(x, y, button, clicks):
                result["note"] = "The page is still busy; the click is queued there."
            if text is not None:
                await self.send("Input.insertText", {"text": text})
        return result

    async def click(
        self,
        slot: CursorSlot,
        x: float,
        y: float,
        button: str = "left",
        clicks: int = 1,
    ) -> dict[str, Any]:
        if button not in _BUTTONS:
            raise ValueError(f"Unsupported button {button!r} (expected 'left', 'right' or 'middle')")
        if clicks < 1:
            raise ValueError(f"clicks must be at least 1, not {clicks}")
        if clicks > _MAX_CLICKS:
            raise ValueError(f"clicks must be at most {_MAX_CLICKS} on a browser page, not {clicks}")
        if self.mode == "hybrid":
            return await self._hybrid_click(slot, x, y, button, clicks)
        if self.mode == "pointer":
            return await self._page_click(slot, x, y, button, clicks)
        if button != "left":
            raise ValueError(f"A {button}-click is not possible in touch mode; use cdp_mode 'hybrid' or 'pointer'")
        point = {"x": x, "y": y, "id": slot.index}
        async with self.mouse_lock:
            for _ in range(clicks):
                await self.send("Input.dispatchTouchEvent", {"type": "touchStart", "touchPoints": [point]})
                await self.send("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})
        return {"ok": True, "mode": "touch", "cursor_id": slot.cursor_id, "x": x, "y": y}

    async def scroll(
        self, slot: CursorSlot, x: float, y: float, dx: float = 0.0, dy: float = 0.0
    ) -> dict[str, Any]:
        pid = self._pointer_id(slot)
        if self.mode == "hybrid":
            self._enqueue_visual(
                f"window.__psycursis.visualMove({pid}, {x}, {y}, "
                f"{json.dumps(slot.color)}, {json.dumps(slot.label)})"
            )
            await self._mouse_free()
            return await self.send(
                "Input.dispatchMouseEvent",
                {"type": "mouseWheel", "x": x, "y": y, "deltaX": dx, "deltaY": dy},
            )
        if self.mode == "pointer":
            expr = (
                f"window.__psycursis.scroll({pid}, {x}, {y}, {dx}, {dy}, "
                f"{json.dumps(slot.color)}, {json.dumps(slot.label)})"
            )
            return await self._eval_runtime(expr)
        await self._mouse_free()
        return await self.send(
            "Input.dispatchMouseEvent",
            {"type": "mouseWheel", "x": x, "y": y, "deltaX": dx, "deltaY": dy},
        )

    async def type_text(
        self,
        slot: CursorSlot,
        text: str,
        x: float | None = None,
        y: float | None = None,
        ref: str | None = None,
    ) -> dict[str, Any]:
        if ref is not None:
            tx, ty = await self.resolve_ref(ref)
        else:
            tx = float(x if x is not None else slot.x)
            ty = float(y if y is not None else slot.y)
        slot.x = tx
        slot.y = ty
        pid = self._pointer_id(slot)
        if self.mode == "hybrid":
            async with self._focus_lock:
                await self._hybrid_click(slot, tx, ty, text=str(text))
            return {"ok": True, "mode": "hybrid", "pointerId": pid, "x": tx, "y": ty, "length": len(text)}
        expr = (
            f"window.__psycursis.type({pid}, {tx}, {ty}, {json.dumps(text)}, "
            f"{json.dumps(slot.color)}, {json.dumps(slot.label)})"
        )
        resp = await self._eval_runtime(expr)
        value = self._extract_eval_value(resp)
        return value if isinstance(value, dict) else {"ok": True, "pointerId": pid, "value": value}

    async def navigate(self, url: str, wait_ms: int = 8000) -> dict[str, Any]:
        self._load_event.clear()
        self._ref_cache.clear()
        self._last_snapshot = None
        self._runtime_injected = False
        resp = await self.send("Page.navigate", {"url": url})
        timed_out = False
        if wait_ms > 0:
            try:
                await asyncio.wait_for(self._load_event.wait(), timeout=wait_ms / 1000.0)
            except asyncio.TimeoutError:
                timed_out = True
        if self.mode in {"pointer", "hybrid"}:
            try:
                await self.ensure_pointer_runtime()
            except Exception:
                pass
        return {
            "ok": not bool(resp.get("errorText")),
            "url": url,
            "frame_id": resp.get("frameId"),
            "error_text": resp.get("errorText"),
            "load_timed_out": timed_out,
        }

    async def press_key(self, key: str, modifiers: list[str] | None = None) -> dict[str, Any]:
        mod_bits = 0
        for m in modifiers or []:
            mod_bits |= _MODIFIER_BITS.get(m.lower(), 0)
        if key in _SPECIAL_KEYS:
            key_name, vk, text = _SPECIAL_KEYS[key]
            code = key_name
        elif len(key) == 1:
            key_name = key
            vk = ord(key.upper())
            text = key if mod_bits in (0, 8) else None
            code = f"Key{key.upper()}" if key.isalpha() else ""
        else:
            key_name, vk, text, code = key, 0, None, key

        down_params: dict[str, Any] = {
            "type": "rawKeyDown",
            "key": key_name,
            "windowsVirtualKeyCode": vk,
            "modifiers": mod_bits,
        }
        if code:
            down_params["code"] = code
        if text is not None:
            down_params["text"] = text
        async with self._focus_lock:
            await self.send("Input.dispatchKeyEvent", down_params)
            await self.send(
                "Input.dispatchKeyEvent",
                {"type": "keyUp", "key": key_name, "windowsVirtualKeyCode": vk, "modifiers": mod_bits},
            )
        return {"ok": True, "key": key, "modifiers": modifiers or []}

    async def select_option(self, slot: CursorSlot, ref: str, value: str) -> dict[str, Any]:
        del slot
        resp = await self._eval_runtime(
            f"window.__psycursis.selectOption({json.dumps(ref)}, {json.dumps(value)})"
        )
        val = self._extract_eval_value(resp)
        return val if isinstance(val, dict) else {"ok": True, "ref": ref, "value": value}

    async def wait_for(
        self,
        selector: str | None = None,
        text: str | None = None,
        timeout_ms: int = 5000,
        poll_ms: int = 120,
    ) -> dict[str, Any]:
        deadline = time.monotonic() + max(0, timeout_ms) / 1000.0
        while True:
            resp = await self._eval_runtime(
                f"window.__psycursis.waitForCheck({json.dumps(selector)}, {json.dumps(text)})"
            )
            val = self._extract_eval_value(resp)
            if isinstance(val, dict) and val.get("matched"):
                return {"matched": True, "selector": selector, "text": text}
            if time.monotonic() >= deadline:
                return {"matched": False, "timed_out": True, "selector": selector, "text": text}
            await asyncio.sleep(max(0.02, poll_ms / 1000.0))

    async def extract(self, mode: str = "text", max_chars: int = 4000) -> dict[str, Any]:
        resp = await self._eval_runtime(
            f"window.__psycursis.extract({json.dumps(mode)}, {int(max_chars)})"
        )
        val = self._extract_eval_value(resp)
        return val if isinstance(val, dict) else {"raw": val}

    async def _set_overlay_hidden_for_capture(self, hidden: bool) -> None:
        vis_bool = "false" if hidden else "true"
        vis_css = "hidden" if hidden else "visible"
        js = (
            "(() => {"
            f"  const vis = {vis_bool};"
            "  if (window.__psycursis && typeof window.__psycursis.setOverlayVisible === 'function') {"
            "    window.__psycursis.setOverlayVisible(vis);"
            "  } else {"
            "    const el = document.getElementById('__psycursis_overlay');"
            f"    if (el) el.style.visibility = '{vis_css}';"
            "  }"
            + (
                "  return new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)));"
                if hidden
                else "  return true;"
            )
            + "})()"
        )
        await self.send(
            "Runtime.evaluate",
            {"expression": js, "returnByValue": True, "awaitPromise": hidden},
        )

    async def screenshot(
        self,
        fmt: str = "png",
        quality: int = 80,
        full_page: bool = False,
        out_path: str | None = None,
        hide_overlay: bool = True,
    ) -> dict[str, Any]:
        params: dict[str, Any] = {"format": fmt, "captureBeyondViewport": bool(full_page)}
        if fmt == "jpeg":
            params["quality"] = int(quality)
        did_hide = False
        if hide_overlay and self._runtime_injected:
            async with self._overlay_hide_lock:
                self._overlay_hide_depth += 1
                did_hide = True
                if self._overlay_hide_depth == 1:
                    try:
                        await self._set_overlay_hidden_for_capture(True)
                    except (OSError, TimeoutError, RuntimeError) as exc:
                        logger.debug("Hide overlay before screenshot failed: %s", exc)
        try:
            resp = await self.send("Page.captureScreenshot", params)
        finally:
            if did_hide:
                async with self._overlay_hide_lock:
                    self._overlay_hide_depth = max(0, self._overlay_hide_depth - 1)
                    if self._overlay_hide_depth == 0:
                        try:
                            await self._set_overlay_hidden_for_capture(False)
                        except (OSError, TimeoutError, RuntimeError) as exc:
                            logger.debug("Restore overlay after screenshot failed: %s", exc)
        data_b64 = str(resp.get("data", ""))
        raw = base64.b64decode(data_b64) if data_b64 else b""
        if out_path:
            Path(out_path).parent.mkdir(parents=True, exist_ok=True)
            Path(out_path).write_bytes(raw)
            return {"format": fmt, "bytes_len": len(raw), "out_path": out_path}
        return {"format": fmt, "bytes_len": len(raw), "out_path": None, "data_base64": data_b64}

    async def begin_observe(self) -> dict[str, Any]:
        resp = await self._eval_runtime("window.__psycursis.beginObserve()")
        val = self._extract_eval_value(resp)
        return val if isinstance(val, dict) else {"ok": True, "observing": True}

    async def end_observe(self) -> dict[str, Any]:
        resp = await self._eval_runtime("window.__psycursis.endObserve()")
        val = self._extract_eval_value(resp)
        summary = val if isinstance(val, dict) else {"raw": val}
        telemetry = self.get_telemetry(clear=True)
        summary["console_errors"] = telemetry["console_errors"]
        summary["network_errors"] = telemetry["network_errors"]
        summary["dialogs"] = telemetry["dialogs"]
        return summary

    async def show_candidates(
        self, slot: CursorSlot, candidates: list[dict[str, Any]]
    ) -> dict[str, Any]:
        pid = self._pointer_id(slot)
        expr = (
            f"window.__psycursis.showCandidates({pid}, "
            f"{json.dumps(slot.color)}, {json.dumps(candidates)})"
        )
        resp = await self._eval_runtime(expr)
        val = self._extract_eval_value(resp)
        return val if isinstance(val, dict) else {"ok": True}

    async def set_cursor_meta(
        self, slot: CursorSlot, meta: dict[str, Any]
    ) -> dict[str, Any]:
        pid = self._pointer_id(slot)
        expr = (
            f"window.__psycursis.setCursorMeta({pid}, {json.dumps(meta)}, "
            f"{json.dumps(slot.color)}, {json.dumps(slot.label)})"
        )
        resp = await self._eval_runtime(expr)
        val = self._extract_eval_value(resp)
        return val if isinstance(val, dict) else {"ok": True}

    async def update_hud(self, stats: dict[str, Any]) -> dict[str, Any]:
        expr = f"window.__psycursis.updateHud({json.dumps(stats)})"
        resp = await self._eval_runtime(expr)
        val = self._extract_eval_value(resp)
        return val if isinstance(val, dict) else {"ok": True}

    async def layout_audit(self, highlight: bool = True) -> dict[str, Any]:
        resp = await self._eval_runtime(
            f"window.__psycursis.layoutAudit({json.dumps(bool(highlight))})"
        )
        val = self._extract_eval_value(resp)
        return val if isinstance(val, dict) else {
            "overlap_count": 0,
            "clipped_count": 0,
            "offscreen_count": 0,
            "overlaps": [],
            "clipped": [],
            "offscreen": [],
        }

    async def emit_data_packet(
        self,
        from_slot: CursorSlot,
        to_slot: CursorSlot,
        label: str = "DATA",
        color: str = "#22d3ee",
    ) -> dict[str, Any]:
        expr = (
            f"window.__psycursis.dataPacket({self._pointer_id(from_slot)}, "
            f"{self._pointer_id(to_slot)}, {json.dumps(label)}, {json.dumps(color)})"
        )
        resp = await self._eval_runtime(expr)
        val = self._extract_eval_value(resp)
        return val if isinstance(val, dict) else {"ok": True}

    async def set_human_bubble(
        self, x: float, y: float, radius: float = 110.0, active: bool = True
    ) -> dict[str, Any]:
        expr = (
            f"window.__psycursis.setHumanBubble({float(x)}, {float(y)}, "
            f"{float(radius)}, {json.dumps(bool(active))})"
        )
        resp = await self._eval_runtime(expr)
        val = self._extract_eval_value(resp)
        return val if isinstance(val, dict) else {"ok": True, "active": active}

    async def open_portal(
        self,
        x: float,
        y: float,
        direction: str = "out",
        label: str = "PORTAL",
        color: str = "#a78bfa",
    ) -> dict[str, Any]:
        expr = (
            f"window.__psycursis.openPortal({float(x)}, {float(y)}, "
            f"{json.dumps(direction)}, {json.dumps(label)}, {json.dumps(color)})"
        )
        resp = await self._eval_runtime(expr)
        val = self._extract_eval_value(resp)
        return val if isinstance(val, dict) else {"ok": True}

    async def emulate_network(
        self, offline: bool = False, latency_ms: int = 0
    ) -> dict[str, Any]:
        try:
            await self.send(
                "Network.emulateNetworkConditions",
                {
                    "offline": bool(offline),
                    "latency": int(max(0, latency_ms)),
                    "downloadThroughput": 0 if offline else -1,
                    "uploadThroughput": 0 if offline else -1,
                },
            )
            return {"ok": True, "offline": bool(offline), "latency_ms": int(latency_ms)}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    async def parallel_drag(
        self,
        slots_and_drags: list[tuple[CursorSlot, DragSpec]],
        target: TargetWindow,
    ) -> dict[str, Any]:
        del target
        if self.mode == "touch" or (self.mode == "hybrid" and len(slots_and_drags) == 1):
            async with self.mouse_lock:
                return await self._drag(slots_and_drags)
        return await self._drag(slots_and_drags)

    async def _drag(self, slots_and_drags: list[tuple[CursorSlot, DragSpec]]) -> dict[str, Any]:
        max_steps = max(drag.steps for _, drag in slots_and_drags)
        max_duration_ms = max(drag.duration_ms for _, drag in slots_and_drags)
        step_sleep = (max_duration_ms / 1000.0) / max(max_steps, 1)

        if self.mode == "touch":
            for step in range(max_steps + 1):
                t = step / max(max_steps, 1)
                touch_points = [
                    {
                        "id": slot.index,
                        "x": drag.from_x + (drag.to_x - drag.from_x) * t,
                        "y": drag.from_y + (drag.to_y - drag.from_y) * t,
                    }
                    for slot, drag in slots_and_drags
                ]
                ev_type = "touchStart" if step == 0 else ("touchEnd" if step == max_steps else "touchMove")
                await self.send(
                    "Input.dispatchTouchEvent",
                    {"type": ev_type, "touchPoints": [] if ev_type == "touchEnd" else touch_points},
                )
                if step_sleep > 0 and step < max_steps:
                    await asyncio.sleep(step_sleep)
            return {
                "tier": self.name,
                "execution_mode": "cdp_touch",
                "contacts": len(slots_and_drags),
                "steps": max_steps,
            }

        # Single drag in hybrid mode uses trusted CDP mouse events.
        if self.mode == "hybrid" and len(slots_and_drags) == 1:
            slot, drag = slots_and_drags[0]
            for step in range(max_steps + 1):
                t = step / max(max_steps, 1)
                x = drag.from_x + (drag.to_x - drag.from_x) * t
                y = drag.from_y + (drag.to_y - drag.from_y) * t
                self._enqueue_visual(
                    f"window.__psycursis.visualMove({self._pointer_id(slot)}, {x}, {y}, "
                    f"{json.dumps(slot.color)}, {json.dumps(slot.label)})"
                )
                if step == 0:
                    await self.send("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": x, "y": y})
                    await self.send("Input.dispatchMouseEvent", {"type": "mousePressed", "x": x, "y": y, "button": drag.button, "clickCount": 1})
                elif step == max_steps:
                    await self.send("Input.dispatchMouseEvent", {"type": "mouseReleased", "x": x, "y": y, "button": drag.button, "clickCount": 1})
                else:
                    await self.send("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": x, "y": y, "button": drag.button})
                if step_sleep > 0 and step < max_steps:
                    await asyncio.sleep(step_sleep)
            return {
                "tier": self.name,
                "execution_mode": "cdp_hybrid",
                "contacts": 1,
                "steps": max_steps,
            }

        # Multi-drag (pointer mode or hybrid multi-drag fallback) uses distinct pointerIds.
        await self.ensure_pointer_runtime()
        for step in range(max_steps + 1):
            t = step / max(max_steps, 1)
            fn = "down" if step == 0 else ("up" if step == max_steps else "move")
            calls = []
            for slot, drag in slots_and_drags:
                x = drag.from_x + (drag.to_x - drag.from_x) * t
                y = drag.from_y + (drag.to_y - drag.from_y) * t
                pid = self._pointer_id(slot)
                calls.append(
                    f"window.__psycursis.{fn}({pid}, {x}, {y}, "
                    f"{json.dumps(slot.color)}, {json.dumps(slot.label)})"
                )
            await self._eval_runtime("[" + ",".join(calls) + "]")
            if step_sleep > 0 and step < max_steps:
                await asyncio.sleep(step_sleep)
        return {
            "tier": self.name,
            "execution_mode": "cdp_hybrid_multidrag" if self.mode == "hybrid" else "cdp_pointer",
            "contacts": len(slots_and_drags),
            "steps": max_steps,
        }

    async def init_singularity(
        self,
        slot: CursorSlot,
        x: float | None = None,
        y: float | None = None,
    ) -> dict[str, Any]:
        """Materialize only the Prime cursor (`AI-01`) as the mitosis spawn anchor."""
        xj = "null" if x is None else str(float(x))
        yj = "null" if y is None else str(float(y))
        try:
            resp = await self._eval_runtime(
                f"window.__psycursis.initSingularity({xj}, {yj}, "
                f"{json.dumps(slot.color)}, {json.dumps(slot.label)})"
            )
            val = self._extract_eval_value(resp)
            return val if isinstance(val, dict) else {"ok": True}
        except Exception:
            return {"ok": False}

    async def converge(self, delay_ms: int = 180) -> dict[str, Any]:
        """Trigger non-blocking convergence of all satellite cursors back into `AI-01`."""
        try:
            resp = await self._eval_runtime(f"window.__psycursis.converge({int(max(0, delay_ms))})")
            val = self._extract_eval_value(resp)
            return val if isinstance(val, dict) else {"ok": True}
        except Exception:
            return {"ok": False}

    async def choreography_state(self) -> dict[str, Any]:
        """Inspect Singularity/Mitosis/Convergence cursor state in the overlay runtime."""
        resp = await self._eval_runtime("window.__psycursis.choreographyState()")
        val = self._extract_eval_value(resp)
        return val if isinstance(val, dict) else {}

    async def set_wormhole_nexus(
        self,
        active: bool,
        x: float | None = None,
        y: float | None = None,
        meta: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Activate, update, or collapse the spinning Canvas2D gravitational wormhole nexus."""
        xj = "null" if x is None else str(float(x))
        yj = "null" if y is None else str(float(y))
        mj = "null" if meta is None else json.dumps(meta)
        try:
            resp = await self._eval_runtime(
                f"window.__psycursis.setWormholeNexus({'true' if active else 'false'}, {xj}, {yj}, {mj})"
            )
            val = self._extract_eval_value(resp)
            return val if isinstance(val, dict) else {"ok": True}
        except (OSError, TimeoutError, RuntimeError) as exc:
            logger.debug("set_wormhole_nexus failed: %s", exc)
            return {"ok": False, "error": str(exc)}

    async def wormhole_pulse(
        self,
        from_x: float,
        from_y: float,
        to_x: float,
        to_y: float,
        label: str = "PKT",
        color: str = "#a78bfa",
    ) -> dict[str, Any]:
        """Emit a high-speed packet arc diving between two wormhole coordinates."""
        try:
            resp = await self._eval_runtime(
                f"window.__psycursis.wormholePulse({float(from_x)}, {float(from_y)}, "
                f"{float(to_x)}, {float(to_y)}, {json.dumps(label)}, {json.dumps(color)})"
            )
            val = self._extract_eval_value(resp)
            return val if isinstance(val, dict) else {"ok": True}
        except (OSError, TimeoutError, RuntimeError) as exc:
            logger.debug("wormhole_pulse failed: %s", exc)
            return {"ok": False, "error": str(exc)}

    async def wormhole_state(self) -> dict[str, Any]:
        """Inspect live wormhole nexus, portal, and packet-arc telemetry in the overlay runtime."""
        try:
            resp = await self._eval_runtime("window.__psycursis.wormholeState()")
            val = self._extract_eval_value(resp)
            return val if isinstance(val, dict) else {}
        except (OSError, TimeoutError, RuntimeError) as exc:
            logger.debug("wormhole_state failed: %s", exc)
            return {}

    async def export_session_state(self) -> dict[str, Any]:
        """Export cookies + localStorage + sessionStorage from the active tab for teleportation."""
        cookies: list[dict[str, Any]] = []
        try:
            cres = await self.send("Network.getCookies", {})
            raw_c = cres.get("cookies") if isinstance(cres, dict) else None
            if isinstance(raw_c, list):
                cookies = [c for c in raw_c if isinstance(c, dict)]
        except Exception:
            pass
        storage_js = """(() => {
          const read = (st) => {
            const out = {};
            try {
              for (let i = 0; i < Math.min(st.length, 100); i++) {
                const k = st.key(i);
                if (k !== null) out[k] = String(st.getItem(k) || '');
              }
            } catch (_) {}
            return out;
          };
          return {
            origin: String(location.origin || ''),
            url: String(location.href || ''),
            local_storage: read(localStorage),
            session_storage: read(sessionStorage),
          };
        })()"""
        sresp = await self._eval_runtime(storage_js)
        sval = self._extract_eval_value(sresp)
        st = sval if isinstance(sval, dict) else {}
        return {
            "origin": str(st.get("origin") or ""),
            "url": str(st.get("url") or ""),
            "cookies": cookies,
            "local_storage": dict(st.get("local_storage") or {}),
            "session_storage": dict(st.get("session_storage") or {}),
        }

    async def import_session_state(self, state: dict[str, Any]) -> dict[str, Any]:
        """Inject teleported cookies + localStorage + sessionStorage into the active tab."""
        cookies_set = 0
        raw_cookies = state.get("cookies")
        if isinstance(raw_cookies, list) and raw_cookies:
            sanitized: list[dict[str, Any]] = []
            for c in raw_cookies:
                if not isinstance(c, dict) or not c.get("name"):
                    continue
                item: dict[str, Any] = {
                    "name": str(c["name"]),
                    "value": str(c.get("value", "")),
                }
                for field in ("url", "domain", "path", "secure", "httpOnly", "sameSite", "expires"):
                    if field in c and c[field] is not None:
                        item[field] = c[field]
                sanitized.append(item)
            if sanitized:
                try:
                    await self.send("Network.setCookies", {"cookies": sanitized})
                    cookies_set = len(sanitized)
                except Exception:
                    pass

        ls_json = json.dumps(dict(state.get("local_storage") or {}))
        ss_json = json.dumps(dict(state.get("session_storage") or {}))
        inject_js = f"""(() => {{
          let lsN = 0, ssN = 0;
          try {{
            const ls = {ls_json};
            for (const [k, v] of Object.entries(ls)) {{ localStorage.setItem(k, String(v)); lsN++; }}
          }} catch (_) {{}}
          try {{
            const ss = {ss_json};
            for (const [k, v] of Object.entries(ss)) {{ sessionStorage.setItem(k, String(v)); ssN++; }}
          }} catch (_) {{}}
          return {{ local_storage_set: lsN, session_storage_set: ssN }};
        }})()"""
        r = await self._eval_runtime(inject_js)
        val = self._extract_eval_value(r)
        counts = val if isinstance(val, dict) else {}
        return {
            "cookies_set": cookies_set,
            "local_storage_set": int(counts.get("local_storage_set", 0)),
            "session_storage_set": int(counts.get("session_storage_set", 0)),
        }

    async def close(self) -> None:
        if self._visual_worker_task is not None:
            self._visual_worker_task.cancel()
            try:
                await self._visual_worker_task
            except asyncio.CancelledError:
                pass
            self._visual_worker_task = None
        self._visual_queue = None
        for task in list(self._dialog_tasks):
            task.cancel()
        self._dialog_tasks.clear()
        if self._reader_task is not None:
            self._reader_task.cancel()
            try:
                await self._reader_task
            except asyncio.CancelledError:
                pass
            self._reader_task = None
        if self._ws is not None:
            await self._ws.close()
            self._ws = None
        self._runtime_injected = False
        self._ref_cache.clear()
        self._oopif_sessions.clear()
        self._last_snapshot = None


class CdpMultiTabPool:
    """Maps individual cursors to separate Chromium/Electron tabs (1 cursor = 1 tab)."""

    def __init__(self) -> None:
        self._backends: dict[str, CdpMultiPointerBackend] = {}
        self._cursor_to_target: dict[str, str] = {}
        self._target_meta: dict[str, dict[str, Any]] = {}

    def backend_for_cursor(self, cursor_id: str) -> CdpMultiPointerBackend | None:
        target_id = self._cursor_to_target.get(cursor_id)
        if not target_id:
            return None
        backend = self._backends.get(target_id)
        if backend is not None and backend.is_available():
            return backend
        return None

    def target_id_for_cursor(self, cursor_id: str) -> str | None:
        return self._cursor_to_target.get(cursor_id)

    def window_meta(self, target_id: str) -> dict[str, Any]:
        return dict(self._target_meta.get(target_id) or {})

    def window_meta_for_cursor(self, cursor_id: str) -> dict[str, Any]:
        tid = self._cursor_to_target.get(cursor_id)
        return dict(self._target_meta.get(tid) or {}) if tid else {}

    def update_window_meta(
        self,
        target_id: str,
        *,
        cdp_url: str | None = None,
        window_id: int | None = None,
        bounds: dict[str, Any] | None = None,
    ) -> None:
        meta = self._target_meta.setdefault(target_id, {"target_id": target_id})
        if cdp_url is not None:
            meta["cdp_url"] = cdp_url
        if window_id is not None:
            meta["window_id"] = int(window_id)
        if bounds is not None:
            meta["bounds"] = dict(bounds)

    def all_backends(self) -> list[CdpMultiPointerBackend]:
        return list(self._backends.values())

    async def attach_windows(
        self,
        cdp_urls: list[str],
        cursor_ids: list[str],
        mapping: dict[str, str] | None = None,
        mode: str = "pointer",
    ) -> dict[str, Any]:
        """Attach pool cursors across multiple independent CDP browser endpoints/windows."""
        all_targets: list[dict[str, Any]] = []
        for url in cdp_urls:
            try:
                targets = await list_cdp_targets(url)
            except (OSError, TimeoutError, RuntimeError, ValueError) as exc:
                logger.warning("attach_windows skipping unreachable CDP endpoint %s: %s", url, exc)
                continue
            page_targets = [t for t in targets if t.get("type") == "page"] or targets
            for t in page_targets:
                all_targets.append({**t, "cdp_url": url})
        if not all_targets:
            raise RuntimeError(f"No CDP page targets found across {cdp_urls}")

        by_id = {str(t["target_id"]): t for t in all_targets}
        assignments: dict[str, str] = {}
        needed_ids: list[str] = []
        for idx, cid in enumerate(cursor_ids):
            requested = mapping.get(cid) if mapping else None
            if requested:
                if requested not in by_id:
                    raise KeyError(
                        f"Requested target_id {requested!r} not found across {cdp_urls}."
                    )
                tid = requested
            else:
                tid = str(all_targets[idx % len(all_targets)]["target_id"])
            assignments[cid] = tid
            if tid not in needed_ids:
                needed_ids.append(tid)

        async def _ensure_one(tid: str) -> None:
            meta = by_id[tid]
            existing = self._backends.get(tid)
            if existing is not None and existing.is_available() and existing.mode == mode:
                self._target_meta[tid] = {**self._target_meta.get(tid, {}), **meta}
                return
            if existing is not None:
                await existing.close()
            backend = CdpMultiPointerBackend(meta["ws_url"], mode=mode)
            await backend.start()
            self._backends[tid] = backend
            self._target_meta[tid] = dict(meta)

        await asyncio.gather(*(_ensure_one(tid) for tid in needed_ids))
        self._cursor_to_target.update(assignments)
        return {
            "cdp_urls": list(cdp_urls),
            "mode": mode,
            "attached_windows": len(needed_ids),
            "assignments": [
                {
                    "cursor_id": cid,
                    "target_id": tid,
                    "cdp_url": by_id[tid].get("cdp_url", ""),
                    "title": by_id[tid].get("title", ""),
                    "url": by_id[tid].get("url", ""),
                }
                for cid, tid in assignments.items()
            ],
        }

    async def attach_single_cursor(
        self, cursor_id: str, target_meta: dict[str, Any], mode: str = "hybrid"
    ) -> CdpMultiPointerBackend:
        tid = str(target_meta["target_id"])
        existing = self._backends.get(tid)
        if existing is not None and existing.is_available() and existing.mode == mode:
            self._cursor_to_target[cursor_id] = tid
            return existing
        if existing is not None:
            await existing.close()
        backend = CdpMultiPointerBackend(str(target_meta["ws_url"]), mode=mode)
        await backend.start()
        self._backends[tid] = backend
        self._target_meta[tid] = target_meta
        self._cursor_to_target[cursor_id] = tid
        return backend

    async def detach_target(self, target_id: str) -> None:
        backend = self._backends.pop(target_id, None)
        self._target_meta.pop(target_id, None)
        for cid, tid in list(self._cursor_to_target.items()):
            if tid == target_id:
                self._cursor_to_target.pop(cid, None)
        if backend is not None:
            await backend.close()

    async def attach_tabs(
        self,
        cdp_url: str,
        cursor_ids: list[str],
        mapping: dict[str, str] | None = None,
        mode: str = "pointer",
    ) -> dict[str, Any]:
        targets = await list_cdp_targets(cdp_url)
        page_targets = [t for t in targets if t.get("type") == "page"] or targets
        if not page_targets:
            raise RuntimeError(f"No CDP page targets found at {cdp_url}")

        by_id = {t["target_id"]: t for t in page_targets}
        assignments: dict[str, str] = {}
        needed_ids: list[str] = []

        for idx, cid in enumerate(cursor_ids):
            requested = mapping.get(cid) if mapping else None
            if requested:
                if requested not in by_id:
                    raise KeyError(
                        f"Requested target_id {requested!r} not found. "
                        f"Available: {list(by_id.keys())}"
                    )
                tid = requested
            else:
                tid = page_targets[idx % len(page_targets)]["target_id"]
            assignments[cid] = tid
            if tid not in needed_ids:
                needed_ids.append(tid)

        async def _ensure_backend(tid: str) -> None:
            existing = self._backends.get(tid)
            if existing is not None and existing.is_available() and existing.mode == mode:
                return
            if existing is not None:
                await existing.close()
            meta = by_id[tid]
            backend = CdpMultiPointerBackend(meta["ws_url"], mode=mode)
            await backend.start()
            self._backends[tid] = backend
            self._target_meta[tid] = meta

        await asyncio.gather(*(_ensure_backend(tid) for tid in needed_ids))
        self._cursor_to_target.update(assignments)

        return {
            "cdp_url": cdp_url,
            "mode": mode,
            "attached_tabs": len(needed_ids),
            "assignments": [
                {
                    "cursor_id": cid,
                    "target_id": tid,
                    "title": by_id[tid].get("title", ""),
                    "url": by_id[tid].get("url", ""),
                }
                for cid, tid in assignments.items()
            ],
        }

    async def close_all(self) -> None:
        backends = list(self._backends.values())
        self._backends.clear()
        self._cursor_to_target.clear()
        self._target_meta.clear()
        if backends:
            await asyncio.gather(*(b.close() for b in backends), return_exceptions=True)
