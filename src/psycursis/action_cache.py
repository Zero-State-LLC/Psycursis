"""Unified zero-LLM selector action cache and schema-typed deterministic DOM extraction."""

from __future__ import annotations

import json
import re
import time
from pathlib import Path

from .conformal_observability import check_cache_applicability
from .storage import atomic_write_json

_NUM_RE = re.compile(r"[-+]?\d[\d,]*(?:\.\d+)?")


class ActionCache:
    """Persistent (origin, action_key) selector cache that skips re-inference until drift."""

    def __init__(self, path: Path | None = None) -> None:
        self.path = Path(path) if path is not None else (Path.home() / ".psycursis" / "action_cache.json")
        self._data: dict[str, dict[str, object]] = {}
        self._load()

    def _load(self) -> None:
        if not self.path.is_file():
            return
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                self._data = {str(k): v for k, v in raw.items() if isinstance(v, dict)}
        except Exception:
            self._data = {}

    def _save(self) -> None:
        atomic_write_json(self.path, self._data)

    def _key(self, origin: str, action_key: str) -> str:
        return f"{str(origin or 'default').strip().lower()}::{str(action_key).strip()}"

    def lookup(self, origin: str, action_key: str) -> dict[str, object] | None:
        entry = self._data.get(self._key(origin, action_key))
        return dict(entry) if isinstance(entry, dict) else None

    def get_qualified(
        self,
        intent: str,
        origin: str,
        dom_sig: str = "",
        policy_version: str = "1",
    ) -> dict[str, object] | None:
        """Return a cached entry only if RAMP applicability accepts its DOM signature and policy version."""
        entry = self._data.get(self._key(origin, intent))
        if not isinstance(entry, dict):
            return None
        allowed, _reason = check_cache_applicability(
            entry_dom_sig=str(entry.get("dom_sig") or ""),
            current_dom_sig=dom_sig,
            entry_policy_version=str(entry.get("policy_version") or "1"),
            current_policy_version=policy_version,
        )
        return dict(entry) if allowed else None

    def record(
        self,
        origin: str,
        action_key: str,
        *,
        selector: str = "",
        testid: str = "",
        label: str = "",
        healed: bool = False,
        dom_sig: str = "",
        policy_version: str | None = None,
    ) -> dict[str, object]:
        k = self._key(origin, action_key)
        prev = self._data.get(k) or {}
        entry = {
            "origin": str(origin or "default"),
            "action_key": str(action_key),
            "selector": str(selector or prev.get("selector") or ""),
            "testid": str(testid or prev.get("testid") or ""),
            "label": str(label or prev.get("label") or ""),
            "dom_sig": str(dom_sig or prev.get("dom_sig") or ""),
            "policy_version": str(
                policy_version
                if policy_version is not None
                else (prev.get("policy_version") or "1")
            ),
            "hits": (int(prev_hits) if isinstance((prev_hits := prev.get("hits")), (int, float, str)) else 0) + 1,
            "heals": (int(prev_heals) if isinstance((prev_heals := prev.get("heals")), (int, float, str)) else 0) + (1 if healed else 0),
            "updated_at": round(time.time(), 2),
        }
        self._data[k] = entry
        self._save()
        return dict(entry)

    def put(
        self,
        origin: str,
        action_key: str,
        *,
        selector: str = "",
        testid: str = "",
        label: str = "",
        healed: bool = False,
        dom_sig: str = "",
        policy_version: str = "1",
    ) -> dict[str, object]:
        """Insert or update a cached selector entry with optional RAMP applicability metadata."""
        return self.record(
            origin,
            action_key,
            selector=selector,
            testid=testid,
            label=label,
            healed=healed,
            dom_sig=dom_sig,
            policy_version=policy_version,
        )

    def stats(self) -> dict[str, object]:
        return {
            "entries": len(self._data),
            "total_hits": sum(int(h) if isinstance((h := v.get("hits")), (int, float, str)) else 0 for v in self._data.values()),
            "total_heals": sum(int(h) if isinstance((h := v.get("heals")), (int, float, str)) else 0 for v in self._data.values()),
        }


