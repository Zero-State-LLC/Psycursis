"""The desktop overlay with the browser overlay's look: trails, light, liquid splits, paths and packets.

Every effect stands for something: light comes from working cursors and icons cast its shadows, one
cursor splits into the lanes that really run, paths show where each icon will go, and a packet is a
value travelling between two windows. While nothing moves, nothing is drawn.
"""

from __future__ import annotations

import ctypes
import math
import threading
import time
from array import array
from collections import deque
from dataclasses import dataclass, field
from typing import Any

from ._types import as_float, as_int
from .win_com import POINT, lib
from .win_desktop import capture, shows_at
from .win_gl import Batch, GlWindow, overlay_constant
from .win_overlay import EXCLUDE_FROM_CAPTURE, DesktopOverlay, parse_color

_VP = ctypes.c_void_p
_CORE, _LIGHT, _LIQUID, _PATHS = "02_core.js", "11_effect_light.js", "13_effect_mitosis.js", "14_effect_futures.js"


def _as_xy(val: object) -> tuple[float, float]:
    if isinstance(val, (tuple, list)) and len(val) == 2:
        return (as_float(val[0]), as_float(val[1]))
    raise TypeError(f"Expected 2-tuple point, got {type(val).__name__}")


def _beam_seen(beam: dict[str, object]) -> bool:
    raw_over = beam["over"]
    if not isinstance(raw_over, (tuple, list)) or len(raw_over) != 2:
        return True
    pts = (_as_xy(beam["start"]), _as_xy(beam["end"]))
    return all(not hwnd or shows_at(as_int(hwnd), *at) for hwnd, at in zip(raw_over, pts, strict=True))
_ATLAS = 2048
_TRAIL_POINTS = 26
_FADE_S = 0.18
_MERGE_S = 0.42
_PATH_REVEAL_S = 2.4  # after this a planned path stands still, so that the overlay can sleep
_LIGHT_RADIUS = 300.0
_LIGHT_SIZE = (1280, 720)  # finer than in the browser, because a desktop is far wider than a tab

Rgb = tuple[float, float, float]


def ease(t: float) -> float:
    """Minimum jerk, as in the browser overlay."""
    t = max(0.0, min(1.0, t))
    return t * t * t * (10.0 - 15.0 * t + 6.0 * t * t)


def bend(x0: float, y0: float, x1: float, y1: float, seed: int) -> tuple[float, float]:
    """Control point of a gentle curve between two points, so that lanes do not fly on top of each other."""
    side = 1 if seed % 2 else -1
    amount = side * (0.10 + 0.05 * (seed % 3))
    return (x0 + x1) / 2 - (y1 - y0) * amount, (y0 + y1) / 2 + (x1 - x0) * amount


def along(p0: tuple[float, float], p1: tuple[float, float], p2: tuple[float, float], t: float) -> tuple[float, float]:
    u = 1.0 - t
    return (
        u * u * p0[0] + 2 * u * t * p1[0] + t * t * p2[0],
        u * u * p0[1] + 2 * u * t * p1[1] + t * t * p2[1],
    )


@dataclass
class Sprite:
    """One cursor or tag, where it is, and where it is going."""

    text: str
    rgb: Rgb
    x: float
    y: float
    arrow: bool
    over: int = 0
    anchor: tuple[float, float] | None = None
    expires: float = 0.0
    born: float = 0.0
    split: bool = False  # it came out of the first cursor
    merging: bool = False
    leaves: float = 0.0  # when it is gone, once it was told to go
    path: tuple[tuple[float, float], tuple[float, float], tuple[float, float], float, float] | None = None
    trail: deque[tuple[float, float, float]] = field(default_factory=lambda: deque(maxlen=_TRAIL_POINTS))
    picture: str = ""
    seen: bool = True
    alpha: float = 0.0

    def fly(self, x: float, y: float, seconds: float, now: float, seed: int) -> None:
        if seconds <= 0 or (abs(x - self.x) < 1 and abs(y - self.y) < 1):
            self.x, self.y, self.path = x, y, None
            return
        self.path = ((self.x, self.y), bend(self.x, self.y, x, y, seed), (x, y), now, seconds)

    def move(self, now: float) -> None:
        if self.path is None:
            return
        start, middle, end, since, seconds = self.path
        t = (now - since) / seconds
        self.x, self.y = along(start, middle, end, ease(t))
        self.trail.append((self.x, self.y, now))
        if t >= 1.0:
            self.path = None


