"""Mocked unit tests for OS hardware backends (F-024) and narrowed exception logging (F-023)."""

from __future__ import annotations

import asyncio
import ctypes
import importlib.util
import json
import logging
import sys
import types
from pathlib import Path
from typing import Any

import pytest

from psycursis import ag_ui, auth_profiles, cdp_diagnostics, hitl_watch, pawl_bridge
from psycursis.backends import cdp_windows, mpx_x11, multitouch
from psycursis.backends.cdp_faults import CdpFaultsStateMixin
from psycursis.backends.cdp_ws import AsyncWebSocketClient
from psycursis.backends.cua_driver import CuaDriverBackend
from psycursis.models import CursorSlot, DragSpec, TargetWindow


def _slot(index: int = 0) -> CursorSlot:
    return CursorSlot(
        cursor_id=f"c{index + 1}",
        index=index,
        session_name=f"psycursis-c{index + 1}",
        color="#E53935",
        label=f"AI-{index + 1:02d}",
    )


def _drag(fx: float = 10.0, fy: float = 20.0, tx: float = 50.0, ty: float = 60.0) -> DragSpec:
    return DragSpec(cursor_id="c1", from_x=fx, from_y=fy, to_x=tx, to_y=ty, steps=2, duration_ms=0)


# ---------------------------------------------------------------------------
# LinuxMpxBackend (src/psycursis/backends/mpx_x11.py)
# ---------------------------------------------------------------------------


def test_mpx_availability_matrix(monkeypatch: pytest.MonkeyPatch) -> None:
    mpx = mpx_x11.LinuxMpxBackend()
    monkeypatch.setattr(mpx_x11.sys, "platform", "linux")
    monkeypatch.setenv("DISPLAY", ":0")
    monkeypatch.setattr(mpx_x11.shutil, "which", lambda _cmd: "/usr/bin/xinput")
    assert mpx.is_available() is True

    monkeypatch.delenv("DISPLAY", raising=False)
    assert mpx.is_available() is False

    monkeypatch.setenv("DISPLAY", ":0")
    monkeypatch.setattr(mpx_x11.shutil, "which", lambda _cmd: None)
    assert mpx.is_available() is False

    monkeypatch.setattr(mpx_x11.shutil, "which", lambda _cmd: "/usr/bin/xinput")
    monkeypatch.setattr(mpx_x11.sys, "platform", "darwin")
    assert mpx.is_available() is False


def test_mpx_error_and_partial_cleanup_paths() -> None:
    async def fail_create(cmd: list[str]) -> tuple[int, str, str]:
        return (1, "", "XI2 unsupported")

    async def fail_list(cmd: list[str]) -> tuple[int, str, str]:
        return (1, "", "cannot open display")

    async def mixed_runner(cmd: list[str]) -> tuple[int, str, str]:
        if cmd[:2] == ["xinput", "list"]:
            return (
                0,
                "Virtual core keyboard id=3 [master keyboard (2)]\n"
                "psycursis-mpx-0 pointer no-id-here\n"
                "psycursis-mpx-0 pointer id=21 [master pointer (22)]\n",
                "",
            )
        if cmd[:2] == ["xinput", "remove-master"] and "keep" in cmd[2]:
            return (1, "", "busy")
        return (0, "", "")

    async def run() -> None:
        mpx_fail = mpx_x11.LinuxMpxBackend(runner=fail_create)
        with pytest.raises(RuntimeError, match="XI2 unsupported"):
            await mpx_fail.allocate_masters(1)

        mpx_list_fail = mpx_x11.LinuxMpxBackend(runner=fail_list)
        with pytest.raises(RuntimeError, match="cannot open display"):
            await mpx_list_fail.list_masters()

        mpx = mpx_x11.LinuxMpxBackend(runner=mixed_runner)
        await mpx.allocate_masters(2)
        masters = await mpx.list_masters()
        assert masters == [{"name": "psycursis-mpx-0 pointer", "id": 21}]

        mpx._created_masters.append("keep-me")
        removed = await mpx.cleanup_masters(["psycursis-mpx-0 pointer", "keep-me"])
        assert removed == ["psycursis-mpx-0 pointer"]
        assert "keep-me" in mpx._created_masters

    asyncio.run(run())


