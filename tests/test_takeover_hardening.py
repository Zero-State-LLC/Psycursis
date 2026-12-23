"""Regression tests for engineering takeover bugfixes (BUG-001..BUG-009)."""

from __future__ import annotations

import asyncio
import json
import socket
import threading
import time
from pathlib import Path
from typing import Any

import pytest

from psycursis.backends.mock import MockMultiCursorBackend
from psycursis.coordinator import MultiCursorCoordinator
from psycursis.http_transport import StreamableHttpMcpServer
from psycursis.mcp_server import MultiCursorMcpServer


def _raw_exchange(host: str, port: int, request: bytes, timeout: float = 3.0) -> bytes:
    with socket.create_connection((host, port), timeout=timeout) as sock:
        sock.settimeout(timeout)
        sock.sendall(request)
        chunks: list[bytes] = []
        while True:
            try:
                data = sock.recv(4096)
            except TimeoutError:
                break
            if not data:
                break
            chunks.append(data)
    return b"".join(chunks)


def _status_code(raw: bytes) -> int:
    first = raw.split(b"\r\n", 1)[0].decode("latin1")
    parts = first.split(" ")
    return int(parts[1]) if len(parts) >= 2 and parts[1].isdigit() else 0


def test_http_content_length_and_chunked_guards() -> None:
    async def _run() -> None:
        coord = MultiCursorCoordinator(primary_backend=MockMultiCursorBackend())
        mcp = MultiCursorMcpServer(coord)
        srv = StreamableHttpMcpServer(mcp, host="127.0.0.1", port=0, max_body_bytes=64)
        host, port = await srv.start()
        try:
            # Oversized Content-Length -> 413 without reading body
            r = await asyncio.to_thread(
                _raw_exchange,
                host,
                port,
                b"POST /mcp HTTP/1.1\r\nHost: 127.0.0.1\r\nContent-Length: 999\r\n\r\n",
            )
            assert _status_code(r) == 413, r

            # Malformed Content-Length -> 400
            r = await asyncio.to_thread(
                _raw_exchange,
                host,
                port,
                b"POST /mcp HTTP/1.1\r\nHost: 127.0.0.1\r\nContent-Length: abc\r\n\r\n",
            )
            assert _status_code(r) == 400, r

            # Negative Content-Length -> 400
            r = await asyncio.to_thread(
                _raw_exchange,
                host,
                port,
                b"POST /mcp HTTP/1.1\r\nHost: 127.0.0.1\r\nContent-Length: -5\r\n\r\n",
            )
            assert _status_code(r) == 400, r

            # Duplicate conflicting Content-Length -> 400
            r = await asyncio.to_thread(
                _raw_exchange,
                host,
                port,
                b"POST /mcp HTTP/1.1\r\nHost: 127.0.0.1\r\nContent-Length: 2\r\nContent-Length: 4\r\n\r\n{}",
            )
            assert _status_code(r) == 400, r

            # Transfer-Encoding: chunked -> 501
            r = await asyncio.to_thread(
                _raw_exchange,
                host,
                port,
                b"POST /mcp HTTP/1.1\r\nHost: 127.0.0.1\r\nTransfer-Encoding: chunked\r\n\r\n0\r\n\r\n",
            )
            assert _status_code(r) == 501, r
        finally:
            await srv.stop()
            await coord.close_pool()

    asyncio.run(_run())