def trail_segments(sprite: Sprite, now: float, ttl_s: float, out: array[float], left: float, top: float) -> None:
    """Append one tapered ribbon piece per step of the trail, fading with age."""
    points = list(sprite.trail)
    for k in range(1, len(points)):
        (x0, y0, _), (x1, y1, at) = points[k - 1], points[k]
        life = 1.0 - (now - at) / ttl_s
        if life <= 0.01:
            continue
        frac = k / (len(points) - 1)
        before = max(0.0, frac - 1 / len(points))
        out.extend((x0 - left, y0 - top, x1 - left, y1 - top, 1 + before * 9 * life, 1 + frac * 9 * life))
        out.extend((*sprite.rgb, life * life * frac * 0.82 * sprite.alpha))


def liquid(sprites: list[Sprite], now: float, window_s: float, reach: float) -> list[tuple[Sprite, float]]:
    """The cursors that are still joined to the first one, with how firmly, from 0 to 1."""
    lanes = [s for s in sprites if s.arrow and s.alpha > 0.05 and (s.split or s.merging)]
    if len(lanes) < 2:
        return []
    prime, joined = lanes[0], []
    for s in lanes[1:]:
        distance = math.hypot(s.x - prime.x, s.y - prime.y)
        weight = 0.0
        if s.split and now - s.born < window_s:
            t = (now - s.born) / window_s
            weight = (1 - t) * (1 - t * 0.45)
        if s.merging:
            weight = max(weight, 0.25 + 0.82 * (1.0 - min(1.0, distance / reach)))
        if weight >= 0.04 and distance < reach:
            joined.append((s, min(1.0, weight)))
    return [(prime, 1.0), *joined] if joined else []


def nearest_boxes(
    boxes: list[tuple[float, float, float, float]], lights: list[tuple[float, float]], limit: int
) -> list[tuple[float, float, float, float]]:
    """The boxes that matter for shadows: those closest to any light."""
    if not lights:
        return []

    def distance(box: tuple[float, float, float, float]) -> float:
        cx, cy = box[0] + box[2] / 2, box[1] + box[3] / 2
        return min((cx - x) ** 2 + (cy - y) ** 2 for x, y in lights)

    return sorted(boxes, key=distance)[:limit]


def paint_pill(coverage: bytes, width: int, height: int, color: tuple[int, int, int], radius: int) -> bytes:
    """Colour a text mask into a rounded badge. Returns straight (not premultiplied) RGBA."""
    r, g, b = color
    ink = (255, 255, 255) if r * 299 + g * 587 + b * 114 < 150_000 else (5, 16, 26)
    out = bytearray(b"\xff" * (width * height * 4))
    for channel in range(3):
        table = bytes(round(color[channel] + (ink[channel] - color[channel]) * v / 255) for v in range(256))
        out[channel::4] = coverage.translate(table)
    for y in range(height):
        dy = max(radius - y - 0.5, y + 0.5 - (height - radius), 0.0)
        for x in (*range(radius), *range(width - radius, width)) if 1 <= y < height - 1 else range(width):
            dx = max(radius - x - 0.5, x + 0.5 - (width - radius), 0.0)
            edge = radius - math.hypot(dx, dy) if dx and dy else min(x + 0.5, width - x - 0.5, y + 0.5, height - y - 0.5)
            at = (y * width + x) * 4
            if edge < 1.5:  # a light rim, as in the browser
                for channel in range(3):
                    out[at + channel] = (out[at + channel] * 11 + 255 * 9) // 20
            out[at + 3] = max(0, min(255, round((edge + 0.5) * 255)))
    return bytes(out)


