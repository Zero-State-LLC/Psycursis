"""Durable Colleague seats, async inboxes, and virtual A/V presence adapters.

Zero external runtime dependencies and strictly typed without untyped escape hatches.
"""

from __future__ import annotations

import os
import re
import shutil
import sys
import time
import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

from ._types import opt_str
from .colleague_av import (
    WEBRTC_AV_PIPE_JS,
    PipeWireUserspaceAvPipe,
    WebRtcBrowserAvPipe,
    chromium_media_flags,
)
from .policy import redact_sensitive_data, redact_sensitive_text
from .storage import atomic_write_json, read_json_safe

_COLLEAGUE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
_DEFAULT_MAX_INBOX_ITEMS = 500


def _default_dir_nonempty(path: str) -> bool:
    target = Path(path)
    if not target.is_dir():
        return False
    try:
        return any(target.iterdir())
    except OSError:
        return False


def _redact_mapping(data: Mapping[str, object]) -> dict[str, object]:
    cleaned = redact_sensitive_data(dict(data))
    if isinstance(cleaned, dict):
        return {str(k): v for k, v in cleaned.items()}
    return {}


@dataclass
class ColleagueInboxItem:
    """Task or notification stored in a durable Colleague's inbox."""

    item_id: str
    kind: str
    summary: str
    created_at: float
    resolved: bool = False

    def to_dict(self) -> dict[str, object]:
        return {
            "item_id": self.item_id,
            "kind": self.kind,
            "summary": self.summary,
            "created_at": self.created_at,
            "resolved": self.resolved,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, object]) -> ColleagueInboxItem:
        raw_created = data.get("created_at", 0.0)
        created_at = float(raw_created) if isinstance(raw_created, (int, float)) else 0.0
        return cls(
            item_id=str(data["item_id"]),
            kind=str(data.get("kind") or "note"),
            summary=redact_sensitive_text(str(data.get("summary") or "")),
            created_at=created_at,
            resolved=bool(data.get("resolved", False)),
        )


@dataclass
class ColleagueSeat:
    """Durable agent identity owning a dedicated Seat, auth profile, memory, and inbox."""

    colleague_id: str
    name: str
    role: str
    seat_id: str
    auth_profile_name: str
    memory_namespace: str
    status: str = "idle"
    inbox: list[ColleagueInboxItem] = field(default_factory=list)
    active_call_id: str | None = None
    updated_at: float = 0.0

    def to_dict(self) -> dict[str, object]:
        return {
            "colleague_id": self.colleague_id,
            "name": self.name,
            "role": self.role,
            "seat_id": self.seat_id,
            "auth_profile_name": self.auth_profile_name,
            "memory_namespace": self.memory_namespace,
            "status": self.status,
            "inbox": [item.to_dict() for item in self.inbox],
            "active_call_id": self.active_call_id,
            "updated_at": self.updated_at,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, object]) -> ColleagueSeat:
        raw_inbox = data.get("inbox")
        inbox: list[ColleagueInboxItem] = []
        if isinstance(raw_inbox, list):
            for entry in raw_inbox:
                if isinstance(entry, dict):
                    inbox.append(ColleagueInboxItem.from_dict(entry))
        raw_updated = data.get("updated_at", 0.0)
        updated_at = float(raw_updated) if isinstance(raw_updated, (int, float)) else 0.0
        return cls(
            colleague_id=str(data["colleague_id"]),
            name=redact_sensitive_text(str(data.get("name") or "")),
            role=redact_sensitive_text(str(data.get("role") or "")),
            seat_id=str(data.get("seat_id") or ""),
            auth_profile_name=str(data.get("auth_profile_name") or ""),
            memory_namespace=str(data.get("memory_namespace") or ""),
            status=str(data.get("status") or "idle"),
            inbox=inbox,
            active_call_id=opt_str(data.get("active_call_id")),
            updated_at=updated_at,
        )


