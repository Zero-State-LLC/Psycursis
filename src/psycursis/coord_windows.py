"""Coordinator mixin: work several app windows at once, one cursor each."""

from __future__ import annotations

import asyncio
import base64
import math
import uuid
from collections.abc import Awaitable, Callable
from contextlib import suppress
from pathlib import Path
from typing import TYPE_CHECKING

from ._types import as_dict, as_dict_list, as_float, as_int, as_list, opt_int, opt_str
from .backends.windows_desktop import WindowsDesktopBackend
from .coord_desktop import until_escape
from .desktop_lanes import Lane, find_control, parse_lanes, run_lanes
from .models import CursorSlot, TargetWindow
from .policy import redact_sensitive_text
from .storage import atomic_write_json, read_json_safe
from .vision import encode_rgb_png
from .win_arrange import arrange, put_back, remember, work_area
from .win_com import is_windows, submit_com
from .win_desktop import capture, list_windows, window_rect
from .win_glow import shared_overlay
from .windows import compute_window_layout

if TYPE_CHECKING:
    from .backends.base import CursorBackend
    from .orbital import EventBus
    from .trace import TraceRecorder

WINDOW_MODES = ("arrange", "restore", "wall", "read", "watch", "run")
LAYOUTS = ("grid", "split_h", "split_v", "focus_sidebar", "cascade")
_ARGUMENTS: dict[str, tuple[type, ...]] = {
    "mode": (str,), "windows": (list, str, int), "layout": (str,), "layout_id": (str,), "find": (str,), "until": (str,),
    "timeout_s": (int, float), "lanes": (list,), "pace_ms": (int, float), "width": (int,),
}
_WALL_WIDTH = 1568
_SEARCHED = 2000  # controls to look through when one is wanted by name
_GAP = 8


def choose_windows(wanted: object, windows: list[dict[str, object]], *, one: bool = False) -> list[dict[str, object]]:
    """Turn ids, names, or "all" into open windows, in the order asked for and without repeats."""
    if wanted is None or wanted == []:
        raise ValueError("Say which windows: a list of window_ids or parts of their titles, or 'all'")
    if wanted == "all":
        chosen = [w for w in windows if not w["minimized"]]
        if not chosen:
            raise LookupError("No window is open")
        return chosen
    chosen, seen = [], set()
    for want in wanted if isinstance(wanted, list) else [wanted]:
        if isinstance(want, bool) or not isinstance(want, (int, str)) or not want:
            raise ValueError(f"{want!r} does not name a window")
        if isinstance(want, int):
            found = [w for w in windows if w["window_id"] == want]
        else:
            text = want.lower()
            found = [w for w in windows if text in str(w["title"]).lower() or text in str(w["app"]).lower()]
        if not found:
            raise LookupError(f"No open window matches {want!r}")
        if one and len(found) > 1:
            titles = "; ".join(f"{w['window_id']} {str(w['title'])[:50]!r}" for w in found[:6])
            raise LookupError(f"{len(found)} windows match {want!r}. Use the window_id of one of them: {titles}")
        for window in found:
            if window["window_id"] not in seen:
                seen.add(window["window_id"])
                chosen.append(window)
    return chosen


