"""The built-in Windows backend. Rules run on every OS; no test touches the real screen."""

from __future__ import annotations

import asyncio
import json
import subprocess
import sys
from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from psycursis import coord_windows, win_arrange, win_com
from psycursis.backends import windows_desktop as wd
from psycursis.capabilities import detect_capabilities
from psycursis.cli import _create_coordinator, build_mcp_config, build_parser
from psycursis.coordinator import MultiCursorCoordinator
from psycursis.desktop_cli import handle_desktop_command
from psycursis.models import TargetWindow
from psycursis.win_desktop import BackgroundUnavailable, HumanGuard, HumanTakeover
from psycursis.win_overlay import paint_arrow, parse_color

HWND = 77


def element(role: str, name: str, x: int, y: int, w: int = 80, h: int = 20, **extra: Any) -> dict[str, Any]:
    return {"role": role, "name": name, "enabled": True, "screen": [x, y, w, h], **extra}


class FakeTree:
    """Stands in for UiTree: a window at (100, 100) with a few controls."""

    elements_now: list[dict[str, Any]] = []
    used: list[str] = []
    gone: set[str] = set()

    def __init__(self, hwnd: int, limit: int = 300) -> None:
        self.hwnd, self.truncated = hwnd, len(type(self).elements_now) > limit
        self.elements = [dict(e) for e in type(self).elements_now[:limit]]

    def is_alive(self, index: int) -> bool:
        return self.elements[index]["name"] not in type(self).gone

    def activate(self, index: int) -> str | None:
        if self.elements[index]["role"] == "pane":
            return None
        type(self).used.append(self.elements[index]["name"])
        return "invoke"

    def set_text(self, index: int, text: str, append: bool) -> str | None:
        now = str(self.elements[index].get("value", ""))
        return (now if append else "") + text

    def read_text(self, index: int, limit: int = 0) -> str:
        if self.elements[index].get("password"):
            raise PermissionError("Password fields are never read")
        return str(self.elements[index].get("value", self.elements[index]["name"]))

    def close(self) -> None:
        return None


class FakeOverlay:
    def show(self, *_args: Any, **_options: Any) -> None:
        return None

    glide = pulse = beam = merge = show


@pytest.fixture
def backend(monkeypatch: pytest.MonkeyPatch) -> wd.WindowsDesktopBackend:
    FakeTree.elements_now = [
        element("window", "App", 100, 100, 400, 300),
        element("button", "Save", 120, 120),
        element("button", "Delete account", 220, 120),
        element("text", "Save", 130, 122, 30, 12),
        element("edit", "Name", 120, 160, value="Ada"),
        element("edit", "Password", 120, 190, password=True),
        element("pane", "Canvas", 120, 220, 200, 100),
    ]
    FakeTree.used, FakeTree.gone = [], set()

    async def run_here(_self: Any, fn: Any, *args: Any, window: int | None = None) -> Any:
        return fn(*args)

    def no_clicks(*_args: Any) -> None:
        raise BackgroundUnavailable("This app ignores clicks sent in the background.")

    def never(*_args: Any) -> None:
        raise AssertionError("the real mouse or keyboard was used")

    monkeypatch.setattr(wd.WindowsDesktopBackend, "_run", run_here)
    monkeypatch.setattr(wd, "UiTree", FakeTree)
    monkeypatch.setattr(wd, "window_rect", lambda _hwnd: (100, 100, 400, 300))
    monkeypatch.setattr(wd, "shared_overlay", FakeOverlay)
    monkeypatch.setattr(wd, "post_click", no_clicks)
    monkeypatch.setattr(wd, "bring_to_front", lambda _hwnd: None)
    monkeypatch.setattr(wd, "press_quietly", lambda _control: False)
    monkeypatch.setattr(wd, "takes_input", lambda _hwnd: True)
    monkeypatch.setattr(wd, "foreground_window", lambda: 1)
    monkeypatch.setattr(wd, "give_focus_back", lambda _before, _hwnd: True)
    for name in ("real_click", "real_drag", "real_text"):
        monkeypatch.setattr(wd, name, never)
    return wd.WindowsDesktopBackend()


