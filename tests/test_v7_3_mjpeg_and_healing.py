"""Tests for Psycursis v7.3.0: MJPEG streaming, playbook HTTP API, anchor self-healing, DAG pause gate & --serve-decks."""

from __future__ import annotations

import asyncio
import base64
import io
import tempfile
from pathlib import Path

from PIL import Image

from psycursis.backends.mock import MockMultiCursorBackend
from psycursis.cli import start_decks_http_server
from psycursis.coord_qa import CoordinatorQaMixin
from psycursis.coordinator import MultiCursorCoordinator
from psycursis.http_transport import StreamableHttpMcpServer
from psycursis.mcp_server import MultiCursorMcpServer
from psycursis.orbital import PlaybookStore
from tests._http_helpers import http_json, http_raw


def _jpeg_bytes() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (16, 16), (14, 165, 233)).save(buf, format="JPEG")
    return buf.getvalue()


class _FakeMjpegCdp:
    def __init__(self) -> None:
        self.jpeg = _jpeg_bytes()
        self.mode = "hybrid"
        self.cdp_url = "http://127.0.0.1:0"

    def is_available(self) -> bool:
        return True

    async def screenshot(self, fmt: str = "jpeg", quality: int = 68, **_kwargs):
        return {"format": fmt, "bytes_len": len(self.jpeg), "data_base64": base64.b64encode(self.jpeg).decode("ascii")}

    async def move_cursor(self, slot, x, y, **_kwargs):
        slot.x, slot.y = float(x), float(y)
        return {"action": "move", "x": float(x), "y": float(y)}

    async def close(self) -> None:
        return None


def test_coordinator_qa_mixin_mro() -> None:
    assert issubclass(MultiCursorCoordinator, CoordinatorQaMixin)


def test_http_mjpeg_stream_and_playbook_endpoints() -> None:
    fake = _FakeMjpegCdp()

    async def _run() -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            coord = MultiCursorCoordinator(primary_backend=MockMultiCursorBackend(), cdp_backend=fake)  # type: ignore[arg-type]
            coord.playbooks = PlaybookStore(storage_dir=Path(tmpdir))
            coord.playbooks.save("smoke", [{"action": "move", "cursor_id": "c1", "x": 100, "y": 100}], description="smoke")
            await coord.init_pool(count=2)
            mcp = MultiCursorMcpServer(coord)
            srv = StreamableHttpMcpServer(mcp, host="127.0.0.1", port=0)
            host, port = await srv.start()
            try:
                base = f"http://{host}:{port}"
                st, hdrs, body = await asyncio.to_thread(http_raw, f"{base}/stream/c1/mjpeg?fps=15&max_frames=2")
                assert st == 200
                assert "multipart/x-mixed-replace" in (hdrs.get("content-type") or "")
                assert hdrs.get("cache-control") == "no-store"
                assert body.count(b"--psyframe") == 2
                assert body.count(fake.jpeg) == 2

                plist = await asyncio.to_thread(http_json, f"{base}/control/playbooks")
                assert plist["ok"] is True
                assert plist["count"] == 1
                assert plist["playbooks"][0]["name"] == "smoke"

                prun = await asyncio.to_thread(
                    http_json,
                    f"{base}/control/playbook",
                    "POST",
                    {"action": "run", "name": "smoke"},
                )
                assert prun["ok"] is True
                assert prun["result"]["steps_run"] == 1
            finally:
                await srv.stop()
                await coord.close_pool()

    asyncio.run(_run())


def test_reflex_closed_loop_five_anchor_self_healing() -> None:
    from psycursis.singularity import SwarmMemory

    async def _run() -> None:
        with tempfile.TemporaryDirectory() as mem_dir:
            coord = MultiCursorCoordinator(primary_backend=MockMultiCursorBackend())
            coord.memory = SwarmMemory(storage_path=Path(mem_dir) / "memory.json")
            await coord.init_pool(count=1)
            try:
                async def _boom(_spec, _target):
                    raise RuntimeError("stale ref e99999")

                coord._dispatch_action = _boom  # type: ignore[method-assign]
                await coord.reflex_manage(
                    action="compile",
                    name="heal-demo",
                    steps=[
                        {
                            "action": "locate",
                            "cursor_id": "c1",
                            "anchors": {"ref": "e99999", "testid": "submit-btn", "label": "Submit"},
                            "elements": [
                                {"ref": "e42", "testid": "submit-btn", "label": "Submit", "x": 120, "y": 240}
                            ],
                        }
                    ],
                )
                res = await coord.reflex_manage(action="run", name="heal-demo", fallback_to_jev=True)
                assert res["self_healed_steps"] == 1
                assert res["results"][0]["mode"] == "anchor_self_heal"
                assert res["results"][0]["strategy_used"] == "testid"
            finally:
                await coord.close_pool()

    asyncio.run(_run())


def test_swarm_plan_dag_honors_pause_gate() -> None:
    async def _run() -> None:
        coord = MultiCursorCoordinator(primary_backend=MockMultiCursorBackend())
        await coord.init_pool(count=2)
        try:
            coord.set_paused(True)
            res = await coord.swarm_plan_dag(
                nodes=[{"id": "n1", "goal": "step one"}],
                title="Paused DAG",
                execute=True,
                sketch=False,
                pause_wait_s=0.1,
            )
            assert res["paused_stopped"] is True
            assert res["results"] == {}
        finally:
            coord.set_paused(False)
            await coord.close_pool()

    asyncio.run(_run())


def test_start_decks_http_server_serves_examples() -> None:
    httpd, _thread, url = start_decks_http_server(port=0)
    try:
        base = url.rsplit("/", 1)[0]
        st1, _h1, b1 = http_raw(f"{base}/obstacle_course.html")
        st2, _h2, b2 = http_raw(f"{base}/psycursis_chrome.css")
        assert st1 == 200 and b"PSYCURSIS" in b1
        assert st2 == 200 and b"--accent" in b2
    finally:
        httpd.shutdown()
        httpd.server_close()
