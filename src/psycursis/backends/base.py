"""Abstract base interface for cursor backends."""

from __future__ import annotations

from abc import ABC, abstractmethod

from ..models import CursorSlot, DragSpec, TargetWindow


class CursorBackend(ABC):
    """Unified interface for cursor/input backends."""

    name: str = "base"

    @abstractmethod
    def is_available(self) -> bool:
        """Return True if this backend can run on the current host."""

    async def start(self) -> None:
        """Initialize connections or subprocesses."""

    async def close(self) -> None:
        """Release resources, sessions, and subprocesses."""

    def list_tools(self) -> set[str]:
        """Return the set of upstream tool names advertised by this backend."""
        return set()

    async def ensure_session(self, slot: CursorSlot) -> dict[str, object]:
        """Prepare a persistent visual cursor/session for the slot."""
        return {"cursor_id": slot.cursor_id, "session": slot.session_name, "ready": True}

    @abstractmethod
    async def move_cursor(
        self,
        slot: CursorSlot,
        target: TargetWindow,
        x: float,
        y: float,
        delivery_mode: str = "background",
    ) -> dict[str, object]:
        """Move the virtual cursor to (x, y)."""

    @abstractmethod
    async def click(
        self,
        slot: CursorSlot,
        target: TargetWindow,
        x: float | None = None,
        y: float | None = None,
        button: str = "left",
        clicks: int = 1,
        element_token: str | None = None,
        delivery_mode: str = "background",
    ) -> dict[str, object]:
        """Perform a click via element token (AX) or pixel coordinates."""

    async def mouse_down(
        self,
        slot: CursorSlot,
        target: TargetWindow,
        x: float,
        y: float,
        button: str = "left",
        delivery_mode: str = "background",
    ) -> dict[str, object]:
        """Press a mouse button at (x, y)."""
        raise NotImplementedError(f"{self.name} does not implement mouse_down")

    async def mouse_up(
        self,
        slot: CursorSlot,
        target: TargetWindow,
        x: float,
        y: float,
        button: str = "left",
        delivery_mode: str = "background",
    ) -> dict[str, object]:
        """Release a mouse button at (x, y)."""
        raise NotImplementedError(f"{self.name} does not implement mouse_up")

    @abstractmethod
    async def drag(
        self,
        slot: CursorSlot,
        target: TargetWindow,
        from_x: float,
        from_y: float,
        to_x: float,
        to_y: float,
        steps: int = 12,
        duration_ms: int = 250,
        button: str = "left",
        delivery_mode: str = "background",
    ) -> dict[str, object]:
        """Drag a single cursor along a line segment."""

    @abstractmethod
    async def scroll(
        self,
        slot: CursorSlot,
        target: TargetWindow,
        x: float,
        y: float,
        dx: float = 0.0,
        dy: float = 0.0,
        delivery_mode: str = "background",
    ) -> dict[str, object]:
        """Scroll at (x, y)."""

    @abstractmethod
    async def type_text(
        self,
        slot: CursorSlot,
        target: TargetWindow,
        text: str,
        element_token: str | None = None,
        delivery_mode: str = "background",
    ) -> dict[str, object]:
        """Type text into the target window or element."""

    async def set_value(
        self,
        slot: CursorSlot,
        target: TargetWindow,
        element_token: str,
        value: str,
        delivery_mode: str = "background",
    ) -> dict[str, object]:
        """Set an accessibility element's value directly, falling back to type_text."""
        return await self.type_text(
            slot,
            target,
            value,
            element_token=element_token,
            delivery_mode=delivery_mode,
        )

    @abstractmethod
    async def get_window_state(
        self,
        slot: CursorSlot,
        target: TargetWindow,
        include_screenshot: bool = False,
        tree_format: str = "elements",
        since: str | None = None,
    ) -> dict[str, object]:
        """Snapshot a window's accessibility tree and optional screenshot."""

    async def parallel_drag(
        self,
        slots_and_drags: list[tuple[CursorSlot, DragSpec]],
        target: TargetWindow,
    ) -> dict[str, object]:
        """Execute multiple drag gestures simultaneously if supported."""
        raise NotImplementedError(f"{self.name} does not support native parallel_drag")
