"""Sorting a folder: planning, applying, stopping, refusing and undoing. Runs on every OS."""

from __future__ import annotations

import asyncio
import json
import struct
from pathlib import Path
from typing import Any

import pytest

from psycursis.backends.mock import MockMultiCursorBackend
from psycursis.coord_desktop import check_sortable
from psycursis.coordinator import MultiCursorCoordinator
from psycursis.desktop_sort import (
    DesktopSorter,
    StalePlanError,
    build_plan,
    check_folder_name,
    parse_lnk_target,
    scan_folder,
    suggest_folder,
)
from psycursis.storage import atomic_write_json, read_json_safe
from psycursis.store_apps import StoreRecords

FILES = ["a.pdf", "b.docx", "one.jpg", "two.png", "x.zip", "y.7z"]


@pytest.fixture
def desk(tmp_path: Path) -> Path:
    root = tmp_path / "desk"
    root.mkdir()
    for name in FILES:
        (root / name).write_text(f"content of {name}", encoding="utf-8")
    return root


def snapshot(root: Path) -> dict[str, Any]:
    return {
        p.relative_to(root).as_posix(): None if p.is_dir() else (p.read_bytes(), p.stat().st_mtime_ns)
        for p in root.rglob("*")
    }


def folders_of(plan: dict[str, Any]) -> dict[str, list[str]]:
    return {f["name"]: sorted(f["items"]) for f in plan["folders"]}


def make_plan(root: Path, **options: Any) -> dict[str, Any]:
    return build_plan(root, scan_folder(root), **options)


def lnk(target: str) -> bytes:
    path = target.encode("cp1252") + b"\x00"
    info = struct.pack("<7I", 0x1C + len(path), 0x1C, 0x1, 0, 0x1C, 0, 0) + path
    return b"\x4c\x00\x00\x00" + b"\x00" * 16 + struct.pack("<I", 0x2) + b"\x00" * 52 + info


# -- planning ---------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("item", "folder"),
    [
        ({"name": "Report.PDF"}, "Documents"),
        ({"name": "Hades.url", "target": "steam://rungameid/1145360"}, "Games"),
        ({"name": "News.url", "target": "https://example.com"}, "Web Links"),
        ({"name": "Editor.lnk", "target": r"C:\Program Files\Editor\editor.exe"}, "Apps"),
        ({"name": "Portal.lnk", "target": r"D:\SteamLibrary\steamapps\common\Portal\portal.exe"}, "Games"),
        ({"name": "Unreal.lnk", "target": r"C:\Program Files\Epic Games\UE_5.7\Engine\UnrealEditor.exe"}, "Apps"),
        ({"name": "CV.lnk", "target": r"C:\Users\me\cv.docx"}, "Documents"),
        ({"name": "Store app.lnk", "target": ""}, "Apps"),
        ({"name": "LICENSE"}, "Other"),
    ],
)
def test_suggested_folder(item: dict[str, Any], folder: str) -> None:
    assert suggest_folder(item)[0] == folder


def steam_list(version: int, apps: dict[int, str]) -> bytes:
    """Steam's app list, as far as the sorter reads it."""
    names = [b"appinfo", b"name", b"common", b"type"]
    body = b""
    for app_id, kind in apps.items():
        key = {n: struct.pack("<I", i) if version == 0x29 else n + b"\x00" for i, n in enumerate(names)}
        data = b"\x00" + key[b"appinfo"] + b"\x00" + key[b"common"] + b"\x01" + key[b"name"] + b"tool\x00"
        data = b"\xff" * 60 + data + b"\x01" + key[b"type"] + kind.encode() + b"\x00\x08\x08"
        body += struct.pack("<II", app_id, len(data)) + data
    body += struct.pack("<I", 0)
    head = struct.pack("<II", 0x07564400 + version, 1)
    if version != 0x29:
        return head + body
    return head + struct.pack("<q", 16 + len(body)) + body + struct.pack("<I", len(names)) + b"\x00".join(names) + b"\x00"