def drive(backend: wd.WindowsDesktopBackend, steps: Any) -> Any:
    async def go() -> Any:
        coordinator = MultiCursorCoordinator(backend)
        await coordinator.init_pool(count=2)
        return await steps(coordinator, TargetWindow(window_id=HWND))

    return asyncio.run(go())


def fill_lanes(monkeypatch: pytest.MonkeyPatch, titles: list[str]) -> None:
    """Pretend that these windows are open, and that COM work runs at once."""

    def now(fn: Any, *args: Any, lane: int = 0) -> Future[Any]:
        done: Future[Any] = Future()
        done.set_result(fn(*args))
        return done

    opened = [
        {"window_id": HWND + n, "title": t, "app": "app.exe", "minimized": False, "frame": [0, 0, 400, 300]}
        for n, t in enumerate(titles)
    ]
    monkeypatch.setattr(coord_windows, "is_windows", lambda: True)
    monkeypatch.setattr(coord_windows, "submit_com", now)
    monkeypatch.setattr(coord_windows, "list_windows", lambda: opened)
    monkeypatch.setattr(coord_windows, "shared_overlay", FakeOverlay)
    monkeypatch.setattr(coord_windows, "window_rect", lambda _hwnd: (100, 100, 400, 300))


def test_a_value_travels_from_one_window_to_another(
    backend: wd.WindowsDesktopBackend, monkeypatch: pytest.MonkeyPatch
) -> None:
    fill_lanes(monkeypatch, ["Invoice", "Ledger"])
    written: list[tuple[int, str]] = []

    def set_text(self: FakeTree, index: int, text: str, append: bool) -> str:
        written.append((self.hwnd, text))
        return text

    monkeypatch.setattr(FakeTree, "set_text", set_text)

    async def steps(co: MultiCursorCoordinator, _target: TargetWindow) -> dict[str, Any]:
        return await co.desktop_windows_action({
            "mode": "run", "pace_ms": 0,
            "lanes": [
                {"window": "Ledger", "steps": [{"write": "for {{who}}", "into": "Name"}, {"press": "Save"}]},
                {"window": "Invoice", "steps": [{"read": "Name", "as": "who"}]},
            ],
        })

    done = drive(backend, steps)
    assert done["ok"], done
    assert written == [(HWND + 1, "for Ada")] and FakeTree.used == ["Save"]
    assert [lane["cursor_id"] for lane in done["lanes"]] == ["c1", "c2"]


def test_lanes_obey_policy_and_never_read_passwords(
    backend: wd.WindowsDesktopBackend, monkeypatch: pytest.MonkeyPatch
) -> None:
    fill_lanes(monkeypatch, ["Invoice", "Ledger"])

    async def steps(co: MultiCursorCoordinator, _target: TargetWindow) -> dict[str, Any]:
        co.set_policy(block_destructive=True)
        return await co.desktop_windows("run", pace_ms=0, lanes=[
            {"window": "Invoice", "steps": [{"press": "Delete account"}]},
            {"window": "Ledger", "steps": [{"read": "Password", "as": "secret"}]},
        ])

    done = drive(backend, steps)
    assert not done["ok"] and FakeTree.used == [] and done["values"] == {}
    assert "block_destructive" in done["lanes"][0]["error"] and "password" in done["lanes"][1]["error"].lower()


def test_more_windows_than_cursors_is_refused_before_anything_happens(
    backend: wd.WindowsDesktopBackend, monkeypatch: pytest.MonkeyPatch
) -> None:
    fill_lanes(monkeypatch, ["One", "Two", "Three"])

    async def steps(co: MultiCursorCoordinator, _target: TargetWindow) -> None:
        with pytest.raises(RuntimeError, match="3 cursors, but there are 2"):
            await co.desktop_windows("run", lanes=[{"windows": ["One", "Two", "Three"], "steps": [{"press": "Save"}]}])

    drive(backend, steps)
    assert FakeTree.used == []


