"""Lanes: several windows worked at the same time, one cursor each, that can hand values to each other.

A lane is a window and a list of steps. Steps in one lane run in order, lanes run side by side, and a
step that writes `{{total}}` waits until another lane has read `total`. This module knows nothing
about Windows; it checks the plan and drives whatever `LaneDriver` it is given.
"""

from __future__ import annotations

import asyncio
import logging
import re
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Protocol

logger = logging.getLogger(__name__)

_PLACEHOLDER = re.compile(r"\{\{\s*(\w+)\s*\}\}")
_FIELDS: dict[str, set[str]] = {  # the other fields each kind of step may have
    "press": set(), "write": {"into"}, "read": {"as"}, "wait_for": {"timeout_s"}, "wait_gone": {"timeout_s"},
}
_WRITABLE = {"edit", "document", "combobox", "spinner"}
_NOT_PRESSABLE = {"text", "image", "titlebar", "window", "pane", "group", "separator", "scrollbar", "thumb"}
MAX_LANES = 16
MAX_STEPS = 50


class LaneDriver(Protocol):
    """What a lane needs from the system it works on."""

    async def press(self, lane: int, name: str) -> None: ...
    async def write(self, lane: int, field: str, text: str) -> None: ...
    async def read(self, lane: int, name: str) -> str: ...
    async def shows(self, lane: int, text: str) -> bool | None: ...  # None: it cannot tell right now
    async def waiting(self, lane: int, what: str) -> None: ...
    async def hand_over(self, from_lane: int, to_lane: int, value_name: str) -> None: ...


@dataclass(frozen=True)
class Step:
    kind: str
    text: str
    into: str = ""
    save_as: str = ""
    timeout_s: float = 30.0

    @property
    def needs(self) -> set[str]:
        """The values this step has to wait for."""
        return set(_PLACEHOLDER.findall(self.text)) if self.kind not in {"press", "read"} else set()


@dataclass(frozen=True)
class Lane:
    window: int | str
    steps: tuple[Step, ...]


def fill(text: str, values: dict[str, str]) -> str:
    """Put values into a text in one pass, so that a value that looks like a placeholder stays as it is."""
    return _PLACEHOLDER.sub(lambda match: values[match[1]], text) if values else text


def parse_step(raw: object) -> Step:
    if not isinstance(raw, dict):
        raise ValueError(f"A step must be an object such as {{'press': 'Save'}}, not {raw!r}")
    kinds = [k for k in raw if k in _FIELDS]
    if len(kinds) != 1:
        raise ValueError(f"Each step needs exactly one of {', '.join(_FIELDS)}; got {sorted(map(str, raw))}")
    kind = kinds[0]
    extra = set(raw) - {kind} - _FIELDS[kind]
    if extra:
        raise ValueError(f"A {kind!r} step does not take {', '.join(sorted(extra))}")
    text = raw[kind]
    if not isinstance(text, str) or (not text and kind != "write"):
        raise ValueError(f"{kind!r} needs a text")
    if kind in {"press", "read"} and _PLACEHOLDER.search(text):
        # What one app shows must never decide which button is pressed in another.
        raise ValueError(f"A {kind!r} step names its control directly; values only go into 'write' and the waits")
    if kind == "write" and not (isinstance(raw.get("into"), str) and raw["into"]):
        raise ValueError("A 'write' step needs 'into', the name of the field")
    save_as = raw.get("as", "")
    if save_as and not (isinstance(save_as, str) and re.fullmatch(r"\w+", save_as)):
        raise ValueError(f"'as' must be a simple name, not {save_as!r}")
    timeout = raw.get("timeout_s", 30.0)
    if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or not 0 < timeout <= 600:
        raise ValueError("'timeout_s' must be between 0 and 600")
    return Step(kind, text, str(raw.get("into", "")), save_as, float(timeout))