class GlowOverlay(DesktopOverlay):
    """Draws all cursors, tags and effects into one transparent OpenGL window."""

    look = "glow"

    def pulse(self, x: float, y: float, color: str, radius: float = 46.0, over: int = 0) -> None:
        self._send("pulse", float(x), float(y), _rgb(color), float(radius), over)

    def beam(
        self, start: tuple[float, float], end: tuple[float, float], color: str, *,
        key: str = "", seconds: float = 1.0, over: tuple[int, int] = (0, 0),
    ) -> None:
        self._send("beam", key, start, end, _rgb(color), seconds, over)

    def shadows(self, boxes: list[tuple[float, float, float, float]]) -> None:
        self._send("shadows", list(boxes))

    def merge(self, prefix: str, x: float, y: float) -> None:
        self._send("merge", prefix, float(x), float(y))

    # -- everything below runs on the overlay thread ------------------------------------------

    def _setup(self) -> None:
        self._things: dict[str, Sprite] = {}
        self._pulses: list[tuple[float, float, Rgb, float, float]] = []
        self._beams: list[dict[str, object]] = []
        self._boxes: list[tuple[float, float, float, float]] = []
        self._slots: dict[tuple[Any, ...], tuple[float, float, int, int]] = {}
        self._shelf = [2, 2, 0]  # next x, next y, height of this row
        self._checked = self._last = 0.0
        self._shown = self._stale = False
        self.frames = 0
        self._light = 0.0
        self._opened = time.perf_counter()
        self._scale = max(1.0, lib("user32").GetDpiForSystem() / 96.0)
        self._trail_s = overlay_constant(_CORE, "TRAIL_TTL_MS") / 1000.0
        self._split_s = overlay_constant(_LIQUID, "SPAWN_WINDOW_MS") / 1000.0
        self._reach = overlay_constant(_LIQUID, "BRIDGE_MAX_DIST")
        self._balls = int(overlay_constant(_LIQUID, "MAX_BALLS"))
        self._lights = int(overlay_constant(_LIGHT, "MAX_LIGHTS"))
        self._box_limit = int(overlay_constant(_LIGHT, "MAX_RECTS"))

        gl = self._gl = GlWindow(0, 0, 1, 1, EXCLUDE_FROM_CAPTURE if self._exclude else 0)
        gl.glEnable(0x0BE2)
        gl.glBlendFunc(1, 0x0303)  # premultiplied
        gl.glClearColor(0.0, 0.0, 0.0, 0.0)
        self._ribbons = Batch(gl, gl.program(_CORE, "RIBBON_VS", "RIBBON_FS"), (4, 2, 4))
        self._circles = Batch(gl, gl.program(_CORE, "CIRCLE_VS", "CIRCLE_FS"), (4, 4))
        self._arrows = Batch(gl, gl.program(_CORE, "CURSOR_VS", "CURSOR_FS"), (4, 4, 1))
        self._labels = Batch(gl, gl.program(_CORE, "LABEL_VS", "LABEL_FS"), (4, 4, 1))
        self._pool = Batch(gl, gl.program(_LIGHT, "FULLSCREEN_VS", "LIGHT_FS"))
        self._copy = Batch(gl, gl.program(_LIGHT, "FULLSCREEN_VS", "COMPOSITE_FS"))
        self._metal = Batch(gl, gl.program(_LIQUID, "VS", "FS"))
        self._arcs = Batch(gl, gl.program(_PATHS, "ARC_VS", "ARC_FS"), (4, 4, 4, 1))
        self._atlas = gl.texture(_ATLAS, _ATLAS, bytes(_ATLAS * _ATLAS * 4))
        self._light_texture = gl.texture(*_LIGHT_SIZE, smooth=True)
        self._light_target = gl.target(self._light_texture)

    def _teardown(self) -> None:
        self._things.clear()
        self._sprites = {}
        self._gl.close()

    def _wait_ms(self) -> int:
        if self._moving(time.perf_counter()):
            return 0  # present() waits for the screen
        waiting = any(s.over or s.expires for s in self._things.values()) or bool(self._beams)
        return 150 if waiting else 0xFFFFFFFF

    def _moving(self, now: float) -> bool:
        return self._stale or bool(self._pulses) or any(
            now - as_float(b["since"]) < (_PATH_REVEAL_S if b["key"] else as_float(b["seconds"])) for b in self._beams
        ) or any(
            s.path is not None or s.leaves or s.alpha != (1.0 if s.seen else 0.0)
            or (s.trail and now - s.trail[-1][2] < self._trail_s) or (s.split and now - s.born < self._split_s)
            for s in self._things.values()
        )

    def _handle(self, command: tuple[Any, ...]) -> None:
        kind, now = command[0], time.perf_counter()
        self._stale = True
        if kind == "show":
            _, key, text, color, x, y, extra = command
            old = self._things.get(key)
            sprite = Sprite(text, (color[0] / 255, color[1] / 255, color[2] / 255), x, y, extra["arrow"], born=now)
            sprite.over, sprite.anchor = extra["over"], extra["anchor"]
            sprite.expires = now + extra["ttl_s"] if extra["ttl_s"] else 0.0
            origin = extra["born_at"]
            if origin is not None:
                sprite.x, sprite.y, sprite.split = origin[0], origin[1], True
                sprite.fly(x, y, self._split_s, now, len(self._things))
            elif old is not None and old.arrow and sprite.arrow and not old.leaves:
                # The same cursor goes on to its next job: let it fly there instead of jumping.
                sprite.x, sprite.y, sprite.trail, sprite.alpha = old.x, old.y, old.trail, old.alpha
                sprite.split, sprite.born = old.split, old.born
                sprite.fly(x, y, 0.16, now, _seed(key))
            if extra["carries"] is not None:
                sprite.picture = str(extra["carries"]["id"])
                self._picture_slot(extra["carries"])
            self._things[key] = sprite
            self._checked = 0.0
        elif kind == "glide" and command[1] in self._things:
            self._things[command[1]].fly(command[2], command[3], command[4], now, _seed(command[1]))
        elif kind in {"hide", "clear"}:
            for key, sprite in self._things.items():
                if (key == command[1] or kind == "clear" and key.startswith(command[1])) and not sprite.leaves:
                    sprite.leaves = now + _FADE_S
            if kind == "clear":
                self._beams = [b for b in self._beams if not b["key"] or not str(b["key"]).startswith(command[1])]
                self._boxes = []
        elif kind == "merge":
            _, prefix, x, y = command
            for key, sprite in self._things.items():
                if key.startswith(prefix) and sprite.arrow:
                    sprite.fly(x, y, _MERGE_S, now, _seed(key))
                    sprite.merging, sprite.picture, sprite.leaves = True, "", now + _MERGE_S + _FADE_S
        elif kind == "pulse":
            _, x, y, rgb, radius, over = command
            if not over or shows_at(over, x, y):
                self._pulses.append((x, y, rgb, radius, now))
        elif kind == "beam":
            _, key, start, end, rgb, seconds, over = command
            self._beams = [b for b in self._beams if not key or b["key"] != key]
            self._beams.append({
                "key": key, "start": start, "end": end, "rgb": rgb, "seconds": seconds, "over": over,
                "since": now, "seen": True, "middle": bend(start[0], start[1], end[0], end[1], len(self._beams)),
            })
        elif kind == "shadows":
            self._boxes = command[1]

    def _tick(self, now: float) -> None:
        if now - self._checked >= 0.1:
            self._checked = now
            self._look_for_cover(now)
        if not self._moving(now):
            self._last = now
            return
        step = min(0.05, now - self._last)
        self._last = now
        for key, sprite in list(self._things.items()):
            sprite.move(now)
            wanted = 1.0 if sprite.seen and not (sprite.leaves and now >= sprite.leaves - _FADE_S) else 0.0
            change = step / _FADE_S
            sprite.alpha = min(wanted, sprite.alpha + change) if wanted > sprite.alpha else max(wanted, sprite.alpha - change)
            if sprite.leaves and now >= sprite.leaves:
                del self._things[key]
        self._pulses = [p for p in self._pulses if now - p[4] < 0.6]
        self._beams = [b for b in self._beams if b["key"] or now - as_float(b["since"]) < as_float(b["seconds"])]
        self._stale = False
        self._sprites = {key: {"visible": s.seen} for key, s in self._things.items() if not s.leaves}
        self._draw(now)

    def _look_for_cover(self, now: float) -> None:
        """Hide what another window covers, and drop what has expired."""
        for sprite in self._things.values():
            if sprite.expires and now >= sprite.expires and not sprite.leaves:
                sprite.leaves = now + _FADE_S
            x, y = sprite.anchor or (sprite.x, sprite.y)
            sprite.seen = not sprite.over or shows_at(sprite.over, x, y)
        for beam in self._beams:
            seen = _beam_seen(beam)
            expired = bool(beam["key"]) and now - as_float(beam["since"]) > as_float(beam["seconds"])
            if seen != beam["seen"] or expired:
                beam["seen"], self._stale = seen, True
            if expired:
                beam["key"] = ""

    # -- drawing ------------------------------------------------------------------------------

    def _draw(self, now: float) -> None:
        gl = self._gl
        something = bool(self._things or self._pulses or self._beams)
        if something and not self._shown:
            metric = lib("user32").GetSystemMetrics
            left, top, width, height = (metric(i) for i in (76, 77, 78, 79))
            # One line short of the whole screen, so that Windows never mistakes it for a full-screen game.
            gl.place(left, top, width, height - 1)
            self._light = _backdrop_is_light()
        res, light = (float(gl.width), float(gl.height)), self._light
        left, top = float(gl.left), float(gl.top)
        gl.glClear(0x4000)
        if something:
            sprites = list(self._things.values())
            self._draw_light(sprites, res, light, left, top)
            self._draw_beams(now, res, light, left, top)
            self._draw_sprites(sprites, now, res, light, left, top)
        gl.present()
        self.frames += 1
        if something != self._shown:
            self._shown = something
            gl.set_shown(something)

    def _draw_light(self, sprites: list[Sprite], res: tuple[float, float], light: float, left: float, top: float) -> None:
        lit = [s for s in sprites if s.arrow and s.alpha > 0.05][: self._lights]
        if not lit:
            return
        gl = self._gl
        where, colors = array("f"), array("f")
        for s in lit:
            energy = (0.95 if s.path is not None else 0.6) * s.alpha
            where.extend((s.x - left, s.y - top, _LIGHT_RADIUS * self._scale, energy))
            colors.extend((*s.rgb, 1.0))
        boxes = array("f")
        for x, y, w, h in nearest_boxes(self._boxes, [(s.x, s.y) for s in lit], self._box_limit):
            boxes.extend((x + w / 2 - left, y + h / 2 - top, w / 2, h / 2))
        uniforms: dict[str, array[float] | None] = {"u_rects": boxes} if boxes else {}
        gl.glBindFramebuffer(0x8D40, self._light_target)
        gl.glViewport(0, 0, *_LIGHT_SIZE)
        gl.glClear(0x4000)
        self._pool.draw(
            u_res=res, u_light=light, u_lightCount=len(lit), u_rectCount=len(boxes) // 4,
            u_lightPos=where, u_lightCol=colors, **uniforms,
        )
        gl.glBindFramebuffer(0x8D40, 0)
        gl.glViewport(0, 0, gl.width, gl.height)
        gl.glBindTexture(0x0DE1, self._light_texture)
        self._copy.draw(u_tex=0)

    def _draw_beams(self, now: float, res: tuple[float, float], light: float, left: float, top: float) -> None:
        arcs, dots = array("f"), array("f")
        for beam in self._beams:
            if not beam["seen"]:
                continue
            passed, stays = now - as_float(beam["since"]), bool(beam["key"])
            age = min(passed, _PATH_REVEAL_S) / _PATH_REVEAL_S * 0.62 if stays else passed / as_float(beam["seconds"])
            fade = 0.72 if stays else min(1.0, (1.0 - age) * 4.0)
            start_pt, mid_pt, end_pt = _as_xy(beam["start"]), _as_xy(beam["middle"]), _as_xy(beam["end"])
            (x0, y0), (cx, cy), (x1, y1) = start_pt, mid_pt, end_pt
            rgb_raw = beam["rgb"]
            rgb_t = tuple(as_float(v) for v in rgb_raw) if isinstance(rgb_raw, (tuple, list)) else (1.0, 1.0, 1.0)
            arcs.extend((x0 - left, y0 - top, cx - left, cy - top, x1 - left, y1 - top))
            arcs.extend((0.35 if stays else 0.9, 0.0 if stays else 1.0, *rgb_t, fade, age))
            if not stays:
                x, y = along(start_pt, mid_pt, end_pt, ease(age))
                for radius, alpha in ((26.0, 0.35), (7.0, 1.0)):
                    dots.extend((x - left, y - top, radius * self._scale, -1.0, *rgb_t, alpha * fade))
        self._arcs.draw(arcs, u_res=res, u_light=light, u_time=now - self._opened)
        self._circles.draw(dots, u_res=res, u_light=light)

    def _draw_sprites(
        self, sprites: list[Sprite], now: float, res: tuple[float, float], light: float, left: float, top: float
    ) -> None:
        ribbons, circles, arrows, labels = array("f"), array("f"), array("f"), array("f")
        for x, y, rgb, radius, since in self._pulses:
            t = (now - since) / 0.6
            circles.extend((x - left, y - top, (6 + radius * (1 - (1 - t) ** 3)) * self._scale, 3.2 * (1 - t) + 0.6))
            circles.extend((*rgb, (1 - t) ** 1.5))
        for s in sprites:
            trail_segments(s, now, self._trail_s, ribbons, left, top)
        self._ribbons.draw(ribbons, u_res=res, u_light=light)
        self._circles.draw(circles, u_res=res, u_light=light)

        joined = liquid(sprites, now, self._split_s, self._reach)[: self._balls]
        if joined:
            balls, colors = array("f"), array("f")
            for s, weight in joined:
                balls.extend((s.x - left, s.y - top, 13.5 * self._scale, weight))
                colors.extend((*s.rgb, s.alpha))
            xs, ys, pad = balls[0::4], balls[1::4], 90.0 * self._scale
            box = (min(xs) - pad, min(ys) - pad, max(xs) + pad, max(ys) + pad)
            self._metal.draw(
                u_res=res, u_bbox=box, u_light=light, u_time=now - self._opened, u_count=len(joined),
                u_posRad=balls, u_col=colors,
            )
        for s in sprites:
            x, y = s.x - left, s.y - top
            if s.arrow and s.picture and ("picture", s.picture) in self._slots:
                u, v, w, h = self._slots["picture", s.picture]
                grown = 0.82 + 0.10 * min(1.0, (now - s.born) / 0.2)
                labels.extend((x - w * grown * 0.35, y - h * grown * 0.35, w * grown, h * grown))
                labels.extend((u / _ATLAS, v / _ATLAS, (u + w) / _ATLAS, (v + h) / _ATLAS, 0.94 * s.alpha))
        for s in sprites:
            x, y = s.x - left, s.y - top
            if s.arrow:
                speed = 0.0
                if len(s.trail) > 1 and s.path is not None:
                    speed = max(-1.0, min(1.0, (s.trail[-1][0] - s.trail[-2][0]) / 26.0))
                arrows.extend((x, y, 1.35 * self._scale, speed * 0.22, *s.rgb, s.alpha, 0.0))
                x, y = x + 19 * self._scale, y + 15 * self._scale
            u, v, w, h = self._text_slot(s.text, s.rgb)
            labels.extend((x, y, w, h, u / _ATLAS, v / _ATLAS, (u + w) / _ATLAS, (v + h) / _ATLAS, s.alpha))
        self._gl.glBindTexture(0x0DE1, self._atlas)
        self._labels.draw(labels, u_res=res, u_atlas=0)
        self._arrows.draw(arrows, u_res=res, u_light=light)

    # -- the texture that holds words and pictures ----------------------------------------------

    def _reserve(self, width: int, height: int) -> tuple[int, int]:
        x, y, row = self._shelf
        if x + width + 2 >= _ATLAS:
            x, y, row = 2, y + row + 2, 0
        if y + height + 2 >= _ATLAS:  # full: start again, and whatever is still needed is drawn anew
            self._slots.clear()
            x, y, row = 2, 2, 0
        self._shelf = [x + width + 2, y, max(row, height)]
        return x, y

    def _text_slot(self, text: str, rgb: Rgb) -> tuple[float, float, int, int]:
        key = (text, rgb)
        if key not in self._slots:
            color = (round(rgb[0] * 255), round(rgb[1] * 255), round(rgb[2] * 255))
            mask, width, height = text_mask(text, self._scale)
            pixels = paint_pill(mask, width, height, color, round(9 * self._scale))
            x, y = self._reserve(width, height)
            self._gl.patch_texture(self._atlas, x, y, width, height, pixels)
            self._slots[key] = (x, y, width, height)
        return self._slots[key]

    def _picture_slot(self, picture: dict[str, object]) -> None:
        key = ("picture", str(picture["id"]))
        if key not in self._slots:
            pw, ph = as_int(picture["width"]), as_int(picture["height"])
            raw_rgba = picture["rgba"]
            rgba = raw_rgba if isinstance(raw_rgba, (bytes, bytearray)) else b""
            x, y = self._reserve(pw, ph)
            self._gl.patch_texture(self._atlas, x, y, pw, ph, bytes(rgba))
            self._slots[key] = (x, y, pw, ph)


