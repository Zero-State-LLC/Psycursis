"""Psycursis v4.0.0 ("Orbital") core primitives.

Zero third-party dependencies:
- EventBus: real-time pub/sub telemetry bus feeding the `/events` SSE Swarmsight stream.
- CognitiveSketchBoard: live architecture/diagram whiteboard surface for `blackboard_sketch`.
- StateCheckpointStore: in-memory browser state save-scumming snapshots.
- PlaybookStore: persistent JSON parameterized reflexes on disk (`~/.psycursis/playbooks`).
- FrictionHeatmap: spatial cursor click/hesitation/ESC density tracker.
- compute_matrix_diff: differential reality comparator for `swarm_matrix`.
"""

from __future__ import annotations

import asyncio
import logging
import re
import time
from pathlib import Path

from ._types import as_dict, as_float, as_int, as_list
from .policy import redact_sensitive_data
from .storage import atomic_write_json, read_json_safe

logger = logging.getLogger(__name__)

_SAFE_NAME_RE = re.compile(r"^[a-zA-Z0-9_-]{1,64}$")
_PLACEHOLDER_RE = re.compile(r"\{([a-zA-Z0-9_]+)\}")


def _clamp01(val: object, default: float = 0.5) -> float:
    if not isinstance(val, (int, float, str, bytes, bytearray)):
        num = default
    else:
        try:
            num = float(val)
        except (TypeError, ValueError):
            num = default
    return round(max(0.04, min(0.96, num)), 4)


class EventBus:
    """In-memory asyncio pub/sub bus with rolling redacted history for the Swarmsight SSE stream."""

    def __init__(self, max_history: int = 120) -> None:
        self._max_history = max(10, int(max_history))
        self._seq = 0
        self._history: list[dict[str, object]] = []
        self._subscribers: set[asyncio.Queue[dict[str, object]]] = set()

    @property
    def subscriber_count(self) -> int:
        return len(self._subscribers)

    def publish(self, event_type: str, data: dict[str, object] | None = None) -> dict[str, object]:
        self._seq += 1
        event = {
            "seq": self._seq,
            "type": str(event_type),
            "ts": round(time.time(), 4),
            "data": redact_sensitive_data(data if isinstance(data, dict) else {}),
        }
        self._history.append(event)
        if len(self._history) > self._max_history:
            self._history = self._history[-self._max_history :]
        for q in list(self._subscribers):
            if q.full():
                try:
                    q.get_nowait()
                except asyncio.QueueEmpty as exc:
                    logger.debug("EventBus subscriber queue already empty: %s", exc)
            try:
                q.put_nowait(event)
            except asyncio.QueueFull as exc:
                logger.debug("EventBus subscriber queue full, dropping event: %s", exc)
        return event

    def subscribe(self, maxsize: int = 64) -> asyncio.Queue[dict[str, object]]:
        q: asyncio.Queue[dict[str, object]] = asyncio.Queue(maxsize=max(8, int(maxsize)))
        self._subscribers.add(q)
        return q

    def unsubscribe(self, q: asyncio.Queue[dict[str, object]]) -> None:
        self._subscribers.discard(q)

    def recent(self, limit: int = 40) -> list[dict[str, object]]:
        n = max(1, int(limit))
        return list(self._history[-n:])


