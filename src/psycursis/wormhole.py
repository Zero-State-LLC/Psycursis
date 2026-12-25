"""Typed cross-boundary wormhole hub for cursor, window, and multi-machine transfers."""

from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import tempfile
import time
from collections import deque
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from .policy import redact_sensitive_data

_SENSITIVE_STORAGE_KEYS = ("token", "secret", "password", "auth", "cookie", "session", "jwt", "key")
DEFAULT_MAX_FILE_BYTES = 10 * 1024 * 1024  # 10 MiB
DEFAULT_CHUNK_BYTES = 256 * 1024  # 256 KiB
_SAFE_NAME_RE = re.compile(r"[^A-Za-z0-9._-]+")


def sanitize_artifact_filename(name: str) -> str:
    """Strip directory traversal components and unsafe characters from a teleported filename."""
    base = str(name or "").replace("\\", "/").rsplit("/", 1)[-1].strip()
    cleaned = _SAFE_NAME_RE.sub("_", base).strip(".")
    if not cleaned or cleaned in {".", ".."}:
        raise ValueError(f"Invalid wormhole artifact filename: {name!r}")
    return cleaned[:128]


def encode_file_artifact(
    source_path: str | Path,
    *,
    dest_filename: str | None = None,
    max_bytes: int = DEFAULT_MAX_FILE_BYTES,
    chunk_bytes: int = DEFAULT_CHUNK_BYTES,
) -> dict[str, object]:
    """Read a regular file, enforce size bounds, chunk in base64, and attach SHA-256 digest."""
    path = Path(source_path)
    if not path.is_file():
        raise ValueError(f"Wormhole source file does not exist or is not a regular file: {source_path}")
    cap = max(1, int(max_bytes))
    size = path.stat().st_size
    if size > cap:
        raise ValueError(f"Wormhole file size {size} exceeds max_file_bytes ({cap})")
    raw = path.read_bytes()
    if len(raw) > cap:
        raise ValueError(f"Wormhole file size {len(raw)} exceeds max_file_bytes ({cap})")
    digest = hashlib.sha256(raw).hexdigest()
    filename = sanitize_artifact_filename(dest_filename or path.name)
    csize = max(1024, int(chunk_bytes))
    chunks = [
        base64.b64encode(raw[i : i + csize]).decode("ascii")
        for i in range(0, len(raw), csize)
    ] or [""]
    return {
        "kind": "file_artifact",
        "filename": filename,
        "size": len(raw),
        "sha256": digest,
        "chunk_count": len(chunks),
        "chunks": chunks,
    }


def _allowed_artifact_roots(allowed_roots: Sequence[str | Path] | None = None) -> list[Path]:
    """Return resolved root directories permitted for materialized wormhole file artifacts."""
    roots: list[Path] = [Path(tempfile.gettempdir()).resolve()]
    dl_dir = os.environ.get("PSYCURSIS_DOWNLOAD_DIR", "").strip()
    if dl_dir:
        roots.append(Path(dl_dir).expanduser().resolve())
    extra_env = os.environ.get("PSYCURSIS_ALLOWED_ARTIFACT_DIRS", "")
    for item in extra_env.split(os.pathsep):
        cleaned = item.strip()
        if cleaned:
            roots.append(Path(cleaned).expanduser().resolve())
    if allowed_roots:
        for root_item in allowed_roots:
            roots.append(Path(root_item).expanduser().resolve())
    return roots