def test_mpx_atexit_cleanup_and_default_runner(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[list[str]] = []

    def fake_run(cmd: list[str], **_kwargs: Any) -> None:
        calls.append(cmd)
        if "boom" in cmd[2]:
            raise OSError("xinput vanished")

    mpx = mpx_x11.LinuxMpxBackend()
    monkeypatch.setattr(mpx_x11.subprocess, "run", fake_run)
    monkeypatch.setattr(mpx_x11.shutil, "which", lambda _cmd: None)
    mpx._created_masters = ["m1"]
    mpx._atexit_cleanup()
    assert calls == []

    monkeypatch.setattr(mpx_x11.shutil, "which", lambda _cmd: "/usr/bin/xinput")
    mpx._created_masters = ["m1", "boom pointer"]
    mpx._atexit_cleanup()
    assert calls == [
        ["xinput", "remove-master", "m1 pointer"],
        ["xinput", "remove-master", "boom pointer"],
    ]
    assert mpx._created_masters == []

    class FakeProc:
        returncode = 0

        async def communicate(self) -> tuple[bytes, bytes]:
            return b"ok", b""

    async def fake_exec(*_args: Any, **_kwargs: Any) -> FakeProc:
        return FakeProc()

    monkeypatch.setattr(mpx_x11.asyncio, "create_subprocess_exec", fake_exec)
    rc, out, err = asyncio.run(mpx_x11._default_runner(["xinput", "list"]))
    assert (rc, out, err) == (0, "ok", "")


# ---------------------------------------------------------------------------
# Multitouch backends (src/psycursis/backends/multitouch.py)
# ---------------------------------------------------------------------------


def test_multitouch_frame_builders_update_active_count_and_errors() -> None:
    arr = multitouch.build_windows_touch_frame([(3, 12.4, 19.6, "update")], frame_id=9, contact_radius=4)
    touch = arr[0].u.touchInfo
    assert touch.pointerInfo.pointerFlags & multitouch.POINTER_FLAG_UPDATE
    assert touch.pressure == 32000
    assert touch.rcContact.left == 8
    assert touch.rcContact.right == 16

    with pytest.raises(ValueError, match="Unknown touch phase"):
        multitouch.build_windows_touch_frame([(0, 0.0, 0.0, "hover")])

    upd_events = multitouch.build_mt_frame_events([(1, 10.2, 20.8, "update")], active_count=0)
    assert (multitouch.EV_ABS, multitouch.ABS_MT_POSITION_X, 10) in upd_events
    assert (multitouch.EV_ABS, multitouch.ABS_MT_POSITION_Y, 21) in upd_events
    assert upd_events[-2] == (multitouch.EV_KEY, multitouch.BTN_TOUCH, 0)

    down_override = multitouch.build_mt_frame_events([(1, 5.0, 6.0, "up")], active_count=2)
    assert down_override[-2] == (multitouch.EV_KEY, multitouch.BTN_TOUCH, 1)

    with pytest.raises(ValueError, match="Unknown touch phase"):
        multitouch.build_mt_frame_events([(0, 0.0, 0.0, "pinch")])


def test_windows_synthetic_touch_backend_mocked(monkeypatch: pytest.MonkeyPatch) -> None:
    backend = multitouch.WindowsSyntheticTouchBackend(max_contacts=4)
    monkeypatch.setattr(multitouch.sys, "platform", "linux")
    assert backend.is_available() is False
    with pytest.raises(RuntimeError, match="requires Windows"):
        backend._ensure_device()

    state = {"created": 0, "injected": 0, "destroyed": 0, "device": 1234, "inject_ok": 1}

    class FakeUser32:
        def __init__(self) -> None:
            def _create(_ptype: int, _max_c: int, _fb: int) -> int:
                state["created"] += 1
                return state["device"]

            def _inject(_dev: int, _arr: Any, _count: int) -> int:
                state["injected"] += 1
                return state["inject_ok"]

            def _destroy(_dev: int) -> None:
                state["destroyed"] += 1

            self.CreateSyntheticPointerDevice: Any = _create
            self.InjectSyntheticPointerInput: Any = _inject
            self.DestroySyntheticPointerDevice: Any = _destroy

    monkeypatch.setattr(multitouch.sys, "platform", "win32")
    monkeypatch.setattr(ctypes, "WinDLL", lambda *_a, **_kw: FakeUser32(), raising=False)
    monkeypatch.setattr(ctypes, "get_last_error", lambda: 5, raising=False)
    assert backend.is_available() is True

    res = asyncio.run(backend.parallel_drag([(_slot(0), _drag()), (_slot(1), _drag(1, 2, 3, 4))], TargetWindow()))
    assert res == {"tier": "windows_touch", "execution_mode": "os_multitouch", "contacts": 2, "steps": 2}
    assert state["created"] == 1
    assert state["injected"] == 3  # down, update, up

    state["inject_ok"] = 0
    with pytest.raises(OSError, match="InjectSyntheticPointerInput failed"):
        asyncio.run(backend.parallel_drag([(_slot(0), _drag())], TargetWindow()))

    backend.close()
    assert state["destroyed"] == 1
    assert backend._device is None

    state["device"] = 0
    with pytest.raises(OSError, match="CreateSyntheticPointerDevice failed"):
        backend._ensure_device()


def test_linux_uinput_touch_backend_mocked(monkeypatch: pytest.MonkeyPatch) -> None:
    ioctls: list[int] = []
    writes: list[bytes] = []
    closed: list[int] = []

    fake_fcntl = types.ModuleType("fcntl")

    def fake_ioctl(fd: int, req: int, _arg: Any = 0) -> int:
        ioctls.append(req)
        if req == multitouch.UI_DEV_DESTROY and fd == 99:
            raise OSError("already gone")
        return 0

    fake_fcntl.ioctl = fake_ioctl  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "fcntl", fake_fcntl)
    monkeypatch.setattr(multitouch.sys, "platform", "linux")
    monkeypatch.setattr(multitouch.os, "access", lambda _p, _m: True)
    real_close = multitouch.os.close

    def fake_close(fd: int) -> None:
        if fd in (77, 99):
            closed.append(fd)
        else:
            real_close(fd)

    monkeypatch.setattr(multitouch.os, "open", lambda _p, _f: 77)
    monkeypatch.setattr(multitouch.os, "O_NONBLOCK", 0, raising=False)
    monkeypatch.setattr(multitouch.os, "write", lambda _fd, data: writes.append(data) or len(data))
    monkeypatch.setattr(multitouch.os, "close", fake_close)

    backend = multitouch.LinuxUinputTouchBackend(max_slots=4)
    assert backend.is_available() is True

    res = asyncio.run(backend.parallel_drag([(_slot(0), _drag())], TargetWindow()))
    assert res == {"tier": "linux_uinput_touch", "execution_mode": "os_multitouch", "contacts": 1, "steps": 2}
    assert len(writes) == 3  # down, update, up
    assert multitouch.UI_DEV_CREATE in ioctls
    assert backend._open_device() == 77  # cached fd

    backend.close()
    assert multitouch.UI_DEV_DESTROY in ioctls
    assert closed == [77]
    assert backend._fd is None

    # close handles OSError cleanly
    backend._fd = 99
    backend.close()
    assert 99 in closed
    assert backend._fd is None


