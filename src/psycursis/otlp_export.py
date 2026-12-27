"""Zero-dependency OTLP/HTTP JSON exporter targeting Devour and standard collectors.

Follows Devour SPEC.md H1-H3 & A6:
- Opt-in only (disabled unless ``--otlp-endpoint`` or OTLP env var is set).
- Bounded FIFO ``drop_oldest`` queues so telemetry never stalls cursor actions.
- Exact OTLP/HTTP JSON types: integer ``kind``/``status.code``, lowercase hex IDs,
  decimal string Unix nanosecond timestamps & ``intValue``, finite floats,
  JSON booleans, and secret redaction prior to egress.
- Strict acyclic leaf: imports only stdlib + ``._version`` + ``.policy``.
"""

from __future__ import annotations

import argparse
import asyncio
import ipaddress
import json
import math
import os
import re
import secrets
import time
import urllib.error
import urllib.request
from collections import deque
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from urllib.parse import urlsplit

from ._version import __version__
from .policy import redact_sensitive_data, redact_sensitive_text

OtlpScalar = str | int | float | bool
OtlpTransportFn = Callable[[str, bytes, dict[str, str], float], int]

_SIGNAL_SUFFIXES: tuple[str, ...] = ("/v1/traces", "/v1/logs", "/v1/metrics")
_METADATA_HOSTS: frozenset[str] = frozenset(
    {"metadata.google.internal", "metadata.goog", "169.254.169.254"}
)
_KV_SECRET_RE = re.compile(
    r"(?i)\b(password|passwd|secret|api[_-]?key|access[_-]?token|refresh[_-]?token|auth[_-]?token)(\s*[:=]\s*)([^\s,;\"']+)"
)


def _redact_text(value: str) -> str:
    return _KV_SECRET_RE.sub(r"\1\2[REDACTED]", redact_sensitive_text(value))


def _has_ctl_or_space(value: str) -> bool:
    return any(ord(ch) < 33 or ord(ch) == 127 for ch in value)


def _is_blocked_ip(host: str) -> bool:
    cleaned = host.strip().strip("[]")
    if "%" in cleaned:
        cleaned = cleaned.split("%", 1)[0]
    try:
        addr = ipaddress.ip_address(cleaned)
    except ValueError:
        return False
    if isinstance(addr, ipaddress.IPv6Address):
        if addr.is_link_local or addr.is_private and not addr.is_loopback:
            # Allow loopback ::1; reject fe80::/10 and fc00::/7 ULA.
            return True
        if addr.ipv4_mapped is not None:
            return addr.ipv4_mapped.is_link_local
        return False
    return addr.is_link_local


def validate_otlp_endpoint(raw_url: str) -> str:
    """Validate and normalize an OTLP/HTTP base URL (stripping signal suffixes)."""
    cleaned = raw_url.strip()
    if not cleaned:
        raise ValueError("OTLP endpoint must not be empty")
    if _has_ctl_or_space(cleaned) or "\\" in cleaned:
        raise ValueError("OTLP endpoint contains disallowed control characters, spaces, or backslash")
    parsed = urlsplit(cleaned)
    scheme = parsed.scheme.lower()
    if scheme not in {"http", "https"}:
        raise ValueError(f"OTLP endpoint must use http or https scheme, got {scheme!r}")
    if parsed.username is not None or parsed.password is not None or "@" in parsed.netloc:
        raise ValueError("OTLP endpoint must not contain userinfo")
    host = (parsed.hostname or "").rstrip(".").lower()
    if not host:
        raise ValueError("OTLP endpoint must include a valid hostname")
    if host in _METADATA_HOSTS or _is_blocked_ip(host):
        raise ValueError(f"OTLP endpoint host {host!r} is blocked (link-local/metadata/ULA)")
    if parsed.query or parsed.fragment:
        raise ValueError("OTLP endpoint must not include query string or fragment")
    path = parsed.path.rstrip("/")
    for suffix in _SIGNAL_SUFFIXES:
        if path.endswith(suffix):
            path = path[: -len(suffix)].rstrip("/")
            break
    netloc = parsed.netloc
    return f"{scheme}://{netloc}{path}"


