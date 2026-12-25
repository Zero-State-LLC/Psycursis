"""Putting desktop icons on their spots, against a model of how Windows pushes icons along. Runs on every OS."""

from __future__ import annotations

import asyncio
import os
import random
from concurrent.futures import Future
from pathlib import Path
from typing import Any

import pytest

from psycursis import coord_desktop
from psycursis.backends.mock import MockMultiCursorBackend
from psycursis.coordinator import MultiCursorCoordinator
from psycursis.icon_places import Place, lined_up, steps_to

STEP, ROWS, COLUMNS = (76, 98), 14, 12
AREA = (COLUMNS * STEP[0] + 20, ROWS * STEP[1] + 10)
GRID = [(14 + 76 * c, 2 + 98 * r) for c in range(COLUMNS) for r in range(ROWS)]


class Desktop:
    """An icon on a taken spot pushes the next ones along, down the column and into the next one.

    Windows sometimes pushes the icon that was moved instead of the one that stood there. Either way
    icons shift only when a spot was taken, and that is what these tests count.
    """

    def __init__(self, icons: dict[str, Place]) -> None:
        self.icons, self.pushed = dict(icons), 0

    def place(self, name: str, spot: Place) -> None:
        self.icons.pop(name)
        at = {place: other for other, place in self.icons.items()}
        self.icons[name] = spot
        index = GRID.index(spot)
        while (moved := at.get(GRID[index])) is not None:
            self.pushed += 1
            index += 1
            self.icons[moved] = GRID[index]

    def bring_to(self, goal: dict[str, Place]) -> None:
        for name, spot in steps_to(self.icons, goal, STEP, AREA):
            self.place(name, spot)


def full_desktop(count: int = 43) -> dict[str, Place]:
    return {f"icon {n:02d}": GRID[n] for n in range(count)}


def test_careless_placing_shifts_the_whole_desktop() -> None:
    """What happened before: one new icon in an old spot, and 40 others ended up one place further."""
    old = full_desktop()
    desktop = Desktop({**{n: p for n, p in old.items() if n != "icon 02"}, "new": GRID[2], "icon 02": GRID[43]})
    desktop.place("icon 02", old["icon 02"])
    assert sum(desktop.icons[name] != spot for name, spot in old.items()) == 40


def test_undo_restores_every_spot_although_a_new_icon_took_one() -> None:
    old = full_desktop()
    kept = {name: spot for n, (name, spot) in enumerate(old.items()) if n % 3 == 0}
    back = [name for name in old if name not in kept]
    free = [spot for spot in GRID if spot not in kept.values() and spot != GRID[2]]
    desktop = Desktop({**kept, "new": GRID[2], **dict(zip(back, free, strict=False))})
    desktop.bring_to(old)
    assert {name: desktop.icons[name] for name in old} == old
    assert desktop.icons["new"] == GRID[43]  # the first spot that nobody needs
    assert desktop.pushed == 0


@pytest.mark.parametrize("seed", range(40))
def test_any_layout_can_be_restored_without_pushing(seed: int) -> None:
    rng = random.Random(seed)
    count = rng.randint(1, len(GRID) - 1)
    names = [f"icon {n}" for n in range(count)]
    now = dict(zip(names, rng.sample(GRID, count), strict=True))
    known = rng.sample(names, rng.randint(1, count))
    goal = dict(zip(known, rng.sample(GRID, len(known)), strict=True))
    desktop = Desktop(now)
    desktop.bring_to({**goal, "deleted since": GRID[0]})
    assert {name: desktop.icons[name] for name in goal} == goal
    assert desktop.pushed == 0 and len(set(desktop.icons.values())) == count
    untouched = [n for n in names if n not in goal and now[n] not in goal.values()]
    assert all(desktop.icons[n] == now[n] for n in untouched)


def test_a_completely_full_desktop_still_comes_to_an_end() -> None:
    now = {f"icon {n}": spot for n, spot in enumerate(GRID)}
    goal = {"icon 0": GRID[1], "icon 1": GRID[0]}
    assert len(steps_to(now, goal, STEP, AREA)) <= 4
    assert steps_to(now, now, STEP, AREA) == [] and steps_to({}, goal, STEP, AREA) == []


def test_icons_that_stay_close_up_behind_the_new_folders() -> None:
    old = full_desktop()
    kept = {name: spot for n, (name, spot) in enumerate(old.items()) if n % 3 == 0}
    now = {**kept, "Games": GRID[40], "Apps": GRID[38], "arrived meanwhile": GRID[1]}
    goal = lined_up(old, now, ["Apps", "Games", "removed again"], STEP)
    assert [goal["Apps"], goal["Games"]] == GRID[:2]
    in_order = sorted(goal, key=lambda name: GRID.index(goal[name]))
    assert in_order == ["Apps", "Games", *kept, "arrived meanwhile"]
    assert sorted(goal.values()) == GRID[: len(now)]  # no holes
    desktop = Desktop(now)
    desktop.bring_to(goal)
    assert desktop.icons == goal and desktop.pushed == 0