def test_watch_outlives_a_busy_and_a_closed_window(
    backend: wd.WindowsDesktopBackend, monkeypatch: pytest.MonkeyPatch
) -> None:
    fill_lanes(monkeypatch, ["Closed", "Busy", "Build"])
    looks: list[int] = []

    async def window_has(_self: Any, hwnd: int, _text: str) -> str | None:
        looks.append(hwnd)
        if hwnd == HWND:
            raise LookupError("that window is gone")
        if hwnd == HWND + 1:
            raise TimeoutError("busy")
        return "Build done" if looks.count(hwnd) > 1 else None

    monkeypatch.setattr(wd.WindowsDesktopBackend, "window_has", window_has)

    async def steps(co: MultiCursorCoordinator, _target: TargetWindow) -> tuple[dict[str, Any], dict[str, Any]]:
        some = await co.desktop_windows("watch", windows="all", find="done", timeout_s=10)
        every = await co.desktop_windows("watch", windows="all", find="done", until="all", timeout_s=10)
        return some, every

    some, every = drive(backend, steps)
    assert some["ok"] and [f["title"] for f in some["found"]] == ["Build"]
    assert [p["title"] for p in some["problems"]] == ["Closed"]
    assert not every["ok"]  # a closed window can never show it, so this ends at once


@pytest.mark.parametrize(("pid", "error"), [(5, TimeoutError), (0, LookupError)])
def test_an_unreadable_window_is_never_reported_as_not_showing_a_text(
    backend: wd.WindowsDesktopBackend, monkeypatch: pytest.MonkeyPatch, pid: int, error: type[Exception]
) -> None:
    def busy(_hwnd: int, _limit: int) -> None:
        raise wd.ComError("ElementFromHandle", -1)

    assert asyncio.run(backend.window_has(HWND, "ada")) == "Ada"
    assert asyncio.run(backend.window_has(HWND, "nowhere")) is None
    monkeypatch.setattr(wd, "UiTree", busy)
    monkeypatch.setattr(wd, "window_pid", lambda _hwnd: pid)
    with pytest.raises(error):
        asyncio.run(backend.window_has(HWND, "ada"))


def test_every_window_keeps_its_own_thread() -> None:
    backend = wd.WindowsDesktopBackend()
    lanes = [backend._lane_for(hwnd) for hwnd in range(100, 112)]
    assert sorted(lanes) == list(range(1, 13))  # lane 0 stays free for the shell
    assert [backend._lane_for(hwnd) for hwnd in range(100, 112)] == lanes


def token_of(state: dict[str, Any], name: str) -> str:
    return next(str(e["element_token"]) for e in state["elements"] if e["name"] == name)


def test_reading_and_pressing_a_named_control(backend: wd.WindowsDesktopBackend) -> None:
    async def steps(co: MultiCursorCoordinator, target: TargetWindow) -> None:
        state = await co.window_state(target=target)
        save = next(e for e in state["elements"] if e["name"] == "Save")
        assert save["frame"] == [20, 20, 80, 20] and "screen" not in save
        done = await co.click("c1", element_token=save["element_token"], target=target)
        assert done["method"] == "uia_invoke" and done["real_mouse_moved"] is False

    drive(backend, steps)
    assert FakeTree.used == ["Save"]


def test_clicking_a_position_presses_the_control_there(backend: wd.WindowsDesktopBackend) -> None:
    async def steps(co: MultiCursorCoordinator, target: TargetWindow) -> None:
        await co.click("c1", x=35, y=28, target=target)  # on the button's caption
        with pytest.raises(BackgroundUnavailable, match="background_unavailable"):
            await co.click("c1", x=50, y=150, target=target)  # on the canvas

    drive(backend, steps)
    assert FakeTree.used == ["Save"]


def test_destructive_buttons_are_blocked_by_policy(backend: wd.WindowsDesktopBackend) -> None:
    async def steps(co: MultiCursorCoordinator, target: TargetWindow) -> None:
        co.set_policy(block_destructive=True)
        state = await co.window_state(target=target)
        with pytest.raises(PermissionError):
            await co.click("c1", element_token=token_of(state, "Delete account"), target=target)

    drive(backend, steps)
    assert FakeTree.used == []


def test_typing_appends_and_never_returns_a_password(backend: wd.WindowsDesktopBackend) -> None:
    async def steps(co: MultiCursorCoordinator, target: TargetWindow) -> None:
        state = await co.window_state(target=target)
        named = await co.type_text("c1", " Lovelace", element_token=token_of(state, "Name"), target=target)
        assert named["value"] == "Ada Lovelace"
        secret = await co.type_text("c1", "hunter2", element_token=token_of(state, "Password"), target=target)
        assert secret["ok"] and "hunter2" not in json.dumps(secret) and "replaced" in secret["note"]

    drive(backend, steps)


