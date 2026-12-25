"""Host display server and multi-cursor capability detection."""

from __future__ import annotations

import os
import sys
from typing import TYPE_CHECKING

from .models import BackendTier, Capabilities, ConflictPolicy, TargetWindow

if TYPE_CHECKING:
    from .backends.base import CursorBackend
    from .backends.cdp import CdpMultiPointerBackend
    from .backends.mpx_x11 import LinuxMpxBackend
    from .backends.multitouch import LinuxUinputTouchBackend, WindowsSyntheticTouchBackend


def detect_display_server() -> str:
    """Return the active display server identifier."""
    platform = sys.platform
    if platform == "win32":
        return "win32"
    if platform == "darwin":
        return "quartz"
    if platform.startswith("linux"):
        if os.environ.get("WAYLAND_DISPLAY"):
            return "wayland"
        if os.environ.get("DISPLAY"):
            return "x11"
        return "headless"
    return "unknown"


def detect_capabilities(
    primary_backend: CursorBackend,
    mpx_backend: LinuxMpxBackend | None = None,
    touch_backend: WindowsSyntheticTouchBackend | LinuxUinputTouchBackend | None = None,
    cdp_backend: CdpMultiPointerBackend | None = None,
    target_window: TargetWindow | None = None,
    conflict_policy: ConflictPolicy = ConflictPolicy.SWITCHED,
    max_cursors: int = 64,
) -> Capabilities:
    """Compute honest multi-cursor capabilities for the host + target."""
    os_name = sys.platform
    display_server = detect_display_server()
    available_tiers: list[str] = []
    notes: list[str] = []

    if primary_backend.is_available():
        available_tiers.append(primary_backend.name)

    primary_tools = primary_backend.list_tools()
    has_upstream_parallel_drag = "parallel_mouse_drag" in primary_tools

    if has_upstream_parallel_drag or (mpx_backend is not None and mpx_backend.is_available()):
        if BackendTier.LINUX_MPX.value not in available_tiers:
            available_tiers.append(BackendTier.LINUX_MPX.value)

    touch_available = touch_backend is not None and touch_backend.is_available()
    if touch_available and touch_backend is not None:
        available_tiers.append(touch_backend.name)

    cdp_active = cdp_backend is not None and cdp_backend.is_available()
    if cdp_active:
        available_tiers.append(BackendTier.CDP_BROWSER.value)

    # Determine parallel_drag_mode in escalation priority order.
    if cdp_active and cdp_backend is not None:
        parallel_drag_mode = f"cdp_{cdp_backend.mode}"
    elif has_upstream_parallel_drag:
        parallel_drag_mode = "x11_mpx"
    elif touch_available:
        parallel_drag_mode = "os_multitouch"
    else:
        parallel_drag_mode = "serialized_fallback"

    # Determine parallel_clicks characterization.
    if cdp_active:
        parallel_clicks = "true_parallel_cdp"
    elif has_upstream_parallel_drag:
        parallel_clicks = "parallel_x11_mpx"
    elif conflict_policy == ConflictPolicy.PARALLEL:
        parallel_clicks = "parallel_unserialized"
    else:
        parallel_clicks = "switched_atomic_mutex"

    # Honest OS/compositor notes.
    if display_server == "quartz":
        notes.append(
            "macOS WindowServer/SkyLight enforces a single global cursor and single AppKit "
            "drag/tracking state per window. Native simultaneous drags serialize unless the "
            "target is a Chromium/Electron window connected via CDP."
        )
        notes.append(
            "macOS TCC: ensure Terminal/IDE has Accessibility and Screen Recording permissions "
            "in System Settings → Privacy & Security for native cua-driver control."
        )
    elif display_server == "win32":
        notes.append(
            "Windows Win32 enforces a single mouse capture queue per thread; standard mouse "
            "clicks use Switched-mode atomic locking. True simultaneous drags require "
            "WindowsSyntheticTouchBackend (PT_TOUCH, up to 256 contacts) on touch-aware apps "
            "or CDP for Chromium/Electron."
        )
    elif display_server == "wayland":
        notes.append(
            "Wayland core protocol exposes one wl_pointer per wl_seat (no MPX equivalent). "
            "Multi-pointer injection depends on compositor support (e.g., libei/Sway/KDE). "
            "Simultaneous same-window drags work natively via wl_touch / uinput MT Protocol B "
            "on touch-aware apps, or via CDP for Chromium/Electron."
        )
    elif display_server == "x11":
        notes.append(
            "Linux X11 supports Multi-Pointer X (MPX / XInput2) for multiple virtual master "
            "pointers. Individual toolkits/widgets may still assume one drag/grab per window."
        )
    elif display_server == "headless":
        notes.append(
            "No X11 or Wayland display detected in environment. Use --backend mock for dry-run "
            "testing or attach a CDP endpoint for browser/Electron automation."
        )

    if parallel_drag_mode == "serialized_fallback":
        notes.append(
            "No true parallel drag backend is currently active for this target; "
            "cursor_parallel_drag will fall back to serialized execution under a window lock."
        )

    if target_window and target_window.cdp_url and not cdp_active:
        notes.append(
            f"Target specifies cdp_url={target_window.cdp_url}, but CDP backend is not yet connected."
        )

    if primary_backend.name == BackendTier.NOCA_LITE.value:
        notes.append(
            "NOCA Lite backend active: audited desktop control via `noca task view` / "
            "`noca task send`, 20-action batching per POST /actions call, and 30s state_id "
            "auto-refresh (cached 25s). Pair with --auto-connect or --cdp-url to layer "
            "64-cursor parallel CDP swarms alongside the NOCA desktop."
        )

    if primary_backend.name == BackendTier.WINDOWS_DESKTOP.value and primary_backend.is_available():
        notes.append(
            "Built-in Windows backend active: named controls are pressed and filled through UI Automation "
            "without moving the real mouse, also in covered windows. Actions from different cursors run one "
            "after another. Apps that expose no controls answer `background_unavailable`; "
            + (
                "--allow-foreground is on, so it may then borrow the real mouse and keyboard."
                if getattr(primary_backend, "allow_foreground", False)
                else "the real mouse and keyboard are never used unless --allow-foreground is set."
            )
        )

    if not available_tiers:
        notes.append(
            f"Primary {primary_backend.name} backend is unavailable on this host. Install cua-driver, "
            "run Psycursis on Windows itself, or use --backend mock."
        )

    return Capabilities(
        os=os_name,
        display_server=display_server,
        max_cursors=max_cursors,
        available_tiers=available_tiers,
        visual_multi_cursor=primary_backend.is_available(),
        parallel_ax_actions=primary_backend.is_available() and primary_backend.name != BackendTier.WINDOWS_DESKTOP.value,
        parallel_clicks=parallel_clicks,
        parallel_drag_mode=parallel_drag_mode,
        notes=notes,
    )
