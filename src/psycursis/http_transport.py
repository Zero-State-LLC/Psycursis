"""Zero-dependency asyncio Streamable HTTP / SSE MCP transport server."""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import urllib.parse
import uuid
from collections import OrderedDict
from collections.abc import Awaitable

from . import __version__
from ._types import as_float, as_int
from .ag_ui import (
    AG_UI_PROTOCOL_VERSION,
    build_state_snapshot,
    format_ag_ui_sse,
    make_run_finished,
    make_run_started,
    make_state_snapshot,
    translate_bus_event_to_ag_ui,
)
from .hitl_watch import (
    CONTROL_REQUIRED_TOOLS,
    handle_hitl_act,
    handle_hitl_input,
    handle_hitl_telemetry,
    handle_hitl_view,
    handle_hitl_webmcp,
    render_watch_html_bytes,
)
from .http_rooms import collect_platform_metrics, dispatch_platform_http, format_prometheus_metrics
from .http_security import (
    MAX_CONCURRENT_CONNECTIONS,
    MAX_SSE_SUBSCRIBERS,
    cors_origin_for_request,
    format_http_response_head,
    format_stream_head,
    has_json_content_type,
    is_bearer_authorized,
    is_host_allowed,
    is_origin_allowed,
    parse_http_headers,
    split_http_head_lines,
)
from .mcp_schemas import _PROMPT_DEFINITIONS, _RESOURCE_DEFINITIONS, _SUPPORTED_PROTOCOLS
from .mcp_server import MultiCursorMcpServer
from .native_bridge import native_status
from .pawl_bridge import publish_pawl_verdict
from .policy import redact_sensitive_text
from .screencast import LiveFrames, viewport_header

logger = logging.getLogger(__name__)

# Limits for discarding the unread body of a rejected request. They bound what an unauthenticated
# client can cost us, so they are fixed totals per connection, not per read.
_REJECT_DRAIN_MAX_BYTES = 256 * 1024
_REJECT_DRAIN_TIMEOUT_S = 1.0


