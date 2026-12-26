"""Tests for ADR-0007 Slice 3: Universal cross-OS surface adapters and DesktopReplay conformance."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from psycursis.backends.universal_surface import (
    FORBIDDEN_WAYLAND_WRAPPERS,
    BwrapHeadlessWaylandSeatAdapter,
    CdpSurfaceAdapter,
    DesktopReplayAdapter,
    LinuxMpxAdapter,
    LinuxUinputMtAdapter,
    MacOsProbeState,
    MacOsScreenCaptureKitAdapter,
    SurfaceError,
    WaylandPortalPipeWireAdapter,
    WaylandProbeState,
    WindowsProbeState,
    WindowsWgcUiaAdapter,
    run_surface_conformance,
)
from psycursis.cli import main
from psycursis.reflex_core import AppliedOutcome, FrameToken, Rect, RegionGuard


def test_wayland_discovery_order_errors_and_no_forbidden_wrappers() -> None:
    # 1. Preferred path: ext-image-copy-capture-v1 + libei -> atomic
    wl_ext = WaylandPortalPipeWireAdapter(
        WaylandProbeState(
            wayland_display="wayland-0",
            has_ext_image_copy_capture=True,
            has_libei=True,
        )
    )
    assert wl_ext.is_available() is True
    caps_ext = wl_ext.capabilities()
    assert caps_ext.freshness == "atomic"
    assert caps_ext.capture == "ext_image_copy"
    assert caps_ext.seat == "libei"
    tok = wl_ext.capture_frame()
    out = wl_ext.dispatch_with_guard(RegionGuard((Rect(0, 0, 10, 10),)), tok, {})
    assert isinstance(out, AppliedOutcome)

    # 2. Portal + PipeWire DMA-BUF
    wl_pw = WaylandPortalPipeWireAdapter(
        WaylandProbeState(
            wayland_display="wayland-0",
            portal_available=True,
            pipewire_available=True,
            eis_connected=True,
        )
    )
    assert wl_pw.capabilities().capture == "pipewire_dmabuf"
    assert wl_pw.capabilities().seat == "eis_portal"

    # 3. wl_shm fallback when DMA-BUF/PipeWire unavailable
    wl_shm = WaylandPortalPipeWireAdapter(
        WaylandProbeState(
            wayland_display="wayland-0",
            portal_available=True,
            pipewire_available=False,
            wl_shm_available=True,
            eis_connected=True,
        )
    )
    assert wl_shm.is_available() is True
    assert wl_shm.capabilities().capture == "wl_shm"

    # 4. All 4 typed Wayland errors
    cases: list[tuple[WaylandProbeState, str]] = [
        (WaylandProbeState(wayland_display="wayland-0", portal_denied=True), "PortalDenied"),
        (WaylandProbeState(wayland_display=None), "CompositorUnsupported"),
        (WaylandProbeState(wayland_display="wayland-0", portal_available=True), "PipeWireUnavailable"),
        (
            WaylandProbeState(
                wayland_display="wayland-0",
                portal_available=True,
                pipewire_available=True,
                eis_connected=False,
            ),
            "EisDisconnected",
        ),
    ]
    for state, expected_kind in cases:
        ad = WaylandPortalPipeWireAdapter(state)
        assert ad.is_available() is False
        with pytest.raises(SurfaceError) as exc:
            ad.capture_frame()
        assert exc.value.wayland_kind == expected_kind

    # Zero forbidden wrappers referenced in module source
    src = Path("src/psycursis/backends/universal_surface.py").read_text(encoding="utf-8")
    for line in src.splitlines():
        if "FORBIDDEN_WAYLAND_WRAPPERS" in line or line.strip().startswith(("#", '"""')):
            continue
        for bad in FORBIDDEN_WAYLAND_WRAPPERS:
            assert f'"{bad}"' not in line


def test_bwrap_headless_wayland_isolation_and_compositors() -> None:
    for comp in ("weston", "cage", "gamescope"):
        ad = BwrapHeadlessWaylandSeatAdapter(
            seat_id="seat_alpha",
            runtime_root="/tmp/test-wl",
            compositor=comp,
            wayland_display="wayland-test-0",
            unshare_net=True,
            http_proxy="http://127.0.0.1:8888",
        )
        cmd = ad.build_command(["/usr/bin/app"])
        assert cmd[0] == "bwrap"
        assert "--unshare-all" in cmd
        assert "--share-net" not in cmd
        assert "XDG_RUNTIME_DIR" in cmd
        assert "/tmp/test-wl/seat_alpha/run" in cmd
        assert "WAYLAND_DISPLAY" in cmd
        assert "wayland-test-0" in cmd
        assert "HTTP_PROXY" in cmd
        assert "http://127.0.0.1:8888" in cmd
        assert comp in cmd
        for bad in FORBIDDEN_WAYLAND_WRAPPERS:
            assert bad not in cmd

    with pytest.raises(ValueError):
        BwrapHeadlessWaylandSeatAdapter(seat_id="../escape")
    with pytest.raises(ValueError):
        BwrapHeadlessWaylandSeatAdapter(compositor="sway")


