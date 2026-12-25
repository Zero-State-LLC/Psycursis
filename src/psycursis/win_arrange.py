"""Move, size and put back app windows without taking the focus from the person."""

from __future__ import annotations

import ctypes
import time

from ._types import as_int, as_list
from .win_com import RECT, lib, make_dpi_aware
from .win_desktop import (
    class_name,
    foreground_window,
    give_focus_back,
    is_minimized,
    list_windows,
    window_pid,
    window_rect,
)

_VP = ctypes.c_void_p
_INT = ctypes.c_int
_UINT = ctypes.c_uint
_NOSIZE, _NOMOVE, _NOZORDER, _NOACTIVATE, _ASYNC = 0x0001, 0x0002, 0x0004, 0x0010, 0x4000
_FRAMES = 18
_FRAME_S = 1 / 60


class _PLACEMENT(ctypes.Structure):
    _fields_ = [
        ("length", _UINT), ("flags", _UINT), ("showCmd", _UINT), ("minimized", ctypes.c_long * 2),
        ("maximized", ctypes.c_long * 2), ("normal", RECT),
    ]


class _MONITORINFO(ctypes.Structure):
    _fields_ = [("cbSize", ctypes.c_uint32), ("rcMonitor", RECT), ("rcWork", RECT), ("dwFlags", ctypes.c_uint32)]


def _set_pos(hwnd: int, after: int, x: int, y: int, width: int, height: int, flags: int) -> None:
    fn = lib("user32").SetWindowPos
    fn.argtypes = [_VP, _VP, _INT, _INT, _INT, _INT, _UINT]
    # Asynchronous, so that a frozen app cannot freeze the others.
    if not fn(hwnd, _VP(after), x, y, width, height, flags | _NOACTIVATE | _ASYNC):
        code = getattr(ctypes, "get_last_error")()  # noqa: B009 - absent from non-Windows type stubs
        hint = " (that app runs as administrator)" if code == 5 else ""
        raise OSError(f"Windows did not let that window be moved: error {code}{hint}")


def work_area(hwnd: int) -> tuple[int, int, int, int]:
    """Left, top, width and height of the free part of the screen a window is on, without the taskbar."""
    user32 = lib("user32")
    user32.MonitorFromWindow.argtypes, user32.MonitorFromWindow.restype = [_VP, _UINT], _VP
    user32.GetMonitorInfoW.argtypes = [_VP, _VP]
    info = _MONITORINFO()
    info.cbSize = ctypes.sizeof(info)
    if not user32.GetMonitorInfoW(user32.MonitorFromWindow(hwnd, 2), ctypes.byref(info)):
        raise OSError("Windows did not say how big the screen is")
    area = info.rcWork
    return area.left, area.top, area.right - area.left, area.bottom - area.top


def visible_frame(hwnd: int) -> tuple[int, int, int, int]:
    """The part of a window a person sees. Windows adds invisible resize borders around it."""
    rect = RECT()
    fn = lib("dwmapi").DwmGetWindowAttribute
    fn.argtypes = [_VP, _UINT, _VP, _UINT]
    if fn(hwnd, 9, ctypes.byref(rect), ctypes.sizeof(rect)) != 0:
        return window_rect(hwnd)
    return rect.left, rect.top, rect.right - rect.left, rect.bottom - rect.top


def _placement(hwnd: int) -> _PLACEMENT:
    out = _PLACEMENT()
    out.length = ctypes.sizeof(out)
    fn = lib("user32").GetWindowPlacement
    fn.argtypes = [_VP, _VP]
    if not fn(hwnd, ctypes.byref(out)):
        raise LookupError(f"Window {hwnd} no longer exists")
    return out


def _is_topmost(hwnd: int) -> bool:
    fn = lib("user32").GetWindowLongW
    fn.argtypes = [_VP, _INT]
    return bool(fn(hwnd, -20) & 0x8)


def remember(hwnds: list[int]) -> list[dict[str, object]]:
    """Note where windows are, how they are shown, and which windows lie on top of them."""
    order = [as_int(w["window_id"]) for w in list_windows()]
    saved = []
    for hwnd in hwnds:
        place = _placement(hwnd)
        normal = place.normal
        above = order[: order.index(hwnd)] if hwnd in order else []
        saved.append({
            "window_id": hwnd, "pid": window_pid(hwnd), "class": class_name(hwnd), "show": place.showCmd,
            "normal": [normal.left, normal.top, normal.right, normal.bottom], "rect": list(window_rect(hwnd)),
            "above": above,
        })
    return saved


