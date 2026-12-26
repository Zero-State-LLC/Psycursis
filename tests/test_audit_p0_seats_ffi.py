"""Focused P0/P1 security and FFI regression tests for seats, storage, colleagues, and native_platform_ext."""

from __future__ import annotations

import json
import math
import os
from pathlib import Path

import pytest

from psycursis.colleague_av import PipeWireUserspaceAvPipe, WebRtcBrowserAvPipe
from psycursis.colleague_seat import (
    ColleagueRegistry,
    HostAvPipe,
    InMemoryAvPipe,
)
from psycursis.native_platform_ext import (
    _TLS_PLATFORM_BUFFERS,
    _get_crop_out_buf,
    multi_bubble_deflect,
    platform_rust_status,
    rgb_crop_and_downscale,
    settle_frame_eval,
    sha256_bytes,
    sha256_hex,
    shadow_ssim_gate,
    spatial_hit_test,
    spatial_nearest,
    taint_rate_check,
)
from psycursis.receipt_chain import ReceiptChain
from psycursis.seat_fabric import (
    BwrapOverlaySeatProvider,
    DockerHeadedSeatProvider,
    InMemorySeatProvider,
    MicroVmSeatProvider,
    NocaSeatProvider,
    RemoteMeshSeatProvider,
    create_seat_provider,
)
from psycursis.seat_fabric_bwrap import BwrapCommandResult, _copy_layer_tree, build_bwrap_cmd
from psycursis.seat_fabric_microvm import (
    ApiResponse,
    CloudHypervisorApiClient,
    FirecrackerApiClient,
)
from psycursis.storage import atomic_write_bytes


def test_bwrap_lower_dirs_escape_and_arg_injection(tmp_path: Path) -> None:
    state_dir = tmp_path / "state"
    outside_dir = tmp_path / "outside"
    outside_dir.mkdir(parents=True)

    provider = BwrapOverlaySeatProvider(state_dir)

    # lower_dirs escaping state_dir must fail BEFORE spawning Xvfb or creating seat records.
    launched: list[list[str]] = []
    provider_xvfb = BwrapOverlaySeatProvider(
        state_dir,
        process_launcher=lambda cmd: launched.append([str(x) for x in cmd]) or object(),
    )
    with pytest.raises(ValueError, match="escapes state_dir"):
        provider_xvfb.provision({"seat_id": "seat-esc", "lower_dirs": [outside_dir], "start_xvfb": True})
    assert launched == []
    assert "seat-esc" not in provider_xvfb._records

    # Valid lower_dir inside state_dir is allowed.
    sub_base = state_dir / "snapshots" / "s1" / "layer"
    sub_base.mkdir(parents=True)
    seat = provider.provision({"seat_id": "seat-ok", "lower_dirs": [sub_base]})
    assert seat.seat_id == "seat-ok"

    # display flag injection rejected in both build_bwrap_cmd and provision.
    with pytest.raises(ValueError, match="Invalid X11 display"):
        build_bwrap_cmd(
            "s1",
            ["/bin/true"],
            lower_dirs=[state_dir / "base"],
            upper_dir=state_dir / "u",
            work_dir=state_dir / "w",
            display="--bind",
        )
    with pytest.raises(ValueError, match="Invalid X11 display"):
        build_bwrap_cmd(
            "s1",
            ["/bin/true"],
            lower_dirs=[state_dir / "base"],
            upper_dir=state_dir / "u",
            work_dir=state_dir / "w",
            display=":9\n--tmpfs",
        )
    with pytest.raises(ValueError, match="Invalid Xvfb screen"):
        provider.provision({"seat_id": "seat-bad-screen", "screen": "1280x720x99"})

    # Leading '-' and non-absolute mount_target rejected.
    with pytest.raises(ValueError, match="must not start with '-'"):
        build_bwrap_cmd(
            "s1",
            ["/bin/true"],
            lower_dirs=["-evil"],
            upper_dir=state_dir / "u",
            work_dir=state_dir / "w",
        )
    with pytest.raises(ValueError, match="starting with '/'"):
        build_bwrap_cmd(
            "s1",
            ["/bin/true"],
            lower_dirs=[state_dir / "base"],
            upper_dir=state_dir / "u",
            work_dir=state_dir / "w",
            mount_target="relative/path",
        )
    with pytest.raises(ValueError, match="must not start with '-'"):
        build_bwrap_cmd(
            "s1",
            ["/bin/true"],
            lower_dirs=[state_dir / "base"],
            upper_dir=state_dir / "u",
            work_dir=state_dir / "w",
            egress_proxy_url="--setenv",
        )


