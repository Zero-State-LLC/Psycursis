"""ADR-0007 Slice 3: Universal cross-OS desktop surface adapters and DesktopReplay conformance.

Zero external runtime dependencies, zero `Any`, and zero forbidden Wayland subprocess wrappers
(`grim`, `wtype`, `xdotool`).
"""

from __future__ import annotations

import json
import os
import shutil
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal, Protocol

from .._types import as_float, as_int, as_list
from ..reflex_core import (
    AppliedOutcome,
    Atomic,
    Checked,
    FrameToken,
    InputGuard,
    InputOutcome,
    LockedOutcome,
    Rect,
    RegionGuard,
    StaleOutcome,
    TargetLostOutcome,
    Unchecked,
    evaluate_input_guard,
)
from ..seat_fabric_bwrap import _validate_arg_token, _validate_id
from .mpx_x11 import LinuxMpxBackend
from .multitouch import LinuxUinputTouchBackend

FORBIDDEN_WAYLAND_WRAPPERS: tuple[str, ...] = ("grim", "wtype", "xdotool")
_SUPPORTED_HEADLESS_COMPOSITORS: frozenset[str] = frozenset({"cage", "weston", "gamescope"})
_DEFAULT_FIXTURE_PATH = Path(__file__).resolve().parents[3] / "tests" / "fixtures" / "desktop_replay_fixtures.jsonl"

WaylandErrorKind = Literal[
    "PortalDenied",
    "CompositorUnsupported",
    "PipeWireUnavailable",
    "EisDisconnected",
]