class CognitiveSketchBoard:
    """Structured AI thinking whiteboard storing nodes, edges, and callouts."""

    def __init__(self, max_history: int = 30) -> None:
        self._max_history = max(5, int(max_history))
        self._revision = 0
        self._current: dict[str, object] = {
            "title": "",
            "nodes": [],
            "edges": [],
            "callouts": [],
            "updated_at": 0.0,
            "revision": 0,
        }
        self._history: list[dict[str, object]] = []

    def sketch(
        self,
        title: str,
        nodes: list[dict[str, object]],
        edges: list[dict[str, object]] | None = None,
        callouts: list[dict[str, object]] | None = None,
    ) -> dict[str, object]:
        safe_nodes: list[dict[str, object]] = []
        for idx, node in enumerate(nodes or []):
            if not isinstance(node, dict):
                continue
            safe_nodes.append(
                {
                    "id": str(node.get("id") or f"n{idx + 1}"),
                    "label": str(redact_sensitive_data(node.get("label", f"Node {idx + 1}")))[:48],
                    "x": _clamp01(node.get("x"), (idx + 1) / (max(len(nodes), 1) + 1)),
                    "y": _clamp01(node.get("y"), 0.5),
                    "kind": str(node.get("kind") or "service")[:24],
                    "color": str(node.get("color") or "#22d3ee")[:24],
                }
            )
        safe_edges: list[dict[str, object]] = []
        for edge in edges or []:
            if not isinstance(edge, dict):
                continue
            src = str(edge.get("from") or edge.get("source") or "")
            dst = str(edge.get("to") or edge.get("target") or "")
            if not src or not dst:
                continue
            safe_edges.append(
                {
                    "from": src,
                    "to": dst,
                    "label": str(redact_sensitive_data(edge.get("label", "")))[:32],
                    "color": str(edge.get("color") or "#38bdf8")[:24],
                    "fault": bool(edge.get("fault", False)),
                }
            )
        safe_callouts: list[dict[str, object]] = []
        for callout in callouts or []:
            if not isinstance(callout, dict):
                continue
            safe_callouts.append(
                {
                    "x": _clamp01(callout.get("x"), 0.5),
                    "y": _clamp01(callout.get("y"), 0.5),
                    "text": str(redact_sensitive_data(callout.get("text", "")))[:64],
                    "color": str(callout.get("color") or "#f59e0b")[:24],
                }
            )
        self._revision += 1
        snap = {
            "title": str(redact_sensitive_data(title or "Untitled Sketch"))[:80],
            "nodes": safe_nodes,
            "edges": safe_edges,
            "callouts": safe_callouts,
            "updated_at": round(time.time(), 4),
            "revision": self._revision,
        }
        self._current = snap
        self._history.append(snap)
        if len(self._history) > self._max_history:
            self._history = self._history[-self._max_history :]
        return dict(snap)

    def clear(self) -> dict[str, object]:
        self._revision += 1
        self._current = {
            "title": "",
            "nodes": [],
            "edges": [],
            "callouts": [],
            "updated_at": round(time.time(), 4),
            "revision": self._revision,
        }
        return dict(self._current)

    def snapshot(self) -> dict[str, object]:
        return {
            **self._current,
            "history_count": len(self._history),
        }


class StateCheckpointStore:
    """In-memory named browser state snapshots for save-scumming & fork cloning."""

    def __init__(self, max_checkpoints: int = 40) -> None:
        self._max = max(5, int(max_checkpoints))
        self._store: dict[str, dict[str, object]] = {}

    def save(self, name: str, state: dict[str, object]) -> dict[str, object]:
        key = str(name).strip()
        if not key:
            raise ValueError("checkpoint name must be non-empty")
        raw_ck, raw_ls, raw_ss, raw_sc, raw_fm = (
            state.get("cookies"), state.get("local_storage"), state.get("session_storage"),
            state.get("scroll"), state.get("forms"),
        )
        entry: dict[str, object] = {
            "name": key,
            "url": str(state.get("url") or ""),
            "title": str(state.get("title") or ""),
            "cookies": list(raw_ck) if isinstance(raw_ck, list) else [],
            "local_storage": dict(raw_ls) if isinstance(raw_ls, dict) else {},
            "session_storage": dict(raw_ss) if isinstance(raw_ss, dict) else {},
            "scroll": dict(raw_sc) if isinstance(raw_sc, dict) else {"x": 0, "y": 0},
            "forms": list(raw_fm) if isinstance(raw_fm, list) else [],
            "created_at": round(time.time(), 4),
        }
        if key not in self._store and len(self._store) >= self._max:
            oldest_key = next(iter(self._store))
            self._store.pop(oldest_key, None)
        self._store[key] = entry
        return self._summary(entry)

    def get(self, name: str) -> dict[str, object] | None:
        entry = self._store.get(str(name))
        return dict(entry) if entry is not None else None

    def delete(self, name: str) -> bool:
        return self._store.pop(str(name), None) is not None

    @staticmethod
    def _summary(entry: dict[str, object]) -> dict[str, object]:
        return {
            "name": entry["name"],
            "url": entry["url"],
            "title": entry["title"],
            "cookie_count": len(as_list(entry["cookies"])),
            "local_storage_keys": sorted(str(k) for k in as_dict(entry["local_storage"]).keys()),
            "session_storage_keys": sorted(str(k) for k in as_dict(entry["session_storage"]).keys()),
            "form_field_count": len(as_list(entry["forms"])),
            "scroll": entry["scroll"],
            "created_at": entry["created_at"],
        }

    def list_checkpoints(self) -> list[dict[str, object]]:
        return [self._summary(e) for e in self._store.values()]


