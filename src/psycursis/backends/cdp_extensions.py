"""v7.0 CDP extensions: isolated contexts, auth session vault, uploads, downloads, API capture & mocks."""

from __future__ import annotations

import asyncio
import base64
import fnmatch
import json
import os
import time
import uuid
from collections import deque
from pathlib import Path

from .._types import as_int, as_list
from ..policy import redact_sensitive_data
from ..storage import atomic_write_json, read_json_safe


def _redact_text(text: str) -> str:
    return str(redact_sensitive_data(text))


class SessionVault:
    """Persistent atomic JSON vault storing cookies & origin storage snapshots per persona."""

    def __init__(self, path: str | Path | None = None) -> None:
        self.path = Path(path) if path else Path.home() / ".psycursis" / "sessions.json"
        self._sessions: dict[str, dict[str, object]] = {}
        self._load()

    def _load(self) -> None:
        data = read_json_safe(self.path, default={})
        if isinstance(data, dict):
            sessions = data.get("sessions", data)
            if isinstance(sessions, dict):
                self._sessions = {str(k): dict(v) for k, v in sessions.items() if isinstance(v, dict)}

    def _persist(self) -> None:
        atomic_write_json(self.path, {"version": 1, "sessions": self._sessions}, mode=0o600)

    def save(
        self,
        name: str,
        cookies: list[dict[str, object]] | None = None,
        origins: dict[str, dict[str, object]] | None = None,
        url: str | None = None,
        redact: bool = True,
    ) -> dict[str, object]:
        key = str(name).strip()
        if not key:
            raise ValueError("session name is required")
        cookie_list = list(cookies or [])
        origin_map = dict(origins or {})
        if redact:
            cookie_list = [
                {
                    **c,
                    "value": "REDACTED" if any(t in str(c.get("name", "")).lower() for t in ("token", "secret", "auth", "key", "password")) else str(c.get("value", "")),
                }
                for c in cookie_list
            ]
            origin_map = {
                ok: ov
                for ok, ov in redact_sensitive_data(dict(origin_map)).items()
                if isinstance(ov, dict)
            }
        entry: dict[str, object] = {
            "name": key,
            "url": url,
            "cookies": cookie_list,
            "origins": origin_map,
            "redacted": bool(redact),
            "saved_at": time.time(),
        }
        self._sessions[key] = entry
        self._persist()
        return {
            "ok": True,
            "name": key,
            "cookie_count": len(cookie_list),
            "origin_count": len(origin_map),
            "redacted": bool(redact),
            "path": str(self.path),
        }

    def load(self, name: str) -> dict[str, object] | None:
        key = str(name).strip()
        entry = self._sessions.get(key)
        return dict(entry) if entry is not None else None

    def list(self) -> dict[str, object]:
        items = [
            {
                "name": k,
                "url": v.get("url"),
                "cookie_count": len(c) if isinstance((c := v.get("cookies")), list) else 0,
                "origin_count": len(o) if isinstance((o := v.get("origins")), dict) else 0,
                "redacted": bool(v.get("redacted", True)),
                "saved_at": v.get("saved_at"),
            }
            for k, v in sorted(self._sessions.items())
        ]
        return {"count": len(items), "sessions": items, "path": str(self.path)}

    def delete(self, name: str) -> dict[str, object]:
        key = str(name).strip()
        removed = self._sessions.pop(key, None) is not None
        if removed:
            self._persist()
        return {"ok": removed, "name": key}


