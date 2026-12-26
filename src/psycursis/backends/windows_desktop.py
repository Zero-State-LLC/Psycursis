"""Built-in Windows desktop backend: reads and uses apps in the background, with no extra install.

Controls are used through UI Automation, so the real mouse and keyboard stay with the person. When
an app offers no background way, the action is refused with `background_unavailable`. Only with
`allow_foreground` may it borrow the real pointer, and it lets go as soon as the person moves.
"""

from __future__ import annotations

import asyncio
import base64
import itertools
import threading
from collections import OrderedDict
from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass
from typing import TypeVar

from .._types import as_float, as_int
from ..models import BackendTier, CursorSlot, TargetWindow
from ..policy import redact_sensitive_text
from ..vision import encode_rgb_png
from ..win_com import ComError, UiTree, is_windows, read_icons, submit_com
from ..win_desktop import (
    BackgroundUnavailable,
    bring_to_front,
    capture,
    focused_control,
    foreground_window,
    give_focus_back,
    is_frozen,
    list_windows,
    post_click,
    post_scroll,
    post_text,
    press_quietly,
    real_click,
    real_drag,
    real_text,
    takes_input,
    window_pid,
    window_rect,
)
from ..win_glow import close_shared_overlay, shared_overlay
from .base import CursorBackend


@dataclass
class _Snapshot:
    tree: UiTree
    elements: list[dict[str, object]]


def _rect4(val: object) -> tuple[int, int, int, int]:
    if isinstance(val, (tuple, list)) and len(val) == 4:
        return (as_int(val[0]), as_int(val[1]), as_int(val[2]), as_int(val[3]))
    raise TypeError(f"Expected 4-int rect, got {type(val).__name__}")

T = TypeVar("T")
_KEPT_PER_WINDOW = 4
_KEPT_SNAPSHOTS = 48
_WINDOW_LANES = 12
_ANSWER_S = 20.0
_TOOK_FOCUS = "+focus"
_GLIDE_MS = 160
# Controls where pressing the named control does the same as clicking it.
_PRESSABLE = {"button", "checkbox", "radio", "menuitem", "tabitem", "link", "splitbutton"}


def _one_newline(text: str) -> str:
    return text.replace("\r\n", "\n").replace("\r", "\n")


def make_token(snapshot_id: str, index: int, name: str) -> str:
    """Build an element token. It carries the label, so the destructive-action policy can read it."""
    return f"{snapshot_id}.{index}:{name[:80]}"


def split_token(token: str) -> tuple[str, int]:
    head = token.split(":", 1)[0]
    snapshot_id, _, index = head.partition(".")
    if not snapshot_id or not index.isdigit():
        raise ValueError(f"{token!r} is not an element token from window_state")
    return snapshot_id, int(index)


def control_at(elements: list[dict[str, object]], x: int, y: int) -> int | None:
    """Index of the smallest enabled, pressable control at a screen point.

    None when a different kind of control, such as a text field, is the smallest one there.
    """
    best: tuple[int, int] | None = None
    for index, element in enumerate(elements):
        left, top, width, height = _rect4(element["screen"])
        if element["role"] in {"text", "image"} or not (left <= x < left + width and top <= y < top + height):
            continue  # a button's own caption or picture
        if best is None or width * height <= best[0]:
            best = (width * height, index)
    if best is None or elements[best[1]]["role"] not in _PRESSABLE or not elements[best[1]]["enabled"]:
        return None
    return best[1]


