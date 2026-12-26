"""Zero-dependency Pawl ratchet bridge & UI-QA JUnit/metrics exporter.

Connects Pawl (https://github.com/Zero-State-LLC/pawl, PyPI ``pawl-gate``,
Apache-2.0) JSON reports (``schema_version: 1``) to Psycursis:
- ``normalize_pawl_report`` parses ``check``, ``guard``, ``update``, ``report``,
  and ``mutate`` verdicts into a compact redacted visual payload.
- ``publish_pawl_verdict`` records the latest verdict on the coordinator, emits
  ``pawl_gate`` on the ``EventBus`` (flowing to ``/events``,
  ``/events?format=ag-ui``, and ``POST /ag-ui``), and pushes a fire-and-forget
  ``window.__psycursis.setPawlGate(...)`` update to the WebGL2 ratchet overlay.
- ``PawlReportWatcher`` watches ``.pawl/last-report.json`` and
  ``.pawl/last-guard.json`` (plus CI artifact names) for ``--watch-pawl``.
- ``export_ui_qa_junit`` and ``export_ui_qa_metrics`` export Psycursis UI-QA
  audits (A11y, layout, screenshot leak, idle rAF, matrix SSIM) in Pawl formats.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Protocol

from ._types import as_float, as_int
from .policy import redact_sensitive_data, redact_sensitive_text
from .storage import atomic_write_json, atomic_write_text, read_json_safe

logger = logging.getLogger(__name__)

PAWL_SCHEMA_VERSION = 1
PAWL_REPO_URL = "https://github.com/Zero-State-LLC/pawl"

_WATCH_CANDIDATES = (
    Path(".pawl") / "last-report.json",
    Path(".pawl") / "last-guard.json",
    Path("pawl-check.json"),
    Path("pawl-guard.json"),
)


def _extract_rules(raw: dict[str, object]) -> list[dict[str, str]]:
    rules: list[dict[str, str]] = []
    for key, default_sev in (("problems", "error"), ("findings", "warn")):
        items = raw.get(key)
        if not isinstance(items, list):
            continue
        for item in items:
            if not isinstance(item, dict):
                continue
            code = str(item.get("code") or item.get("rule") or item.get("kind") or key.upper())
            sev = str(item.get("severity") or default_sev).lower()
            path = redact_sensitive_text(str(item.get("path") or item.get("file") or ""))
            msg = redact_sensitive_text(str(item.get("message") or item.get("detail") or item.get("summary") or code))[:140]
            rules.append({"rule": code, "severity": sev, "path": path, "message": msg})
    # Also accept pre-normalized ``rules`` lists from tests/demos.
    raw_rules = raw.get("rules")
    if not rules and isinstance(raw_rules, list):
        for item in raw_rules:
            if not isinstance(item, dict):
                continue
            rules.append(
                {
                    "rule": str(item.get("rule") or item.get("code") or "PAWL_RULE"),
                    "severity": str(item.get("severity") or "error").lower(),
                    "path": redact_sensitive_text(str(item.get("path") or "")),
                    "message": redact_sensitive_text(str(item.get("message") or ""))[:140],
                }
            )
    return rules


def _extract_metrics(raw: dict[str, object]) -> list[dict[str, object]]:
    out: list[dict[str, object]] = []
    metrics_raw = raw.get("metrics")
    if isinstance(metrics_raw, dict):
        for name, info in metrics_raw.items():
            if not isinstance(info, dict):
                continue
            out.append(
                {
                    "name": str(name),
                    "baseline": info.get("baseline"),
                    "current": info.get("current", info.get("value")),
                    "direction": str(info.get("direction") or ""),
                    "passed": bool(info.get("ok", info.get("passed", True))),
                }
            )
    elif isinstance(metrics_raw, list):
        for info in metrics_raw:
            if not isinstance(info, dict):
                continue
            out.append(
                {
                    "name": str(info.get("name") or "metric"),
                    "baseline": info.get("baseline"),
                    "current": info.get("current", info.get("value")),
                    "direction": str(info.get("direction") or ""),
                    "passed": bool(info.get("ok", info.get("passed", True))),
                }
            )
    return out


def normalize_pawl_report(
    raw: dict[str, object],
    *,
    cursor_id: str | None = None,
    pointer_id: int | None = None,
) -> dict[str, object]:
    """Normalize a Pawl ``schema_version: 1`` report into a redacted visual verdict."""
    kind = str(raw.get("kind") or "check").lower()
    raw_status = str(raw.get("status") or "").lower()
    exit_code_raw = raw.get("exit_code")
    if raw_status not in {"pass", "fail", "error"}:
        if isinstance(exit_code_raw, int):
            raw_status = "pass" if exit_code_raw == 0 else ("fail" if exit_code_raw == 1 else "error")
        else:
            raw_status = "pass" if raw.get("ok", True) else "fail"

    rules = _extract_rules(raw)
    metrics = _extract_metrics(raw)
    blocked = raw_status != "pass"

    has_tightened_finding = any(r.get("rule") == "BASELINE_TIGHTENED" for r in rules)
    explicit_tightened = bool(raw.get("tightened", False))
    tightened = (not blocked) and (explicit_tightened or has_tightened_finding)

    raw_steps = raw.get("next_steps")
    next_steps: list[str] = []
    if isinstance(raw_steps, list):
        for step in raw_steps[:5]:
            next_steps.append(redact_sensitive_text(str(step))[:140])

    resolved_pid = pointer_id
    raw_pid = raw.get("pointer_id")
    if resolved_pid is None and isinstance(raw_pid, int):
        resolved_pid = int(raw_pid)
    if resolved_pid is None:
        resolved_pid = 101

    verdict: dict[str, object] = {
        "schema_version": as_int(raw.get("schema_version") or PAWL_SCHEMA_VERSION),
        "tool": "pawl",
        "kind": kind,
        "status": raw_status,
        "exit_code": int(exit_code_raw) if isinstance(exit_code_raw, int) else (0 if not blocked else 1),
        "blocked": blocked,
        "tightened": tightened,
        "cursor_id": str(cursor_id or raw.get("cursor_id") or f"p{resolved_pid}"),
        "pointer_id": resolved_pid,
        "rules": rules[:12],
        "metrics": metrics[:12],
        "next_steps": next_steps,
        "ts": round(time.time(), 4),
    }
    safe: dict[str, object] = redact_sensitive_data(verdict)
    return safe


class _PawlCoordProto(Protocol):
    _last_pawl_verdict: dict[str, object]


async def publish_pawl_verdict(
    coord: _PawlCoordProto,
    report: dict[str, object],
    *,
    cursor_id: str | None = None,
    pointer_id: int | None = None,
) -> dict[str, object]:
    """Publish a normalized Pawl verdict to coordinator, EventBus, and WebGL2 overlay."""
    resolved_pid = pointer_id
    if resolved_pid is None and cursor_id is not None:
        slots = getattr(coord, "slots", {}) or {}
        slot = slots.get(cursor_id)
        if slot is not None:
            resolved_pid = 101 + int(getattr(slot, "index", 0))
    verdict = normalize_pawl_report(report, cursor_id=cursor_id, pointer_id=resolved_pid)

    coord._last_pawl_verdict = verdict

    bus = getattr(coord, "event_bus", None)
    if bus is not None:
        bus.publish("pawl_gate", verdict)

    cdp = getattr(coord, "cdp_backend", None)
    if cdp is not None:
        encoded = json.dumps(verdict, separators=(",", ":"), ensure_ascii=False)
        expr = f"window.__psycursis && typeof window.__psycursis.setPawlGate === 'function' && window.__psycursis.setPawlGate({encoded})"
        enqueue = getattr(cdp, "_enqueue_visual", None)
        if callable(enqueue):
            try:
                enqueue(expr)
            except (OSError, RuntimeError, ValueError, TypeError, AttributeError) as exc:
                logger.debug("Pawl verdict _enqueue_visual failed: %s", exc)
        else:
            eval_fn = getattr(cdp, "_eval_runtime", None)
            if callable(eval_fn):
                try:
                    await eval_fn(expr)
                except (OSError, TimeoutError, RuntimeError, ValueError, TypeError, AttributeError) as exc:
                    logger.debug("Pawl verdict _eval_runtime failed: %s", exc)
    return verdict


class PawlReportWatcher:
    """Polls Pawl JSON report files inside a directory and publishes changes live."""

    def __init__(
        self,
        coordinator: _PawlCoordProto,
        watch_dir: Path,
        *,
        poll_interval_s: float = 0.5,
    ) -> None:
        self.coordinator = coordinator
        self.watch_dir = Path(watch_dir)
        self.poll_interval_s = max(0.1, float(poll_interval_s))
        self._seen: dict[Path, tuple[int, int]] = {}

    async def scan_once(self) -> list[dict[str, object]]:
        """Check candidate report files once and publish any newly updated verdicts."""
        published: list[dict[str, object]] = []
        for rel in _WATCH_CANDIDATES:
            candidate = self.watch_dir / rel
            if not candidate.is_file():
                continue
            try:
                st = candidate.stat()
            except OSError as exc:
                logger.debug("Stat failed for Pawl report %s: %s", candidate, exc)
                continue
            sig = (st.st_mtime_ns, st.st_size)
            if self._seen.get(candidate) == sig:
                continue
            data = read_json_safe(candidate)
            if not isinstance(data, dict):
                continue
            self._seen[candidate] = sig
            verdict = await publish_pawl_verdict(self.coordinator, data)
            published.append(verdict)
        return published

    async def run(self, stop_event: asyncio.Event | None = None) -> None:
        while stop_event is None or not stop_event.is_set():
            try:
                await self.scan_once()
            except (OSError, TimeoutError, RuntimeError, ValueError, TypeError, KeyError, AttributeError) as exc:
                logger.debug("Pawl watcher scan_once failed: %s", exc)
            await asyncio.sleep(self.poll_interval_s)


# ---------------------------------------------------------------------------
# UI-QA -> Pawl JUnit XML & Metrics JSON Exporters
# ---------------------------------------------------------------------------


def export_ui_qa_junit(results: dict[str, object], out_path: Path | str) -> Path:
    """Export Psycursis UI-QA audit checks as Pawl-compatible JUnit XML."""
    target = Path(out_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    checks: list[dict[str, object]] = []
    if isinstance((raw_checks := results.get("checks")), list):
        checks = [c for c in raw_checks if isinstance(c, dict)]
    else:
        for name, val in results.items():
            if isinstance(val, dict) and "ok" in val:
                checks.append({"name": str(name), "ok": bool(val["ok"]), "message": str(val.get("message") or "")})

    failures = sum(1 for c in checks if not bool(c.get("ok", True)))
    suite = ET.Element(
        "testsuite",
        attrib={
            "name": str(results.get("suite") or "psycursis-ui-qa"),
            "tests": str(len(checks)),
            "failures": str(failures),
            "errors": "0",
            "skipped": "0",
        },
    )
    for chk in checks:
        tc = ET.SubElement(
            suite,
            "testcase",
            attrib={
                "classname": str(chk.get("classname") or "psycursis.ui_qa"),
                "name": str(chk.get("name") or "check"),
                "time": str(round(as_float(chk.get("duration_s") or 0.0), 4)),
            },
        )
        if not bool(chk.get("ok", True)):
            fail = ET.SubElement(
                tc,
                "failure",
                attrib={"message": redact_sensitive_text(str(chk.get("message") or "UI-QA check failed"))},
            )
            fail.text = redact_sensitive_text(str(chk.get("detail") or chk.get("message") or ""))

    xml_str = '<?xml version="1.0" encoding="utf-8"?>\n' + ET.tostring(suite, encoding="unicode") + "\n"
    return atomic_write_text(target, xml_str, encoding="utf-8")


def export_ui_qa_metrics(results: dict[str, object], out_path: Path | str) -> Path:
    """Export deterministic numeric UI-QA metrics JSON for Pawl ``json:<path>`` extractors."""
    metrics = {
        "a11y_min_score": as_float(results.get("a11y_min_score", 100.0)),
        "layout_overlap_total": as_int(results.get("layout_overlap_total", 0)),
        "screenshot_leak_pixels": as_int(results.get("screenshot_leak_pixels", 0)),
        "overlay_idle_raf_delta": as_int(results.get("overlay_idle_raf_delta", 0)),
        "overlay_active_draw_calls_16c": as_int(results.get("overlay_active_draw_calls_16c", 0)),
        "overlay_dom_nodes_16c": as_int(results.get("overlay_dom_nodes_16c", 0)),
        "matrix_min_ssim": as_float(results.get("matrix_min_ssim", 1.0)),
    }
    return atomic_write_json(out_path, metrics)


def export_trace_cinema_bundle(
    candidate_events: list[dict[str, object]],
    *,
    baseline_events: list[dict[str, object]] | None = None,
    pawl_report: dict[str, object] | None = None,
    out_path: Path | str,
    label: str = "Pawl Diff Bundle",
) -> Path:
    """Write a redacted 1-click Trace Cinema Ghost Diff bundle (`.psycursis-diff.json`)."""
    safe_cand: list[dict[str, object]] = [
        redact_sensitive_data(ev) for ev in (candidate_events or []) if isinstance(ev, dict)
    ]
    safe_base: list[dict[str, object]] = [
        redact_sensitive_data(ev) for ev in (baseline_events or []) if isinstance(ev, dict)
    ]
    safe_pawl: dict[str, object] | None = None
    if isinstance(pawl_report, dict):
        safe_pawl = normalize_pawl_report(pawl_report)
        safe_cand.append(
            {
                "type": "pawl_gate",
                "action": "pawl_gate",
                "agent": "PAWL",
                "status": "fail" if safe_pawl["blocked"] else "pass",
                "blocked": safe_pawl["blocked"],
                "tightened": safe_pawl["tightened"],
                "rules": safe_pawl["rules"],
                "conf": 1.0,
                "latency_ms": 0,
                "x": 0.5,
                "y": 0.5,
            }
        )
    bundle = {
        "format": "psycursis-diff-bundle-v1",
        "meta": {"label": redact_sensitive_text(str(label))[:80], "created_at": round(time.time(), 4)},
        "candidate": safe_cand,
        "baseline": safe_base,
        "pawl_report": safe_pawl,
    }
    return atomic_write_json(out_path, bundle)


__all__ = [
    "PAWL_REPO_URL",
    "PAWL_SCHEMA_VERSION",
    "PawlReportWatcher",
    "export_trace_cinema_bundle",
    "export_ui_qa_junit",
    "export_ui_qa_metrics",
    "normalize_pawl_report",
    "publish_pawl_verdict",
]