def parse_lanes(raw: object) -> list[Lane]:
    """Read lanes from a tool call. A lane with `windows` stands for the same steps in each of them."""
    if not isinstance(raw, list) or not raw:
        raise ValueError("'lanes' must be a list such as [{'window': 'Notepad', 'steps': [{'press': 'Save'}]}]")
    lanes: list[Lane] = []
    for entry in raw:
        if not isinstance(entry, dict) or set(entry) - {"window", "windows", "steps"}:
            raise ValueError("A lane has 'steps' and either 'window' or 'windows'")
        windows = entry.get("windows", [entry.get("window")])
        if ("window" in entry) == ("windows" in entry) or not isinstance(windows, list) or not windows:
            raise ValueError("A lane needs either 'window' (one) or 'windows' (the same steps in each)")
        steps = entry.get("steps")
        if not isinstance(steps, list) or not 0 < len(steps) <= MAX_STEPS:
            raise ValueError(f"A lane needs between 1 and {MAX_STEPS} steps")
        parsed = tuple(parse_step(s) for s in steps)
        for window in windows:
            if isinstance(window, bool) or not isinstance(window, (int, str)) or not window:
                raise ValueError("A window is named by its window_id, or by part of its title or app name")
            lanes.append(Lane(window, parsed))
    if len(lanes) > MAX_LANES:
        raise ValueError(f"{len(lanes)} lanes are too many at once; the limit is {MAX_LANES}")
    check_flow(lanes)
    return lanes


def check_flow(lanes: list[Lane]) -> None:
    """Play the plan through on paper, so that a missing or circular value is found before anything is pressed."""
    makers: dict[str, int] = {}
    for number, lane in enumerate(lanes):
        for step in lane.steps:
            if step.save_as and makers.setdefault(step.save_as, number) != number:
                raise ValueError(f"More than one lane reads a value called {step.save_as!r}; give each its own name")
    known: set[str] = set()
    at = [0] * len(lanes)
    moved = True
    while moved:
        moved = False
        for number, lane in enumerate(lanes):
            while at[number] < len(lane.steps) and lane.steps[at[number]].needs <= known:
                known |= {lane.steps[at[number]].save_as} - {""}
                at[number] += 1
                moved = True
    for number, lane in enumerate(lanes):
        if at[number] < len(lane.steps):
            waits = ", ".join(sorted(lane.steps[at[number]].needs - known))
            missing = sorted((lane.steps[at[number]].needs - known) - set(makers))
            why = "no lane reads it" if missing else "the lanes wait for each other"
            raise ValueError(f"The steps for {lane.window!r} would wait for {waits} forever: {why}")


def _plain(name: str) -> str:
    """A name without case, extra spaces and `&`, which some apps report for the underlined letter."""
    return " ".join(name.lower().replace("&", "").split()) or name.strip().lower()


def find_control(elements: list[dict[str, object]], name: str, kind: str) -> dict[str, object]:
    """Pick the control a step means: an exact name first, then a single partial match."""
    wanted = _plain(name)

    def usable(element: dict[str, object]) -> bool:
        if kind == "write":
            return element["role"] in _WRITABLE
        return kind != "press" or element["role"] not in _NOT_PRESSABLE

    def names(element: dict[str, object]) -> tuple[str, str]:
        return _plain(str(element["name"])), str(element.get("automation_id", "")).lower()

    pool = [e for e in elements if usable(e)]
    exact = [e for e in pool if wanted in names(e)]
    if kind == "read" and len(exact) > 1:  # a field and its own caption share a name: the field holds the value
        exact = [e for e in exact if e["role"] in _WRITABLE] or exact
    found = exact or [e for e in pool if wanted in names(e)[0]]
    if len(found) == 1:
        return found[0]
    if not found:
        near = ", ".join(repr(str(e["name"])[:40]) for e in pool if e["name"])[:300]
        raise LookupError(f"Nothing called {name!r} can be used for {kind!r}. There is: {near or 'nothing with a name'}")
    raise LookupError(f"{len(found)} controls match {name!r}, so it is unclear which one is meant")