def test_windows_elevated_and_macos_permissions_and_existing_wrappers() -> None:
    win_elev = WindowsWgcUiaAdapter(
        WindowsProbeState(platform="win32", wgc_available=True, uia_available=True, target_elevated=True)
    )
    with pytest.raises(SurfaceError) as exc_w:
        win_elev.capture_frame()
    assert exc_w.value.code == "elevated_window_refused"

    win_fb = WindowsWgcUiaAdapter(
        WindowsProbeState(platform="win32", wgc_available=False, print_window_available=True, uia_available=True)
    )
    assert win_fb.is_available() is True
    assert win_fb.capabilities().capture == "print_window"

    mac_denied = MacOsScreenCaptureKitAdapter(
        MacOsProbeState(platform="darwin", screen_capture_access=False, accessibility_trusted=True)
    )
    assert mac_denied.is_available() is False
    with pytest.raises(SurfaceError) as exc_m:
        mac_denied.capture_frame()
    assert exc_m.value.code == "permission_missing"

    mac_ok = MacOsScreenCaptureKitAdapter(
        MacOsProbeState(platform="darwin", screen_capture_access=True, accessibility_trusted=True)
    )
    assert mac_ok.is_available() is True
    assert mac_ok.capabilities().capture == "sck_60fps"

    # Existing backend conformance wrappers report honest schemas
    cdp = CdpSurfaceAdapter(cdp_url="http://127.0.0.1:9222")
    assert cdp.is_available() is True
    assert cdp.capabilities().max_concurrent_targets == 64
    assert isinstance(cdp.capture_frame(), FrameToken)

    for ad in (LinuxMpxAdapter(), LinuxUinputMtAdapter()):
        assert isinstance(ad.is_available(), bool)
        assert isinstance(ad.capabilities().to_dict(), dict)


def test_desktop_replay_jsonl_all_fault_classes(tmp_path: Path) -> None:
    fixtures = [
        {"id": "c_none", "fault": "none", "expected": "applied", "changed_rects": []},
        {"id": "c_stale", "fault": "stale", "expected": "stale", "changed_rects": [{"x": 110, "y": 110, "w": 20, "h": 20}]},
        {"id": "c_lost", "fault": "target_lost", "expected": "target_lost"},
        {"id": "c_lock", "fault": "locked", "expected": "locked", "lock_holder": "operator"},
        {"id": "c_overflow", "fault": "damage_overflow", "expected": "stale", "changed_rects": [{"x": 350, "y": 200, "w": 650, "h": 600}]},
        {"id": "c_drop", "fault": "dropped_frame", "expected": "stale"},
        {
            "id": "c_noise",
            "fault": "animated_noise",
            "expected": "applied",
            "ignore_rects": [{"x": 800, "y": 0, "w": 200, "h": 100}],
            "changed_rects": [{"x": 800, "y": 0, "w": 200, "h": 105}],
        },
    ]
    fx_file = tmp_path / "replay.jsonl"
    fx_file.write_text("\n".join(json.dumps(f) for f in fixtures) + "\n", encoding="utf-8")

    replay = DesktopReplayAdapter(fixture_path=fx_file)
    records = replay.run_all()
    assert len(records) == 7
    assert all(r.passed for r in records)
    assert replay.applied_count == 2  # c_none + c_noise

    by_id = {r.fixture_id: r for r in records}
    assert by_id["c_noise"].rebased is True
    assert by_id["c_noise"].dropped_noise_rects == 1
    assert by_id["c_drop"].reason == "dropped_frame"
    assert by_id["c_overflow"].reason == "excess_off_target_change"


def test_run_surface_conformance_and_cli(capsys: pytest.CaptureFixture[str]) -> None:
    report = run_surface_conformance()
    assert report["ok"] is True
    adapters = report["adapters"]
    assert isinstance(adapters, list)
    assert len(adapters) == 7

    rc = main(["do", "conformance"])
    assert rc == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] is True
    assert payload["replay"]["passed"] == payload["replay"]["total"]
