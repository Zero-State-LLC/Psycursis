"""Coordinator mixin: many cursors sort a desktop into folders together, with a preview and an undo."""

from __future__ import annotations

import asyncio
import ctypes
import math
import os
from collections.abc import AsyncIterator, Callable
from concurrent.futures import Future
from contextlib import asynccontextmanager
from pathlib import Path
from typing import TYPE_CHECKING, Any

from .desktop_sort import DesktopSorter, build_plan, scan_folder, suggest_folder
from .icon_places import Place, lined_up
from .models import CursorSlot
from .swarm_ops import HumanBubble, deflect_point
from .win_com import GUID, lib, picture_of, place_icons, read_icons, refresh_folder, submit_com
from .win_desktop import new_guard, pointer_position, shows_at, window_rect
from .win_glow import shared_overlay
from .win_overlay import DesktopOverlay

if TYPE_CHECKING:
    from .orbital import EventBus
    from .trace import TraceRecorder

SORT_MODES = ("scan", "plan", "apply", "undo", "clear")
_FOLDERID_DESKTOP = "B4BFCC3A-DB2C-424C-B029-7FE99A87C641"
_SORT_PREFIX = "sort:"
_BADGE_W = 140.0  # room for a folder badge
_FIRST_LANE = 20  # lanes below this belong to the shell and to app windows
_folder_lanes: dict[str, int] = {}
_PREVIEW_S = 90.0
_ARGUMENTS: dict[str, tuple[type, ...]] = {
    "mode": (str,), "folder": (str,), "plan_id": (str,), "sort_id": (str,), "assign": (dict,), "keep": (list,),
    "include_folders": (bool,), "min_group": (int,), "show": (bool,), "pace_ms": (int, float),
    "tidy": (bool,),
}


def desktop_folder() -> Path:
    """The person's own Desktop folder, also when OneDrive or a policy moved it."""
    if os.name != "nt":
        return Path.home() / "Desktop"
    out = ctypes.c_void_p()
    shell32 = lib("shell32")
    shell32.SHGetKnownFolderPath.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_void_p, ctypes.c_void_p]
    hr = shell32.SHGetKnownFolderPath(ctypes.byref(GUID.parse(_FOLDERID_DESKTOP)), 0, None, ctypes.byref(out))
    try:
        if hr != 0 or not out.value:
            raise OSError("Windows did not say where the Desktop folder is")
        return Path(ctypes.wstring_at(out.value))
    finally:
        lib("ole32").CoTaskMemFree(out)


def check_sortable(folder: Path) -> Path:
    """Refuse folders where moving files around would break something."""
    root = Path(os.path.abspath(folder))
    if not root.is_dir():
        raise NotADirectoryError(f"{root} is not a folder")
    if root == Path(root.anchor) or root == Path.home():
        raise PermissionError(f"{root} is not a folder to sort; pick one inside it")
    for variable in ("SystemRoot", "ProgramFiles", "ProgramFiles(x86)", "ProgramData", "APPDATA", "LOCALAPPDATA"):
        value = os.environ.get(variable)
        # Temporary folders live in LOCALAPPDATA and hold no installed programs.
        if value and root.is_relative_to(value) and not root.is_relative_to(Path(value) / "Temp"):
            raise PermissionError(f"{root} belongs to Windows or an installed app, so it is left alone")
    if (root / ".git").exists():
        raise PermissionError(f"{root} is a code project; sorting it by file type would break it")
    return root


def _places(view: dict[str, Any] | None) -> dict[str, Place]:
    """Where each desktop icon is. Empty for a folder window, where Windows arranges the icons."""
    return {i["path"]: (i["x"], i["y"]) for i in view["icons"] if "x" in i} if view else {}


def _shell(root: Path, fn: Callable[..., Any], *args: Any) -> Future[Any]:
    """Run shell work for a folder on that folder's own thread, so that two sorts do not queue up."""
    lane = _folder_lanes.setdefault(os.path.normcase(root), _FIRST_LANE + len(_folder_lanes) % 4)
    return submit_com(fn, *args, lane=lane)