@pytest.fixture
def stores(tmp_path: Path) -> StoreRecords:
    epic, steam = tmp_path / "epic", tmp_path / "steam"
    epic.mkdir()
    (steam / "appcache").mkdir(parents=True)
    for name, kinds in {"Twin": ["software", "applications"], "Engine": ["engines/ue5", "engines"],
                        "Fort": ["public", "games", "applications"], "Both": ["games", "software"]}.items():
        record = {"AppName": name, "AppCategories": kinds, "InstallLocation": rf"D:\Epic Games\{name}"}
        (epic / f"{name}.item").write_text(json.dumps(record), encoding="utf-8-sig")
    (epic / "damaged.item").write_text("{", encoding="utf-8")
    (epic / "odd.item").write_text('{"AppName": "Odd", "AppCategories": null}', encoding="utf-8")
    apps = {10: "Game", 20: "Application", 30: "tool", 40: "DLC"}
    (steam / "appcache" / "appinfo.vdf").write_bytes(steam_list(0x29, apps))
    library = tmp_path / "Second library"
    for place, app_id, name in ((steam, 10, "Hades"), (steam, 30, "SDK"), (library, 20, "Blender")):
        (place / "steamapps").mkdir(parents=True, exist_ok=True)
        manifest = f'"AppState"\n{{\n\t"appid"\t\t"{app_id}"\n\t"installdir"\t\t"{name}"\n}}\n'
        (place / "steamapps" / f"appmanifest_{app_id}.acf").write_text(manifest, encoding="utf-8")
    quoted = str(library).replace("\\", "\\\\")
    (steam / "steamapps" / "libraryfolders.vdf").write_text(f'"libraryfolders"\n{{\n\t"path"\t\t"{quoted}"\n}}\n', encoding="utf-8")
    return StoreRecords(epic, steam)


@pytest.mark.parametrize(
    ("name", "target", "folder"),
    [
        ("Twinmotion.url", "com.epicgames.launcher://apps/ns%3Aitem%3ATwin?action=launch&silent=true", "Apps"),
        ("Old link.url", "com.epicgames.launcher://apps/twin?action=launch", "Apps"),
        ("Engine.url", "com.epicgames.launcher://apps/ue%3Ax%3AEngine?action=launch", "Apps"),
        ("Fortnite.url", "com.epicgames.launcher://apps/fn%3Ax%3AFort?action=launch", "Games"),
        ("Both.url", "com.epicgames.launcher://apps/ns%3Ax%3ABoth?action=launch", "Games"),
        ("Gone.url", "com.epicgames.launcher://apps/ns%3Ax%3AUninstalled?action=launch", "Games"),
        ("Twin.lnk", r"D:\Epic Games\Twin\bin\twin.exe", "Apps"),
        ("Twins.lnk", r"D:\Epic Games\Twins the Game\twins.exe", "Games"),
        ("Hades.url", "steam://rungameid/10", "Games"),
        ("Blender.url", "steam://rungameid/20", "Apps"),
        ("SDK.url", "steam://run/30", "Apps"),
        ("Not listed.url", "steam://rungameid/99999999999999999999", "Games"),
        ("Site.url", "https://example.com/steam://rungameid/20", "Web Links"),
    ],
)
def test_software_from_a_game_store_is_not_filed_as_a_game(
    tmp_path: Path, stores: StoreRecords, name: str, target: str, folder: str
) -> None:
    root = tmp_path / "desk"
    root.mkdir()
    content = lnk(target) if name.endswith(".lnk") else f"[InternetShortcut]\r\nURL={target}\r\n".encode()
    (root / name).write_bytes(content)
    (item,) = scan_folder(root, stores)
    assert suggest_folder(item)[0] == folder


