"""Zero-Docker Seat Fabric (bwrap overlay, Firecracker/Cloud Hypervisor API) and userspace A/V tests."""

from __future__ import annotations

import ast
import http.server
import json
import os
import re
import socket
import socketserver
import tempfile
import threading
from pathlib import Path

from psycursis.backends.mock import MockMultiCursorBackend
from psycursis.colleague_av import (
    WEBRTC_AV_PIPE_JS,
    AvCmdResult,
    PipeWireUserspaceAvPipe,
    WebRtcBrowserAvPipe,
    chromium_media_flags,
)
from psycursis.colleague_seat import ColleagueRegistry
from psycursis.coordinator import MultiCursorCoordinator
from psycursis.seat_fabric import (
    BwrapOverlaySeatProvider,
    CloudHypervisorApiClient,
    FirecrackerApiClient,
    MicroVmSeatProvider,
    SeatFabric,
    probe_zero_docker_host,
)
from psycursis.seat_fabric_bwrap import BwrapCommandResult, build_bwrap_cmd
from psycursis.seat_fabric_microvm import ApiResponse

REPO_ROOT = Path(__file__).resolve().parent.parent


def _ast_any_count(path: Path) -> int:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    return sum(
        1 for node in ast.walk(tree) if isinstance(node, ast.Name) and node.id == "Any"
    )


def test_bwrap_cmd_builder_and_cow_fork_lineage(tmp_path: Path) -> None:
    cmd = build_bwrap_cmd(
        "alpha",
        ["/bin/sh", "-c", "echo ok"],
        lower_dirs=[tmp_path / "base"],
        upper_dir=tmp_path / "upper",
        work_dir=tmp_path / "work",
        display=":51",
        isolate_net=True,
        egress_proxy_url="http://127.0.0.1:8888",
        include_lib64=True,
    )
    assert cmd[0] == "bwrap"
    assert "--unshare-user" in cmd
    assert "--unshare-pid" in cmd
    assert "--unshare-net" in cmd
    assert "--die-with-parent" in cmd
    assert "--overlay-src" in cmd
    assert "--overlay" in cmd
    assert "DISPLAY" in cmd and ":51" in cmd
    assert "/tmp/.X11-unix/X51" in cmd
    assert "HTTP_PROXY" in cmd and "http://127.0.0.1:8888" in cmd

    calls: list[list[str]] = []
    launched: list[list[str]] = []

    class _FakeProc:
        def __init__(self) -> None:
            self.stopped = False

        def terminate(self) -> None:
            self.stopped = True

        def wait(self, timeout: float = 3.0) -> int:
            return 0

        def kill(self) -> None:
            self.stopped = True

    procs: list[_FakeProc] = []

    def fake_run(argv: object) -> BwrapCommandResult:
        assert isinstance(argv, list)
        calls.append([str(x) for x in argv])
        return BwrapCommandResult(returncode=0, stdout="ok")

    def fake_launch(argv: object) -> _FakeProc:
        assert isinstance(argv, list)
        launched.append([str(x) for x in argv])
        p = _FakeProc()
        procs.append(p)
        return p

    provider = BwrapOverlaySeatProvider(
        tmp_path / "state",
        runner=fake_run,
        process_launcher=fake_launch,
    )
    (provider.base_dir / "seed.txt").write_text("seed", encoding="utf-8")

    fabric = SeatFabric(provider)
    seat_a = fabric.provision_seat("seat-a", spec={"start_xvfb": True})
    assert seat_a.provider == "bwrap-overlay"
    assert seat_a.state == "running"
    assert len(launched) == 1 and launched[0][0] == "Xvfb"

    # Simulate a write in seat-a's upper layer before taking a CoW snapshot.
    upper_a = tmp_path / "state" / "seats" / "seat-a" / "upper"
    (upper_a / "draft.txt").write_text("v1", encoding="utf-8")
    res = provider.exec_in_seat("seat-a", ["/bin/echo", "hi"])
    assert res.returncode == 0
    assert calls[-1][-2:] == ["/bin/echo", "hi"]

    snap = fabric.snapshot_seat("seat-a", "snap-1")
    assert snap.metadata["cow"] is True
    assert snap.metadata["copied_files"] == 1
    assert isinstance(snap.metadata["digest"], str) and len(str(snap.metadata["digest"])) == 64

    seat_b = fabric.fork_seat(snap.snapshot_id, "seat-b")
    seat_c = fabric.fork_seat(snap.snapshot_id, "seat-c")
    assert seat_b.parent_seat_id == "seat-a"
    assert seat_c.parent_seat_id == "seat-a"
    assert seat_b.snapshot_id == "snap-1"

    cmd_b = provider.seat_command("seat-b", ["/bin/true"])
    assert str(tmp_path / "state" / "snapshots" / "snap-1" / "layer") in cmd_b
    assert str(provider.base_dir) in cmd_b

    collapsed = fabric.collapse_fork("seat-b", ["seat-c"])
    assert collapsed["winner_seat_id"] == "seat-b"
    assert collapsed["retired_seat_ids"] == ["seat-c"]
    assert fabric.get_seat("seat-c").state == "retired"
    assert fabric.get_seat("seat-b").state == "running"

    fabric.retire_seat("seat-a")
    assert procs[0].stopped is True


