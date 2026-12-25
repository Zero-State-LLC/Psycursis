"""Windows desktop primitives: window list, capture, input, and the human-takeover guard.

Importing this module is safe on every OS. Functions call Windows only when they are used.
"""

from __future__ import annotations

import ctypes
import logging
import ntpath
import time
from collections.abc import Callable
from typing import Any

from .win_com import POINT, RECT, lib, make_dpi_aware

logger = logging.getLogger(__name__)

_VP = ctypes.c_void_p
_INT = ctypes.c_int
_UINT = ctypes.c_uint

_WM_CHAR, _WM_COMMAND = 0x0102, 0x0111
_PUSH_BUTTONS = {0x0, 0x1, 0xB}  # plain, default, and drawn by the app itself
_WM_MOUSEMOVE, _WM_MOUSEWHEEL, _WM_MOUSEHWHEEL = 0x0200, 0x020A, 0x020E
_BUTTON_MESSAGES = {  # down, up, double-click, key flag
    "left": (0x0201, 0x0202, 0x0203, 0x0001),
    "right": (0x0204, 0x0205, 0x0206, 0x0002),
    "middle": (0x0207, 0x0208, 0x0209, 0x0010),
}
_BUTTON_INPUT = {"left": (0x0002, 0x0004), "right": (0x0008, 0x0010), "middle": (0x0020, 0x0040)}
_MOUSEEVENTF_MOVE, _MOUSEEVENTF_ABSOLUTE, _MOUSEEVENTF_VIRTUALDESK = 0x0001, 0x8000, 0x4000
_KEYEVENTF_KEYUP, _KEYEVENTF_UNICODE = 0x0002, 0x0004
_VK_ESCAPE = 0x1B

# Windows whose frameworks drop posted mouse messages. A posted click would silently do nothing.
_IGNORES_POSTED_CLICKS = (
    "Chrome_", "MozillaWindowClass", "ApplicationFrameWindow", "Windows.UI.", "Microsoft.UI.",
    "HwndWrapper[", "WinUIDesktopWin32WindowClass", "gdkWindowToplevel", "SALFRAME", "UnityWndClass",
    "CabinetWClass", "Progman", "WorkerW",
)


class BackgroundUnavailable(RuntimeError):
    """The action cannot be done without taking over the real mouse or keyboard."""

    def __init__(self, reason: str) -> None:
        super().__init__(
            f"background_unavailable: {reason} Nothing was sent. Use an element_token from window_state, "
            "or start Psycursis with --allow-foreground to let it borrow the real mouse and keyboard."
        )


class HumanTakeover(RuntimeError):
    """The person at the computer took control, so the action was stopped."""


class HumanGuard:
    """Decides, from pointer and key readings, whether the person has taken over.

    The readers are passed in, so the rules can be tested without a desktop.
    """

    def __init__(
        self,
        read_pointer: Callable[[], tuple[int, int]],
        read_escape: Callable[[], bool],
        clock: Callable[[], float] = time.monotonic,
        tolerance_px: int = 12,
        double_escape_s: float = 1.0,
    ) -> None:
        self._read_pointer = read_pointer
        self._read_escape = read_escape
        self._clock = clock
        self._tolerance = tolerance_px
        self._window = double_escape_s
        self._escape_at: float | None = None
        self._escape_down = False
        self._expected: tuple[int, int] | None = None
        self._read_escape()  # forget a press from before this action

    def expect_pointer(self, x: int, y: int) -> None:
        """Remember where Psycursis itself last put the real pointer."""
        self._expected = (x, y)

    def stop_reason(self) -> str | None:
        now = self._clock()
        down = self._read_escape()
        pressed, self._escape_down = down and not self._escape_down, down
        if pressed:
            if self._escape_at is not None and now - self._escape_at <= self._window:
                return "Esc was pressed twice"
            self._escape_at = now
        if self._expected is not None:
            x, y = self._read_pointer()
            if max(abs(x - self._expected[0]), abs(y - self._expected[1])) > self._tolerance:
                return "the mouse was moved"
        return None

    def check(self) -> None:
        reason = self.stop_reason()
        if reason is not None:
            raise HumanTakeover(f"Stopped: {reason}.")


def pointer_position() -> tuple[int, int]:
    pt = POINT()
    lib("user32").GetCursorPos(ctypes.byref(pt))
    return pt.x, pt.y


