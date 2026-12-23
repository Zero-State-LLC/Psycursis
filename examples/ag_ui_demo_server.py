#!/usr/bin/env python3
"""Zero-dependency AG-UI 1.0 live demo SSE server for Psycursis.

Streams a repeatable choreographed AG-UI 1.0 run showcasing every Psycursis
WebGL2 visual layer:
  RUN_STARTED (singularity) -> 4 parallel TOOL_CALL_START (mitosis)
  -> streaming TEXT_MESSAGE_CONTENT / TOOL_CALL_ARGS (Living Ink + HUD)
  -> STATE_DELTA candidates (Visible Futures)
  -> CUSTOM(psycursis.pawl_gate) crimson block -> remediation step
  -> CUSTOM(psycursis.pawl_gate) emerald ratchet notch -> RUN_FINISHED.

Usage:
    python examples/ag_ui_demo_server.py --port 8795
    psycursis --launch-browser --watch-ag-ui http://127.0.0.1:8795/ag-ui
"""

from __future__ import annotations

import argparse
import asyncio
import hmac
import json
import sys
import uuid
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
SRC_DIR = REPO_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from psycursis.ag_ui import (  # noqa: E402
    AG_UI_PROTOCOL_VERSION,
    format_ag_ui_sse,
    make_custom_event,
    make_run_finished,
    make_run_started,
    make_state_delta,
    make_step_finished,
    make_step_started,
    make_text_message_events,
    make_tool_call_args,
    make_tool_call_end,
    make_tool_call_result,
    make_tool_call_start,
)


def build_demo_events(thread_id: str, run_id: str) -> list[dict[str, Any]]:
    """Return a deterministic AG-UI 1.0 event sequence demonstrating all layers."""
    events: list[dict[str, Any]] = [
        make_run_started(thread_id, run_id),
        make_step_started("swarm_plan", step_id="s1"),
        make_tool_call_start("tc-1", "cdp_snapshot"),
        make_tool_call_start("tc-2", "fill_form_parallel"),
        make_tool_call_start("tc-3", "cdp_a11y_audit"),
        make_tool_call_start("tc-4", "pawl_guard"),
    ]
    events.extend(make_text_message_events("m1", "Fanning out 4 parallel agents across DOM targets..."))
    events.extend(
        [
            make_tool_call_args("tc-1", '{"max_elements":60}'),
            make_tool_call_args("tc-2", '{"fields":8,"observe":true}'),
            make_state_delta(
                [
                    {
                        "op": "replace",
                        "path": "/candidates",
                        "value": [
                            {"bounds": {"x": 280, "y": 240, "width": 160, "height": 42}, "probability": 0.76, "chosen": True},
                            {"bounds": {"x": 540, "y": 320, "width": 140, "height": 42}, "probability": 0.16, "chosen": False},
                            {"bounds": {"x": 820, "y": 220, "width": 150, "height": 42}, "probability": 0.08, "chosen": False},
                        ],
                    }
                ]
            ),
            make_custom_event(
                "psycursis.pawl_gate",
                {
                    "status": "fail",
                    "kind": "guard",
                    "blocked": True,
                    "tightened": False,
                    "pointer_id": 103,
                    "rules": [
                        {
                            "rule": "SKIP_ADDED",
                            "severity": "error",
                            "path": "tests/test_overlay_engine.py",
                            "message": "Simulated rogue skip caught by Pawl guard",
                        }
                    ],
                    "next_steps": ["Revert skip and fix root cause before re-running pawl check."],
                },
            ),
            make_step_started("remediate_skip", step_id="s2"),
            make_tool_call_result("tc-3", '{"score":100,"issues":0}'),
            make_custom_event(
                "psycursis.pawl_gate",
                {
                    "status": "pass",
                    "kind": "check",
                    "blocked": False,
                    "tightened": True,
                    "pointer_id": 103,
                    "rules": [
                        {
                            "rule": "BASELINE_TIGHTENED",
                            "severity": "info",
                            "path": "pawl.baseline.json",
                            "message": "All tests green and baseline tightened",
                        }
                    ],
                    "next_steps": ["Commit tightened pawl.baseline.json."],
                },
            ),
            make_step_finished("remediate_skip", step_id="s2"),
            make_tool_call_end("tc-1"),
            make_tool_call_end("tc-2"),
            make_tool_call_end("tc-3"),
            make_tool_call_end("tc-4"),
            make_step_finished("swarm_plan", step_id="s1"),
            make_run_finished(thread_id, run_id, result={"ok": True, "a11y": 100}),
        ]
    )
    return events