def test_bwrap_copy_layer_tree_rejects_escape_and_overwrite(tmp_path: Path) -> None:
    src = tmp_path / "src"
    dst = tmp_path / "dst"
    outside = tmp_path / "outside.txt"
    outside.write_text("secret", encoding="utf-8")
    src.mkdir()
    (src / "good.txt").write_text("ok", encoding="utf-8")
    (src / "escape_link").symlink_to(outside)

    with pytest.raises(ValueError, match="escapes snapshot source"):
        _copy_layer_tree(src, dst)

    # Symlink directory escaping src is rejected too.
    src_dir_esc = tmp_path / "src_dir_esc"
    ext_dir = tmp_path / "ext_dir"
    ext_dir.mkdir()
    src_dir_esc.mkdir()
    (src_dir_esc / "sub_link").symlink_to(ext_dir)
    with pytest.raises(ValueError, match="escapes snapshot source"):
        _copy_layer_tree(src_dir_esc, tmp_path / "dst_dir_esc")

    # Overwriting existing snapshot layer directory is refused.
    existing = tmp_path / "existing_layer"
    existing.mkdir()
    clean_src = tmp_path / "clean_src"
    clean_src.mkdir()
    (clean_src / "a.txt").write_text("hello", encoding="utf-8")
    with pytest.raises(ValueError, match="already exists"):
        _copy_layer_tree(clean_src, existing)


def test_bwrap_stop_proc_waits_after_kill(tmp_path: Path) -> None:
    events: list[str] = []
    provider = BwrapOverlaySeatProvider(tmp_path / "state")

    class _StubbornProc:
        def terminate(self) -> None:
            events.append("terminate")

        def wait(self, timeout: float = 3.0) -> int:
            events.append(f"wait:{timeout}")
            if events.count("wait:3.0") == 1:
                raise __import__("subprocess").TimeoutExpired("Xvfb", timeout)
            return -9

        def kill(self) -> None:
            events.append("kill")

    provider._stop_proc(_StubbornProc())
    assert events == ["terminate", "wait:3.0", "kill", "wait:3.0"]


def test_microvm_path_segment_and_confinement_and_resume(tmp_path: Path) -> None:
    overlay_dir = tmp_path / "overlays"
    overlay_dir.mkdir()
    provider = MicroVmSeatProvider(
        backend="firecracker",
        overlay_dir=overlay_dir,
        runner=lambda _cmd: BwrapCommandResult(returncode=0),  # type: ignore[arg-type]
    )
    for bad in ("..", "../escape", "a/b", "a\\b", "vm,drive=evil", ".hidden", ""):
        with pytest.raises(ValueError):
            provider.provision({"seat_id": bad})

    outside = tmp_path / "outside.cow"
    with pytest.raises(ValueError, match="escapes overlay_dir"):
        provider.provision({"seat_id": "vm-1", "parent_overlay": str(outside)})

    api_provider = MicroVmSeatProvider(
        backend="firecracker",
        overlay_dir=overlay_dir,
        use_api_socket=True,
        api_socket_path=str(overlay_dir / "api.sock"),
        api_transport=lambda _m, _p, _b: ApiResponse(status=204),
    )
    with pytest.raises(ValueError, match="escapes overlay_dir"):
        api_provider.provision({"seat_id": "vm-2", "vsock_uds_path": "/tmp/escape.vsock"})
    with pytest.raises(ValueError, match="',' or control characters"):
        api_provider.provision({"seat_id": "vm-3", "kernel_image_path": "/opt/vmlinux,bad"})

    # create_snapshot resumes VM in finally even when /snapshot/create fails.
    seen_fc: list[tuple[str, str, dict[str, object] | None]] = []

    def fail_fc_snap(method: str, path: str, payload: dict[str, object] | None) -> ApiResponse:
        seen_fc.append((method, path, payload))
        if path == "/snapshot/create":
            return ApiResponse(status=500, body="disk full")
        return ApiResponse(status=204)

    fc = FirecrackerApiClient("fake.sock", transport=fail_fc_snap)
    with pytest.raises(RuntimeError, match="disk full"):
        fc.create_snapshot("s", "m")
    assert [p for _m, p, _b in seen_fc] == ["/vm", "/snapshot/create", "/vm"]
    assert seen_fc[-1][2] == {"state": "Resumed"}

    seen_ch: list[str] = []

    def fail_ch_snap(_method: str, path: str, _payload: dict[str, object] | None) -> ApiResponse:
        seen_ch.append(path)
        if path == "/api/v1/vm.snapshot":
            return ApiResponse(status=500, body="snap error")
        return ApiResponse(status=204)

    ch = CloudHypervisorApiClient("fake.sock", transport=fail_ch_snap)
    with pytest.raises(RuntimeError, match="snap error"):
        ch.create_snapshot("file:///tmp/x")
    assert seen_ch == ["/api/v1/vm.pause", "/api/v1/vm.snapshot", "/api/v1/vm.resume"]


