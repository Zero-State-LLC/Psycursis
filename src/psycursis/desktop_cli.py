"""`psycursis do desktop ...`: sort a desktop, or work several windows at once, from a terminal.

Runs in this process, not in the browser daemon, because it needs the person's own screen.
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import json
import sys
from pathlib import Path
from typing import Any

from ._types import as_dict, as_dict_list, as_float, as_list
from .backends.base import CursorBackend
from .backends.mock import MockMultiCursorBackend
from .backends.windows_desktop import WindowsDesktopBackend
from .coord_windows import LAYOUTS
from .coordinator import MultiCursorCoordinator
from .desktop_lanes import parse_lanes
from .win_com import is_windows

_SORTING = ("scan", "plan", "preview", "apply", "undo")
_WINDOWS = ("windows", "arrange", "restore", "wall", "watch", "run")


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="psycursis do desktop", description="Sort a screen of icons into folders, or work several windows at once.",
        epilog="apply PLAN_ID | undo [SORT_ID] | arrange WINDOW... | restore [LAYOUT_ID] | wall WINDOW... | "
        "watch TEXT WINDOW... | run LANES.json. A WINDOW is a window_id, part of a title or app name, or 'all'.",
    )
    parser.add_argument("action", choices=[*_SORTING, *_WINDOWS])
    parser.add_argument("names", nargs="*", help="What the action works on; see below.")
    parser.add_argument("--layout", choices=LAYOUTS, default="grid", help="How arrange places the windows.")
    parser.add_argument("--out", default="psycursis-wall.png", help="Where wall saves its picture.")
    parser.add_argument("--every", action="store_true", help="watch: wait for the text in every window, not just one.")
    parser.add_argument("--timeout", type=float, default=60.0, help="watch: give up after this many seconds.")
    parser.add_argument("--folder", help="Sort this folder instead of your desktop.")
    parser.add_argument("--assign", action="append", default=[], metavar="NAME=FOLDER", help="Send one item to a folder of your choice.")
    parser.add_argument("--keep", action="append", default=[], metavar="NAME", help="Leave this item where it is.")
    parser.add_argument("--include-folders", action="store_true", help="Also move loose folders into 'Folders'.")
    parser.add_argument("--seconds", type=float, default=15.0, help="How long preview keeps its tags on screen.")
    parser.add_argument("--no-show", action="store_true", help="Do not draw cursors or tags.")
    parser.add_argument("--no-tidy", action="store_true", help="apply: leave gaps where icons were, instead of closing up.")
    parser.add_argument("--json", action="store_true", help="Print the full result as JSON.")
    return parser


def _describe(result: dict[str, object]) -> str:
    """Say in plain text what a result means."""
    if result.get("mode") in _WINDOWS:
        return _describe_windows(result)
    if "windows" in result:
        return "\n".join(f"{w['window_id']:>10}  {w['app']:<24} {w['title']}" for w in as_dict_list(result["windows"]))
    mode = result["mode"]
    lines: list[str] = []
    if mode == "scan":
        for item in as_dict_list(result["items"]):
            lines.append(f"{item['name']}  ({item.get('suggested') or 'folder'})")
        lines.append(f"\n{result['count']} items in {result['root']}")
    elif mode == "plan":
        for folder in as_dict_list(result["folders"]):
            lines.append(f"{folder['name']}{'' if folder['exists'] else ' (new)'}")
            lines.extend(f"    {name}" for name in as_list(folder["items"]))
        if result["kept"]:
            lines.append("Stays where it is")
            lines.extend(f"    {k['name']}  ({k['reason']})" for k in as_dict_list(result["kept"]))
        lines.append(f"\n{result['move_count']} items would move. Nothing has moved yet.")
        if result["move_count"] and result.get("closes_gaps"):
            lines.append("The icons that stay will close up behind the new folders. To leave them where they are, add --no-tidy.")
        if result["move_count"]:
            lines.append(f"To do it:  psycursis do desktop apply {result['plan_id']}")
    elif mode == "apply":
        lines.append(f"Moved {result['verified']} of {result['planned']} items in {as_float(result['elapsed_ms']) / 1000:.1f} s.")
        if result["stopped_because"]:
            lines.append(f"Stopped early: {result['stopped_because']}.")
        lines.extend(f"    Not moved: {f['name']} ({f['error']})" for f in as_dict_list(result["failed"]))
        lines.extend(f"    Renamed, the name was taken: {r['name']} -> {r['to']}" for r in as_dict_list(result["renamed"]))
        if result["moved"]:
            lines.append(f"To put it all back:  psycursis do desktop undo {result['sort_id']}")
    elif mode == "undo":
        lines.append(f"Put {result['restored']} items back in {result['root']}.")
        lines.extend(f"    Left in place: {left['name']} ({left['error']})" for left in as_dict_list(result["left_in_place"]))
    return "\n".join(lines)


def _describe_windows(result: dict[str, object]) -> str:
    mode = result["mode"]
    lines: list[str] = []
    if mode == "arrange":
        lines.extend(f"{'Placed' if w['ok'] else 'Problem'}  {w['title']}{'' if w['ok'] else ': ' + str(w['error'])}" for w in as_dict_list(result["windows"]))
        lines.append(f"\nTo put them back:  psycursis do desktop restore {result['layout_id']}")
    elif mode == "restore":
        lines.append(f"Put {result['restored']} windows back.")
        gone = as_list(result["gone"])
        if gone:
            lines.append(f"{len(gone)} have been closed since.")
        lines.extend(f"Problem with window {w['window_id']}: {w['error']}" for w in as_dict_list(result["failed"]))
    elif mode == "wall":
        lines.append(f"Saved a picture of {len(as_list(result['windows']))} windows to {result['saved_to']}")
    elif mode == "watch":
        lines.extend(f"After {f['after_s']} s in {f['title']}: {f['text']}" for f in as_dict_list(result["found"]))
        lines.extend(f"Not in {title}" for title in as_list(result["not_found_in"]))
        lines.extend(f"Problem with {p['title']}: {p['error']}" for p in as_dict_list(result["problems"]))
    else:
        for lane in as_dict_list(result["lanes"]):
            lines.append(f"{'Done' if lane['ok'] else 'Stopped'}  {lane['title']}  ({len(as_list(lane['steps_done']))} steps)")
            if not lane["ok"]:
                lines.append(f"    at {lane['stopped_at']}: {lane['error']}")
        lines.extend(f"{name} = {value}" for name, value in as_dict(result["values"]).items())
    if result.get("stopped_because"):
        lines.append(f"Stopped early: {result['stopped_because']}.")
    return "\n".join(lines)


async def _run_windows(args: argparse.Namespace, coordinator: MultiCursorCoordinator) -> dict[str, object]:
    if not is_windows():
        raise RuntimeError("Working with app windows needs Psycursis to run on Windows itself")
    names: list[int | str] = [int(n) if n.isdigit() else n for n in args.names]
    chosen: Any = "all" if names == ["all"] else names
    if args.action == "windows":
        return await coordinator.window_state()
    if args.action == "restore":
        return await coordinator.desktop_windows("restore", layout_id=args.names[0] if args.names else None)
    if args.action == "run":
        if len(args.names) != 1:
            raise ValueError("run needs one JSON file that holds the lanes")
        lanes = json.loads(Path(args.names[0]).read_text(encoding="utf-8"))
        await coordinator.init_pool(count=len(parse_lanes(lanes)))
        return await coordinator.desktop_windows("run", lanes=lanes)
    if args.action == "watch":
        if len(names) < 2:
            raise ValueError("watch needs the text to wait for, and then at least one window")
        where = "all" if names[1:] == ["all"] else names[1:]
        return await coordinator.desktop_windows(
            "watch", windows=where, find=args.names[0], until="all" if args.every else "any", timeout_s=args.timeout
        )
    if args.action == "arrange":
        return await coordinator.desktop_windows("arrange", windows=chosen, layout=args.layout)
    result = await coordinator.desktop_windows("wall", windows=chosen)
    out = Path(args.out).resolve()
    shot = as_dict(result.pop("screenshot"))
    out.write_bytes(base64.b64decode(str(shot["data_base64"])))
    return {**result, "saved_to": str(out)}


async def _run(args: argparse.Namespace) -> dict[str, object]:
    backend: CursorBackend = WindowsDesktopBackend() if is_windows() else MockMultiCursorBackend(latency_ms=0.0)
    coordinator = MultiCursorCoordinator(backend)
    try:
        if args.action in _WINDOWS:
            return await _run_windows(args, coordinator)
        if args.action in {"apply", "undo"}:
            target_id = args.names[0] if args.names else None
            if args.action == "apply":
                return await coordinator.desktop_sort("apply", plan_id=target_id, show=not args.no_show, tidy=not args.no_tidy)
            return await coordinator.desktop_sort("undo", sort_id=target_id, show=not args.no_show, tidy=not args.no_tidy)
        assign: dict[str, str | None] = {}
        for pair in args.assign:
            name, equals, folder = pair.rpartition("=")
            if not equals or not name:
                raise ValueError(f"--assign needs NAME=FOLDER, not {pair!r}")
            assign[name] = folder
        preview = args.action == "preview"
        result = await coordinator.desktop_sort(
            "plan" if preview else args.action, folder=args.folder, assign=assign, keep=args.keep,
            include_folders=args.include_folders, show=preview and not args.no_show,
        )
        if preview and is_windows() and not args.no_show:
            print("Showing the plan on your desktop. Press Ctrl+C to close it sooner.", file=sys.stderr, flush=True)
            await asyncio.sleep(max(0.0, min(90.0, args.seconds)))
        return result
    finally:
        await coordinator.close_pool()


def handle_desktop_command(argv: list[str]) -> int:
    args = _parser().parse_args(argv)
    try:
        result = asyncio.run(_run(args))
    except KeyboardInterrupt:
        return 130
    except (OSError, RuntimeError, ValueError, LookupError) as exc:
        message = str(exc.args[0]) if isinstance(exc, KeyError) and exc.args else str(exc)
        print(json.dumps({"ok": False, "error": message}) if args.json else f"Error: {message}", file=sys.stderr)
        return 1
    text = json.dumps(result, indent=2) if args.json else _describe(result)
    encoding = sys.stdout.encoding or "utf-8"
    print(text.encode(encoding, "replace").decode(encoding))  # a name may use letters this terminal lacks
    return 0 if result.get("ok", True) else 1
