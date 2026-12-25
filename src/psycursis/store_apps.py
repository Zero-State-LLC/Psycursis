"""Ask the game stores on this PC whether something they installed is a game or a tool.

Epic and Steam also deliver software such as Twinmotion or Blender, with shortcuts that look exactly
like those of games. Both keep a local record of what each item is. Those records are only read, at
fixed places: a path found inside a shortcut is never opened, since it could lead anywhere.
"""

from __future__ import annotations

import json
import logging
import os
import re
import struct
import sys
from pathlib import Path
from urllib.parse import unquote

logger = logging.getLogger(__name__)

_EPIC_URL = re.compile(r"^com\.epicgames\.launcher://apps/([^?#]+)", re.I)
_STEAM_URL = re.compile(r"^steam://(?:rungameid|run|launch)/(\d+)", re.I)
_EPIC_TOOLS = {"software", "engines"}
_STEAM_TOOLS = {"application", "tool"}
_LIMIT = 4_000_000  # bytes read of any single record


def _epic_folder() -> Path | None:
    base = os.environ.get("PROGRAMDATA")
    return Path(base, "Epic", "EpicGamesLauncher", "Data", "Manifests") if base else None


def _steam_folder() -> Path | None:
    if sys.platform == "win32":
        import winreg

        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as key:
                return Path(str(winreg.QueryValueEx(key, "SteamPath")[0]))
        except OSError:
            return None
    return None


class StoreRecords:
    """What the stores say. Each record is read once, and only when a shortcut needs it."""

    def __init__(self, epic: Path | None = None, steam: Path | None = None) -> None:
        self._epic_folder, self._steam_folder = epic, steam
        self._epic: tuple[set[str], list[str]] | None = None
        self._steam: set[int] | None = None
        self._steam_places: tuple[str, ...] | None = None

    @classmethod
    def of_this_pc(cls) -> StoreRecords:
        return cls(_epic_folder(), _steam_folder())

    def is_tool(self, target: str) -> bool:
        """True only if a store says that this shortcut starts software and not a game."""
        match, place = _STEAM_URL.match(target), _plain(target)
        if match or "\\steamapps\\common\\" in place:
            if self._steam is None:
                self._steam = _steam_tools(self._steam_folder)
            if match:
                return int(match[1]) in self._steam
            if self._steam_places is None:
                self._steam_places = tuple(_steam_places(self._steam_folder, self._steam))
            return place.startswith(self._steam_places)
        link = _EPIC_URL.match(target)
        if not link and "epic games" not in place:
            return False
        if self._epic is None:
            self._epic = _epic_tools(self._epic_folder)
        names, folders = self._epic
        if link:  # apps/<namespace>:<item>:<app name>, or just the app name in older shortcuts
            return unquote(link[1]).rsplit(":", 1)[-1].lower() in names
        return place.startswith(tuple(folders))


def _plain(path: str) -> str:
    return path.replace("/", "\\").lower()


def _epic_tools(folder: Path | None) -> tuple[set[str], list[str]]:
    """App names and install folders of everything Epic installed that is software."""
    names: set[str] = set()
    folders: list[str] = []
    try:
        records = sorted(folder.glob("*.item")) if folder else []
    except OSError:
        records = []
    for path in records:
        try:
            with path.open("rb") as handle:
                record = json.loads(handle.read(_LIMIT).decode("utf-8-sig"))
            kinds = {str(c).split("/")[0].lower() for c in record["AppCategories"]}
            name, place = str(record["AppName"]).lower(), _plain(str(record.get("InstallLocation") or ""))
        except (OSError, ValueError, KeyError, TypeError) as exc:
            logger.debug("Skipping unreadable Epic manifest %s: %s", path, exc)
            continue  # one damaged record says nothing about the others
        if kinds & _EPIC_TOOLS and "games" not in kinds:
            names.add(name)
            if place.strip("\\"):
                folders.append(place.rstrip("\\") + "\\")
    return names, folders


def _steam_tools(folder: Path | None) -> set[int]:
    """Ids of all software in Steam's app list. Its format is undocumented, so anything odd means: none."""
    tools: set[int] = set()
    if folder is None:
        return tools
    try:
        with (folder / "appcache" / "appinfo.vdf").open("rb") as handle:
            version = struct.unpack("<II", handle.read(8))[0] - 0x07564400
            if version not in (0x28, 0x29):
                return tools
            common, kind = b"common\x00", b"type\x00"
            if version == 0x29:  # key names moved to a table at the end
                table = struct.unpack("<q", handle.read(8))[0]
                start = handle.tell()
                handle.seek(table)
                names = handle.read(_LIMIT)[4:].split(b"\x00")
                common, kind = (struct.pack("<I", names.index(word)) for word in (b"common", b"type"))
                handle.seek(start)
            while app_id := struct.unpack("<I", handle.read(4))[0]:
                size = struct.unpack("<I", handle.read(4))[0]
                end = handle.tell() + size
                record = handle.read(min(size, _LIMIT))
                section = record.find(b"\x00" + common, 60)  # after a header of 60 bytes
                at = record.find(b"\x01" + kind, section) if section >= 0 else -1
                if at >= 0:
                    value = record[at + 1 + len(kind) :].split(b"\x00", 1)[0]
                    if value.decode("ascii", "replace").lower() in _STEAM_TOOLS:
                        tools.add(app_id)
                handle.seek(end)
    except (OSError, ValueError, struct.error):
        return set()
    return tools


def _steam_places(folder: Path | None, tools: set[int]) -> list[str]:
    """Folders of the software among everything Steam installed, in all of its libraries."""
    if folder is None or not tools:
        return []
    libraries = {str(folder)} | {_unquoted(p) for p in _values(folder / "steamapps" / "libraryfolders.vdf", "path")}
    places = []
    for library in sorted(libraries):
        for app_id in tools:
            for name in _values(Path(library, "steamapps", f"appmanifest_{app_id}.acf"), "installdir"):
                places.append(_plain(f"{library}/steamapps/common/{_unquoted(name)}/"))
    return places


def _values(path: Path, key: str) -> list[str]:
    """All values of one key in a Steam text file. Empty if there is no such file."""
    try:
        with path.open("rb") as handle:
            text = handle.read(_LIMIT).decode("utf-8", "replace")
    except OSError:
        return []
    return re.findall(rf'^\s*"{key}"\s+"((?:[^"\\]|\\.)*)"', text, re.M | re.I)


def _unquoted(value: str) -> str:
    return re.sub(r"\\(.)", r"\1", value)