def test_probe_zero_docker_host_honest_reporting() -> None:
    report_full = probe_zero_docker_host(
        which_fn=lambda cmd: f"/usr/bin/{cmd}" if cmd in {"bwrap", "Xvfb", "firecracker", "pw-cli"} else None,
        path_exists=lambda p: p == "/dev/kvm",
        runner=lambda _cmd: BwrapCommandResult(returncode=0, stdout="--overlay-src SRC"),
    )
    assert report_full["docker_required"] is False
    tiers = report_full["tiers_ready"]
    assert isinstance(tiers, list)
    assert "bwrap-overlay" in tiers
    assert "microvm:firecracker" in tiers

    report_empty = probe_zero_docker_host(
        which_fn=lambda _cmd: None,
        path_exists=lambda _p: False,
        runner=lambda _cmd: BwrapCommandResult(returncode=127, stdout=""),
    )
    assert report_empty["tiers_ready"] == []
    av = report_empty["av"]
    assert isinstance(av, dict)
    assert av["webrtc_browser"] is True
    assert av["pipewire_userspace"] is False


def test_firecracker_and_cloud_hypervisor_unix_socket_apis() -> None:
    recorded: list[tuple[str, str, dict[str, object] | None]] = []

    def _run_assertions(
        fc: FirecrackerApiClient,
        ch: CloudHypervisorApiClient,
        fc_provider: MicroVmSeatProvider,
        ch_provider: MicroVmSeatProvider,
    ) -> None:
        fc.configure_and_start(
            "/opt/vmlinux",
            "/opt/rootfs.ext4",
            vcpu_count=2,
            mem_size_mib=1024,
            vsock_guest_cid=4,
            vsock_uds_path="/tmp/fc.vsock",
        )
        fc.create_snapshot("/tmp/fc.vmstate", "/tmp/fc.mem")
        fc.load_snapshot("/tmp/fc.vmstate", "/tmp/fc.mem")
        fc.shutdown()

        ch.create_and_boot({"cpus": {"boot_vcpus": 2, "max_vcpus": 2}})
        ch.create_snapshot("file:///tmp/ch-snap")
        ch.restore_snapshot("file:///tmp/ch-snap")
        ch.shutdown()

        fc_fab = SeatFabric(fc_provider)
        s1 = fc_fab.provision_seat(
            "fc-1",
            spec={"vsock_uds_path": str(Path("seats/overlays/fc1.vsock")), "guest_cid": 5},
        )
        snap = fc_fab.snapshot_seat(s1.seat_id, "fc-snap")
        assert snap.metadata["mem_file_path"] == str(Path("seats/overlays/fc-snap.cow.mem"))
        s2 = fc_fab.fork_seat(snap.snapshot_id, "fc-2")
        assert s2.parent_seat_id == "fc-1"
        fc_fab.retire_seat(s2.seat_id)

        ch_fab = SeatFabric(ch_provider)
        c1 = ch_fab.provision_seat("ch-1")
        csnap = ch_fab.snapshot_seat(c1.seat_id, "ch-snap")
        assert str(csnap.metadata["source_url"]).startswith("file://")
        c2 = ch_fab.fork_seat(csnap.snapshot_id, "ch-2")
        assert c2.parent_seat_id == "ch-1"
        ch_fab.retire_seat(c2.seat_id)

    af_unix = getattr(socket, "AF_UNIX", None)
    if af_unix is not None and hasattr(socketserver, "UnixStreamServer"):
        class _MockUnixHandler(http.server.BaseHTTPRequestHandler):
            def _handle(self, method: str) -> None:
                length = int(self.headers.get("Content-Length", "0"))
                raw_body = self.rfile.read(length) if length > 0 else b""
                payload: dict[str, object] | None = (
                    json.loads(raw_body.decode("utf-8")) if raw_body else None
                )
                recorded.append((method, self.path, payload))
                self.send_response(204)
                self.send_header("Content-Length", "0")
                self.end_headers()

            def do_PUT(self) -> None:
                self._handle("PUT")

            def do_PATCH(self) -> None:
                self._handle("PATCH")

            def log_message(self, format: str, *args: object) -> None:
                return

        with tempfile.TemporaryDirectory(prefix="psy_uvm_") as td:
            sock_path = os.path.join(td, "api.sock")
            srv = socketserver.UnixStreamServer(sock_path, _MockUnixHandler)
            thread = threading.Thread(target=srv.serve_forever, daemon=True)
            thread.start()
            try:
                _run_assertions(
                    FirecrackerApiClient(sock_path),
                    CloudHypervisorApiClient(sock_path),
                    MicroVmSeatProvider("firecracker", use_api_socket=True, api_socket_path=sock_path),
                    MicroVmSeatProvider("cloud-hypervisor", use_api_socket=True, api_socket_path=sock_path),
                )
            finally:
                srv.shutdown()
                srv.server_close()
    else:
        def fake_transport(method: str, path: str, payload: dict[str, object] | None) -> ApiResponse:
            recorded.append((method, path, payload))
            return ApiResponse(status=204, body="")

        _run_assertions(
            FirecrackerApiClient("fake.sock", transport=fake_transport),
            CloudHypervisorApiClient("fake.sock", transport=fake_transport),
            MicroVmSeatProvider("firecracker", use_api_socket=True, api_socket_path="fake.sock", api_transport=fake_transport),
            MicroVmSeatProvider("cloud-hypervisor", use_api_socket=True, api_socket_path="fake.sock", api_transport=fake_transport),
        )

    routes = [(m, p) for m, p, _ in recorded]
    assert ("PUT", "/boot-source") in routes
    assert ("PUT", "/drives/rootfs") in routes
    assert ("PUT", "/machine-config") in routes
    assert ("PUT", "/vsock") in routes
    assert ("PATCH", "/vm") in routes
    assert ("PUT", "/snapshot/create") in routes
    assert ("PUT", "/snapshot/load") in routes
    assert ("PUT", "/api/v1/vm.create") in routes
    assert ("PUT", "/api/v1/vm.boot") in routes
    assert ("PUT", "/api/v1/vm.pause") in routes
    assert ("PUT", "/api/v1/vm.snapshot") in routes
    assert ("PUT", "/api/v1/vm.restore") in routes
    assert ("PUT", "/api/v1/vm.shutdown") in routes