def escape_pressed() -> bool:
    """True if Esc is down, or was pressed since the last call."""
    fn = lib("user32").GetAsyncKeyState
    fn.restype = ctypes.c_short
    return bool(fn(_VK_ESCAPE) & 0x8001)


def new_guard() -> HumanGuard:
    return HumanGuard(pointer_position, escape_pressed)


def idle_seconds() -> float:
    """Seconds since the last mouse or keyboard input."""

    class LASTINPUTINFO(ctypes.Structure):
        _fields_ = [("cbSize", _UINT), ("dwTime", ctypes.c_uint32)]

    info = LASTINPUTINFO(ctypes.sizeof(LASTINPUTINFO), 0)
    lib("user32").GetLastInputInfo(ctypes.byref(info))
    ticks = lib("kernel32").GetTickCount() & 0xFFFFFFFF
    return ((ticks - info.dwTime) & 0xFFFFFFFF) / 1000.0


def wait_for_pause(quiet_s: float = 0.7, timeout_s: float = 10.0) -> None:
    """Let the person finish what they are doing before borrowing the mouse or keyboard."""
    deadline = time.monotonic() + timeout_s
    while idle_seconds() < quiet_s:
        if time.monotonic() >= deadline:
            raise HumanTakeover(f"You were still using the computer after {timeout_s:g} s, so nothing was done.")
        time.sleep(0.05)


# ---------------------------------------------------------------------------
# Windows
# ---------------------------------------------------------------------------


def _window_text(hwnd: int) -> str:
    user32 = lib("user32")
    user32.GetWindowTextW.argtypes = [_VP, ctypes.c_wchar_p, _INT]
    buf = ctypes.create_unicode_buffer(512)
    user32.GetWindowTextW(hwnd, buf, 512)
    return buf.value


def class_name(hwnd: int) -> str:
    user32 = lib("user32")
    user32.GetClassNameW.argtypes = [_VP, ctypes.c_wchar_p, _INT]
    buf = ctypes.create_unicode_buffer(256)
    user32.GetClassNameW(hwnd, buf, 256)
    return buf.value


def window_pid(hwnd: int) -> int:
    pid = ctypes.c_uint32()
    fn = lib("user32").GetWindowThreadProcessId
    fn.argtypes = [_VP, _VP]
    fn(hwnd, ctypes.byref(pid))
    return pid.value


def _process_name(pid: int) -> str:
    kernel32 = lib("kernel32")
    kernel32.OpenProcess.restype = _VP
    kernel32.OpenProcess.argtypes = [ctypes.c_uint32, _INT, ctypes.c_uint32]
    kernel32.QueryFullProcessImageNameW.argtypes = [_VP, ctypes.c_uint32, ctypes.c_wchar_p, _VP]
    kernel32.CloseHandle.argtypes = [_VP]
    handle = kernel32.OpenProcess(0x1000, 0, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        return ""
    try:
        size = ctypes.c_uint32(1024)
        buf = ctypes.create_unicode_buffer(size.value)
        ok = kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size))
        return ntpath.basename(buf.value) if ok else ""
    finally:
        kernel32.CloseHandle(handle)


def window_rect(hwnd: int) -> tuple[int, int, int, int]:
    """Return left, top, width and height in screen pixels."""
    rect = RECT()
    fn = lib("user32").GetWindowRect
    fn.argtypes = [_VP, _VP]
    if not fn(hwnd, ctypes.byref(rect)):
        raise LookupError(f"Window {hwnd} no longer exists")
    return rect.left, rect.top, rect.right - rect.left, rect.bottom - rect.top


def is_minimized(hwnd: int) -> bool:
    fn = lib("user32").IsIconic
    fn.argtypes = [_VP]
    return bool(fn(hwnd))


def is_frozen(hwnd: int) -> bool:
    """True when an app has not reacted to anything for some seconds."""
    fn = lib("user32").IsHungAppWindow
    fn.argtypes = [_VP]
    return bool(fn(hwnd))


def foreground_window() -> int:
    fn = lib("user32").GetForegroundWindow
    fn.restype = _VP
    return int(fn() or 0)


