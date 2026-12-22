"""Tier 4 cross-platform Chromium/Electron CDP backend (hybrid, pointer, and touch modes)."""

from __future__ import annotations

import asyncio
import base64
import fnmatch
import json
import time
import urllib.parse
import urllib.request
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
from .cdp_ws import AsyncWebSocketClient, _http_get_json, _http_request, _is_local_host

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


async def list_cdp_targets(cdp_url: str, timeout: float = 5.0) -> list[dict[str, Any]]:
    """Return normalized CDP target entries (page tabs) from `/json`."""
    if cdp_url.startswith(("ws://", "wss://")):
        return [
            {
                "target_id": "ws-direct",
                "type": "page",
                "title": "",
                "url": cdp_url,
                "ws_url": cdp_url,
            }
        ]
    list_url = cdp_url.rstrip("/") + "/json"
    raw = await asyncio.to_thread(_http_get_json, list_url, timeout)
    targets: list[dict[str, Any]] = []
    for idx, item in enumerate(raw):
        if not isinstance(item, dict) or not item.get("webSocketDebuggerUrl"):
            continue
        targets.append(
            {
                "target_id": str(item.get("id") or f"target-{idx}"),
                "type": str(item.get("type") or "page"),
                "title": str(item.get("title") or ""),
                "url": str(item.get("url") or ""),
                "ws_url": str(item["webSocketDebuggerUrl"]),
            }
        )
    return targets


async def create_cdp_tab(
    cdp_url: str, url: str = "about:blank", timeout: float = 5.0
) -> dict[str, Any]:
    """Open a new Chromium/Electron tab via `/json/new` (PUT preferred, GET fallback)."""
    base = cdp_url.rstrip("/")
    encoded = urllib.parse.quote(url, safe="")
    new_url = f"{base}/json/new?{encoded}"

    def _call() -> dict[str, Any]:
        try:
            data = _http_request(new_url, method="PUT", timeout=timeout)
        except Exception:
            data = _http_request(new_url, method="GET", timeout=timeout)
        return json.loads(data.decode("utf-8"))

    item = await asyncio.to_thread(_call)
    return {
        "target_id": str(item.get("id") or ""),
        "type": str(item.get("type") or "page"),
        "title": str(item.get("title") or ""),
        "url": str(item.get("url") or url),
        "ws_url": str(item.get("webSocketDebuggerUrl") or ""),
    }


async def create_isolated_cdp_tab(
    cdp_url: str,
    url: str = "about:blank",
    browser_context_id: str | None = None,
    timeout: float = 5.0,
) -> dict[str, Any]:
    """Create a tab inside an isolated Chromium BrowserContext (dedicated cookie/storage jar)."""
    created_context = False
    if browser_context_id:
        ctx_id = str(browser_context_id)
    else:
        ctx_res = await send_browser_cdp(cdp_url, "Target.createBrowserContext", {}, timeout=timeout)
        ctx_id = str(ctx_res.get("browserContextId") or "")
        if not ctx_id:
            raise RuntimeError(f"Target.createBrowserContext returned no browserContextId: {ctx_res}")
        created_context = True

    tgt_res = await send_browser_cdp(
        cdp_url,
        "Target.createTarget",
        {"url": url, "browserContextId": ctx_id},
        timeout=timeout,
    )
    tid = str(tgt_res.get("targetId") or "")
    if not tid:
        raise RuntimeError(f"Target.createTarget returned no targetId: {tgt_res}")

    meta: dict[str, Any] | None = None
    for _ in range(10):
        try:
            targets = await list_cdp_targets(cdp_url, timeout=timeout)
            for t in targets:
                if t.get("target_id") == tid and t.get("ws_url"):
                    meta = t
                    break
        except Exception:
            pass
        if meta is not None:
            break
        await asyncio.sleep(0.05)

    if meta is None:
        ws_url = ""
        if not cdp_url.startswith(("ws://", "wss://")):
            try:
                info = await asyncio.to_thread(_http_get_json, cdp_url.rstrip("/") + "/json/version", timeout)
                bws = str(info.get("webSocketDebuggerUrl") or "")
                parsed = urllib.parse.urlparse(bws)
                if parsed.scheme and parsed.netloc:
                    ws_url = f"{parsed.scheme}://{parsed.netloc}/devtools/page/{tid}"
            except Exception:
                pass
        meta = {"target_id": tid, "type": "page", "title": "", "url": url, "ws_url": ws_url}

    return {
        **meta,
        "browser_context_id": ctx_id,
        "created_context": created_context,
        "isolated": True,
    }


