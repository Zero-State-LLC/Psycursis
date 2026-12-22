"""Typed cross-boundary wormhole hub for cursor, window, and multi-machine transfers."""

from __future__ import annotations

import json
import time
from collections import deque
from typing import Any

from .policy import redact_sensitive_data

_SENSITIVE_STORAGE_KEYS = ("token", "secret", "password", "auth", "cookie", "session", "jwt", "key")


def _safe_byte_len(value: Any) -> int:
    try:
        return len(json.dumps(value, default=str).encode("utf-8"))
    except Exception:
        return len(str(value).encode("utf-8", errors="replace"))


def _is_sensitive_key(name: str) -> bool:
    low = str(name).lower()
    return any(tok in low for tok in _SENSITIVE_STORAGE_KEYS)


def sanitize_session_summary(session_payload: Any) -> dict[str, Any]:
    """Return a redacted summary of a session payload without exposing raw cookie/token values."""
    if not isinstance(session_payload, dict):
        return {"type": type(session_payload).__name__, "cookies": 0, "local_storage_keys": [], "session_storage_keys": []}
    cookies = session_payload.get("cookies")
    cookie_list = cookies if isinstance(cookies, list) else []
    cookie_names = [str(c.get("name", "?")) for c in cookie_list if isinstance(c, dict)]
    local_st = session_payload.get("local_storage")
    local_keys = sorted(str(k) for k in local_st.keys()) if isinstance(local_st, dict) else []
    sess_st = session_payload.get("session_storage")
    sess_keys = sorted(str(k) for k in sess_st.keys()) if isinstance(sess_st, dict) else []
    return {
        "origin": str(session_payload.get("origin") or ""),
        "cookies": len(cookie_names),
        "cookie_names": cookie_names[:20],
        "local_storage_keys": local_keys[:30],
        "session_storage_keys": sess_keys[:30],
        "local_storage_count": len(local_keys),
        "session_storage_count": len(sess_keys),
    }


def redact_wormhole_preview(value: Any, payload_type: str) -> Any:
    """Produce a safe redacted representation for traces, SSE events, and MCP telemetry."""
    if payload_type == "session":
        return sanitize_session_summary(value)
    if payload_type == "form_map" and isinstance(value, dict):
        return {
            str(k): ("<redacted>" if _is_sensitive_key(str(k)) else redact_sensitive_data(v))
            for k, v in value.items()
        }
    return redact_sensitive_data(value)


class WormholeHub:
    """Manages typed wormhole channels connecting cursors, OS windows, and fleet nodes."""

    def __init__(self, max_queue_per_channel: int = 256) -> None:
        self._max_queue = max(8, int(max_queue_per_channel))
        self._channels: dict[str, dict[str, Any]] = {}
        self._queues: dict[str, deque[dict[str, Any]]] = {}
        self._packets_transferred: int = 0
        self._bytes_transferred: int = 0

    def open_channel(
        self,
        channel_id: str,
        source: str = "",
        dest: str = "",
        payload_type: str = "auto",
        metadata: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        cid = str(channel_id).strip()
        if not cid:
            raise ValueError("channel_id must be non-empty")
        now = time.time()
        existing = self._channels.get(cid)
        if existing is None:
            existing = {
                "channel_id": cid,
                "source": str(source),
                "dest": str(dest),
                "payload_type": str(payload_type or "auto"),
                "metadata": dict(redact_sensitive_data(metadata)) if isinstance(metadata, dict) else {},
                "created_at": now,
                "updated_at": now,
                "packets": 0,
                "bytes": 0,
            }
            self._channels[cid] = existing
            self._queues[cid] = deque(maxlen=self._max_queue)
        else:
            if source:
                existing["source"] = str(source)
            if dest:
                existing["dest"] = str(dest)
            if payload_type and payload_type != "auto":
                existing["payload_type"] = str(payload_type)
            existing["updated_at"] = now
        return {**existing, "queued": len(self._queues[cid])}

    def push(
        self,
        channel_id: str,
        key: str,
        value: Any,
        payload_type: str = "auto",
        source: str = "",
        dest: str = "",
        dest_node: str | None = None,
    ) -> dict[str, Any]:
        ch = self.open_channel(channel_id, source=source, dest=dest, payload_type=payload_type)
        cid = ch["channel_id"]
        inferred = str(payload_type or "auto")
        if inferred == "auto":
            if isinstance(value, dict) and ("cookies" in value or "local_storage" in value):
                inferred = "session"
            elif isinstance(value, dict):
                inferred = "json"
            else:
                inferred = "text"

        nbytes = _safe_byte_len(value)
        preview = redact_wormhole_preview(value, inferred)
        packet = {
            "seq": self._packets_transferred + 1,
            "channel_id": cid,
            "key": str(key),
            "payload_type": inferred,
            "source": str(source),
            "dest": str(dest),
            "dest_node": str(dest_node) if dest_node else None,
            "value": value,
            "preview": preview,
            "bytes": nbytes,
            "ts": time.time(),
        }
        self._queues[cid].append(packet)
        self._packets_transferred += 1
        self._bytes_transferred += nbytes
        meta = self._channels[cid]
        meta["packets"] = int(meta["packets"]) + 1
        meta["bytes"] = int(meta["bytes"]) + nbytes
        meta["updated_at"] = packet["ts"]
        return {
            "seq": packet["seq"],
            "channel_id": cid,
            "key": packet["key"],
            "payload_type": inferred,
            "source": packet["source"],
            "dest": packet["dest"],
            "dest_node": packet["dest_node"],
            "preview": preview,
            "bytes": nbytes,
            "queued": len(self._queues[cid]),
        }

    def pull(self, channel_id: str, consumer: str = "", limit: int = 1) -> list[dict[str, Any]]:
        cid = str(channel_id).strip()
        q = self._queues.get(cid)
        if not q:
            return []
        take = max(1, int(limit))
        items: list[dict[str, Any]] = []
        for _ in range(min(take, len(q))):
            pkt = q.popleft()
            if consumer:
                pkt["consumer"] = str(consumer)
            items.append(pkt)
        if cid in self._channels:
            self._channels[cid]["updated_at"] = time.time()
        return items

    def list_channels(self) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for cid, meta in self._channels.items():
            out.append({**meta, "queued": len(self._queues.get(cid, ()))})
        return out

    def close_channel(self, channel_id: str) -> bool:
        cid = str(channel_id).strip()
        removed = self._channels.pop(cid, None) is not None
        self._queues.pop(cid, None)
        return removed

    def cooking_level(self, active_cursors: int = 0) -> float:
        """Compute normalized swarm intensity [0.0..1.0] driving wormhole nexus materialization."""
        c_score = max(0, int(active_cursors)) / 8.0
        ch_score = len(self._channels) / 4.0
        return round(min(1.0, max(c_score, ch_score)), 3)

    def stats(self, active_cursors: int = 0) -> dict[str, Any]:
        return {
            "active_channels": len(self._channels),
            "active_links": sum(1 for c in self._channels.values() if c.get("source") and c.get("dest")),
            "packets_transferred": self._packets_transferred,
            "bytes_transferred": self._bytes_transferred,
            "cooking_level": self.cooking_level(active_cursors=active_cursors),
        }