def _is_cloaked(hwnd: int) -> bool:
    """True for windows Windows itself hides: other virtual desktops and suspended store apps."""
    value = _INT()
    fn = lib("dwmapi").DwmGetWindowAttribute
    fn.argtypes = [_VP, _UINT, _VP, _UINT]
    return fn(hwnd, 14, ctypes.byref(value), 4) == 0 and value.value != 0


def list_windows() -> list[dict[str, Any]]:
    """List the windows a person could switch to, front to back."""
    user32 = lib("user32")
    user32.IsWindowVisible.argtypes = [_VP]
    proto = getattr(ctypes, "WINFUNCTYPE")(_INT, _VP, _VP)  # noqa: B009 - absent from non-Windows type stubs
    handles: list[int] = []

    def visit(hwnd: int, _param: int) -> int:
        handles.append(int(hwnd))
        return 1

    callback = proto(visit)
    user32.EnumWindows.argtypes = [proto, _VP]
    user32.EnumWindows(callback, None)
    active = foreground_window()
    windows = []
    for hwnd in handles:
        title = _window_text(hwnd) if user32.IsWindowVisible(hwnd) else ""
        if not title or _is_cloaked(hwnd) or class_name(hwnd) == "Progman":
            continue
        try:
            left, top, width, height = window_rect(hwnd)
        except LookupError as exc:
            logger.debug("Skipping window hwnd=%s with unavailable rect: %s", hwnd, exc)
            continue
        if width <= 0 or height <= 0:
            continue
        pid = window_pid(hwnd)
        windows.append({
            "window_id": hwnd,
            "pid": pid,
            "app": _process_name(pid),
            "title": title,
            "frame": [left, top, width, height],
            "minimized": is_minimized(hwnd),
            "foreground": hwnd == active,
        })
    return windows


def child_at(hwnd: int, screen_x: int, screen_y: int) -> tuple[int, int, int]:
    """Find the deepest visible child at a screen point, and that point in its own coordinates."""
    user32 = lib("user32")
    user32.ScreenToClient.argtypes = [_VP, _VP]
    user32.ChildWindowFromPointEx.argtypes = [_VP, POINT, _UINT]
    user32.ChildWindowFromPointEx.restype = _VP
    current = hwnd
    while True:
        pt = POINT(screen_x, screen_y)
        user32.ScreenToClient(current, ctypes.byref(pt))
        child = int(user32.ChildWindowFromPointEx(current, pt, 0x0001 | 0x0002) or 0)  # skip hidden, disabled
        if not child or child == current:
            return current, pt.x, pt.y
        current = child


def shows_at(hwnd: int, screen_x: float, screen_y: float) -> bool:
    """True when a window, and not another one covering it, is what a person sees at a point."""
    user32 = lib("user32")
    user32.WindowFromPoint.argtypes, user32.WindowFromPoint.restype = [POINT], _VP
    user32.GetAncestor.argtypes, user32.GetAncestor.restype = [_VP, _UINT], _VP
    seen = user32.WindowFromPoint(POINT(round(screen_x), round(screen_y)))
    return bool(seen) and user32.GetAncestor(seen, 2) == user32.GetAncestor(hwnd, 2)


def _post(hwnd: int, message: int, wparam: int, lparam: int) -> None:
    fn = lib("user32").PostMessageW
    fn.argtypes = [_VP, _UINT, ctypes.c_size_t, ctypes.c_ssize_t]
    if not fn(hwnd, message, wparam, lparam):
        code = getattr(ctypes, "get_last_error")()  # noqa: B009 - absent from non-Windows type stubs
        hint = " (that app runs as administrator)" if code == 5 else ""
        raise OSError(f"Windows refused the message: error {code}{hint}")


def takes_input(hwnd: int) -> bool:
    """False while a control or a window it is in is disabled, as an app does behind its own dialog.

    Messages reach such a window all the same, so without this check they would do what a person cannot.
    """
    user32 = lib("user32")
    user32.IsWindowEnabled.argtypes = [_VP]
    user32.GetAncestor.argtypes, user32.GetAncestor.restype = [_VP, _UINT], _VP
    current = hwnd
    while current:
        if not user32.IsWindowEnabled(current):
            return False
        current = int(user32.GetAncestor(current, 1) or 0)  # the parent; at the end the desktop, then none
    return True


