"""Deterministic mock backend for tests, dry runs, and offline demos."""

from __future__ import annotations

import asyncio
import time
from typing import Any

from ..models import BackendTier, CursorSlot, DragSpec, TargetWindow
from .base import CursorBackend


class MockMultiCursorBackend(CursorBackend):
    """Records operations and concurrency metrics without requiring a live OS display."""

    name = BackendTier.MOCK.value

    def __init__(self, simulate_parallel_drag: bool = False, latency_ms: float = 2.0) -> None:
        self.simulate_parallel_drag = simulate_parallel_drag
        self.latency_ms = latency_ms
        self.events: list[dict[str, object]] = []
        self.sessions: dict[str, dict[str, object]] = {}
        self.active_pixel_ops = 0
        self.max_concurrent_pixel_ops = 0
        self.active_ax_ops = 0
        self.max_concurrent_ax_ops = 0

    def is_available(self) -> bool:
        return True

    def list_tools(self) -> set[str]:
        tools = {
            "move_cursor",
            "click",
            "drag",
            "scroll",
            "type_text",
            "get_window_state",
            "set_agent_cursor_badge",
        }
        if self.simulate_parallel_drag:
            tools.add("parallel_mouse_drag")
        return tools

    async def ensure_session(self, slot: CursorSlot) -> dict[str, object]:
        info = {
            "cursor_id": slot.cursor_id,
            "session": slot.session_name,
            "color": slot.color,
            "label": slot.label,
            "ready": True,
        }
        self.sessions[slot.cursor_id] = info
        return info

    async def _sleep(self) -> None:
        if self.latency_ms > 0:
            await asyncio.sleep(self.latency_ms / 1000.0)

    def _record(self, action: str, slot: CursorSlot, target: TargetWindow, **extra: Any) -> dict[str, object]:
        event = {
            "action": action,
            "cursor_id": slot.cursor_id,
            "session": slot.session_name,
            "window_key": target.window_key(),
            "ts": time.monotonic(),
            **extra,
        }
        self.events.append(event)
        return event

    async def move_cursor(
        self,
        slot: CursorSlot,
        target: TargetWindow,
        x: float,
        y: float,
        delivery_mode: str = "background",
    ) -> dict[str, object]:
        await self._sleep()
        return self._record("move", slot, target, x=x, y=y, delivery_mode=delivery_mode)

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
        is_ax = element_token is not None
        if is_ax:
            self.active_ax_ops += 1
            self.max_concurrent_ax_ops = max(self.max_concurrent_ax_ops, self.active_ax_ops)
        else:
            self.active_pixel_ops += 1
            self.max_concurrent_pixel_ops = max(self.max_concurrent_pixel_ops, self.active_pixel_ops)
        try:
            await self._sleep()
            return self._record(
                "click",
                slot,
                target,
                x=x,
                y=y,
                button=button,
                clicks=clicks,
                element_token=element_token,
                delivery_mode=delivery_mode,
            )
        finally:
            if is_ax:
                self.active_ax_ops -= 1
            else:
                self.active_pixel_ops -= 1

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
        self.active_pixel_ops += 1
        self.max_concurrent_pixel_ops = max(self.max_concurrent_pixel_ops, self.active_pixel_ops)
        try:
            await self._sleep()
            return self._record(
                "drag",
                slot,
                target,
                from_x=from_x,
                from_y=from_y,
                to_x=to_x,
                to_y=to_y,
                steps=steps,
                duration_ms=duration_ms,
                button=button,
                delivery_mode=delivery_mode,
            )
        finally:
            self.active_pixel_ops -= 1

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
        self.active_pixel_ops += 1
        self.max_concurrent_pixel_ops = max(self.max_concurrent_pixel_ops, self.active_pixel_ops)
        try:
            await self._sleep()
            return self._record("scroll", slot, target, x=x, y=y, dx=dx, dy=dy, delivery_mode=delivery_mode)
        finally:
            self.active_pixel_ops -= 1

    async def type_text(
        self,
        slot: CursorSlot,
        target: TargetWindow,
        text: str,
        element_token: str | None = None,
        delivery_mode: str = "background",
    ) -> dict[str, object]:
        await self._sleep()
        return self._record(
            "type_text",
            slot,
            target,
            text=text,
            element_token=element_token,
            delivery_mode=delivery_mode,
        )

    async def set_value(
        self,
        slot: CursorSlot,
        target: TargetWindow,
        element_token: str,
        value: str,
        delivery_mode: str = "background",
    ) -> dict[str, object]:
        await self._sleep()
        return self._record(
            "set_value",
            slot,
            target,
            element_token=element_token,
            value=value,
            delivery_mode=delivery_mode,
        )

    async def get_window_state(
        self,
        slot: CursorSlot,
        target: TargetWindow,
        include_screenshot: bool = False,
        tree_format: str = "elements",
        since: str | None = None,
    ) -> dict[str, object]:
        await self._sleep()
        return {
            "window": target.to_dict(),
            "session": slot.session_name,
            "snapshot_id": "s00000001" if since is None else "s00000002",
            "since": since,
            "tree_format": tree_format,
            "include_screenshot": include_screenshot,
            "elements": [
                {"token": "el_1", "role": "button", "label": "Submit"},
                {"token": "el_2", "role": "button", "label": "Cancel"},
            ],
        }

    async def parallel_drag(
        self,
        slots_and_drags: list[tuple[CursorSlot, DragSpec]],
        target: TargetWindow,
    ) -> dict[str, object]:
        if not self.simulate_parallel_drag:
            raise NotImplementedError("Mock backend parallel_drag disabled")
        await self._sleep()
        ev = {
            "action": "parallel_mouse_drag",
            "window_key": target.window_key(),
            "cursors": [slot.cursor_id for slot, _ in slots_and_drags],
            "count": len(slots_and_drags),
            "ts": time.monotonic(),
        }
        self.events.append(ev)
        return {"tier": BackendTier.LINUX_MPX.value, "execution_mode": "x11_mpx", **ev}