def test_create_os_multitouch_backend_dispatch(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(multitouch.sys, "platform", "win32")
    assert isinstance(multitouch.create_os_multitouch_backend(6), multitouch.WindowsSyntheticTouchBackend)

    monkeypatch.setattr(multitouch.sys, "platform", "linux")
    assert isinstance(multitouch.create_os_multitouch_backend(6), multitouch.LinuxUinputTouchBackend)

    monkeypatch.setattr(multitouch.sys, "platform", "darwin")
    assert multitouch.create_os_multitouch_backend(6) is None


# ---------------------------------------------------------------------------
# CuaDriverBackend (src/psycursis/backends/cua_driver.py)
# ---------------------------------------------------------------------------


def test_cua_driver_transport_selection_and_resolution(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(ValueError, match="Unsupported cua-driver transport"):
        CuaDriverBackend(transport="grpc")

    monkeypatch.setattr(importlib.util, "find_spec", lambda _name: None)
    monkeypatch.setattr(shutil_mod := __import__("shutil"), "which", lambda _name: None)

    b = CuaDriverBackend(transport="auto")
    assert b.is_available() is False
    with pytest.raises(RuntimeError, match="not available"):
        b._choose_transport()

    monkeypatch.setattr(shutil_mod, "which", lambda _name: "/usr/local/bin/cua-driver")
    assert b.is_available() is True
    assert b._choose_transport() == "stdio"

    b_sdk_only = CuaDriverBackend(transport="sdk")
    assert b_sdk_only.is_available() is False
    b_cli = CuaDriverBackend(transport="cli")
    assert b_cli.is_available() is True

    # Bundled binary lookup from SDK (success and failure)
    monkeypatch.setattr(shutil_mod, "which", lambda _name: None)
    monkeypatch.setattr(importlib.util, "find_spec", lambda _name: object())
    fake_sdk_mod = types.ModuleType("cua_driver")
    fake_sdk_mod.get_binary_path = lambda: "/opt/cua/cua-driver"  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "cua_driver", fake_sdk_mod)
    assert b._resolve_binary_cmd() == ["/opt/cua/cua-driver"]
    assert b._choose_transport() == "sdk"

    def boom() -> str:
        raise RuntimeError("missing bundled binary")

    fake_sdk_mod.get_binary_path = boom  # type: ignore[attr-defined]
    assert b._resolve_binary_cmd() is None


def test_cua_driver_sdk_transport_methods_and_guardrails(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[str, dict[str, Any]]] = []
    shutdown_called = {"flag": False}

    class FakeRes:
        def __init__(self, text: str, is_error: bool = False) -> None:
            self.text = text
            self.is_error = is_error

    class FakeDriver:
        async def list_tools_json(self) -> str:
            return json.dumps(
                {
                    "tools": [
                        {"name": "set_agent_cursor_badge"},
                        {"name": "set_agent_cursor_motion"},
                        {"name": "click"},
                        {"name": "mouse_button_down"},
                        {"name": "mouse_button_up"},
                        {"name": "drag"},
                        {"name": "scroll"},
                        {"name": "type_text"},
                        {"name": "get_window_state"},
                    ]
                }
            )

        async def call_tool(self, tool: str, args_json: str) -> FakeRes:
            args = json.loads(args_json)
            calls.append((tool, args))
            if tool == "set_agent_cursor_motion":
                return FakeRes("motion denied", is_error=True)
            if tool == "get_window_state":
                return FakeRes("plain-text-state")
            return FakeRes(json.dumps({"ok": True, "tool": tool}))

        async def shutdown(self) -> None:
            shutdown_called["flag"] = True
            raise RuntimeError("already stopped")

    fake_sdk_mod = types.ModuleType("cua_driver")

    class FakeCuaDriverCls:
        @staticmethod
        def create() -> FakeDriver:
            return FakeDriver()

    fake_sdk_mod.CuaDriver = FakeCuaDriverCls  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "cua_driver", fake_sdk_mod)

    async def run() -> None:
        backend = CuaDriverBackend(transport="sdk")
        await backend.start()
        assert backend.active_transport == "sdk"
        assert "click" in backend.list_tools()

        slot = _slot(0)
        target = TargetWindow(pid=101, window_id=7)

        sess = await backend.ensure_session(slot)
        assert "motion_warning" in sess

        await backend.mouse_down(slot, target, 10, 20, button="right")
        await backend.mouse_up(slot, target, 10, 20, button="right")
        await backend.drag(slot, target, 1, 2, 3, 4, steps=5, duration_ms=100)
        await backend.scroll(slot, target, 10, 20, dx=0, dy=-80)
        await backend.scroll(slot, target, 10, 20, dx=120, dy=0)
        await backend.scroll(slot, target, 10, 20, dx=-40, dy=0)
        await backend.scroll(slot, target, 10, 20, dx=0, dy=0)
        await backend.set_value(slot, target, "tok-1", "hello")
        ws_res = await backend.get_window_state(slot, target, since="rev-1")
        assert ws_res == {"text": "plain-text-state"}

        # Native set_value branch
        backend._tools.add("set_value")
        await backend.set_value(slot, target, "tok-2", "world")

        # parallel_drag guardrails
        with pytest.raises(NotImplementedError, match="parallel_mouse_drag"):
            await backend.parallel_drag([(slot, _drag()), (_slot(1), _drag())], target)
        backend._tools.add("parallel_mouse_drag")
        with pytest.raises(NotImplementedError, match="at least 2 drags"):
            await backend.parallel_drag([(slot, _drag())], target)
        with pytest.raises(NotImplementedError, match="window_id"):
            await backend.parallel_drag([(slot, _drag()), (_slot(1), _drag())], TargetWindow(pid=101))

        await backend.close()
        assert shutdown_called["flag"] is True
        assert backend.active_transport is None

    asyncio.run(run())

    scroll_dirs = [args["direction"] for tool, args in calls if tool == "scroll"]
    assert scroll_dirs == ["up", "right", "left", "down"]
    # set_value fell back to type_text once, then used set_value once
    assert [t for t, _ in calls if t in {"type_text", "set_value"}] == ["type_text", "set_value"]
    assert CuaDriverBackend._unwrap_mcp_result(
        "t", {"content": [{"type": "text", "text": "not-json"}]}
    )["content"][0]["text"] == "not-json"
    assert CuaDriverBackend._unwrap_mcp_result(
        "t", {"content": [{"type": "text", "text": "[1, 2]"}]}
    ) == {"result": [1, 2]}