def _coerce(value: str, type_spec: str) -> str | int | float | bool | None:
    t = str(type_spec or "string").strip().lower()
    if t in {"number", "float"}:
        m = _NUM_RE.search(value)
        return float(m.group(0).replace(",", "")) if m else None
    if t in {"int", "integer"}:
        m = _NUM_RE.search(value)
        return int(round(float(m.group(0).replace(",", "")))) if m else None
    if t in {"bool", "boolean"}:
        low = value.strip().lower()
        if low in {"true", "yes", "1", "on", "ok", "enabled", "passed"}:
            return True
        if low in {"false", "no", "0", "off", "disabled", "failed"}:
            return False
        return None
    return value.strip()


def _match_field_value(
    field_name: str,
    type_spec: str,
    elements: list[dict[str, object]],
    page_text: str,
) -> tuple[str | int | float | bool | None, str | None]:
    norm = field_name.lower().replace("_", " ").strip()
    tokens = [tok for tok in norm.split() if len(tok) >= 2]
    # 1. Exact/substring match in element labels/testids/values
    for el in elements:
        if not isinstance(el, dict):
            continue
        lbl = str(el.get("label") or "").lower()
        tid = str(el.get("testid") or "").lower()
        val = el.get("value")
        if norm in lbl or norm in tid or (tokens and all(t in lbl for t in tokens)):
            raw = str(val) if val not in (None, "") else str(el.get("label") or "")
            coerced = _coerce(raw, type_spec)
            if coerced is not None and coerced != "":
                return coerced, f"element:{el.get('ref') or tid or 'dom'}"
    # 2. Label: Value regex scan in page text
    if page_text:
        pat = re.compile(rf"(?i)\b{re.escape(norm)}\s*[:=\-]\s*([^\n\r,;]+)")
        m = pat.search(page_text)
        if m:
            coerced = _coerce(m.group(1).strip(), type_spec)
            if coerced is not None and coerced != "":
                return coerced, "text:key_value"
        # Fallback for numeric field names followed by digits
        if type_spec.lower() in {"number", "float", "int", "integer"}:
            pat2 = re.compile(rf"(?i)\b{re.escape(norm)}\b[^\d\n]{{0,18}}([-+]?\d[\d,]*(?:\.\d+)?)")
            m2 = pat2.search(page_text)
            if m2:
                return _coerce(m2.group(1), type_spec), "text:numeric_scan"
    return None, None


def extract_with_schema(
    elements: list[dict[str, object]],
    page_text: str,
    schema: dict[str, object],
) -> dict[str, object]:
    """Deterministically extract and type-validate structured fields from DOM/AX elements & text."""
    raw_props = schema.get("properties")
    props: dict[str, object] = raw_props if isinstance(raw_props, dict) else schema
    raw_req = schema.get("required")
    required = list(raw_req) if isinstance(raw_req, list) and isinstance(raw_props, dict) else []
    data: dict[str, object] = {}
    sources: dict[str, str] = {}
    missing: list[str] = []

    for key, spec in props.items():
        if isinstance(spec, dict):
            ftype = str(spec.get("type") or "string")
        elif isinstance(spec, list) and spec:
            ftype = str(spec[0]) if isinstance(spec[0], str) else "string"
        else:
            ftype = str(spec or "string")
        val, src = _match_field_value(str(key), ftype, elements, page_text)
        if val is None or val == "":
            data[str(key)] = None
            if not required or key in required:
                missing.append(str(key))
        else:
            data[str(key)] = val
            if src:
                sources[str(key)] = src

    schema_valid = len(missing) == 0 if required else len(sources) > 0
    return {
        "ok": True,
        "data": data,
        "schema_valid": schema_valid,
        "missing_fields": missing,
        "field_sources": sources,
    }