class AgUiDemoServer:
    """Zero-dependency HTTP/1.1 AG-UI 1.0 SSE demo server."""

    def __init__(
        self,
        host: str = "127.0.0.1",
        port: int = 8795,
        *,
        step_delay_s: float = 0.35,
        loop_stream: bool = False,
        auth_token: str | None = None,
    ) -> None:
        self.host = host
        self.port = int(port)
        self.step_delay_s = max(0.0, float(step_delay_s))
        self.loop_stream = bool(loop_stream)
        self.auth_token = (auth_token.strip() or None) if auth_token else None
        self._server: asyncio.AbstractServer | None = None
        self.bound_port: int | None = None

    def _authorized(self, headers: dict[str, str]) -> bool:
        if self.auth_token is None:
            return True
        auth = headers.get("authorization", "").strip()
        if len(auth) < 7 or auth[:7].lower() != "bearer ":
            return False
        provided = auth[7:].strip()
        return bool(provided) and hmac.compare_digest(
            provided.encode("utf-8"), self.auth_token.encode("utf-8")
        )

    async def start(self) -> tuple[str, int]:
        self._server = await asyncio.start_server(self._handle_client, self.host, self.port)
        sockets = list(self._server.sockets or ())
        if sockets:
            addr = sockets[0].getsockname()
            self.bound_port = int(addr[1])
            return str(addr[0]), self.bound_port
        return self.host, self.port

    async def stop(self) -> None:
        if self._server is not None:
            self._server.close()
            await self._server.wait_closed()
            self._server = None
            self.bound_port = None

    async def serve_forever(self) -> None:
        if self._server is None:
            await self.start()
        assert self._server is not None
        async with self._server:
            await self._server.serve_forever()

    async def _handle_client(
        self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        try:
            raw = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), timeout=10.0)
            lines = raw.decode("latin1").split("\r\n")
            parts = lines[0].split(" ")
            if len(parts) < 2:
                return
            method, raw_path = parts[0].upper(), parts[1]
            path = raw_path.split("?", 1)[0]
            headers: dict[str, str] = {}
            for ln in lines[1:]:
                if ":" in ln:
                    k, v = ln.split(":", 1)
                    headers[k.strip().lower()] = v.strip()
            clen = int(headers.get("content-length", "0") or "0")
            body = await reader.readexactly(clen) if clen > 0 else b""

            if method == "OPTIONS":
                writer.write(
                    b"HTTP/1.1 204 No Content\r\n"
                    b"Access-Control-Allow-Origin: *\r\n"
                    b"Access-Control-Allow-Headers: Content-Type, Authorization\r\n"
                    b"Access-Control-Allow-Methods: GET, POST, OPTIONS\r\n"
                    b"Connection: close\r\n\r\n"
                )
                await writer.drain()
                return

            if path == "/health":
                payload = json.dumps(
                    {"ok": True, "protocol": "ag-ui", "version": AG_UI_PROTOCOL_VERSION}
                ).encode("utf-8")
                writer.write(
                    (
                        "HTTP/1.1 200 OK\r\nContent-Type: application/json\r\n"
                        f"Content-Length: {len(payload)}\r\nConnection: close\r\n\r\n"
                    ).encode("ascii")
                    + payload
                )
                await writer.drain()
                return

            if not self._authorized(headers):
                writer.write(
                    b"HTTP/1.1 401 Unauthorized\r\nContent-Type: application/json\r\n"
                    b"Content-Length: 24\r\nConnection: close\r\n\r\n"
                    b'{"error":"Unauthorized"}'
                )
                await writer.drain()
                return

            if path in {"/ag-ui", "/"} and method in {"GET", "POST"}:
                req_obj: dict[str, Any] = {}
                if method == "POST" and body:
                    try:
                        parsed = json.loads(body.decode("utf-8"))
                        if isinstance(parsed, dict):
                            req_obj = parsed
                    except json.JSONDecodeError:
                        req_obj = {}
                tid = str(req_obj.get("threadId") or "demo-thread")
                writer.write(
                    b"HTTP/1.1 200 OK\r\n"
                    b"Content-Type: text/event-stream\r\n"
                    b"Cache-Control: no-cache\r\n"
                    b"Access-Control-Allow-Origin: *\r\n"
                    b"Connection: close\r\n\r\n"
                )
                await writer.drain()
                while True:
                    rid = str(req_obj.get("runId") or uuid.uuid4().hex[:10])
                    for ev in build_demo_events(tid, rid):
                        writer.write(format_ag_ui_sse(ev))
                        await writer.drain()
                        if self.step_delay_s > 0:
                            await asyncio.sleep(self.step_delay_s)
                    if not self.loop_stream:
                        break
                    req_obj = {}
                return

            writer.write(
                b"HTTP/1.1 404 Not Found\r\nContent-Type: application/json\r\n"
                b"Content-Length: 21\r\nConnection: close\r\n\r\n"
                b'{"error":"Not Found"}'
            )
            await writer.drain()
        except (ConnectionError, BrokenPipeError, asyncio.CancelledError, OSError):
            pass
        finally:
            writer.close()
            try:
                await writer.wait_closed()
            except Exception:
                pass


def main() -> int:
    parser = argparse.ArgumentParser(description="Run zero-dep AG-UI 1.0 demo SSE server.")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8795)
    parser.add_argument("--step-delay", type=float, default=0.35)
    parser.add_argument("--loop", action="store_true", help="Repeat demo run continuously.")
    parser.add_argument("--token", default=None, help="Optional Bearer token.")
    args = parser.parse_args()

    srv = AgUiDemoServer(
        host=args.host,
        port=args.port,
        step_delay_s=args.step_delay,
        loop_stream=bool(args.loop),
        auth_token=args.token,
    )

    async def _run() -> None:
        host, port = await srv.start()
        print(f"[ag-ui-demo] Listening on http://{host}:{port}/ag-ui", flush=True)
        await srv.serve_forever()

    try:
        asyncio.run(_run())
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