def test_create_seat_provider_factory(tmp_path: Path) -> None:
    assert isinstance(create_seat_provider(), InMemorySeatProvider)
    assert isinstance(create_seat_provider("memory"), InMemorySeatProvider)
    assert isinstance(
        create_seat_provider("bwrap-overlay", state_dir=tmp_path / "bw"),
        BwrapOverlaySeatProvider,
    )
    assert isinstance(create_seat_provider("bwrap", state_dir=tmp_path / "bw2"), BwrapOverlaySeatProvider)
    assert isinstance(create_seat_provider("microvm", overlay_dir=tmp_path / "ov"), MicroVmSeatProvider)
    assert isinstance(create_seat_provider("firecracker", overlay_dir=tmp_path / "ov"), MicroVmSeatProvider)
    assert isinstance(
        create_seat_provider("cloud-hypervisor", overlay_dir=tmp_path / "ov"), MicroVmSeatProvider
    )
    assert isinstance(create_seat_provider("qemu-kvm", overlay_dir=tmp_path / "ov"), MicroVmSeatProvider)
    assert isinstance(create_seat_provider("docker"), DockerHeadedSeatProvider)
    assert isinstance(create_seat_provider("noca"), NocaSeatProvider)
    assert isinstance(
        create_seat_provider("remote-mesh", rpc_fn=lambda _n, _t, _a: {"ok": True}),
        RemoteMeshSeatProvider,
    )
    with pytest.raises(ValueError, match="Unsupported seat provider"):
        create_seat_provider("bogus-provider")