class PlaybookStore:
    """Persistent JSON store for parameterized self-healing swarm playbooks."""

    def __init__(self, storage_dir: Path | str | None = None) -> None:
        self.storage_dir = (
            Path(storage_dir)
            if storage_dir is not None
            else Path.home() / ".psycursis" / "playbooks"
        )

    @staticmethod
    def _safe_name(name: str) -> str:
        cleaned = str(name or "").strip()
        if not _SAFE_NAME_RE.match(cleaned):
            raise ValueError(
                f"Invalid playbook name {name!r}: must match ^[a-zA-Z0-9_-]{{1,64}}$"
            )
        return cleaned

    def _path_for(self, name: str) -> Path:
        return self.storage_dir / f"{self._safe_name(name)}.json"

    def save(
        self,
        name: str,
        steps: list[dict[str, object]],
        description: str = "",
        params_schema: dict[str, object] | None = None,
    ) -> dict[str, object]:
        safe_name = self._safe_name(name)
        self.storage_dir.mkdir(parents=True, exist_ok=True)
        payload = {
            "name": safe_name,
            "description": str(redact_sensitive_data(description or ""))[:240],
            "params_schema": redact_sensitive_data(params_schema or {}),
            "steps": redact_sensitive_data(list(steps or [])),
            "updated_at": round(time.time(), 4),
        }
        target = self._path_for(safe_name)
        atomic_write_json(target, payload)
        return payload

    def load(self, name: str) -> dict[str, object] | None:
        path = self._path_for(name)
        data = read_json_safe(path, default=None)
        return data if isinstance(data, dict) else None

    def delete(self, name: str) -> bool:
        path = self._path_for(name)
        if not path.is_file():
            return False
        path.unlink()
        return True

    def list_playbooks(self) -> list[dict[str, object]]:
        if not self.storage_dir.is_dir():
            return []
        items: list[dict[str, object]] = []
        for path in sorted(self.storage_dir.glob("*.json")):
            data = read_json_safe(path, default=None)
            if isinstance(data, dict):
                items.append(
                    {
                        "name": str(data.get("name") or path.stem),
                        "description": str(data.get("description") or ""),
                        "step_count": len(data.get("steps") or []),
                        "params_schema": data.get("params_schema") or {},
                        "updated_at": data.get("updated_at", 0.0),
                    }
                )
        return items

    @classmethod
    def _substitute(cls, value: object, params: dict[str, object]) -> object:
        if isinstance(value, str):
            def _repl(match: re.Match[str]) -> str:
                key = match.group(1)
                return str(params[key]) if key in params else match.group(0)

            return _PLACEHOLDER_RE.sub(_repl, value)
        if isinstance(value, list):
            return [cls._substitute(v, params) for v in value]
        if isinstance(value, dict):
            return {k: cls._substitute(v, params) for k, v in value.items()}
        return value

    @classmethod
    def render_steps(
        cls, steps: list[dict[str, object]], params: dict[str, object] | None = None
    ) -> list[dict[str, object]]:
        if not params:
            return [dict(s) for s in steps]
        return [as_dict(cls._substitute(dict(s), params)) for s in steps]