# ---------------------------------------------------------------------------
# cdp_windows helpers (src/psycursis/backends/cdp_windows.py)
# ---------------------------------------------------------------------------


def test_cdp_windows_targets_tabs_and_resolve(monkeypatch: pytest.MonkeyPatch) -> None:
    async def run() -> None:
        direct = await cdp_windows.list_cdp_targets("ws://127.0.0.1:9222/devtools/page/1")
        assert direct[0]["target_id"] == "ws-direct"
        assert await cdp_windows.resolve_cdp_ws_url("wss://127.0.0.1:9222/p") == "wss://127.0.0.1:9222/p"

        monkeypatch.setattr(
            cdp_windows,
            "_http_get_json",
            lambda _u, _t: [
                {"id": "bg", "type": "service_worker", "webSocketDebuggerUrl": "ws://x/bg"},
                {"id": "skip-no-ws", "type": "page"},
                {"id": "pg", "type": "page", "title": "Home", "url": "http://a", "webSocketDebuggerUrl": "ws://x/pg"},
            ],
        )
        targets = await cdp_windows.list_cdp_targets("http://127.0.0.1:9222")
        assert [t["target_id"] for t in targets] == ["bg", "pg"]
        assert await cdp_windows.resolve_cdp_ws_url("http://127.0.0.1:9222") == "ws://x/pg"

        monkeypatch.setattr(cdp_windows, "_http_get_json", lambda _u, _t: [{"id": "bg", "type": "worker", "webSocketDebuggerUrl": "ws://x/w"}])
        assert await cdp_windows.resolve_cdp_ws_url("http://127.0.0.1:9222") == "ws://x/w"

        monkeypatch.setattr(cdp_windows, "_http_get_json", lambda _u, _t: [])
        with pytest.raises(RuntimeError, match="No debuggable CDP target"):
            await cdp_windows.resolve_cdp_ws_url("http://127.0.0.1:9222")

        # create_cdp_tab PUT failure falls back to GET
        methods: list[str] = []

        def fake_http(url: str, method: str = "GET", timeout: float = 5.0) -> bytes:
            methods.append(method)
            if method == "PUT":
                raise OSError("405 method not allowed")
            if "/json/close/" in url:
                return b"Target is closing"
            return json.dumps({"id": "t9", "type": "page", "webSocketDebuggerUrl": "ws://x/t9"}).encode()

        monkeypatch.setattr(cdp_windows, "_http_request", fake_http)
        tab = await cdp_windows.create_cdp_tab("http://127.0.0.1:9222", "https://example.com")
        assert tab["target_id"] == "t9"
        assert methods == ["PUT", "GET"]

        closed = await cdp_windows.close_cdp_tab("http://127.0.0.1:9222", "t9")
        assert closed == {"closed": True, "target_id": "t9", "response": "Target is closing"}

    asyncio.run(run())