def test_storage_atomic_write_and_receipt_chain_hardening(tmp_path: Path) -> None:
    out = tmp_path / "secret.bin"
    atomic_write_bytes(out, b"payload", mode=0o600)
    assert out.read_bytes() == b"payload"
    if os.name == "posix":
        assert (out.stat().st_mode & 0o777) == 0o600

    chain = ReceiptChain(max_records=2)
    rec = chain.append(
        actor_id="agent-1",
        actor_kind="Bearer secret_kind_token_12345",
        model_id="m1",
        policy_digest="a" * 64,
        pre_state_hash="0" * 64,
        action_kind="click",
        action_summary="ok",
        conformal_action="ACT",
        post_state_hash="1" * 64,
        ssim_diff_digest="2" * 64,
        expect_ok=True,
        human_approval_id="sk-supersecretapprovaltoken",
        ts=100.0,
    )
    assert "secret_kind_token_12345" not in rec.actor_kind
    assert "supersecretapprovaltoken" not in str(rec.human_approval_id)
    assert chain.verify_chain().ok is True

    with pytest.raises(ValueError, match="finite float"):
        chain.append(
            actor_id="a",
            actor_kind="agent",
            model_id="m",
            policy_digest="a" * 64,
            pre_state_hash="0" * 64,
            action_kind="click",
            action_summary="ok",
            conformal_action="ACT",
            post_state_hash="1" * 64,
            ssim_diff_digest="2" * 64,
            expect_ok=True,
            ts=math.nan,
        )

    chain.append(
        actor_id="a",
        actor_kind="agent",
        model_id="m",
        policy_digest="a" * 64,
        pre_state_hash="0" * 64,
        action_kind="click",
        action_summary="ok2",
        conformal_action="ACT",
        post_state_hash="1" * 64,
        ssim_diff_digest="2" * 64,
        expect_ok=True,
        ts=101.0,
    )
    with pytest.raises(ValueError, match="max_records"):
        chain.append(
            actor_id="a",
            actor_kind="agent",
            model_id="m",
            policy_digest="a" * 64,
            pre_state_hash="0" * 64,
            action_kind="click",
            action_summary="ok3",
            conformal_action="ACT",
            post_state_hash="1" * 64,
            ssim_diff_digest="2" * 64,
            expect_ok=True,
            ts=102.0,
        )

    # export_proof_bundle confinement
    root = tmp_path / "proofs"
    root.mkdir()
    ok_path = root / "bundle.json"
    chain.export_proof_bundle(ok_path, allowed_root=root)
    assert ok_path.is_file()

    outside = tmp_path / "outside.json"
    with pytest.raises(ValueError, match="escapes allowed_root"):
        chain.export_proof_bundle(outside, allowed_root=root)

    sym = root / "sym.json"
    sym.symlink_to(outside)
    with pytest.raises(ValueError, match="symlink"):
        chain.export_proof_bundle(sym, allowed_root=root)


def test_colleague_av_js_escape_gst_injection_and_resolve_pipe(tmp_path: Path) -> None:
    eval_calls: list[str] = []
    pipe = WebRtcBrowserAvPipe(js_eval=lambda js: eval_calls.append(js) or True)

    # Truncating after escaping single quotes previously allowed quote-breakout; json.dumps fixes it.
    payload = "a" * 119 + "'); alert(1); //"
    pipe.share_seat_frame("col-1", "call-1", {"label": payload})
    js_frame = eval_calls[-1]
    assert js_frame.startswith("window.__psyAvPipe && window.__psyAvPipe.pushFrame(")
    arg_json = js_frame[len("window.__psyAvPipe && window.__psyAvPipe.pushFrame(") : -1]
    assert json.loads(arg_json) == payload[:120]

    tx_payload = "x" * 399 + "'); pwn(); //"
    pipe.push_audio_transcript("col-1", "call-1", tx_payload)
    js_tx = eval_calls[-1]
    tx_arg = js_tx[len("window.__psyAvPipe && window.__psyAvPipe.pushTranscript(") : -1]
    assert json.loads(tx_arg) == tx_payload[:400]

    # Event history is bounded to 1000 entries.
    for i in range(1050):
        pipe.push_audio_transcript("col-1", "call-1", f"msg-{i}")
    assert len(pipe.events) == 1000

    # GStreamer node_name injection rejected.
    pw = PipeWireUserspaceAvPipe(platform_name="linux")
    with pytest.raises(ValueError, match="Invalid PipeWire node_name"):
        pw.build_gst_video_cmd("cam ! fakesink")

    # resolve_av_pipe caches persistent instances per choice & raises on unknown.
    reg = ColleagueRegistry(store_path=tmp_path / "col.json", max_inbox_items=3)
    p_mem1 = reg.resolve_av_pipe("")
    p_mem2 = reg.resolve_av_pipe("in_memory")
    assert isinstance(p_mem1, InMemoryAvPipe)
    assert p_mem1 is p_mem2
    assert isinstance(reg.resolve_av_pipe("webrtc_browser"), WebRtcBrowserAvPipe)
    assert reg.resolve_av_pipe("webrtc_browser") is reg.resolve_av_pipe("webrtc_browser")
    assert isinstance(reg.resolve_av_pipe("pipewire"), PipeWireUserspaceAvPipe)
    assert isinstance(reg.resolve_av_pipe("host"), HostAvPipe)
    with pytest.raises(ValueError, match="Unsupported av_pipe"):
        reg.resolve_av_pipe("unknown_pipe")

    # colleague_id validation and bounded inbox.
    with pytest.raises(ValueError, match="Invalid colleague_id"):
        reg.create_colleague("Bad", "Role", "seat-1", colleague_id="bad/id")
    reg.create_colleague("Alice", "Ops", "seat-1", colleague_id="col-alice")
    for i in range(10):
        reg.post_inbox_item("col-alice", "note", f"note-{i}", item_id=f"n-{i}")
    assert len(reg.get_colleague("col-alice").inbox) == 3

    # Routing through resolve_av_pipe keeps state & persistence synchronized.
    j = reg.join_call("col-alice", "call-x", av_pipe="in_memory")
    assert j["ok"] is True
    assert reg.get_colleague("col-alice").active_call_id == "call-x"
    sh = reg.share_seat_frame("col-alice", {"w": 640}, av_pipe="in_memory")
    assert sh["ok"] is True
    lv = reg.leave_call("col-alice", av_pipe="in_memory")
    assert lv["ok"] is True and lv["left"] is True
    assert reg.get_colleague("col-alice").active_call_id is None


