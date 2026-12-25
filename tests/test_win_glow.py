"""The desktop look: it borrows the browser overlay's shaders, and its geometry is plain arithmetic."""

from __future__ import annotations

from array import array
from typing import Any

import pytest

from psycursis import win_glow, win_overlay
from psycursis.coord_desktop import badge_places, tag_place
from psycursis.win_com import straight_rgba
from psycursis.win_gl import overlay_constant, shader_source
from psycursis.win_glow import Sprite, along, bend, ease, liquid, nearest_boxes, paint_pill, trail_segments

SHADERS = [
    (win_glow._CORE, "RIBBON_VS", "RIBBON_FS"), (win_glow._CORE, "CIRCLE_VS", "CIRCLE_FS"),
    (win_glow._CORE, "CURSOR_VS", "CURSOR_FS"), (win_glow._CORE, "LABEL_VS", "LABEL_FS"),
    (win_glow._LIGHT, "FULLSCREEN_VS", "LIGHT_FS"), (win_glow._LIGHT, "FULLSCREEN_VS", "COMPOSITE_FS"),
    (win_glow._LIQUID, "VS", "FS"), (win_glow._PATHS, "ARC_VS", "ARC_FS"),
]


def sprite(x: float = 0, y: float = 0, **extra: Any) -> Sprite:
    return Sprite("AI-01", (1.0, 0.5, 0.0), x, y, True, **{"alpha": 1.0, **extra})


@pytest.mark.parametrize(("filename", "vertex", "fragment"), SHADERS)
def test_browser_shaders_can_be_used_on_the_desktop(filename: str, vertex: str, fragment: str) -> None:
    """Fails when a change to the browser overlay would take the desktop's look away."""
    for name in (vertex, fragment):
        source = shader_source(filename, name)
        assert source.startswith("#version 330 core") and "${" not in source and "void main" in source


def test_browser_numbers_are_shared() -> None:
    assert overlay_constant(win_glow._CORE, "TRAIL_TTL_MS") > 0
    assert overlay_constant(win_glow._LIQUID, "MAX_BALLS") >= 2
    with pytest.raises(LookupError, match="no numeric constant NOPE"):
        overlay_constant(win_glow._CORE, "NOPE")


def test_a_flight_starts_and_ends_where_it_should() -> None:
    assert (ease(-1), ease(0), ease(0.5), ease(1), ease(2)) == (0, 0, 0.5, 1, 1)
    middle = bend(0, 0, 100, 0, 1)
    assert along((0, 0), middle, (100, 0), 0) == (0, 0) and along((0, 0), middle, (100, 0), 1) == (100, 0)
    assert middle[1] * bend(0, 0, 100, 0, 2)[1] < 0  # neighbours bend to opposite sides
    s = sprite()
    s.fly(100, 40, 1.0, now=10.0, seed=1)
    s.move(10.5)
    assert 0 < s.x < 100 and s.path is not None
    s.move(11.0)
    assert (s.x, s.y, s.path) == (100, 40, None) and len(s.trail) == 2


def test_trails_fade_away() -> None:
    s = sprite()
    s.trail.extend([(0, 0, 1.0), (10, 0, 1.1), (20, 0, 1.2)])
    fresh, old = array("f"), array("f")
    trail_segments(s, 1.2, 0.5, fresh, 0, 0)
    trail_segments(s, 9.0, 0.5, old, 0, 0)
    assert len(fresh) == 2 * 10 and len(old) == 0


def test_cursors_part_like_liquid_and_flow_together_again() -> None:
    first, second = sprite(0, 0, split=True, born=0.0), sprite(30, 0, split=True, born=5.0)
    assert [s for s, _ in liquid([first, second], 5.1, 0.6, 200)] == [first, second]
    assert liquid([first, second], 7.0, 0.6, 200) == []  # long since apart
    second.merging = True
    assert liquid([first, second], 7.0, 0.6, 200)[1][1] > 0.8
    second.x = 500
    assert liquid([first, second], 7.0, 0.6, 200) == []  # too far for a bridge


def test_shadows_come_from_the_nearest_icons() -> None:
    boxes = [(float(x), 0.0, 10.0, 10.0) for x in range(0, 1000, 100)]
    assert nearest_boxes(boxes, [(505.0, 5.0)], 1) == [(500.0, 0.0, 10.0, 10.0)]
    assert nearest_boxes(boxes, [], 5) == []


def test_labels_are_rounded_and_readable() -> None:
    def pixel(image: bytes, x: int, y: int) -> tuple[int, ...]:
        return tuple(image[(y * 40 + x) * 4 : (y * 40 + x) * 4 + 4])

    mask = bytearray(40 * 20)
    mask[10 * 40 + 20] = 255
    dark, light = (paint_pill(bytes(mask), 40, 20, color, 8) for color in ((20, 20, 120), (250, 240, 120)))
    assert pixel(dark, 0, 0)[3] == 0 and pixel(dark, 12, 10) == (20, 20, 120, 255)
    assert min(pixel(dark, 20, 10)[:3]) > 200 and max(pixel(light, 20, 10)[:3]) < 60


def test_icon_pictures_lose_their_premultiplied_alpha() -> None:
    assert straight_rgba(bytes([10, 20, 30, 255, 25, 50, 100, 128, 0, 0, 0, 0])) == bytes(
        [30, 20, 10, 255, 199, 99, 49, 128, 0, 0, 0, 0]
    )
    assert straight_rgba(bytes([1, 2, 3, 0])) == bytes([3, 2, 1, 255])  # an old picture without alpha is solid


@pytest.mark.parametrize("count", [1, 4, 9, 14])
def test_folder_badges_stand_beside_or_below_the_icons_and_stay_visible(count: int) -> None:
    column = [(100.0, float(y), 50.0, 50.0) for y in range(0, 500, 100)]
    beside = badge_places(column, count, (0, 0, 1900, 1000))
    assert {x for x, _y in beside} == {300.0} and len({y for _x, y in beside}) == count
    full_width = [(float(x), 0.0, 50.0, 50.0) for x in range(0, 1300, 77)]
    below = badge_places(full_width, count, (0, 0, 1320, 1000))
    assert len(set(below)) == count and all(0 <= x <= 1320 - 130 and 130 < y < 1000 for x, y in below)
    cramped = badge_places(full_width, count, (0, 0, 1320, 60))
    assert all(x <= 1320 - 130 for x, _y in cramped)
    assert badge_places([], count, (0, 0, 1320, 60)) == []


def test_tags_of_close_neighbours_do_not_cover_each_other() -> None:
    icons = [{"screen_x": 100.0 + 77 * n, "screen_y": 50.0} for n in range(3)]
    heights = [tag_place(icon, 100.0, 77)[1] for icon in icons]
    assert heights[0] == heights[2] and abs(heights[0] - heights[1]) >= 24
    assert tag_place(icons[1], 100.0, 150)[1] == heights[0]  # with enough room all are level
    assert tag_place({"row_end": 700.0, "screen_x": 1.0, "screen_y": 50.0}, 1.0, 77) == (708.0, 40.0)


def test_without_opengl_the_plain_look_takes_over(monkeypatch: pytest.MonkeyPatch) -> None:
    def no_opengl(_self: Any) -> None:
        raise RuntimeError("The desktop overlay could not start: no OpenGL here")

    monkeypatch.setattr(win_glow.GlowOverlay, "start", no_opengl)
    monkeypatch.setattr(win_overlay.DesktopOverlay, "start", lambda _self: None)
    monkeypatch.setattr(win_glow, "_shared", None)
    assert win_glow.shared_overlay().look == "plain"