def test_cdp_windows_isolated_window_inventory_and_poll(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[str, dict[str, Any]]] = []

    async def fake_send(_url: str, method: str, params: dict[str, Any] | None = None, timeout: float = 5.0) -> dict[str, Any]:
        p = dict(params or {})
        calls.append((method, p))
        if method == "Target.createBrowserContext":
            return {"browserContextId": "ctx-1"}
        if method == "Target.createTarget":
            if "width" in p:
                raise RuntimeError("width not supported")
            return {"targetId": "tid-1"}
        if method == "Browser.getWindowForTarget":
            return {"windowId": 42, "bounds": {"left": 0, "top": 0, "width": 800, "height": 600}}
        if method == "Browser.setWindowBounds":
            raise RuntimeError("headless denies bounds")
        return {}

    monkeypatch.setattr(cdp_windows, "send_browser_cdp", fake_send)
    monkeypatch.setattr(cdp_windows, "list_cdp_targets", lambda *_a, **_kw: _coro([]))
    monkeypatch.setattr(
        cdp_windows,
        "_http_get_json",
        lambda _u, _t: {"webSocketDebuggerUrl": "ws://127.0.0.1:9222/devtools/browser/abc"},
    )

    async def _coro(val: Any) -> Any:
        return val

    async def run() -> None:
        win = await cdp_windows.create_cdp_window(
            "http://127.0.0.1:9222",
            url="https://example.com",
            bounds={"left": 10, "top": 20, "width": 1280, "height": 720, "window_state": "normal"},
            isolated=True,
        )
        assert win["window_id"] == 42
        assert win["browser_context_id"] == "ctx-1"
        assert win["created_context"] is True
        assert win["ws_url"] == "ws://127.0.0.1:9222/devtools/page/tid-1"
        # Retained reported bounds after setWindowBounds failed
        assert win["bounds"] == {"left": 0, "top": 0, "width": 800, "height": 600}

        iso = await cdp_windows.create_isolated_cdp_tab(
            "http://127.0.0.1:9222", browser_context_id="ctx-existing"
        )
        assert iso["browser_context_id"] == "ctx-existing"
        assert iso["created_context"] is False

        # list_cdp_windows groups targets and records failing endpoints
        async def fake_list(url: str, timeout: float = 5.0) -> list[dict[str, Any]]:
            if "9223" in url:
                raise OSError("refused")
            return [
                {"target_id": "t1", "type": "page", "ws_url": "ws://x/t1"},
                {"target_id": "t2", "type": "page", "ws_url": "ws://x/t2"},
            ]

        monkeypatch.setattr(cdp_windows, "list_cdp_targets", fake_list)
        inv = await cdp_windows.list_cdp_windows(["http://127.0.0.1:9222", "http://127.0.0.1:9223"])
        assert len(inv) == 2
        assert len(inv[0]["targets"]) == 2
        assert inv[1]["error"] == "refused"

    asyncio.run(run())