class StreamableHttpMcpServer:
    """Serves `MultiCursorMcpServer` over HTTP/1.1 (`GET /health`, `GET /events`, `POST /mcp`)."""

    def __init__(
        self,
        mcp_server: MultiCursorMcpServer,
        host: str = "127.0.0.1",
        port: int = 8790,
        allowed_origins: list[str] | tuple[str, ...] | set[str] | None = None,
        auth_token: str | None = None,
        max_body_bytes: int = 16 * 1024 * 1024,
        max_sessions: int = 4096,
        body_read_timeout_s: float = 15.0,
        max_header_lines: int = 128,
    ) -> None:
        self.mcp_server = mcp_server
        self.host = host
        self.port = port
        self.allowed_origins: frozenset[str] = frozenset(
            o.strip().rstrip("/") for o in (allowed_origins or ()) if o and o.strip()
        )
        self.auth_token: str | None = (
            (auth_token.strip() or None) if auth_token is not None else None
        )
        self.max_body_bytes = max(1, int(max_body_bytes))
        self.max_sessions = max(1, int(max_sessions))
        self.body_read_timeout_s = max(0.05, float(body_read_timeout_s))
        self.max_header_lines = max(8, int(max_header_lines))
        self._server: asyncio.AbstractServer | None = None
        self.bound_port: int | None = None
        self._sse_stop = asyncio.Event()
        self._sse_writers: set[asyncio.StreamWriter] = set()
        self._live: dict[object, LiveFrames] = {}  # By CDP backend, so by page.
        self._sessions: OrderedDict[str, None] = OrderedDict()
        self._session_protocols: dict[str, str] = {}
        self._http_requests_total: int = 0
        self._conn_sem = asyncio.Semaphore(MAX_CONCURRENT_CONNECTIONS)

    def _is_origin_allowed(self, origin: str | None) -> bool:
        return is_origin_allowed(origin, self.allowed_origins)

    def _tool_allowed(self, tool_name: str) -> bool:
        return any(str(t.get("name") or "") == tool_name for t in self.mcp_server._tools)

    def _is_authorized(self, headers: dict[str, str]) -> bool:
        return is_bearer_authorized(headers, self.auth_token)

    async def start(self) -> tuple[str, int]:
        self._sse_stop.clear()
        self._server = await asyncio.start_server(self._handle_client, self.host, self.port)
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
            except (OSError, RuntimeError) as exc:
                logger.debug("SSE writer close failed: %s", exc)
        self._sse_writers.clear()
        if self._server is not None:
            self._server.close()
            await self._server.wait_closed()
            self._server = None
            self.bound_port = None
        for live in list(self._live.values()):
            await live.close()
        self._live.clear()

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
        cors_origin: str | None = None,
    ) -> None:
        header = format_http_response_head(
            status, reason, content_type, len(body),
            extra_headers=extra_headers, cors_origin=cors_origin,
        )
        writer.write(header + body)
        await writer.drain()

    async def _stream_events(
        self,
        writer: asyncio.StreamWriter,
        *,
        ag_ui_format: bool = False,
        thread_id: str | None = None,
        run_id: str | None = None,
        oneshot: bool = False,
        command_text: str | None = None,
        cors_origin: str | None = None,
    ) -> None:
        if len(self._sse_writers) >= MAX_SSE_SUBSCRIBERS:
            await self._write_response(
                writer, 503, "Service Unavailable", "application/json",
                b'{"error":"Maximum streaming subscribers reached"}', cors_origin=cors_origin,
            )
            return
        coord = self.mcp_server.coordinator
        bus = coord.event_bus
        queue = bus.subscribe()
        self._sse_writers.add(writer)
        tid = str(thread_id or "psycursis-default")
        rid = str(run_id or uuid.uuid4().hex[:12])
        try:
            writer.write(format_stream_head("text/event-stream", "no-cache", cors_origin, "keep-alive"))
            if ag_ui_format:
                writer.write(format_ag_ui_sse(make_run_started(tid, rid)))
                writer.write(format_ag_ui_sse(make_state_snapshot(build_state_snapshot(coord))))
                await writer.drain()
                if command_text:
                    res = await coord.swarm_command(command_text)
                    ev = bus.publish("swarm_step", {"name": command_text, "result": res})
                    for ag_ev in translate_bus_event_to_ag_ui(ev, thread_id=tid, run_id=rid):
                        writer.write(format_ag_ui_sse(ag_ev))
                    await writer.drain()
                if oneshot:
                    while not queue.empty():
                        ev = queue.get_nowait()
                        for ag_ev in translate_bus_event_to_ag_ui(ev, thread_id=tid, run_id=rid):
                            writer.write(format_ag_ui_sse(ag_ev))
                    writer.write(format_ag_ui_sse(make_run_finished(tid, rid)))
                    await writer.drain()
                    return
                while not self._sse_stop.is_set():
                    try:
                        ev = await asyncio.wait_for(queue.get(), timeout=15.0)
                        for ag_ev in translate_bus_event_to_ag_ui(ev, thread_id=tid, run_id=rid):
                            writer.write(format_ag_ui_sse(ag_ev))
                        await writer.drain()
                    except asyncio.TimeoutError:
                        writer.write(b": keepalive\n\n")
                        await writer.drain()
                writer.write(format_ag_ui_sse(make_run_finished(tid, rid)))
                await writer.drain()
                return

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
        except (ConnectionError, BrokenPipeError, asyncio.CancelledError, OSError) as exc:
            logger.debug("SSE stream closed: %s", exc)
        finally:
            bus.unsubscribe(queue)
            self._sse_writers.discard(writer)

    async def _stream_mjpeg(
        self,
        writer: asyncio.StreamWriter,
        cursor_id: str,
        fps: float = 5.0,
        max_frames: int = 0,
        cors_origin: str | None = None,
    ) -> None:
        if len(self._sse_writers) >= MAX_SSE_SUBSCRIBERS:
            await self._write_response(
                writer, 503, "Service Unavailable", "application/json",
                b'{"error":"Maximum streaming subscribers reached"}', cors_origin=cors_origin,
            )
            return
        coord = self.mcp_server.coordinator
        clamped_fps = max(1.0, min(15.0, float(fps)))
        interval = 1.0 / clamped_fps
        self._sse_writers.add(writer)
        sent = 0
        try:
            writer.write(format_stream_head("multipart/x-mixed-replace; boundary=psyframe", "no-store", cors_origin, "close"))
            await writer.drain()
            while not self._sse_stop.is_set() and (max_frames <= 0 or sent < max_frames):
                cdp = coord.cdp_pool.backend_for_cursor(cursor_id) or coord.cdp_backend
                if cdp is None or not cdp.is_available():
                    break
                try:
                    shot = await cdp.screenshot(fmt="jpeg", quality=68, hide_overlay=False)
                    b64 = shot.get("data_base64") or shot.get("data")
                    if not b64:
                        break
                    raw = base64.b64decode(b64 if isinstance(b64, (str, bytes)) else b"")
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
                try:
                    await asyncio.wait_for(self._sse_stop.wait(), timeout=interval)
                    break
                except asyncio.TimeoutError as exc:
                    logger.debug("MJPEG stop wait timed out: %s", exc)
        except (ConnectionError, BrokenPipeError, asyncio.CancelledError) as exc:
            logger.debug("MJPEG stream closed: %s", exc)
        finally:
            self._sse_writers.discard(writer)

    def _parse_headers(
        self, lines: list[str]
    ) -> tuple[dict[str, str], int | None, tuple[int, str, bytes] | None]:
        return parse_http_headers(lines, self.max_header_lines)

    async def _read_body(
        self,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
        content_length: int,
        cors_origin: str | None,
    ) -> bytes | None:
        if content_length > self.max_body_bytes:
            await self._write_response(
                writer, 413, "Payload Too Large", "application/json", b'{"error":"Payload Too Large"}',
                cors_origin=cors_origin,
            )
            return None
        if content_length <= 0:
            return b""
        try:
            return await asyncio.wait_for(
                reader.readexactly(content_length), timeout=self.body_read_timeout_s
            )
        except asyncio.TimeoutError:
            await self._write_response(
                writer, 408, "Request Timeout", "application/json",
                b'{"error":"Request body read timeout"}', cors_origin=cors_origin,
            )
            return None
        except asyncio.IncompleteReadError:
            await self._write_response(
                writer, 400, "Bad Request", "application/json",
                b'{"error":"Truncated request body"}', cors_origin=cors_origin,
            )
            return None

    async def _drain_rejected_body(
        self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter, unread: int | None
    ) -> None:
        """Discard the unread body of a request that was already answered, within strict limits.

        Closing a socket while body bytes are unread or still arriving resets the connection, and
        Windows then drops the reply before the client can read it. `unread` is the declared body
        size, or None when the request framing was invalid and the size is unknown.
        """

        async def _discard() -> None:
            limit = _REJECT_DRAIN_MAX_BYTES
            remaining = limit if unread is None else min(unread, limit)
            while remaining > 0:
                chunk = await reader.read(min(remaining, 65536))
                if not chunk:
                    return
                remaining -= len(chunk)
            if unread is None or unread > limit:
                # More is coming than we are willing to read. Stop reading, but leave the socket
                # open until the timeout so the client can pick up the reply before the reset.
                await asyncio.sleep(_REJECT_DRAIN_TIMEOUT_S)

        try:
            # Half-close first: the client sees the end of the reply without waiting for the drain.
            if writer.can_write_eof():
                writer.write_eof()
            await asyncio.wait_for(
                _discard(), timeout=min(_REJECT_DRAIN_TIMEOUT_S, self.body_read_timeout_s)
            )
        except (asyncio.TimeoutError, OSError) as exc:
            logger.debug("Rejected body drain ended: %s", exc)

    async def _handle_health(
        self, writer: asyncio.StreamWriter, headers: dict[str, str], cors_origin: str | None
    ) -> None:
        is_authed = (self.auth_token is None) or self._is_authorized(headers)
        if not is_authed:
            data: dict[str, object] = {"ok": True, "name": "psycursis", "version": __version__, "authenticated": False}
        else:
            coord = self.mcp_server.coordinator
            data = {
                "ok": True, "name": "psycursis", "version": __version__, "authenticated": True,
                "transport": "streamable-http", "tools": len(self.mcp_server._tools),
                "tool_profile": self.mcp_server.tool_profile, "sessions": len(self._sessions),
                "sse_subscribers": coord.event_bus.subscriber_count,
                "paused": bool(getattr(coord, "paused", False)),
                "pending_escalations": len(getattr(coord, "_escalations", {})),
                "wormholes": coord.wormholes.stats(active_cursors=len(coord.slots)),
                "local_fleet": coord.local_fleet.status(),
            }
        await self._write_response(
            writer, 200, "OK", "application/json", json.dumps(data).encode("utf-8"), cors_origin=cors_origin
        )

    async def _handle_root(self, writer: asyncio.StreamWriter, cors_origin: str | None) -> None:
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
                    "GET /", "GET /health", "GET /metrics", "GET /events",
                    "GET /events?format=ag-ui", "POST /ag-ui", "GET /stream",
                    "GET /stream/<cursor_id>", "GET /stream/<cursor_id>/mjpeg",
                    "GET /control/playbooks", "POST /control/pause", "POST /control/resume",
                    "POST /control/escalations", "POST /control/pawl", "POST /control/playbook",
                    "POST /control/view", "POST /mcp",
                ],
                "ag_ui_protocol_version": AG_UI_PROTOCOL_VERSION,
            }
        ).encode("utf-8")
        await self._write_response(writer, 200, "OK", "application/json", payload, cors_origin=cors_origin)

    async def _handle_metrics(self, writer: asyncio.StreamWriter, cors_origin: str | None) -> None:
        coord = self.mcp_server.coordinator
        nst = native_status()
        try:
            playbooks_total = len(coord.playbooks.list_playbooks())
        except Exception:
            playbooks_total = 0
        try:
            raw_ws = coord.watchers.snapshot().get("watchers")
            watchers_active = sum(1 for w in (raw_ws if isinstance(raw_ws, list) else []) if isinstance(w, dict) and w.get("active", True))
        except Exception:
            watchers_active = 0
        try:
            contexts_total = len(ctxs) if isinstance((ctxs := coord.context_registry.list().get("contexts")), list) else 0
        except Exception:
            contexts_total = 0
        try:
            heatmap_snap = coord.heatmap.snapshot()
            heatmap_points = int(hp) if isinstance((hp := heatmap_snap.get("total_points")), (int, float, str)) else (len(hc) if isinstance((hc := heatmap_snap.get("cells")), list) else 0)
        except Exception:
            heatmap_points = 0
        pm = collect_platform_metrics(coord)
        body = format_prometheus_metrics(
            version=__version__, abi_version=str(nst.get("abi_version") or "none"),
            tool_profile=self.mcp_server.tool_profile, active_cursors=len(coord.slots),
            paused=bool(getattr(coord, "paused", False)),
            pending_escalations=len(getattr(coord, "_escalations", {})),
            sse_subscribers=coord.event_bus.subscriber_count, playbooks_total=playbooks_total,
            watchers_active=watchers_active, contexts_total=contexts_total,
            heatmap_points=heatmap_points, http_requests_total=self._http_requests_total,
            pawl_caged=bool(pm["pawl_caged"]), active_seats=as_int(pm["active_seats"]),
            receipts_total=as_int(pm["receipts_total"]), cascade_s0_hits=as_int(pm["cascade_s0_hits"]),
            cascade_s1_hits=as_int(pm["cascade_s1_hits"]), cascade_s2_hits=as_int(pm["cascade_s2_hits"]),
            taint_blocks_total=as_int(pm["taint_blocks_total"]),
            room_takeovers_active=as_int(pm["room_takeovers_active"]),
            foveated_token_ratio=as_float(pm["foveated_token_ratio"]),
            otlp_exported_spans_total=as_int(pm["otlp_exported_spans_total"]),
            otlp_dropped_spans_total=as_int(pm["otlp_dropped_spans_total"]),
        )
        await self._write_response(
            writer, 200, "OK", "text/plain; version=0.0.4; charset=utf-8",
            body, extra_headers={"Cache-Control": "no-store"}, cors_origin=cors_origin,
        )

    async def _handle_stream_list(self, writer: asyncio.StreamWriter, cors_origin: str | None) -> None:
        coord = self.mcp_server.coordinator
        ctx_map: dict[str, str] = {}
        try:
            ctxs = coord.context_registry.list().get("contexts")
            for ctx in (ctxs if isinstance(ctxs, list) else []):
                bids = ctx.get("cursor_ids") if isinstance(ctx, dict) else None
                for bound in (bids if isinstance(bids, list) else []):
                    ctx_map[str(bound)] = str(ctx.get("context_id", ""))
        except (AttributeError, KeyError, TypeError, ValueError, RuntimeError) as exc:
            logger.debug("Stream list context lookup failed: %s", exc)
        cursors = [
            {
                "cursor_id": cid, "label": slot.label, "color": slot.color,
                "cdp_target_id": slot.cdp_target_id, "context_id": ctx_map.get(cid),
                "stream_url": f"/stream/{cid}",
            }
            for cid, slot in coord.slots.items()
        ]
        payload = json.dumps({"ok": True, "version": __version__, "count": len(cursors), "cursors": cursors}).encode("utf-8")
        await self._write_response(writer, 200, "OK", "application/json", payload, cors_origin=cors_origin)

    async def _evict_live(self, cdp: object) -> None:
        live = self._live.pop(cdp, None)
        if live is not None:
            await live.close()

    async def _handle_stream_frame(
        self, writer: asyncio.StreamWriter, path_only: str, query_str: str, cors_origin: str | None
    ) -> None:
        cid = path_only.split("/stream/", 1)[1].strip()
        qs = urllib.parse.parse_qs(query_str)
        fmt = "png" if (qs.get("format", ["jpeg"])[0] or "jpeg").lower() == "png" else "jpeg"
        mime = f"image/{fmt}"
        after_seq: int | None = None
        if fmt == "jpeg" and "after" in qs:
            try:
                after_seq = int(qs["after"][0])
            except ValueError:
                after_seq = None
        coord = self.mcp_server.coordinator
        cdp = coord.cdp_pool.backend_for_cursor(cid) or coord.cdp_backend
        err_msg: str | None = None
        if cdp is not None and cdp.is_available():
            try:
                hdrs, raw = {"Cache-Control": "no-store"}, b""
                if after_seq is not None:
                    if cdp not in self._live or self._live[cdp].ended:
                        self._live = {c: live for c, live in self._live.items() if not live.ended}
                        self._live[cdp] = LiveFrames(cdp)
                    live = self._live[cdp]
                    number, raw = await live.newer_than(after_seq)
                    if not cdp.is_available():
                        await self._evict_live(cdp)
                        raise ConnectionError("The browser tab was closed")
                    hdrs["X-Frame"] = str(number)
                    hdrs.update(viewport_header(cdp, live))
                    if not raw and live.complete and "unchanged" in qs:  # The page stands still.
                        await self._write_response(writer, 204, "No Content", mime, b"", hdrs, cors_origin)
                        return
                if not raw:
                    shot = await cdp.screenshot(fmt=fmt, quality=72, hide_overlay=False)
                    raw = base64.b64decode(b64 if isinstance((b64 := shot.get("data_base64") or shot.get("data")), (str, bytes)) else b"")
                if raw:
                    hdrs.update(viewport_header(cdp, self._live.get(cdp), raw))
                    await self._write_response(writer, 200, "OK", mime, raw, extra_headers=hdrs, cors_origin=cors_origin)
                    return
            except ConnectionError as exc:
                await self._evict_live(cdp)
                err_msg = str(exc)
            except Exception as exc:
                err_msg = str(exc)
        elif cdp is not None:
            await self._evict_live(cdp)
            err_msg = "The browser tab was closed"
        elif after_seq is not None and "unchanged" in qs:
            mock_seq = coord.event_bus._seq + 1
            if after_seq >= mock_seq:
                hdr204 = {"Cache-Control": "no-store", "X-Frame": str(mock_seq), "X-Psycursis-Frame-Seq": str(mock_seq), "X-Psycursis-Viewport": "640x360"}
                await self._write_response(writer, 204, "No Content", mime, b"", extra_headers=hdr204, cors_origin=cors_origin)
                return
        body_obj: dict[str, object] = {"ok": False, "cursor_id": cid, "reason": "no_live_cdp_tab"}
        if err_msg:
            body_obj["error"] = err_msg
        status, reason = (503, "Service Unavailable") if after_seq is not None else (200, "OK")
        await self._write_response(
            writer, status, reason, "application/json", json.dumps(body_obj).encode("utf-8"),
            extra_headers={"Cache-Control": "no-store"}, cors_origin=cors_origin,
        )

    async def _handle_control_json(
        self, writer: asyncio.StreamWriter, coro: Awaitable[object], cors_origin: str | None
    ) -> None:
        res = await coro
        await self._write_response(
            writer, 200, "OK", "application/json", json.dumps(res).encode("utf-8"),
            extra_headers={"Cache-Control": "no-store"}, cors_origin=cors_origin,
        )

    async def _handle_control(
        self, writer: asyncio.StreamWriter, path: str, body: bytes, cors_origin: str | None
    ) -> None:
        coord = self.mcp_server.coordinator
        sub = path.split("/control/", 1)[1].strip()
        try:
            data = json.loads(body.decode("utf-8")) if body else {}
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            err_ctrl = json.dumps({"error": f"Invalid JSON: {exc}"}).encode("utf-8")
            await self._write_response(writer, 400, "Bad Request", "application/json", err_ctrl, cors_origin=cors_origin)
            return
        if not isinstance(data, dict):
            await self._write_response(writer, 400, "Bad Request", "application/json", b'{"error":"Expected JSON object"}', cors_origin=cors_origin)
            return
        required_tool = CONTROL_REQUIRED_TOOLS.get(sub)
        if required_tool and not self._tool_allowed(required_tool):
            msg = json.dumps({"error": f"Forbidden: tool '{required_tool}' is not enabled in profile '{self.mcp_server.tool_profile}'"}).encode("utf-8")
            await self._write_response(writer, 403, "Forbidden", "application/json", msg, cors_origin=cors_origin)
            return
        if sub == "pause":
            res: object = coord.set_paused(True)
        elif sub == "resume":
            res = coord.set_paused(False)
        elif sub == "approve-esc":
            cid = str(data.get("cursor_id") or "")
            decision = str(data.get("decision") or "approve")
            res = await coord.swarm_resume(cursor_id=cid, decision=decision, reason=data.get("reason"))
            coord.event_bus.publish("esc_resolved", {"cursor_id": cid, "decision": decision})
        elif sub == "bubble":
            res = await coord.coop_set_human_bubble(
                x=float(data.get("x", 0.0)), y=float(data.get("y", 0.0)),
                radius=float(data.get("radius", 90.0)), active=bool(data.get("active", True)),
            )
        elif sub == "command":
            res = await coord.swarm_command(str(data.get("text") or "").strip())
        elif sub == "pawl":
            report_raw = data.get("report")
            report: dict[str, object] = report_raw if isinstance(report_raw, dict) else data
            pawl_cid = str(data["cursor_id"]) if data.get("cursor_id") else None
            pawl_pid = int(data["pointer_id"]) if isinstance(data.get("pointer_id"), int) else None
            res = await publish_pawl_verdict(coord, report, cursor_id=pawl_cid, pointer_id=pawl_pid)
        elif sub == "playbook":
            res = await coord.playbook_manage(
                action=str(data.get("action") or "list"), name=data.get("name"),
                params=data.get("params"), fallback_to_jev=bool(data.get("fallback_to_jev", True)),
            )
        elif sub == "input":
            res = await handle_hitl_input(coord, data)
        elif sub == "act":
            res = await handle_hitl_act(coord, data)
        elif sub == "webmcp":
            res = await handle_hitl_webmcp(coord, data, action=str(data.get("action") or "call"))
        elif sub == "view":
            res = await handle_hitl_view(coord, data)
            if not res.get("ok"):
                await self._write_response(writer, 400, "Bad Request", "application/json", json.dumps(res).encode("utf-8"), cors_origin=cors_origin)
                return
        else:
            await self._write_response(writer, 404, "Not Found", "application/json", b'{"error":"Unknown control endpoint"}', cors_origin=cors_origin)
            return
        await self._write_response(
            writer, 200, "OK", "application/json", json.dumps({"ok": True, "result": res}).encode("utf-8"),
            cors_origin=cors_origin,
        )

    async def _handle_ag_ui(
        self, writer: asyncio.StreamWriter, body: bytes, cors_origin: str | None
    ) -> None:
        try:
            ag_input = json.loads(body.decode("utf-8")) if body else {}
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            err_ag = json.dumps({"error": f"Invalid JSON: {redact_sensitive_text(str(exc))}"}).encode("utf-8")
            await self._write_response(writer, 400, "Bad Request", "application/json", err_ag, cors_origin=cors_origin)
            return
        if not isinstance(ag_input, dict):
            await self._write_response(
                writer, 400, "Bad Request", "application/json",
                b'{"error":"Expected JSON object RunAgentInput"}', cors_origin=cors_origin,
            )
            return
        fwd_raw = ag_input.get("forwardedProps")
        fwd: dict[str, object] = fwd_raw if isinstance(fwd_raw, dict) else {}
        cmd_text = str(fwd["psycursis_command"]).strip() if fwd.get("psycursis_command") else None
        if cmd_text and not self._tool_allowed("swarm_command"):
            msg = json.dumps({"error": f"Forbidden: tool 'swarm_command' is not enabled in profile '{self.mcp_server.tool_profile}'"}).encode("utf-8")
            await self._write_response(writer, 403, "Forbidden", "application/json", msg, cors_origin=cors_origin)
            return
        oneshot = bool(ag_input.get("oneshot", False) or fwd.get("oneshot", False))
        await self._stream_events(
            writer, ag_ui_format=True,
            thread_id=str(ag_input.get("threadId") or "psycursis-default"),
            run_id=str(ag_input.get("runId") or uuid.uuid4().hex[:12]),
            oneshot=oneshot, command_text=cmd_text, cors_origin=cors_origin,
        )

    async def _reject_bad_protocol(
        self, writer: asyncio.StreamWriter, req_proto: str, cors_origin: str | None
    ) -> bool:
        if not (req_proto and req_proto not in _SUPPORTED_PROTOCOLS):
            return False
        err_proto = json.dumps(
            {
                "jsonrpc": "2.0", "id": None,
                "error": {"code": -32600, "message": f"Unsupported Mcp-Protocol-Version: {req_proto}"},
            }
        ).encode("utf-8")
        await self._write_response(writer, 400, "Bad Request", "application/json", err_proto, cors_origin=cors_origin)
        return True

    async def _handle_mcp_delete(
        self, writer: asyncio.StreamWriter, headers: dict[str, str], cors_origin: str | None
    ) -> None:
        if await self._reject_bad_protocol(writer, headers.get("mcp-protocol-version", "").strip(), cors_origin):
            return
        sid = headers.get("mcp-session-id", "").strip()
        if sid:
            self._sessions.pop(sid, None)
            self._session_protocols.pop(sid, None)
        payload = json.dumps({"closed": True, "session_id": sid or None}).encode("utf-8")
        await self._write_response(writer, 200, "OK", "application/json", payload, cors_origin=cors_origin)

    async def _handle_mcp_post(
        self, writer: asyncio.StreamWriter, headers: dict[str, str], body: bytes, cors_origin: str | None
    ) -> None:
        req_proto = headers.get("mcp-protocol-version", "").strip()
        if await self._reject_bad_protocol(writer, req_proto, cors_origin):
            return
        try:
            msg_raw: object = json.loads(body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            err = json.dumps(
                {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": f"Parse error: {exc}"}}
            ).encode("utf-8")
            await self._write_response(writer, 400, "Bad Request", "application/json", err, cors_origin=cors_origin)
            return
        if not isinstance(msg_raw, dict):
            err = json.dumps(
                {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "Invalid Request: expected JSON object"}}
            ).encode("utf-8")
            await self._write_response(writer, 400, "Bad Request", "application/json", err, cors_origin=cors_origin)
            return

        extra_headers: dict[str, str] = {}
        req_sid = headers.get("mcp-session-id", "").strip()
        is_initialize = msg_raw.get("method") == "initialize"
        sid = ""
        if is_initialize:
            sid = uuid.uuid4().hex
            while len(self._sessions) >= self.max_sessions:
                evicted, _ = self._sessions.popitem(last=False)
                self._session_protocols.pop(evicted, None)
            self._sessions[sid] = None
            extra_headers["Mcp-Session-Id"] = sid
        elif req_sid and req_sid in self._sessions:
            self._sessions.move_to_end(req_sid)
            extra_headers["Mcp-Session-Id"] = req_sid
        elif req_sid:
            err = json.dumps({"error": "Unknown or closed Mcp-Session-Id"}).encode("utf-8")
            await self._write_response(writer, 404, "Not Found", "application/json", err, cors_origin=cors_origin)
            return

        resp = await self.mcp_server.handle_message(msg_raw)
        if is_initialize:
            negotiated = _SUPPORTED_PROTOCOLS[-1]
            result_obj = resp.get("result") if isinstance(resp, dict) else None
            if isinstance(result_obj, dict) and isinstance(result_obj.get("protocolVersion"), str):
                negotiated = result_obj["protocolVersion"]
            self._session_protocols[sid] = negotiated
            extra_headers["Mcp-Protocol-Version"] = negotiated
        else:
            extra_headers["Mcp-Protocol-Version"] = (
                req_proto or self._session_protocols.get(req_sid) or _SUPPORTED_PROTOCOLS[-1]
            )

        if resp is None:
            await self._write_response(
                writer, 202, "Accepted", "application/json", b"",
                extra_headers=extra_headers, cors_origin=cors_origin,
            )
            return
        encoded = json.dumps(resp)
        if "text/event-stream" in headers.get("accept", ""):
            await self._write_response(
                writer, 200, "OK", "text/event-stream",
                f"event: message\ndata: {encoded}\n\n".encode("utf-8"),
                extra_headers=extra_headers, cors_origin=cors_origin,
            )
        else:
            await self._write_response(
                writer, 200, "OK", "application/json", encoded.encode("utf-8"),
                extra_headers=extra_headers, cors_origin=cors_origin,
            )

    async def _handle_mjpeg_request(
        self, writer: asyncio.StreamWriter, path_only: str, query_str: str, cors_origin: str | None
    ) -> None:
        cid = path_only.split("/stream/", 1)[1][: -len("/mjpeg")].strip("/")
        qs = urllib.parse.parse_qs(query_str)
        try:
            fps = float(qs.get("fps", ["5"])[0])
        except ValueError:
            fps = 5.0
        try:
            max_frames = int(qs.get("max_frames", ["0"])[0])
        except ValueError:
            max_frames = 0
        await self._stream_mjpeg(
            writer, cid, fps=fps, max_frames=max(0, max_frames), cors_origin=cors_origin
        )

    async def _handle_events_sse(
        self, writer: asyncio.StreamWriter, query_str: str, cors_origin: str | None
    ) -> None:
        qs_ev = urllib.parse.parse_qs(query_str)
        req_fmt = (qs_ev.get("format", [""])[0] or "").lower()
        oneshot = (qs_ev.get("oneshot", [""])[0] or "").lower() in {"1", "true", "yes"}
        await self._stream_events(
            writer,
            ag_ui_format=req_fmt in {"ag-ui", "agui"},
            thread_id=qs_ev.get("threadId", [None])[0],
            run_id=qs_ev.get("runId", [None])[0],
            oneshot=oneshot,
            cors_origin=cors_origin,
        )

    async def _handle_control_playbooks(self, writer: asyncio.StreamWriter, cors_origin: str | None) -> None:
        items = self.mcp_server.coordinator.playbooks.list_playbooks()
        payload = json.dumps({"ok": True, "count": len(items), "playbooks": items}).encode("utf-8")
        await self._write_response(writer, 200, "OK", "application/json", payload, cors_origin=cors_origin)

    async def _handle_events_recent(self, writer: asyncio.StreamWriter, cors_origin: str | None) -> None:
        coord = self.mcp_server.coordinator
        payload = json.dumps(
            {
                "ok": True, "version": __version__, "events": coord.event_bus.recent(60),
                "sketch": coord.sketch_board.snapshot(), "heatmap": coord.heatmap.snapshot(),
            }
        ).encode("utf-8")
        await self._write_response(writer, 200, "OK", "application/json", payload, cors_origin=cors_origin)

    async def _handle_watch_page(self, writer: asyncio.StreamWriter, cors_origin: str | None) -> None:
        cids = list(self.mcp_server.coordinator.slots.keys()) or ["c1"]
        html = render_watch_html_bytes(tuple(cids), auth_required=self.auth_token is not None)
        await self._write_response(
            writer, 200, "OK", "text/html; charset=utf-8", html,
            extra_headers={
                "Cache-Control": "no-store",
                "X-Frame-Options": "DENY",
                "Content-Security-Policy": "frame-ancestors 'none'",
            },
            cors_origin=cors_origin,
        )

    async def _route_request(
        self,
        method: str,
        raw_path: str,
        headers: dict[str, str],
        body: bytes,
        writer: asyncio.StreamWriter,
        cors_origin: str | None,
    ) -> None:
        path_only, _qsep, query_str = raw_path.partition("?")
        exact = {
            ("GET", "/"): lambda: self._handle_root(writer, cors_origin),
            ("GET", "/watch"): lambda: self._handle_watch_page(writer, cors_origin),
            ("GET", "/metrics"): lambda: self._handle_metrics(writer, cors_origin),
            ("GET", "/stream"): lambda: self._handle_stream_list(writer, cors_origin),
            ("GET", "/control/playbooks"): lambda: self._handle_control_playbooks(writer, cors_origin),
            ("GET", "/control/telemetry"): lambda: self._handle_control_json(writer, handle_hitl_telemetry(self.mcp_server.coordinator), cors_origin),
            ("GET", "/control/webmcp"): lambda: self._handle_control_json(writer, handle_hitl_webmcp(self.mcp_server.coordinator, action="list"), cors_origin),
            ("GET", "/events/recent"): lambda: self._handle_events_recent(writer, cors_origin),
            ("GET", "/events"): lambda: self._handle_events_sse(writer, query_str, cors_origin),
            ("POST", "/ag-ui"): lambda: self._handle_ag_ui(writer, body, cors_origin),
            ("DELETE", "/mcp"): lambda: self._handle_mcp_delete(writer, headers, cors_origin),
            ("POST", "/mcp"): lambda: self._handle_mcp_post(writer, headers, body, cors_origin),
        }
        if method == "GET" and path_only == "/control/webmcp" and not self._tool_allowed("cdp_snapshot"):
            msg = json.dumps({"error": f"Forbidden: tool 'cdp_snapshot' is not enabled in profile '{self.mcp_server.tool_profile}'"}).encode("utf-8")
            await self._write_response(writer, 403, "Forbidden", "application/json", msg, cors_origin=cors_origin)
            return
        platform_res = dispatch_platform_http(self.mcp_server.coordinator, method, path_only, body, tool_allowed=self._tool_allowed, query_str=query_str)
        if platform_res is not None:
            st_p, rsn_p, payload_p = platform_res
            await self._write_response(
                writer, st_p, rsn_p, "application/json", json.dumps(payload_p).encode("utf-8"),
                extra_headers={"Cache-Control": "no-store"}, cors_origin=cors_origin,
            )
            return
        handler = exact.get((method, path_only))
        if handler is not None:
            await handler()
        elif method == "GET" and path_only.startswith("/stream/") and path_only.endswith("/mjpeg"):
            await self._handle_mjpeg_request(writer, path_only, query_str, cors_origin)
        elif method == "GET" and path_only.startswith("/stream/"):
            await self._handle_stream_frame(writer, path_only, query_str, cors_origin)
        elif method == "POST" and path_only.startswith("/control/"):
            await self._handle_control(writer, path_only, body, cors_origin)
        else:
            await self._write_response(
                writer, 404, "Not Found", "application/json", b'{"error":"Not Found"}', cors_origin=cors_origin
            )

    async def _handle_client(
        self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        async with self._conn_sem:
            await self._serve_client(reader, writer)

    async def _serve_client(
        self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        try:
            header_bytes = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), timeout=10.0)
        except Exception:
            writer.close()
            return

        resp_cors_origin: str | None = None
        unread: int | None = None  # Body bytes still owed by the client; None = size unknown.
        try:
            lines = split_http_head_lines(header_bytes)
            if lines is None or not lines:
                await self._write_response(writer, 400, "Bad Request", "application/json", b'{"error":"Malformed HTTP headers"}')
                return
            req_parts = lines[0].split(" ")
            if len(req_parts) < 2:
                await self._write_response(writer, 400, "Bad Request", "text/plain", b"Bad Request")
                return
            method, raw_path = req_parts[0].upper(), req_parts[1]
            self._http_requests_total += 1
            path = raw_path.split("?", 1)[0]

            headers, content_length_val, hdr_err = self._parse_headers(lines[1:])
            if hdr_err is not None:
                st, rsn, msg = hdr_err
                await self._write_response(writer, st, rsn, "application/json", msg, cors_origin=None)
                return
            unread = content_length_val or 0

            if "host" in headers and not is_host_allowed(headers.get("host"), self.host, allowed_origins=self.allowed_origins):
                err_host = json.dumps({"error": "Forbidden host"}).encode("utf-8")
                await self._write_response(writer, 400, "Bad Request", "application/json", err_host, cors_origin=None)
                return

            has_origin = "origin" in headers
            origin = headers.get("origin")
            if has_origin and not self._is_origin_allowed(origin):
                err_origin = json.dumps({"error": "Forbidden origin", "origin": redact_sensitive_text(origin or "")}).encode("utf-8")
                await self._write_response(writer, 403, "Forbidden", "application/json", err_origin, cors_origin=None)
                return

            is_public_health = method == "GET" and path == "/health" and self.auth_token is None
            resp_cors_origin = cors_origin_for_request(
                origin if has_origin else None,
                method=method,
                auth_required=(self.auth_token is not None) and not is_public_health,
            )
            if method == "OPTIONS":
                await self._write_response(writer, 204, "No Content", "text/plain", b"", cors_origin=resp_cors_origin)
                return
            if method == "GET" and path == "/health":
                await self._handle_health(writer, headers, resp_cors_origin)
                return
            if self.auth_token is not None and not self._is_authorized(headers):
                await self._write_response(writer, 401, "Unauthorized", "application/json", b'{"error":"Unauthorized"}', extra_headers={"WWW-Authenticate": "Bearer"}, cors_origin=resp_cors_origin)
                return
            if has_origin and method == "POST" and not has_json_content_type(headers):
                await self._write_response(
                    writer, 415, "Unsupported Media Type", "application/json",
                    b'{"error":"Content-Type: application/json required"}', cors_origin=resp_cors_origin,
                )
                return

            if unread <= self.max_body_bytes:
                unread = 0  # `_read_body` consumes it, under its own `body_read_timeout_s`.
            body = await self._read_body(reader, writer, content_length_val or 0, resp_cors_origin)
            if body is None:
                return
            await self._route_request(method, raw_path, headers, body, writer, resp_cors_origin)
        except Exception as exc:
            err = json.dumps({"error": redact_sensitive_text(str(exc))}).encode("utf-8")
            try:
                await self._write_response(writer, 500, "Internal Server Error", "application/json", err, cors_origin=resp_cors_origin)
            except (OSError, ConnectionError, RuntimeError, TimeoutError) as exc2:
                logger.debug("500 response write failed: %s", exc2)
        finally:
            try:
                if unread != 0:
                    await self._drain_rejected_body(reader, writer, unread)
            finally:
                writer.close()
                try:
                    await writer.wait_closed()
                except (OSError, ConnectionError, RuntimeError, TimeoutError) as exc:
                    logger.debug("Client writer wait_closed failed: %s", exc)