class FrictionHeatmap:
    """Spatial cursor friction/click/ESC density tracker."""

    def __init__(self, max_points: int = 400) -> None:
        self._max_points = max(20, int(max_points))
        self._points: list[dict[str, object]] = []

    def record(
        self,
        x: float,
        y: float,
        weight: float = 1.0,
        kind: str = "click",
        cursor_id: str | None = None,
    ) -> None:
        self._points.append(
            {
                "x": round(float(x), 1),
                "y": round(float(y), 1),
                "weight": round(max(0.1, float(weight)), 2),
                "kind": str(kind),
                "cursor_id": str(cursor_id) if cursor_id else None,
                "ts": round(time.time(), 4),
            }
        )
        if len(self._points) > self._max_points:
            self._points = self._points[-self._max_points :]

    def snapshot(self, cell_size: int = 80) -> dict[str, object]:
        cs = max(20, int(cell_size))
        buckets: dict[tuple[int, int], dict[str, object]] = {}
        for pt in self._points:
            cx = int(as_float(pt["x"]) // cs)
            cy = int(as_float(pt["y"]) // cs)
            key = (cx, cy)
            b = buckets.get(key)
            if b is None:
                kinds: dict[str, int] = {}
                b = {
                    "x": round((cx + 0.5) * cs, 1),
                    "y": round((cy + 0.5) * cs, 1),
                    "weight": 0.0,
                    "count": 0,
                    "kinds": kinds,
                }
                buckets[key] = b
            b["weight"] = round(as_float(b["weight"]) + as_float(pt["weight"]), 2)
            b["count"] = as_int(b["count"]) + 1
            k = str(pt["kind"])
            b_kinds = as_dict(b["kinds"])
            b_kinds[k] = as_int(b_kinds.get(k, 0)) + 1

        hotspots = sorted(buckets.values(), key=lambda h: as_float(h["weight"]), reverse=True)[:16]
        return {
            "total_points": len(self._points),
            "hotspots": hotspots,
            "points": list(self._points[-80:]),
        }

    def clear(self) -> None:
        self._points.clear()


def compute_matrix_diff(results: list[dict[str, object]]) -> dict[str, object]:
    """Compare parallel reality outcomes against `results[0]` baseline."""
    if not results:
        return {
            "verdict": "consistent",
            "baseline": None,
            "reality_count": 0,
            "divergence_count": 0,
            "divergences": [],
            "realities": [],
        }
    base = results[0]
    base_label = str(base.get("label") or "baseline")
    divergences: list[dict[str, object]] = []
    for item in results[1:]:
        label = str(item.get("label") or "reality")
        if bool(item.get("ok", True)) != bool(base.get("ok", True)):
            divergences.append(
                {
                    "kind": "status_mismatch",
                    "reality": label,
                    "baseline": base.get("ok"),
                    "actual": item.get("ok"),
                }
            )
        if as_int(item.get("layout_overlaps", 0) or 0) != as_int(base.get("layout_overlaps", 0) or 0):
            divergences.append(
                {
                    "kind": "layout_divergence",
                    "reality": label,
                    "baseline": as_int(base.get("layout_overlaps", 0) or 0),
                    "actual": as_int(item.get("layout_overlaps", 0) or 0),
                }
            )
        if as_int(item.get("a11y_issues", 0) or 0) != as_int(base.get("a11y_issues", 0) or 0):
            divergences.append(
                {
                    "kind": "a11y_divergence",
                    "reality": label,
                    "baseline": as_int(base.get("a11y_issues", 0) or 0),
                    "actual": as_int(item.get("a11y_issues", 0) or 0),
                }
            )
        if as_int(item.get("network_errors", 0) or 0) != as_int(base.get("network_errors", 0) or 0):
            divergences.append(
                {
                    "kind": "network_error_delta",
                    "reality": label,
                    "baseline": as_int(base.get("network_errors", 0) or 0),
                    "actual": as_int(item.get("network_errors", 0) or 0),
                }
            )
        if as_int(item.get("console_errors", 0) or 0) != as_int(base.get("console_errors", 0) or 0):
            divergences.append(
                {
                    "kind": "console_error_delta",
                    "reality": label,
                    "baseline": as_int(base.get("console_errors", 0) or 0),
                    "actual": as_int(item.get("console_errors", 0) or 0),
                }
            )
        if (
            base.get("extract_hash")
            and item.get("extract_hash")
            and base.get("extract_hash") != item.get("extract_hash")
        ):
            divergences.append(
                {
                    "kind": "content_drift",
                    "reality": label,
                    "baseline": base.get("extract_hash"),
                    "actual": item.get("extract_hash"),
                }
            )
        if item.get("ssim") is not None and as_float(item["ssim"]) < 0.92:
            divergences.append(
                {
                    "kind": "visual_ssim_drift",
                    "reality": label,
                    "baseline": 1.0,
                    "actual": as_float(item["ssim"]),
                    "dhash_dist": item.get("dhash_dist"),
                    "changed_bbox": item.get("changed_bbox"),
                }
            )
    return {
        "verdict": "diverged" if divergences else "consistent",
        "baseline": base_label,
        "reality_count": len(results),
        "divergence_count": len(divergences),
        "divergences": divergences,
        "realities": results,
    }
