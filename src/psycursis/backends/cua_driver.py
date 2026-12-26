"""Tier 1 universal cross-platform adapter wrapping `cua-driver`."""

from __future__ import annotations

import asyncio
import importlib.util
import json
import logging
import shutil
import sys
from typing import Protocol

from .._version import __version__
from ..models import BackendTier, CursorSlot, DragSpec, TargetWindow
from .base import CursorBackend

logger = logging.getLogger(__name__)


class _SdkDriverProto(Protocol):
    async def list_tools_json(self) -> object: ...
    async def call_tool(self, name: str, args: str) -> object: ...
    async def shutdown(self) -> None: ...


class CuaDriverBackend(CursorBackend):
    """Adapter for cua-driver over embedded Python SDK, stdio MCP, or CLI.

    When ``transport="auto"``, prefers the embedded Python SDK
    (``cua_driver.CuaDriver.create()``) because ``cua-driver 0.79+`` exposes all
    64 flat tools—including ``cursor_id`` and ``parallel_mouse_drag``—via the
    SDK, whereas ``cua-driver mcp`` exposes 4 multiplexed wrapper tools.
    """

    name = BackendTier.CUA_DRIVER.value

    def __init__(
        self,
        transport: str = "auto",
        binary: str = "cua-driver",
        command: list[str] | None = None,
    ) -> None:
        if transport not in {"auto", "stdio", "sdk", "cli"}:
            raise ValueError(f"Unsupported cua-driver transport: {transport}")
        self.requested_transport = transport
        self.active_transport: str | None = None
        self.binary = binary
        self.command = list(command) if command is not None else None
        self._proc: asyncio.subprocess.Process | None = None
        self._reader_task: asyncio.Task[None] | None = None
        self._pending: dict[int, asyncio.Future[dict[str, object]]] = {}
        self._write_lock = asyncio.Lock()
        self._next_id = 1
        self._sdk_driver: _SdkDriverProto | None = None
        self._tools: set[str] = set()

    def _has_sdk(self) -> bool:
        return importlib.util.find_spec("cua_driver") is not None

    def _resolve_binary_cmd(self) -> list[str] | None:
        if self.command:
            return list(self.command)
        found = shutil.which(self.binary)
        if found:
            return [found]
        if self._has_sdk():
            try:
                import cua_driver

                bundled = cua_driver.get_binary_path()
                if bundled:
                    return [str(bundled)]
            except Exception:
                return None
        return None

    def _has_binary(self) -> bool:
        return self._resolve_binary_cmd() is not None

    def is_available(self) -> bool:
        if self.requested_transport == "sdk":
            return self._has_sdk()
        if self.requested_transport in {"stdio", "cli"}:
            return self._has_binary()
        return self._has_sdk() or self._has_binary()

    def list_tools(self) -> set[str]:
        return set(self._tools)

    def _choose_transport(self) -> str:
        if self.requested_transport != "auto":
            return self.requested_transport
        if self._has_sdk():
            return "sdk"
        if self._has_binary():
            return "stdio"
        raise RuntimeError(
            f"cua-driver is not available (`cua_driver` Python package is not installed "
            f"and binary={self.binary!r} was not found on PATH)."
        )

    async def start(self) -> None:
        if self.active_transport is not None:
            return
        transport = self._choose_transport()
        if transport == "sdk":
            await self._start_sdk()
        elif transport == "stdio":
            await self._start_stdio()
        elif transport == "cli":
            if not self._has_binary():
                raise RuntimeError(f"Binary {self.binary!r} not found on PATH.")
            self._tools = {
                "move_cursor",
                "click",
                "drag",
                "scroll",
                "type_text",
                "get_window_state",
                "set_agent_cursor_badge",
            }
        self.active_transport = transport

    async def _start_stdio(self) -> None:
        base_cmd = self._resolve_binary_cmd()
        if not base_cmd:
            raise RuntimeError(f"Binary {self.binary!r} not found on PATH.")
        self._proc = await asyncio.create_subprocess_exec(
            *base_cmd,
            "mcp",
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        self._reader_task = asyncio.create_task(self._read_stdout_loop())
        await self._rpc(
            "initialize",
            {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {"name": "psycursis", "version": __version__},
            },
        )
        await self._notify("notifications/initialized", {})
        tools_resp = await self._rpc("tools/list", {})
        raw_tools = tools_resp.get("tools", [])
        self._tools = {
            str(tool["name"])
            for tool in (raw_tools if isinstance(raw_tools, list) else [])
            if isinstance(tool, dict) and "name" in tool
        }

    async def _start_sdk(self) -> None:
        import cua_driver

        self._sdk_driver = cua_driver.CuaDriver.create()
        raw = await self._sdk_driver.list_tools_json()
        parsed = json.loads(raw) if isinstance(raw, str) else raw
        if isinstance(parsed, dict):
            tool_list = parsed.get("tools", [])
        elif isinstance(parsed, list):
            tool_list = parsed
        else:
            tool_list = []
        self._tools = {
            str(tool["name"])
            for tool in tool_list
            if isinstance(tool, dict) and "name" in tool
        }

    async def _read_stdout_loop(self) -> None:
        assert self._proc is not None and self._proc.stdout is not None
        try:
            while True:
                line = await self._proc.stdout.readline()
                if not line:
                    break
                raw = line.decode("utf-8", errors="replace").strip()
                if not raw:
                    continue
                try:
                    msg = json.loads(raw)
                except json.JSONDecodeError:
                    sys.stderr.write(f"[cua-driver non-json] {raw}\n")
                    continue
                req_id = msg.get("id")
                if req_id is not None and req_id in self._pending:
                    fut = self._pending.pop(req_id)
                    if not fut.done():
                        if "error" in msg:
                            fut.set_exception(RuntimeError(f"cua-driver RPC error: {msg['error']}"))
                        else:
                            fut.set_result(msg.get("result", {}))
        finally:
            for fut in self._pending.values():
                if not fut.done():
                    fut.set_exception(RuntimeError("cua-driver stdio stream closed"))
            self._pending.clear()

    async def _write_json(self, payload: dict[str, object]) -> None:
        assert self._proc is not None and self._proc.stdin is not None
        data = (json.dumps(payload) + "\n").encode("utf-8")
        async with self._write_lock:
            self._proc.stdin.write(data)
            await self._proc.stdin.drain()

    async def _notify(self, method: str, params: dict[str, object]) -> None:
        await self._write_json({"jsonrpc": "2.0", "method": method, "params": params})

    async def _rpc(self, method: str, params: dict[str, object]) -> dict[str, object]:
        req_id = self._next_id
        self._next_id += 1
        loop = asyncio.get_running_loop()
        fut: asyncio.Future[dict[str, object]] = loop.create_future()
        self._pending[req_id] = fut
        await self._write_json({"jsonrpc": "2.0", "id": req_id, "method": method, "params": params})
        return await fut

    @staticmethod
    def _unwrap_mcp_result(tool: str, resp: dict[str, object]) -> dict[str, object]:
        content = resp.get("content")
        text_payload: str | None = None
        if isinstance(content, list) and len(content) == 1:
            item = content[0]
            if isinstance(item, dict) and item.get("type") == "text":
                text_payload = str(item.get("text", ""))
        if resp.get("isError"):
            detail = text_payload if text_payload is not None else json.dumps(resp)
            raise RuntimeError(f"cua-driver tool {tool!r} failed: {detail}")
        if text_payload is not None:
            try:
                parsed = json.loads(text_payload)
                return parsed if isinstance(parsed, dict) else {"result": parsed}
            except json.JSONDecodeError:
                return resp
        return resp

    @staticmethod
    def _unwrap_sdk_result(tool: str, res: object) -> dict[str, object]:
        text = getattr(res, "text", None)
        if getattr(res, "is_error", False):
            raise RuntimeError(f"cua-driver SDK tool {tool!r} failed: {text or res}")
        if isinstance(text, str):
            try:
                parsed = json.loads(text)
                return parsed if isinstance(parsed, dict) else {"result": parsed}
            except json.JSONDecodeError:
                return {"text": text}
        return res if isinstance(res, dict) else {"result": res}

    async def _call_tool(self, tool: str, args: dict[str, object]) -> dict[str, object]:
        if self.active_transport is None:
            await self.start()
        if self.active_transport == "sdk":
            if self._sdk_driver is None:
                raise RuntimeError("cua-driver SDK handle is not initialized")
            res = await self._sdk_driver.call_tool(tool, json.dumps(args))
            return self._unwrap_sdk_result(tool, res)
        if self.active_transport == "stdio":
            resp = await self._rpc("tools/call", {"name": tool, "arguments": args})
            return self._unwrap_mcp_result(tool, resp)
        if self.active_transport == "cli":
            base_cmd = self._resolve_binary_cmd()
            if not base_cmd:
                raise RuntimeError(f"Binary {self.binary!r} not found on PATH.")
            cmd = [*base_cmd, "call", tool, "--json", json.dumps(args)]
            proc = await asyncio.create_subprocess_exec(
                *cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            stdout, stderr = await proc.communicate()
            if proc.returncode != 0:
                raise RuntimeError(
                    f"cua-driver call {tool} failed ({proc.returncode}): "
                    f"{stderr.decode('utf-8', errors='replace')}"
                )
            text = stdout.decode("utf-8", errors="replace").strip()
            return json.loads(text) if text else {}
        raise RuntimeError(f"Unexpected transport state: {self.active_transport}")

    async def close(self) -> None:
        if self._reader_task is not None:
            self._reader_task.cancel()
            try:
                await self._reader_task
            except asyncio.CancelledError as exc:
                logger.debug("cua-driver reader task cancelled during close: %s", exc)
            self._reader_task = None
        if self._proc is not None:
            if self._proc.returncode is None:
                self._proc.terminate()
                try:
                    await asyncio.wait_for(self._proc.wait(), timeout=3.0)
                except asyncio.TimeoutError:
                    self._proc.kill()
                    await self._proc.wait()
            self._proc = None
        if self._sdk_driver is not None:
            try:
                await self._sdk_driver.shutdown()
            except (OSError, TimeoutError, RuntimeError, ValueError, TypeError, AttributeError) as exc:
                logger.debug("cua-driver SDK shutdown failed: %s", exc)
            self._sdk_driver = None
        self.active_transport = None

    async def ensure_session(self, slot: CursorSlot) -> dict[str, object]:
        info: dict[str, object] = {
            "cursor_id": slot.cursor_id,
            "session": slot.session_name,
            "ready": True,
        }
        if "set_agent_cursor_badge" in self._tools:
            try:
                await self._call_tool(
                    "set_agent_cursor_badge",
                    {"session": slot.session_name, "show_session_label": True},
                )
            except Exception as exc:  # pragma: no cover - depends on live daemon
                info["badge_warning"] = str(exc)
        if "set_agent_cursor_motion" in self._tools:
            try:
                await self._call_tool(
                    "set_agent_cursor_motion",
                    {
                        "session": slot.session_name,
                        "style": "comet_swoop",
                        "effects": {
                            "trail": "on",
                            "glow": "on",
                            "ripple": "on",
                            "squish": "on",
                            "magnet": "on",
                        },
                    },
                )
                info["motion_style"] = "comet_swoop"
            except Exception as exc:  # pragma: no cover - depends on live daemon
                info["motion_warning"] = str(exc)
        return info

    @staticmethod
    def _window_ids(target: TargetWindow) -> dict[str, object]:
        extra: dict[str, object] = {}
        if target.pid is not None:
            extra["pid"] = target.pid
        if target.window_id is not None:
            extra["window_id"] = target.window_id
        return extra

    async def move_cursor(
        self,
        slot: CursorSlot,
        target: TargetWindow,
        x: float,
        y: float,
        delivery_mode: str = "background",
    ) -> dict[str, object]:
        del delivery_mode  # move_cursor schema does not accept delivery_mode
        args: dict[str, object] = {
            "session": slot.session_name,
            "cursor_id": slot.cursor_id,
            "target": target.to_cua_target(),
            "x": x,
            "y": y,
        }
        return await self._call_tool("move_cursor", args)

    async def click(
        self,
        slot: CursorSlot,
        target: TargetWindow,
        x: float | None = None,
        y: float | None = None,
        button: str = "left",
        clicks: int = 1,
        element_token: str | None = None,
        delivery_mode: str = "background",
    ) -> dict[str, object]:
        args: dict[str, object] = {
            "session": slot.session_name,
            "cursor_id": slot.cursor_id,
            "target": target.to_cua_target(),
            "delivery_mode": delivery_mode,
            "button": button,
            "count": max(1, min(3, int(clicks))),
        }
        args.update(self._window_ids(target))
        if element_token is not None:
            args["element_token"] = element_token
        else:
            args["x"] = x
            args["y"] = y
        return await self._call_tool("click", args)

    async def mouse_down(
        self,
        slot: CursorSlot,
        target: TargetWindow,
        x: float,
        y: float,
        button: str = "left",
        delivery_mode: str = "background",
    ) -> dict[str, object]:
        del delivery_mode  # mouse_button_down schema does not accept delivery_mode
        args: dict[str, object] = {
            "session": slot.session_name,
            "cursor_id": slot.cursor_id,
            "x": x,
            "y": y,
            "button": button,
        }
        args.update(self._window_ids(target))
        return await self._call_tool("mouse_button_down", args)

    async def mouse_up(
        self,
        slot: CursorSlot,
        target: TargetWindow,
        x: float,
        y: float,
        button: str = "left",
        delivery_mode: str = "background",
    ) -> dict[str, object]:
        del delivery_mode  # mouse_button_up schema does not accept delivery_mode
        args: dict[str, object] = {
            "session": slot.session_name,
            "cursor_id": slot.cursor_id,
            "x": x,
            "y": y,
        }
        del button  # mouse_button_up schema has no button property
        args.update(self._window_ids(target))
        return await self._call_tool("mouse_button_up", args)

    async def drag(
        self,
        slot: CursorSlot,
        target: TargetWindow,
        from_x: float,
        from_y: float,
        to_x: float,
        to_y: float,
        steps: int = 12,
        duration_ms: int = 250,
        button: str = "left",
        delivery_mode: str = "background",
    ) -> dict[str, object]:
        args: dict[str, object] = {
            "session": slot.session_name,
            "cursor_id": slot.cursor_id,
            "target": target.to_cua_target(),
            "delivery_mode": delivery_mode,
            "from_x": from_x,
            "from_y": from_y,
            "to_x": to_x,
            "to_y": to_y,
            "steps": steps,
            "duration_ms": duration_ms,
            "button": button,
        }
        args.update(self._window_ids(target))
        return await self._call_tool("drag", args)

    async def scroll(
        self,
        slot: CursorSlot,
        target: TargetWindow,
        x: float,
        y: float,
        dx: float = 0.0,
        dy: float = 0.0,
        delivery_mode: str = "background",
    ) -> dict[str, object]:
        if dy > 0:
            direction = "down"
        elif dy < 0:
            direction = "up"
        elif dx > 0:
            direction = "right"
        elif dx < 0:
            direction = "left"
        else:
            direction = "down"
        magnitude = max(abs(dx), abs(dy))
        amount = max(1, min(50, int(round(magnitude / 40.0)) if magnitude > 0 else 3))

        args: dict[str, object] = {
            "session": slot.session_name,
            "cursor_id": slot.cursor_id,
            "target": target.to_cua_target(),
            "delivery_mode": delivery_mode,
            "x": x,
            "y": y,
            "direction": direction,
            "amount": amount,
            "by": "line",
        }
        args.update(self._window_ids(target))
        return await self._call_tool("scroll", args)

    async def type_text(
        self,
        slot: CursorSlot,
        target: TargetWindow,
        text: str,
        element_token: str | None = None,
        delivery_mode: str = "background",
    ) -> dict[str, object]:
        args: dict[str, object] = {
            "session": slot.session_name,
            "target": target.to_cua_target(),
            "delivery_mode": delivery_mode,
            "text": text,
        }
        args.update(self._window_ids(target))
        if element_token is not None:
            args["element_token"] = element_token
        return await self._call_tool("type_text", args)

    async def set_value(
        self,
        slot: CursorSlot,
        target: TargetWindow,
        element_token: str,
        value: str,
        delivery_mode: str = "background",
    ) -> dict[str, object]:
        if "set_value" not in self._tools:
            return await self.type_text(
                slot, target, value, element_token=element_token, delivery_mode=delivery_mode
            )
        args: dict[str, object] = {
            "session": slot.session_name,
            "delivery_mode": delivery_mode,
            "element_token": element_token,
            "value": value,
        }
        args.update(self._window_ids(target))
        return await self._call_tool("set_value", args)

    async def get_window_state(
        self,
        slot: CursorSlot,
        target: TargetWindow,
        include_screenshot: bool = False,
        tree_format: str = "elements",
        since: str | None = None,
    ) -> dict[str, object]:
        args: dict[str, object] = {
            "session": slot.session_name,
            "include_screenshot": include_screenshot,
            "tree_format": tree_format,
        }
        if since is not None:
            args["since"] = since
        args.update(self._window_ids(target))
        return await self._call_tool("get_window_state", args)

    async def parallel_drag(
        self,
        slots_and_drags: list[tuple[CursorSlot, DragSpec]],
        target: TargetWindow,
    ) -> dict[str, object]:
        if "parallel_mouse_drag" not in self._tools:
            raise NotImplementedError("cua-driver did not advertise parallel_mouse_drag")
        if len(slots_and_drags) < 2:
            raise NotImplementedError("parallel_mouse_drag requires at least 2 drags")
        if target.window_id is None:
            raise NotImplementedError("parallel_mouse_drag requires target.window_id")
        drags_payload = [
            {
                "session": slot.session_name,
                "window_id": target.window_id,
                "from_x": drag.from_x,
                "from_y": drag.from_y,
                "to_x": drag.to_x,
                "to_y": drag.to_y,
                "steps": drag.steps,
                "duration_ms": drag.duration_ms,
                "button": drag.button,
            }
            for slot, drag in slots_and_drags
        ]
        result = await self._call_tool(
            "parallel_mouse_drag",
            {
                "session": slots_and_drags[0][0].session_name,
                "drags": drags_payload,
            },
        )
        return {"tier": BackendTier.LINUX_MPX.value, "result": result}
