"""Domain models for multi-cursor coordination."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from enum import Enum

from ._types import as_float, as_int


class BackendTier(str, Enum):
    """Execution backend tiers ordered by capability/abstraction."""

    CUA_DRIVER = "cua_driver"
    LINUX_MPX = "linux_mpx"
    WINDOWS_TOUCH = "windows_touch"
    LINUX_UINPUT_TOUCH = "linux_uinput_touch"
    CDP_BROWSER = "cdp_browser"
    NOCA_LITE = "noca_lite"
    WINDOWS_DESKTOP = "windows_desktop"
    MOCK = "mock"


class ConflictPolicy(str, Enum):
    """Policy for pixel-level actions targeting the same native window."""

    SWITCHED = "switched"
    PARALLEL = "parallel"
    SERIALIZE = "serialize"


@dataclass(frozen=True)
class TargetWindow:
    """Identifies a target desktop or browser/Electron window."""

    pid: int | None = None
    window_id: int | None = None
    app: str | None = None
    cdp_url: str | None = None

    def window_key(self) -> str:
        """Stable key for per-window locking and routing."""
        if self.pid is not None or self.window_id is not None:
            return f"win:{self.pid if self.pid is not None else '*'}:{self.window_id if self.window_id is not None else '*'}"
        if self.cdp_url:
            return f"cdp:{self.cdp_url}"
        if self.app:
            return f"app:{self.app}"
        return "desktop:primary"

    def to_cua_target(self) -> dict[str, object]:
        """Convert to the cua-driver `target` parameter shape."""
        if self.pid is not None:
            target: dict[str, object] = {"kind": "window", "pid": self.pid}
            if self.window_id is not None:
                target["window_id"] = self.window_id
            return target
        return {"kind": "desktop", "display_id": "primary"}

    def to_dict(self) -> dict[str, object]:
        return {
            "pid": self.pid,
            "window_id": self.window_id,
            "app": self.app,
            "cdp_url": self.cdp_url,
            "window_key": self.window_key(),
        }

    @classmethod
    def from_dict(cls, data: dict[str, object] | None) -> TargetWindow | None:
        if not data:
            return None
        return cls(
            pid=as_int(data["pid"]) if data.get("pid") is not None else None,
            window_id=as_int(data["window_id"]) if data.get("window_id") is not None else None,
            app=str(data["app"]) if data.get("app") is not None else None,
            cdp_url=str(data["cdp_url"]) if data.get("cdp_url") is not None else None,
        )


@dataclass(frozen=True)
class RegionBounds:
    """Axis-aligned rectangle for pane/region lease isolation."""

    x: float
    y: float
    width: float
    height: float

    def contains(self, px: float, py: float) -> bool:
        return self.x <= px <= (self.x + self.width) and self.y <= py <= (self.y + self.height)

    def overlaps(self, other: RegionBounds) -> bool:
        return not (
            (self.x + self.width) <= other.x
            or (other.x + other.width) <= self.x
            or (self.y + self.height) <= other.y
            or (other.y + other.height) <= self.y
        )

    def to_dict(self) -> dict[str, float]:
        return {
            "x": self.x,
            "y": self.y,
            "width": self.width,
            "height": self.height,
        }

    @classmethod
    def from_dict(cls, data: dict[str, object] | None) -> RegionBounds | None:
        if not data:
            return None
        return cls(
            x=as_float(data["x"]),
            y=as_float(data["y"]),
            width=as_float(data["width"]),
            height=as_float(data["height"]),
        )


@dataclass
class CursorLease:
    """Tracks ownership of a cursor, optional pane, optional region bounds, and TTL expiry."""

    cursor_id: str
    owner: str
    window_key: str
    pane: str | None = None
    bounds: RegionBounds | None = None
    acquired_at: float = 0.0
    expires_at: float | None = None
    target: TargetWindow | None = None

    def is_expired(self, now: float | None = None) -> bool:
        if self.expires_at is None:
            return False
        import time as _time

        current = _time.time() if now is None else now
        return current >= self.expires_at

    def to_dict(self) -> dict[str, object]:
        return {
            "cursor_id": self.cursor_id,
            "owner": self.owner,
            "window_key": self.window_key,
            "pane": self.pane,
            "bounds": self.bounds.to_dict() if self.bounds is not None else None,
            "acquired_at": self.acquired_at,
            "expires_at": self.expires_at,
        }


@dataclass
class CursorSlot:
    """State for one virtual cursor in the pool."""

    cursor_id: str
    index: int
    session_name: str
    color: str
    label: str
    x: float = 0.0
    y: float = 0.0
    button_down: str | None = None
    active_drag: bool = False
    pane: str | None = None
    owner: str | None = None
    cdp_target_id: str | None = None

    def to_dict(self) -> dict[str, object]:
        return asdict(self)


@dataclass(frozen=True)
class DragSpec:
    """One cursor's trajectory inside a parallel or single drag."""

    cursor_id: str
    from_x: float
    from_y: float
    to_x: float
    to_y: float
    steps: int = 12
    duration_ms: int = 250
    button: str = "left"

    def to_dict(self) -> dict[str, object]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, object]) -> DragSpec:
        return cls(
            cursor_id=str(data["cursor_id"]),
            from_x=as_float(data["from_x"]),
            from_y=as_float(data["from_y"]),
            to_x=as_float(data["to_x"]),
            to_y=as_float(data["to_y"]),
            steps=max(1, as_int(data.get("steps", 12))),
            duration_ms=max(0, as_int(data.get("duration_ms", 250))),
            button=str(data.get("button", "left")),
        )