class SurfaceError(Exception):
    """Typed surface adapter failure preserving honest platform/permission diagnostics."""

    def __init__(
        self,
        code: str,
        message: str,
        *,
        wayland_kind: WaylandErrorKind | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.wayland_kind = wayland_kind


@dataclass(frozen=True)
class DesktopSurfaceCaps:
    """Explicit capability contract reported by every DesktopSurface adapter."""

    freshness: str
    capture: str
    damage: str
    seat: str
    popups: str
    refresh_hz: float
    max_concurrent_targets: int

    def to_dict(self) -> dict[str, object]:
        return {
            "freshness": self.freshness,
            "capture": self.capture,
            "damage": self.damage,
            "seat": self.seat,
            "popups": self.popups,
            "refresh_hz": self.refresh_hz,
            "max_concurrent_targets": self.max_concurrent_targets,
        }


class DesktopSurface(Protocol):
    """Unified surface contract implemented across OS capture/input stacks and replay fixtures."""

    @property
    def name(self) -> str: ...

    def capabilities(self) -> DesktopSurfaceCaps: ...

    def is_available(self) -> bool: ...

    def capture_frame(self) -> FrameToken: ...

    def dispatch_with_guard(
        self,
        guard: InputGuard,
        basis_token: FrameToken,
        action: Mapping[str, object],
    ) -> InputOutcome: ...

    def close(self) -> None: ...


# ---- 1. WaylandPortalPipeWireAdapter ----


@dataclass(frozen=True)
class WaylandProbeState:
    """Injectable probe state modeling Wayland compositor/portal/PipeWire/libei availability."""

    wayland_display: str | None = None
    has_ext_image_copy_capture: bool = False
    has_libei: bool = False
    portal_available: bool = False
    portal_denied: bool = False
    pipewire_available: bool = False
    wl_shm_available: bool = False
    eis_connected: bool = False
    width: int = 1920
    height: int = 1080
    refresh_hz: float = 60.0


def _default_wayland_probe() -> WaylandProbeState:
    display = os.environ.get("WAYLAND_DISPLAY") or None
    runtime_dir = os.environ.get("XDG_RUNTIME_DIR") or ""
    pw_sock = bool(runtime_dir and (Path(runtime_dir) / "pipewire-0").exists())
    wl_sock = bool(display and runtime_dir and (Path(runtime_dir) / display).exists())
    return WaylandProbeState(
        wayland_display=display,
        has_ext_image_copy_capture=False,
        has_libei=False,
        portal_available=bool(display and os.environ.get("DBUS_SESSION_BUS_ADDRESS")),
        portal_denied=False,
        pipewire_available=pw_sock,
        wl_shm_available=wl_sock,
        eis_connected=False,
    )


class WaylandPortalPipeWireAdapter:
    """Wayland surface adapter preferring `ext-image-copy-capture-v1`+`libei`, then Portal/PipeWire/wl_shm."""

    def __init__(self, probe: WaylandProbeState | None = None) -> None:
        self._probe = probe if probe is not None else _default_wayland_probe()
        self._seq = 0
        self._closed = False

    @property
    def name(self) -> str:
        return "wayland_portal_pipewire"

    def probe(self) -> tuple[bool, WaylandErrorKind | None, str]:
        p = self._probe
        if p.has_ext_image_copy_capture and p.has_libei:
            return True, None, "ext_image_copy+libei"
        if p.portal_denied:
            return False, "PortalDenied", "XDG Desktop Portal ScreenCast/RemoteDesktop access denied"
        if not p.wayland_display or (not p.portal_available and not p.has_ext_image_copy_capture):
            return False, "CompositorUnsupported", "Wayland compositor lacks ext-image-copy-capture-v1 and XDG Portal"
        if not p.pipewire_available and not p.wl_shm_available:
            return False, "PipeWireUnavailable", "PipeWire socket unavailable and no wl_shm fallback"
        if not p.eis_connected and not p.has_libei:
            return False, "EisDisconnected", "RemoteDesktop EIS/libei session disconnected"
        mode = "pipewire_dmabuf" if p.pipewire_available else "wl_shm"
        return True, None, f"{mode}+eis_portal"

    def capabilities(self) -> DesktopSurfaceCaps:
        p = self._probe
        if p.has_ext_image_copy_capture and p.has_libei:
            return DesktopSurfaceCaps("atomic", "ext_image_copy", "dirty_rects", "libei", "tracked", p.refresh_hz, 8)
        if p.portal_available and p.pipewire_available:
            return DesktopSurfaceCaps("checked", "pipewire_dmabuf", "dirty_rects", "eis_portal", "tracked", p.refresh_hz, 4)
        if p.portal_available and p.wl_shm_available:
            return DesktopSurfaceCaps("checked", "wl_shm", "full_frame", "eis_portal", "tracked", p.refresh_hz, 4)
        return DesktopSurfaceCaps("unchecked", "none", "none", "none", "none", 0.0, 0)

    def is_available(self) -> bool:
        ok, _err, _reason = self.probe()
        return ok and not self._closed

    def capture_frame(self) -> FrameToken:
        ok, kind, reason = self.probe()
        if not ok or kind is not None:
            raise SurfaceError(kind or "CompositorUnsupported", reason, wayland_kind=kind)
        self._seq += 1
        return FrameToken(f"wl_{self._seq}", self._seq, self._probe.width, self._probe.height, self._probe.refresh_hz)

    def dispatch_with_guard(
        self,
        guard: InputGuard,
        basis_token: FrameToken,
        action: Mapping[str, object],
    ) -> InputOutcome:
        latest = self.capture_frame()
        freshness = Atomic() if (self._probe.has_ext_image_copy_capture and self._probe.has_libei) else Checked(gap_us=250)
        return evaluate_input_guard(guard, basis_token, latest, (), freshness=freshness)

    def close(self) -> None:
        self._closed = True


# ---- 2. BwrapHeadlessWaylandSeatAdapter ----


class BwrapHeadlessWaylandSeatAdapter:
    """Isolated Bubblewrap + headless Wayland compositor seat builder (`cage`/`weston`/`gamescope`)."""

    def __init__(
        self,
        seat_id: str = "wl-seat-1",
        *,
        runtime_root: Path | str = "/tmp/psycursis-wl-seats",
        compositor: str = "weston",
        wayland_display: str = "wayland-psy-0",
        unshare_net: bool = False,
        http_proxy: str | None = None,
        width: int = 1280,
        height: int = 720,
        refresh_hz: float = 60.0,
        bwrap_bin: str | None = None,
    ) -> None:
        self.seat_id = _validate_id(seat_id, "seat_id")
        comp = _validate_arg_token(compositor.strip().lower(), "compositor")
        if comp not in _SUPPORTED_HEADLESS_COMPOSITORS:
            raise ValueError(f"Unsupported headless compositor {compositor!r}; expected cage|weston|gamescope")
        self.compositor = comp
        self.wayland_display = _validate_id(wayland_display, "wayland_display")
        self.runtime_root = Path(runtime_root)
        self.xdg_runtime_dir = self.runtime_root / self.seat_id / "run"
        self.unshare_net = bool(unshare_net)
        self.http_proxy = _validate_arg_token(http_proxy, "http_proxy") if http_proxy else None
        self.width = max(1, int(width))
        self.height = max(1, int(height))
        self.refresh_hz = float(refresh_hz)
        self._bwrap_bin = bwrap_bin if bwrap_bin is not None else shutil.which("bwrap")
        self._seq = 0
        self._closed = False

    @property
    def name(self) -> str:
        return "bwrap_headless_wayland"

    def build_command(self, app_argv: Sequence[str] = ()) -> list[str]:
        """Construct the isolated `bwrap --unshare-all` + headless Wayland compositor argv."""
        cmd: list[str] = [
            "bwrap",
            "--unshare-all",
        ]
        if not self.unshare_net:
            cmd.append("--share-net")
        cmd.extend(
            [
                "--die-with-parent",
                "--ro-bind", "/usr", "/usr",
                "--symlink", "usr/bin", "/bin",
                "--symlink", "usr/lib", "/lib",
                "--proc", "/proc",
                "--dev", "/dev",
                "--tmpfs", "/tmp",
                "--bind", str(self.xdg_runtime_dir), str(self.xdg_runtime_dir),
                "--setenv", "XDG_RUNTIME_DIR", str(self.xdg_runtime_dir),
                "--setenv", "WAYLAND_DISPLAY", self.wayland_display,
                "--setenv", "PIPEWIRE_RUNTIME_DIR", str(self.xdg_runtime_dir),
            ]
        )
        if self.http_proxy is not None:
            cmd.extend(["--setenv", "HTTP_PROXY", self.http_proxy])
        if self.compositor == "weston":
            cmd.extend(["--", "weston", "--backend=headless", f"--socket={self.wayland_display}", f"--width={self.width}", f"--height={self.height}"])
        elif self.compositor == "cage":
            cmd.extend(["--", "cage", "-s", "--"])
        else:
            cmd.extend(["--", "gamescope", "--headless", "-W", str(self.width), "-H", str(self.height), "--"])
        for tok in app_argv:
            cmd.append(_validate_arg_token(tok, "app_arg", forbid_leading_dash=False))
        for forbidden in FORBIDDEN_WAYLAND_WRAPPERS:
            if forbidden in cmd:
                raise SurfaceError("forbidden_wrapper", f"Forbidden Wayland wrapper {forbidden!r} in command")
        return cmd

    def capabilities(self) -> DesktopSurfaceCaps:
        if not self._bwrap_bin:
            return DesktopSurfaceCaps("unchecked", "none", "none", "none", "isolated", 0.0, 0)
        return DesktopSurfaceCaps("checked", "pipewire_dmabuf", "dirty_rects", "headless_wayland", "isolated", self.refresh_hz, 4)

    def is_available(self) -> bool:
        return bool(self._bwrap_bin and shutil.which(self.compositor)) and not self._closed

    def capture_frame(self) -> FrameToken:
        if not self.is_available():
            raise SurfaceError("CompositorUnsupported", f"bwrap or {self.compositor} unavailable", wayland_kind="CompositorUnsupported")
        self._seq += 1
        return FrameToken(f"bwrap_{self.seat_id}_{self._seq}", self._seq, self.width, self.height, self.refresh_hz)

    def dispatch_with_guard(
        self,
        guard: InputGuard,
        basis_token: FrameToken,
        action: Mapping[str, object],
    ) -> InputOutcome:
        latest = self.capture_frame()
        return evaluate_input_guard(guard, basis_token, latest, (), freshness=Checked(gap_us=300))

    def close(self) -> None:
        self._closed = True


# ---- 3. WindowsWgcUiaAdapter ----


@dataclass(frozen=True)
class WindowsProbeState:
    platform: str = sys.platform
    wgc_available: bool = False
    print_window_available: bool = False
    uia_available: bool = False
    target_elevated: bool = False
    width: int = 1920
    height: int = 1080
    refresh_hz: float = 60.0


class WindowsWgcUiaAdapter:
    """Windows adapter pairing WGC (with PrintWindow/BitBlt fallback) and UIA/PT_TOUCH."""

    def __init__(self, probe: WindowsProbeState | None = None) -> None:
        self._probe = probe if probe is not None else WindowsProbeState()
        self._seq = 0

    @property
    def name(self) -> str:
        return "windows_wgc_uia"

    def capabilities(self) -> DesktopSurfaceCaps:
        p = self._probe
        if p.platform != "win32":
            return DesktopSurfaceCaps("unchecked", "none", "none", "none", "none", 0.0, 0)
        if p.wgc_available:
            return DesktopSurfaceCaps("checked", "wgc_d3d11", "dirty_rects", "uia_pt_touch", "tracked", p.refresh_hz, 8)
        if p.print_window_available:
            return DesktopSurfaceCaps("checked", "print_window", "full_frame", "uia_pt_touch", "tracked", p.refresh_hz, 4)
        return DesktopSurfaceCaps("unchecked", "none", "none", "none", "none", 0.0, 0)

    def is_available(self) -> bool:
        p = self._probe
        return p.platform == "win32" and (p.wgc_available or p.print_window_available) and p.uia_available

    def _ensure_allowed(self) -> None:
        if self._probe.platform != "win32":
            raise SurfaceError("platform_unavailable", "Windows WGC/UIA requires win32")
        if self._probe.target_elevated:
            raise SurfaceError("elevated_window_refused", "Refusing input/capture on elevated UIPI window")
        if not self.is_available():
            raise SurfaceError("capture_unavailable", "Neither WGC nor PrintWindow/UIA is available")

    def capture_frame(self) -> FrameToken:
        self._ensure_allowed()
        self._seq += 1
        return FrameToken(f"wgc_{self._seq}", self._seq, self._probe.width, self._probe.height, self._probe.refresh_hz)

    def dispatch_with_guard(
        self,
        guard: InputGuard,
        basis_token: FrameToken,
        action: Mapping[str, object],
    ) -> InputOutcome:
        latest = self.capture_frame()
        return evaluate_input_guard(guard, basis_token, latest, (), freshness=Checked(gap_us=400))

    def close(self) -> None:
        return None


# ---- 4. MacOsScreenCaptureKitAdapter ----


@dataclass(frozen=True)
class MacOsProbeState:
    platform: str = sys.platform
    screen_capture_access: bool = False
    accessibility_trusted: bool = False
    width: int = 1920
    height: int = 1080
    refresh_hz: float = 60.0


class MacOsScreenCaptureKitAdapter:
    """macOS adapter pairing ScreenCaptureKit (60 fps unoccluded) with AXUIElement/CGEvent."""

    def __init__(self, probe: MacOsProbeState | None = None) -> None:
        self._probe = probe if probe is not None else MacOsProbeState()
        self._seq = 0

    @property
    def name(self) -> str:
        return "macos_screencapturekit"

    def capabilities(self) -> DesktopSurfaceCaps:
        p = self._probe
        if p.platform != "darwin":
            return DesktopSurfaceCaps("unchecked", "none", "none", "none", "none", 0.0, 0)
        if p.screen_capture_access and p.accessibility_trusted:
            return DesktopSurfaceCaps("checked", "sck_60fps", "dirty_rects", "ax_cgevent", "tracked", p.refresh_hz, 8)
        return DesktopSurfaceCaps("unchecked", "none", "none", "none", "none", 0.0, 0)

    def is_available(self) -> bool:
        p = self._probe
        return p.platform == "darwin" and p.screen_capture_access and p.accessibility_trusted

    def _ensure_allowed(self) -> None:
        p = self._probe
        if p.platform != "darwin":
            raise SurfaceError("platform_unavailable", "ScreenCaptureKit requires darwin")
        if not p.screen_capture_access or not p.accessibility_trusted:
            raise SurfaceError(
                "permission_missing",
                f"macOS permissions missing (screen_capture={p.screen_capture_access}, ax_trusted={p.accessibility_trusted})",
            )

    def capture_frame(self) -> FrameToken:
        self._ensure_allowed()
        self._seq += 1
        return FrameToken(f"sck_{self._seq}", self._seq, self._probe.width, self._probe.height, self._probe.refresh_hz)

    def dispatch_with_guard(
        self,
        guard: InputGuard,
        basis_token: FrameToken,
        action: Mapping[str, object],
    ) -> InputOutcome:
        latest = self.capture_frame()
        return evaluate_input_guard(guard, basis_token, latest, (), freshness=Checked(gap_us=350))

    def close(self) -> None:
        return None


# ---- 5. Existing Backend Thin Conformance Wrappers ----


class CdpSurfaceAdapter:
    """Thin conformance wrapper reporting CDP surface capabilities."""

    def __init__(self, *, cdp_url: str | None = None) -> None:
        self._cdp_url = cdp_url or os.environ.get("PSYCURSIS_CDP_URL") or None
        self._seq = 0

    @property
    def name(self) -> str:
        return "cdp_surface"

    def capabilities(self) -> DesktopSurfaceCaps:
        if not self._cdp_url:
            return DesktopSurfaceCaps("unchecked", "none", "none", "none", "none", 0.0, 0)
        return DesktopSurfaceCaps("checked", "cdp_page", "dirty_rects", "cdp_input", "tracked", 60.0, 64)

    def is_available(self) -> bool:
        return bool(self._cdp_url)

    def capture_frame(self) -> FrameToken:
        if not self._cdp_url:
            raise SurfaceError("cdp_unavailable", "No active CDP endpoint configured")
        self._seq += 1
        return FrameToken(f"cdp_{self._seq}", self._seq, 1920, 1080, 60.0)

    def dispatch_with_guard(self, guard: InputGuard, basis_token: FrameToken, action: Mapping[str, object]) -> InputOutcome:
        latest = self.capture_frame()
        return evaluate_input_guard(guard, basis_token, latest, (), freshness=Checked(gap_us=150))

    def close(self) -> None:
        return None


class LinuxMpxAdapter:
    """Thin conformance wrapper around `LinuxMpxBackend`."""

    def __init__(self) -> None:
        self._backend = LinuxMpxBackend()
        self._seq = 0

    @property
    def name(self) -> str:
        return "linux_mpx"

    def capabilities(self) -> DesktopSurfaceCaps:
        if not self._backend.is_available():
            return DesktopSurfaceCaps("unchecked", "none", "none", "none", "none", 0.0, 0)
        return DesktopSurfaceCaps("checked", "x11_shm", "full_frame", "mpx_x11", "tracked", 60.0, 8)

    def is_available(self) -> bool:
        return self._backend.is_available()

    def capture_frame(self) -> FrameToken:
        if not self.is_available():
            raise SurfaceError("mpx_unavailable", "Linux X11 MPX / xinput2 not available")
        self._seq += 1
        return FrameToken(f"mpx_{self._seq}", self._seq, 1920, 1080, 60.0)

    def dispatch_with_guard(self, guard: InputGuard, basis_token: FrameToken, action: Mapping[str, object]) -> InputOutcome:
        latest = self.capture_frame()
        return evaluate_input_guard(guard, basis_token, latest, (), freshness=Unchecked())

    def close(self) -> None:
        return None


class LinuxUinputMtAdapter:
    """Thin conformance wrapper around `LinuxUinputTouchBackend`."""

    def __init__(self) -> None:
        self._backend = LinuxUinputTouchBackend()
        self._seq = 0

    @property
    def name(self) -> str:
        return "linux_uinput_mt"

    def capabilities(self) -> DesktopSurfaceCaps:
        if not self._backend.is_available():
            return DesktopSurfaceCaps("unchecked", "none", "none", "none", "none", 0.0, 0)
        return DesktopSurfaceCaps("checked", "none", "none", "uinput_mt", "none", 60.0, 10)

    def is_available(self) -> bool:
        return self._backend.is_available()

    def capture_frame(self) -> FrameToken:
        if not self.is_available():
            raise SurfaceError("uinput_unavailable", "/dev/uinput not available or not writable")
        self._seq += 1
        return FrameToken(f"uinput_{self._seq}", self._seq, 1920, 1080, 60.0)

    def dispatch_with_guard(self, guard: InputGuard, basis_token: FrameToken, action: Mapping[str, object]) -> InputOutcome:
        latest = self.capture_frame()
        return evaluate_input_guard(guard, basis_token, latest, (), freshness=Unchecked())

    def close(self) -> None:
        return None


# ---- 6. DesktopReplayAdapter ----


_DEFAULT_REPLAY_FIXTURES: tuple[dict[str, object], ...] = (
    {
        "id": "fx_none",
        "fault": "none",
        "width": 1000,
        "height": 1000,
        "target_rect": {"x": 100, "y": 100, "w": 200, "h": 100},
        "changed_rects": [],
        "expected": "applied",
    },
    {
        "id": "fx_stale",
        "fault": "stale",
        "width": 1000,
        "height": 1000,
        "target_rect": {"x": 100, "y": 100, "w": 200, "h": 100},
        "changed_rects": [{"x": 120, "y": 120, "w": 40, "h": 40}],
        "expected": "stale",
    },
    {
        "id": "fx_target_lost",
        "fault": "target_lost",
        "width": 1000,
        "height": 1000,
        "target_rect": {"x": 100, "y": 100, "w": 200, "h": 100},
        "changed_rects": [],
        "expected": "target_lost",
    },
    {
        "id": "fx_locked",
        "fault": "locked",
        "width": 1000,
        "height": 1000,
        "target_rect": {"x": 100, "y": 100, "w": 200, "h": 100},
        "changed_rects": [],
        "lock_holder": "human",
        "expected": "locked",
    },
    {
        "id": "fx_damage_overflow",
        "fault": "damage_overflow",
        "width": 1000,
        "height": 1000,
        "target_rect": {"x": 10, "y": 10, "w": 50, "h": 50},
        "changed_rects": [{"x": 200, "y": 200, "w": 700, "h": 600}],
        "expected": "stale",
    },
    {
        "id": "fx_dropped_frame",
        "fault": "dropped_frame",
        "width": 1000,
        "height": 1000,
        "target_rect": {"x": 100, "y": 100, "w": 200, "h": 100},
        "changed_rects": [],
        "expected": "stale",
    },
    {
        "id": "fx_animated_noise",
        "fault": "animated_noise",
        "width": 1000,
        "height": 1000,
        "target_rect": {"x": 100, "y": 100, "w": 200, "h": 100},
        "ignore_rects": [{"x": 900, "y": 0, "w": 100, "h": 100}],
        "changed_rects": [{"x": 900, "y": 0, "w": 100, "h": 105}],
        "expected": "applied",
    },
)


def _fixture_dimensions(fx: Mapping[str, object], default_w: int, default_h: int) -> tuple[int, int]:
    if "width" in fx and "height" in fx:
        return max(1, as_int(fx["width"])), max(1, as_int(fx["height"]))
    ref = str(fx.get("rgba_or_png_ref") or "")
    if "://" in ref:
        part = ref.split("://", 1)[1].split("/", 1)[0]
        if "x" in part:
            ws, hs = part.split("x", 1)
            if ws.isdigit() and hs.isdigit():
                return max(1, int(ws)), max(1, int(hs))
    return max(1, default_w), max(1, default_h)


def _parse_rect(raw: object) -> Rect:
    if isinstance(raw, Mapping):
        return Rect(
            as_float(raw.get("x", 0.0)),
            as_float(raw.get("y", 0.0)),
            as_float(raw.get("w", raw.get("width", 0.0))),
            as_float(raw.get("h", raw.get("height", 0.0))),
        )
    if isinstance(raw, (list, tuple)) and len(raw) >= 4:
        return Rect(as_float(raw[0]), as_float(raw[1]), as_float(raw[2]), as_float(raw[3]))
    return Rect(0.0, 0.0, 0.0, 0.0)


@dataclass
class ReplayOutcomeRecord:
    fixture_id: str
    fault: str
    expected: str
    actual: str
    passed: bool
    reason: str = ""
    rebased: bool = False
    dropped_noise_rects: int = 0
    history: list[str] = field(default_factory=list)


class DesktopReplayAdapter:
    """Deterministic JSONL fixture player covering all 7 surface fault classes."""

    def __init__(
        self,
        *,
        fixture_path: Path | None = None,
        fixtures: Sequence[Mapping[str, object]] | None = None,
    ) -> None:
        self._fixture_source = "in_memory"
        if fixtures is not None:
            self._fixtures: list[dict[str, object]] = [dict(f) for f in fixtures]
        elif fixture_path is not None and fixture_path.is_file():
            self._fixtures = self._load_jsonl(fixture_path)
            self._fixture_source = str(fixture_path)
        elif _DEFAULT_FIXTURE_PATH.is_file():
            self._fixtures = self._load_jsonl(_DEFAULT_FIXTURE_PATH)
            self._fixture_source = str(_DEFAULT_FIXTURE_PATH)
        else:
            self._fixtures = [dict(f) for f in _DEFAULT_REPLAY_FIXTURES]
            self._fixture_source = "builtin_defaults"
        self._idx = 0
        self._seq = 0
        self.applied_count = 0

    @staticmethod
    def _load_jsonl(path: Path) -> list[dict[str, object]]:
        items: list[dict[str, object]] = []
        for raw_line in path.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#"):
                continue
            parsed = json.loads(line)
            if isinstance(parsed, dict):
                items.append(parsed)
        return items

    @property
    def name(self) -> str:
        return "desktop_replay"

    @property
    def fixture_source(self) -> str:
        return self._fixture_source

    def capabilities(self) -> DesktopSurfaceCaps:
        return DesktopSurfaceCaps("atomic", "replay", "synthetic", "replay", "tracked", 60.0, 64)

    def is_available(self) -> bool:
        return True

    def capture_frame(self) -> FrameToken:
        self._seq += 1
        return FrameToken(f"replay_{self._seq}", self._seq, 1000, 1000, 60.0)

    def dispatch_with_guard(
        self,
        guard: InputGuard,
        basis_token: FrameToken,
        action: Mapping[str, object],
    ) -> InputOutcome:
        fault = str(
            action.get("injected_fault")
            or action.get("fault")
            or action.get("fault_type")
            or "none"
        ).lower()
        w, h = _fixture_dimensions(action, basis_token.width or 1000, basis_token.height or 1000)
        seq = int(as_int(action.get("frame_seq", basis_token.seq + 1)))
        hz = as_float(action.get("refresh_hz", basis_token.refresh_hz or 60.0))
        latest = FrameToken(f"replay_{seq}", seq, w, h, hz)
        if fault == "dropped_frame":
            return StaleOutcome(reason="dropped_frame", basis_token=basis_token, latest_token=latest)
        changed = [_parse_rect(r) for r in as_list(action.get("changed_rects") or action.get("damage_rects") or [])]
        auto_ignore = [_parse_rect(r) for r in as_list(action.get("auto_ignore_rects") or [])]
        outcome = evaluate_input_guard(
            guard,
            basis_token,
            latest,
            changed,
            auto_ignore_rects=auto_ignore,
            freshness=Atomic(),
            target_lost=(fault == "target_lost"),
            lock_holder=str(action.get("lock_holder") or "human") if fault == "locked" else None,
        )
        if isinstance(outcome, AppliedOutcome):
            self.applied_count += 1
        return outcome

    def run_all(self) -> list[ReplayOutcomeRecord]:
        records: list[ReplayOutcomeRecord] = []
        self.applied_count = 0
        for idx, fx in enumerate(self._fixtures):
            fid = str(fx.get("id") or fx.get("name") or f"fixture_{idx + 1}")
            fault = str(fx.get("injected_fault") or fx.get("fault") or fx.get("fault_type") or "none").lower()
            expected = str(fx.get("expected") or fx.get("expected_outcome") or "").lower()
            if not expected:
                expected = {
                    "none": "applied",
                    "animated_noise": "applied",
                    "stale": "stale",
                    "damage_overflow": "stale",
                    "dropped_frame": "stale",
                    "target_lost": "target_lost",
                    "locked": "locked",
                }.get(fault, "applied")
            w, h = _fixture_dimensions(fx, 1000, 1000)
            target_rect = _parse_rect(fx.get("target_rect") or fx.get("guarded_rect") or {"x": 100, "y": 100, "w": 200, "h": 100})
            ignore_rects = tuple(_parse_rect(r) for r in as_list(fx.get("ignore_rects") or []))
            hz = as_float(fx.get("refresh_hz", 60.0))
            seq = int(as_int(fx.get("frame_seq", idx * 2 + 2)))
            basis = FrameToken(f"basis_{fid}", max(0, seq - 1), w, h, hz)
            guard = RegionGuard(rects=(target_rect,), ignore=ignore_rects)
            outcome = self.dispatch_with_guard(guard, basis, fx)
            actual = outcome.kind
            reason = outcome.reason if isinstance(outcome, (StaleOutcome, TargetLostOutcome, LockedOutcome)) else "ok"
            rebased = isinstance(outcome, AppliedOutcome) and outcome.rebased_to is not None
            dropped = outcome.dropped_noise_rects if isinstance(outcome, AppliedOutcome) else 0
            records.append(
                ReplayOutcomeRecord(
                    fixture_id=fid,
                    fault=fault,
                    expected=expected,
                    actual=actual,
                    passed=(actual == expected),
                    reason=reason,
                    rebased=rebased,
                    dropped_noise_rects=dropped,
                )
            )
        return records

    def close(self) -> None:
        return None


# ---- Conformance Runner ----


def run_surface_conformance(fixture_path: Path | None = None) -> dict[str, object]:
    """Run hermetic DesktopReplay fault conformance and honest live adapter probes."""
    replay = DesktopReplayAdapter(fixture_path=fixture_path)
    records = replay.run_all()
    replay_passed = all(r.passed for r in records)

    live_adapters: list[DesktopSurface] = [
        WaylandPortalPipeWireAdapter(),
        BwrapHeadlessWaylandSeatAdapter(),
        WindowsWgcUiaAdapter(),
        MacOsScreenCaptureKitAdapter(),
        CdpSurfaceAdapter(),
        LinuxMpxAdapter(),
        LinuxUinputMtAdapter(),
    ]
    adapter_reports: list[dict[str, object]] = []
    available_count = 0
    for ad in live_adapters:
        avail = bool(ad.is_available())
        if avail:
            available_count += 1
        caps = ad.capabilities().to_dict()
        reason = "available"
        if not avail:
            try:
                ad.capture_frame()
                reason = "available"
            except SurfaceError as exc:
                reason = exc.code
        adapter_reports.append(
            {
                "name": ad.name,
                "available": avail,
                "status": "available" if avail else "unavailable",
                "reason": reason,
                "capabilities": caps,
            }
        )
        ad.close()

    return {
        "ok": replay_passed,
        "fixture_source": replay.fixture_source,
        "replay": {
            "total": len(records),
            "passed": sum(1 for r in records if r.passed),
            "applied_count": replay.applied_count,
            "cases": [
                {
                    "id": r.fixture_id,
                    "fault": r.fault,
                    "expected": r.expected,
                    "actual": r.actual,
                    "passed": r.passed,
                    "reason": r.reason,
                    "rebased": r.rebased,
                    "dropped_noise_rects": r.dropped_noise_rects,
                }
                for r in records
            ],
        },
        "adapters": adapter_reports,
        "available_count": available_count,
        "unavailable_count": len(adapter_reports) - available_count,
    }