def press_quietly(control: int) -> bool:
    """Press a classic push button by telling its window, which never moves the focus.

    A real click, and also UI Automation, first focuses such a button and so brings its window forward.
    """
    user32 = lib("user32")
    user32.GetWindowLongW.argtypes = [_VP, _INT]
    user32.GetParent.argtypes, user32.GetParent.restype = [_VP], _VP
    user32.GetDlgCtrlID.argtypes = [_VP]
    if class_name(control) != "Button" or user32.GetWindowLongW(control, -16) & 0xF not in _PUSH_BUTTONS:
        return False
    parent = user32.GetParent(control)
    if not parent:
        return False
    _post(parent, _WM_COMMAND, _pack(user32.GetDlgCtrlID(control), 0), control)  # 0: it was clicked
    return True


def give_focus_back(before: int, hwnd: int, wait_s: float = 0.12) -> bool:
    """Return the focus if an app took it while it was used. True when the person has it (again)."""
    if not before or window_pid(before) == window_pid(hwnd):
        return True
    deadline = time.monotonic() + wait_s
    while time.monotonic() < deadline:
        now = foreground_window()
        if now and window_pid(now) == window_pid(hwnd):
            user32 = lib("user32")
            user32.SetForegroundWindow.argtypes = [_VP]
            user32.SetForegroundWindow(before)
            time.sleep(0.03)
            return foreground_window() == before
        time.sleep(0.005)
    return True


def _pack(low: int, high: int) -> int:
    return ((high & 0xFFFF) << 16) | (low & 0xFFFF)


def post_click(hwnd: int, screen_x: int, screen_y: int, button: str, clicks: int) -> None:
    """Click a classic window in the background, without moving the real pointer."""
    for handle in (hwnd, child_at(hwnd, screen_x, screen_y)[0]):
        name = class_name(handle)
        if name.startswith(_IGNORES_POSTED_CLICKS):
            raise BackgroundUnavailable(f"{name!r} windows ignore clicks sent in the background.")
    target, x, y = child_at(hwnd, screen_x, screen_y)
    down, up, double, flag = _BUTTON_MESSAGES[button]
    where = _pack(x, y)
    _post(target, _WM_MOUSEMOVE, 0, where)
    for n in range(clicks):
        _post(target, double if n % 2 else down, flag, where)
        _post(target, up, 0, where)


def post_scroll(hwnd: int, screen_x: int, screen_y: int, dx: float, dy: float) -> None:
    """Scroll in the background. Positive `dy` moves down the page, as in a browser."""
    target = child_at(hwnd, screen_x, screen_y)[0]
    where = _pack(screen_x, screen_y)
    if dy:
        _post(target, _WM_MOUSEWHEEL, _pack(0, int(-dy)), where)
    if dx:
        _post(target, _WM_MOUSEHWHEEL, _pack(0, int(dx)), where)


def _utf16_units(text: str) -> list[int]:
    raw = text.replace("\r\n", "\n").replace("\n", "\r").encode("utf-16-le")
    return [int.from_bytes(raw[i : i + 2], "little") for i in range(0, len(raw), 2)]


def post_text(hwnd: int, text: str) -> None:
    """Send characters to one control in the background."""
    for unit in _utf16_units(text):
        _post(hwnd, _WM_CHAR, unit, 1)


def focused_control(hwnd: int) -> int:
    """The control that has keyboard focus inside a window's own thread, or 0."""

    class GUITHREADINFO(ctypes.Structure):
        _fields_ = [
            ("cbSize", _UINT), ("flags", _UINT), ("hwndActive", _VP), ("hwndFocus", _VP),
            ("hwndCapture", _VP), ("hwndMenuOwner", _VP), ("hwndMoveSize", _VP), ("hwndCaret", _VP),
            ("rcCaret", RECT),
        ]

    user32 = lib("user32")
    user32.GetWindowThreadProcessId.argtypes = [_VP, _VP]
    thread = user32.GetWindowThreadProcessId(hwnd, None)
    info = GUITHREADINFO()
    info.cbSize = ctypes.sizeof(info)
    if not user32.GetGUIThreadInfo(thread, ctypes.byref(info)):
        return 0
    return int(info.hwndFocus or 0)


# ---------------------------------------------------------------------------
# Real input: only with --allow-foreground, and only until the person moves
# ---------------------------------------------------------------------------


