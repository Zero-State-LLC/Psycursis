"""Several windows at once: the plan is checked first, then lanes run side by side. Runs on every OS."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from psycursis.backends.mock import MockMultiCursorBackend
from psycursis.coord_windows import choose_windows, paste, wall_cells
from psycursis.coordinator import MultiCursorCoordinator
from psycursis.desktop_lanes import MAX_LANES, find_control, parse_lanes, run_lanes
from psycursis.mcp_stdio import format_tool_response


def lane(window: Any, *steps: dict[str, Any]) -> dict[str, Any]:
    return {"window": window, "steps": list(steps)}


class FakeApps:
    """Windows made of plain dictionaries."""

    def __init__(self, *fields: dict[str, str]) -> None:
        self.fields = list(fields)
        self.log: list[str] = []
        self.unreadable = 0

    async def press(self, number: int, name: str) -> None:
        if name not in self.fields[number]:
            raise LookupError(f"no {name}")
        self.log.append(f"{number} press {name}")

    async def write(self, number: int, field: str, text: str) -> None:
        self.fields[number][field] = text
        self.log.append(f"{number} write {field}")

    async def read(self, number: int, name: str) -> str:
        return self.fields[number][name]

    async def shows(self, number: int, text: str) -> bool | None:
        if self.unreadable:
            self.unreadable -= 1
            return None
        return any(text in held for held in self.fields[number].values())

    async def waiting(self, number: int, what: str) -> None:
        self.log.append(f"{number} waits for {what}")

    async def hand_over(self, from_lane: int, to_lane: int, value_name: str) -> None:
        self.log.append(f"{value_name}: {from_lane} to {to_lane}")


def run(raw: list[dict[str, Any]], apps: FakeApps, **options: Any) -> dict[str, Any]:
    return asyncio.run(asyncio.wait_for(run_lanes(parse_lanes(raw), apps, poll_s=0.01, **options), 20))


# -- the plan ---------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "message"),
    [
        ([], "must be a list"),
        ([{"steps": [{"press": "Save"}]}], "either 'window'"),
        ([{"window": "A", "windows": ["B"], "steps": [{"press": "Save"}]}], "either 'window'"),
        ([lane("A")], "between 1 and"),
        ([lane("A", {"press": "Save", "read": "x"})], "exactly one of"),
        ([lane("A", {"tap": "Save"})], "exactly one of"),
        ([lane("A", {"press": "Save", "into": "x"})], "does not take into"),
        ([lane("A", {"write": "x"})], "needs 'into'"),
        ([lane("A", {"wait_for": "x", "timeout_s": 0})], "timeout_s"),
        ([lane(True, {"press": "Save"})], "named by its window_id"),
        ([lane("A", {"write": "{{x}}", "into": "f"})], "no lane reads it"),
        ([lane("A", {"read": "v", "as": "x"}, {"press": "{{x}}"})], "names its control directly"),
        ([lane("A", {"read": "v", "as": "x"}), lane("B", {"read": "v", "as": "x"})], "More than one lane"),
        ([{"windows": list(range(1, MAX_LANES + 2)), "steps": [{"press": "Save"}]}], "too many at once"),
    ],
)
def test_faulty_plans_are_explained(raw: list[Any], message: str) -> None:
    with pytest.raises(ValueError, match=message):
        parse_lanes(raw)


def test_lanes_that_would_wait_for_each_other_are_refused() -> None:
    with pytest.raises(ValueError, match="wait for each other"):
        parse_lanes([
            lane("A", {"write": "{{b}}", "into": "f"}, {"read": "v", "as": "a"}),
            lane("B", {"write": "{{a}}", "into": "f"}, {"read": "v", "as": "b"}),
        ])


def test_the_same_steps_can_go_to_many_windows() -> None:
    lanes = parse_lanes([{"windows": ["A", "B", 7], "steps": [{"press": "Save"}]}])
    assert [entry.window for entry in lanes] == ["A", "B", 7] and len({entry.steps for entry in lanes}) == 1


# -- running it -------------------------------------------------------------------------------


def test_values_reach_the_lane_that_waits_for_them() -> None:
    apps = FakeApps({"Total": "12.50"}, {"Amount": "", "Save": ""})
    done = run([
        lane("Shop", {"read": "Total", "as": "total"}),
        lane("Books", {"write": "Paid {{total}} / {{ total }}", "into": "Amount"}, {"press": "Save"}),
    ], apps)
    assert done["ok"] and done["values"] == {"total": "12.50"}
    assert apps.fields[1]["Amount"] == "Paid 12.50 / 12.50"
    assert apps.log.index("total: 0 to 1") < apps.log.index("1 write Amount") < apps.log.index("1 press Save")


def test_lanes_really_run_at_the_same_time() -> None:
    inside: list[int] = []

    class Meeting(FakeApps):
        async def press(self, number: int, name: str) -> None:
            inside.append(number)
            while len(inside) < 3:  # nobody leaves before all three are in
                await asyncio.sleep(0.001)

    assert run([{"windows": ["A", "B", "C"], "steps": [{"press": "Save"}]}], Meeting({}, {}, {}))["ok"]


def test_a_value_that_looks_like_a_placeholder_is_only_text() -> None:
    apps = FakeApps({"v": "{{two}}", "w": "secret"}, {})
    run([lane("A", {"read": "v", "as": "one"}, {"read": "w", "as": "two"}),
         lane("B", {"write": "{{one}} {{two}}", "into": "f"})], apps)
    assert apps.fields[1]["f"] == "{{two}} secret"


def test_a_failing_lane_stops_only_those_that_need_it() -> None:
    apps = FakeApps({}, {}, {"Save": ""})
    done = run([
        lane("A", {"press": "Missing"}, {"press": "Missing"}, {"read": "v", "as": "x"}),
        lane("B", {"write": "{{x}}", "into": "f"}),
        lane("C", {"press": "Save"}),
    ], apps)
    first, second, third = done["lanes"]
    assert not done["ok"] and third["ok"]
    assert first["error"] == "no Missing" and first["steps_done"] == [] and first["stopped_at"] == {"press": "Missing"}
    assert "never came" in second["error"] and apps.fields[1] == {}


def test_waiting_ends_with_the_text_the_time_limit_or_a_stop() -> None:
    assert run([lane("A", {"wait_for": "Done"}, {"wait_gone": "Loading"})], FakeApps({"s": "Done"}))["ok"]
    late = run([lane("A", {"wait_gone": "Loading", "timeout_s": 0.05})], FakeApps({"s": "Loading"}))
    assert "did not go away within 0.05 s" in late["lanes"][0]["error"]
    stopped = run([lane("A", {"wait_for": "Done"}, {"press": "s"})], FakeApps({"s": ""}), stop_reason=lambda: "Esc twice")
    assert stopped["stopped_because"] == "Esc twice" and stopped["lanes"][0]["steps_done"] == []


def test_a_window_that_cannot_be_read_does_not_count_as_text_that_is_gone() -> None:
    apps = FakeApps({"s": "Loading"})
    apps.unreadable = 2
    late = run([lane("A", {"wait_gone": "Loading", "timeout_s": 0.1})], apps)
    assert not late["ok"] and apps.unreadable == 0


def test_results_show_only_what_may_be_shown() -> None:
    apps = FakeApps({"v": "token=abc"}, {})
    done = run([lane("A", {"read": "v", "as": "x"}), lane("B", {"write": "{{x}}", "into": "f"})], apps,
               show_value=lambda _text: "[hidden]")
    assert "abc" not in str(done) and apps.fields[1]["f"] == "token=abc"


# -- finding things ---------------------------------------------------------------------------


def test_find_control_prefers_exact_names_and_refuses_to_guess() -> None:
    elements = [
        {"role": "text", "name": "Total"}, {"role": "edit", "name": "Total"}, {"role": "button", "name": "&Save"},
        {"role": "button", "name": "Save as"}, {"role": "button", "name": "Open file"}, {"role": "button", "name": "Open link"},
    ]
    assert find_control(elements, "total", "read")["role"] == "edit"
    assert find_control(elements, "Save", "press")["name"] == "&Save"
    assert find_control(elements, "file", "press")["name"] == "Open file"
    both = [{"role": "button", "name": "Save && Close"}, {"role": "button", "name": "&"}]
    assert [find_control(both, name, "press")["name"] for name in ("Save & Close", "&")] == ["Save && Close", "&"]
    with pytest.raises(LookupError, match="2 controls match"):
        find_control(elements, "open", "press")
    with pytest.raises(LookupError, match="Nothing called 'Save' can be used for 'write'"):
        find_control(elements, "Save", "write")


def window(number: int, title: str, app: str = "app.exe", minimized: bool = False) -> dict[str, Any]:
    return {"window_id": number, "title": title, "app": app, "minimized": minimized}


def test_choosing_windows() -> None:
    opened = [window(1, "Report - Word"), window(2, "Notes", "notepad.exe"), window(3, "Notes 2", "notepad.exe", True)]
    assert [w["window_id"] for w in choose_windows("all", opened)] == [1, 2]
    assert [w["window_id"] for w in choose_windows(["notepad", 1, "Notes"], opened)] == [2, 3, 1]
    with pytest.raises(LookupError, match="2 windows match 'notes'"):
        choose_windows("notes", opened, one=True)
    with pytest.raises(LookupError, match="No open window matches 'Excel'"):
        choose_windows(["Excel"], opened)
    with pytest.raises(ValueError, match="Say which windows"):
        choose_windows(None, opened)


@pytest.mark.parametrize("count", [1, 2, 3, 5, 12])
def test_wall_pictures_fit_and_do_not_overlap(count: int) -> None:
    sizes = [(3440, 1400) if n % 2 else (400, 900) for n in range(count)]
    cells, width, height = wall_cells(sizes, 1568)
    boxes = [(x, y, x + int(w * s), y + int(h * s)) for (x, y, s), (w, h) in zip(cells, sizes, strict=True)]
    assert all(0 < x0 < x1 <= width and 0 < y0 < y1 <= height for x0, y0, x1, y1 in boxes)
    for n, a in enumerate(boxes):
        assert all(a[2] <= b[0] or b[2] <= a[0] or a[3] <= b[1] or b[3] <= a[1] for b in boxes[n + 1 :])


def test_paste_puts_a_picture_in_its_place() -> None:
    sheet = bytearray(4 * 3 * 3)
    paste(sheet, 4, {"width": 2, "height": 2, "rgb": bytes(range(1, 13))}, 1, 1)
    assert sheet[(1 * 4 + 1) * 3 : (1 * 4 + 3) * 3] == bytes(range(1, 7)) and sheet[:15] == bytes(15)


# -- through the tool surface -----------------------------------------------------------------


def test_desktop_pictures_are_sent_as_images_and_nothing_else_changes() -> None:
    shot = {"format": "png", "width": 2, "height": 1, "data_base64": "AAAA"}
    answer = format_tool_response(1, {"results": [{"mode": "wall", "screenshot": shot}]}, is_error=False)
    text, image = answer["result"]["content"]
    assert image == {"type": "image", "data": "AAAA", "mimeType": "image/png"}
    assert "AAAA" not in text["text"] and '"width": 2' in text["text"] and "image 1 of" in text["text"]
    assert shot["data_base64"] == "AAAA"  # the caller's own result is left alone
    other = {"format": "png", "data_base64": "BBBB"}  # as cdp_screenshot answers
    assert len(format_tool_response(1, other, is_error=False)["result"]["content"]) == 1


@pytest.mark.parametrize(
    ("arguments", "message"),
    [
        ({"mode": "close"}, "Unknown desktop_windows mode"),
        ({"mode": "arrange", "layout": "spiral"}, "Unknown layout"),
        ({"mode": "wall", "window": "x"}, "no argument 'window'"),
        ({"mode": "wall", "width": True}, "must be a int"),
        ({"mode": "watch", "until": "never"}, "'any' or 'all'"),
        ({"mode": "run"}, "must be a list"),
    ],
)
def test_bad_arguments_are_explained(arguments: dict[str, Any], message: str) -> None:
    async def go() -> None:
        coordinator = MultiCursorCoordinator(MockMultiCursorBackend(latency_ms=0.0))
        await coordinator.init_pool(count=1)
        await coordinator.batch([{"cursor_id": "c1", "action": "desktop_windows", "arguments": arguments}])

    with pytest.raises(ValueError, match=message):
        asyncio.run(go())