def test_webrtc_and_pipewire_userspace_av_pipes(tmp_path: Path) -> None:
    # Security: zero unsafe DOM sinks in WEBRTC_AV_PIPE_JS.
    unsafe_pat = re.compile(r"innerHTML|outerHTML|insertAdjacentHTML|document\.write|\beval\s*\(|new\s+Function")
    assert unsafe_pat.search(WEBRTC_AV_PIPE_JS) is None

    flags = chromium_media_flags(video_y4m_path="/tmp/a.y4m", audio_wav_path="/tmp/a.wav")
    assert "--use-fake-ui-for-media-stream" in flags
    assert "--use-fake-device-for-media-stream" in flags
    assert "--use-file-for-fake-video-capture=/tmp/a.y4m" in flags
    assert "--use-file-for-fake-audio-capture=/tmp/a.wav" in flags
    assert chromium_media_flags(pipewire=True) == ["--enable-features=PipeWireSupport"]

    eval_log: list[str] = []
    pipe = WebRtcBrowserAvPipe(js_eval=lambda expr: eval_log.append(expr) or {"active": True})
    assert pipe.probe()["available"] is True
    assert pipe.probe()["requires_docker"] is False

    reg = ColleagueRegistry(store_path=tmp_path / "col.json", av_pipe=pipe)
    reg.create_colleague("Maya", "QA", "seat-maya", colleague_id="col-maya")
    joined = reg.join_call("col-maya", "standup-1")
    assert joined["ok"] is True and joined["injected"] is True
    shared = reg.share_seat_frame("col-maya", {"label": "board", "token": "sk-super-secret-value"})
    assert shared["ok"] is True
    assert "sk-super-secret-value" not in json.dumps(shared)
    tx = reg.push_audio_transcript("col-maya", "Bearer abcdef1234567890 ready")
    assert tx["ok"] is True
    assert "abcdef1234567890" not in str(tx["text"])
    left = reg.leave_call("col-maya")
    assert left["ok"] is True and left["left"] is True
    assert len(eval_log) == 4

    pw_off = PipeWireUserspaceAvPipe(
        platform_name="linux",
        which_fn=lambda _c: None,
        path_exists=lambda _p: False,
        env={},
    )
    assert pw_off.probe()["available"] is False
    assert pw_off.join_call("col-maya", "standup-1")["reason"] == "pipewire_unavailable"

    pw_on = PipeWireUserspaceAvPipe(
        platform_name="linux",
        which_fn=lambda c: f"/usr/bin/{c}" if c in {"pw-cli", "gst-launch-1.0"} else None,
        path_exists=lambda p: p == "/run/user/1000/pipewire-0",
        env={"XDG_RUNTIME_DIR": "/run/user/1000"},
        runner=lambda _cmd: AvCmdResult(returncode=0, stdout="ok"),
    )
    assert pw_on.probe()["available"] is True
    assert pw_on.join_call("col-maya", "standup-1")["ok"] is True
    sh = pw_on.share_seat_frame("col-maya", "standup-1", {"w": 640})
    assert sh["ok"] is True and "gst-launch-1.0" in sh["gst_cmd"]


