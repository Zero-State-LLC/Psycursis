"""Zero-dependency asyncio Streamable HTTP / SSE MCP transport server."""

from __future__ import annotations

import asyncio
import json
from typing import Any

from . import __version__
from .mcp_server import TOOL_DEFINITIONS, MultiCursorMcpServer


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

    async def start(self) -> tuple[str, int]:
        self._sse_stop.clear()
        self._server = await asyncio.start_server(
            self._handle_client, self.host, self.port
        )
        sockets = self._server.sockets or []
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
    ) -> None:
        header = (
            f"HTTP/1.1 {status} {reason}\r\n"
            f"Content-Type: {content_type}\r\n"
            f"Content-Length: {len(body)}\r\n"
            "Cache-Control: no-cache\r\n"
            "Access-Control-Allow-Origin: *\r\n"
            "Access-Control-Allow-Methods: GET, POST, OPTIONS\r\n"
            "Access-Control-Allow-Headers: Content-Type, Accept\r\n"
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

            if method == "GET" and path == "/health":
                coord = self.mcp_server.coordinator
                payload = json.dumps(
                    {
                        "ok": True,
                        "name": "psycursis",
                        "version": __version__,
                        "transport": "streamable-http",
                        "tools": len(TOOL_DEFINITIONS),
                        "sse_subscribers": coord.event_bus.subscriber_count,
                    }
                ).encode("utf-8")
                await self._write_response(writer, 200, "OK", "application/json", payload)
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

                resp = await self.mcp_server.handle_message(msg)
                if resp is None:
                    await self._write_response(writer, 202, "Accepted", "application/json", b"")
                    return

                accept = headers.get("accept", "")
                encoded = json.dumps(resp)
                if "text/event-stream" in accept:
                    sse = f"event: message\ndata: {encoded}\n\n".encode("utf-8")
                    await self._write_response(writer, 200, "OK", "text/event-stream", sse)
                else:
                    await self._write_response(
                        writer, 200, "OK", "application/json", encoded.encode("utf-8")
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