def arrange(cells: dict[int, dict[str, int]]) -> list[dict[str, object]]:
    """Slide windows into their cells and bring them into view. The focus stays where it was."""
    make_dpi_aware()
    moving: dict[int, tuple[tuple[int, int], tuple[int, int, int, int]]] = {}
    failed: dict[int, str] = {}
    for hwnd, cell in cells.items():
        try:
            if _placement(hwnd).showCmd != 1:  # minimized or maximized: make it a normal window first
                fn = lib("user32").ShowWindowAsync
                fn.argtypes = [_VP, _INT]
                fn(hwnd, 4)
                _wait_until_normal(hwnd)
            left, top, width, height = window_rect(hwnd)
            seen = visible_frame(hwnd)
            x, y = cell["left"] - (seen[0] - left), cell["top"] - (seen[1] - top)
            w, h = cell["width"] + width - seen[2], cell["height"] + height - seen[3]
            if not _is_topmost(hwnd):
                for layer in (-1, -2):  # above everything, then back to a normal window on top
                    _set_pos(hwnd, layer, 0, 0, 0, 0, _NOMOVE | _NOSIZE)
            moving[hwnd] = ((left, top), (x, y, w, h))
        except (OSError, LookupError) as exc:
            failed[hwnd] = str(exc)
    for frame in range(1, _FRAMES + 1):
        t = frame / _FRAMES
        eased = t * t * t * (10.0 - 15.0 * t + 6.0 * t * t)
        for hwnd, ((x0, y0), (x, y, w, h)) in list(moving.items()):
            try:
                _set_pos(hwnd, 0, round(x0 + (x - x0) * eased), round(y0 + (y - y0) * eased), w, h, _NOZORDER)
            except OSError as exc:
                failed[hwnd] = str(exc)
                del moving[hwnd]
        time.sleep(_FRAME_S)
    return _report(cells, failed)


def _wait_until_normal(hwnd: int, timeout_s: float = 1.0) -> None:
    deadline = time.monotonic() + timeout_s
    while _placement(hwnd).showCmd != 1:
        if time.monotonic() > deadline:
            raise OSError("That window did not react. It may be frozen.")
        time.sleep(0.02)


def _report(cells: dict[int, dict[str, int]], failed: dict[int, str], timeout_s: float = 1.0) -> list[dict[str, object]]:
    """Say where each window really ended up. Some apps refuse to become smaller."""
    deadline = time.monotonic() + timeout_s
    out: list[dict[str, object]] = []
    while True:
        out = []
        for hwnd, cell in cells.items():
            if hwnd in failed:
                out.append({"window_id": hwnd, "ok": False, "error": failed[hwnd]})
                continue
            wanted = [cell["left"], cell["top"], cell["width"], cell["height"]]
            try:
                frame = list(visible_frame(hwnd))
            except LookupError as exc:
                out.append({"window_id": hwnd, "ok": False, "error": str(exc)})
                continue
            fits = all(abs(a - b) <= 2 for a, b in zip(frame, wanted, strict=True))
            entry: dict[str, object] = {"window_id": hwnd, "ok": fits, "frame": frame}
            if not fits:
                entry["error"] = f"it did not take the size and place asked for, {wanted}"
            out.append(entry)
        if all(e["ok"] or e["window_id"] in failed for e in out) or time.monotonic() > deadline:
            return out
        time.sleep(0.05)


def put_back(saved: list[dict[str, object]]) -> dict[str, object]:
    """Return windows to where they were, how they were shown, and to their old layer."""
    make_dpi_aware()
    user32 = lib("user32")
    user32.SetWindowPlacement.argtypes = [_VP, _VP]
    restored, missing, failed, before = 0, [], [], foreground_window()
    for entry in sorted(saved, key=lambda e: len(as_list(e["above"]))):  # topmost first, so that layers can build on it
        hwnd = as_int(entry["window_id"])
        try:
            same = window_pid(hwnd) == entry["pid"] and class_name(hwnd) == entry["class"]
            place = _placement(hwnd)
            place_before = (place.showCmd, list(window_rect(hwnd)))
        except LookupError:
            same = False
        if not same:
            missing.append(hwnd)  # closed since, or the number now belongs to another window
            continue
        place.normal = RECT(*(as_int(v) for v in as_list(entry["normal"])))
        # minimized stays minimized without a focus change; a normal window is shown but not activated
        show_val = as_int(entry["show"])
        place.showCmd = {2: 7, 3: 3}.get(show_val, 4)
        place.flags |= 4  # asynchronous
        user32.SetWindowPlacement(hwnd, ctypes.byref(place))
        try:
            if show_val == 1:
                x, y, width, height = (as_int(v) for v in as_list(entry["rect"]))
                _set_pos(hwnd, 0, x, y, width, height, _NOZORDER)  # a snapped window is not where its placement says
            below = [h for h in (as_int(v) for v in as_list(entry["above"])) if h != hwnd and not is_minimized(h) and not _is_topmost(h) and window_pid(h)]
            if not _is_topmost(hwnd):
                _set_pos(hwnd, below[-1] if below else 0, 0, 0, 0, 0, _NOMOVE | _NOSIZE)
        except OSError as exc:
            # A window that Windows protects could not be moved in the first place, so it is where it was.
            if place_before != (entry["show"], entry["rect"]):
                failed.append({"window_id": hwnd, "error": str(exc)})
                continue
        if entry["show"] == 3:
            give_focus_back(before, hwnd)  # Windows always focuses a window that it maximizes
        restored += 1
    return {"restored": restored, "gone": missing, "failed": failed}