class AvPipeAdapter(Protocol):
    """Port for virtual audio/video call presence backends."""

    def join_call(self, colleague_id: str, call_id: str) -> dict[str, object]: ...

    def share_seat_frame(
        self,
        colleague_id: str,
        call_id: str,
        frame_meta: Mapping[str, object],
    ) -> dict[str, object]: ...

    def push_audio_transcript(
        self,
        colleague_id: str,
        call_id: str,
        text: str,
    ) -> dict[str, object]: ...

    def leave_call(self, colleague_id: str, call_id: str) -> dict[str, object]: ...

    def probe(self) -> dict[str, object]: ...


class InMemoryAvPipe:
    """Deterministic in-memory A/V pipe adapter for tests and dry runs."""

    def __init__(self) -> None:
        self.joined_calls: dict[str, str] = {}
        self.shared_frames: list[dict[str, object]] = []
        self.transcripts: list[dict[str, object]] = []
        self.events: list[dict[str, object]] = []

    def probe(self) -> dict[str, object]:
        return {
            "available": True,
            "adapter": "in_memory",
            "video_available": True,
            "audio_available": True,
            "reason": "ok",
        }

    def join_call(self, colleague_id: str, call_id: str) -> dict[str, object]:
        self.joined_calls[colleague_id] = call_id
        event: dict[str, object] = {
            "event": "join_call",
            "colleague_id": colleague_id,
            "call_id": call_id,
        }
        self.events.append(event)
        return {"ok": True, "available": True, "colleague_id": colleague_id, "call_id": call_id}

    def share_seat_frame(
        self,
        colleague_id: str,
        call_id: str,
        frame_meta: Mapping[str, object],
    ) -> dict[str, object]:
        clean_meta = _redact_mapping(frame_meta)
        record: dict[str, object] = {
            "colleague_id": colleague_id,
            "call_id": call_id,
            "frame_meta": clean_meta,
        }
        self.shared_frames.append(record)
        self.events.append({"event": "share_seat_frame", **record})
        return {"ok": True, "available": True, "colleague_id": colleague_id, "call_id": call_id}

    def push_audio_transcript(
        self,
        colleague_id: str,
        call_id: str,
        text: str,
    ) -> dict[str, object]:
        clean_text = redact_sensitive_text(text)
        record: dict[str, object] = {
            "colleague_id": colleague_id,
            "call_id": call_id,
            "text": clean_text,
        }
        self.transcripts.append(record)
        self.events.append({"event": "push_audio_transcript", **record})
        return {
            "ok": True,
            "available": True,
            "colleague_id": colleague_id,
            "call_id": call_id,
            "text": clean_text,
        }

    def leave_call(self, colleague_id: str, call_id: str) -> dict[str, object]:
        self.joined_calls.pop(colleague_id, None)
        event: dict[str, object] = {
            "event": "leave_call",
            "colleague_id": colleague_id,
            "call_id": call_id,
        }
        self.events.append(event)
        return {"ok": True, "available": True, "colleague_id": colleague_id, "call_id": call_id}


