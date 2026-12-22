"""Tests for Psycursis v7.2.0: isolated tab schema, GET /stream index & image format streaming."""

from __future__ import annotations

import asyncio
import base64

from psycursis.backends.mock import MockMultiCursorBackend
from psycursis.coordinator import MultiCursorCoordinator
from psycursis.http_transport import StreamableHttpMcpServer
from psycursis.mcp_server import MultiCursorMcpServer, validate_tool_arguments
from psycursis.vision import encode_rgb_png
from tests._http_helpers import http_json, http_raw

_MINIMAL_JPEG = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00\xff\xd9"


def _png_bytes() -> bytes:
    return encode_rgb_png(bytes((34, 211, 238)) * (16 * 16), 16, 16)


def _jpeg_bytes() -> bytes:
    return _MINIMAL_JPEG


class _FakeStreamCdp:
    def __init__(self) -> None:
        self.png = _png_bytes()
        self.jpeg = _jpeg_bytes()
        self.mode = "hybrid"
        self.cdp_url = "http://127.0.0.1:0"

    def is_available(self) -> bool:
        return True

    async def screenshot(self, fmt: str = "png", quality: int = 80, **_kwargs):
        raw = self.png if fmt == "png" else self.jpeg
        return {"format": fmt, "bytes_len": len(raw), "data_base64": base64.b64encode(raw).decode("ascii")}

    async def close(self) -> None:
        return None


def test_isolated_tab_tool_schemas_validate() -> None:
    assert validate_tool_arguments(
        "cdp_attach_tabs",
        {"isolate_contexts": True, "url": "http://127.0.0.1:8789/", "mode": "hybrid"},
    ) is None
    assert validate_tool_arguments(
        "cdp_new_tab",
        {"url": "http://127.0.0.1:8789/", "isolated": True, "context_id": "ctx-1"},
    ) is None
    err = validate_tool_arguments("cdp_attach_tabs", {"isolate_contexts": "yes"})
    assert err is not None and "boolean" in err


def test_http_stream_index_and_format_headers() -> None:
    fake = _FakeStreamCdp()

    async def _run() -> None:
        coord = MultiCursorCoordinator(primary_backend=MockMultiCursorBackend(), cdp_backend=fake)  # type: ignore[arg-type]
        await coord.init_pool(count=2)
        coord.context_registry.register("ctx-alpha", label="c1", cursor_ids=["c1"], isolated=True)
        mcp = MultiCursorMcpServer(coord)
        srv = StreamableHttpMcpServer(mcp, host="127.0.0.1", port=0)
        host, port = await srv.start()
        try:
            base = f"http://{host}:{port}"

            idx = await asyncio.to_thread(http_json, f"{base}/stream")
            assert idx["ok"] is True
            assert idx["count"] == 2
            c1 = next(c for c in idx["cursors"] if c["cursor_id"] == "c1")
            assert c1["context_id"] == "ctx-alpha"
            assert c1["stream_url"] == "/stream/c1"

            st_jpg, hdr_jpg, body_jpg = await asyncio.to_thread(http_raw, f"{base}/stream/c1?format=jpeg&t=123")
            assert st_jpg == 200
            assert "image/jpeg" in (hdr_jpg.get("content-type") or "")
            assert hdr_jpg.get("cache-control") == "no-store"
            assert body_jpg == fake.jpeg

            st_png, hdr_png, body_png = await asyncio.to_thread(http_raw, f"{base}/stream/c1?format=png")
            assert st_png == 200
            assert "image/png" in (hdr_png.get("content-type") or "")
            assert hdr_png.get("cache-control") == "no-store"
            assert body_png == fake.png
        finally:
            await srv.stop()
            await coord.close_pool()

    asyncio.run(_run())