async def run_lanes(
    lanes: list[Lane],
    driver: LaneDriver,
    *,
    stop_reason: Callable[[], str | None] = lambda: None,
    before_step: Callable[[], Awaitable[None]] | None = None,
    show_value: Callable[[str], str] = lambda text: text,
    poll_s: float = 0.35,
) -> dict[str, object]:
    """Run all lanes at the same time. One that fails stops only itself and those waiting for its values."""
    values: dict[str, tuple[int, str]] = {}
    failures: dict[int, str] = {}
    changed = asyncio.Condition()
    makers = {step.save_as: n for n, lane in enumerate(lanes) for step in lane.steps if step.save_as}
    started = time.perf_counter()

    async def value_of(name: str, lane: int) -> str:
        if name not in values:
            await driver.waiting(lane, name)
        async with changed:
            while name not in values:
                maker = makers[name]
                if maker in failures:
                    raise RuntimeError(f"{name!r} never came: the lane for {lanes[maker].window!r} stopped")
                if stop_reason() is not None:
                    raise InterruptedError(stop_reason())
                try:
                    await asyncio.wait_for(changed.wait(), poll_s)
                except asyncio.TimeoutError as exc:
                    logger.debug("Lane wait for %r timed out, rechecking: %s", name, exc)
                    continue
        origin, value = values[name]
        if origin != lane:
            await driver.hand_over(origin, lane, name)
        return value

    async def wait_until(step: Step, lane: int, text: str) -> None:
        deadline = time.monotonic() + step.timeout_s
        await driver.waiting(lane, text)
        while await driver.shows(lane, text) is not (step.kind == "wait_for"):
            if stop_reason() is not None:
                raise InterruptedError(stop_reason())
            if time.monotonic() >= deadline:
                verb = "appear" if step.kind == "wait_for" else "go away"
                raise TimeoutError(f"{text!r} did not {verb} within {step.timeout_s:g} s")
            await asyncio.sleep(poll_s)

    async def run_lane(number: int, lane: Lane) -> dict[str, object]:
        done: list[dict[str, object]] = []
        out: dict[str, object] = {"window": lane.window, "ok": True, "steps_done": done}
        try:
            for step in lane.steps:
                if before_step is not None:
                    await before_step()
                ready = {name: await value_of(name, number) for name in sorted(step.needs)}
                text = fill(step.text, ready)
                if stop_reason() is not None:
                    raise InterruptedError(stop_reason())
                note: dict[str, object] = {step.kind: step.text}
                if step.kind == "press":
                    await driver.press(number, text)
                elif step.kind == "write":
                    await driver.write(number, step.into, text)
                    note["into"] = step.into
                elif step.kind == "read":
                    value = await driver.read(number, text)
                    note["value"] = show_value(value)
                    if step.save_as:
                        async with changed:
                            values[step.save_as] = (number, value)
                            changed.notify_all()
                else:
                    await wait_until(step, number, text)
                done.append(note)
        except (OSError, RuntimeError, LookupError, ValueError) as exc:
            detail = str(exc.args[0]) if isinstance(exc, KeyError) and exc.args else str(exc)
            step = lane.steps[len(done)]
            out.update(ok=False, stopped_at={step.kind: step.text}, error=detail)
            async with changed:
                failures[number] = detail
                changed.notify_all()
        out["elapsed_ms"] = round((time.perf_counter() - started) * 1000)
        return out

    results = await asyncio.gather(*(run_lane(n, lane) for n, lane in enumerate(lanes)))
    return {
        "ok": all(r["ok"] for r in results),
        "lanes": results,
        "values": {name: show_value(value) for name, (_lane, value) in values.items()},
        "stopped_because": stop_reason(),
        "elapsed_ms": round((time.perf_counter() - started) * 1000),
    }