@asynccontextmanager
async def until_escape() -> AsyncIterator[Callable[[], str | None]]:
    """While this is open, pressing Esc twice makes the returned function say why to stop."""
    stop: list[str] = []
    guard = new_guard() if os.name == "nt" else None

    async def watch() -> None:
        # Often enough to tell two quick presses apart, also while a cursor is flying.
        while guard is not None and not stop:
            reason = guard.stop_reason()
            if reason is not None:
                stop.append(reason)
            await asyncio.sleep(0.02)

    watcher = asyncio.create_task(watch())
    try:
        yield lambda: stop[0] if stop else None
    finally:
        watcher.cancel()


def badge_places(
    icons: list[tuple[float, float, float, float]], count: int, area: tuple[float, float, float, float]
) -> list[tuple[float, float]]:
    """Places for `count` folder badges beside the icons: to the right if there is room, else below.

    Icons and `area`, the visible part of their window, are given as left, top, width and height.
    """
    if not icons or not count:
        return []
    left, right = min(x for x, _y, _w, _h in icons), max(x + w for x, _y, w, _h in icons)
    top, bottom = min(y for _x, y, _w, _h in icons), max(y + h for _x, y, _w, h in icons)
    end_x, end_y = area[0] + area[2], area[1] + area[3]
    in_a_row = max(1, int((end_x - left) // _BADGE_W))
    rows = math.ceil(count / in_a_row)
    if right + 150 + _BADGE_W > end_x and bottom + 90 + rows * 44 <= end_y:
        step = (min(end_x, max(right, left + in_a_row * _BADGE_W)) - left) / in_a_row
        return [(left + (n % in_a_row) * step, bottom + 100 + (n // in_a_row) * 44) for n in range(count)]
    step = min(64.0, max(30.0, (bottom - top) / count))
    first = max(area[1] + 20.0, (top + bottom) / 2 - step * (count - 1) / 2)
    return [(min(right + 150.0, end_x - _BADGE_W), first + step * n) for n in range(count)]


def tag_place(icon: dict[str, Any], first_x: float, spacing: float) -> tuple[float, float]:
    """Where an icon's tag goes. Close neighbours get theirs at two heights, so that both can be read."""
    if "row_end" in icon:
        return icon["row_end"] + 8, icon["screen_y"] - 10
    lower = spacing < 110 and round((icon["screen_x"] - first_x) / max(1.0, spacing)) % 2 == 1
    return icon["screen_x"] - 34, icon["screen_y"] - (14 if lower else 40)


class CoordinatorDesktopMixin:
    """Desktop sorting for the coordinator."""

    slots: dict[str, CursorSlot]
    event_bus: EventBus
    tracer: TraceRecorder
    _wait_if_paused: Callable[..., Any]

    async def desktop_sort_action(self, arguments: dict[str, Any]) -> dict[str, Any]:
        """Run `desktop_sort` with arguments that came from a tool call."""
        for name, value in arguments.items():
            if name not in _ARGUMENTS:
                raise ValueError(f"desktop_sort has no argument {name!r}; it takes {', '.join(_ARGUMENTS)}")
            if not isinstance(value, _ARGUMENTS[name]):
                raise ValueError(f"desktop_sort argument {name!r} must be a {_ARGUMENTS[name][0].__name__}")
        return await self.desktop_sort(**arguments)

    async def desktop_sort(
        self,
        mode: str = "plan",
        *,
        folder: str | None = None,
        plan_id: str | None = None,
        sort_id: str | None = None,
        assign: dict[str, str | None] | None = None,
        keep: list[str] | None = None,
        include_folders: bool = False,
        min_group: int = 2,
        show: bool = True,
        pace_ms: int = 220,
        tidy: bool = True,
    ) -> dict[str, Any]:
        """Read, plan, apply or undo a desktop sort. Only `apply` with a `plan_id`, and `undo`, move files.

        With `tidy`, `apply` also closes the gaps that sorted icons leave on the desktop.
        """
        if mode not in SORT_MODES:
            raise ValueError(f"Unknown desktop_sort mode {mode!r}; use one of {', '.join(SORT_MODES)}")
        sorter = DesktopSorter()
        if mode == "clear":
            overlay = self._overlay(True)
            if overlay is not None:
                overlay.clear(_SORT_PREFIX)
            return {"mode": mode, "ok": True}
        if mode == "undo":
            return {"mode": mode, **await self._undo_sort(sorter, sort_id)}
        if mode == "apply":
            if not plan_id:
                raise ValueError("apply needs the plan_id from mode 'plan', so that only a plan you saw is carried out")
            return {"mode": mode, **await self._apply_sort(sorter, sorter.load_plan(plan_id), show, pace_ms, tidy)}

        root = check_sortable(Path(folder) if folder else desktop_folder())
        items = await asyncio.to_thread(scan_folder, root)
        view = await self._read_view(root)
        if mode == "scan":
            return {
                "mode": mode, "root": str(root), "count": len(items),
                "items": [
                    {"name": i["name"], "is_folder": i["is_folder"], **({"target": i["target"]} if i.get("target") else {}),
                     **({} if i["is_folder"] else {"suggested": suggest_folder(i)[0]})}
                    for i in items
                ],
                "not_movable": self._not_movable(root, view),
            }
        plan = build_plan(root, items, assign=assign, keep=keep or (), include_folders=include_folders, min_group=min_group)
        plan["kept"].extend(self._not_movable(root, view))
        await asyncio.to_thread(sorter.save_plan, plan)
        shown = self._show_preview(plan, view) if show else 0
        self.event_bus.publish("desktop_sort", {"phase": "planned", "plan_id": plan["plan_id"], "moves": plan["move_count"]})
        return {
            "mode": mode,
            **{k: plan[k] for k in ("plan_id", "root", "move_count", "folders", "kept")},
            "previewed_on_screen": shown,  # tags on icons that are covered by a window appear once it is gone
            "closes_gaps": bool(view and view["on_grid"]),  # the icons that stay will move up, unless tidy is false
            "next": "Nothing has moved. Change it with assign or keep, or call apply with this plan_id.",
        }

    # -- helpers ------------------------------------------------------------------------------

    @staticmethod
    def _overlay(show: bool) -> DesktopOverlay | None:
        """The overlay, or None when it is not wanted or cannot be drawn. Sorting works without it."""
        if not show or os.name != "nt":
            return None
        try:
            return shared_overlay()
        except (OSError, RuntimeError):
            return None

    @staticmethod
    async def _refresh(root: Path) -> None:
        if os.name == "nt":
            await asyncio.wrap_future(_shell(root, refresh_folder, str(root)))

    @staticmethod
    async def _read_view(root: Path) -> dict[str, Any] | None:
        """Icon positions, when this folder is the desktop or is open in Explorer."""
        if os.name != "nt":
            return None
        try:
            is_desktop = os.path.normcase(root) == os.path.normcase(desktop_folder())
            view = await asyncio.wrap_future(_shell(root, read_icons, None if is_desktop else str(root)))
        except (OSError, LookupError, RuntimeError):
            return None
        view["by_name"] = {
            os.path.basename(i["path"]): i
            for i in view["icons"]
            if not i["virtual"] and os.path.normcase(os.path.dirname(i["path"])) == os.path.normcase(root)
        }
        return view

    @staticmethod
    def _not_movable(root: Path, view: dict[str, Any] | None) -> list[dict[str, str]]:
        """Icons that are on screen but not in the person's own folder."""
        if view is None:
            return []
        out = []
        for icon in view["icons"]:
            if icon["virtual"]:
                out.append({"name": icon["label"], "reason": "part of Windows"})
            elif os.path.normcase(os.path.dirname(icon["path"])) != os.path.normcase(root):
                out.append({"name": icon["label"], "reason": "shared by all users of this PC"})
        return out

    def _color_for(self, lane: int) -> str:
        from .coord_vision import DEFAULT_CURSOR_COLORS

        slots = list(self.slots.values())
        return slots[lane % len(slots)].color if slots else DEFAULT_CURSOR_COLORS[lane % len(DEFAULT_CURSOR_COLORS)]

    @staticmethod
    def _boxes(view: dict[str, Any]) -> list[tuple[float, float, float, float]]:
        """Where the icons are on screen: left, top, width and height."""
        return [
            (i["screen_x"] - 26, i["screen_y"] - 26, 52, 52) for i in view["icons"] if "screen_x" in i and "row_end" not in i
        ]

    def _show_preview(self, plan: dict[str, Any], view: dict[str, Any] | None) -> int:
        """Pin a tag on every icon that would move, and draw its path to the folder it would go to."""
        overlay = self._overlay(view is not None)
        if overlay is None or view is None:
            return 0
        prefix = f"{_SORT_PREFIX}{plan['root']}:"
        overlay.clear(prefix)
        hwnd, known = view["hwnd"], view["by_name"]
        moving = [(m, known[m["name"]]) for m in plan["moves"] if "screen_x" in known.get(m["name"], {})]
        places: list[tuple[float, float, float, float]] = [
            (i["row_end"] if "row_end" in i else i["screen_x"] + 26, i["screen_y"] - 26, 100 if "row_end" in i else 0, 52)
            for _m, i in moving
        ]
        spots = badge_places(places, len(plan["folders"]), window_rect(hwnd))
        badges = dict(zip((f["name"] for f in plan["folders"]), spots, strict=False))
        first_x = min((i["screen_x"] for _m, i in moving), default=0.0)
        for lane, folder in enumerate(plan["folders"]):
            if folder["name"] in badges:
                x, y = badges[folder["name"]]
                overlay.show(
                    f"{prefix}folder:{lane}", f"{folder['name']}  {len(folder['items'])}", self._color_for(lane), x, y - 11,
                    arrow=False, over=hwnd, ttl_s=_PREVIEW_S,
                )
        lanes = {f["name"]: n for n, f in enumerate(plan["folders"])}
        for move, icon in moving:
            color, listed = self._color_for(lanes[move["folder"]]), "row_end" in icon
            x, y = tag_place(icon, first_x, view["spacing"][0])
            overlay.show(
                f"{prefix}tag:{move['name']}", f"\u2192 {move['folder']}", color, x, y, arrow=False,
                over=hwnd, anchor=(icon["screen_x"], icon["screen_y"]), ttl_s=_PREVIEW_S,
            )
            start = (icon["row_end"] + 100, icon["screen_y"]) if listed else (icon["screen_x"], icon["screen_y"])
            overlay.beam(
                start, badges[move["folder"]], color, key=f"{prefix}path:{move['name']}", seconds=_PREVIEW_S, over=(hwnd, hwnd)
            )
        return overlay.flush()

    async def _apply_sort(
        self, sorter: DesktopSorter, plan: dict[str, Any], show: bool, pace_ms: int, tidy: bool
    ) -> dict[str, Any]:
        root = check_sortable(Path(plan["root"]))
        view = await self._read_view(root)
        overlay = self._overlay(show and view is not None)
        lanes = max(1, min(len(self.slots) or 6, len(plan["folders"]) or 1))
        seconds = max(0, min(2000, pace_ms)) / 1000.0
        folder_spots: dict[str, tuple[float, float]] = {}
        spots_read = asyncio.Lock()
        labels = [s.label for s in self.slots.values()] or [f"AI-{n + 1:02d}" for n in range(lanes)]
        prefix = f"{_SORT_PREFIX}{plan['root']}:"
        started: list[tuple[float, float]] = []  # where the first cursor appeared
        flying: set[int] = set()

        async def read_folder_spots() -> None:
            """New folders take a moment to appear in Explorer, so look a few times."""
            async with spots_read:
                wanted = {f["name"] for f in plan["folders"]} - set(folder_spots)
                for _ in range(8 if wanted and not folder_spots else 0):
                    now = await self._read_view(root)
                    for name, icon in (now["by_name"] if now else {}).items():
                        if name in wanted and "screen_x" in icon:
                            folder_spots[name] = (icon["screen_x"], icon["screen_y"])
                    if wanted <= set(folder_spots):
                        return
                    await asyncio.sleep(0.1)

        async def before_move(lane: int, move: dict[str, Any]) -> None:
            if not await self._wait_if_paused(timeout_s=600.0):
                raise RuntimeError("it stayed paused for 10 minutes")
            icon = view["by_name"].get(move["from"]) if view is not None else None
            if view is None or overlay is None or icon is None or "screen_x" not in icon:
                await asyncio.sleep(0)
                return
            hwnd, at = view["hwnd"], (icon["screen_x"], icon["screen_y"])
            if not shows_at(hwnd, *at):
                await asyncio.sleep(0)  # a window covers this icon, so do not wait for a show nobody sees
                return
            picture = await self._picture(root / move["from"]) if seconds else None
            folder, color, key = move["to"].split("/", 1)[0], self._color_for(lane), f"{prefix}lane:{lane}"
            started[:] = started or [at]
            overlay.show(
                key, f"{labels[lane % len(labels)]}  {move['from']}", color, *at, over=hwnd, carries=picture,
                born_at=None if lane in flying else started[0],  # new cursors split off from the first one
            )
            flying.add(lane)
            overlay.hide(f"{prefix}tag:{move['from']}")
            await asyncio.gather(read_folder_spots(), asyncio.sleep(seconds / 2))
            overlay.pulse(*at, color, over=hwnd)
            if folder in folder_spots:
                px, py = pointer_position()
                x, y = deflect_point(*folder_spots[folder], HumanBubble(x=px, y=py, radius=48.0, active=True))
                overlay.glide(key, x, y, int(seconds * 1000))
                await asyncio.sleep(seconds)
                overlay.pulse(x, y, color, 70.0, over=hwnd)

        if overlay is not None and view is not None:
            for planned in ("path:", "folder:"):  # a tag stays until its icon is picked up
                overlay.clear(prefix + planned)
            overlay.shadows(self._boxes(view))
        self.event_bus.publish("desktop_sort", {"phase": "moving", "plan_id": plan["plan_id"], "moves": plan["move_count"]})
        try:
            async with until_escape() as stop_reason:
                result = await sorter.apply(
                    plan, lanes=lanes, before_move=before_move, stop_reason=stop_reason,
                    positions={path: list(spot) for path, spot in _places(view).items()},
                )
        finally:
            await self._refresh(root)
            if overlay is not None:
                if started:
                    overlay.merge(f"{prefix}lane:", *started[0])
                    await asyncio.sleep(0.65 if seconds else 0)
                overlay.clear(prefix)
        result["cursors"] = lanes
        if tidy and view is not None and view["on_grid"] and result["status"] == "done" and result["moved"]:
            before, new = _places(view), result["created_folders"]
            result["icons_lined_up"] = await self._arrange_icons(
                root, set(new), {m["name"] for m in plan["moves"]} - {f["name"] for f in result["failed"]},
                lambda now: lined_up(before, _places(now), [now["by_name"][n]["path"] for n in new], tuple(now["spacing"])),
            )
        if result["moved"]:
            result["undo"] = f"Call undo with sort_id {result['sort_id']!r} to put everything back."
        self.tracer.record("desktop_sort", {k: result[k] for k in ("sort_id", "status", "planned", "moved", "verified")})
        self.event_bus.publish("desktop_sort", {"phase": result["status"], "sort_id": result["sort_id"], "moved": result["moved"]})
        return result

    @staticmethod
    async def _picture(path: Path) -> dict[str, Any] | None:
        """The icon a cursor carries. It is only decoration, so a problem with it stops nothing."""
        if os.name != "nt":
            return None
        try:
            return await asyncio.wait_for(asyncio.wrap_future(_shell(path.parent, picture_of, str(path))), 0.5)
        except (OSError, RuntimeError, asyncio.TimeoutError):
            return None

    async def _arrange_icons(
        self, root: Path, present: set[str], absent: set[str], goal: Callable[[dict[str, Any]], dict[str, Place]]
    ) -> int:
        """Put icons on their spots once Explorer shows the files as they are now. Returns how many are there."""
        for _ in range(20):
            view = await self._read_view(root)
            if view is None or not view["placeable"]:
                return 0
            if present <= set(view["by_name"]) and not absent & set(view["by_name"]):
                return await asyncio.wrap_future(submit_com(place_icons, goal(view)))
            await asyncio.sleep(0.15)  # it still shows an older state
        return 0

    async def _undo_sort(self, sorter: DesktopSorter, sort_id: str | None) -> dict[str, Any]:
        result = await asyncio.to_thread(sorter.undo, sort_id)
        root, names = Path(result["root"]), set(result.pop("restored_names"))
        old = {path: (spot[0], spot[1]) for path, spot in result.pop("positions").items()}
        await self._refresh(root)
        result["icons_repositioned"] = (
            await self._arrange_icons(root, names, set(result["removed_folders"]), lambda _now: old) if old else 0
        )
        self.tracer.record("desktop_sort_undo", {"sort_id": result["sort_id"], "restored": result["restored"]})
        self.event_bus.publish("desktop_sort", {"phase": "undone", "sort_id": result["sort_id"]})
        return result
