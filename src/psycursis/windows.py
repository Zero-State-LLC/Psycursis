"""Pure-stdlib multi-window layout solver and facing portal edge geometry."""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass


@dataclass(frozen=True)
class WindowBounds:
    """Screen-space bounds for an OS browser window."""

    left: int
    top: int
    width: int
    height: int
    window_state: str = "normal"

    def to_dict(self) -> dict[str, int | str]:
        return asdict(self)

    @property
    def right(self) -> int:
        return self.left + self.width

    @property
    def bottom(self) -> int:
        return self.top + self.height

    @property
    def cx(self) -> float:
        return self.left + self.width / 2.0

    @property
    def cy(self) -> float:
        return self.top + self.height / 2.0


def _coerce_bounds(raw: WindowBounds | dict[str, int | float | str]) -> WindowBounds:
    if isinstance(raw, WindowBounds):
        return raw
    return WindowBounds(
        left=int(raw.get("left", 0)),
        top=int(raw.get("top", 0)),
        width=max(1, int(raw.get("width", 1280))),
        height=max(1, int(raw.get("height", 720))),
        window_state=str(raw.get("window_state", "normal")),
    )


def compute_window_layout(
    count: int,
    layout: str = "grid",
    screen_width: int = 1920,
    screen_height: int = 1080,
    origin_x: int = 0,
    origin_y: int = 0,
    gap: int = 8,
) -> list[dict[str, int]]:
    """Compute crisp non-overlapping window bounds (except `cascade`) for `count` windows."""
    n = max(1, int(count))
    sw = max(320, int(screen_width))
    sh = max(240, int(screen_height))
    ox = int(origin_x)
    oy = int(origin_y)
    g = max(0, int(gap))
    mode = str(layout or "grid").strip().lower()

    if n == 1 and mode != "cascade":
        return [{"left": ox, "top": oy, "width": sw, "height": sh}]

    if mode == "split_h":
        w = max(120, (sw - g * (n - 1)) // n)
        return [
            {
                "left": ox + i * (w + g),
                "top": oy,
                "width": w if i < n - 1 else max(120, sw - i * (w + g)),
                "height": sh,
            }
            for i in range(n)
        ]

    if mode == "split_v":
        h = max(100, (sh - g * (n - 1)) // n)
        return [
            {
                "left": ox,
                "top": oy + i * (h + g),
                "width": sw,
                "height": h if i < n - 1 else max(100, sh - i * (h + g)),
            }
            for i in range(n)
        ]

    if mode == "focus_sidebar":
        main_w = max(240, int((sw - g) * 0.65))
        side_w = max(120, sw - main_w - g)
        side_n = max(1, n - 1)
        side_h = max(80, (sh - g * (side_n - 1)) // side_n)
        out: list[dict[str, int]] = [
            {"left": ox, "top": oy, "width": main_w, "height": sh}
        ]
        for i in range(n - 1):
            out.append(
                {
                    "left": ox + main_w + g,
                    "top": oy + i * (side_h + g),
                    "width": side_w,
                    "height": side_h if i < side_n - 1 else max(80, sh - i * (side_h + g)),
                }
            )
        return out

    if mode == "cascade":
        step = 36
        win_w = max(320, sw - step * min(n, 10))
        win_h = max(240, sh - step * min(n, 10))
        return [
            {
                "left": ox + (i % 10) * step,
                "top": oy + (i % 10) * step,
                "width": win_w,
                "height": win_h,
            }
            for i in range(n)
        ]

    # Balanced grid (default): 2->2x1, 4->2x2, 6->3x2, 9->3x3, 25->5x5
    cols = math.ceil(math.sqrt(n))
    rows = math.ceil(n / cols)
    cell_w = max(120, (sw - g * (cols - 1)) // cols)
    cell_h = max(100, (sh - g * (rows - 1)) // rows)
    out = []
    for i in range(n):
        r = i // cols
        c = i % cols
        left = ox + c * (cell_w + g)
        top = oy + r * (cell_h + g)
        # Expand final tile in last column/row to absorb rounding remainder.
        w = cell_w if c < cols - 1 else max(120, sw - c * (cell_w + g))
        h = cell_h if r < rows - 1 else max(100, sh - r * (cell_h + g))
        out.append({"left": left, "top": top, "width": w, "height": h})
    return out


def window_jet_velocity(
    src_bounds: WindowBounds | dict[str, int | float | str],
    dst_bounds: WindowBounds | dict[str, int | float | str],
    speed: float = 420.0,
) -> tuple[float, float]:
    """Velocity of a jet leaving one window toward another, from their positions on the screen."""
    sb = _coerce_bounds(src_bounds)
    db = _coerce_bounds(dst_bounds)
    dx, dy = db.cx - sb.cx, db.cy - sb.cy
    dist = math.hypot(dx, dy)
    # Stacked windows have no direction; match compute_facing_portal_points, which exits right.
    return (dx / dist * speed, dy / dist * speed) if dist else (speed, 0.0)


def compute_facing_portal_points(
    src_bounds: WindowBounds | dict[str, int | float | str],
    dst_bounds: WindowBounds | dict[str, int | float | str],
    inset_px: float = 34.0,
) -> tuple[tuple[float, float], tuple[float, float]]:
    """Compute local viewport coordinates for exit/entry wormholes facing across two windows."""
    sb = _coerce_bounds(src_bounds)
    db = _coerce_bounds(dst_bounds)
    dx = db.cx - sb.cx
    dy = db.cy - sb.cy
    pad_s_x = min(inset_px, sb.width * 0.25)
    pad_s_y = min(inset_px, sb.height * 0.25)
    pad_d_x = min(inset_px, db.width * 0.25)
    pad_d_y = min(inset_px, db.height * 0.25)

    if abs(dx) >= abs(dy):
        if dx >= 0:
            # Source on left, destination on right
            return (
                (round(sb.width - pad_s_x, 1), round(sb.height * 0.5, 1)),
                (round(pad_d_x, 1), round(db.height * 0.5, 1)),
            )
        # Source on right, destination on left
        return (
            (round(pad_s_x, 1), round(sb.height * 0.5, 1)),
            (round(db.width - pad_d_x, 1), round(db.height * 0.5, 1)),
        )

    if dy >= 0:
        # Source on top, destination on bottom
        return (
            (round(sb.width * 0.5, 1), round(sb.height - pad_s_y, 1)),
            (round(db.width * 0.5, 1), round(pad_d_y, 1)),
        )
    # Source on bottom, destination on top
    return (
        (round(sb.width * 0.5, 1), round(pad_s_y, 1)),
        (round(db.width * 0.5, 1), round(db.height - pad_d_y, 1)),
    )