async def get_window_for_target(
    cdp_url: str, target_id: str, timeout: float = 5.0
) -> dict[str, Any]:
    """Return `{window_id, bounds}` for a CDP target ID via `Browser.getWindowForTarget`."""
    res = await send_browser_cdp(
        cdp_url, "Browser.getWindowForTarget", {"targetId": target_id}, timeout=timeout
    )
    return {
        "window_id": res.get("windowId"),
        "bounds": dict(res.get("bounds") or {}),
    }


async def set_window_bounds(
    cdp_url: str,
    window_id: int,
    bounds: dict[str, Any],
    timeout: float = 5.0,
) -> dict[str, Any]:
    """Move, resize, or change windowState of an OS browser window via CDP."""
    clean: dict[str, Any] = {}
    for key in ("left", "top", "width", "height"):
        if key in bounds and bounds[key] is not None:
            clean[key] = int(bounds[key])
    if bounds.get("window_state") or bounds.get("windowState"):
        clean["windowState"] = str(bounds.get("window_state") or bounds.get("windowState"))
    await send_browser_cdp(
        cdp_url,
        "Browser.setWindowBounds",
        {"windowId": int(window_id), "bounds": clean},
        timeout=timeout,
    )
    return {"ok": True, "window_id": int(window_id), "bounds": clean}


async def create_cdp_window(
    cdp_url: str,
    url: str = "about:blank",
    bounds: dict[str, Any] | None = None,
    isolated: bool = False,
    context_id: str | None = None,
    timeout: float = 5.0,
) -> dict[str, Any]:
    """Open a real separate browser window via `Target.createTarget(newWindow=True)`."""
    created_context = False
    ctx_id: str | None = str(context_id) if context_id else None
    if isolated and not ctx_id:
        ctx_res = await send_browser_cdp(cdp_url, "Target.createBrowserContext", {}, timeout=timeout)
        ctx_id = str(ctx_res.get("browserContextId") or "")
        if not ctx_id:
            raise RuntimeError(f"Target.createBrowserContext returned no browserContextId: {ctx_res}")
        created_context = True

    params: dict[str, Any] = {"url": url, "newWindow": True}
    if ctx_id:
        params["browserContextId"] = ctx_id
    if bounds:
        for key in ("width", "height"):
            if bounds.get(key) is not None:
                params[key] = int(bounds[key])
    try:
        tgt_res = await send_browser_cdp(cdp_url, "Target.createTarget", params, timeout=timeout)
    except Exception:
        # Some headless builds reject width/height on createTarget; retry minimal.
        params.pop("width", None)
        params.pop("height", None)
        tgt_res = await send_browser_cdp(cdp_url, "Target.createTarget", params, timeout=timeout)

    tid = str(tgt_res.get("targetId") or "")
    if not tid:
        raise RuntimeError(f"Target.createTarget returned no targetId: {tgt_res}")

    meta: dict[str, Any] | None = None
    for _ in range(12):
        try:
            targets = await list_cdp_targets(cdp_url, timeout=timeout)
            for t in targets:
                if t.get("target_id") == tid and t.get("ws_url"):
                    meta = t
                    break
        except Exception:
            pass
        if meta is not None:
            break
        await asyncio.sleep(0.05)

    if meta is None:
        ws_url = ""
        if not cdp_url.startswith(("ws://", "wss://")):
            try:
                info = await asyncio.to_thread(_http_get_json, cdp_url.rstrip("/") + "/json/version", timeout)
                parsed = urllib.parse.urlparse(str(info.get("webSocketDebuggerUrl") or ""))
                if parsed.scheme and parsed.netloc:
                    ws_url = f"{parsed.scheme}://{parsed.netloc}/devtools/page/{tid}"
            except Exception:
                pass
        meta = {"target_id": tid, "type": "page", "title": "", "url": url, "ws_url": ws_url}

    win_id: int | None = None
    actual_bounds: dict[str, Any] = dict(bounds or {})
    try:
        win_info = await get_window_for_target(cdp_url, tid, timeout=timeout)
        if win_info.get("window_id") is not None:
            win_id = int(win_info["window_id"])
            if bounds:
                try:
                    await set_window_bounds(cdp_url, win_id, bounds, timeout=timeout)
                    actual_bounds = dict(bounds)
                except Exception:
                    if win_info.get("bounds"):
                        actual_bounds = dict(win_info["bounds"])
            elif win_info.get("bounds"):
                actual_bounds = dict(win_info["bounds"])
    except Exception:
        pass

    return {
        **meta,
        "cdp_url": cdp_url,
        "window_id": win_id,
        "bounds": actual_bounds,
        "browser_context_id": ctx_id,
        "created_context": created_context,
        "isolated": bool(isolated or ctx_id),
        "new_window": True,
    }


