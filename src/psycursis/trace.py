"""Zero-dependency JSONL swarm trace recorder and replay summary helpers."""

from __future__ import annotations

import json
import time
from pathlib import Path

from .policy import redact_sensitive_data


class TraceRecorder:
    """Records redacted swarm actions, decisions, and QA events in memory and/or JSONL."""

    def __init__(self, max_memory_events: int = 500) -> None:
        self.max_memory_events = max(10, int(max_memory_events))
        self.recording: bool = False
        self.path: Path | None = None
        self.events: list[dict[str, object]] = []
        self.started_at: float | None = None

    def start(self, path: str | Path | None = None) -> dict[str, object]:
        self.recording = True
        self.started_at = time.time()
        self.events.clear()
        if path is not None:
            p = Path(path)
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text("", encoding="utf-8")
            self.path = p
        else:
            self.path = None
        return self.status()

    def stop(self) -> dict[str, object]:
        self.recording = False
        return self.status()

    def record(self, event_type: str, payload: dict[str, object]) -> dict[str, object] | None:
        if not self.recording:
            return None
        entry = {
            "ts": round(time.time(), 4),
            "type": event_type,
            "payload": redact_sensitive_data(payload),
        }
        self.events.append(entry)
        if len(self.events) > self.max_memory_events:
            self.events = self.events[-self.max_memory_events :]
        if self.path is not None:
            with self.path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(entry, separators=(",", ":")) + "\n")
        return entry

    def status(self) -> dict[str, object]:
        return {
            "recording": self.recording,
            "path": str(self.path) if self.path is not None else None,
            "event_count": len(self.events),
            "started_at": self.started_at,
        }

    def export_events(self, limit: int = 200) -> dict[str, object]:
        cap = max(1, int(limit))
        sliced = self.events[-cap:]
        return {
            "status": self.status(),
            "count": len(sliced),
            "events": sliced,
            "summary": build_replay_summary(sliced),
        }


def load_trace(path: str | Path) -> list[dict[str, object]]:
    """Read events back from a JSONL trace file."""
    p = Path(path)
    if not p.is_file():
        raise FileNotFoundError(f"Trace file not found: {p}")
    events: list[dict[str, object]] = []
    for line in p.read_text(encoding="utf-8").splitlines():
        raw = line.strip()
        if raw:
            events.append(json.loads(raw))
    return events


def build_replay_summary(events: list[dict[str, object]]) -> dict[str, object]:
    """Summarize a recorded trace into counts, cursor timelines, and escalations."""
    by_type: dict[str, int] = {}
    cursors: dict[str, int] = {}
    escalations = 0
    errors = 0
    for ev in events:
        etype = str(ev.get("type", "unknown"))
        by_type[etype] = by_type.get(etype, 0) + 1
        payload = ev.get("payload") or {}
        if isinstance(payload, dict):
            cid = payload.get("cursor_id")
            if isinstance(cid, str):
                cursors[cid] = cursors.get(cid, 0) + 1
            if payload.get("error") or payload.get("error_count", 0):
                errors += 1
            if payload.get("escalations"):
                escalations += int(payload["escalations"])
            elif payload.get("status") == "escalated":
                escalations += 1
    return {
        "total_events": len(events),
        "by_type": by_type,
        "cursor_actions": cursors,
        "escalations": escalations,
        "errors": errors,
    }