def diff_elements(old: list[dict[str, object]], new: list[dict[str, object]]) -> dict[str, object]:
    """Report which controls appeared, disappeared, or changed value or state."""

    def keyed(elements: list[dict[str, object]]) -> dict[tuple[object, ...], dict[str, object]]:
        seen: dict[tuple[object, ...], int] = {}
        out: dict[tuple[object, ...], dict[str, object]] = {}
        for element in elements:
            role, name, automation_id = element["role"], element["name"], element.get("automation_id")
            count = seen[role, name, automation_id] = seen.get((role, name, automation_id), 0) + 1
            out[role, name, automation_id, count] = element
        return out

    before, after = keyed(old), keyed(new)
    changed = []
    for key in before.keys() & after.keys():
        fields = {
            f: {"from": before[key].get(f), "to": after[key].get(f)}
            for f in ("value", "enabled", "checked", "selected")
            if before[key].get(f) != after[key].get(f)
        }
        if fields:
            changed.append({"element_token": after[key].get("element_token"), "name": key[1], **fields})
    return {
        "added": [after[k] for k in after if k not in before],
        "removed": [{"role": k[0], "name": k[1]} for k in before if k not in after],
        "changed": changed,
    }


class WindowsDesktopBackend(CursorBackend):
    """Controls Windows apps through UI Automation and window messages."""

    name = BackendTier.WINDOWS_DESKTOP.value

    def __init__(self, allow_foreground: bool = False) -> None:
        self.allow_foreground = allow_foreground
        self._ids = itertools.count(1)
        self._snapshots: OrderedDict[str, _Snapshot] = OrderedDict()
        self._keeping = threading.Lock()  # windows are read on several threads
        self._shown: set[str] = set()
        self._staged: set[str] = set()
        self._lanes: dict[int, int] = {}
        self._busy = [0] * (_WINDOW_LANES + 1)

    def is_available(self) -> bool:
        return is_windows()

    def list_tools(self) -> set[str]:
        return {"move_cursor", "click", "drag", "scroll", "type_text", "set_value", "get_window_state"}

    def _lane_for(self, hwnd: int) -> int:
        """Every window keeps one thread, because its controls may only be used where they were read."""
        if hwnd not in self._lanes:
            used = [sum(1 for lane in self._lanes.values() if lane == n) for n in range(_WINDOW_LANES + 1)]
            self._lanes[hwnd] = min(range(1, _WINDOW_LANES + 1), key=lambda n: (self._busy[n], used[n], n))
        return self._lanes[hwnd]

    async def _run(self, fn: Callable[..., T], *args: object, window: int | None = None) -> T:
        """Run blocking work on the window's own thread, and give up on an app that does not answer."""
        if window is not None and is_windows() and is_frozen(window):
            raise TimeoutError("That app is frozen: Windows reports that it does not respond.")
        lane = self._lane_for(window) if window is not None else 0
        self._busy[lane] += 1
        future = submit_com(fn, *args, lane=lane)
        future.add_done_callback(lambda _done: self._free(lane))
        try:
            return await asyncio.wait_for(asyncio.wrap_future(future), _ANSWER_S)
        except asyncio.TimeoutError:
            raise TimeoutError(f"That app did not answer within {_ANSWER_S:g} s. It may be busy or frozen.") from None

    def _free(self, lane: int) -> None:
        self._busy[lane] -= 1

    async def _window_of(self, target: TargetWindow, token: str | None = None) -> int | None:
        if token is not None:
            snapshot = self._snapshots.get(split_token(token)[0])
            return int(snapshot.tree.hwnd) if snapshot is not None else None
        return await self._run(self._find_window, target)

    async def close(self) -> None:
        snapshots, self._snapshots = list(self._snapshots.values()), OrderedDict()
        for snapshot in snapshots:
            await asyncio.wrap_future(submit_com(snapshot.tree.close, lane=self._lane_for(snapshot.tree.hwnd)))
        self._lanes.clear()
        self._shown.clear()
        close_shared_overlay()

    # -- targets ------------------------------------------------------------------------------

    @staticmethod
    def _find_window(target: TargetWindow) -> int | None:
        """Resolve a target to a window handle, or None for the whole desktop."""
        if target.window_id is not None:
            window_rect(target.window_id)  # raises when it is gone
            return target.window_id
        if target.pid is None and not target.app:
            return None
        needle = (target.app or "").lower()
        for window in list_windows():
            if target.pid is not None and window["pid"] != target.pid:
                continue
            if needle and needle not in str(window["app"]).lower() and needle not in str(window["title"]).lower():
                continue
            return as_int(window["window_id"])
        raise LookupError(f"No open window matches {target.app or f'pid {target.pid}'!r}")

    def _to_screen(self, target: TargetWindow, x: float, y: float) -> tuple[int | None, int, int]:
        hwnd = self._find_window(target)
        if hwnd is None:
            return None, round(x), round(y)
        left, top, _w, _h = window_rect(hwnd)
        return hwnd, round(left + x), round(top + y)

    def _element(self, token: str) -> tuple[_Snapshot, int]:
        snapshot_id, index = split_token(token)
        snapshot = self._snapshots.get(snapshot_id)
        if snapshot is None or index >= len(snapshot.elements):
            raise LookupError("That element is from an old snapshot. Call window_state again and use a new token.")
        if not snapshot.tree.is_alive(index):
            raise LookupError(f"{snapshot.elements[index]['name']!r} is no longer on screen, so nothing was done.")
        return snapshot, index

    @staticmethod
    def _check_usable(hwnd: int, element: dict[str, object] | None = None) -> None:
        """Refuse what a person could not do either: use something disabled, or a window behind its own dialog."""
        if element is not None and not (element["enabled"] and takes_input(as_int(element.get("hwnd") or hwnd))):
            raise RuntimeError(f"{element['name']!r} is disabled right now, so nothing was done.")
        if not takes_input(hwnd):
            raise RuntimeError("That window accepts no input right now, probably because a dialog of it is open. Nothing was done.")

    @staticmethod
    def _use(tree: UiTree, index: int) -> str | None:
        """Press, tick, select or open a control while the person keeps the focus. Returns how."""
        control = as_int(tree.elements[index].get("hwnd") or 0)
        if control and press_quietly(control):
            return "window_command"
        before = foreground_window()
        how = tree.activate(index)
        if how is None:
            return None
        return f"uia_{how}" if give_focus_back(before, tree.hwnd) else f"uia_{how}{_TOOK_FOCUS}"

    @classmethod
    def _press_at(cls, hwnd: int, screen_x: int, screen_y: int) -> str | None:
        """Press the named control at a point, so that a click works even in a covered window."""
        try:
            tree = UiTree(hwnd)
        except ComError:
            return None
        try:
            index = control_at(tree.elements, screen_x, screen_y)
            return cls._use(tree, index) if index is not None else None
        finally:
            tree.close()

    # -- actions ------------------------------------------------------------------------------

    def _show_cursor(
        self, slot: CursorSlot, screen_x: int, screen_y: int, *, moving: bool = True, pressed: bool = False
    ) -> None:
        if slot.cursor_id in self._staged:
            return
        try:
            overlay = shared_overlay()
        except (OSError, RuntimeError):
            return  # the picture is optional, the work is not
        if slot.cursor_id not in self._shown:
            overlay.show(slot.cursor_id, slot.label, slot.color, screen_x, screen_y)
            self._shown.add(slot.cursor_id)
        else:
            overlay.glide(slot.cursor_id, screen_x, screen_y, _GLIDE_MS if moving else 0)
        if pressed:
            overlay.pulse(screen_x, screen_y, slot.color)

    def stage(self, slots: list[CursorSlot], on: bool) -> None:
        """While a job that uses several windows draws these cursors itself, do not draw them here too."""
        ids = {slot.cursor_id for slot in slots}
        if not on:
            self._staged -= ids
            return
        self._staged |= ids
        for cursor_id in ids & self._shown:
            self._shown.discard(cursor_id)
            with suppress(OSError, RuntimeError):
                shared_overlay().hide(cursor_id)

    async def move_cursor(
        self, slot: CursorSlot, target: TargetWindow, x: float, y: float, delivery_mode: str = "background"
    ) -> dict[str, object]:
        _hwnd, sx, sy = await self._run(self._to_screen, target, x, y)
        self._show_cursor(slot, sx, sy)
        return {"ok": True, "cursor_id": slot.cursor_id, "x": x, "y": y, "screen": [sx, sy], "real_mouse_moved": False}

    async def click(
        self,
        slot: CursorSlot,
        target: TargetWindow,
        x: float | None = None,
        y: float | None = None,
        button: str = "left",
        clicks: int = 1,
        element_token: str | None = None,
        delivery_mode: str = "background",
    ) -> dict[str, object]:
        if button not in {"left", "right", "middle"}:
            raise ValueError(f"Unknown mouse button {button!r}")
        clicks = max(1, min(3, int(clicks)))

        def work() -> tuple[str, int, int]:
            if element_token is not None:
                snapshot, index = self._element(element_token)
                left, top, width, height = _rect4(snapshot.elements[index]["screen"])
                sx, sy = left + width // 2, top + height // 2
                hwnd: int | None = snapshot.tree.hwnd
                self._check_usable(snapshot.tree.hwnd, snapshot.elements[index])
                if button == "left" and clicks == 1:
                    how = self._use(snapshot.tree, index)
                    if how is not None:
                        return how, sx, sy
            else:
                if x is None or y is None:
                    raise ValueError("click needs an element_token, or both x and y")
                hwnd, sx, sy = self._to_screen(target, x, y)
                if hwnd is not None:
                    self._check_usable(hwnd)
                if hwnd is not None and button == "left" and clicks == 1:
                    how = self._press_at(hwnd, sx, sy)
                    if how is not None:
                        return how, sx, sy
            try:
                if hwnd is None:
                    raise BackgroundUnavailable("A click on a screen position needs a target window.")
                post_click(hwnd, sx, sy, button, clicks)
                return "window_message", sx, sy
            except BackgroundUnavailable:
                if not self.allow_foreground and delivery_mode != "foreground":
                    raise
            if hwnd is not None:
                bring_to_front(hwnd)
            real_click(sx, sy, button, clicks)
            return "real_mouse", sx, sy

        method, sx, sy = await self._run(work, window=await self._window_of(target, element_token))
        self._show_cursor(slot, sx, sy, pressed=True)
        result = {"ok": True, "cursor_id": slot.cursor_id, "method": method, "screen": [sx, sy], "button": button,
                  "clicks": clicks, "real_mouse_moved": method == "real_mouse"}
        if method.endswith(_TOOK_FOCUS):
            result.update(method=method.removesuffix(_TOOK_FOCUS), focus_moved=True)
            result["note"] = "Done, but the app came to the front and Windows did not let the focus be returned."
        if method in {"window_message", "window_command"}:
            result["note"] = "Sent. The app does not confirm it, so read the window again to see what changed."
        return result

    async def drag(
        self,
        slot: CursorSlot,
        target: TargetWindow,
        from_x: float,
        from_y: float,
        to_x: float,
        to_y: float,
        steps: int = 12,
        duration_ms: int = 250,
        button: str = "left",
        delivery_mode: str = "background",
    ) -> dict[str, object]:
        if not self.allow_foreground and delivery_mode != "foreground":
            raise BackgroundUnavailable("Windows apps only accept a drag from the real mouse.")

        def work() -> tuple[int, int]:
            hwnd, x1, y1 = self._to_screen(target, from_x, from_y)
            _hwnd, x2, y2 = self._to_screen(target, to_x, to_y)
            if hwnd is not None:
                bring_to_front(hwnd)
            real_drag(x1, y1, x2, y2, steps, duration_ms, button)
            return x2, y2

        sx, sy = await self._run(work)
        self._show_cursor(slot, sx, sy, moving=False)
        return {"ok": True, "cursor_id": slot.cursor_id, "method": "real_mouse", "screen": [sx, sy], "real_mouse_moved": True}

    async def scroll(
        self,
        slot: CursorSlot,
        target: TargetWindow,
        x: float,
        y: float,
        dx: float = 0.0,
        dy: float = 0.0,
        delivery_mode: str = "background",
    ) -> dict[str, object]:
        def work() -> tuple[int, int]:
            hwnd, sx, sy = self._to_screen(target, x, y)
            if hwnd is None:
                raise BackgroundUnavailable("Scrolling needs a target window.")
            post_scroll(hwnd, sx, sy, dx, dy)
            return sx, sy

        sx, sy = await self._run(work, window=await self._window_of(target))
        self._show_cursor(slot, sx, sy)
        return {"ok": True, "cursor_id": slot.cursor_id, "method": "window_message", "screen": [sx, sy]}

    async def type_text(
        self,
        slot: CursorSlot,
        target: TargetWindow,
        text: str,
        element_token: str | None = None,
        delivery_mode: str = "background",
    ) -> dict[str, object]:
        return await self._write(target, text, element_token, delivery_mode, append=True)

    async def set_value(
        self,
        slot: CursorSlot,
        target: TargetWindow,
        element_token: str,
        value: str,
        delivery_mode: str = "background",
    ) -> dict[str, object]:
        return await self._write(target, value, element_token, delivery_mode, append=False)

    async def _write(
        self, target: TargetWindow, text: str, token: str | None, delivery_mode: str, *, append: bool
    ) -> dict[str, object]:
        def work() -> dict[str, object]:
            hwnd: int | None
            if token is not None:
                snapshot, index = self._element(token)
                element, hwnd = snapshot.elements[index], snapshot.tree.hwnd
                self._check_usable(snapshot.tree.hwnd, element)
                holds = snapshot.tree.set_text(index, text, append)
                if holds is not None:
                    result: dict[str, object] = {"ok": True, "method": "uia_value"}
                    if not element.get("password"):
                        result["value"] = redact_sensitive_text(holds[:500])
                        now, wanted = _one_newline(holds), _one_newline(text)
                        result["ok"] = now.endswith(wanted) if append else now.rstrip("\n") == wanted.rstrip("\n")
                    elif append:
                        result["note"] = "A password cannot be read, so this text replaced whatever the field held."
                    return result
                control = as_int(element.get("hwnd") or 0)
            else:
                hwnd = self._find_window(target)
                if hwnd is not None:
                    self._check_usable(hwnd)
                control = focused_control(hwnd) if hwnd is not None else 0
            if control and append:
                post_text(control, text)
                return {"ok": True, "method": "window_message", "note": "Sent. Read the field again to confirm."}
            if not self.allow_foreground and delivery_mode != "foreground":
                raise BackgroundUnavailable("That field does not accept text sent in the background.")
            if hwnd is None or token is not None:
                raise BackgroundUnavailable("Click the field first, then type without an element_token.")
            bring_to_front(hwnd)
            real_text(text)
            return {"ok": True, "method": "real_keyboard", "note": "Sent. Read the field again to confirm."}

        return await self._run(work, window=await self._window_of(target, token))

    # -- reading ------------------------------------------------------------------------------

    async def get_window_state(
        self,
        slot: CursorSlot,
        target: TargetWindow,
        include_screenshot: bool = False,
        tree_format: str = "elements",
        since: str | None = None,
        limit: int = 300,
    ) -> dict[str, object]:
        """Read a window's controls, up to `limit`, or list the windows or the desktop's icons."""

        def work() -> dict[str, object]:
            if tree_format == "icons":
                return {"backend": self.name, **read_icons(None)}
            hwnd = self._find_window(target)
            state: dict[str, object] = {"backend": self.name}
            if hwnd is None:
                state["windows"] = list_windows()
                state["hint"] = "Pass target.window_id to read one window, or tree_format 'icons' for the desktop."
            else:
                state.update(self._snapshot(hwnd, since, limit))
            if include_screenshot:
                shot = capture(hwnd)
                raw_rgb = shot["rgb"]
                rgb = raw_rgb if isinstance(raw_rgb, (bytes, bytearray)) else b""
                png = encode_rgb_png(bytes(rgb), as_int(shot["width"]), as_int(shot["height"]))
                state["screenshot"] = {
                    "format": "png", "width": shot["width"], "height": shot["height"],
                    "scale": round(as_float(shot["scale"]), 4), "data_base64": base64.b64encode(png).decode("ascii"),
                }
            return state

        window = None if tree_format == "icons" else await self._window_of(target)
        return await self._run(work, window=window)

    async def read_text(self, element_token: str) -> str:
        """The full text of one control, as it is now. The caller decides what of it may be shown."""

        def work() -> str:
            snapshot, index = self._element(element_token)
            return str(snapshot.tree.read_text(index))

        return await self._run(work, window=await self._window_of(TargetWindow(), element_token))

    async def window_has(self, hwnd: int, text: str) -> str | None:
        """The first name or value in a window that contains `text`, ignoring case, or None.

        A window that cannot be read right now raises TimeoutError: that is not the same as "not there".
        """

        def work() -> str | None:
            try:
                tree = UiTree(hwnd, 2000)
            except ComError as exc:
                if not window_pid(hwnd):
                    raise LookupError("That window has been closed") from exc
                raise TimeoutError(f"That window cannot be read right now: {exc}") from exc
            try:
                for element in tree.elements:
                    for held in (str(element["name"]), str(element.get("value", ""))):
                        if text.lower() in held.lower():
                            return redact_sensitive_text(held)
                return None
            finally:
                tree.close()

        return await self._run(work, window=hwnd)

    def _snapshot(self, hwnd: int, since: str | None, limit: int) -> dict[str, object]:
        left, top, width, height = window_rect(hwnd)
        try:
            tree = UiTree(hwnd, limit)
        except ComError as exc:
            raise RuntimeError(f"That window did not answer: {exc}. It may be busy, or run as administrator.") from exc
        snapshot_id = f"s{next(self._ids)}"
        public = []
        for index, element in enumerate(tree.elements):
            for field in ("name", "value"):
                if field in element:
                    element[field] = redact_sensitive_text(str(element[field]))
            x, y, w, h = _rect4(element["screen"])
            element["element_token"] = make_token(snapshot_id, index, str(element["name"]))
            public.append({
                "element_token": element["element_token"],
                "frame": [x - left, y - top, w, h],
                **{k: v for k, v in element.items() if k not in {"screen", "hwnd", "element_token"}},
            })
        with self._keeping:
            self._snapshots[snapshot_id] = _Snapshot(tree=tree, elements=tree.elements)
            same = [i for i, s in self._snapshots.items() if s.tree.hwnd == hwnd]
            mine = [self._snapshots.pop(old_id) for old_id in same[:-_KEPT_PER_WINDOW]]
            others: list[_Snapshot] = []
            while len(self._snapshots) > _KEPT_SNAPSHOTS:
                others.append(self._snapshots.popitem(last=False)[1])
        for old in mine:
            old.tree.close()  # this is the thread that made them
        for old in others:
            submit_com(old.tree.close, lane=self._lane_for(old.tree.hwnd))
        state: dict[str, object] = {
            "snapshot_id": snapshot_id,
            "window": {"window_id": hwnd, "frame": [left, top, width, height]},
            "truncated": tree.truncated,
        }
        earlier = self._snapshots.get(since) if since else None
        if earlier is not None and earlier.tree.hwnd == hwnd:
            state["since"] = since
            state["changes"] = diff_elements(earlier.elements, public)
        else:
            state["elements"] = public
        return state