def new_trace_id() -> str:
    """Return a 32-char lowercase hex W3C Trace ID."""
    return secrets.token_hex(16)


def new_span_id() -> str:
    """Return a 16-char lowercase hex W3C Span ID."""
    return secrets.token_hex(8)


def _finite_float(val: float) -> float:
    f = float(val)
    return f if math.isfinite(f) else 0.0


def _encode_any_value(value: object) -> dict[str, object]:
    if isinstance(value, bool):
        return {"boolValue": value}
    if isinstance(value, int):
        return {"intValue": str(value)}
    if isinstance(value, float):
        return {"doubleValue": _finite_float(value)}
    safe = _redact_text(str(value))
    return {"stringValue": safe}


def _encode_attributes(attrs: Mapping[str, object]) -> list[dict[str, object]]:
    redacted = redact_sensitive_data(dict(attrs))
    out: list[dict[str, object]] = []
    if not isinstance(redacted, Mapping):
        return out
    for key, val in redacted.items():
        if val is None:
            continue
        k = _redact_text(str(key))
        out.append({"key": k, "value": _encode_any_value(val)})
    return out


def _normalize_hex_id(raw: str, length: int) -> str:
    cleaned = raw.strip().lower()
    if len(cleaned) == length and all(c in "0123456789abcdef" for c in cleaned):
        return cleaned
    return secrets.token_hex(length // 2)


@dataclass(frozen=True)
class OtlpConfig:
    """Configuration for opt-in OTLP/HTTP JSON export."""

    endpoint: str
    bearer_token: str | None = None
    service_name: str = "psycursis"
    environment: str = "local"
    flush_interval_s: float = 1.0
    max_queue_size: int = 512
    batch_size: int = 64
    timeout_s: float = 2.0

    def __post_init__(self) -> None:
        object.__setattr__(self, "endpoint", validate_otlp_endpoint(self.endpoint))
        if self.bearer_token is not None:
            tok = self.bearer_token.strip()
            if not tok or any(ord(ch) < 32 or ord(ch) == 127 for ch in tok):
                raise ValueError("OTLP bearer token must be non-empty without control characters")
            object.__setattr__(self, "bearer_token", tok)
        object.__setattr__(self, "max_queue_size", max(1, min(100_000, int(self.max_queue_size))))
        object.__setattr__(self, "batch_size", max(1, min(1024, int(self.batch_size))))
        object.__setattr__(self, "timeout_s", max(0.1, min(2.0, float(self.timeout_s))))
        object.__setattr__(self, "flush_interval_s", max(0.05, min(60.0, float(self.flush_interval_s))))

    @classmethod
    def from_env(
        cls,
        *,
        endpoint: str | None = None,
        bearer_token: str | None = None,
        service_name: str | None = None,
        environment: str | None = None,
    ) -> OtlpConfig | None:
        """Build an OtlpConfig from CLI overrides or environment variables (returns None if off)."""
        raw_ep = (
            endpoint
            or os.environ.get("PSYCURSIS_OTLP_ENDPOINT")
            or os.environ.get("OTEL_EXPORTER_OTLP_ENDPOINT")
            or ""
        ).strip()
        if not raw_ep:
            return None
        raw_tok = (
            bearer_token
            or os.environ.get("PSYCURSIS_OTLP_BEARER_TOKEN")
            or ""
        ).strip() or None
        svc = (
            service_name
            or os.environ.get("OTEL_SERVICE_NAME")
            or "psycursis"
        ).strip() or "psycursis"
        env_name = (
            environment
            or os.environ.get("PSYCURSIS_ENV")
            or "local"
        ).strip() or "local"
        return cls(
            endpoint=raw_ep,
            bearer_token=raw_tok,
            service_name=svc,
            environment=env_name,
        )


@dataclass(frozen=True)
class OtlpSpan:
    """Single OTLP/HTTP JSON span record."""

    name: str
    trace_id: str
    span_id: str
    start_ns: int
    end_ns: int
    kind: int = 2
    status_code: int = 1
    status_message: str = ""
    parent_span_id: str | None = None
    attributes: dict[str, OtlpScalar] = field(default_factory=dict)


@dataclass(frozen=True)
class OtlpLogRecord:
    """Single OTLP/HTTP JSON log record."""

    body: str
    time_ns: int
    severity_number: int = 9
    severity_text: str = "INFO"
    trace_id: str | None = None
    span_id: str | None = None
    attributes: dict[str, OtlpScalar] = field(default_factory=dict)


@dataclass(frozen=True)
class OtlpMetricPoint:
    """Single monotonic cumulative counter point for OTLP/HTTP JSON metrics."""

    name: str
    value: float
    time_ns: int
    unit: str = "1"
    attributes: dict[str, OtlpScalar] = field(default_factory=dict)


def _resource_block(service_name: str, environment: str) -> dict[str, object]:
    return {
        "attributes": _encode_attributes(
            {
                "service.name": service_name,
                "service.version": __version__,
                "deployment.environment.name": environment,
                "psycursis.runtime": "python",
            }
        )
    }


def _scope_block() -> dict[str, str]:
    return {"name": "psycursis", "version": __version__}


def encode_traces_payload(
    spans: Sequence[OtlpSpan],
    *,
    service_name: str = "psycursis",
    environment: str = "local",
) -> bytes:
    """Encode spans into Devour H3-compliant OTLP/HTTP JSON bytes."""
    encoded_spans: list[dict[str, object]] = []
    for sp in spans:
        start_ns = max(0, int(sp.start_ns))
        end_ns = max(start_ns, int(sp.end_ns))
        status_obj: dict[str, object] = {"code": 2 if sp.status_code == 2 else 1}
        if sp.status_code == 2 and sp.status_message:
            status_obj["message"] = _redact_text(sp.status_message)
        item: dict[str, object] = {
            "traceId": _normalize_hex_id(sp.trace_id, 32),
            "spanId": _normalize_hex_id(sp.span_id, 16),
            "name": _redact_text(sp.name),
            "kind": 2 if sp.kind == 2 else 1,
            "startTimeUnixNano": str(start_ns),
            "endTimeUnixNano": str(end_ns),
            "attributes": _encode_attributes(sp.attributes),
            "status": status_obj,
        }
        if sp.parent_span_id:
            item["parentSpanId"] = _normalize_hex_id(sp.parent_span_id, 16)
        encoded_spans.append(item)
    payload: dict[str, object] = {
        "resourceSpans": [
            {
                "resource": _resource_block(service_name, environment),
                "scopeSpans": [{"scope": _scope_block(), "spans": encoded_spans}],
            }
        ]
    }
    return json.dumps(payload, separators=(",", ":"), ensure_ascii=True).encode("utf-8")


def encode_logs_payload(
    records: Sequence[OtlpLogRecord],
    *,
    service_name: str = "psycursis",
    environment: str = "local",
) -> bytes:
    """Encode log records into Devour H3-compliant OTLP/HTTP JSON bytes."""
    encoded_logs: list[dict[str, object]] = []
    for rec in records:
        sev_num = rec.severity_number if rec.severity_number in {9, 13, 17} else 9
        sev_txt = rec.severity_text if rec.severity_text in {"INFO", "WARN", "ERROR"} else "INFO"
        item: dict[str, object] = {
            "timeUnixNano": str(max(0, int(rec.time_ns))),
            "severityNumber": sev_num,
            "severityText": sev_txt,
            "body": {"stringValue": _redact_text(rec.body)},
            "attributes": _encode_attributes(rec.attributes),
        }
        if rec.trace_id:
            item["traceId"] = _normalize_hex_id(rec.trace_id, 32)
        if rec.span_id:
            item["spanId"] = _normalize_hex_id(rec.span_id, 16)
        encoded_logs.append(item)
    payload: dict[str, object] = {
        "resourceLogs": [
            {
                "resource": _resource_block(service_name, environment),
                "scopeLogs": [{"scope": _scope_block(), "logRecords": encoded_logs}],
            }
        ]
    }
    return json.dumps(payload, separators=(",", ":"), ensure_ascii=True).encode("utf-8")


def encode_metrics_payload(
    points: Sequence[OtlpMetricPoint],
    *,
    service_name: str = "psycursis",
    environment: str = "local",
) -> bytes:
    """Encode monotonic counter points into Devour H3-compliant OTLP/HTTP JSON bytes."""
    encoded_metrics: list[dict[str, object]] = []
    for pt in points:
        encoded_metrics.append(
            {
                "name": redact_sensitive_text(pt.name),
                "unit": pt.unit,
                "sum": {
                    "aggregationTemporality": 2,
                    "isMonotonic": True,
                    "dataPoints": [
                        {
                            "timeUnixNano": str(max(0, int(pt.time_ns))),
                            "asDouble": _finite_float(pt.value),
                            "attributes": _encode_attributes(pt.attributes),
                        }
                    ],
                },
            }
        )
    payload: dict[str, object] = {
        "resourceMetrics": [
            {
                "resource": _resource_block(service_name, environment),
                "scopeMetrics": [{"scope": _scope_block(), "metrics": encoded_metrics}],
            }
        ]
    }
    return json.dumps(payload, separators=(",", ":"), ensure_ascii=True).encode("utf-8")


def _default_http_post(url: str, body: bytes, headers: dict[str, str], timeout_s: float) -> int:
    req = urllib.request.Request(url, data=body, headers=headers, method="POST")
    # Bypass HTTP proxy env vars for loopback collectors (e.g. local Devour on 127.0.0.1:4318).
    parsed = urlsplit(url)
    host = (parsed.hostname or "").strip("[]").lower()
    opener = (
        urllib.request.build_opener(urllib.request.ProxyHandler({}))
        if host in {"127.0.0.1", "localhost", "::1"}
        else urllib.request.build_opener()
    )
    try:
        with opener.open(req, timeout=timeout_s) as resp:
            status = getattr(resp, "status", 200)
            return int(status)
    except urllib.error.HTTPError as exc:
        return int(exc.code)


class OtlpJsonExporter:
    """Non-blocking bounded OTLP/HTTP JSON batch exporter."""

    def __init__(
        self,
        config: OtlpConfig,
        *,
        transport_fn: OtlpTransportFn | None = None,
    ) -> None:
        self.config = config
        self._transport: OtlpTransportFn = transport_fn if transport_fn is not None else _default_http_post
        self._spans: deque[OtlpSpan] = deque(maxlen=config.max_queue_size)
        self._logs: deque[OtlpLogRecord] = deque(maxlen=config.max_queue_size)
        self.exported_spans: int = 0
        self.dropped_spans: int = 0
        self.exported_logs: int = 0
        self.dropped_logs: int = 0
        self.export_errors: int = 0

    def record_span(self, span: OtlpSpan) -> None:
        """Enqueue a span (drop_oldest when full)."""
        if len(self._spans) >= self.config.max_queue_size:
            self.dropped_spans += 1
        self._spans.append(span)

    def record_log(self, record: OtlpLogRecord) -> None:
        """Enqueue a log record (drop_oldest when full)."""
        if len(self._logs) >= self.config.max_queue_size:
            self.dropped_logs += 1
        self._logs.append(record)

    def _headers(self) -> dict[str, str]:
        hdrs = {"Content-Type": "application/json"}
        if self.config.bearer_token:
            hdrs["Authorization"] = f"Bearer {self.config.bearer_token}"
        return hdrs

    def _post_with_retry(self, path: str, body: bytes) -> bool:
        url = f"{self.config.endpoint}{path}"
        hdrs = self._headers()
        for attempt in range(2):
            try:
                status = self._transport(url, body, hdrs, self.config.timeout_s)
            except OSError:
                self.export_errors += 1
                return False
            if 200 <= status < 300:
                return True
            if status in {429, 503} and attempt == 0:
                continue
            self.export_errors += 1
            return False
        self.export_errors += 1
        return False

    def flush_once(self) -> dict[str, int]:
        """Flush up to ``batch_size`` queued spans and logs to the OTLP endpoint."""
        sent_spans = 0
        sent_logs = 0
        span_batch: list[OtlpSpan] = []
        while self._spans and len(span_batch) < self.config.batch_size:
            span_batch.append(self._spans.popleft())
        if span_batch:
            body = encode_traces_payload(
                span_batch,
                service_name=self.config.service_name,
                environment=self.config.environment,
            )
            if self._post_with_retry("/v1/traces", body):
                sent_spans = len(span_batch)
                self.exported_spans += sent_spans
            else:
                self.dropped_spans += len(span_batch)

        log_batch: list[OtlpLogRecord] = []
        while self._logs and len(log_batch) < self.config.batch_size:
            log_batch.append(self._logs.popleft())
        if log_batch:
            body = encode_logs_payload(
                log_batch,
                service_name=self.config.service_name,
                environment=self.config.environment,
            )
            if self._post_with_retry("/v1/logs", body):
                sent_logs = len(log_batch)
                self.exported_logs += sent_logs
            else:
                self.dropped_logs += len(log_batch)
        return {"spans": sent_spans, "logs": sent_logs}

    def export_metrics_snapshot(self, metrics: Mapping[str, float]) -> bool:
        """Push a snapshot of cumulative counters to ``POST /v1/metrics``."""
        now_ns = time.time_ns()
        pts = [
            OtlpMetricPoint(name=str(k), value=float(v), time_ns=now_ns)
            for k, v in metrics.items()
        ]
        if not pts:
            return True
        body = encode_metrics_payload(
            pts,
            service_name=self.config.service_name,
            environment=self.config.environment,
        )
        return self._post_with_retry("/v1/metrics", body)

    async def run_flush_loop(self, stop_event: asyncio.Event) -> None:
        """Periodically flush batches in a worker thread until ``stop_event`` is set."""
        while not stop_event.is_set():
            try:
                await asyncio.wait_for(stop_event.wait(), timeout=self.config.flush_interval_s)
            except TimeoutError:
                pass
            await asyncio.to_thread(self.flush_once)
        while self._spans or self._logs:
            await asyncio.to_thread(self.flush_once)

    def stats(self) -> dict[str, int | str | bool]:
        """Return exporter counters and status for diagnostics and ``/metrics``."""
        return {
            "enabled": True,
            "endpoint": self.config.endpoint,
            "queued_spans": len(self._spans),
            "queued_logs": len(self._logs),
            "exported_spans": self.exported_spans,
            "dropped_spans": self.dropped_spans,
            "exported_logs": self.exported_logs,
            "dropped_logs": self.dropped_logs,
            "export_errors": self.export_errors,
        }


def record_tool_otlp(
    coordinator: object,
    name: str,
    args: Mapping[str, object],
    start_ns: int,
    trace_id: str,
    span_id: str,
    *,
    result: Mapping[str, object] | None = None,
    error_message: str | None = None,
) -> None:
    """Emit a span (and linked log on error/policy block/escalation) when OTLP is attached."""
    exporter = getattr(coordinator, "_otlp_exporter", None)
    if exporter is None or not callable(getattr(exporter, "record_span", None)):
        return
    end_ns = time.time_ns()
    attrs: dict[str, OtlpScalar] = {"psycursis.tool": name}
    for src_key, dst_key in (
        ("cursor_id", "psycursis.cursor_id"),
        ("seat_id", "psycursis.seat_id"),
        ("action", "psycursis.action"),
    ):
        raw_val = args.get(src_key)
        if isinstance(raw_val, str) and raw_val:
            attrs[dst_key] = raw_val
    if error_message is not None:
        attrs["psycursis.ok"] = False
        exporter.record_span(
            OtlpSpan(
                name=f"mcp.{name}",
                trace_id=trace_id,
                span_id=span_id,
                start_ns=start_ns,
                end_ns=end_ns,
                kind=2,
                status_code=2,
                status_message=error_message,
                attributes=attrs,
            )
        )
        exporter.record_log(
            OtlpLogRecord(
                body=f"tool {name} failed: {error_message}",
                time_ns=end_ns,
                severity_number=17,
                severity_text="ERROR",
                trace_id=trace_id,
                span_id=span_id,
                attributes=attrs,
            )
        )
        return
    res = result or {}
    ok_flag = bool(res.get("ok", True))
    taint_blocked = bool(res.get("taint_violation", False)) or res.get("status") == "blocked"
    attrs["psycursis.ok"] = ok_flag
    if taint_blocked:
        attrs["psycursis.taint_blocked"] = True
    receipt_hash = res.get("receipt_hash")
    if isinstance(receipt_hash, str) and receipt_hash:
        attrs["psycursis.receipt_hash"] = receipt_hash
    cascade_tier = res.get("tier")
    if isinstance(cascade_tier, str) and cascade_tier:
        attrs["psycursis.cascade_tier"] = cascade_tier
    err_msg = str(res.get("error") or "") if (not ok_flag or taint_blocked) else ""
    exporter.record_span(
        OtlpSpan(
            name=f"mcp.{name}",
            trace_id=trace_id,
            span_id=span_id,
            start_ns=start_ns,
            end_ns=end_ns,
            kind=2,
            status_code=2 if (not ok_flag or taint_blocked) else 1,
            status_message=err_msg,
            attributes=attrs,
        )
    )
    if taint_blocked or not ok_flag:
        exporter.record_log(
            OtlpLogRecord(
                body=f"tool {name} blocked/error: {err_msg or 'ok=false'}",
                time_ns=end_ns,
                severity_number=17,
                severity_text="ERROR",
                trace_id=trace_id,
                span_id=span_id,
                attributes=attrs,
            )
        )
    elif name == "coop_set_human_bubble" or res.get("status") == "escalated":
        exporter.record_log(
            OtlpLogRecord(
                body=f"tool {name} escalation/room event",
                time_ns=end_ns,
                severity_number=9,
                severity_text="INFO",
                trace_id=trace_id,
                span_id=span_id,
                attributes=attrs,
            )
        )


def add_otlp_args(parser: argparse.ArgumentParser) -> None:
    """Register opt-in OTLP/HTTP JSON export CLI flags."""
    parser.add_argument(
        "--otlp-endpoint",
        default=None,
        help="Optional OTLP/HTTP JSON base URL (e.g. http://127.0.0.1:4318 for Devour).",
    )
    parser.add_argument(
        "--otlp-bearer-token",
        default=None,
        help="Optional Bearer token for OTLP ingest (falls back to PSYCURSIS_OTLP_BEARER_TOKEN).",
    )
    parser.add_argument(
        "--otlp-service-name",
        default=None,
        help="OTLP resource service.name (default: psycursis or OTEL_SERVICE_NAME).",
    )
    parser.add_argument(
        "--otlp-env",
        default=None,
        help="OTLP deployment.environment.name (default: local or PSYCURSIS_ENV).",
    )


def attach_otlp_exporter(
    args: argparse.Namespace,
    coordinator: object,
    stop_event: asyncio.Event,
) -> asyncio.Task[object] | None:
    """Attach an OtlpJsonExporter to ``coordinator`` when configured, returning its flush task."""
    cfg = OtlpConfig.from_env(
        endpoint=getattr(args, "otlp_endpoint", None),
        bearer_token=getattr(args, "otlp_bearer_token", None),
        service_name=getattr(args, "otlp_service_name", None),
        environment=getattr(args, "otlp_env", None),
    )
    if cfg is None:
        return None
    exporter = OtlpJsonExporter(cfg)
    setattr(coordinator, "_otlp_exporter", exporter)
    return asyncio.create_task(exporter.run_flush_loop(stop_event))