def test_cdp_windows_send_browser_cdp_mocked_ws(monkeypatch: pytest.MonkeyPatch) -> None:
    async def run() -> None:
        with pytest.raises(RuntimeError, match="/devtools/browser/"):
            await cdp_windows.send_browser_cdp("ws://127.0.0.1:9222/devtools/page/1", "Browser.getVersion")

        monkeypatch.setattr(cdp_windows, "_http_get_json", lambda _u, _t: {})
        with pytest.raises(RuntimeError, match="No browser webSocketDebuggerUrl"):
            await cdp_windows.send_browser_cdp("http://127.0.0.1:9222", "Browser.getVersion")

        responses = [
            json.dumps({"id": 99, "result": {}}),  # unrelated id skipped
            json.dumps({"id": 1, "result": {"product": "Chrome/130"}}),
        ]

        class FakeWs:
            def __init__(self, _url: str) -> None:
                self.closed = False

            async def connect(self) -> None:
                return None

            async def send_text(self, _text: str) -> None:
                return None

            async def recv_text(self) -> str:
                return responses.pop(0)

            async def close(self) -> None:
                self.closed = True

        monkeypatch.setattr(cdp_windows, "AsyncWebSocketClient", FakeWs)
        res = await cdp_windows.send_browser_cdp(
            "ws://127.0.0.1:9222/devtools/browser/1", "Browser.getVersion"
        )
        assert res == {"product": "Chrome/130"}

        responses[:] = [json.dumps({"id": 1, "error": {"message": "denied"}})]
        with pytest.raises(RuntimeError, match="CDP browser error"):
            await cdp_windows.send_browser_cdp(
                "ws://127.0.0.1:9222/devtools/browser/1", "Browser.getVersion"
            )

    asyncio.run(run())