def test_a_shortcut_made_by_hand_to_steam_software_is_not_a_game(tmp_path: Path, stores: StoreRecords) -> None:
    first, second = (f"{tmp_path / place}/steamapps/common" for place in ("steam", "Second library"))
    for target, folder in {
        f"{second}/Blender/blender.exe": "Apps", f"{first}/SDK/bin/tool.exe": "Apps", f"{first}/Hades/hades.exe": "Games",
        f"{first}/Blender/blender.exe": "Games", f"{second}/Blender 2/x.exe": "Games",
        r"\\elsewhere\steamapps\common\Blender\blender.exe": "Games",
    }.items():
        item = {"name": "x.lnk", "target": target, "store_tool": stores.is_tool(target)}
        assert suggest_folder(item)[0] == folder, target


def test_store_records_that_are_missing_or_damaged_change_nothing(tmp_path: Path) -> None:
    epic, steam = "com.epicgames.launcher://apps/Twin", "steam://rungameid/20"
    assert not any(StoreRecords(None, None).is_tool(t) for t in (epic, steam))
    assert not any(StoreRecords(tmp_path / "a", tmp_path / "b").is_tool(t) for t in (epic, steam))
    file = tmp_path / "appcache" / "appinfo.vdf"
    file.parent.mkdir()
    file.write_bytes(steam_list(0x28, {20: "Tool"}))  # the older format works too
    assert StoreRecords(None, tmp_path).is_tool(steam)
    whole = steam_list(0x29, {20: "Tool"})
    for damaged in (b"", b"abc", whole[:30], b"\x00" * 64, struct.pack("<I", 0x07564430) + whole[4:]):
        file.write_bytes(damaged)
        assert not StoreRecords(None, tmp_path).is_tool(steam)


def test_shortcut_targets_are_read_and_damaged_ones_are_harmless() -> None:
    good = lnk(r"C:\Games\play.exe")
    assert parse_lnk_target(good) == r"C:\Games\play.exe"
    for cut in range(len(good) - 1):
        assert isinstance(parse_lnk_target(good[:cut]), str)
    assert parse_lnk_target(b"not a shortcut at all") == ""


def test_plan_groups_files_and_moves_nothing(desk: Path) -> None:
    before = snapshot(desk)
    plan = make_plan(desk)
    assert folders_of(plan) == {
        "Archives": ["x.zip", "y.7z"], "Documents": ["a.pdf", "b.docx"], "Pictures": ["one.jpg", "two.png"],
    }
    assert snapshot(desk) == before


def test_existing_folder_is_reused_under_the_name_it_has(desk: Path) -> None:
    (desk / "Photos").mkdir()
    plan = make_plan(desk)
    assert folders_of(plan)["Photos"] == ["one.jpg", "two.png"]
    assert "Pictures" not in folders_of(plan)


def test_a_lone_file_does_not_get_a_folder_of_its_own(desk: Path) -> None:
    (desk / "song.mp3").write_text("x", encoding="utf-8")
    (desk / "sums.xlsx").write_text("x", encoding="utf-8")
    plan = make_plan(desk)
    assert "sums.xlsx" in folders_of(plan)["Documents"]
    assert {"name": "song.mp3", "reason": "nothing else like it here"} in plan["kept"]


def test_unfinished_downloads_stay(desk: Path) -> None:
    (desk / "big.iso.crdownload").write_text("x", encoding="utf-8")
    assert "big.iso.crdownload" in {k["name"] for k in make_plan(desk)["kept"]}


def test_your_choices_win(desk: Path) -> None:
    plan = make_plan(desk, assign={"a.pdf": "Taxes", "one.jpg": None}, keep=["x.zip"])
    assert folders_of(plan)["Taxes"] == ["a.pdf"]
    assert {"one.jpg", "x.zip"} <= {k["name"] for k in plan["kept"]}
    with pytest.raises(ValueError, match="Not in this folder"):
        make_plan(desk, assign={"missing.txt": "Taxes"})


TOO_LONG = pytest.param("x" * 101, id="x" * 101)  # named here, because pytest 9.2 would call it "name9"