class HostAvPipe:
    """Honest OS probe for virtual camera/audio loopback devices across platforms."""

    def __init__(
        self,
        *,
        platform_name: str | None = None,
        path_exists: Callable[[str], bool] | None = None,
        which_fn: Callable[[str], str | None] | None = None,
        dir_nonempty: Callable[[str], bool] | None = None,
    ) -> None:
        self._platform = (platform_name or sys.platform).lower()
        self._path_exists: Callable[[str], bool] = path_exists if path_exists is not None else os.path.exists
        self._which: Callable[[str], str | None] = which_fn if which_fn is not None else shutil.which
        self._dir_nonempty: Callable[[str], bool] = (
            dir_nonempty if dir_nonempty is not None else _default_dir_nonempty
        )

    def probe(self) -> dict[str, object]:
        if self._platform.startswith("linux"):
            video_backend = "v4l2loopback"
            audio_backend = "pipewire"
            video_ok = self._path_exists("/sys/devices/virtual/video4linux") or self._path_exists(
                "/dev/video10"
            )
            audio_ok = self._which("pw-cli") is not None or self._which("pactl") is not None
        elif self._platform == "darwin":
            video_backend = "coremediaio"
            audio_backend = "coreaudio"
            video_ok = self._dir_nonempty("/Library/CoreMediaIO/Plug-Ins/DAL")
            audio_ok = self._dir_nonempty("/Library/Audio/Plug-Ins/HAL")
        elif self._platform.startswith("win"):
            video_backend = "directshow"
            audio_backend = "wasapi"
            video_ok = False
            audio_ok = False
        else:
            video_backend = "unsupported"
            audio_backend = "unsupported"
            video_ok = False
            audio_ok = False

        available = bool(video_ok and audio_ok)
        return {
            "available": available,
            "adapter": "host",
            "platform": self._platform,
            "video_backend": video_backend,
            "audio_backend": audio_backend,
            "video_available": video_ok,
            "audio_available": audio_ok,
            "reason": "ok" if available else "av_pipe_unavailable",
        }

    def _unavailable(self, colleague_id: str, call_id: str, probe: Mapping[str, object]) -> dict[str, object]:
        return {
            "ok": False,
            "available": False,
            "reason": str(probe.get("reason") or "av_pipe_unavailable"),
            "colleague_id": colleague_id,
            "call_id": call_id,
            "platform": self._platform,
        }

    def join_call(self, colleague_id: str, call_id: str) -> dict[str, object]:
        info = self.probe()
        if not bool(info["available"]):
            return self._unavailable(colleague_id, call_id, info)
        return {
            "ok": False,
            "available": True,
            "reason": "av_pipe_not_bound",
            "colleague_id": colleague_id,
            "call_id": call_id,
        }

    def share_seat_frame(
        self,
        colleague_id: str,
        call_id: str,
        frame_meta: Mapping[str, object],
    ) -> dict[str, object]:
        _ = _redact_mapping(frame_meta)
        info = self.probe()
        if not bool(info["available"]):
            return self._unavailable(colleague_id, call_id, info)
        return {
            "ok": False,
            "available": True,
            "reason": "av_pipe_not_bound",
            "colleague_id": colleague_id,
            "call_id": call_id,
        }

    def push_audio_transcript(
        self,
        colleague_id: str,
        call_id: str,
        text: str,
    ) -> dict[str, object]:
        _ = redact_sensitive_text(text)
        info = self.probe()
        if not bool(info["available"]):
            return self._unavailable(colleague_id, call_id, info)
        return {
            "ok": False,
            "available": True,
            "reason": "av_pipe_not_bound",
            "colleague_id": colleague_id,
            "call_id": call_id,
        }

    def leave_call(self, colleague_id: str, call_id: str) -> dict[str, object]:
        info = self.probe()
        if not bool(info["available"]):
            return self._unavailable(colleague_id, call_id, info)
        return {
            "ok": False,
            "available": True,
            "reason": "av_pipe_not_bound",
            "colleague_id": colleague_id,
            "call_id": call_id,
        }