async def list_cdp_windows(cdp_urls: list[str], timeout: float = 5.0) -> list[dict[str, Any]]:
    """Inventory browser windows and page targets across one or many CDP endpoints."""
    windows: list[dict[str, Any]] = []
    for base in cdp_urls:
        try:
            targets = await list_cdp_targets(base, timeout=timeout)
        except Exception as exc:
            windows.append({"cdp_url": base, "error": str(exc), "targets": []})
            continue
        page_targets = [t for t in targets if t.get("type") == "page"] or targets
        grouped: dict[str, dict[str, Any]] = {}
        for t in page_targets:
            tid = str(t["target_id"])
            win_id: Any = tid
            bounds: dict[str, Any] = {}
            try:
                wi = await get_window_for_target(base, tid, timeout=min(timeout, 2.0))
                if wi.get("window_id") is not None:
                    win_id = wi["window_id"]
                bounds = dict(wi.get("bounds") or {})
            except Exception:
                pass
            key = f"{base}::{win_id}"
            if key not in grouped:
                grouped[key] = {
                    "cdp_url": base,
                    "window_id": win_id,
                    "bounds": bounds,
                    "targets": [],
                }
            grouped[key]["targets"].append(t)
        windows.extend(grouped.values())
    return windows


async def close_cdp_tab(cdp_url: str, target_id: str, timeout: float = 5.0) -> dict[str, Any]:
    """Close a Chromium/Electron tab via `/json/close/<target_id>`."""
    close_url = f"{cdp_url.rstrip('/')}/json/close/{urllib.parse.quote(target_id, safe='')}"
    raw = await asyncio.to_thread(_http_request, close_url, "GET", timeout)
    return {"closed": True, "target_id": target_id, "response": raw.decode("utf-8", errors="replace").strip()}


async def resolve_cdp_ws_url(cdp_url: str) -> str:
    """Resolve an http(s) CDP endpoint via `/json` or pass through a ws(s) URL."""
    if cdp_url.startswith(("ws://", "wss://")):
        return cdp_url
    targets = await list_cdp_targets(cdp_url)
    for item in targets:
        if item.get("type") == "page" and item.get("ws_url"):
            return str(item["ws_url"])
    for item in targets:
        if item.get("ws_url"):
            return str(item["ws_url"])
    raise RuntimeError(f"No debuggable CDP target found at {cdp_url.rstrip('/')}/json")


async def send_browser_cdp(
    cdp_url: str,
    method: str,
    params: dict[str, Any] | None = None,
    timeout: float = 5.0,
) -> dict[str, Any]:
    """Send a browser-level CDP command via `/json/version` webSocketDebuggerUrl."""
    if cdp_url.startswith(("ws://", "wss://")):
        if "/devtools/browser/" not in cdp_url:
            raise RuntimeError("Browser-level CDP endpoint requires an http(s) URL or /devtools/browser/ WS")
        ws_url = cdp_url
    else:
        info = await asyncio.to_thread(_http_get_json, cdp_url.rstrip("/") + "/json/version", timeout)
        ws_url = str(info.get("webSocketDebuggerUrl") or "")
        if not ws_url:
            raise RuntimeError(f"No browser webSocketDebuggerUrl at {cdp_url.rstrip('/')}/json/version")

    ws = AsyncWebSocketClient(ws_url)
    await asyncio.wait_for(ws.connect(), timeout=timeout)
    try:
        msg_id = 1
        await ws.send_text(json.dumps({"id": msg_id, "method": method, "params": params or {}}))
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            remaining = max(0.05, deadline - time.monotonic())
            raw = await asyncio.wait_for(ws.recv_text(), timeout=remaining)
            data = json.loads(raw)
            if data.get("id") == msg_id:
                if "error" in data:
                    raise RuntimeError(f"CDP browser error: {data['error']}")
                return dict(data.get("result") or {})
        raise TimeoutError(f"Timed out waiting for browser CDP response to {method}")
    finally:
        await ws.close()


