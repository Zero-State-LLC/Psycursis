"""Tests for CuaDriverBackend over real stdio MCP and CLI subprocess transports."""

from __future__ import annotations

import asyncio
import json
import sys
import textwrap
from pathlib import Path

import pytest

from psycursis import DragSpec, MultiCursorCoordinator, TargetWindow
from psycursis.backends.cua_driver import CuaDriverBackend
from psycursis.models import CursorSlot

FAKE_CUA_SCRIPT = textwrap.dedent(
    """\
    import json
    import sys

    TOOLS = [
        {"name": "move_cursor", "inputSchema": {"type": "object"}},
        {"name": "click", "inputSchema": {"type": "object"}},
        {"name": "drag", "inputSchema": {"type": "object"}},
        {"name": "scroll", "inputSchema": {"type": "object"}},
        {"name": "type_text", "inputSchema": {"type": "object"}},
        {"name": "get_window_state", "inputSchema": {"type": "object"}},
        {"name": "set_agent_cursor_badge", "inputSchema": {"type": "object"}},
        {"name": "parallel_mouse_drag", "inputSchema": {"type": "object"}},
    ]

    def run_cli():
        tool = sys.argv[2]
        args = json.loads(sys.argv[4])
        print(json.dumps({"transport": "cli", "tool": tool, "args": args}))

    def run_mcp():
        for raw in sys.stdin:
            raw = raw.strip()
            if not raw:
                continue
            msg = json.loads(raw)
            method = msg.get("method")
            req_id = msg.get("id")
            if req_id is None:
                continue
            if method == "initialize":
                result = {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {"tools": {}},
                    "serverInfo": {"name": "fake-cua-driver", "version": "0.1.0"},
                }
            elif method == "tools/list":
                result = {"tools": TOOLS}
            elif method == "tools/call":
                params = msg.get("params", {})
                name = params.get("name")
                arguments = params.get("arguments", {})
                if arguments.get("element_token") == "FAIL_ME":
                    result = {
                        "content": [{"type": "text", "text": "element not found"}],
                        "isError": True,
                    }
                else:
                    payload = {"transport": "stdio", "tool": name, "args": arguments}
                    result = {
                        "content": [{"type": "text", "text": json.dumps(payload)}],
                        "isError": False,
                    }
            else:
                result = {}
            sys.stdout.write(json.dumps({"jsonrpc": "2.0", "id": req_id, "result": result}) + "\\n")
            sys.stdout.flush()

    if len(sys.argv) >= 2 and sys.argv[1] == "mcp":
        run_mcp()
    elif len(sys.argv) >= 5 and sys.argv[1] == "call":
        run_cli()
    else:
        sys.exit(2)
    """
)


def _write_fake_cua(tmp_path: Path) -> Path:
    script = tmp_path / "fake_cua.py"
    script.write_text(FAKE_CUA_SCRIPT, encoding="utf-8")
    return script


def test_cua_driver_stdio_transport_with_coordinator(tmp_path: Path) -> None:
    script = _write_fake_cua(tmp_path)

    async def run() -> None:
        backend = CuaDriverBackend(
            transport="stdio",
            command=[sys.executable, str(script)],
        )
        assert backend.is_available() is True
        coord = MultiCursorCoordinator(backend)
        win = TargetWindow(pid=9001, window_id=42)

        # pool_init triggers set_agent_cursor_badge on all 6 sessions
        init_res = await coord.init_pool(count=6, target=win)
        assert init_res["count"] == 6
        assert "parallel_mouse_drag" in backend.list_tools()
        assert init_res["capabilities"]["parallel_drag_mode"] == "x11_mpx"
        assert all(s["ready"] is True and "badge_warning" not in s for s in init_res["sessions"])

        # Concurrent moves and AX clicks multiplex cleanly over single stdio pipe
        batch_res = await coord.batch(
            [
                {"cursor_id": f"c{i}", "action": "move", "x": 100 * i, "y": 50}
                for i in range(1, 4)
            ]
            + [
                {"cursor_id": f"c{i}", "action": "click", "element_token": f"el_{i}"}
                for i in range(4, 7)
            ]
        )
        assert batch_res["count"] == 6
        for idx, item in enumerate(batch_res["results"][:3], start=1):
            assert item["transport"] == "stdio"
            assert item["tool"] == "move_cursor"
            assert item["args"]["cursor_id"] == f"c{idx}"
            assert item["args"]["target"] == {"kind": "window", "pid": 9001, "window_id": 42}
        for item in batch_res["results"][3:]:
            assert item["tool"] == "click"
            assert item["args"]["element_token"].startswith("el_")
            assert item["args"]["count"] == 1

        # 5-cursor parallel_drag escalates automatically to upstream parallel_mouse_drag
        drags = [
            DragSpec(
                cursor_id=f"c{i}",
                from_x=10 * i,
                from_y=20,
                to_x=10 * i + 60,
                to_y=90,
                steps=4,
                duration_ms=10,
            )
            for i in range(1, 6)
        ]
        drag_res = await coord.parallel_drag(drags)
        assert drag_res["execution_mode"] == "x11_mpx"
        assert drag_res["tier"] == "linux_mpx"
        assert drag_res["result"]["args"]["session"] == "psycursis-c1"
        forwarded = drag_res["result"]["args"]["drags"]
        assert len(forwarded) == 5
        assert [d["session"] for d in forwarded] == [f"psycursis-c{i}" for i in range(1, 6)]
        assert all(d["window_id"] == 42 for d in forwarded)

        # Upstream isError raises RuntimeError
        with pytest.raises(RuntimeError, match="element not found"):
            await coord.click("c1", element_token="FAIL_ME")

        await coord.close_pool()

    asyncio.run(run())


def test_cua_driver_cli_transport(tmp_path: Path) -> None:
    script = _write_fake_cua(tmp_path)

    async def run() -> None:
        backend = CuaDriverBackend(
            transport="cli",
            command=[sys.executable, str(script)],
        )
        await backend.start()
        slot = CursorSlot(
            cursor_id="c1",
            index=0,
            session_name="psycursis-c1",
            color="#E53935",
            label="AI-01",
        )
        target = TargetWindow(pid=1234, window_id=56)

        move_res = await backend.move_cursor(slot, target, 250, 120)
        assert move_res["transport"] == "cli"
        assert move_res["tool"] == "move_cursor"
        assert move_res["args"]["x"] == 250
        assert move_res["args"]["session"] == "psycursis-c1"

        click_res = await backend.click(slot, target, element_token="btn_ok")
        assert click_res["transport"] == "cli"
        assert click_res["tool"] == "click"
        assert click_res["args"]["element_token"] == "btn_ok"

        await backend.close()

    asyncio.run(run())