def test_coordinator_seat_probe_and_colleague_av_pipe_selection() -> None:
    coord = MultiCursorCoordinator(primary_backend=MockMultiCursorBackend(latency_ms=0.0))
    probe = coord.handle_seat_action("seat_probe", {})
    assert probe["ok"] is True
    assert probe["docker_required"] is False
    assert "tiers_ready" in probe

    seat_res = coord.handle_seat_action("seat_provision", {"seat_id": "s-zero", "provider": "bwrap-overlay"})
    assert seat_res["ok"] is True
    seat_obj = seat_res["seat"]
    assert isinstance(seat_obj, dict)
    assert seat_obj["labels"]["provider_hint"] == "bwrap-overlay"

    coord.handle_colleague_action("colleague_create", {"colleague_id": "c-zero", "name": "Zero", "seat_id": "s-zero"})
    call_res = coord.handle_colleague_action(
        "colleague_call",
        {"colleague_id": "c-zero", "call_action": "join", "call_id": "meet-1", "av_pipe": "webrtc_browser"},
    )
    assert call_res["ok"] is True
    av_info = call_res["av_pipe"]
    assert isinstance(av_info, dict) and av_info["adapter"] == "webrtc_browser"


def test_zero_any_in_zero_docker_modules() -> None:
    for rel in (
        "src/psycursis/seat_fabric_bwrap.py",
        "src/psycursis/seat_fabric_microvm.py",
        "src/psycursis/seat_fabric.py",
        "src/psycursis/colleague_av.py",
        "src/psycursis/colleague_seat.py",
        "tests/test_platform_zero_docker.py",
    ):
        assert _ast_any_count(REPO_ROOT / rel) == 0, f"Found Any in {rel}"
