"""Persistent local CLI daemon (`psycursis do ...`) for low-token, fast shell control."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import secrets
import sys
import time
import urllib.request
from pathlib import Path

from .backends.mock import MockMultiCursorBackend
from .coordinator import MultiCursorCoordinator
from .http_transport import StreamableHttpMcpServer
from .mcp_server import MultiCursorMcpServer
from .storage import atomic_write_json

logger = logging.getLogger(__name__)


def _daemon_dir() -> Path:
    env = os.environ.get("PSYCURSIS_DAEMON_DIR")
    return Path(env) if env else (Path.home() / ".psycursis")


def _state_path(session: str = "default") -> Path:
    safe = "".join(ch if ch.isalnum() or ch in "._-" else "_" for ch in (session or "default"))[:48]
    return _daemon_dir() / f"daemon_{safe or 'default'}.json"


def read_daemon_state(session: str = "default") -> dict[str, object] | None:
    p = _state_path(session)
    if not p.is_file():
        return None
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except Exception:
        return None


def call_daemon_tool(
    session: str,
    tool: str,
    arguments: dict[str, object] | None = None,
    *,
    timeout_s: float = 15.0,
) -> dict[str, object]:
    state = read_daemon_state(session)
    if not state:
        raise RuntimeError(f"Daemon session {session!r} is not running. Start it with: psycursis do start")
    url = f"http://{state['host']}:{state['port']}/mcp"
    payload = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {"name": tool, "arguments": arguments or {}},
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {state['token']}",
        },
        method="POST",
    )
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(req, timeout=timeout_s) as resp:
        body = json.loads(resp.read().decode("utf-8"))
    if "error" in body:
        raise RuntimeError(f"Daemon RPC error: {body['error']}")
    content = (body.get("result") or {}).get("content") or []
    if content and isinstance(content[0], dict) and content[0].get("text"):
        return json.loads(content[0]["text"])
    return body.get("result") or {}


def run_daemon_server(session: str = "default", *, host: str = "127.0.0.1", port: int = 0) -> None:
    """Run the persistent Streamable HTTP daemon until stopped via SIGINT/SIGTERM."""

    async def _main() -> None:
        token = secrets.token_hex(24)
        coord = MultiCursorCoordinator(MockMultiCursorBackend(latency_ms=0.0))
        await coord.init_pool(count=1)
        mcp = MultiCursorMcpServer(coord, tool_profile="full")
        srv = StreamableHttpMcpServer(mcp, host=host, port=port, auth_token=token)
        bound_host, bound_port = await srv.start()
        sp = _state_path(session)
        atomic_write_json(
            sp,
            {
                "session": session,
                "host": bound_host,
                "port": bound_port,
                "token": token,
                "pid": os.getpid(),
                "started_at": round(time.time(), 2),
            },
        )
        try:
            os.chmod(sp, 0o600)
        except OSError as exc:
            logger.debug("chmod daemon state file %s failed: %s", sp, exc)
        print(json.dumps({"ok": True, "session": session, "url": f"http://{bound_host}:{bound_port}"}), flush=True)
        try:
            await asyncio.Event().wait()
        finally:
            await srv.stop()
            await coord.close_pool()
            if sp.is_file():
                sp.unlink(missing_ok=True)

    asyncio.run(_main())


def handle_do_command(args: list[str]) -> int:
    """Dispatch terse `psycursis do <verb> ...` CLI commands to the active daemon."""
    if not args:
        print(json.dumps({"ok": False, "error": "Usage: psycursis do <desktop|status|snap|click|fill|annotate|extract|diff|stop>"}))
        return 2
    if args[0].lower() == "desktop":
        from .desktop_cli import handle_desktop_command

        return handle_desktop_command(args[1:])
    session = "default"
    rest: list[str] = []
    i = 0
    while i < len(args):
        if args[i] == "--session" and i + 1 < len(args):
            session = args[i + 1]
            i += 2
        else:
            rest.append(args[i])
            i += 1
    if not rest:
        print(json.dumps({"ok": False, "error": "Missing command verb"}))
        return 2
    verb, tail = rest[0].lower(), rest[1:]
    if verb in {"run", "eval", "goal", "conformance"}:
        from .cli_reflex import handle_do_reflex_command

        return handle_do_reflex_command(verb, tail)
    if verb == "serve":
        run_daemon_server(session=session)
        return 0
    if verb == "status":
        st = read_daemon_state(session)
        print(json.dumps({"ok": bool(st), "session": session, "running": bool(st), "port": st["port"] if st else None}))
        return 0
    if verb == "stop":
        st = read_daemon_state(session)
        sp = _state_path(session)
        raw_pid = st.get("pid") if st else None
        if isinstance(raw_pid, (int, float, str)) and not isinstance(raw_pid, bool) and int(raw_pid) > 0:
            try:
                os.kill(int(raw_pid), 15)
            except OSError as exc:
                logger.debug("SIGTERM daemon pid %s failed: %s", raw_pid, exc)
        sp.unlink(missing_ok=True)
        print(json.dumps({"ok": True, "stopped": session}))
        return 0
    if verb == "snap":
        params: dict[str, object] = {
            "format": "ax_compact",
            "interactive_only": "-i" in tail or "--interactive" in tail,
            "compact": "-c" in tail or "--compact" in tail,
        }
        res = call_daemon_tool(session, "cdp_snapshot", params)
        print(res.get("ax_text") if params["format"] == "ax_compact" and "ax_text" in res else json.dumps(res, indent=2))
        return 0
    if verb == "click" and tail:
        target = tail[0]
        if "," in target:
            xs, ys = target.split(",", 1)
            res = call_daemon_tool(session, "cursor_click", {"cursor_id": "c1", "x": float(xs), "y": float(ys)})
        else:
            res = call_daemon_tool(session, "cdp_click_ref", {"cursor_id": "c1", "ref": target.lstrip("@")})
        print(json.dumps(res, indent=2))
        return 0
    if verb == "fill" and len(tail) >= 2:
        res = call_daemon_tool(session, "cdp_fill_ref", {"cursor_id": "c1", "ref": tail[0].lstrip("@"), "value": tail[1]})
        print(json.dumps(res, indent=2))
        return 0
    if verb == "annotate":
        goal = " ".join(tail).strip() or "highlight primary interactive targets"
        res = call_daemon_tool(session, "cdp_screenshot", {"annotate": True, "goal": goal})
        res.pop("data_base64", None)
        print(json.dumps(res, indent=2))
        return 0
    if verb == "extract":
        schema = json.loads(tail[0]) if tail else None
        res = call_daemon_tool(session, "cdp_extract", {"schema": schema} if schema else {})
        print(json.dumps(res, indent=2))
        return 0
    if verb == "diff" and tail:
        kind = tail[0].lower()
        name = tail[1] if len(tail) >= 2 else "default"
        if kind == "snap":
            res = call_daemon_tool(session, "cdp_snapshot", {"diff_baseline": name})
        else:
            res = call_daemon_tool(session, "cdp_screenshot", {"diff_baseline": name})
            res.pop("data_base64", None)
        print(json.dumps(res, indent=2))
        return 0
    if verb == "webmcp":
        sub = tail[0].lower() if tail else "list"
        if sub == "call" and len(tail) >= 2:
            tname = tail[1]
            try:
                targs = json.loads(tail[2]) if len(tail) >= 3 else {}
            except json.JSONDecodeError as exc:
                print(json.dumps({"ok": False, "error": f"Invalid JSON arguments: {exc}"}), file=sys.stderr)
                return 2
            if not isinstance(targs, dict):
                print(json.dumps({"ok": False, "error": "WebMCP arguments must be a JSON object"}), file=sys.stderr)
                return 2
            res = call_daemon_tool(
                session,
                "cursor_batch",
                {"actions": [{"cursor_id": "c1", "action": "webmcp_call", "tool_name": tname, "arguments": targs}]},
            )
        else:
            res = call_daemon_tool(session, "cdp_snapshot", {"format": "webmcp"})
        print(json.dumps(res, indent=2))
        return 0
    if verb == "act" and tail:
        verify_vis = "--verify-visual" in tail
        phrase = " ".join(tok for tok in tail if tok != "--verify-visual").strip()
        res = call_daemon_tool(
            session,
            "cursor_click",
            {"cursor_id": "c1", "intent": phrase, "verify_visual": verify_vis},
        )
        print(json.dumps(res, indent=2))
        return 0
    print(json.dumps({"ok": False, "error": f"Unknown do command: {verb!r}"}), file=sys.stderr)
    return 2