def test_native_platform_ext_clamps_perf_gates_and_tls_cap() -> None:
    status = platform_rust_status()
    assert status["available"] is True

    # sha256_bytes defaults to OpenSSL hashlib and supports force_rust=True parity.
    sample = b"psycursis-audit-payload" * 5
    assert sha256_bytes(sample) == sha256_bytes(sample, force_rust=True)
    assert sha256_hex(sample) == sha256_hex(sample, force_rust=True)

    # taint_rate_check clamps 1<<32 instead of wrapping to 0 in c_uint32.
    res_big = taint_rate_check([100.0, 200.0], 200.0, 1000.0, max_actions=1 << 32, parallel_fanout=1 << 32, max_fanout=10, force_rust=True)
    assert res_big["rate_breach"] is False
    assert res_big["fanout_breach"] is True
    assert res_big["backend"] == "rust_cdylib"

    # Small-N gating routes to pure Python unless force_rust=True.
    small_nodes = [(0.0, 0.0, 10.0, 10.0, 1, 1)]
    assert spatial_hit_test(small_nodes, 5.0, 5.0)[1] == "python_fallback"
    assert spatial_hit_test(small_nodes, 5.0, 5.0, force_rust=True)[1] == "rust_cdylib"
    assert spatial_nearest(small_nodes, 5.0, 5.0)[1] == "python_fallback"
    assert spatial_nearest(small_nodes, 5.0, 5.0, force_rust=True)[1] == "rust_cdylib"
    assert taint_rate_check([1.0], 1.0)[ "backend"] == "python_fallback"
    assert taint_rate_check([1.0], 1.0, force_rust=True)["backend"] == "rust_cdylib"
    small_cursors = [(0.0, 0.0, 10.0, 10.0, 0.0, 0.0, 100.0, 100.0, 1)]
    assert multi_bubble_deflect(small_cursors, [])[1] == "python_fallback"
    assert multi_bubble_deflect(small_cursors, [], force_rust=True)[1] == "rust_cdylib"

    # Large crop output buffer > 8 MiB is NOT cached on thread-local storage.
    prev_cached = getattr(_TLS_PLATFORM_BUFFERS, "crop_out", None)
    big_buf = _get_crop_out_buf(9 * 1024 * 1024)
    assert len(big_buf) == 9 * 1024 * 1024
    assert getattr(_TLS_PLATFORM_BUFFERS, "crop_out", None) is prev_cached

    # Checked pixel kernels remain Rust-default and produce accurate output.
    img = bytes(8 * 8 * 3)
    cropped, cb = rgb_crop_and_downscale(img, 8, 8, 0, 0, 8, 8, 4, 4)
    assert cb == "rust_cdylib" and len(cropped) == 4 * 4 * 3
    settled = settle_frame_eval(img, img, 8, 8)
    assert settled["backend"] == "rust_cdylib" and settled["settled"] is True
    gate = shadow_ssim_gate(img, img, 8, 8)
    assert gate["backend"] == "rust_cdylib" and gate["capture"] is False