class NetworkMockRegistry:
    """Deterministic URL-pattern HTTP mock responses executed via CDP Fetch.fulfillRequest."""

    def __init__(self) -> None:
        self.rules: list[dict[str, object]] = []
        self.hits: int = 0

    def add(
        self,
        url_pattern: str,
        status: int = 200,
        body: str | None = None,
        json_body: object = None,
        headers: dict[str, str] | None = None,
        rule_id: str | None = None,
    ) -> dict[str, object]:
        if json_body is not None:
            payload = json.dumps(json_body)
            ctype = "application/json"
        else:
            payload = "" if body is None else str(body)
            ctype = "text/plain"
        hdrs = dict(headers or {})
        if not any(k.lower() == "content-type" for k in hdrs):
            hdrs["Content-Type"] = ctype
        rule = {
            "id": str(rule_id or f"mock-{uuid.uuid4().hex[:8]}"),
            "url_pattern": str(url_pattern or "*"),
            "status": int(status),
            "body": payload,
            "headers": hdrs,
            "hits": 0,
        }
        self.rules.append(rule)
        return dict(rule)

    def match(self, url: str) -> dict[str, object] | None:
        for rule in self.rules:
            if fnmatch.fnmatch(url, str(rule.get("url_pattern") or "*")):
                rule["hits"] = as_int(rule.get("hits", 0)) + 1
                self.hits += 1
                return rule
        return None

    def list(self) -> dict[str, object]:
        return {
            "count": len(self.rules),
            "total_hits": self.hits,
            "rules": [
                {
                    "id": r["id"],
                    "url_pattern": r["url_pattern"],
                    "status": r["status"],
                    "headers": r["headers"],
                    "hits": r["hits"],
                }
                for r in self.rules
            ],
        }

    def clear(self) -> dict[str, object]:
        self.rules.clear()
        return self.list()


class NetworkCaptureBuffer:
    """Bounded ring buffer capturing live XHR/fetch/JSON traffic with secret redaction."""

    def __init__(self, max_entries: int = 200) -> None:
        self.enabled: bool = False
        self.url_pattern: str = "*"
        self.include_bodies: bool = True
        self._entries: deque[dict[str, object]] = deque(maxlen=max(10, int(max_entries)))
        self._requests: dict[str, dict[str, object]] = {}

    def start(self, url_pattern: str = "*", include_bodies: bool = True) -> dict[str, object]:
        self.enabled = True
        self.url_pattern = str(url_pattern or "*")
        self.include_bodies = bool(include_bodies)
        return self.status()

    def stop(self) -> dict[str, object]:
        self.enabled = False
        return self.status()

    def clear(self) -> dict[str, object]:
        self._entries.clear()
        self._requests.clear()
        return self.status()

    def status(self) -> dict[str, object]:
        return {
            "enabled": self.enabled,
            "url_pattern": self.url_pattern,
            "include_bodies": self.include_bodies,
            "captured_count": len(self._entries),
        }

    def on_request(self, params: dict[str, object]) -> None:
        if not self.enabled:
            return
        req_id = str(params.get("requestId") or "")
        raw_req = params.get("request")
        req = raw_req if isinstance(raw_req, dict) else {}
        url = str(req.get("url") or "")
        if not req_id or not fnmatch.fnmatch(url, self.url_pattern):
            return
        if len(self._requests) > 400:
            oldest = next(iter(self._requests))
            self._requests.pop(oldest, None)
        self._requests[req_id] = {
            "method": str(req.get("method") or "GET"),
            "url": _redact_text(url[:400]),
            "resource_type": params.get("type"),
        }

    def on_response(self, params: dict[str, object]) -> dict[str, object] | None:
        if not self.enabled:
            return None
        req_id = str(params.get("requestId") or "")
        raw_resp = params.get("response")
        resp = raw_resp if isinstance(raw_resp, dict) else {}
        url = str(resp.get("url") or "")
        if not fnmatch.fnmatch(url, self.url_pattern):
            return None
        req_meta = self._requests.pop(req_id, {})
        mime = str(resp.get("mimeType") or "")
        entry = {
            "request_id": req_id,
            "method": req_meta.get("method", "GET"),
            "url": _redact_text(url[:400]),
            "status": as_int(resp.get("status", 0) or 0),
            "mime_type": mime,
            "resource_type": params.get("type") or req_meta.get("resource_type"),
            "ts": time.time(),
            "body_preview": None,
        }
        self._entries.append(entry)
        return entry

    def attach_body(self, entry: dict[str, object], raw_body: str, is_base64: bool = False) -> None:
        if is_base64:
            try:
                raw_body = base64.b64decode(raw_body).decode("utf-8", errors="replace")
            except Exception:
                return
        entry["body_preview"] = _redact_text(raw_body[:1500])

    def list(self, url_pattern: str | None = None, limit: int = 50) -> dict[str, object]:
        pat = url_pattern or "*"
        matched = [
            e for e in self._entries if fnmatch.fnmatch(str(e.get("url") or ""), pat)
        ]
        if limit > 0:
            matched = matched[-limit:]
        return {
            **self.status(),
            "count": len(matched),
            "entries": matched,
        }