def test_http_rejects_bad_origin_and_unauth_before_reading_body() -> None:
    async def _run() -> None:
        coord = MultiCursorCoordinator(primary_backend=MockMultiCursorBackend())
        mcp = MultiCursorMcpServer(coord)
        srv = StreamableHttpMcpServer(
            mcp,
            host="127.0.0.1",
            port=0,
            auth_token="secret-xyz",
            max_body_bytes=64,
            body_read_timeout_s=0.5,
        )
        host, port = await srv.start()
        try:
            # Forbidden Origin with oversized Content-Length -> 403 immediately (not 413)
            r = await asyncio.to_thread(
                _raw_exchange,
                host,
                port,
                b"POST /mcp HTTP/1.1\r\nHost: 127.0.0.1\r\nOrigin: https://evil.example\r\nContent-Length: 99999\r\n\r\n",
            )
            assert _status_code(r) == 403, r

            # Missing auth with oversized Content-Length -> 401 immediately (not 413)
            r = await asyncio.to_thread(
                _raw_exchange,
                host,
                port,
                b"POST /mcp HTTP/1.1\r\nHost: 127.0.0.1\r\nContent-Length: 99999\r\n\r\n",
            )
            assert _status_code(r) == 401, r

            # Slow/truncated body read timeout -> 408
            t0 = time.monotonic()
            r = await asyncio.to_thread(
                _raw_exchange,
                host,
                port,
                b"POST /mcp HTTP/1.1\r\nHost: 127.0.0.1\r\nAuthorization: Bearer secret-xyz\r\nContent-Length: 20\r\n\r\n{",
                2.0,
            )
            dt = time.monotonic() - t0
            assert _status_code(r) == 408, r
            assert dt < 1.5
        finally:
            await srv.stop()
            await coord.close_pool()

    asyncio.run(_run())


def test_http_and_mcp_reject_non_dict_and_malformed_json() -> None:
    async def _run() -> None:
        coord = MultiCursorCoordinator(primary_backend=MockMultiCursorBackend())
        mcp = MultiCursorMcpServer(coord)

        # Direct handle_message on non-dict JSON values returns JSON-RPC -32600
        for bad_msg in ([], "hello", 123, None):
            resp = await mcp.handle_message(bad_msg)  # type: ignore[arg-type]
            assert resp is not None
            assert resp["error"]["code"] == -32600

        srv = StreamableHttpMcpServer(mcp, host="127.0.0.1", port=0)
        host, port = await srv.start()
        try:
            for payload in (b"[]", b"123"):
                req = (
                    b"POST /mcp HTTP/1.1\r\nHost: 127.0.0.1\r\nContent-Type: application/json\r\n"
                    + f"Content-Length: {len(payload)}\r\n\r\n".encode("ascii")
                    + payload
                )
                r = await asyncio.to_thread(_raw_exchange, host, port, req)
                assert _status_code(r) == 400, r
                body = json.loads(r.split(b"\r\n\r\n", 1)[1].decode("utf-8"))
                assert body["error"]["code"] == -32600

            # Malformed / non-dict JSON on POST /control/pause -> 400 (not 500)
            for payload in (b"{bad", b"[]"):
                req = (
                    b"POST /control/pause HTTP/1.1\r\nHost: 127.0.0.1\r\nContent-Type: application/json\r\n"
                    + f"Content-Length: {len(payload)}\r\n\r\n".encode("ascii")
                    + payload
                )
                r = await asyncio.to_thread(_raw_exchange, host, port, req)
                assert _status_code(r) == 400, r
        finally:
            await srv.stop()
            await coord.close_pool()

    asyncio.run(_run())


def test_http_session_cap_evicts_oldest() -> None:
    async def _run() -> None:
        coord = MultiCursorCoordinator(primary_backend=MockMultiCursorBackend())
        mcp = MultiCursorMcpServer(coord)
        srv = StreamableHttpMcpServer(mcp, host="127.0.0.1", port=0, max_sessions=3)
        host, port = await srv.start()
        sids: list[str] = []
        try:
            for idx in range(5):
                payload = json.dumps(
                    {"jsonrpc": "2.0", "id": idx, "method": "initialize", "params": {}}
                ).encode("utf-8")
                req = (
                    b"POST /mcp HTTP/1.1\r\nHost: 127.0.0.1\r\nContent-Type: application/json\r\n"
                    + f"Content-Length: {len(payload)}\r\n\r\n".encode("ascii")
                    + payload
                )
                r = await asyncio.to_thread(_raw_exchange, host, port, req)
                assert _status_code(r) == 200
                hdr_block = r.split(b"\r\n\r\n", 1)[0].decode("latin1")
                for line in hdr_block.split("\r\n"):
                    if line.lower().startswith("mcp-session-id:"):
                        sids.append(line.split(":", 1)[1].strip())
            assert len(sids) == 5
            assert len(srv._sessions) == 3
            assert len(srv._session_protocols) == 3
            assert sids[0] not in srv._sessions
            assert sids[1] not in srv._sessions
            assert all(s in srv._sessions for s in sids[2:])
        finally:
            await srv.stop()
            await coord.close_pool()

    asyncio.run(_run())


