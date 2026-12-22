"""Zero-dependency asyncio Streamable HTTP / SSE MCP transport server."""

from __future__ import annotations

import asyncio
import json
import uuid
from typing import Any

from . import __version__
from .mcp_schemas import _PROMPT_DEFINITIONS, _RESOURCE_DEFINITIONS
from .mcp_server import MultiCursorMcpServer
from .native_bridge import native_status


def _prom_escape(val: Any) -> str:
    return str(val).replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")


class StreamableHttpMcpServer:
    """Serves `MultiCursorMcpServer` over HTTP/1.1 (`GET /health`, `GET /events`, `POST /mcp`)."""

    def __init__(
        self,
        mcp_server: MultiCursorMcpServer,
        host: str = "127.0.0.1",
        port: int = 8790,
    ) -> None:
        self.mcp_server = mcp_server
        self.host = host
        self.port = port
        self._server: asyncio.AbstractServer | None = None
        self.bound_port: int | None = None
        self._sse_stop = asyncio.Event()
        self._sse_writers: set[asyncio.StreamWriter] = set()
        self._sessions: set[str] = set()
        self._http_requests_total: int = 0

    async def start(self) -> tuple[str, int]:
        self._sse_stop.clear()
        self._server = await asyncio.start_server(
            self._handle_client, self.host, self.port
        )
        sockets = list(self._server.sockets or ())
        if sockets:
            sock_addr = sockets[0].getsockname()
            self.bound_port = int(sock_addr[1])
            return str(sock_addr[0]), self.bound_port
        return self.host, self.port

    async def stop(self) -> None:
        self._sse_stop.set()
        for w in list(self._sse_writers):
            try:
                w.close()
            except Exception:
                pass
        self._sse_writers.clear()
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

    @staticmethod
    async def _write_response(
        writer: asyncio.StreamWriter,
        status: int,
        reason: str,
        content_type: str,
        body: bytes,
        extra_headers: dict[str, str] | None = None,
    ) -> None:
        extra = ""
        has_cc = False
        if extra_headers:
            for k, v in extra_headers.items():
                if k.lower() == "cache-control":
                    has_cc = True
                extra += f"{k}: {v}\r\n"
        cc_line = "" if has_cc else "Cache-Control: no-cache\r\n"
        header = (
            f"HTTP/1.1 {status} {reason}\r\n"
            f"Content-Type: {content_type}\r\n"
            f"Content-Length: {len(body)}\r\n"
            f"{cc_line}"
            "Access-Control-Allow-Origin: *\r\n"
            "Access-Control-Allow-Methods: GET, POST, DELETE, OPTIONS\r\n"
            "Access-Control-Allow-Headers: Content-Type, Accept, Mcp-Session-Id\r\n"
            "Access-Control-Expose-Headers: Mcp-Session-Id\r\n"
            f"{extra}"
            "Connection: close\r\n\r\n"
        ).encode("ascii")
        writer.write(header + body)
        await writer.drain()

    async def _stream_events(self, writer: asyncio.StreamWriter) -> None:
        coord = self.mcp_server.coordinator
        bus = coord.event_bus
        queue = bus.subscribe()
        self._sse_writers.add(writer)
        try:
            head = (
                "HTTP/1.1 200 OK\r\n"
                "Content-Type: text/event-stream\r\n"
                "Cache-Control: no-cache\r\n"
                "Access-Control-Allow-Origin: *\r\n"
                "Connection: keep-alive\r\n\r\n"
            ).encode("ascii")
            writer.write(head)
            hello_payload = json.dumps(
                {
                    "ok": True,
                    "version": __version__,
                    "recent": bus.recent(40),
                    "sketch": coord.sketch_board.snapshot(),
                    "heatmap": coord.heatmap.snapshot(),
                }
            )
            writer.write(f"event: hello\ndata: {hello_payload}\n\n".encode("utf-8"))
            await writer.drain()

            while not self._sse_stop.is_set():
                try:
                    ev = await asyncio.wait_for(queue.get(), timeout=15.0)
                    ev_type = str(ev.get("type") or "message")
                    data = json.dumps(ev)
                    writer.write(f"event: {ev_type}\ndata: {data}\n\n".encode("utf-8"))
                    await writer.drain()
                except asyncio.TimeoutError:
                    writer.write(b": keepalive\n\n")
                    await writer.drain()
        except (ConnectionError, BrokenPipeError, asyncio.CancelledError, OSError):
            pass
        finally:
            bus.unsubscribe(queue)
            self._sse_writers.discard(writer)

    async def _stream_mjpeg(
        self,
        writer: asyncio.StreamWriter,
        cursor_id: str,
        fps: float = 5.0,
        max_frames: int = 0,
    ) -> None:
        import base64 as _b64

        coord = self.mcp_server.coordinator
        clamped_fps = max(1.0, min(15.0, float(fps)))
        interval = 1.0 / clamped_fps
        self._sse_writers.add(writer)
        sent = 0
        try:
            head = (
                "HTTP/1.1 200 OK\r\n"
                "Content-Type: multipart/x-mixed-replace; boundary=psyframe\r\n"
                "Cache-Control: no-store\r\n"
                "Access-Control-Allow-Origin: *\r\n"
                "Connection: close\r\n\r\n"
            ).encode("ascii")
            writer.write(head)
            await writer.drain()
            while max_frames <= 0 or sent < max_frames:
                cdp = coord.cdp_pool.backend_for_cursor(cursor_id) or coord.cdp_backend
                if cdp is None or not cdp.is_available():
                    break
                try:
                    shot = await cdp.screenshot(fmt="jpeg", quality=68)
                    b64 = shot.get("data_base64") or shot.get("data")
                    if not b64:
                        break
                    raw = _b64.b64decode(b64)
                    part = (
                        f"--psyframe\r\n"
                        f"Content-Type: image/jpeg\r\n"
                        f"Content-Length: {len(raw)}\r\n\r\n"
                    ).encode("ascii") + raw + b"\r\n"
                    writer.write(part)
                    await writer.drain()
                    sent += 1
                except (ConnectionError, BrokenPipeError, asyncio.CancelledError):
                    break
                except Exception:
                    break
                if max_frames > 0 and sent >= max_frames:
                    break
                await asyncio.sleep(interval)
        except (ConnectionError, BrokenPipeError, asyncio.CancelledError):
            pass
        finally:
            self._sse_writers.discard(writer)

    async def _handle_client(
        self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        try:
            header_bytes = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), timeout=10.0)
        except Exception:
            writer.close()
            return

        try:
            header_text = header_bytes.decode("latin1")
            lines = header_text.split("\r\n")
            req_parts = lines[0].split(" ")
            if len(req_parts) < 2:
                await self._write_response(writer, 400, "Bad Request", "text/plain", b"Bad Request")
                return
            method, raw_path = req_parts[0].upper(), req_parts[1]
            self._http_requests_total += 1
            path = raw_path.split("?", 1)[0]
            headers: dict[str, str] = {}
            for line in lines[1:]:
                if ":" in line:
                    k, v = line.split(":", 1)
                    headers[k.strip().lower()] = v.strip()

            content_length = int(headers.get("content-length", "0") or "0")
            body = await reader.readexactly(content_length) if content_length > 0 else b""

            if method == "OPTIONS":
                await self._write_response(writer, 204, "No Content", "text/plain", b"")
                return

            if method == "GET" and path == "/":
                nst = native_status()
                payload = json.dumps(
                    {
                        "ok": True,
                        "name": "psycursis",
                        "version": __version__,
                        "abi_version": nst.get("abi_version"),
                        "transport": "streamable-http",
                        "tool_profile": self.mcp_server.tool_profile,
                        "tools": len(self.mcp_server._tools),
                        "resources": len(_RESOURCE_DEFINITIONS),
                        "prompts": len(_PROMPT_DEFINITIONS),
                        "endpoints": [
                            "GET /",
                            "GET /health",
                            "GET /metrics",
                            "GET /events",
                            "GET /stream",
                            "GET /stream/<cursor_id>",
                            "GET /stream/<cursor_id>/mjpeg",
                            "GET /control/playbooks",
                            "POST /control/pause",
                            "POST /control/resume",
                            "POST /control/escalations",
                            "POST /control/playbook",
                            "POST /mcp",
                        ],
                    }
                ).encode("utf-8")
                await self._write_response(writer, 200, "OK", "application/json", payload)
                return

            if method == "GET" and path == "/metrics":
                coord = self.mcp_server.coordinator
                nst = native_status()
                ver_s = _prom_escape(__version__)
                abi_s = _prom_escape(nst.get("abi_version") or "none")
                prof_s = _prom_escape(self.mcp_server.tool_profile)
                try:
                    playbooks_total = len(coord.playbooks.list_playbooks())
                except Exception:
                    playbooks_total = 0
                try:
                    watchers_snap = coord.watchers.snapshot()
                    watchers_active = sum(
                        1
                        for w in watchers_snap.get("watchers", [])
                        if isinstance(w, dict) and w.get("active", True)
                    )
                except Exception:
                    watchers_active = 0
                try:
                    contexts_total = len(coord.context_registry.list().get("contexts", []))
                except Exception:
                    contexts_total = 0
                try:
                    heatmap_snap = coord.heatmap.snapshot()
                    heatmap_points = int(
                        heatmap_snap.get("total_points", len(heatmap_snap.get("cells", [])))
                    )
                except Exception:
                    heatmap_points = 0
                lines_out = [
                    "# HELP psycursis_info Build and ABI metadata for this Psycursis server.",
                    "# TYPE psycursis_info gauge",
                    f'psycursis_info{{version="{ver_s}",abi="{abi_s}",profile="{prof_s}"}} 1',
                    "# HELP psycursis_active_cursors Number of active cursor slots in the pool.",
                    "# TYPE psycursis_active_cursors gauge",
                    f"psycursis_active_cursors {len(coord.slots)}",
                    "# HELP psycursis_paused Whether Mission Control pause gate is engaged (1=paused).",
                    "# TYPE psycursis_paused gauge",
                    f"psycursis_paused {1 if getattr(coord, 'paused', False) else 0}",
                    "# HELP psycursis_pending_escalations Number of pending human escalation requests.",
                    "# TYPE psycursis_pending_escalations gauge",
                    f"psycursis_pending_escalations {len(getattr(coord, '_escalations', {}))}",
                    "# HELP psycursis_sse_subscribers Active SSE /stream subscribers.",
                    "# TYPE psycursis_sse_subscribers gauge",
                    f"psycursis_sse_subscribers {coord.event_bus.subscriber_count}",
                    "# HELP psycursis_playbooks_total Saved swarm playbooks available.",
                    "# TYPE psycursis_playbooks_total gauge",
                    f"psycursis_playbooks_total {playbooks_total}",
                    "# HELP psycursis_watchers_active Active System-0 ROI visual watchers.",
                    "# TYPE psycursis_watchers_active gauge",
                    f"psycursis_watchers_active {watchers_active}",
                    "# HELP psycursis_contexts_total Registered isolated CDP browser contexts.",
                    "# TYPE psycursis_contexts_total gauge",
                    f"psycursis_contexts_total {contexts_total}",
                    "# HELP psycursis_heatmap_points Recorded cursor friction heatmap points.",
                    "# TYPE psycursis_heatmap_points gauge",
                    f"psycursis_heatmap_points {heatmap_points}",
                    "# HELP psycursis_http_requests_total Total HTTP requests handled since startup.",
                    "# TYPE psycursis_http_requests_total counter",
                    f"psycursis_http_requests_total {self._http_requests_total}",
                    "",
                ]
                await self._write_response(
                    writer,
                    200,
                    "OK",
                    "text/plain; version=0.0.4; charset=utf-8",
                    "\n".join(lines_out).encode("utf-8"),
                    extra_headers={"Cache-Control": "no-store"},
                )
                return

            if method == "GET" and path == "/health":
                coord = self.mcp_server.coordinator
                payload = json.dumps(
                    {
                        "ok": True,
                        "name": "psycursis",
                        "version": __version__,
                        "transport": "streamable-http",
                        "tools": len(self.mcp_server._tools),
                        "tool_profile": self.mcp_server.tool_profile,
                        "sessions": len(self._sessions),
                        "sse_subscribers": coord.event_bus.subscriber_count,
                        "paused": bool(getattr(coord, "paused", False)),
                        "pending_escalations": len(getattr(coord, "_escalations", {})),
                    }
                ).encode("utf-8")
                await self._write_response(writer, 200, "OK", "application/json", payload)
                return

            path_only, _qsep, query_str = raw_path.partition("?")
            if method == "GET" and path_only == "/stream":
                coord = self.mcp_server.coordinator
                ctx_map: dict[str, str] = {}
                try:
                    for ctx in coord.context_registry.list().get("contexts", []):
                        for bound in ctx.get("cursor_ids", []):
                            ctx_map[str(bound)] = str(ctx.get("context_id", ""))
                except Exception:
                    pass
                cursors = [
                    {
                        "cursor_id": cid,
                        "label": slot.label,
                        "color": slot.color,
                        "cdp_target_id": slot.cdp_target_id,
                        "context_id": ctx_map.get(cid),
                        "stream_url": f"/stream/{cid}",
                    }
                    for cid, slot in coord.slots.items()
                ]
                payload = json.dumps(
                    {
                        "ok": True,
                        "version": __version__,
                        "count": len(cursors),
                        "cursors": cursors,
                    }
                ).encode("utf-8")
                await self._write_response(writer, 200, "OK", "application/json", payload)
                return

            if method == "GET" and path_only.startswith("/stream/") and path_only.endswith("/mjpeg"):
                import urllib.parse as _uparse

                inner = path_only.split("/stream/", 1)[1]
                cid = inner[: -len("/mjpeg")].strip("/")
                qs = _uparse.parse_qs(query_str)
                try:
                    fps = float(qs.get("fps", ["5"])[0])
                except ValueError:
                    fps = 5.0
                try:
                    max_frames = int(qs.get("max_frames", ["0"])[0])
                except ValueError:
                    max_frames = 0
                await self._stream_mjpeg(writer, cid, fps=fps, max_frames=max(0, max_frames))
                return

            if method == "GET" and path_only.startswith("/stream/"):
                import urllib.parse as _uparse

                cid = path_only.split("/stream/", 1)[1].strip()
                qs = _uparse.parse_qs(query_str)
                req_fmt = (qs.get("format", ["jpeg"])[0] or "jpeg").lower()
                fmt = "png" if req_fmt == "png" else "jpeg"
                mime = "image/png" if fmt == "png" else "image/jpeg"
                coord = self.mcp_server.coordinator
                cdp = coord.cdp_pool.backend_for_cursor(cid) or coord.cdp_backend
                if cdp is not None and cdp.is_available():
                    try:
                        shot = await cdp.screenshot(fmt=fmt, quality=72)
                        b64 = shot.get("data_base64") or shot.get("data")
                        if b64:
                            import base64 as _b64

                            raw = _b64.b64decode(b64)
                            await self._write_response(
                                writer,
                                200,
                                "OK",
                                mime,
                                raw,
                                extra_headers={"Cache-Control": "no-store"},
                            )
                            return
                    except Exception:
                        pass
                payload = json.dumps({"ok": False, "cursor_id": cid, "reason": "no_live_cdp_tab"}).encode("utf-8")
                await self._write_response(
                    writer,
                    200,
                    "OK",
                    "application/json",
                    payload,
                    extra_headers={"Cache-Control": "no-store"},
                )
                return

            if method == "GET" and path_only == "/control/playbooks":
                coord = self.mcp_server.coordinator
                items = coord.playbooks.list_playbooks()
                payload = json.dumps({"ok": True, "count": len(items), "playbooks": items}).encode("utf-8")
                await self._write_response(writer, 200, "OK", "application/json", payload)
                return

            if method == "POST" and path.startswith("/control/"):
                coord = self.mcp_server.coordinator
                sub = path.split("/control/", 1)[1].strip()
                data = json.loads(body.decode("utf-8")) if body else {}
                if sub == "pause":
                    res = coord.set_paused(True)
                elif sub == "resume":
                    res = coord.set_paused(False)
                elif sub == "approve-esc":
                    cid = str(data.get("cursor_id") or "")
                    decision = str(data.get("decision") or "approve")
                    res = await coord.swarm_resume(cursor_id=cid, decision=decision, reason=data.get("reason"))
                    coord.event_bus.publish("esc_resolved", {"cursor_id": cid, "decision": decision})
                elif sub == "bubble":
                    res = await coord.coop_set_human_bubble(
                        x=float(data.get("x", 0.0)),
                        y=float(data.get("y", 0.0)),
                        radius=float(data.get("radius", 90.0)),
                        active=bool(data.get("active", True)),
                    )
                elif sub == "command":
                    text = str(data.get("text") or "").strip()
                    res = await coord.swarm_command(text)
                elif sub == "playbook":
                    res = await coord.playbook_manage(
                        action=str(data.get("action") or "list"),
                        name=data.get("name"),
                        params=data.get("params"),
                        fallback_to_jev=bool(data.get("fallback_to_jev", True)),
                    )
                else:
                    await self._write_response(writer, 404, "Not Found", "application/json", b'{"error":"Unknown control endpoint"}')
                    return
                await self._write_response(writer, 200, "OK", "application/json", json.dumps({"ok": True, "result": res}).encode("utf-8"))
                return

            if method == "GET" and path == "/events/recent":
                coord = self.mcp_server.coordinator
                payload = json.dumps(
                    {
                        "ok": True,
                        "version": __version__,
                        "events": coord.event_bus.recent(60),
                        "sketch": coord.sketch_board.snapshot(),
                        "heatmap": coord.heatmap.snapshot(),
                    }
                ).encode("utf-8")
                await self._write_response(writer, 200, "OK", "application/json", payload)
                return

            if method == "GET" and path == "/events":
                await self._stream_events(writer)
                return

            if method == "DELETE" and path == "/mcp":
                sid = headers.get("mcp-session-id", "").strip()
                if sid:
                    self._sessions.discard(sid)
                payload = json.dumps({"closed": True, "session_id": sid or None}).encode("utf-8")
                await self._write_response(writer, 200, "OK", "application/json", payload)
                return

            if method == "POST" and path == "/mcp":
                try:
                    msg: dict[str, Any] = json.loads(body.decode("utf-8"))
                except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                    err = json.dumps(
                        {
                            "jsonrpc": "2.0",
                            "id": None,
                            "error": {"code": -32700, "message": f"Parse error: {exc}"},
                        }
                    ).encode("utf-8")
                    await self._write_response(writer, 400, "Bad Request", "application/json", err)
                    return

                extra_headers: dict[str, str] | None = None
                req_sid = headers.get("mcp-session-id", "").strip()
                if msg.get("method") == "initialize":
                    sid = uuid.uuid4().hex
                    self._sessions.add(sid)
                    extra_headers = {"Mcp-Session-Id": sid}
                elif req_sid and req_sid in self._sessions:
                    extra_headers = {"Mcp-Session-Id": req_sid}

                resp = await self.mcp_server.handle_message(msg)
                if resp is None:
                    await self._write_response(
                        writer, 202, "Accepted", "application/json", b"", extra_headers=extra_headers
                    )
                    return

                accept = headers.get("accept", "")
                encoded = json.dumps(resp)
                if "text/event-stream" in accept:
                    sse = f"event: message\ndata: {encoded}\n\n".encode("utf-8")
                    await self._write_response(
                        writer, 200, "OK", "text/event-stream", sse, extra_headers=extra_headers
                    )
                else:
                    await self._write_response(
                        writer,
                        200,
                        "OK",
                        "application/json",
                        encoded.encode("utf-8"),
                        extra_headers=extra_headers,
                    )
                return

            await self._write_response(
                writer, 404, "Not Found", "application/json", b'{"error":"Not Found"}'
            )
        except Exception as exc:
            err = json.dumps({"error": str(exc)}).encode("utf-8")
            try:
                await self._write_response(writer, 500, "Internal Server Error", "application/json", err)
            except Exception:
                pass
        finally:
            writer.close()
            try:
                await writer.wait_closed()
            except Exception:
                pass