def _rgb(color: str) -> Rgb:
    r, g, b = parse_color(color)
    return r / 255, g / 255, b / 255


def _seed(key: str) -> int:
    return sum(key.encode())


def _backdrop_is_light() -> float:
    """1.0 when the screen is mostly bright, so that effects switch to dark ink as in the browser."""
    try:
        raw_rgb = capture(None, 64)["rgb"]
        rgb = raw_rgb if isinstance(raw_rgb, (bytes, bytearray)) else b""
    except (OSError, RuntimeError):
        return 0.0
    return 1.0 if sum(rgb) / max(1, len(rgb)) > 165 else 0.0


def text_mask(text: str, scale: float) -> tuple[bytes, int, int]:
    """Draw text white on black and return how much each pixel is covered, with room for a badge."""
    user32, gdi32 = lib("user32"), lib("gdi32")
    for fn in (gdi32.CreateCompatibleDC, gdi32.CreateDIBSection, gdi32.SelectObject, gdi32.CreateFontW):
        fn.restype = _VP
    gdi32.CreateCompatibleDC.argtypes = gdi32.DeleteDC.argtypes = gdi32.DeleteObject.argtypes = [_VP]
    gdi32.SelectObject.argtypes = [_VP, _VP]
    gdi32.CreateDIBSection.argtypes = [_VP, _VP, ctypes.c_uint, _VP, _VP, ctypes.c_uint32]
    gdi32.SetBkMode.argtypes = [_VP, ctypes.c_int]
    gdi32.SetTextColor.argtypes = [_VP, ctypes.c_uint32]
    gdi32.GetTextExtentPoint32W.argtypes = [_VP, ctypes.c_wchar_p, ctypes.c_int, _VP]
    user32.DrawTextW.argtypes = [_VP, ctypes.c_wchar_p, ctypes.c_int, _VP, ctypes.c_uint]
    units = len(text.encode("utf-16-le")) // 2
    dc = gdi32.CreateCompatibleDC(None)
    font = gdi32.CreateFontW(-round(12.5 * scale), 0, 0, 0, 700, 0, 0, 0, 1, 0, 0, 4, 0, "Segoe UI")  # grey edges
    old_font = gdi32.SelectObject(dc, font)
    extent = POINT()
    gdi32.GetTextExtentPoint32W(dc, text, units, ctypes.byref(extent))
    width, height = extent.x + round(18 * scale), round(22 * scale)
    bits = _VP()
    header = (ctypes.c_int32 * 11)(40, width, -height, 1 | (32 << 16), 0, 0, 0, 0, 0, 0, 0)
    bitmap = gdi32.CreateDIBSection(dc, header, 0, ctypes.byref(bits), None, 0)
    old_bitmap = gdi32.SelectObject(dc, bitmap)
    gdi32.SetBkMode(dc, 1)
    gdi32.SetTextColor(dc, 0xFFFFFF)
    box = (ctypes.c_long * 4)(0, 0, width, height)
    user32.DrawTextW(dc, text, units, box, 0x0001 | 0x0004 | 0x0020 | 0x0800)  # centred, one line, no prefix
    gdi32.GdiFlush()
    mask = ctypes.string_at(bits, width * height * 4)[1::4]
    gdi32.SelectObject(dc, old_bitmap)
    gdi32.SelectObject(dc, old_font)
    for item in (bitmap, font):
        gdi32.DeleteObject(item)
    gdi32.DeleteDC(dc)
    return mask, width, height


_shared: DesktopOverlay | None = None
_shared_lock = threading.Lock()


def shared_overlay() -> DesktopOverlay:
    """The one overlay of this process, started on first use, with effects where the display has them."""
    global _shared
    with _shared_lock:
        if _shared is not None and not _shared.failed:
            return _shared
        looks: tuple[type[DesktopOverlay], ...] = (GlowOverlay, DesktopOverlay) if _shared is None else (DesktopOverlay,)
        for number, look in enumerate(looks, start=1):
            overlay = look()
            try:
                overlay.start()
            except RuntimeError:
                if number == len(looks):
                    raise
                continue
            _shared = overlay
            break
        assert _shared is not None
        return _shared


def close_shared_overlay() -> None:
    global _shared
    with _shared_lock:
        overlay, _shared = _shared, None
    if overlay is not None:
        overlay.close()