def test_mjpeg_stream_honors_cors_and_stops_on_sse_stop() -> None:
    class _FakeCdp:
        def is_available(self) -> bool:
            return True

        async def screenshot(self, fmt: str = "jpeg", quality: int = 68, hide_overlay: bool = False) -> dict[str, Any]:
            import base64

            return {"data_base64": base64.b64encode(b"fakejpeg").decode("ascii")}

        async def close(self) -> None:
            return None

    async def _run() -> None:
        coord = MultiCursorCoordinator(primary_backend=MockMultiCursorBackend())
        coord.cdp_backend = _FakeCdp()  # type: ignore[assignment]
        mcp = MultiCursorMcpServer(coord)
        srv = StreamableHttpMcpServer(mcp, host="127.0.0.1", port=0)
        host, port = await srv.start()
        holder: dict[str, bytes] = {}

        def _client() -> None:
            with socket.create_connection((host, port), timeout=3.0) as sock:
                sock.settimeout(3.0)
                sock.sendall(
                    b"GET /stream/c1/mjpeg?fps=5 HTTP/1.1\r\nHost: 127.0.0.1\r\nOrigin: http://localhost:5173\r\n\r\n"
                )
                buf = b""
                while b"--psyframe" not in buf:
                    chunk = sock.recv(4096)
                    if not chunk:
                        break
                    buf += chunk
                holder["head"] = buf
                # Wait briefly for srv.stop() to terminate stream
                while True:
                    try:
                        more = sock.recv(4096)
                        if not more:
                            break
                        buf += more
                    except TimeoutError:
                        break
                holder["all"] = buf

        th = threading.Thread(target=_client, daemon=True)
        th.start()
        await asyncio.sleep(0.15)
        t0 = time.monotonic()
        await srv.stop()
        dt = time.monotonic() - t0
        th.join(timeout=2.0)
        await coord.close_pool()

        hdr_text = holder.get("head", b"").split(b"\r\n\r\n", 1)[0].decode("latin1").lower()
        assert "access-control-allow-origin: http://localhost:5173" in hdr_text, hdr_text
        assert dt < 0.5, f"MJPEG stream did not stop promptly: {dt:.2f}s"

    asyncio.run(_run())


