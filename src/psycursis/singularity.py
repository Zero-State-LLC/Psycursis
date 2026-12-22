"""Psycursis v6.0.0 ("Singularity") Python primitives: SwarmMemory & Parallel DAG Planner."""

from __future__ import annotations

import json
import os
import time
from collections import deque
from pathlib import Path
from typing import Any

from .policy import redact_sensitive_data


class SwarmMemory:
    """Persistent atomic JSON episodic memory keyed by (domain, key)."""

    def __init__(self, storage_path: Path | str | None = None) -> None:
        self.storage_path = (
            Path(storage_path)
            if storage_path is not None
            else Path.home() / ".psycursis" / "memory.json"
        )
        self._data: dict[str, dict[str, dict[str, Any]]] = {}
        self._load()

    def _load(self) -> None:
        if not self.storage_path.is_file():
            self._data = {}
            return
        try:
            raw = json.loads(self.storage_path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                self._data = raw
        except Exception:
            self._data = {}

    def _save(self) -> None:
        self.storage_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.storage_path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(self._data, indent=2), encoding="utf-8")
        os.replace(tmp, self.storage_path)

    def record(
        self,
        domain: str,
        key: str,
        success: bool = True,
        latency_ms: float = 0.0,
        selector: str | None = None,
        note: str = "",
    ) -> dict[str, Any]:
        dom = str(redact_sensitive_data(domain or "default"))[:120]
        k = str(redact_sensitive_data(key or "action"))[:120]
        bucket = self._data.setdefault(dom, {})
        entry = bucket.get(k) or {
            "domain": dom,
            "key": k,
            "attempts": 0,
            "successes": 0,
            "success_rate": 0.0,
            "avg_latency_ms": 0.0,
            "best_selector": None,
            "notes": [],
            "updated_at": 0.0,
        }
        prev_att = int(entry["attempts"])
        entry["attempts"] = prev_att + 1
        if success:
            entry["successes"] = int(entry["successes"]) + 1
        entry["success_rate"] = round(entry["successes"] / max(1, entry["attempts"]), 4)
        lat = max(0.0, float(latency_ms))
        entry["avg_latency_ms"] = round(
            ((float(entry["avg_latency_ms"]) * prev_att) + lat) / entry["attempts"], 2
        )
        if selector and success:
            entry["best_selector"] = str(redact_sensitive_data(selector))[:120]
        if note:
            notes = list(entry.get("notes") or [])
            notes.append(str(redact_sensitive_data(note))[:160])
            entry["notes"] = notes[-5:]
        entry["updated_at"] = round(time.time(), 4)
        bucket[k] = entry
        self._save()
        return dict(entry)

    def query(self, domain: str, key: str | None = None) -> dict[str, Any]:
        bucket = self._data.get(str(domain), {})
        if key is not None:
            item = bucket.get(str(key))
            return {"domain": domain, "key": key, "found": item is not None, "entry": item}
        return {"domain": domain, "count": len(bucket), "entries": dict(bucket)}

    def list_domains(self) -> list[dict[str, Any]]:
        return [
            {
                "domain": dom,
                "keys": len(entries),
                "total_attempts": sum(int(e.get("attempts", 0)) for e in entries.values()),
            }
            for dom, entries in sorted(self._data.items())
        ]

    def snapshot(self) -> dict[str, Any]:
        return {
            "storage_path": str(self.storage_path),
            "domain_count": len(self._data),
            "domains": self.list_domains(),
            "data": self._data,
        }

    def clear(self, domain: str | None = None) -> dict[str, Any]:
        if domain is not None:
            removed = self._data.pop(str(domain), None) is not None
            self._save()
            return {"cleared": removed, "domain": domain}
        self._data.clear()
        self._save()
        return {"cleared": True, "domain": None}


def plan_dag_waves(nodes: list[dict[str, Any]]) -> list[list[dict[str, Any]]]:
    """Group DAG nodes into parallel topological execution waves (Kahn's algorithm)."""
    if not nodes:
        return []
    by_id: dict[str, dict[str, Any]] = {}
    deps_map: dict[str, list[str]] = {}
    for idx, raw in enumerate(nodes):
        if not isinstance(raw, dict):
            continue
        nid = str(raw.get("id") or f"n{idx + 1}")
        if nid in by_id:
            raise ValueError(f"Duplicate DAG node id: {nid!r}")
        by_id[nid] = {**raw, "id": nid}
        raw_deps = raw.get("depends_on") or raw.get("deps") or []
        deps_map[nid] = [str(d) for d in raw_deps]

    indegree: dict[str, int] = {nid: 0 for nid in by_id}
    children: dict[str, list[str]] = {nid: [] for nid in by_id}
    for nid, deps in deps_map.items():
        for dep in deps:
            if dep not in by_id:
                raise ValueError(f"DAG node {nid!r} depends on unknown node {dep!r}")
            children[dep].append(nid)
            indegree[nid] += 1

    ready = deque([nid for nid, deg in indegree.items() if deg == 0])
    waves: list[list[dict[str, Any]]] = []
    visited = 0
    while ready:
        wave_ids = list(ready)
        ready.clear()
        wave_nodes = [by_id[nid] for nid in wave_ids]
        waves.append(wave_nodes)
        for nid in wave_ids:
            visited += 1
            for ch in children[nid]:
                indegree[ch] -= 1
                if indegree[ch] == 0:
                    ready.append(ch)
    if visited != len(by_id):
        raise ValueError("Cycle detected in swarm DAG")
    return waves


def dag_to_sketch(
    title: str,
    waves: list[list[dict[str, Any]]],
    results: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Convert layered DAG waves into a CognitiveSketchBoard diagram payload."""
    res_map = results or {}
    num_waves = max(1, len(waves))
    sk_nodes: list[dict[str, Any]] = []
    sk_edges: list[dict[str, Any]] = []
    colors = ["#22d3ee", "#38bdf8", "#a78bfa", "#10b981", "#fbbf24"]
    for wi, wave in enumerate(waves):
        y = 0.18 + (wi / max(1, num_waves - 1)) * 0.64 if num_waves > 1 else 0.5
        nw = max(1, len(wave))
        for ni, node in enumerate(wave):
            x = (ni + 1) / (nw + 1)
            nid = str(node["id"])
            st = res_map.get(nid, {})
            ok = st.get("ok", True)
            sk_nodes.append(
                {
                    "id": nid,
                    "label": str(node.get("label") or node.get("goal") or nid)[:28],
                    "x": round(x, 3),
                    "y": round(y, 3),
                    "kind": "dag",
                    "color": "#f43f5e" if not ok else colors[wi % len(colors)],
                }
            )
            for dep in (node.get("depends_on") or node.get("deps") or []):
                sk_edges.append(
                    {
                        "from": str(dep),
                        "to": nid,
                        "label": f"W{wi + 1}",
                        "color": "#10b981" if ok else "#f43f5e",
                        "fault": not ok,
                    }
                )
    return {
        "title": title,
        "nodes": sk_nodes,
        "edges": sk_edges,
        "callouts": [{"x": 0.5, "y": 0.90, "text": f"{len(waves)} parallel waves", "color": "#67e8f9"}],
    }