def test_only_changes_are_returned_after_the_first_look(backend: wd.WindowsDesktopBackend) -> None:
    async def steps(co: MultiCursorCoordinator, target: TargetWindow) -> dict[str, Any]:
        first = await co.window_state(target=target)
        FakeTree.elements_now = [e for e in FakeTree.elements_now if e["name"] != "Canvas"]
        FakeTree.elements_now[4] = {**FakeTree.elements_now[4], "value": "Grace"}
        FakeTree.elements_now.append(element("text", "Saved", 120, 350))
        return dict(await co.window_state(target=target, since=first["snapshot_id"]))

    state = drive(backend, steps)
    assert "elements" not in state
    changes = state["changes"]
    assert [e["name"] for e in changes["added"]] == ["Saved"]
    assert changes["removed"] == [{"role": "pane", "name": "Canvas"}]
    assert [(c["name"], c["value"]) for c in changes["changed"]] == [("Name", {"from": "Ada", "to": "Grace"})]


def test_old_or_vanished_controls_are_not_guessed_at(backend: wd.WindowsDesktopBackend) -> None:
    async def steps(co: MultiCursorCoordinator, target: TargetWindow) -> None:
        state = await co.window_state(target=target)
        FakeTree.gone = {"Save"}
        with pytest.raises(LookupError, match="no longer on screen"):
            await co.click("c1", element_token=token_of(state, "Save"), target=target)
        with pytest.raises(LookupError, match="old snapshot"):
            await co.click("c1", element_token="s999.1:Save", target=target)

    drive(backend, steps)
    assert FakeTree.used == []


@pytest.mark.parametrize("blocked", ["the control", "its window"])
def test_nothing_is_done_that_a_person_could_not_do_either(
    backend: wd.WindowsDesktopBackend, monkeypatch: pytest.MonkeyPatch, blocked: str
) -> None:
    """Messages reach a disabled button, and a window behind its own dialog, so they must not be sent."""
    monkeypatch.setattr(wd, "press_quietly", lambda control: FakeTree.used.append(str(control)) or True)
    FakeTree.elements_now = [{**e, "hwnd": 500 + n} for n, e in enumerate(FakeTree.elements_now)]

    async def steps(co: MultiCursorCoordinator, target: TargetWindow) -> None:
        state = await co.window_state(target=target)
        monkeypatch.setattr(wd, "takes_input", lambda hwnd: hwnd == HWND if blocked == "the control" else hwnd != HWND)
        with pytest.raises(RuntimeError, match="othing was done"):
            await co.click("c1", element_token=token_of(state, "Save"), target=target)
        with pytest.raises(RuntimeError, match="othing was done"):
            await co.type_text("c1", "x", element_token=token_of(state, "Name"), target=target)
        if blocked == "its window":
            with pytest.raises(RuntimeError, match="accepts no input"):
                await co.click("c1", x=35, y=28, target=target)

    drive(backend, steps)
    assert FakeTree.used == []