@pytest.mark.parametrize("name", ["", "..", "../up", "a/b", "a\\b", "C:", "CON", "nul.txt", "end.", TOO_LONG])
def test_folder_names_cannot_leave_the_folder(name: str) -> None:
    with pytest.raises(ValueError):
        check_folder_name(name)


# -- applying and undoing ---------------------------------------------------------------------


@pytest.mark.parametrize("lanes", [1, 4])
def test_apply_then_undo_restores_everything(desk: Path, tmp_path: Path, lanes: int) -> None:
    (desk / "Pictures").mkdir()
    (desk / "Pictures" / "one.jpg").write_text("an older picture", encoding="utf-8")
    before = snapshot(desk)
    sorter = DesktopSorter(tmp_path / "store")
    result = asyncio.run(sorter.apply(make_plan(desk), lanes=lanes))
    assert result["ok"] and result["moved"] == result["verified"] == len(FILES)
    assert result["renamed"] == [{"name": "one.jpg", "to": "Pictures/one (2).jpg"}]
    assert (desk / "Pictures" / "one.jpg").read_text(encoding="utf-8") == "an older picture"
    assert (desk / "Pictures" / "one (2).jpg").read_text(encoding="utf-8") == "content of one.jpg"
    undone = sorter.undo()
    assert undone["ok"] and undone["restored"] == len(FILES)
    assert snapshot(desk) == before
    with pytest.raises(KeyError):
        sorter.undo()


def test_a_changed_folder_refuses_the_old_plan(desk: Path, tmp_path: Path) -> None:
    plan = make_plan(desk)
    (desk / "a.pdf").write_text("edited since, and longer than before", encoding="utf-8")
    before = snapshot(desk)
    with pytest.raises(StalePlanError, match="a.pdf"):
        asyncio.run(DesktopSorter(tmp_path / "store").apply(plan))
    assert snapshot(desk) == before


def test_stopping_midway_leaves_a_sort_that_can_be_undone(desk: Path, tmp_path: Path) -> None:
    before = snapshot(desk)
    sorter = DesktopSorter(tmp_path / "store")
    moved: list[str] = []

    async def note(_lane: int, move: dict[str, Any]) -> None:
        moved.append(move["from"])

    result = asyncio.run(
        sorter.apply(make_plan(desk), before_move=note, stop_reason=lambda: "Esc was pressed twice" if len(moved) == 3 else None)
    )
    # The third item was already being announced, and still did not move.
    assert (result["status"], result["moved"], result["stopped_because"]) == ("stopped", 2, "Esc was pressed twice")
    assert "Pictures" not in {p.name for p in desk.iterdir()}  # a folder nothing reached is not left behind
    assert sorter.undo()["restored"] == 2
    assert snapshot(desk) == before


def test_an_error_in_one_lane_stops_the_others_and_is_reported(desk: Path, tmp_path: Path) -> None:
    async def fail(_lane: int, _move: dict[str, Any]) -> None:
        raise RuntimeError("no screen")

    before = snapshot(desk)
    result = asyncio.run(DesktopSorter(tmp_path / "store").apply(make_plan(desk), lanes=3, before_move=fail))
    assert not result["ok"] and "no screen" in result["stopped_because"]
    assert snapshot(desk) == before