# ---------------------------------------------------------------------------
# F-023 narrowed exception logging regression tests
# ---------------------------------------------------------------------------


def test_f023_narrowed_exceptions_log_debug(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)

    # auth_profiles skips corrupt JSON without crashing and logs debug
    bad_file = tmp_path / "broken.enc.json"
    bad_file.write_text("{not-json", encoding="utf-8")
    store = auth_profiles.AuthProfileStore(base_dir=tmp_path)
    assert store.list_profiles() == []
    assert any("Skipping unreadable auth profile" in r.message for r in caplog.records)

    # cdp_diagnostics skips bad metric value and logs debug
    metrics = cdp_diagnostics._metrics_dict({"metrics": [{"name": "BadMetric", "value": "nope"}]})
    assert metrics == {}
    assert any("Skipping invalid CDP metric" in r.message for r in caplog.records)

    # hitl_watch._publish_event handles RuntimeError cleanly
    class BadBus:
        def publish(self, _t: str, _p: dict[str, Any]) -> None:
            raise RuntimeError("bus down")

    hitl_watch._publish_event(types.SimpleNamespace(event_bus=BadBus()), "evt", {"a": 1})
    assert any("HITL event publish failed" in r.message for r in caplog.records)

    # ag_ui, pawl_bridge, cdp_faults, cdp_ws handle expected errors cleanly
    class BadCdp(CdpFaultsStateMixin):
        async def send(self, method: str, params: dict[str, Any] | None = None, **_kw: Any) -> dict[str, Any]:
            raise RuntimeError(f"boom:{method}")

        async def _eval_runtime(self, _expr: str) -> dict[str, Any]:
            return {"result": {"value": {}}}

        @staticmethod
        def _extract_eval_value(resp: dict[str, Any]) -> Any:
            return resp["result"]["value"]

        def _enqueue_visual(self, _expr: str) -> None:
            raise RuntimeError("queue dead")

    async def run() -> None:
        bad_cdp = BadCdp()
        state = await bad_cdp.capture_state()
        assert state == {"cookies": []}
        await bad_cdp.restore_state({"cookies": [{"name": "a", "value": "1"}]})
        await bad_cdp.set_viewport(800, 600, color_scheme="dark")

        coord = types.SimpleNamespace(cdp_backend=bad_cdp, event_bus=None, slots={})
        bridge = ag_ui.AgUiVisualBridge(coord)
        await bridge._dispatch_overlay("window.__psycursis")
        await pawl_bridge.publish_pawl_verdict(coord, {"status": "pass"})

        ws = AsyncWebSocketClient("ws://127.0.0.1:1")

        class BadWriter:
            def write(self, _data: bytes) -> None:
                return None

            async def drain(self) -> None:
                return None

            def close(self) -> None:
                return None

            async def wait_closed(self) -> None:
                raise OSError("socket already closed")

        ws._writer = BadWriter()  # type: ignore[assignment]
        await ws.close()

    asyncio.run(run())
    assert any("capture_state Network.getCookies failed" in r.message for r in caplog.records)
    assert any("AG-UI overlay _enqueue_visual failed" in r.message for r in caplog.records)
    assert any("Pawl verdict _enqueue_visual failed" in r.message for r in caplog.records)
    assert any("WebSocket wait_closed failed" in r.message for r in caplog.records)

    from psycursis.watch_ui import build_watch_html

    watch_html = build_watch_html(["c1"])
    assert "t.coherence.coherence_pr" in watch_html
    assert "lease.bounds || lease.rect" in watch_html
