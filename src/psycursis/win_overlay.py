"""Labelled cursors and folder tags drawn over the Windows desktop.

Each cursor or tag is its own small click-through window, so moving one costs a single
`SetWindowPos` instead of repainting the screen. Windows leaves them out of every capture, and the
thread sleeps completely while nothing moves.
"""

from __future__ import annotations

import ctypes
import queue
import threading
import time
from typing import Any

from ._types import as_float, as_int
from .win_com import POINT, is_windows, lib, make_dpi_aware
from .win_desktop import shows_at

_VP = ctypes.c_void_p
_INT = ctypes.c_int
_UINT = ctypes.c_uint
# layered, transparent to clicks, on top, no taskbar button, never focused
_EX_STYLE = 0x00080000 | 0x00000020 | 0x00000008 | 0x00000080 | 0x08000000
_WS_POPUP = 0x80000000
EXCLUDE_FROM_CAPTURE = 0x11
_ARROW = ((2.0, 1.0), (2.0, 21.0), (7.2, 16.4), (10.8, 24.2), (14.6, 22.4), (11.0, 14.8), (17.8, 14.2))
_HEIGHT = 30


def parse_color(text: str) -> tuple[int, int, int]:
    raw = text.lstrip("#")
    if len(raw) != 6:
        return 34, 211, 238
    return int(raw[0:2], 16), int(raw[2:4], 16), int(raw[4:6], 16)


def _inside(x: float, y: float, poly: tuple[tuple[float, float], ...]) -> bool:
    hit = False
    j = len(poly) - 1
    for i, (xi, yi) in enumerate(poly):
        xj, yj = poly[j]
        if (yi > y) != (yj > y) and x < (xj - xi) * (y - yi) / (yj - yi) + xi:
            hit = not hit
        j = i
    return hit


def paint_arrow(pixels: bytearray, width: int, color: tuple[int, int, int]) -> None:
    """Draw an antialiased pointer with a white edge into premultiplied BGRA pixels."""
    offsets = (0.17, 0.5, 0.83)
    for y in range(min(_HEIGHT, 27)):
        for x in range(min(width, 22)):
            fill = edge = 0
            for oy in offsets:
                for ox in offsets:
                    px, py = x + ox, y + oy
                    if not _inside(px, py, _ARROW):
                        continue
                    near = all(_inside(px + dx, py + dy, _ARROW) for dx, dy in ((1.3, 0), (-1.3, 0), (0, 1.3), (0, -1.3)))
                    fill, edge = (fill + 1, edge) if near else (fill, edge + 1)
            if fill or edge:
                at = (y * width + x) * 4
                for channel, value in enumerate((color[2], color[1], color[0])):
                    pixels[at + channel] = (value * fill + 255 * edge) // 9
                pixels[at + 3] = 255 * (fill + edge) // 9