def materialize_file_artifact(
    artifact: dict[str, object],
    *,
    dest_dir: str | Path | None = None,
    dest_filename: str | None = None,
    max_bytes: int = DEFAULT_MAX_FILE_BYTES,
    allowed_roots: Sequence[str | Path] | None = None,
) -> dict[str, object]:
    """Decode, verify SHA-256, sanitize filename, and write a teleported file artifact safely."""
    if not isinstance(artifact, dict) or artifact.get("kind") != "file_artifact":
        raise ValueError("Invalid wormhole file_artifact payload")
    chunks = artifact.get("chunks")
    expected_sha = str(artifact.get("sha256") or "").strip().lower()
    if not isinstance(chunks, list) or not expected_sha:
        raise ValueError("Wormhole file_artifact missing chunks or sha256 digest")
    cap = max(1, int(max_bytes))
    parts: list[bytes] = []
    total = 0
    for ch in chunks:
        if not isinstance(ch, str):
            raise ValueError("Wormhole file_artifact chunk must be base64 string")
        try:
            decoded = base64.b64decode(ch, validate=True) if ch else b""
        except ValueError as exc:
            raise ValueError(f"Invalid base64 in wormhole file_artifact chunk: {exc}") from exc
        total += len(decoded)
        if total > cap:
            raise ValueError(f"Wormhole file decoded size exceeds max_file_bytes ({cap})")
        parts.append(decoded)
    blob = b"".join(parts)
    actual_sha = hashlib.sha256(blob).hexdigest()
    if actual_sha != expected_sha:
        raise ValueError(
            f"Wormhole file SHA-256 mismatch: expected {expected_sha}, got {actual_sha}"
        )
    safe_name = sanitize_artifact_filename(dest_filename or str(artifact.get("filename") or "artifact.bin"))
    target_root = (
        Path(dest_dir)
        if dest_dir
        else (
            Path(os.environ["PSYCURSIS_DOWNLOAD_DIR"])
            if os.environ.get("PSYCURSIS_DOWNLOAD_DIR")
            else Path(tempfile.gettempdir()) / "psycursis_wormhole_files"
        )
    )
    resolved_root = target_root.expanduser().resolve()
    roots = _allowed_artifact_roots(allowed_roots)
    if not any(resolved_root.is_relative_to(root) for root in roots):
        raise ValueError(f"Refusing wormhole artifact destination outside allowed roots: {resolved_root}")
    resolved_root.mkdir(parents=True, exist_ok=True)
    out_path = (resolved_root / safe_name).resolve()
    if out_path.parent != resolved_root:
        raise ValueError(f"Refusing path traversal destination: {safe_name!r}")
    out_path.write_bytes(blob)
    return {
        "path": str(out_path),
        "filename": safe_name,
        "bytes": len(blob),
        "sha256": actual_sha,
        "verified": True,
    }


def _safe_byte_len(value: Any) -> int:
    try:
        return len(json.dumps(value, default=str).encode("utf-8"))
    except Exception:
        return len(str(value).encode("utf-8", errors="replace"))


def _is_sensitive_key(name: str) -> bool:
    low = str(name).lower()
    return any(tok in low for tok in _SENSITIVE_STORAGE_KEYS)


def sanitize_session_summary(session_payload: Any) -> dict[str, object]:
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
    if payload_type == "file" and isinstance(value, dict):
        return {
            "kind": "file_artifact",
            "filename": str(value.get("filename") or ""),
            "size": int(value.get("size") or 0),
            "sha256": str(value.get("sha256") or ""),
            "chunk_count": int(value.get("chunk_count") or len(value.get("chunks") or [])),
        }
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
        self._channels: dict[str, dict[str, object]] = {}
        self._queues: dict[str, deque[dict[str, object]]] = {}
        self._packets_transferred: int = 0
        self._bytes_transferred: int = 0

    def open_channel(
        self,
        channel_id: str,
        source: str = "",
        dest: str = "",
        payload_type: str = "auto",
        metadata: dict[str, object] | None = None,
    ) -> dict[str, object]:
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
    ) -> dict[str, object]:
        ch = self.open_channel(channel_id, source=source, dest=dest, payload_type=payload_type)
        cid = str(ch["channel_id"])
        inferred = str(payload_type or "auto")
        if inferred == "auto":
            if isinstance(value, dict) and value.get("kind") == "file_artifact":
                inferred = "file"
            elif isinstance(value, dict) and ("cookies" in value or "local_storage" in value):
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
        prev_packets = meta["packets"]
        prev_bytes = meta["bytes"]
        meta["packets"] = (int(prev_packets) if isinstance(prev_packets, (int, float, str)) else 0) + 1
        meta["bytes"] = (int(prev_bytes) if isinstance(prev_bytes, (int, float, str)) else 0) + nbytes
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

    def pull(self, channel_id: str, consumer: str = "", limit: int = 1) -> list[dict[str, object]]:
        cid = str(channel_id).strip()
        q = self._queues.get(cid)
        if not q:
            return []
        take = max(1, int(limit))
        items: list[dict[str, object]] = []
        for _ in range(min(take, len(q))):
            pkt = q.popleft()
            if consumer:
                pkt["consumer"] = str(consumer)
            items.append(pkt)
        if cid in self._channels:
            self._channels[cid]["updated_at"] = time.time()
        return items

    def list_channels(self) -> list[dict[str, object]]:
        out: list[dict[str, object]] = []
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

    def stats(self, active_cursors: int = 0) -> dict[str, object]:
        return {
            "active_channels": len(self._channels),
            "active_links": sum(1 for c in self._channels.values() if c.get("source") and c.get("dest")),
            "packets_transferred": self._packets_transferred,
            "bytes_transferred": self._bytes_transferred,
            "cooking_level": self.cooking_level(active_cursors=active_cursors),
        }