def test_a_field_that_keeps_its_old_text_is_not_reported_as_written(
    backend: wd.WindowsDesktopBackend, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(FakeTree, "set_text", lambda *_args: "Ada\r")

    async def steps(co: MultiCursorCoordinator, target: TargetWindow) -> list[bool]:
        token = token_of(await co.window_state(target=target), "Name")
        slot = co.slots["c1"]
        return [(await backend.set_value(slot, target, token, text))["ok"] for text in ("", "da", "Ada")]

    assert drive(backend, steps) == [False, False, True]


def test_a_press_that_the_app_is_slow_to_answer_is_not_repeated(monkeypatch: pytest.MonkeyPatch) -> None:
    pressed: list[str] = []

    def slow(_pointer: Any, _method: int, _types: Any, *_args: Any, what: str = "") -> int:
        pressed.append(what)
        raise win_com.ComError(what, 0x80131505 if len(pressed) == 2 else 0x80040200)

    monkeypatch.setattr(win_com, "com_call", slow)
    monkeypatch.setattr(win_com.UiTree, "_pattern", lambda *_args: object())
    tree = win_com.UiTree.__new__(win_com.UiTree)
    tree._pointers = [object()]
    assert tree.activate(0) == "toggle"  # the first way is not offered, the second one arrives but takes long
    assert pressed == ["invoke", "toggle"]


def test_many_windows_can_be_read_on_many_threads(
    backend: wd.WindowsDesktopBackend, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(wd, "submit_com", lambda fn, *args, lane=0: fn(*args))
    with ThreadPoolExecutor(16) as pool:
        jobs = [pool.submit(backend._snapshot, HWND + n % 16, None, 300) for n in range(640)]
        assert len({job.result()["snapshot_id"] for job in jobs}) == 640
    assert len(backend._snapshots) == 48


def test_one_window_that_cannot_be_moved_does_not_stop_the_others(monkeypatch: pytest.MonkeyPatch) -> None:
    """For example Task Manager, which runs as administrator: 1 was moved before, 2 never could be."""
    placed: list[int] = []
    now = {1: (5, 5, 9, 9), 2: (0, 0, 9, 9), 3: (5, 5, 9, 9)}

    def set_pos(hwnd: int, *_args: int) -> None:
        if hwnd != 3:
            raise OSError("that app runs as administrator")
        placed.append(hwnd)

    def place(_hwnd: int) -> Any:
        return win_arrange._PLACEMENT(showCmd=1)

    monkeypatch.setattr(win_arrange, "lib", lambda _name: SimpleNamespace(SetWindowPlacement=lambda *_args: 1))
    monkeypatch.setattr(win_arrange, "make_dpi_aware", lambda: None)
    monkeypatch.setattr(win_arrange, "foreground_window", lambda: 0)
    monkeypatch.setattr(win_arrange, "window_pid", lambda _hwnd: 4)
    monkeypatch.setattr(win_arrange, "class_name", lambda _hwnd: "App")
    monkeypatch.setattr(win_arrange, "window_rect", now.__getitem__)
    monkeypatch.setattr(win_arrange, "_is_topmost", lambda _hwnd: False)
    monkeypatch.setattr(win_arrange, "_placement", place)
    monkeypatch.setattr(win_arrange, "_set_pos", set_pos)
    saved = [
        {"window_id": n, "pid": 4, "class": "App", "show": 1, "normal": [0, 0, 9, 9], "rect": [0, 0, 9, 9], "above": []}
        for n in now
    ]
    result = win_arrange.put_back(saved)
    assert result["restored"] == 2 and result["gone"] == [] and set(placed) == {3}
    assert result["failed"] == [{"window_id": 1, "error": "that app runs as administrator"}]


def test_a_lane_finds_a_control_far_down_in_a_big_window(
    backend: wd.WindowsDesktopBackend, monkeypatch: pytest.MonkeyPatch
) -> None:
    fill_lanes(monkeypatch, ["Big"])
    FakeTree.elements_now = [element("text", f"row {n}", 110, 110) for n in range(900)] + [element("button", "Far", 120, 120)]

    async def steps(co: MultiCursorCoordinator, _target: TargetWindow) -> Any:
        found = await co.desktop_windows("read", windows="Big", find="far")
        assert [e["name"] for e in found["windows"][0]["elements"]] == ["Far"]
        return await co.desktop_windows("run", lanes=[{"window": "Big", "steps": [{"press": "Far"}]}], pace_ms=0)

    assert drive(backend, steps)["ok"] and FakeTree.used == ["Far"]


def test_drag_is_refused_unless_the_real_mouse_is_allowed(
    backend: wd.WindowsDesktopBackend, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def steps(co: MultiCursorCoordinator, target: TargetWindow) -> Any:
        return await co.drag("c1", 1, 1, 9, 9, target=target)

    with pytest.raises(BackgroundUnavailable):
        drive(backend, steps)
    drags: list[Any] = []
    monkeypatch.setattr(wd, "real_drag", lambda *args: drags.append(args[:4]))
    allowed = wd.WindowsDesktopBackend(allow_foreground=True)
    assert drive(allowed, steps)["real_mouse_moved"] is True
    assert drags == [(101, 101, 109, 109)]


# -- the person always wins -------------------------------------------------------------------


class Person:
    def __init__(self) -> None:
        self.pointer, self.escape, self.now = (10, 10), False, 0.0
        self.guard = HumanGuard(lambda: self.pointer, lambda: self.escape, lambda: self.now)

    def press_escape(self, at: float) -> str | None:
        self.now, self.escape = at, True
        reason = self.guard.stop_reason()
        self.escape = False
        return reason or self.guard.stop_reason()


def test_two_quick_escapes_stop_and_slow_ones_do_not() -> None:
    assert (lambda p: (p.press_escape(0.0), p.press_escape(0.4)))(Person()) == (None, "Esc was pressed twice")
    assert (lambda p: (p.press_escape(0.0), p.press_escape(1.5)))(Person()) == (None, None)


def test_holding_escape_is_one_press() -> None:
    person = Person()
    person.escape = True
    assert [person.guard.stop_reason() for _ in range(5)] == [None] * 5


def test_moving_the_mouse_takes_over_but_a_nudge_does_not() -> None:
    person = Person()
    person.guard.expect_pointer(10, 10)
    person.pointer = (18, 10)
    person.guard.check()
    person.pointer = (60, 10)
    with pytest.raises(HumanTakeover, match="mouse was moved"):
        person.guard.check()


# -- wiring -----------------------------------------------------------------------------------


def test_backend_choice_and_foreground_flag() -> None:
    args = build_parser().parse_args(["--backend", "windows", "--allow-foreground"])
    primary = _create_coordinator(args).primary_backend
    assert isinstance(primary, wd.WindowsDesktopBackend) and primary.allow_foreground
    assert not wd.WindowsDesktopBackend().allow_foreground
    server = build_mcp_config(args)["mcpServers"]
    assert "--allow-foreground" in json.dumps(server)


def test_capabilities_say_what_this_backend_cannot_do() -> None:
    caps = detect_capabilities(wd.WindowsDesktopBackend())
    assert caps.parallel_ax_actions is False
    assert caps.parallel_drag_mode == "serialized_fallback"
    if sys.platform == "win32":
        assert any("never used unless --allow-foreground" in note for note in caps.notes)
    else:
        assert "windows_desktop" not in caps.available_tiers


def test_modules_load_without_windows() -> None:
    code = "import psycursis.win_com, psycursis.win_desktop, psycursis.win_overlay, psycursis.backends.windows_desktop"
    src = str(Path(wd.__file__).resolve().parents[2])
    ran = subprocess.run([sys.executable, "-c", f"import sys; sys.path.insert(0, {src!r}); {code}"], capture_output=True, text=True)
    assert (ran.returncode, ran.stdout, ran.stderr) == (0, "", "")


def test_desktop_command_plans_applies_and_undoes(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    root = tmp_path / "desk"
    root.mkdir()
    for name in ("a.pdf", "b.pdf", "日本.jpg", "c.jpg"):
        (root / name).write_text(name, encoding="utf-8")
    assert handle_desktop_command(["plan", "--folder", str(root), "--assign", "a.pdf=Tax=2026", "--json"]) == 1
    assert "Not in this folder" in capsys.readouterr().err  # the last '=' separates name and folder
    assert handle_desktop_command(["plan", "--folder", str(root), "--json"]) == 0
    plan_id = json.loads(capsys.readouterr().out)["plan_id"]
    assert handle_desktop_command(["apply", plan_id, "--no-show"]) == 0
    assert "Moved 4 of 4 items" in capsys.readouterr().out
    assert (root / "Pictures" / "日本.jpg").exists()
    assert handle_desktop_command(["undo"]) == 0
    assert sorted(p.name for p in root.iterdir()) == ["a.pdf", "b.pdf", "c.jpg", "日本.jpg"]


def test_cursor_picture_has_colour_and_clear_corners() -> None:
    pixels = bytearray(60 * 30 * 4)
    paint_arrow(pixels, 60, parse_color("#E53935"))
    centre = (10 * 60 + 6) * 4
    assert tuple(pixels[centre : centre + 4]) == (0x35, 0x39, 0xE5, 255)
    assert tuple(pixels[-4:]) == (0, 0, 0, 0)
