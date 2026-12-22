"""Offline unit tests for the NOCA Lite backend, Hermes integration, and Rust vision wiring.

Strictly stdlib + psycursis (zero external imaging or proxy helpers).
"""

from __future__ import annotations

import asyncio
import base64
import json
import stat
from pathlib import Path
from typing import Any

import pytest

from psycursis.backends.noca_lite import (
    MAX_BATCH_ACTIONS,
    NocaLiteBackend,
    discover_noca_cli,
)
from psycursis.capabilities import detect_capabilities
from psycursis.cli import build_parser
from psycursis.coordinator import MultiCursorCoordinator
from psycursis.harness import SUPPORTED_CLIENTS, render_client_config
from psycursis.models import BackendTier, CursorSlot, TargetWindow
from psycursis.vision import encode_rgb_png


def _solid_rgb_png(width: int, height: int, rgb: tuple[int, int, int]) -> bytes:
    r, g, b = rgb
    return encode_rgb_png(bytes([r, g, b]) * (width * height), width, height)


def _slot() -> CursorSlot:
    return CursorSlot(cursor_id="c1", index=0, session_name="psycursis-c1", color="#E53935", label="AI-01")


def _target() -> TargetWindow:
    return TargetWindow()


class _FakeNocaRunner:
    """Deterministic in-memory runner simulating `noca` CLI Lite responses."""

    def __init__(self, *, png_sequence: list[bytes] | None = None) -> None:
        self.calls: list[list[str]] = []
        self.session_running = True
        self.view_counter = 0
        self.ax_counter = 0
        self.fail_next_send_stale = False
        self.fail_next_send_http: int | None = None
        self.png_sequence = list(png_sequence) if png_sequence else [_solid_rgb_png(32, 32, (20, 40, 80))]
        self._png_idx = 0

    def __call__(self, cmd: list[str], timeout_s: float) -> tuple[int, str, str]:
        self.calls.append(list(cmd))
        assert timeout_s > 0
        args = cmd[1:]

        if args[:3] == ["task", "session", "status"]:
            if self.session_running:
                return 0, json.dumps({"status": "running", "session_id": "sess-1"}), ""
            return 1, "", "noca-agent: no_running_session: no active Lite session"

        if args[:3] == ["task", "session", "start"]:
            self.session_running = True
            return 0, json.dumps({"status": "running", "session_id": "sess-new"}), ""

        if args[:3] == ["task", "session", "terminate"]:
            self.session_running = False
            return 0, json.dumps({"status": "succeeded"}), ""

        if args[:2] == ["task", "view"]:
            self.view_counter += 1
            png = self.png_sequence[min(self._png_idx, len(self.png_sequence) - 1)]
            self._png_idx += 1
            return (
                0,
                json.dumps(
                    {
                        "state_id": f"vis-{self.view_counter}",
                        "width": 32,
                        "height": 32,
                        "path": "/tmp/shot.png",
                        "screenshot": base64.b64encode(png).decode("ascii"),
                    }
                ),
                "",
            )

        if args[:2] == ["task", "send"]:
            path = args[args.index("--path") + 1]
            payload: dict[str, Any] = {}
            if "--json" in args:
                payload = json.loads(args[args.index("--json") + 1])

            if path == "/accessibility/snapshot":
                self.ax_counter += 1
                return (
                    0,
                    json.dumps(
                        {
                            "status_code": 200,
                            "body": {
                                "data": {
                                    "state": {
                                        "header": {"state_id": f"ax-{self.ax_counter}"},
                                        "elements": [{"ref": "e1", "role": "button", "name": "OK"}],
                                    }
                                }
                            },
                        }
                    ),
                    "",
                )

            if self.fail_next_send_stale:
                self.fail_next_send_stale = False
                return (
                    0,
                    json.dumps({"status_code": 409, "body": {"error": "state_expired"}}),
                    "",
                )

            if self.fail_next_send_http is not None:
                code = self.fail_next_send_http
                self.fail_next_send_http = None
                return (
                    0,
                    json.dumps({"status_code": code, "body": {"echo": payload}}),
                    "",
                )

            return 0, json.dumps({"status_code": 200, "body": {"ok": True, "echo": payload}}), ""

        return 1, "", f"unexpected command: {cmd}"