class _MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", ctypes.c_long), ("dy", ctypes.c_long), ("mouseData", ctypes.c_uint32),
        ("dwFlags", ctypes.c_uint32), ("time", ctypes.c_uint32), ("dwExtraInfo", ctypes.c_size_t),
    ]


class _KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", ctypes.c_ushort), ("wScan", ctypes.c_ushort), ("dwFlags", ctypes.c_uint32),
        ("time", ctypes.c_uint32), ("dwExtraInfo", ctypes.c_size_t),
    ]


class _INPUTUNION(ctypes.Union):
    _fields_ = [("mi", _MOUSEINPUT), ("ki", _KEYBDINPUT)]


class _INPUT(ctypes.Structure):
    _fields_ = [("type", ctypes.c_uint32), ("u", _INPUTUNION)]


def _send(*inputs: _INPUT) -> None:
    batch = (_INPUT * len(inputs))(*inputs)
    sent = lib("user32").SendInput(len(inputs), ctypes.byref(batch), ctypes.sizeof(_INPUT))
    if sent != len(inputs):
        raise OSError("Windows blocked the input. A locked screen or an administrator window can cause this.")


def _mouse(flags: int, x: int = 0, y: int = 0) -> _INPUT:
    return _INPUT(0, _INPUTUNION(mi=_MOUSEINPUT(x, y, 0, flags, 0, 0)))


def move_real_pointer(x: int, y: int) -> None:
    metric = lib("user32").GetSystemMetrics
    left, top, width, height = (metric(i) for i in (76, 77, 78, 79))  # the whole virtual screen
    _send(_mouse(
        _MOUSEEVENTF_MOVE | _MOUSEEVENTF_ABSOLUTE | _MOUSEEVENTF_VIRTUALDESK,
        (x - left) * 65536 // max(1, width) + 32768 // max(1, width),
        (y - top) * 65536 // max(1, height) + 32768 // max(1, height),
    ))


def bring_to_front(hwnd: int) -> None:
    """Bring a window forward, but never while the person is typing or moving the mouse."""
    if foreground_window() == hwnd:
        return
    wait_for_pause()
    user32 = lib("user32")
    user32.SetForegroundWindow.argtypes = [_VP]
    user32.ShowWindow.argtypes = [_VP, _INT]
    if is_minimized(hwnd):
        user32.ShowWindow(hwnd, 9)
    user32.SetForegroundWindow(hwnd)
    deadline = time.monotonic() + 1.0
    while foreground_window() != hwnd:
        if time.monotonic() > deadline:
            raise OSError("Windows did not let that window come to the front, so nothing was sent")
        time.sleep(0.02)


def real_click(x: int, y: int, button: str, clicks: int) -> None:
    make_dpi_aware()
    wait_for_pause()
    guard = new_guard()
    before = pointer_position()
    move_real_pointer(x, y)
    guard.expect_pointer(x, y)
    down, up = _BUTTON_INPUT[button]
    for _ in range(clicks):
        guard.check()
        _send(_mouse(down), _mouse(up))
        time.sleep(0.04)
    if guard.stop_reason() is None:
        move_real_pointer(*before)


def real_drag(x1: int, y1: int, x2: int, y2: int, steps: int, duration_ms: int, button: str) -> None:
    """Drag with the real pointer. The button is always released, also when the person takes over."""
    make_dpi_aware()
    wait_for_pause()
    guard = new_guard()
    down, up = _BUTTON_INPUT[button]
    move_real_pointer(x1, y1)
    guard.expect_pointer(x1, y1)
    time.sleep(0.05)
    guard.check()
    _send(_mouse(down))
    try:
        for step in range(1, max(2, steps) + 1):
            t = step / max(2, steps)
            x, y = round(x1 + (x2 - x1) * t), round(y1 + (y2 - y1) * t)
            move_real_pointer(x, y)
            guard.expect_pointer(x, y)
            time.sleep(max(0.008, duration_ms / 1000.0 / max(2, steps)))
            guard.check()
    finally:
        _send(_mouse(up))


