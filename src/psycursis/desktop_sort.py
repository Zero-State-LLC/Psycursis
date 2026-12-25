"""Sort a screen of icons into folders: plan first, apply only that plan, and undo it exactly.

Pure stdlib and OS-independent. Files are only ever renamed into folders beside them. Nothing is
deleted, overwritten or opened, and every move is written to a journal before it happens.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import re
import struct
import time
from collections.abc import Awaitable, Callable, Iterable
from pathlib import Path

from ._types import as_dict_list, as_list, as_str_list
from .storage import atomic_write_json, read_json_safe
from .store_apps import StoreRecords

logger = logging.getLogger(__name__)

MAX_ITEMS = 2000
_ID_RE = re.compile(r"^[0-9a-f]{12}$")
_RESERVED_NAMES = {"CON", "PRN", "AUX", "NUL", *(f"{p}{n}" for p in ("COM", "LPT") for n in range(1, 10))}

_EXTENSIONS: dict[str, str] = {
    ext: folder
    for folder, exts in {
        "Documents": "pdf doc docx docm odt rtf txt md tex epub mobi pages one xps",
        "Spreadsheets": "xls xlsx xlsm xlsb ods csv tsv numbers",
        "Presentations": "ppt pptx pptm odp key",
        "Pictures": "jpg jpeg png gif bmp webp svg tif tiff heic avif ico psd ai xcf raw cr2 nef",
        "Videos": "mp4 mkv mov avi webm wmv m4v flv mpg mpeg",
        "Music": "mp3 wav flac ogg m4a aac wma opus mid midi",
        "Archives": "zip 7z rar tar gz bz2 xz zst iso",
        "Installers": "exe msi msix appx appxbundle msixbundle dmg pkg deb rpm appimage",
        "Code": "py js ts tsx jsx java c cpp h hpp cs go rs rb php html css json yaml yml toml xml sh ps1 bat sql ipynb",
        "3D Models": "stl obj fbx glb gltf blend 3mf step stp dae usdz",
        "Fonts": "ttf otf woff woff2",
    }.items()
    for ext in exts.split()
}
_UNFINISHED = {"crdownload", "part", "partial", "download", "opdownload", "tmp"}
# A lone spreadsheet should not get a folder of its own.
_PARENT = {"Spreadsheets": "Documents", "Presentations": "Documents"}
_ALIASES = {
    "pictures": {"pictures", "images", "photos", "pics", "screenshots"},
    "documents": {"documents", "docs"},
    "music": {"music", "audio", "songs"},
    "videos": {"videos", "movies", "video", "clips"},
    "apps": {"apps", "applications", "programs", "shortcuts", "software"},
    "games": {"games"},
    "web links": {"web links", "links", "bookmarks"},
    "archives": {"archives", "zips", "compressed"},
    "installers": {"installers", "setup files", "setups"},
    "code": {"code", "scripts"},
}
_GAME_URL = re.compile(r"^(steam|com\.epicgames\.launcher|uplay|origin2?|battlenet|goggalaxy|roblox)[\w.+-]*:", re.I)
_GAME_PATH = re.compile(
    r"[\\/](steamapps|epic games(?![\\/](?:launcher|ue_))|riot games|gog games|gog galaxy[\\/]games|ea games|ubisoft game launcher[\\/]games|"
    r"xboxgames)[\\/]", re.I
)


class StalePlanError(RuntimeError):
    """The folder changed after the plan was made, so applying it could do something unexpected."""


# ---------------------------------------------------------------------------
# Reading
# ---------------------------------------------------------------------------


def parse_lnk_target(data: bytes) -> str:
    """Read the local target path from a Windows .lnk file, or return "" if it has none."""
    try:
        if data[:4] != b"\x4c\x00\x00\x00":
            return ""
        flags = struct.unpack_from("<I", data, 20)[0]
        pos = 76
        if flags & 0x1:  # HasLinkTargetIDList
            pos += 2 + struct.unpack_from("<H", data, pos)[0]
        if not flags & 0x2:  # HasLinkInfo
            return ""
        _size, header, info_flags, _vol, base, _net, _suffix = struct.unpack_from("<7I", data, pos)
        if not info_flags & 0x1:
            return ""
        if header >= 0x24:  # a Unicode copy of the path is present
            start = pos + struct.unpack_from("<I", data, pos + 0x1C)[0]
            end = start
            while data[end : end + 2] not in (b"\x00\x00", b""):
                end += 2
            return data[start:end].decode("utf-16-le", "replace")
        start = pos + base
        return data[start : data.index(b"\x00", start)].decode("mbcs" if os.name == "nt" else "cp1252", "replace")
    except (struct.error, ValueError, IndexError):
        return ""


def _shortcut_target(path: Path) -> str:
    """Where a .lnk or .url points. Reads at most 64 KB and never follows it."""
    try:
        with path.open("rb") as handle:
            data = handle.read(65536)
    except OSError:
        return ""
    if path.suffix.lower() == ".lnk":
        return parse_lnk_target(data)
    match = re.search(rb"^URL=(.+?)\r?$", data, re.M | re.I)
    return match.group(1).decode("utf-8", "replace").strip() if match else ""


def scan_folder(root: Path, stores: StoreRecords | None = None) -> list[dict[str, object]]:
    """List what a person sees in a folder. Hidden and system files are left out."""
    stores = stores or StoreRecords.of_this_pc()
    items: list[dict[str, object]] = []
    with os.scandir(root) as entries:
        for entry in entries:
            try:
                info = entry.stat(follow_symlinks=False)
            except OSError as exc:
                logger.debug("Skipping unreadable desktop entry %s: %s", entry.name, exc)
                continue
            attributes = getattr(info, "st_file_attributes", 0)
            if entry.name.startswith(".") or attributes & 0x6:  # hidden, system
                continue
            # Junctions count as links. OneDrive folders also carry a reparse tag, but are real folders.
            link = entry.is_symlink() or getattr(info, "st_reparse_tag", 0) == 0xA0000003
            is_folder = entry.is_dir()
            item: dict[str, object] = {
                "name": entry.name,
                "is_folder": is_folder,
                "is_link": link and is_folder,
                "size": 0 if is_folder else info.st_size,
                "modified_ns": info.st_mtime_ns,
            }
            if not is_folder and entry.name.lower().endswith((".lnk", ".url")):
                target = _shortcut_target(Path(entry.path))
                item["target"] = target
                item["store_tool"] = stores.is_tool(target)
            items.append(item)
            if len(items) > MAX_ITEMS:
                raise ValueError(f"{root} holds more than {MAX_ITEMS} items; sort a smaller folder")
    return sorted(items, key=lambda i: str(i["name"]).lower())


# ---------------------------------------------------------------------------
# Planning
# ---------------------------------------------------------------------------


def suggest_folder(item: dict[str, object]) -> tuple[str, str]:
    """Suggest a folder for one file, and say why."""
    name = str(item["name"])
    ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
    target = str(item.get("target") or "")
    if ext == "url":
        if _GAME_URL.match(target):
            if item.get("store_tool"):
                return "Apps", "software from a game store"
            return "Games", "shortcut that starts a game"
        return "Web Links", "web shortcut"
    if ext == "lnk":
        if _GAME_PATH.search(target) and not item.get("store_tool"):
            return "Games", "shortcut to an installed game"
        target_ext = target.rsplit(".", 1)[-1].lower() if "." in target else ""
        if target_ext in _EXTENSIONS and target_ext not in {"exe", "msi", "bat", "ps1"}:
            return _EXTENSIONS[target_ext], f"shortcut to a .{target_ext} file"
        return "Apps", "app shortcut"
    if ext in _EXTENSIONS:
        return _EXTENSIONS[ext], f".{ext} file"
    return "Other", f"unknown type .{ext}" if ext else "no file type"


def check_folder_name(name: str) -> str:
    """Accept only a plain name for a folder directly inside the sorted one."""
    clean = str(name).strip()
    bad = (
        not clean
        or len(clean) > 100
        or clean.endswith(".")
        or re.search(r'[<>:"/\\|?*\x00-\x1f]', clean)
        or clean.split(".")[0].upper() in _RESERVED_NAMES
    )
    if bad:
        raise ValueError(f"{name!r} cannot be a folder name here; use a plain name such as 'Work'")
    return clean


def _match_existing(folder: str, existing: dict[str, str]) -> str:
    """Reuse a folder the person already has, such as 'Images' for pictures."""
    key = folder.lower()
    if key in existing:
        return existing[key]
    for alias in sorted(_ALIASES.get(key, ())):
        if alias in existing:
            return existing[alias]
    return folder


def _plan_id(root: str, moves: list[dict[str, object]]) -> str:
    raw = json.dumps([root, [[m["name"], m["folder"], m["size"], m["modified_ns"]] for m in moves]])
    return hashlib.sha256(raw.encode("utf-8", "surrogatepass")).hexdigest()[:12]


def build_plan(
    root: Path | str,
    items: list[dict[str, object]],
    *,
    assign: dict[str, str | None] | None = None,
    keep: Iterable[str] = (),
    include_folders: bool = False,
    min_group: int = 2,
) -> dict[str, object]:
    """Decide where each item goes, without touching any file.

    `assign` maps an item's name to a folder, or to None to leave it. It wins over the suggestions,
    which only look at file types and shortcut targets. `keep` lists names to leave in place.
    """
    by_name = {str(i["name"]): i for i in items}
    overrides = dict(assign or {})
    kept_names = set(keep)
    unknown = sorted((set(overrides) | kept_names) - set(by_name))
    if unknown:
        raise ValueError(f"Not in this folder: {', '.join(unknown[:10])}")
    existing = {
        str(i["name"]).lower(): str(i["name"]) for i in items if i["is_folder"] and not i.get("is_link")
    }
    chosen: dict[str, tuple[str, str]] = {}
    kept: list[dict[str, str]] = []
    for name, item in by_name.items():
        if name in kept_names or (name in overrides and overrides[name] is None):
            kept.append({"name": name, "reason": "you asked to keep it"})
        elif name in overrides:
            folder = check_folder_name(str(overrides[name]))
            chosen[name] = (existing.get(folder.lower(), folder), "you chose this folder")
        elif item["is_folder"]:
            if include_folders and not item.get("is_link"):
                chosen[name] = ("Folders", "folder")
            else:
                kept.append({"name": name, "reason": "folder"})
        elif name.lower().rsplit(".", 1)[-1] in _UNFINISHED:
            kept.append({"name": name, "reason": "still being downloaded or written"})
        else:
            folder, why = suggest_folder(item)
            chosen[name] = (_match_existing(folder, existing), why)

    # Small suggested groups join a broader folder instead of adding clutter.
    for _ in range(2):
        sizes: dict[str, int] = {}
        for folder, _why in chosen.values():
            sizes[folder] = sizes.get(folder, 0) + 1
        for name, (folder, why) in list(chosen.items()):
            small = sizes[folder] < min_group and folder.lower() not in existing
            if small and folder != "Other" and why != "you chose this folder":
                chosen[name] = (_match_existing(_PARENT.get(folder, "Other"), existing), why)

    leftovers = [n for n, (folder, _why) in chosen.items() if folder == "Other"]
    if len(leftovers) < min_group and "other" not in existing:
        for name in leftovers:
            if chosen[name][1] != "you chose this folder":
                del chosen[name]
                kept.append({"name": name, "reason": "nothing else like it here"})

    # A folder that receives items stays where it is.
    receiving = {folder.lower() for folder, _why in chosen.values()}
    for name in [n for n in chosen if n.lower() in receiving]:
        if not by_name[name]["is_folder"]:
            raise ValueError(f"A file is already named {name!r}, so no folder can have that name")
        del chosen[name]
        kept.append({"name": name, "reason": "receives other items"})

    moves = [
        {
            "name": name,
            "folder": folder,
            "reason": why,
            "size": by_name[name]["size"],
            "modified_ns": by_name[name]["modified_ns"],
        }
        for name, (folder, why) in sorted(chosen.items(), key=lambda kv: (kv[1][0].lower(), kv[0].lower()))
    ]
    folders: dict[str, dict[str, object]] = {}
    for move in moves:
        fname = str(move["folder"])
        entry = folders.setdefault(
            fname, {"name": fname, "exists": fname.lower() in existing, "items": []}
        )
        as_list(entry["items"]).append(move["name"])
    root_text = str(root)
    return {
        "plan_id": _plan_id(root_text, moves),
        "root": root_text,
        "created_at": round(time.time(), 2),
        "move_count": len(moves),
        "folders": list(folders.values()),
        "moves": moves,
        "kept": kept,
    }


# ---------------------------------------------------------------------------
# Applying and undoing
# ---------------------------------------------------------------------------


def _free_name(folder: Path, name: str, taken: set[str]) -> str:
    """Return `name`, or 'name (2).ext' and so on when something already has it."""
    stem, dot, ext = name.rpartition(".")
    if not dot or not stem:
        stem, ext = name, ""
    candidate, n = name, 2
    while candidate.lower() in taken or os.path.lexists(folder / candidate):
        candidate = f"{stem} ({n}){'.' + ext if ext else ''}"
        n += 1
    taken.add(candidate.lower())
    return candidate


def _rename_new(source: Path, dest: Path) -> None:
    """Rename without ever replacing something that is already there."""
    if os.path.lexists(dest):
        raise FileExistsError(f"{dest.name!r} already exists there")
    source.rename(dest)


def _plain_error(exc: OSError) -> str:
    if isinstance(exc, FileNotFoundError):
        return "it is no longer there"
    if isinstance(exc, FileExistsError):
        return str(exc)
    if getattr(exc, "winerror", None) == 32:
        return "another program has it open"
    if isinstance(exc, PermissionError):
        return "Windows did not allow it" if os.name == "nt" else "permission denied"
    return exc.strerror or type(exc).__name__


class DesktopSorter:
    """Stores plans and journals, and carries out or reverses a plan."""

    def __init__(self, store: Path | None = None) -> None:
        self.store = store if store is not None else Path.home() / ".psycursis" / "desktop"

    def _file(self, kind: str, item_id: str) -> Path:
        if not _ID_RE.match(item_id):
            raise ValueError(f"{item_id!r} is not a valid id")
        return self.store / kind / f"{item_id}.json"

    def save_plan(self, plan: dict[str, object]) -> None:
        atomic_write_json(self._file("plans", str(plan["plan_id"])), plan)

    def load_plan(self, plan_id: str) -> dict[str, object]:
        plan = read_json_safe(self._file("plans", plan_id))
        if not isinstance(plan, dict):
            raise KeyError(f"No plan {plan_id!r}. Make one first with mode 'plan'.")
        return plan

    def last_sort_id(self) -> str | None:
        """The newest sort that has not been undone."""
        folder = self.store / "journal"
        entries = [read_json_safe(p) for p in folder.glob("*.json")] if folder.is_dir() else []
        open_sorts = [
            e for e in entries
            if isinstance(e, dict) and e.get("status") != "undone"
            and (e.get("status") == "moving" or any(m["state"] == "moved" for m in e["moves"]))
        ]
        return max(open_sorts, key=lambda e: e["started_at"])["sort_id"] if open_sorts else None

    @staticmethod
    def check_fresh(plan: dict[str, object]) -> None:
        """Refuse a plan if any planned item changed, vanished, or its folder became a file."""
        root = Path(str(plan["root"]))
        now = {i["name"]: i for i in scan_folder(root)}
        moves_list = as_dict_list(plan["moves"])
        folders_list = as_dict_list(plan["folders"])
        changed = [
            str(m["name"])
            for m in moves_list
            if m["name"] not in now
            or now[str(m["name"])]["size"] != m["size"]
            or (now[str(m["name"])]["modified_ns"] != m["modified_ns"] and not now[str(m["name"])]["is_folder"])
        ]
        blocked = [str(f["name"]) for f in folders_list if os.path.lexists(root / str(f["name"])) and not (root / str(f["name"])).is_dir()]
        if changed or blocked:
            raise StalePlanError(
                f"The folder changed since this plan was made ({', '.join((changed + blocked)[:5])}). "
                "Nothing was moved. Make a new plan."
            )

    async def apply(
        self,
        plan: dict[str, object],
        *,
        lanes: int = 1,
        before_move: Callable[[int, dict[str, object]], Awaitable[None]] | None = None,
        stop_reason: Callable[[], str | None] | None = None,
        positions: dict[str, list[int]] | None = None,
    ) -> dict[str, object]:
        """Carry out a plan with up to `lanes` folders filled at the same time.

        `positions` says where every icon is, by full path, so that undo can restore the whole layout.
        """
        self.check_fresh(plan)
        root = Path(str(plan["root"]))
        started = time.time()
        sort_id = hashlib.sha256(f"{plan['plan_id']}{started}".encode()).hexdigest()[:12]
        journal_moves: list[dict[str, object]] = []
        created_folders: list[str] = []
        journal: dict[str, object] = {
            "sort_id": sort_id,
            "plan_id": plan["plan_id"],
            "root": plan["root"],
            "started_at": started,
            "status": "moving",
            "created_folders": created_folders,
            "positions": positions or {},
            "moves": journal_moves,
        }
        path = self._file("journal", sort_id)
        queues: list[list[dict[str, object]]] = []
        plan_moves = as_dict_list(plan["moves"])
        for folder in as_dict_list(plan["folders"]):
            fname = str(folder["name"])
            wanted = set(as_str_list(folder["items"]))
            taken: set[str] = set()
            queue: list[dict[str, object]] = []
            for move in plan_moves:
                mname = str(move["name"])
                if move["folder"] == fname and mname in wanted:
                    new_name = _free_name(root / fname, mname, taken)
                    queue.append({"from": mname, "to": f"{fname}/{new_name}", "state": "planned"})
            journal_moves.extend(queue)
            queues.append(queue)
            if not (root / fname).exists():
                created_folders.append(fname)
        atomic_write_json(path, journal)  # written first, so a crash can always be undone
        made: list[Path] = []
        try:
            for name in created_folders:
                (root / name).mkdir()
                made.append(root / name)
        except OSError:  # for example a folder that Windows protects against changes
            for folder_path in made:
                folder_path.rmdir()
            atomic_write_json(path, {**journal, "status": "stopped", "created_folders": []})
            raise

        stopped: list[str] = []

        def must_stop() -> bool:
            reason = stop_reason() if stop_reason is not None else None
            if reason is not None:
                stopped.append(reason)
            return bool(stopped)

        async def run_lane(lane: int) -> None:
            while queues and not stopped:
                for move in queues.pop(0):
                    if must_stop():
                        return
                    if before_move is not None:
                        await before_move(lane, move)
                        if must_stop():  # stopped while the cursor was on its way
                            return
                    try:
                        _rename_new(root / str(move["from"]), root / str(move["to"]))
                        move["state"] = "moved"
                    except OSError as exc:
                        move["state"] = "failed"
                        move["error"] = _plain_error(exc)
                    atomic_write_json(path, journal)

        async def guarded(lane: int) -> None:
            try:
                await run_lane(lane)
            except Exception as exc:
                stopped.append(f"an error: {exc}")  # the other lanes stop before their next move

        try:
            await asyncio.gather(*(guarded(n) for n in range(max(1, min(lanes, len(queues) or 1)))))
        finally:
            for name in list(created_folders):
                try:
                    (root / name).rmdir()  # succeeds only when nothing went into it
                    created_folders.remove(name)
                except OSError as exc:
                    logger.debug("Keeping non-empty folder %s during apply cleanup: %s", name, exc)
            journal["status"] = "stopped" if stopped or any(queues) else "done"
            atomic_write_json(path, journal)

        # Trust the disk, not our own bookkeeping.
        moved = [m for m in journal_moves if m["state"] == "moved"]
        verified = [
            m for m in moved if os.path.lexists(root / str(m["to"])) and not os.path.lexists(root / str(m["from"]))
        ]
        failed = [{"name": m["from"], "error": m["error"]} for m in journal_moves if m["state"] == "failed"]
        return {
            "sort_id": sort_id,
            "status": journal["status"],
            "ok": not stopped and not failed and len(verified) == len(plan_moves),
            "stopped_because": stopped[0] if stopped else None,
            "planned": len(plan_moves),
            "moved": len(moved),
            "verified": len(verified),
            "failed": failed,
            "renamed": [{"name": m["from"], "to": m["to"]} for m in moved if str(m["to"]).split("/", 1)[1] != m["from"]],
            "created_folders": list(created_folders),
            "elapsed_ms": round((time.time() - started) * 1000),
        }

    def undo(self, sort_id: str | None = None) -> dict[str, object]:
        """Put everything from one sort back. Never overwrites; reports what it had to leave."""
        chosen = sort_id or self.last_sort_id()
        if chosen is None:
            raise KeyError("There is no sort to undo")
        path = self._file("journal", chosen)
        journal = read_json_safe(path)
        if not isinstance(journal, dict):
            raise KeyError(f"No sort {chosen!r}")
        if journal["status"] == "undone":
            raise ValueError(f"Sort {chosen!r} was already undone")
        root = Path(journal["root"])
        restored: list[str] = []
        left: list[dict[str, str]] = []
        for move in reversed(journal["moves"]):
            source, home = root / move["to"], root / move["from"]
            # "planned" can also mean moved: a crash can come between the rename and the note about it.
            crashed_midway = move["state"] == "planned" and os.path.lexists(source) and not os.path.lexists(home)
            if move["state"] != "moved" and not crashed_midway:
                continue
            try:
                _rename_new(source, home)
                move["state"] = "restored"
                restored.append(move["from"])
            except OSError as exc:
                left.append({"name": move["from"], "error": _plain_error(exc)})
            atomic_write_json(path, journal)
        removed = []
        for name in journal["created_folders"]:
            try:
                (root / name).rmdir()
                removed.append(name)
            except OSError as exc:
                logger.debug("Keeping non-empty folder %s during undo: %s", name, exc)  # not empty: something was added to it since
        journal["status"] = "partly_undone" if left else "undone"
        atomic_write_json(path, journal)
        return {
            "sort_id": chosen,
            "ok": not left,
            "restored": len(restored),
            "restored_names": restored,
            "left_in_place": left,
            "removed_folders": removed,
            "root": journal["root"],
            "positions": journal["positions"],
        }