def _make_exec_file(path: Path) -> Path:
    path.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return path


def test_discover_noca_cli_priority(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    explicit = _make_exec_file(tmp_path / "explicit-noca")
    env_bin = _make_exec_file(tmp_path / "env-noca")
    monkeypatch.setenv("PSYCURSIS_NOCA_BIN", str(env_bin))

    assert discover_noca_cli(str(explicit)) == str(explicit)
    assert discover_noca_cli(None) == str(env_bin)

    monkeypatch.delenv("PSYCURSIS_NOCA_BIN", raising=False)
    monkeypatch.setattr("shutil.which", lambda _name: None)
    fake_home = tmp_path / "home"
    local_bin = fake_home / ".local" / "bin"
    local_bin.mkdir(parents=True)
    home_noca = _make_exec_file(local_bin / "noca")
    monkeypatch.setattr(Path, "home", lambda: fake_home)
    assert discover_noca_cli(None) == str(home_noca)


def test_start_auto_starts_session_and_optional_close_terminate() -> None:
    async def _run() -> None:
        runner = _FakeNocaRunner()
        runner.session_running = False
        backend = NocaLiteBackend(
            sandbox="lab-lite",
            noca_bin="/usr/bin/noca",
            auto_start_session=True,
            terminate_on_close=True,
            runner=runner,
        )
        assert backend.is_available() is True
        await backend.start()
        assert runner.calls[0][1:] == ["task", "session", "status", "lab-lite"]
        assert runner.calls[1][1:] == ["task", "session", "start", "lab-lite"]

        await backend.close()
        assert runner.calls[-1][1:] == ["task", "session", "terminate", "lab-lite", "--status", "succeeded"]

        # When auto_start_session is False, missing session fails cleanly.
        runner2 = _FakeNocaRunner()
        runner2.session_running = False
        strict = NocaLiteBackend(
            sandbox="lab-lite",
            noca_bin="/usr/bin/noca",
            auto_start_session=False,
            runner=runner2,
        )
        with pytest.raises(RuntimeError, match="No running NOCA Lite session"):
            await strict.start()

    asyncio.run(_run())


def test_state_caching_and_stale_retry() -> None:
    async def _run() -> None:
        runner = _FakeNocaRunner()
        backend = NocaLiteBackend(sandbox="my-lite", noca_bin="noca", state_ttl_s=25.0, runner=runner)

        r1 = await backend.click(_slot(), _target(), x=10.4, y=20.6)
        r2 = await backend.click(_slot(), _target(), x=30, y=40, button="right", clicks=2)
        assert r1["state_id"] == "vis-1"
        assert r2["state_id"] == "vis-1"
        assert runner.view_counter == 1

        # Trigger state_expired -> auto-refresh once and retry.
        runner.fail_next_send_stale = True
        r3 = await backend.click(_slot(), _target(), x=50, y=60)
        assert r3["state_id"] == "vis-2"
        assert runner.view_counter == 2

        # AX ref click uses its own AX snapshot state_id.
        r4 = await backend.click(_slot(), _target(), element_token="e1")
        assert r4["mode"] == "ax"
        assert r4["state_id"] == "ax-1"

        # AX stale retry refreshes AX snapshot, not visual view.
        runner.fail_next_send_stale = True
        r5 = await backend.click(_slot(), _target(), element_token="e1")
        assert r5["state_id"] == "ax-2"
        assert runner.view_counter == 2

    asyncio.run(_run())


def test_move_drag_scroll_and_window_state() -> None:
    async def _run() -> None:
        runner = _FakeNocaRunner()
        backend = NocaLiteBackend(sandbox="my-lite", noca_bin="noca", runner=runner)

        mv = await backend.move_cursor(_slot(), _target(), x=12, y=34)
        assert mv["action"] == "move"
        mv_cmd = runner.calls[-1]
        assert mv_cmd[mv_cmd.index("--path") + 1] == "/mouse/moveTo"
        mv_body = json.loads(mv_cmd[mv_cmd.index("--json") + 1])
        assert mv_body["target"] == {"point": {"space": "capture_px", "x": 12, "y": 34}}

        dr = await backend.drag(_slot(), _target(), from_x=1, from_y=2, to_x=30, to_y=40, button="right")
        assert dr["action"] == "drag"
        dr_cmd = runner.calls[-1]
        assert dr_cmd[dr_cmd.index("--path") + 1] == "/mouse/drag"
        dr_body = json.loads(dr_cmd[dr_cmd.index("--json") + 1])
        assert dr_body["from"] == {"point": {"space": "capture_px", "x": 1, "y": 2}}
        assert dr_body["to"] == {"point": {"space": "capture_px", "x": 30, "y": 40}}
        assert dr_body["button"] == "right"

        s_down = await backend.scroll(_slot(), _target(), 10, 10, dx=0, dy=4.2)
        s_up = await backend.scroll(_slot(), _target(), 10, 10, dx=0, dy=-3)
        s_right = await backend.scroll(_slot(), _target(), 10, 10, dx=5, dy=1)
        s_left = await backend.scroll(_slot(), _target(), 10, 10, dx=-7, dy=0)
        assert (s_down["direction"], s_down["amount"]) == ("down", 4)
        assert (s_up["direction"], s_up["amount"]) == ("up", 3)
        assert (s_right["direction"], s_right["amount"]) == ("right", 5)
        assert (s_left["direction"], s_left["amount"]) == ("left", 7)

        ws_plain = await backend.get_window_state(_slot(), _target(), include_screenshot=False)
        assert ws_plain["state_id"].startswith("ax-")
        assert "screenshot_png_b64" not in ws_plain

        ws_img = await backend.get_window_state(_slot(), _target(), include_screenshot=True)
        assert ws_img["screenshot_bytes"] > 0
        assert base64.b64decode(ws_img["screenshot_png_b64"]).startswith(b"\x89PNG")

    asyncio.run(_run())


def test_type_text_never_leaks_raw_text() -> None:
    async def _run() -> None:
        secret = "sk-SUPER_SECRET_TOKEN_1234567890"
        runner = _FakeNocaRunner()
        backend = NocaLiteBackend(sandbox="my-lite", noca_bin="noca", runner=runner)

        res = await backend.type_text(_slot(), _target(), secret)
        assert res["typed_chars"] == len(secret)
        assert res["redacted"] is True
        assert secret not in json.dumps(res)

        runner.fail_next_send_http = 500
        with pytest.raises(RuntimeError) as exc_info:
            await backend.type_text(_slot(), _target(), secret)
        assert secret not in str(exc_info.value)
        assert "redacted" in str(exc_info.value).lower()

    asyncio.run(_run())


def test_batch_actions_chunking_and_homogeneous_validation() -> None:
    async def _run() -> None:
        runner = _FakeNocaRunner()
        backend = NocaLiteBackend(sandbox="my-lite", noca_bin="noca", runner=runner)

        visual_actions = [
            {"action": "click", "target": {"point": {"space": "capture_px", "x": i, "y": i}}}
            for i in range(45)
        ]
        res = await backend.batch_actions(visual_actions, mode="visual")
        assert res["total_actions"] == 45
        assert res["chunks"] == 3
        assert [r["count"] for r in res["results"]] == [MAX_BATCH_ACTIONS, MAX_BATCH_ACTIONS, 5]

        # Reject mixed AX ref inside visual batch
        with pytest.raises(ValueError, match="homogeneous"):
            await backend.batch_actions([{"action": "click", "target": {"ref": "e1"}}], mode="visual")

        # Reject visual coordinate inside AX batch
        with pytest.raises(ValueError, match="homogeneous"):
            await backend.batch_actions(
                [{"action": "click", "target": {"point": {"space": "capture_px", "x": 1, "y": 2}}}],
                mode="ax",
            )

    asyncio.run(_run())


def test_noca_png_flows_into_rust_vision_kernels() -> None:
    async def _run() -> None:
        frame_a = _solid_rgb_png(32, 32, (10, 20, 30))
        frame_b = _solid_rgb_png(32, 32, (230, 50, 40))
        runner = _FakeNocaRunner(png_sequence=[frame_a, frame_b, frame_a, frame_b])
        backend = NocaLiteBackend(sandbox="my-lite", noca_bin="noca", runner=runner)
        coord = MultiCursorCoordinator(primary_backend=backend)
        try:
            diff = await coord.vision_diff_hotspots(delay_ms=20, threshold=16, cell_size=8)
            assert diff["width"] == 32
            assert diff["height"] == 32
            assert diff["hotspot_count"] > 0

            ssim = await coord.vision_ssim_diff()
            assert ssim["width"] == 32
            assert ssim["height"] == 32
            assert ssim["ssim"] < 0.99
        finally:
            await coord.close_pool()

    asyncio.run(_run())


def test_cli_harness_and_capabilities_integration() -> None:
    parser = build_parser()
    args = parser.parse_args(
        ["--backend", "noca-lite", "--noca-sandbox", "my-lite", "--noca-bin", "/opt/noca", "--auto-connect"]
    )
    assert args.backend == "noca-lite"
    assert args.noca_sandbox == "my-lite"
    assert args.noca_bin == "/opt/noca"
    assert args.auto_connect is True

    assert "hermes-noca" in SUPPORTED_CLIENTS
    cfg = render_client_config(
        "hermes-noca",
        noca_sandbox="demo-lite",
        tool_profile="browser",
        python_exe="/usr/bin/python3",
    )
    assert "mcp_servers:" in cfg
    assert "--command" in cfg
    assert "--args" in cfg
    assert '"noca-lite"' in cfg
    assert '"demo-lite"' in cfg
    assert '"--auto-connect"' in cfg
    assert '"--preset"' in cfg
    assert '"turbo"' in cfg
    assert "noca task session start demo-lite" in cfg

    backend = NocaLiteBackend(sandbox="my-lite", noca_bin="noca", runner=_FakeNocaRunner())
    caps = detect_capabilities(backend)
    assert BackendTier.NOCA_LITE.value in caps.available_tiers
    assert any("NOCA Lite" in note for note in caps.notes)


def test_adopts_final_successor_state_and_inline_png() -> None:
    async def _run() -> None:
        succ_png = _solid_rgb_png(16, 12, (90, 180, 220))
        view_calls = 0
        sent_state_ids: list[str] = []

        def runner(cmd: list[str], _timeout: float) -> tuple[int, str, str]:
            nonlocal view_calls
            args = cmd[1:]
            if args[:2] == ["task", "view"]:
                view_calls += 1
                png = _solid_rgb_png(16, 12, (1, 2, 3))
                return (
                    0,
                    json.dumps(
                        {
                            "state_id": "vis-init",
                            "width": 16,
                            "height": 12,
                            "screenshot": base64.b64encode(png).decode("ascii"),
                        }
                    ),
                    "",
                )
            if args[:2] == ["task", "send"]:
                body = json.loads(args[args.index("--json") + 1])
                sent_state_ids.append(body["state_id"])
                return (
                    0,
                    json.dumps(
                        {
                            "status_code": 200,
                            "body": {
                                "data": {
                                    "final_successor": {
                                        "state_id": "vis-succ-1",
                                        "lane": "visual",
                                        "visual": {
                                            "geometry": {"image_width_px": 16, "image_height_px": 12},
                                            "image": {"base64": base64.b64encode(succ_png).decode("ascii")},
                                        },
                                    }
                                }
                            },
                        }
                    ),
                    "",
                )
            return 1, "", f"unexpected: {cmd}"

        backend = NocaLiteBackend(sandbox="my-lite", noca_bin="noca", runner=runner)
        mv = await backend.move_cursor(_slot(), _target(), x=10, y=20)
        assert mv["state_id"] == "vis-succ-1"
        dr = await backend.drag(_slot(), _target(), from_x=10, from_y=20, to_x=30, to_y=40)
        assert dr["state_id"] == "vis-succ-1"
        assert sent_state_ids == ["vis-init", "vis-succ-1"]
        assert view_calls == 1
        assert backend._visual_state is not None
        assert backend._visual_state["screenshot_png"] == succ_png
        assert (backend._visual_state["width"], backend._visual_state["height"]) == (16, 12)

        # Fresh inline successor PNG is reused when max_age_s covers it (0 extra task view calls!)
        reused = await backend.capture_screenshot_png(max_age_s=2.0)
        assert reused == succ_png
        assert view_calls == 1

        # max_age_s=0.0 forces a fresh capture
        fresh = await backend.capture_screenshot_png(max_age_s=0.0)
        assert fresh != succ_png
        assert view_calls == 2

    asyncio.run(_run())


def test_coordinator_batch_coalesces_noca_actions_and_respects_boundaries() -> None:
    async def _run() -> None:
        runner = _FakeNocaRunner()
        backend = NocaLiteBackend(sandbox="my-lite", noca_bin="noca", runner=runner)
        coord = MultiCursorCoordinator(primary_backend=backend)
        try:
            await coord.init_pool(count=4)
            await coord.coop_set_human_bubble(x=200.0, y=200.0, radius=40.0, active=True)

            actions = [
                {"action": "click", "cursor_id": "c1", "x": 200, "y": 200},
                {"action": "click", "cursor_id": "c2", "x": 300, "y": 150},
                {"action": "scroll", "cursor_id": "c3", "x": 320, "y": 160, "dy": 3},
                {"action": "drag", "cursor_id": "c4", "from_x": 10, "from_y": 20, "to_x": 40, "to_y": 50},
                {"action": "click", "cursor_id": "c1", "x": 500, "y": 400},
                # Non-coalescable move breaks the run cleanly
                {"action": "move", "cursor_id": "c2", "x": 100, "y": 100},
                # AX clicks coalesce into their own AX /actions call
                {"action": "click", "cursor_id": "c1", "element_token": "e1"},
                {"action": "click", "cursor_id": "c2", "element_token": "e2"},
            ]
            res = await coord.batch(actions)
            assert res["count"] == len(actions)
            assert res["results"][0]["coalesced"] is True
            assert res["results"][6]["coalesced"] is True

            send_paths = [
                cmd[cmd.index("--path") + 1]
                for cmd in runner.calls
                if cmd[1:3] == ["task", "send"]
            ]
            assert send_paths.count("/actions") == 2
            assert "/mouse/moveTo" in send_paths

            # Verify HumanBubble deflected c1's (200, 200) click before sending to NOCA
            first_actions_cmd = next(
                cmd for cmd in runner.calls if cmd[1:3] == ["task", "send"] and cmd[cmd.index("--path") + 1] == "/actions"
            )
            first_body = json.loads(first_actions_cmd[first_actions_cmd.index("--json") + 1])
            assert len(first_body["actions"]) == 5
            pt0 = first_body["actions"][0]["target"]["point"]
            assert (pt0["x"], pt0["y"]) != (200, 200)
        finally:
            await coord.close_pool()

    asyncio.run(_run())