def real_text(text: str) -> None:
    wait_for_pause()
    guard = new_guard()
    for unit in _utf16_units(text):
        guard.check()
        _send(
            _INPUT(1, _INPUTUNION(ki=_KEYBDINPUT(0, unit, _KEYEVENTF_UNICODE, 0, 0))),
            _INPUT(1, _INPUTUNION(ki=_KEYBDINPUT(0, unit, _KEYEVENTF_UNICODE | _KEYEVENTF_KEYUP, 0, 0))),
        )


# ---------------------------------------------------------------------------
# Capture
# ---------------------------------------------------------------------------


def capture(hwnd: int | None = None, max_side: int = 1568) -> dict[str, Any]:
    """Capture a window (also when it is covered) or the whole desktop as RGB pixels."""
    make_dpi_aware()
    user32, gdi32 = lib("user32"), lib("gdi32")
    for fn in (user32.GetDC, user32.GetWindowDC, gdi32.CreateCompatibleDC, gdi32.CreateCompatibleBitmap,
               gdi32.SelectObject):
        fn.restype = _VP
    user32.GetDC.argtypes = user32.GetWindowDC.argtypes = gdi32.CreateCompatibleDC.argtypes = [_VP]
    user32.ReleaseDC.argtypes = [_VP, _VP]
    user32.PrintWindow.argtypes = [_VP, _VP, _UINT]
    gdi32.CreateCompatibleBitmap.argtypes = [_VP, _INT, _INT]
    gdi32.SelectObject.argtypes = [_VP, _VP]
    gdi32.DeleteObject.argtypes = gdi32.DeleteDC.argtypes = [_VP]
    gdi32.SetStretchBltMode.argtypes = [_VP, _INT]
    gdi32.StretchBlt.argtypes = [_VP, _INT, _INT, _INT, _INT, _VP, _INT, _INT, _INT, _INT, ctypes.c_uint32]
    gdi32.GetDIBits.argtypes = [_VP, _VP, _UINT, _UINT, _VP, _VP, _UINT]

    if hwnd is None:
        left, top, width, height = (user32.GetSystemMetrics(i) for i in (76, 77, 78, 79))
    else:
        if is_minimized(hwnd):
            raise RuntimeError("That window is minimized, so Windows has no picture of it")
        left, top, width, height = window_rect(hwnd)
    scale = min(1.0, max_side / max(width, height, 1))
    out_w, out_h = max(1, round(width * scale)), max(1, round(height * scale))

    screen = user32.GetDC(None)
    source, small = gdi32.CreateCompatibleDC(screen), gdi32.CreateCompatibleDC(screen)
    big_bmp = gdi32.CreateCompatibleBitmap(screen, width, height)
    small_bmp = gdi32.CreateCompatibleBitmap(screen, out_w, out_h)
    old_big, old_small = gdi32.SelectObject(source, big_bmp), gdi32.SelectObject(small, small_bmp)
    try:
        if hwnd is None:
            ok = gdi32.StretchBlt(source, 0, 0, width, height, screen, left, top, width, height, 0x00CC0020)
        else:
            ok = user32.PrintWindow(hwnd, source, 2)  # PW_RENDERFULLCONTENT
        gdi32.SetStretchBltMode(small, 4)  # HALFTONE
        ok = ok and gdi32.StretchBlt(small, 0, 0, out_w, out_h, source, 0, 0, width, height, 0x00CC0020)
        header = (ctypes.c_int32 * 11)(40, out_w, -out_h, 1 | (32 << 16), 0, 0, 0, 0, 0, 0, 0)
        pixels = (ctypes.c_ubyte * (out_w * out_h * 4))()
        gdi32.SelectObject(small, old_small)
        lines = gdi32.GetDIBits(screen, small_bmp, 0, out_h, pixels, header, 0)
    finally:
        gdi32.SelectObject(source, old_big)
        gdi32.SelectObject(small, old_small)
        for obj in (big_bmp, small_bmp):
            gdi32.DeleteObject(obj)
        for dc in (source, small):
            gdi32.DeleteDC(dc)
        user32.ReleaseDC(None, screen)
    if not ok or lines != out_h:
        raise RuntimeError("Windows could not capture that window")
    bgra = bytes(pixels)
    rgb = bytearray(out_w * out_h * 3)
    rgb[0::3], rgb[1::3], rgb[2::3] = bgra[2::4], bgra[1::4], bgra[0::4]
    return {"rgb": bytes(rgb), "width": out_w, "height": out_h, "scale": scale, "origin": [left, top]}