class DesktopOverlay:
    """Shows cursors and tags at screen positions. Safe to call from any thread.

    This is the plain look, for displays without OpenGL 3.3. `win_glow.GlowOverlay` draws the same
    things with the browser overlay's effects.
    """

    look = "plain"

    def __init__(self, exclude_from_capture: bool = True) -> None:
        self._exclude = exclude_from_capture
        self._commands: queue.SimpleQueue[tuple[Any, ...]] = queue.SimpleQueue()
        self._ready = threading.Event()
        self._thread: threading.Thread | None = None
        self._wake: Any = None
        self._error: BaseException | None = None
        self._sprites: dict[str, dict[str, object]] = {}

    def start(self) -> None:
        if self._thread is not None:
            return
        if not is_windows():
            raise RuntimeError("The desktop overlay needs Windows")
        self._thread = threading.Thread(target=self._run, name="psycursis-overlay", daemon=True)
        self._thread.start()
        self._ready.wait(10.0)
        if self._error is not None:
            raise RuntimeError(f"The desktop overlay could not start: {self._error}")

    @property
    def failed(self) -> bool:
        """True once the drawing thread has stopped because of an error."""
        return self._error is not None

    def show(
        self, key: str, text: str, color: str, x: float, y: float, *,
        arrow: bool = True, over: int = 0, anchor: tuple[float, float] | None = None, ttl_s: float = 0.0,
        born_at: tuple[float, float] | None = None, carries: dict[str, object] | None = None,
    ) -> None:
        """Add or replace a cursor (`arrow=True`) or a plain tag, with its tip at a screen point.

        With `over`, it is visible only while that window can be seen at `anchor` (or at the tip), so
        it never floats on top of an unrelated app. With `ttl_s`, it goes away by itself. A cursor with
        `born_at` splits off from that point, and one that `carries` a picture takes it along.
        """
        self._send(
            "show", key, text[:40], parse_color(color), float(x), float(y),
            {"arrow": arrow, "over": over, "anchor": anchor, "ttl_s": ttl_s, "born_at": born_at, "carries": carries},
        )

    def glide(self, key: str, x: float, y: float, duration_ms: int = 0) -> None:
        self._send("glide", key, float(x), float(y), duration_ms / 1000.0)

    def hide(self, key: str) -> None:
        self._send("hide", key)

    def clear(self, prefix: str = "") -> None:
        """Remove everything, or everything whose key starts with `prefix`."""
        self._send("clear", prefix)

    def pulse(self, x: float, y: float, color: str, radius: float = 46.0, over: int = 0) -> None:
        """A ring where something was picked up, pressed or put down."""

    def beam(
        self, start: tuple[float, float], end: tuple[float, float], color: str, *,
        key: str = "", seconds: float = 1.0, over: tuple[int, int] = (0, 0),
    ) -> None:
        """A path between two points. With a key it stays, as a plan; without one a packet flies along it."""

    def shadows(self, boxes: list[tuple[float, float, float, float]]) -> None:
        """Boxes (left, top, width, height) that block the light of the cursors."""

    def merge(self, prefix: str, x: float, y: float) -> None:
        """Cursors whose key starts with `prefix` flow together at a point and are gone."""
        self.clear(prefix)

    def flush(self, timeout_s: float = 3.0) -> int:
        """Wait until everything sent so far is on screen. Returns how many items can be seen."""
        done = threading.Event()
        self._send("sync", done)
        while not done.wait(0.05) and not self.failed and timeout_s > 0:
            timeout_s -= 0.05
        return sum(1 for sprite in list(self._sprites.values()) if sprite["visible"])

    def close(self) -> None:
        thread, self._thread = self._thread, None
        if thread is not None:
            self._send("quit")
            thread.join(3.0)

    def _send(self, *command: object) -> None:
        if self.failed:
            return
        self._commands.put(command)
        if self._wake:
            lib("kernel32").SetEvent(self._wake)

    # -- everything below runs on the overlay thread ------------------------------------------

    def _run(self) -> None:
        try:
            self._setup_waiting()
            self._setup()
        except BaseException as exc:
            self._error = exc
            self._ready.set()
            return
        self._ready.set()
        try:
            self._loop()
        except (OSError, RuntimeError, ValueError, ArithmeticError, LookupError) as exc:
            self._error = exc  # drawing is decoration: the work goes on without it
        finally:
            self._teardown()
            wake, self._wake = self._wake, None
            lib("kernel32").CloseHandle(wake)

    def _loop(self) -> None:
        user32 = lib("user32")
        message = (ctypes.c_byte * 64)()
        handles = (_VP * 1)(self._wake)
        while True:
            user32.MsgWaitForMultipleObjects(1, handles, 0, self._wait_ms(), 0x04FF)
            while user32.PeekMessageW(ctypes.byref(message), None, 0, 0, 1):
                user32.DispatchMessageW(ctypes.byref(message))
            waiting: list[threading.Event] = []
            while True:
                try:
                    command = self._commands.get_nowait()
                except queue.Empty:
                    break
                if command[0] == "quit":
                    return
                if command[0] == "sync":
                    waiting.append(command[1])
                else:
                    self._handle(command)
            self._tick(time.perf_counter())
            for event in waiting:
                event.set()

    def _setup_waiting(self) -> None:
        make_dpi_aware()
        user32, kernel32 = lib("user32"), lib("kernel32")
        user32.MsgWaitForMultipleObjects.argtypes = [ctypes.c_uint32, _VP, _INT, ctypes.c_uint32, ctypes.c_uint32]
        user32.PeekMessageW.argtypes = [_VP, _VP, _UINT, _UINT, _UINT]
        user32.DispatchMessageW.argtypes = [_VP]
        kernel32.CreateEventW.restype = _VP
        kernel32.SetEvent.argtypes = kernel32.CloseHandle.argtypes = [_VP]
        self._wake = kernel32.CreateEventW(None, 0, 0, None)

    def _wait_ms(self) -> int:
        """How long the thread may sleep when nobody sends anything."""
        sprites = self._sprites.values()
        if any(s["until"] for s in sprites):
            return 8
        return 150 if any(s["over"] or s["expires"] for s in sprites) else 0xFFFFFFFF

    def _tick(self, now: float) -> None:
        self._animate(now)
        self._refresh(now)

    def _teardown(self) -> None:
        for key in list(self._sprites):
            self._remove(key)

    def _setup(self) -> None:
        user32, gdi32 = lib("user32"), lib("gdi32")
        user32.CreateWindowExW.restype = _VP
        user32.CreateWindowExW.argtypes = [
            ctypes.c_uint32, ctypes.c_wchar_p, ctypes.c_wchar_p, ctypes.c_uint32,
            _INT, _INT, _INT, _INT, _VP, _VP, _VP, _VP,
        ]
        user32.DestroyWindow.argtypes = [_VP]
        user32.ShowWindow.argtypes = [_VP, _INT]
        user32.SetWindowPos.argtypes = [_VP, _VP, _INT, _INT, _INT, _INT, _UINT]
        user32.SetWindowDisplayAffinity.argtypes = [_VP, ctypes.c_uint32]
        user32.UpdateLayeredWindow.argtypes = [_VP, _VP, _VP, _VP, _VP, _VP, ctypes.c_uint32, _VP, ctypes.c_uint32]
        user32.GetDC.restype = _VP
        user32.GetDC.argtypes = [_VP]
        user32.ReleaseDC.argtypes = [_VP, _VP]
        user32.DrawTextW.argtypes = [_VP, ctypes.c_wchar_p, _INT, _VP, _UINT]
        for fn in (gdi32.CreateCompatibleDC, gdi32.CreateDIBSection, gdi32.SelectObject, gdi32.CreateFontW):
            fn.restype = _VP
        gdi32.CreateCompatibleDC.argtypes = gdi32.DeleteDC.argtypes = gdi32.DeleteObject.argtypes = [_VP]
        gdi32.SelectObject.argtypes = [_VP, _VP]
        gdi32.CreateDIBSection.argtypes = [_VP, _VP, _UINT, _VP, _VP, ctypes.c_uint32]
        gdi32.SetBkMode.argtypes = [_VP, _INT]
        gdi32.SetTextColor.argtypes = [_VP, ctypes.c_uint32]
        gdi32.GetTextExtentPoint32W.argtypes = [_VP, ctypes.c_wchar_p, _INT, _VP]

    def _handle(self, command: tuple[Any, ...]) -> None:
        kind = command[0]
        if kind == "show":
            _, key, text, color, x, y, extra = command
            self._remove(key)
            self._create(key, text, color, x, y, extra["arrow"])
            if key in self._sprites:
                expires = time.perf_counter() + extra["ttl_s"] if extra["ttl_s"] else 0.0
                self._sprites[key].update(over=extra["over"], anchor=extra["anchor"], expires=expires)
        elif kind == "glide" and command[1] in self._sprites:
            _, key, x, y, seconds = command
            sprite = self._sprites[key]
            now = time.perf_counter()
            sprite.update(start=(sprite["x"], sprite["y"]), end=(x, y), since=now, until=now + max(0.001, seconds))
        elif kind == "hide":
            self._remove(command[1])
        elif kind == "clear":
            for key in list(self._sprites):
                if key.startswith(command[1]):
                    self._remove(key)

    def _animate(self, now: float) -> None:
        for sprite in self._sprites.values():
            until = as_float(sprite["until"])
            if not until:
                continue
            since = as_float(sprite["since"])
            t = min(1.0, (now - since) / (until - since))
            eased = t * t * t * (10.0 - 15.0 * t + 6.0 * t * t)  # minimum jerk, as in the browser overlay
            raw_s, raw_e = sprite["start"], sprite["end"]
            if not (isinstance(raw_s, tuple) and len(raw_s) == 2 and isinstance(raw_e, tuple) and len(raw_e) == 2):
                continue
            x0, y0 = as_float(raw_s[0]), as_float(raw_s[1])
            x1, y1 = as_float(raw_e[0]), as_float(raw_e[1])
            sx, sy = x0 + (x1 - x0) * eased, y0 + (y1 - y0) * eased
            sprite["x"], sprite["y"] = sx, sy
            if t >= 1.0:
                sprite["until"] = 0.0
            # keep size, keep order, do not activate
            lib("user32").SetWindowPos(sprite["hwnd"], None, round(sx), round(sy), 0, 0, 0x0001 | 0x0004 | 0x0010)

    def _refresh(self, now: float) -> None:
        """Drop what has expired, and show or hide the rest as windows cover or uncover it."""
        for key, sprite in list(self._sprites.items()):
            expires = as_float(sprite["expires"])
            if expires and now >= expires:
                self._remove(key)
                continue
            anchor = sprite["anchor"]
            if isinstance(anchor, tuple) and len(anchor) == 2:
                x, y = as_float(anchor[0]), as_float(anchor[1])
            else:
                x, y = as_float(sprite["x"]), as_float(sprite["y"])
            over = sprite["over"]
            visible = not over or shows_at(as_int(over), x, y)
            if visible != sprite["visible"]:
                sprite["visible"] = visible
                lib("user32").ShowWindow(sprite["hwnd"], 4 if visible else 0)  # show without focus, or hide

    def _remove(self, key: str) -> None:
        sprite = self._sprites.pop(key, None)
        if sprite is not None:
            lib("user32").DestroyWindow(sprite["hwnd"])

    def _create(self, key: str, text: str, color: tuple[int, int, int], x: float, y: float, arrow: bool) -> None:
        user32, gdi32 = lib("user32"), lib("gdi32")
        screen = user32.GetDC(None)
        dc = gdi32.CreateCompatibleDC(screen)
        font = gdi32.CreateFontW(-13, 0, 0, 0, 600, 0, 0, 0, 1, 0, 0, 4, 0, "Segoe UI")
        old_font = gdi32.SelectObject(dc, font)
        extent = POINT()
        gdi32.GetTextExtentPoint32W(dc, text, len(text), ctypes.byref(extent))
        pill_left = 18 if arrow else 0
        pill_top = 10 if arrow else 0
        width, height = pill_left + extent.x + 12, _HEIGHT if arrow else 20

        bits = _VP()
        header = (ctypes.c_int32 * 11)(40, width, -height, 1 | (32 << 16), 0, 0, 0, 0, 0, 0, 0)
        bitmap = gdi32.CreateDIBSection(dc, header, 0, ctypes.byref(bits), None, 0)
        old_bitmap = gdi32.SelectObject(dc, bitmap)
        size = width * height * 4
        pixels = bytearray(size)
        r, g, b = color
        dark = r * 299 + g * 587 + b * 114 < 140_000
        for row in range(pill_top, height):
            for col in range(pill_left, width):
                at = (row * width + col) * 4
                pixels[at : at + 4] = bytes((b, g, r, 255))
        ctypes.memmove(bits, bytes(pixels), size)
        gdi32.SetBkMode(dc, 1)
        gdi32.SetTextColor(dc, 0xFFFFFF if dark else 0x1A1005)
        box = (ctypes.c_long * 4)(pill_left, pill_top, width, height)
        user32.DrawTextW(dc, text, len(text), box, 0x0001 | 0x0004 | 0x0020 | 0x0800)  # centred, one line, no prefix
        gdi32.GdiFlush()
        painted = bytearray(ctypes.string_at(bits, size))
        for row in range(pill_top, height):
            for col in range(pill_left, width):
                painted[(row * width + col) * 4 + 3] = 255  # GDI text clears alpha
        if arrow:
            paint_arrow(painted, width, color)
        ctypes.memmove(bits, bytes(painted), size)

        hwnd = user32.CreateWindowExW(_EX_STYLE, "Static", "Psycursis cursor", _WS_POPUP, 0, 0, width, height, None, None, None, None)
        if self._exclude:
            user32.SetWindowDisplayAffinity(hwnd, EXCLUDE_FROM_CAPTURE)
        dims, source, where = POINT(width, height), POINT(0, 0), POINT(round(x), round(y))
        blend = (ctypes.c_ubyte * 4)(0, 0, 255, 1)  # source over, per-pixel alpha
        shown = user32.UpdateLayeredWindow(
            hwnd, screen, ctypes.byref(where), ctypes.byref(dims), dc, ctypes.byref(source), 0, blend, 2
        )
        # topmost, keep size and position, do not activate; _refresh shows it
        user32.SetWindowPos(hwnd, _VP(-1), 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0010)
        gdi32.SelectObject(dc, old_bitmap)
        gdi32.SelectObject(dc, old_font)
        for obj in (bitmap, font):
            gdi32.DeleteObject(obj)
        gdi32.DeleteDC(dc)
        user32.ReleaseDC(None, screen)
        if not hwnd or not shown:
            return
        self._sprites[key] = {
            "hwnd": hwnd, "x": x, "y": y, "start": (x, y), "end": (x, y), "since": 0.0, "until": 0.0,
            "visible": False, "over": 0, "anchor": None, "expires": 0.0,
        }