class ColleagueRegistry:
    """Persistent registry of durable Colleagues backed by atomic JSON storage."""

    def __init__(
        self,
        store_path: Path | None = None,
        av_pipe: AvPipeAdapter | None = None,
        *,
        clock: Callable[[], float] | None = None,
        max_inbox_items: int = _DEFAULT_MAX_INBOX_ITEMS,
    ) -> None:
        if max_inbox_items <= 0:
            raise ValueError("max_inbox_items must be positive")
        self._store_path = Path(store_path) if store_path is not None else None
        self._av_pipe: AvPipeAdapter = av_pipe if av_pipe is not None else HostAvPipe()
        self._av_pipes: dict[str, AvPipeAdapter] = {}
        self._clock: Callable[[], float] = clock if clock is not None else time.time
        self._max_inbox_items = int(max_inbox_items)
        self._colleagues: dict[str, ColleagueSeat] = {}
        self._load()

    def resolve_av_pipe(self, av_pipe: str | None = None) -> AvPipeAdapter:
        """Resolve, cache, and return a persistent A/V pipe adapter for `av_pipe`."""
        if av_pipe is None:
            return self._av_pipe
        key = av_pipe.strip().lower()
        canonical = "in_memory" if key == "" else key
        cached = self._av_pipes.get(canonical)
        if cached is not None:
            return cached
        adapter: AvPipeAdapter
        if canonical == "in_memory":
            adapter = InMemoryAvPipe()
        elif canonical == "webrtc_browser":
            adapter = WebRtcBrowserAvPipe()
        elif canonical == "pipewire":
            adapter = PipeWireUserspaceAvPipe()
        elif canonical == "host":
            adapter = HostAvPipe()
        else:
            raise ValueError(f"Unsupported av_pipe: {av_pipe!r}")
        self._av_pipes[canonical] = adapter
        return adapter

    def _append_inbox_item(self, col: ColleagueSeat, item: ColleagueInboxItem) -> None:
        while len(col.inbox) >= self._max_inbox_items:
            drop_idx = next((i for i, existing in enumerate(col.inbox) if existing.resolved), 0)
            del col.inbox[drop_idx]
        col.inbox.append(item)

    def _load(self) -> None:
        if self._store_path is None:
            return
        raw = read_json_safe(self._store_path, default={})
        if not isinstance(raw, dict):
            return
        entries = raw.get("colleagues")
        if not isinstance(entries, dict):
            return
        for key, value in entries.items():
            if isinstance(value, dict):
                col = ColleagueSeat.from_dict(value)
                self._colleagues[str(key)] = col

    def _persist(self) -> None:
        if self._store_path is None:
            return
        payload: dict[str, object] = {
            "schema": "psycursis.colleagues.v1",
            "colleagues": {cid: col.to_dict() for cid, col in self._colleagues.items()},
        }
        atomic_write_json(self._store_path, payload)

    def create_colleague(
        self,
        name: str,
        role: str,
        seat_id: str,
        *,
        auth_profile_name: str = "",
        memory_namespace: str = "",
        colleague_id: str | None = None,
    ) -> ColleagueSeat:
        cid = (colleague_id or f"col-{uuid.uuid4().hex[:8]}").strip()
        if not cid or not _COLLEAGUE_ID_RE.match(cid):
            raise ValueError(f"Invalid colleague_id: {colleague_id!r}")
        if cid in self._colleagues:
            raise ValueError(f"Colleague {cid!r} already exists")
        now = self._clock()
        col = ColleagueSeat(
            colleague_id=cid,
            name=redact_sensitive_text(name.strip()),
            role=redact_sensitive_text(role.strip()),
            seat_id=seat_id.strip(),
            auth_profile_name=auth_profile_name.strip(),
            memory_namespace=memory_namespace.strip() or f"colleague:{cid}",
            status="idle",
            inbox=[],
            active_call_id=None,
            updated_at=now,
        )
        self._colleagues[cid] = col
        self._persist()
        return col

    def get_colleague(self, colleague_id: str) -> ColleagueSeat:
        col = self._colleagues.get(colleague_id)
        if col is None:
            raise KeyError(f"Unknown colleague ID: {colleague_id!r}")
        return col

    def list_colleagues(self, *, status: str | None = None) -> list[ColleagueSeat]:
        out: list[ColleagueSeat] = []
        for col in self._colleagues.values():
            if status is not None and col.status != status:
                continue
            out.append(col)
        return out

    def assign_task(
        self,
        colleague_id: str,
        summary: str,
        *,
        task_id: str | None = None,
    ) -> ColleagueInboxItem:
        col = self.get_colleague(colleague_id)
        now = self._clock()
        item = ColleagueInboxItem(
            item_id=(task_id or f"task-{uuid.uuid4().hex[:8]}").strip(),
            kind="task",
            summary=redact_sensitive_text(summary),
            created_at=now,
            resolved=False,
        )
        self._append_inbox_item(col, item)
        if col.active_call_id is None:
            col.status = "working"
        col.updated_at = now
        self._persist()
        return item

    def post_inbox_item(
        self,
        colleague_id: str,
        kind: str,
        summary: str,
        *,
        item_id: str | None = None,
    ) -> ColleagueInboxItem:
        col = self.get_colleague(colleague_id)
        now = self._clock()
        item = ColleagueInboxItem(
            item_id=(item_id or f"item-{uuid.uuid4().hex[:8]}").strip(),
            kind=kind.strip() or "note",
            summary=redact_sensitive_text(summary),
            created_at=now,
            resolved=False,
        )
        self._append_inbox_item(col, item)
        col.updated_at = now
        self._persist()
        return item

    def resolve_inbox_item(self, colleague_id: str, item_id: str) -> ColleagueInboxItem:
        col = self.get_colleague(colleague_id)
        for item in col.inbox:
            if item.item_id == item_id:
                item.resolved = True
                has_open_task = any(i.kind == "task" and not i.resolved for i in col.inbox)
                if col.active_call_id is None and col.status == "working" and not has_open_task:
                    col.status = "idle"
                col.updated_at = self._clock()
                self._persist()
                return item
        raise KeyError(f"Unknown inbox item {item_id!r} for colleague {colleague_id!r}")

    def join_call(
        self,
        colleague_id: str,
        call_id: str,
        *,
        av_pipe: str | None = None,
    ) -> dict[str, object]:
        col = self.get_colleague(colleague_id)
        pipe = self.resolve_av_pipe(av_pipe)
        res = pipe.join_call(col.colleague_id, call_id)
        if bool(res.get("ok", False)) and bool(res.get("available", False)):
            col.active_call_id = call_id
            col.status = "in_call"
            col.updated_at = self._clock()
            self._persist()
        return res

    def share_seat_frame(
        self,
        colleague_id: str,
        frame_meta: Mapping[str, object],
        *,
        av_pipe: str | None = None,
    ) -> dict[str, object]:
        col = self.get_colleague(colleague_id)
        if col.active_call_id is None:
            raise ValueError(f"Colleague {colleague_id!r} is not currently in a call")
        clean_meta = _redact_mapping(frame_meta)
        pipe = self.resolve_av_pipe(av_pipe)
        return pipe.share_seat_frame(col.colleague_id, col.active_call_id, clean_meta)

    def push_audio_transcript(
        self,
        colleague_id: str,
        text: str,
        *,
        av_pipe: str | None = None,
    ) -> dict[str, object]:
        col = self.get_colleague(colleague_id)
        if col.active_call_id is None:
            raise ValueError(f"Colleague {colleague_id!r} is not currently in a call")
        clean_text = redact_sensitive_text(text)
        pipe = self.resolve_av_pipe(av_pipe)
        return pipe.push_audio_transcript(col.colleague_id, col.active_call_id, clean_text)

    def leave_call(
        self,
        colleague_id: str,
        *,
        av_pipe: str | None = None,
    ) -> dict[str, object]:
        col = self.get_colleague(colleague_id)
        if col.active_call_id is None:
            return {
                "ok": True,
                "colleague_id": col.colleague_id,
                "active_call_id": None,
                "left": False,
            }
        call_id = col.active_call_id
        pipe = self.resolve_av_pipe(av_pipe)
        res = pipe.leave_call(col.colleague_id, call_id)
        col.active_call_id = None
        has_open_task = any(i.kind == "task" and not i.resolved for i in col.inbox)
        col.status = "working" if has_open_task else "idle"
        col.updated_at = self._clock()
        self._persist()
        return {**res, "left": True, "call_id": call_id}


__all__ = [
    "AvPipeAdapter",
    "ColleagueInboxItem",
    "ColleagueRegistry",
    "ColleagueSeat",
    "HostAvPipe",
    "InMemoryAvPipe",
    "PipeWireUserspaceAvPipe",
    "WEBRTC_AV_PIPE_JS",
    "WebRtcBrowserAvPipe",
    "chromium_media_flags",
]