class CdpContextRegistry:
    """Tracks isolated browser contexts (`Target.createBrowserContext`) and persona bindings."""

    def __init__(self) -> None:
        self._contexts: dict[str, dict[str, object]] = {}

    def register(
        self,
        context_id: str,
        label: str | None = None,
        cursor_ids: list[str] | None = None,
        target_ids: list[str] | None = None,
        isolated: bool = True,
    ) -> dict[str, object]:
        entry = {
            "context_id": str(context_id),
            "label": str(label or context_id),
            "cursor_ids": list(cursor_ids or []),
            "target_ids": list(target_ids or []),
            "isolated": bool(isolated),
            "created_at": time.time(),
        }
        self._contexts[str(context_id)] = entry
        return dict(entry)

    def bind(self, context_id: str, cursor_id: str) -> dict[str, object]:
        if context_id not in self._contexts:
            raise KeyError(f"Unknown browser context: {context_id!r}")
        entry = self._contexts[context_id]
        cids = as_list(entry["cursor_ids"])
        if cursor_id not in cids:
            cids.append(cursor_id)
        return dict(entry)

    def remove(self, context_id: str) -> dict[str, object]:
        removed = self._contexts.pop(context_id, None)
        return {"ok": removed is not None, "context_id": context_id}

    def list(self) -> dict[str, object]:
        return {
            "count": len(self._contexts),
            "contexts": [dict(v) for v in self._contexts.values()],
        }


def validate_upload_files(files: list[str]) -> list[str]:
    """Validate that all upload paths exist locally and resolve them to absolute paths."""
    if not files:
        raise ValueError("files must be a non-empty list of local file paths")
    resolved: list[str] = []
    for raw in files:
        p = Path(raw).expanduser().resolve()
        if not p.is_file():
            raise FileNotFoundError(f"Upload file not found: {raw}")
        resolved.append(str(p))
    return resolved


async def wait_for_download_file(
    download_dir: str | Path,
    before_files: set[str],
    timeout_s: float = 15.0,
    poll_s: float = 0.15,
) -> dict[str, object]:
    """Wait until a completed (non-partial) download appears inside `download_dir`."""
    root = Path(download_dir)
    root.mkdir(parents=True, exist_ok=True)
    deadline = time.monotonic() + max(0.2, float(timeout_s))
    while time.monotonic() <= deadline:
        try:
            current = {p.name for p in root.iterdir() if p.is_file()}
        except OSError:
            current = set()
        new_files = sorted(
            f for f in (current - before_files) if not f.endswith((".crdownload", ".tmp", ".part"))
        )
        if new_files:
            chosen = root / new_files[0]
            try:
                size = chosen.stat().st_size
            except OSError:
                size = 0
            return {
                "completed": True,
                "filename": chosen.name,
                "path": str(chosen),
                "bytes": size,
            }
        await asyncio.sleep(poll_s)
    return {
        "completed": False,
        "timed_out": True,
        "download_dir": str(root),
    }


def build_fetch_fulfill_params(request_id: str, rule: dict[str, object]) -> dict[str, object]:
    """Build CDP `Fetch.fulfillRequest` parameters from a `NetworkMockRegistry` rule."""
    body_bytes = str(rule.get("body", "")).encode("utf-8")
    raw_hdrs = rule.get("headers")
    hdrs = [{"name": str(k), "value": str(v)} for k, v in (raw_hdrs.items() if isinstance(raw_hdrs, dict) else ())]
    return {
        "requestId": request_id,
        "responseCode": as_int(rule.get("status", 200)),
        "responseHeaders": hdrs,
        "body": base64.b64encode(body_bytes).decode("ascii"),
    }


def summarize_download_dir(download_dir: str | Path) -> set[str]:
    root = Path(download_dir)
    if not root.is_dir():
        return set()
    return {p.name for p in root.iterdir() if p.is_file()}


def get_env_download_dir() -> str:
    d = os.environ.get("PSYCURSIS_DOWNLOAD_DIR") or str(Path.home() / ".psycursis" / "downloads")
    Path(d).mkdir(parents=True, exist_ok=True)
    return d