@dataclass
class Capabilities:
    """Honest capability report for the current host and target."""

    os: str
    display_server: str
    max_cursors: int
    available_tiers: list[str]
    visual_multi_cursor: bool
    parallel_ax_actions: bool
    parallel_clicks: str
    parallel_drag_mode: str
    notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, object]:
        return asdict(self)


@dataclass(frozen=True)
class SwarmTuning:
    """Tunable speed, smoothness, safety, and caching parameters for Psycursis."""

    preset: str = "balanced"
    confidence_threshold: float = 0.65
    stuck_threshold: int = 3
    drag_steps: int = 12
    drag_duration_ms: int = 250
    move_steps: int = 1
    move_duration_ms: int = 0
    snapshot_ttl_ms: int = 100
    max_actions_per_cursor: int = 12
    max_elements_per_snapshot: int = 120
    wait_poll_ms: int = 120

    def to_dict(self) -> dict[str, object]:
        return asdict(self)

    def merged(self, overrides: dict[str, object]) -> SwarmTuning:
        return SwarmTuning(
            preset=str(overrides["preset"]) if overrides.get("preset") is not None else self.preset,
            confidence_threshold=as_float(overrides["confidence_threshold"]) if overrides.get("confidence_threshold") is not None else self.confidence_threshold,
            stuck_threshold=as_int(overrides["stuck_threshold"]) if overrides.get("stuck_threshold") is not None else self.stuck_threshold,
            drag_steps=as_int(overrides["drag_steps"]) if overrides.get("drag_steps") is not None else self.drag_steps,
            drag_duration_ms=as_int(overrides["drag_duration_ms"]) if overrides.get("drag_duration_ms") is not None else self.drag_duration_ms,
            move_steps=as_int(overrides["move_steps"]) if overrides.get("move_steps") is not None else self.move_steps,
            move_duration_ms=as_int(overrides["move_duration_ms"]) if overrides.get("move_duration_ms") is not None else self.move_duration_ms,
            snapshot_ttl_ms=as_int(overrides["snapshot_ttl_ms"]) if overrides.get("snapshot_ttl_ms") is not None else self.snapshot_ttl_ms,
            max_actions_per_cursor=as_int(overrides["max_actions_per_cursor"]) if overrides.get("max_actions_per_cursor") is not None else self.max_actions_per_cursor,
            max_elements_per_snapshot=as_int(overrides["max_elements_per_snapshot"]) if overrides.get("max_elements_per_snapshot") is not None else self.max_elements_per_snapshot,
            wait_poll_ms=as_int(overrides["wait_poll_ms"]) if overrides.get("wait_poll_ms") is not None else self.wait_poll_ms,
        )