def wall_cells(sizes: list[tuple[int, int]], width: int) -> tuple[list[tuple[int, int, float]], int, int]:
    """Lay pictures out on one sheet. Returns left, top and scale of each, and the size of the sheet."""
    cols = math.ceil(math.sqrt(len(sizes)))
    cell_w = (width - _GAP * (cols + 1)) // cols
    cell_h = round(cell_w * 0.62)
    cells = []
    for n, (w, h) in enumerate(sizes):
        scale = min(1.0, cell_w / max(1, w), cell_h / max(1, h))
        cells.append((_GAP + (n % cols) * (cell_w + _GAP), _GAP + (n // cols) * (cell_h + _GAP), scale))
    rows = math.ceil(len(sizes) / cols)
    return cells, width, _GAP + rows * (cell_h + _GAP)


def paste(sheet: bytearray, sheet_width: int, shot: dict[str, object], left: int, top: int) -> None:
    row = as_int(shot["width"]) * 3
    raw_rgb = shot["rgb"]
    rgb = raw_rgb if isinstance(raw_rgb, (bytes, bytearray)) else b""
    for y in range(as_int(shot["height"])):
        at = ((top + y) * sheet_width + left) * 3
        sheet[at : at + row] = rgb[y * row : (y + 1) * row]


class _WindowDriver:
    """Carries out lane steps through the coordinator, so that its policies and traces apply."""

    def __init__(
        self, coordinator: CoordinatorWindowsMixin, backend: WindowsDesktopBackend,
        windows: list[dict[str, object]], slots: list[CursorSlot], pace_s: float,
    ) -> None:
        self._coordinator, self._backend = coordinator, backend
        self._windows, self._slots, self._pace_s = windows, slots, pace_s
        self._at: dict[int, tuple[float, float]] = {}  # where each lane's cursor last was

    def _target(self, lane: int) -> TargetWindow:
        return TargetWindow(window_id=as_int(self._windows[lane]["window_id"]))

    async def _go_to(self, lane: int, name: str, kind: str) -> dict[str, object]:
        """Find a control and let the lane's cursor travel to it."""
        state = await self._backend.get_window_state(self._slots[lane], self._target(lane), limit=_SEARCHED)
        try:
            control = find_control(as_dict_list(state["elements"]), name, kind)
        except LookupError as exc:
            more = f" Only the first {_SEARCHED} controls were looked at." if state["truncated"] else ""
            raise LookupError(f"{exc}{more}") from exc
        left, top, width, height = (as_int(v) for v in as_list(control["frame"]))
        origin_x, origin_y = (as_int(v) for v in as_list(as_dict(state["window"])["frame"])[:2])
        x, y = origin_x + left + width / 2, origin_y + top + height / 2
        if self._point(lane, name, x, y):
            await asyncio.sleep(self._pace_s)
            with suppress(OSError, RuntimeError):
                shared_overlay().pulse(x, y, self._slots[lane].color, over=as_int(self._windows[lane]["window_id"]))
        return control

    async def begin(self) -> None:
        """Send every cursor to its own window, splitting off from the first one."""
        self._backend.stage(self._slots, True)
        for lane, window in enumerate(self._windows):
            left, top, width, height = window_rect(as_int(window["window_id"]))
            self._point(lane, "ready", left + width / 2, top + height / 2)
        await asyncio.sleep(self._pace_s)

    def _point(self, lane: int, text: str, x: float, y: float) -> bool:
        slot, first = self._slots[lane], lane not in self._at
        try:
            shared_overlay().show(
                f"run:{lane}", f"{slot.label}  {text}", slot.color, x, y, over=as_int(self._windows[lane]["window_id"]),
                born_at=self._at.get(0) if first else None,
            )
        except (OSError, RuntimeError):
            return False  # the picture is optional, the work is not
        self._at[lane] = (x, y)
        return True

    async def waiting(self, lane: int, what: str) -> None:
        if lane in self._at:
            self._point(lane, f"waits for {what}", *self._at[lane])

    def finish(self) -> None:
        """Let the cursors flow back together and leave the screen."""
        self._backend.stage(self._slots, False)
        if self._at:
            with suppress(OSError, RuntimeError):
                shared_overlay().merge("run:", *self._at.get(0, next(iter(self._at.values()))))

    async def press(self, lane: int, name: str) -> None:
        control = await self._go_to(lane, name, "press")
        await self._coordinator.click(
            self._slots[lane].cursor_id, element_token=control["element_token"], target=self._target(lane)
        )

    async def write(self, lane: int, field: str, text: str) -> None:
        control = await self._go_to(lane, field, "write")
        slot, target = self._slots[lane], self._target(lane)
        self._coordinator._check_lease_access(slot, target)
        result = await self._backend.set_value(slot, target, str(control["element_token"]), text)
        if not result["ok"]:
            raise RuntimeError(f"{field!r} did not keep the text that was written into it")

    async def read(self, lane: int, name: str) -> str:
        control = await self._go_to(lane, name, "read")
        return await self._backend.read_text(str(control["element_token"]))

    async def shows(self, lane: int, text: str) -> bool | None:
        try:
            return await self._backend.window_has(as_int(self._windows[lane]["window_id"]), text) is not None
        except TimeoutError:
            return None  # busy or frozen for now, which says nothing about the text

    async def hand_over(self, from_lane: int, to_lane: int, value_name: str) -> None:
        """Show a value travelling from the window it was read in to the one that uses it."""
        if from_lane not in self._at:
            return
        hwnds = (as_int(self._windows[from_lane]["window_id"]), as_int(self._windows[to_lane]["window_id"]))
        left, top, width, height = window_rect(hwnds[1])
        end = self._at.get(to_lane, (left + width / 2, top + height / 2))
        try:
            shared_overlay().beam(self._at[from_lane], end, self._slots[from_lane].color, over=hwnds)
        except (OSError, RuntimeError):
            return
        await asyncio.sleep(self._pace_s * 2)


class CoordinatorWindowsMixin:
    """Several app windows at the same time."""

    slots: dict[str, CursorSlot]
    event_bus: EventBus
    tracer: TraceRecorder
    primary_backend: CursorBackend
    _wait_if_paused: Callable[..., Awaitable[bool]]
    _check_lease_access: Callable[..., object]
    click: Callable[..., Awaitable[dict[str, object]]]

    async def desktop_windows_action(self, arguments: dict[str, object]) -> dict[str, object]:
        """Run `desktop_windows` with arguments that came from a tool call."""
        for name, value in arguments.items():
            if name not in _ARGUMENTS:
                raise ValueError(f"desktop_windows has no argument {name!r}; it takes {', '.join(_ARGUMENTS)}")
            if not isinstance(value, _ARGUMENTS[name]) or isinstance(value, bool):
                raise ValueError(f"desktop_windows argument {name!r} must be a {_ARGUMENTS[name][0].__name__}")
        return await self.desktop_windows(
            str(arguments["mode"]),
            windows=arguments.get("windows"),
            layout=str(arguments.get("layout", "grid")),
            layout_id=opt_str(arguments.get("layout_id")),
            find=opt_str(arguments.get("find")),
            until=str(arguments.get("until", "any")),
            timeout_s=as_float(arguments.get("timeout_s", 60.0)),
            lanes=as_list(arguments["lanes"]) if arguments.get("lanes") is not None else None,
            pace_ms=as_float(arguments.get("pace_ms", 220)),
            width=as_int(arguments.get("width", _WALL_WIDTH)),
        )

    async def desktop_windows(
        self,
        mode: str,
        *,
        windows: object = None,
        layout: str = "grid",
        layout_id: str | None = None,
        find: str | None = None,
        until: str = "any",
        timeout_s: float = 60.0,
        lanes: list[object] | None = None,
        pace_ms: float = 220,
        width: int = _WALL_WIDTH,
    ) -> dict[str, object]:
        """Arrange, picture, read, watch or operate several windows together."""
        if mode not in WINDOW_MODES:
            raise ValueError(f"Unknown desktop_windows mode {mode!r}; use one of {', '.join(WINDOW_MODES)}")
        if layout not in LAYOUTS:
            raise ValueError(f"Unknown layout {layout!r}; use one of {', '.join(LAYOUTS)}")
        if until not in {"any", "all"}:
            raise ValueError("'until' is 'any' or 'all'")
        plan = parse_lanes(lanes) if mode == "run" else []  # a faulty plan is refused before anything is touched
        if not is_windows():
            raise RuntimeError("Working with app windows needs Psycursis to run on Windows itself")
        if mode == "restore":
            return {"mode": mode, **await self._restore_layout(layout_id)}
        open_now = await asyncio.wrap_future(submit_com(list_windows))
        if mode == "run":
            chosen = [choose_windows(lane.window, open_now, one=True)[0] for lane in plan]
            return {"mode": mode, **await self._run_lanes(plan, chosen, max(0.0, min(2000.0, pace_ms)) / 1000.0)}
        chosen = choose_windows(windows, open_now)
        if mode == "arrange":
            return {"mode": mode, **await self._arrange(chosen, layout)}
        if mode == "wall":
            return {"mode": mode, **await self._wall(chosen, max(400, min(4096, width)))}
        if mode == "read":
            return {"mode": mode, **await self._read_windows(chosen, find)}
        if not find:
            raise ValueError("watch needs 'find', the text to wait for")
        return {"mode": mode, **await self._watch(chosen, find, until, max(0.1, min(3600.0, timeout_s)))}

    def _windows_backend(self) -> WindowsDesktopBackend:
        backend = self.primary_backend
        if not isinstance(backend, WindowsDesktopBackend):
            raise RuntimeError("This needs the built-in Windows backend. Start Psycursis with --backend windows.")
        return backend

    # -- arranging ----------------------------------------------------------------------------

    @staticmethod
    def _layout_folder() -> Path:
        return Path.home() / ".psycursis" / "window-layouts"

    async def _arrange(self, chosen: list[dict[str, object]], layout: str) -> dict[str, object]:
        def work() -> dict[str, object]:
            hwnds = [as_int(w["window_id"]) for w in chosen]
            left, top, wide, high = work_area(hwnds[0])
            cells = compute_window_layout(len(hwnds), layout, wide, high, left, top, _GAP)
            too_small = min(min(c["width"], c["height"]) for c in cells) < 160 or any(
                c["left"] + c["width"] > left + wide or c["top"] + c["height"] > top + high for c in cells
            )
            if too_small:
                raise ValueError(f"{len(hwnds)} windows do not fit on the screen as {layout!r}; choose fewer")
            layout_id = uuid.uuid4().hex[:10]
            atomic_write_json(self._layout_folder() / f"{layout_id}.json", {"windows": remember(hwnds), "restored": False})
            return {"layout_id": layout_id, "layout": layout, "windows": arrange(dict(zip(hwnds, cells, strict=True)))}

        result = await asyncio.wrap_future(submit_com(work))
        titles = {w["window_id"]: w["title"] for w in chosen}
        res_windows = as_dict_list(result["windows"])
        for entry in res_windows:
            entry["title"] = titles[entry["window_id"]]
        result["ok"] = all(w["ok"] for w in res_windows)
        result["undo"] = f"Call restore with layout_id {result['layout_id']!r} to put the windows back."
        self.tracer.record("desktop_windows", {"mode": "arrange", "layout": layout, "count": len(chosen)})
        return dict(result)

    async def _restore_layout(self, layout_id: str | None) -> dict[str, object]:
        def work() -> dict[str, object]:
            folder = self._layout_folder()
            if layout_id is not None and not layout_id.isalnum():
                raise ValueError(f"{layout_id!r} is not a layout_id")
            newest_first = sorted(folder.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True)
            for path in [folder / f"{layout_id}.json"] if layout_id else newest_first:
                saved = read_json_safe(path)
                if isinstance(saved, dict) and (layout_id or not saved.get("restored")):
                    result = put_back(as_dict_list(saved["windows"]))
                    atomic_write_json(path, {**saved, "restored": True})
                    return {"ok": not result["gone"] and not result["failed"], "layout_id": path.stem, **result}
            raise LookupError("There is no window layout to restore")

        return dict(await asyncio.wrap_future(submit_com(work)))

    # -- looking at many windows --------------------------------------------------------------

    async def _wall(self, chosen: list[dict[str, object]], width: int) -> dict[str, object]:
        """One picture that holds all the windows, so that a model can look at them in one go."""
        backend, shown = self._windows_backend(), [w for w in chosen if not w["minimized"]]
        if not shown:
            raise RuntimeError("Those windows are all minimized, so Windows has no picture of them")
        cells, sheet_w, sheet_h = wall_cells([(as_int(as_list(w["frame"])[2]), as_int(as_list(w["frame"])[3])) for w in shown], width)

        async def picture(window: dict[str, object], scale: float) -> dict[str, object]:
            wid = opt_int(window["window_id"])
            frame = [as_int(v) for v in as_list(window["frame"])]
            longest = max(1, math.floor(max(frame[2:]) * scale))
            return await backend._run(capture, wid, longest, window=wid)

        shots = await asyncio.gather(*(picture(w, c[2]) for w, c in zip(shown, cells, strict=True)), return_exceptions=True)
        sheet, legend = bytearray(b"\x18\x1c\x26" * (sheet_w * sheet_h)), []
        for window, (left, top, _scale), shot in zip(shown, cells, shots, strict=True):
            entry: dict[str, object] = {"window_id": window["window_id"], "app": window["app"], "title": window["title"]}
            if isinstance(shot, BaseException):
                if not isinstance(shot, (OSError, RuntimeError, LookupError)):
                    raise shot
                entry["error"] = str(shot)
            else:
                paste(sheet, sheet_w, shot, left, top)
                entry.update(box=[left, top, shot["width"], shot["height"]], scale=round(as_float(shot["scale"]), 4))
            legend.append(entry)
        png = await asyncio.to_thread(encode_rgb_png, bytes(sheet), sheet_w, sheet_h)
        return {
            "windows": legend,
            "hint": "box says where a window is in the picture; divide by scale to get positions inside that window.",
            "screenshot": {
                "format": "png", "width": sheet_w, "height": sheet_h, "data_base64": base64.b64encode(png).decode("ascii"),
            },
        }

    async def _read_windows(self, chosen: list[dict[str, object]], find: str | None) -> dict[str, object]:
        """Read all windows at the same time. A frozen one is reported and holds up nobody."""
        backend = self._windows_backend()
        slot = next(iter(self.slots.values()), CursorSlot("c1", 0, "psycursis-c1", "#22d3ee", "AI-01"))

        async def read(window: dict[str, object]) -> dict[str, object]:
            entry = {"window_id": window["window_id"], "app": window["app"], "title": window["title"]}
            try:
                state = await backend.get_window_state(
                    slot, TargetWindow(window_id=as_int(window["window_id"])), limit=_SEARCHED if find else 300
                )
            except (OSError, RuntimeError, LookupError) as exc:
                return {**entry, "error": str(exc)}
            elements = as_dict_list(state["elements"])
            if find:
                elements = [e for e in elements if find.lower() in f"{e['name']}\n{e.get('value', '')}".lower()]
            return {**entry, "snapshot_id": state["snapshot_id"], "truncated": state["truncated"], "elements": elements}

        results = await asyncio.gather(*(read(w) for w in chosen))
        return {"windows": results, "ok": not any("error" in r for r in results)}

    async def _watch(self, chosen: list[dict[str, object]], find: str, until: str, timeout_s: float) -> dict[str, object]:
        """Wait until a text shows up in any or all of several windows."""
        backend = self._windows_backend()
        found: list[dict[str, object]] = []
        problems: list[dict[str, object]] = []
        loop = asyncio.get_running_loop()
        started = loop.time()

        async def look(window: dict[str, object], stop_reason: Callable[[], str | None]) -> bool:
            while stop_reason() is None:
                try:
                    text = await backend.window_has(as_int(window["window_id"]), find)
                except TimeoutError:
                    text = None  # busy or frozen for now; the others are still being watched
                except (OSError, LookupError) as exc:
                    problems.append({"window_id": window["window_id"], "title": window["title"], "error": str(exc)})
                    return False
                if text is not None:
                    found.append({
                        "window_id": window["window_id"], "title": window["title"], "text": text[:300],
                        "after_s": round(loop.time() - started, 2),
                    })
                    return True
                await asyncio.sleep(0.4)
            return False

        async with until_escape() as stop_reason:
            jobs = [asyncio.create_task(look(w, stop_reason)) for w in chosen]
            pending, settled = set(jobs), False
            try:
                while pending and not settled:  # one hit settles "any", one window that is gone settles "all"
                    left = max(0.0, started + timeout_s - loop.time())
                    done, pending = await asyncio.wait(pending, timeout=left, return_when=asyncio.FIRST_COMPLETED)
                    settled = not done or any(job.result() is (until == "any") for job in done)
            finally:
                for job in jobs:
                    job.cancel()
                await asyncio.gather(*jobs, return_exceptions=True)
            stopped = stop_reason()
        ok = bool(found) if until == "any" else len(found) == len(chosen)
        waiting = [w["title"] for w in chosen if w["window_id"] not in {f["window_id"] for f in found}]
        return {"ok": ok, "found": found, "not_found_in": waiting, "problems": problems, "stopped_because": stopped}

    # -- working in many windows --------------------------------------------------------------

    async def _run_lanes(self, plan: list[Lane], chosen: list[dict[str, object]], pace_s: float) -> dict[str, object]:
        backend, slots = self._windows_backend(), list(self.slots.values())
        if len(slots) < len(plan):
            raise RuntimeError(f"{len(plan)} windows need {len(plan)} cursors, but there are {len(slots)}. Call pool_init first.")
        driver = _WindowDriver(self, backend, chosen, slots[: len(plan)], pace_s)

        async def before_step() -> None:
            if not await self._wait_if_paused(timeout_s=600.0):
                raise RuntimeError("it stayed paused for 10 minutes")

        self.event_bus.publish("desktop_windows", {"phase": "running", "lanes": len(plan)})
        try:
            await driver.begin()
            async with until_escape() as stop_reason:
                result = await run_lanes(
                    plan, driver, stop_reason=stop_reason, before_step=before_step,
                    show_value=lambda text: redact_sensitive_text(text)[:500],
                )
        finally:
            driver.finish()
        for lane, slot, window in zip(as_dict_list(result["lanes"]), slots, chosen, strict=False):
            lane.update(cursor_id=slot.cursor_id, window_id=window["window_id"], title=window["title"])
        self.tracer.record("desktop_windows", {"mode": "run", "lanes": len(plan), "ok": result["ok"]})
        self.event_bus.publish("desktop_windows", {"phase": "done", "ok": result["ok"]})
        return result
