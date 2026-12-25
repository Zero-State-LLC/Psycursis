"""Pluggable cursor backend implementations."""

from .base import CursorBackend
from .cdp import (
    AsyncWebSocketClient,
    CdpMultiPointerBackend,
    CdpMultiTabPool,
    close_cdp_tab,
    create_cdp_tab,
    list_cdp_targets,
)
from .cua_driver import CuaDriverBackend
from .mock import MockMultiCursorBackend
from .mpx_x11 import LinuxMpxBackend
from .multitouch import (
    LinuxUinputTouchBackend,
    WindowsSyntheticTouchBackend,
    build_mt_frame_events,
    create_os_multitouch_backend,
)
from .noca_lite import NocaLiteBackend, discover_noca_cli
from .windows_desktop import WindowsDesktopBackend

__all__ = [
    "AsyncWebSocketClient",
    "CdpMultiPointerBackend",
    "CdpMultiTabPool",
    "CuaDriverBackend",
    "CursorBackend",
    "LinuxMpxBackend",
    "LinuxUinputTouchBackend",
    "MockMultiCursorBackend",
    "NocaLiteBackend",
    "WindowsDesktopBackend",
    "WindowsSyntheticTouchBackend",
    "build_mt_frame_events",
    "close_cdp_tab",
    "create_cdp_tab",
    "create_os_multitouch_backend",
    "discover_noca_cli",
    "list_cdp_targets",
]
