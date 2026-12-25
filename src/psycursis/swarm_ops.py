"""Flagship v2.0 swarm primitives: Blackboard, ReflexCompiler, Human Co-Op Bubble, and Chaos Reproducer."""

from __future__ import annotations

import math
import time
from dataclasses import asdict, dataclass, field
from typing import Any

from .models import RegionBounds
from .policy import redact_sensitive_data


class SwarmBlackboard:
    """Shared redacted key-value blackboard for cursor-to-cursor relay pipelines."""

    def __init__(self, max_history: int = 200) -> None:
        self._store: dict[str, dict[str, object]] = {}
        self._history: list[dict[str, object]] = []
        self._max_history = max(20, int(max_history))

    def publish(self, key: str, value: Any, publisher: str = "system") -> dict[str, object]:
        safe_val = redact_sensitive_data(value)
        entry = {
            "key": str(key),
            "value": safe_val,
            "publisher": str(publisher),
            "ts": round(time.time(), 4),
        }
        self._store[str(key)] = entry
        self._history.append(entry)
        if len(self._history) > self._max_history:
            self._history = self._history[-self._max_history :]
        return entry

    def get(self, key: str, default: Any = None) -> Any:
        entry = self._store.get(str(key))
        return entry["value"] if entry is not None else default

    def snapshot(self) -> dict[str, object]:
        return {
            "keys": {k: v["value"] for k, v in self._store.items()},
            "entries": list(self._store.values()),
            "history_count": len(self._history),
        }

    def clear(self) -> None:
        self._store.clear()
        self._history.clear()


@dataclass
class CompiledReflex:
    """Compiled muscle-memory fast-path replayable with zero model calls."""

    name: str
    steps: list[dict[str, object]] = field(default_factory=list)
    compiled_at: float = 0.0
    hit_count: int = 0
    self_heals: int = 0

    def to_dict(self) -> dict[str, object]:
        return asdict(self)


class ReflexCompiler:
    """Compiles successful traces or explicit steps into self-healing reflexes."""

    def __init__(self) -> None:
        self._reflexes: dict[str, CompiledReflex] = {}

    def compile(self, name: str, events_or_steps: list[dict[str, object]]) -> CompiledReflex:
        compiled_steps: list[dict[str, object]] = []
        for item in events_or_steps:
            if not isinstance(item, dict):
                continue
            # Support both explicit action dicts and TraceRecorder event dicts.
            if "action" in item or ("type" in item and item.get("type") in {"click", "type", "move", "scroll", "drag"}):
                step = dict(item)
                step.setdefault("action", step.get("type"))
                compiled_steps.append(redact_sensitive_data(step))
                continue
            ev_type = str(item.get("type") or "")
            payload = item.get("payload")
            if ev_type in {"click", "type_text", "move"} and isinstance(payload, dict):
                action_name = "type" if ev_type == "type_text" else ev_type
                step = {"action": action_name, **payload}
                compiled_steps.append(redact_sensitive_data(step))

        reflex = CompiledReflex(
            name=str(name),
            steps=compiled_steps,
            compiled_at=time.time(),
        )
        self._reflexes[reflex.name] = reflex
        return reflex

    def get(self, name: str) -> CompiledReflex | None:
        return self._reflexes.get(str(name))

    def delete(self, name: str) -> bool:
        return self._reflexes.pop(str(name), None) is not None

    def list_reflexes(self) -> list[dict[str, object]]:
        return [r.to_dict() for r in self._reflexes.values()]


@dataclass
class HumanBubble:
    """Dynamic personal force-field around the human operator's real pointer."""

    x: float = 0.0
    y: float = 0.0
    radius: float = 110.0
    active: bool = False
    updated_at: float = 0.0

    def to_bounds(self) -> RegionBounds:
        return RegionBounds(
            x=self.x - self.radius,
            y=self.y - self.radius,
            width=self.radius * 2.0,
            height=self.radius * 2.0,
        )

    def to_dict(self) -> dict[str, object]:
        return {
            "x": self.x,
            "y": self.y,
            "radius": self.radius,
            "active": self.active,
            "updated_at": self.updated_at,
            "bounds": self.to_bounds().to_dict() if self.active else None,
        }


def deflect_point(
    x: float,
    y: float,
    bubble: HumanBubble,
    margin: float = 16.0,
) -> tuple[float, float]:
    """Deflect an AI cursor point outside the human's active co-op force-field bubble."""
    if not bubble.active:
        return x, y
    dx = x - bubble.x
    dy = y - bubble.y
    dist = math.hypot(dx, dy)
    safe_r = max(10.0, bubble.radius + margin)
    if dist >= safe_r:
        return x, y
    if dist < 1e-3:
        return round(bubble.x + safe_r, 2), round(bubble.y, 2)
    scale = safe_r / dist
    return round(bubble.x + dx * scale, 2), round(bubble.y + dy * scale, 2)


def build_chaos_reproducer(
    scenario_url: str | None,
    findings: dict[str, object],
) -> str:
    """Generate a self-contained runnable pytest regression test from Chaos Swarm findings."""
    url_lit = repr(scenario_url or "http://127.0.0.1:8789/obstacle_course.html")
    raw_err = findings.get("error_count", 0)
    err_count = int(raw_err) if isinstance(raw_err, (int, float, str)) else 0
    raw_layout = findings.get("layout_audit")
    layout = raw_layout if isinstance(raw_layout, dict) else {}
    raw_overlaps = layout.get("overlap_count", 0)
    overlaps = int(raw_overlaps) if isinstance(raw_overlaps, (int, float, str)) else 0
    raw_verdict = findings.get("jev_verdict")
    verdict = raw_verdict.get("verdict", "clean") if isinstance(raw_verdict, dict) else "clean"
    raw_obs = findings.get("observation")
    obs = raw_obs if isinstance(raw_obs, dict) else {}
    raw_net_errs = obs.get("network_errors")
    net_errs = len(raw_net_errs) if isinstance(raw_net_errs, list) else 0
    raw_con_errs = obs.get("console_errors")
    con_errs = len(raw_con_errs) if isinstance(raw_con_errs, list) else 0

    return (
        '"""Auto-generated Psycursis Chaos Swarm regression reproducer."""\n\n'
        "import asyncio\n\n"
        "from psycursis.backends.mock import MockMultiCursorBackend\n"
        "from psycursis.coordinator import MultiCursorCoordinator\n\n\n"
        "def test_chaos_swarm_reproducer() -> None:\n"
        f"    # Target: {url_lit}\n"
        f"    # Captured verdict={verdict!r} errors={err_count} net_errors={net_errs} "
        f"console_errors={con_errs} layout_overlaps={overlaps}\n"
        "    async def _run() -> None:\n"
        "        coord = MultiCursorCoordinator(primary_backend=MockMultiCursorBackend())\n"
        "        try:\n"
        "            await coord.init_pool(count=4)\n"
        "            res = await coord.qa_chaos_swarm(\n"
        f"                url={url_lit},\n"
        "                cursor_count=4,\n"
        "                duration_ms=250,\n"
        "            )\n"
        "            assert res['error_count'] == 0, res.get('anomalies')\n"
        "            assert res['layout_audit'].get('overlap_count', 0) == 0\n"
        "        finally:\n"
        "            await coord.close_pool()\n\n"
        "    asyncio.run(_run())\n"
    )