def test_a_folder_that_windows_protects_is_left_as_it_was(
    desk: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    before, sorter, plan = snapshot(desk), DesktopSorter(tmp_path / "store"), make_plan(desk)
    refused, make = desk / plan["folders"][-1]["name"], Path.mkdir

    def mkdir(path: Path, *args: Any, **options: Any) -> None:
        if path == refused:
            raise PermissionError("not allowed")
        make(path, *args, **options)

    monkeypatch.setattr(Path, "mkdir", mkdir)
    with pytest.raises(PermissionError):
        asyncio.run(sorter.apply(plan))
    assert snapshot(desk) == before and sorter.last_sort_id() is None


def test_a_crash_between_a_move_and_its_note_is_still_undone(desk: Path, tmp_path: Path) -> None:
    before = snapshot(desk)
    sorter = DesktopSorter(tmp_path / "store")
    sort_id = asyncio.run(sorter.apply(make_plan(desk)))["sort_id"]
    path = sorter.store / "journal" / f"{sort_id}.json"
    journal = read_json_safe(path)
    journal["status"] = "moving"
    journal["moves"][-1]["state"] = "planned"
    atomic_write_json(path, journal)
    assert sorter.undo()["restored"] == len(FILES)
    assert snapshot(desk) == before


def test_undo_never_overwrites_a_newer_file(desk: Path, tmp_path: Path) -> None:
    sorter = DesktopSorter(tmp_path / "store")
    asyncio.run(sorter.apply(make_plan(desk)))
    (desk / "a.pdf").write_text("a new file with the old name", encoding="utf-8")
    undone = sorter.undo()
    assert not undone["ok"] and [left["name"] for left in undone["left_in_place"]] == ["a.pdf"]
    assert (desk / "a.pdf").read_text(encoding="utf-8") == "a new file with the old name"
    assert (desk / "Documents" / "a.pdf").read_text(encoding="utf-8") == "content of a.pdf"
    (desk / "a.pdf").rename(desk / "newer.pdf")
    assert sorter.undo()["restored"] == 1  # the rest can be put back once the name is free


def test_ids_cannot_point_at_other_files(tmp_path: Path) -> None:
    sorter = DesktopSorter(tmp_path)
    for bad in ("../../secret", "", "ABCDEF123456", "a" * 13):
        with pytest.raises(ValueError):
            sorter.load_plan(bad)


# -- through the coordinator and the tool surface ---------------------------------------------


def run_action(arguments: dict[str, Any]) -> dict[str, Any]:
    async def go() -> dict[str, Any]:
        coordinator = MultiCursorCoordinator(MockMultiCursorBackend(latency_ms=0.0))
        await coordinator.init_pool(count=3)
        out = await coordinator.batch([{"cursor_id": "c1", "action": "desktop_sort", "arguments": arguments}])
        return dict(out["results"][0])

    return asyncio.run(go())


def test_desktop_sort_as_a_batch_action(desk: Path) -> None:
    before = snapshot(desk)
    plan = run_action({"mode": "plan", "folder": str(desk), "show": False})
    assert plan["move_count"] == len(FILES) and snapshot(desk) == before
    done = run_action({"mode": "apply", "plan_id": plan["plan_id"], "show": False})
    assert done["ok"] and done["cursors"] == 3
    assert run_action({"mode": "undo", "sort_id": done["sort_id"]})["ok"]
    assert snapshot(desk) == before


@pytest.mark.parametrize(
    ("arguments", "message"),
    [
        ({"mode": "apply"}, "plan_id"),
        ({"mode": "delete"}, "Unknown desktop_sort mode"),
        ({"mode": "plan", "path": "x"}, "no argument 'path'"),
        ({"mode": "plan", "keep": "a.pdf"}, "must be a list"),
    ],
)
def test_bad_arguments_are_explained(arguments: dict[str, Any], message: str) -> None:
    with pytest.raises(ValueError, match=message):
        run_action(arguments)


def test_folders_that_would_break_are_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = tmp_path / "project"
    (project / ".git").mkdir(parents=True)
    with pytest.raises(PermissionError, match="code project"):
        check_sortable(project)
    with pytest.raises(PermissionError):
        check_sortable(Path(tmp_path.anchor))
    installed = tmp_path / "Programs" / "Editor"
    installed.mkdir(parents=True)
    monkeypatch.setenv("ProgramFiles", str(tmp_path / "Programs"))
    with pytest.raises(PermissionError, match="installed app"):
        check_sortable(installed)
    with pytest.raises(NotADirectoryError):
        check_sortable(tmp_path / "nowhere")