def test_ws_closes_on_bad_handshake_and_bounds_frames() -> None:
    from psycursis.backends.cdp_ws import AsyncWebSocketClient

    async def _run() -> None:
        async def _bad_handler(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
            await reader.readuntil(b"\r\n\r\n")
            writer.write(b"HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\n\r\n")
            await writer.drain()
            writer.close()

        srv = await asyncio.start_server(_bad_handler, "127.0.0.1", 0)
        port = srv.sockets[0].getsockname()[1]
        ws = AsyncWebSocketClient(f"ws://127.0.0.1:{port}/ws", max_frame_bytes=16, connect_timeout_s=2.0)
        try:
            try:
                await ws.connect()
                raise AssertionError("expected RuntimeError on 403 handshake")
            except RuntimeError:
                pass
            assert ws.is_connected is False
        finally:
            srv.close()
            await srv.wait_closed()

        # Frame exceeding max_frame_bytes & MSB-set 64-bit length must raise ValueError
        import struct

        ws2 = AsyncWebSocketClient("ws://127.0.0.1:1/ws", max_frame_bytes=16)
        reader_big = asyncio.StreamReader()
        reader_big.feed_data(bytes([0x81, 32]) + b"a" * 32)
        reader_big.feed_eof()
        ws2._reader = reader_big
        try:
            await ws2.recv_text()
            raise AssertionError("expected ValueError for oversized WS frame")
        except ValueError:
            pass

        ws3 = AsyncWebSocketClient("ws://127.0.0.1:1/ws", max_frame_bytes=16)
        reader_msb = asyncio.StreamReader()
        reader_msb.feed_data(bytes([0x81, 127]) + struct.pack("!Q", 1 << 63))
        reader_msb.feed_eof()
        ws3._reader = reader_msb
        try:
            await ws3.recv_text()
            raise AssertionError("expected ValueError for MSB-set 64-bit WS length")
        except ValueError:
            pass

    asyncio.run(_run())


def test_ag_ui_watch_url_rejects_oversized_and_invalid_chunks() -> None:
    from psycursis.ag_ui import AgUiVisualBridge

    async def _run(chunk_hdr: bytes) -> None:
        async def _handler(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
            await reader.readuntil(b"\r\n\r\n")
            writer.write(
                b"HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\nTransfer-Encoding: chunked\r\n\r\n"
                + chunk_hdr
            )
            await writer.drain()
            writer.close()

        srv = await asyncio.start_server(_handler, "127.0.0.1", 0)
        port = srv.sockets[0].getsockname()[1]
        coord = MultiCursorCoordinator(primary_backend=MockMultiCursorBackend())
        bridge = AgUiVisualBridge(coord)
        try:
            try:
                await bridge.watch_url(
                    f"http://127.0.0.1:{port}/ag-ui",
                    max_chunk_bytes=32,
                    connect_timeout_s=2.0,
                )
                raise AssertionError("expected ValueError for hostile chunked stream")
            except ValueError:
                pass
        finally:
            await coord.close_pool()
            srv.close()
            await srv.wait_closed()

    asyncio.run(_run(b"1000\r\n" + b"x" * 16))
    asyncio.run(_run(b"zzzz\r\n"))


def test_provision_fleet_targets_exact_allocated_node(monkeypatch: Any) -> None:
    async def _run() -> None:
        coord = MultiCursorCoordinator(primary_backend=MockMultiCursorBackend())
        coord.mesh.register_node("n1-sick", "http://127.0.0.1:19101", weight=1, max_browsers=5)
        coord.mesh.register_node("n2-ok", "http://127.0.0.1:19102", weight=1, max_browsers=5)
        raw1 = coord.mesh.get_raw_node("n1-sick")
        assert raw1 is not None
        raw1["healthy"] = False

        sent: list[tuple[str, dict[str, Any]]] = []

        def _fake_post(url: str, payload: dict[str, Any], timeout: float = 8.0, auth_token: str | None = None) -> dict[str, Any]:
            sent.append((url, payload))
            return {"jsonrpc": "2.0", "id": 1, "result": {}}

        import psycursis.mesh as mesh_mod

        monkeypatch.setattr(mesh_mod, "_post_json_rpc", _fake_post)
        res = await coord.fleet_manage(action="provision_fleet", count=4)
        await coord.close_pool()

        assert res["allocation"] == {"n2-ok": 4}
        assert len(sent) == 1
        assert sent[0][0] == "http://127.0.0.1:19102/mcp"
        assert sent[0][1]["params"]["arguments"]["count"] == 4

    asyncio.run(_run())


def test_launch_browser_cdp_excludes_wsl_host_on_auto_select(monkeypatch: Any) -> None:
    import psycursis.browser_launcher as bl

    monkeypatch.setattr(
        bl,
        "discover_browsers",
        lambda: [
            {"name": "Win Chrome", "path": "/mnt/c/chrome.exe", "platform": "wsl_host", "is_snap_stub": False}
        ],
    )
    try:
        bl.launch_browser_cdp(port=0, headless=True)
        raise AssertionError("expected RuntimeError when only wsl_host binary exists")
    except RuntimeError:
        pass


def test_cli_check_capabilities_closes_pool_and_cleans_launched_browser(monkeypatch: Any, tmp_path: Any) -> None:
    import psycursis.cli as cli_mod

    closed = {"pool": 0, "proc": 0}
    prof_dir = tmp_path / "cdp-prof"
    prof_dir.mkdir()

    class _FakeProc:
        def terminate(self) -> None:
            closed["proc"] += 1

    class _FakeCoord:
        async def close_pool(self) -> None:
            closed["pool"] += 1

        def capabilities(self) -> Any:
            class _Caps:
                def to_dict(self) -> dict[str, Any]:
                    return {"parallel_drag_mode": "serialized_fallback"}

            return _Caps()

    monkeypatch.setattr(cli_mod, "_create_coordinator", lambda _args: _FakeCoord())
    monkeypatch.setattr(
        cli_mod,
        "launch_browser_cdp",
        lambda **kwargs: {"process": _FakeProc(), "cdp_url": "http://127.0.0.1:9222", "user_data_dir": str(prof_dir)},
    )
    args = cli_mod.build_parser().parse_args(["--backend", "mock", "--launch-browser", "--check-capabilities"])
    rc = asyncio.run(cli_mod._run_async(args))
    assert rc == 0
    assert closed["pool"] == 1
    assert closed["proc"] == 1
    assert not prof_dir.exists()


def test_cdp_telemetry_buffers_are_bounded() -> None:
    from psycursis.backends.cdp import CdpMultiPointerBackend

    cdp = CdpMultiPointerBackend("http://127.0.0.1:9222", mode="hybrid")
    for i in range(600):
        cdp.console_errors.append({"text": f"e{i}"})
        cdp.network_errors.append({"status": 500, "url": f"http://x/{i}"})
        cdp.dialog_events.append({"type": "alert", "message": f"m{i}"})
    assert len(cdp.console_errors) == 500
    assert len(cdp.network_errors) == 500
    assert len(cdp.dialog_events) == 500
    snap = cdp.get_telemetry(clear=True)
    assert len(snap["console_errors"]) == 500
    assert snap["console_errors"][0]["text"] == "e100"
    assert len(cdp.console_errors) == 0


def test_wormhole_materialize_restricts_dest_dir_to_allowed_roots(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import tempfile

    from psycursis.wormhole import encode_file_artifact, materialize_file_artifact

    allowed_tmp = tmp_path / "allowed_tmp"
    allowed_tmp.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    monkeypatch.setattr(tempfile, "gettempdir", lambda: str(allowed_tmp))
    monkeypatch.delenv("PSYCURSIS_DOWNLOAD_DIR", raising=False)
    monkeypatch.delenv("PSYCURSIS_ALLOWED_ARTIFACT_DIRS", raising=False)

    src_file = allowed_tmp / "src.bin"
    src_file.write_bytes(b"safe-payload")
    art = encode_file_artifact(src_file)

    disallowed = outside / "psy-outside-disallowed"
    with pytest.raises(ValueError, match="allowed"):
        materialize_file_artifact(art, dest_dir=disallowed)
    assert not disallowed.exists()

    escape_link = allowed_tmp / "escape_link"
    escape_link.symlink_to(outside)
    with pytest.raises(ValueError, match="allowed"):
        materialize_file_artifact(art, dest_dir=escape_link / "sub")

    ok_tmp = materialize_file_artifact(art, dest_dir=allowed_tmp / "ok_tmp")
    assert ok_tmp["verified"] is True
    assert Path(ok_tmp["path"]).read_bytes() == b"safe-payload"

    env_root = outside / "psy-allowed-env"
    monkeypatch.setenv("PSYCURSIS_ALLOWED_ARTIFACT_DIRS", str(env_root))
    ok_env = materialize_file_artifact(art, dest_dir=env_root / "sub")
    assert ok_env["verified"] is True
    assert Path(ok_env["path"]).is_relative_to(env_root.resolve())

    monkeypatch.delenv("PSYCURSIS_ALLOWED_ARTIFACT_DIRS", raising=False)
    arg_root = outside / "psy-allowed-arg"
    ok_arg = materialize_file_artifact(art, dest_dir=arg_root / "sub", allowed_roots=[arg_root])
    assert ok_arg["verified"] is True
    assert Path(ok_arg["path"]).is_relative_to(arg_root.resolve())
