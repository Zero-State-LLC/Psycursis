"""Decide where desktop icons go, and in which order to move them. Pure and OS-independent.

Windows makes room for an icon that is put on a taken spot by pushing the next ones along, down the
column and into the next. A single careless move can shift a whole desktop, so every step made here
ends on an empty spot.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping, Sequence

Place = tuple[int, int]


def lined_up(
    old: Mapping[str, Place], now: Mapping[str, Place], first: Sequence[str], step: Place
) -> dict[str, Place]:
    """Where icons go after a sort: `first`, the new folders, and then the rest in their old order.

    They fill the columns that were in use before, from the start and without holes. `step` is the
    distance between icons.
    """
    columns: dict[int, list[int]] = {}
    for x, y in old.values():
        columns.setdefault(x, []).append(y)
    spots = []
    for x, used in sorted(columns.items()):
        rows = range(min(used), max(used) + 1, max(1, step[1]))
        spots += [(x, y) for y in (rows if set(used) <= set(rows) else sorted(set(used)))]
    leading = [path for path in first if path in now]
    rest = sorted(set(now) - set(leading), key=lambda path: (path not in old, old.get(path, now[path]), path))
    return dict(zip(leading + rest, spots, strict=False))


def _spots(known: set[Place], step: Place, area: Place) -> Iterator[Place]:
    """Spots on the icon grid: first in the columns that are in use, then to the right of them."""
    if not known or min(step) <= 0:
        return
    columns, rows = sorted({x for x, _y in known}), sorted({y for _x, y in known})
    columns += range(columns[-1] + step[0], area[0] - step[0] + 1, step[0])
    rows += range(rows[-1] + step[1], area[1] - step[1] + 1, step[1])
    yield from ((x, y) for x in columns for y in rows)


def steps_to(
    now: Mapping[str, Place], goal: Mapping[str, Place], step: Place, area: Place
) -> list[tuple[str, Place]]:
    """Moves that bring every icon to its goal, each onto a spot that is empty by then.

    `step` is the distance between icons and `area` the size of the desktop. An icon without a goal
    stays where it is, unless another one belongs there. Then it moves to the first spot nobody needs.
    """
    where = dict(now)
    target = {path: spot for path, spot in goal.items() if path in where}
    wanted = set(target.values())
    known = wanted | set(where.values())
    steps: list[tuple[str, Place]] = []

    def empty(taken: set[Place]) -> Place | None:
        return next((spot for spot in _spots(known, step, area) if spot not in taken), None)

    for path, spot in now.items():
        if path not in target and spot in wanted:
            others = {where[p] for p in where if p not in target}
            aside = empty(wanted | others)
            if aside is not None:
                target[path] = aside
                wanted.add(aside)

    pending = [path for path in target if where[path] != target[path]]
    while pending:
        standing = {where[path] for path in pending}
        ready = [path for path in pending if target[path] not in standing]
        if not ready:  # they wait for each other in a circle, so one steps out of it
            needed = {target[path] for path in pending}
            path = next(p for p in pending if where[p] in needed)
            spare = empty(wanted | set(where.values()))
            if spare is not None:
                steps.append((path, spare))
                where[path] = spare
                continue
            ready = [path]  # the desktop is completely full
        for path in ready:
            steps.append((path, target[path]))
            where[path] = target[path]
        pending = [path for path in pending if where[path] != target[path]]
    return steps