def test_lining_up_keeps_to_the_part_of_the_screen_that_was_in_use() -> None:
    right = {f"icon {n}": (14 + 76 * 9, 2 + 98 * row) for n, row in enumerate([2, 3, 5, 6])}
    goal = lined_up(right, {"Apps": GRID[0], "icon 3": right["icon 3"]}, ["Apps"], STEP)
    assert goal == {"Apps": (698, 198), "icon 3": (698, 296)}
    holes = lined_up(right, {f"icon {n}": right[f"icon {n}"] for n in range(4)}, [], STEP)
    assert [y for _x, y in sorted(holes.values())] == [198, 296, 394, 492]
    off_grid = {"a": (14, 2), "b": (14, 77), "c": (14, 300)}
    assert lined_up(off_grid, off_grid, [], STEP) == off_grid


RECYCLE_BIN, SHARED = "::{645FF040-5081-101B-9F08-00AA002F954E}", os.path.join(os.sep, "Public", "Steam.lnk")


class Explorer(Desktop):
    """Shows a real folder the way Windows shows the desktop, with two icons that are not in that folder."""

    def __init__(self, root: Path) -> None:
        super().__init__({RECYCLE_BIN: GRID[0], SHARED: GRID[5]})
        self.root, self.on_grid, self.placeable = root, True, True

    async def read(self, _root: Path) -> dict[str, Any]:
        there = {str(path) for path in self.root.iterdir()} | {RECYCLE_BIN, SHARED}
        for gone in set(self.icons) - there:
            del self.icons[gone]
        for new in sorted(there - set(self.icons)):
            self.icons[new] = next(spot for spot in GRID if spot not in self.icons.values())
        icons = [{"path": path, "label": os.path.basename(path), "x": x, "y": y, "virtual": path == RECYCLE_BIN} for path, (x, y) in self.icons.items()]
        by_name = {os.path.basename(i["path"]): i for i in icons if os.path.dirname(str(i["path"])) == str(self.root)}
        return {"icons": icons, "by_name": by_name, "spacing": list(STEP), "hwnd": 0,
                "placeable": self.placeable, "on_grid": self.on_grid and self.placeable}

    def submit(self, fn: Any, goal: dict[str, Place], **_lane: Any) -> Future[int]:
        assert fn is coord_desktop.place_icons
        self.bring_to(goal)
        done: Future[int] = Future()
        done.set_result(sum(self.icons.get(path) == spot for path, spot in goal.items()))
        return done


@pytest.fixture
def explorer(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Explorer:
    root = tmp_path / "desk"
    root.mkdir()
    for name in ("a.pdf", "b.docx", "c.one", "one.jpg", "two.png", "x.zip", "y.7z", "lonely.xyz"):
        (root / name).write_text(name, encoding="utf-8")
    (root / "My project").mkdir()
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    shown = Explorer(root)

    async def nothing(_root: Path) -> None:
        return None

    monkeypatch.setattr(MultiCursorCoordinator, "_read_view", staticmethod(shown.read))
    monkeypatch.setattr(MultiCursorCoordinator, "_refresh", staticmethod(nothing))
    monkeypatch.setattr(coord_desktop, "submit_com", shown.submit)
    return shown


async def sort_it(shown: Explorer, **options: Any) -> tuple[MultiCursorCoordinator, dict[str, Any]]:
    coordinator = MultiCursorCoordinator(MockMultiCursorBackend(latency_ms=0.0))
    plan = await coordinator.desktop_sort("plan", folder=str(shown.root), show=False)
    assert plan["closes_gaps"] == (shown.on_grid and shown.placeable)
    return coordinator, await coordinator.desktop_sort("apply", plan_id=plan["plan_id"], show=False, pace_ms=0, **options)


def test_a_sort_leaves_no_holes_and_undo_is_exact_even_with_a_new_icon(explorer: Explorer) -> None:
    async def run() -> None:
        await explorer.read(explorer.root)
        before = dict(explorer.icons)
        coordinator, result = await sort_it(explorer)
        assert result["ok"] and result["icons_lined_up"] == len(explorer.icons)
        in_order = sorted(explorer.icons, key=lambda path: GRID.index(explorer.icons[path]))
        folders = [str(explorer.root / name) for name in result["created_folders"]]
        assert len(folders) == 3 and in_order[:4] == [*folders, RECYCLE_BIN]
        assert sorted(explorer.icons.values()) == GRID[: len(explorer.icons)]

        newcomer = explorer.root / "Just installed.lnk"
        newcomer.write_text("", encoding="utf-8")
        await explorer.read(explorer.root)
        assert explorer.icons[str(newcomer)] in before.values()  # it took somebody's old spot
        undone = await coordinator.desktop_sort("undo")
        assert undone["ok"] and undone["icons_repositioned"] == len(before)
        assert {path: explorer.icons[path] for path in before} == before
        assert explorer.icons[str(newcomer)] not in before.values() and explorer.pushed == 0

    asyncio.run(run())


@pytest.mark.parametrize("case", ["tidy off", "no grid", "windows arranges"])
def test_icons_that_stay_are_left_alone_when_asked_or_when_there_is_no_grid(explorer: Explorer, case: str) -> None:
    async def run() -> None:
        explorer.on_grid, explorer.placeable = case != "no grid", case != "windows arranges"
        await explorer.read(explorer.root)
        before = dict(explorer.icons)
        _coordinator, result = await sort_it(explorer, tidy=case != "tidy off")
        assert result["ok"] and "icons_lined_up" not in result
        await explorer.read(explorer.root)
        assert all(explorer.icons[path] == spot for path, spot in before.items() if path in explorer.icons)

    asyncio.run(run())