class CdpMultiPointerBackend:
    """Simultaneous multi-pointer, multi-touch, and trusted hybrid CDP backend."""

    name = BackendTier.CDP_BROWSER.value

    def __init__(
        self,
        cdp_url: str,
        mode: str = "pointer",
        auto_accept_dialogs: bool = False,
        auto_reconnect: bool = True,
    ) -> None:
        if mode not in {"hybrid", "pointer", "touch"}:
            raise ValueError(
                f"Unsupported CDP mode: {mode!r} (expected 'hybrid', 'pointer', or 'touch')"
            )
        self.cdp_url = cdp_url
        self.mode = mode
        self.auto_accept_dialogs = bool(auto_accept_dialogs)
        self.auto_reconnect = bool(auto_reconnect)
        self._ws: AsyncWebSocketClient | None = None
        self._reader_task: asyncio.Task[None] | None = None
        self._pending: dict[int, asyncio.Future[dict[str, Any]]] = {}
        self._next_id = 1
        self._runtime_injected = False
        self._ref_cache: dict[str, dict[str, Any]] = {}
        self._load_event = asyncio.Event()
        self._snapshot_lock = asyncio.Lock()
        self._focus_lock = asyncio.Lock()
        self._last_snapshot: dict[str, Any] | None = None
        self._last_snapshot_ts: float = 0.0
        self.snapshot_eval_count: int = 0
        # v1.0 OOPIF sessions & live telemetry buffers
        self._oopif_sessions: dict[str, dict[str, Any]] = {}
        self.console_errors: list[dict[str, Any]] = []
        self.network_errors: list[dict[str, Any]] = []
        self.dialog_events: list[dict[str, Any]] = []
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

    def is_available(self) -> bool:
        return self._ws is not None and self._ws.is_connected

    async def start(self) -> None:
        if self._ws is not None and self._ws.is_connected:
            return
        ws_url = await resolve_cdp_ws_url(self.cdp_url)
        ws = AsyncWebSocketClient(ws_url)
        await ws.connect()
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
            except Exception:
                pass
        if self.mode in {"pointer", "hybrid"}:
            try:
                await self.send(
                    "Page.addScriptToEvaluateOnNewDocument",
                    {"source": _OVERLAY_RUNTIME_JS},
                )
            except Exception:
                pass
            await self.ensure_pointer_runtime()

    def _schedule_dialog_dismiss(self, accept: bool) -> None:
        async def _dismiss() -> None:
            try:
                await self.send("Page.handleJavaScriptDialog", {"accept": accept})
            except Exception:
                pass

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
            except Exception:
                pass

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
        except Exception:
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
                except Exception:
                    pass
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
                    await self.send(
                        "Fetch.failRequest",
                        {"requestId": req_id, "errorReason": str(fail_reason)},
                    )
                    return
                status = matched.get("status")
                if status is not None:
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
            except Exception:
                pass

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
        except Exception:
            pass
        return self.list_network_faults()

    async def sync_fetch_interception(self) -> None:
        try:
            if self._fault_rules or self.mock_registry.rules:
                await self.send("Fetch.enable", {"patterns": [{"urlPattern": "*"}]})
            else:
                await self.send("Fetch.disable", {})
        except Exception:
            pass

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
                    self.console_errors.append(
                        {
                            "text": str(details.get("text", "uncaught exception"))[:300],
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
        return result

    def _pointer_id(self, slot: CursorSlot) -> int:
        return 101 + slot.index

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
            await self._eval_runtime(
                f"window.__psycursis.visualMove({pid}, {x}, {y}, "
                f"{json.dumps(slot.color)}, {json.dumps(slot.label)})"
            )
            if time.monotonic() < self._bg_input_fallback_until:
                return {"ok": True, "mode": "hybrid_bg_pointer", "cursor_id": slot.cursor_id, "x": x, "y": y}
            try:
                return await self.send(
                    "Input.dispatchMouseEvent",
                    {"type": "mouseMoved", "x": x, "y": y},
                    timeout=0.6,
                )
            except asyncio.TimeoutError:
                self._bg_input_fallback_until = time.monotonic() + 2.0
                return {"ok": True, "mode": "hybrid_bg_pointer", "cursor_id": slot.cursor_id, "x": x, "y": y}
        if self.mode == "pointer":
            expr = (
                f"window.__psycursis.move({pid}, {x}, {y}, "
                f"{json.dumps(slot.color)}, {json.dumps(slot.label)})"
            )
            return await self._eval_runtime(expr)
        return {"ok": True, "mode": "touch", "cursor_id": slot.cursor_id, "x": x, "y": y}

    async def click(
        self,
        slot: CursorSlot,
        x: float,
        y: float,
        button: str = "left",
        clicks: int = 1,
    ) -> dict[str, Any]:
        pid = self._pointer_id(slot)
        if self.mode == "hybrid":
            await self._eval_runtime(
                f"window.__psycursis.visualClick({pid}, {x}, {y}, "
                f"{json.dumps(slot.color)}, {json.dumps(slot.label)})"
            )
            try:
                await self.send("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": x, "y": y}, timeout=1.5)
                await self.send(
                    "Input.dispatchMouseEvent",
                    {"type": "mousePressed", "x": x, "y": y, "button": button, "clickCount": clicks},
                    timeout=1.5,
                )
                await self.send(
                    "Input.dispatchMouseEvent",
                    {"type": "mouseReleased", "x": x, "y": y, "button": button, "clickCount": clicks},
                    timeout=1.5,
                )
                return {"ok": True, "mode": "hybrid", "cursor_id": slot.cursor_id, "x": x, "y": y}
            except asyncio.TimeoutError:
                self._bg_input_fallback_until = time.monotonic() + 2.0
                return await self._eval_runtime(
                    f"window.__psycursis.click({pid}, {x}, {y}, "
                    f"{json.dumps(slot.color)}, {json.dumps(slot.label)})"
                )
        if self.mode == "pointer":
            expr = (
                f"window.__psycursis.click({pid}, {x}, {y}, "
                f"{json.dumps(slot.color)}, {json.dumps(slot.label)})"
            )
            return await self._eval_runtime(expr)
        point = {"x": x, "y": y, "id": slot.index}
        await self.send("Input.dispatchTouchEvent", {"type": "touchStart", "touchPoints": [point]})
        await self.send("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})
        return {"ok": True, "mode": "touch", "cursor_id": slot.cursor_id, "x": x, "y": y}

    async def scroll(
        self, slot: CursorSlot, x: float, y: float, dx: float = 0.0, dy: float = 0.0
    ) -> dict[str, Any]:
        pid = self._pointer_id(slot)
        if self.mode == "hybrid":
            await self._eval_runtime(
                f"window.__psycursis.visualMove({pid}, {x}, {y}, "
                f"{json.dumps(slot.color)}, {json.dumps(slot.label)})"
            )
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
                await self.click(slot, tx, ty)
                await self.send("Input.insertText", {"text": str(text)})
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

    async def screenshot(
        self,
        fmt: str = "png",
        quality: int = 80,
        full_page: bool = False,
        out_path: str | None = None,
    ) -> dict[str, Any]:
        params: dict[str, Any] = {"format": fmt, "captureBeyondViewport": bool(full_page)}
        if fmt == "jpeg":
            params["quality"] = int(quality)
        resp = await self.send("Page.captureScreenshot", params)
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
                await self._eval_runtime(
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
        except Exception:
            return {"ok": False}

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
        except Exception:
            return {"ok": False}

    async def wormhole_state(self) -> dict[str, Any]:
        """Inspect live wormhole nexus, portal, and packet-arc telemetry in the overlay runtime."""
        try:
            resp = await self._eval_runtime("window.__psycursis.wormholeState()")
            val = self._extract_eval_value(resp)
            return val if isinstance(val, dict) else {}
        except Exception:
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
            except Exception:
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
