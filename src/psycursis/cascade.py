"""Three-tier Sovereign Cognitive Cascade (System-0 -> System-1 -> System-2).

Zero external runtime dependencies (stdlib only) and zero ``Any`` annotations.
"""

from __future__ import annotations

import ipaddress
import json
import math
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Protocol, runtime_checkable
from urllib.parse import urlparse

from ._types import as_float, opt_dict


@runtime_checkable
class System1Oracle(Protocol):
    """Port for local open-weight model proposals at System-1."""

    def propose(self, context: dict[str, object]) -> dict[str, object]: ...


class InMemorySystem1Oracle:
    """Deterministic in-memory ``System1Oracle`` test adapter."""

    def __init__(
        self,
        responses: Sequence[dict[str, object]] | Mapping[str, dict[str, object]] | None = None,
        *,
        default_response: dict[str, object] | None = None,
    ) -> None:
        self._seq_responses: list[dict[str, object]] | None = None
        self._map_responses: dict[str, dict[str, object]] | None = None
        self._cursor: int = 0
        if isinstance(responses, Mapping):
            self._map_responses = {str(k): dict(v) for k, v in responses.items()}
        elif responses is not None:
            self._seq_responses = [dict(item) for item in responses]
        self._default_response: dict[str, object] = (
            dict(default_response)
            if default_response is not None
            else {"action": None, "confidence": 0.0, "reason": "no_response"}
        )
        self.calls: list[dict[str, object]] = []

    def propose(self, context: dict[str, object]) -> dict[str, object]:
        self.calls.append(dict(context))
        if self._map_responses is not None:
            for key_name in ("state_sig", "intent", "key"):
                raw_key = context.get(key_name)
                if raw_key is not None and str(raw_key) in self._map_responses:
                    return dict(self._map_responses[str(raw_key)])
            return dict(self._default_response)
        if self._seq_responses is not None and self._cursor < len(self._seq_responses):
            item = self._seq_responses[self._cursor]
            self._cursor += 1
            return dict(item)
        return dict(self._default_response)


def _is_local_or_private_host(host: str) -> bool:
    host_lower = host.lower()
    if host_lower == "localhost" or host_lower.endswith(".localhost"):
        return True
    try:
        addr = ipaddress.ip_address(host_lower)
    except ValueError:
        return False
    return addr.is_loopback or addr.is_private


def _validate_base_url(base_url: str, *, allow_remote_http: bool) -> str:
    cleaned = base_url.strip().rstrip("/")
    parsed = urlparse(cleaned)
    if parsed.scheme not in ("http", "https"):
        raise ValueError(f"Unsupported URL scheme in base_url={base_url!r}; expected http or https")
    host = parsed.hostname
    if not host:
        raise ValueError(f"Missing hostname in base_url={base_url!r}")
    if parsed.scheme == "http" and not allow_remote_http and not _is_local_or_private_host(host):
        raise ValueError(
            f"Refusing non-loopback/non-private plaintext HTTP base_url={base_url!r}"
        )
    return cleaned


class LocalOpenAiSystem1Oracle:
    """OpenAI-compatible HTTP client restricted to loopback/private hosts over plaintext HTTP."""

    def __init__(
        self,
        base_url: str,
        model: str = "local-cua",
        timeout_s: float = 5.0,
        *,
        allow_remote_http: bool = False,
        api_key: str | None = None,
    ) -> None:
        if timeout_s <= 0.0 or not math.isfinite(timeout_s):
            raise ValueError("timeout_s must be a positive finite number")
        self.base_url: str = _validate_base_url(base_url, allow_remote_http=allow_remote_http)
        self.model: str = model
        self.timeout_s: float = float(timeout_s)
        self._api_key: str | None = api_key

    def _completions_url(self) -> str:
        if self.base_url.endswith("/chat/completions"):
            return self.base_url
        if self.base_url.endswith("/v1"):
            return f"{self.base_url}/chat/completions"
        return f"{self.base_url}/v1/chat/completions"

    def propose(self, context: dict[str, object]) -> dict[str, object]:
        payload = {
            "model": self.model,
            "messages": [
                {
                    "role": "system",
                    "content": "Respond with a JSON object containing action, confidence, and reason.",
                },
                {
                    "role": "user",
                    "content": json.dumps(context, separators=(",", ":"), sort_keys=True),
                },
            ],
            "temperature": 0.0,
        }
        headers: dict[str, str] = {"Content-Type": "application/json"}
        if self._api_key:
            headers["Authorization"] = f"Bearer {self._api_key}"
        url = self._completions_url()
        req = urllib.request.Request(
            url,
            data=json.dumps(payload, separators=(",", ":")).encode("utf-8"),
            headers=headers,
            method="POST",
        )
        host = urlparse(url).hostname or ""
        try:
            if _is_local_or_private_host(host):
                opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
                with opener.open(req, timeout=self.timeout_s) as resp:
                    raw_body: bytes = resp.read()
            else:
                with urllib.request.urlopen(req, timeout=self.timeout_s) as resp:
                    raw_body = resp.read()
            decoded: object = json.loads(raw_body.decode("utf-8"))
        except (urllib.error.URLError, OSError, TimeoutError, ValueError) as exc:
            return {"action": None, "confidence": 0.0, "reason": f"oracle_error:{type(exc).__name__}"}

        if not isinstance(decoded, dict):
            return {"action": None, "confidence": 0.0, "reason": "oracle_error:InvalidResponse"}

        candidate: dict[str, object] = decoded
        choices = decoded.get("choices")
        if isinstance(choices, list) and choices:
            first = choices[0]
            if isinstance(first, dict):
                message = first.get("message")
                if isinstance(message, dict):
                    content = message.get("content")
                    if isinstance(content, str):
                        try:
                            parsed_content: object = json.loads(content)
                        except ValueError:
                            return {"action": None, "confidence": 0.0, "reason": "oracle_error:InvalidJsonContent"}
                        if isinstance(parsed_content, dict):
                            candidate = parsed_content

        action = opt_dict(candidate.get("action")) if "action" in candidate else None
        raw_conf = candidate.get("confidence", 0.0)
        try:
            confidence = as_float(raw_conf)
        except (TypeError, ValueError):
            confidence = 0.0
        reason = str(candidate.get("reason", "local_openai"))
        return {"action": action, "confidence": confidence, "reason": reason}


@dataclass(frozen=True)
class CascadeDecision:
    """Decision record produced by ``CognitiveCascade.decide``."""

    tier: str
    action: dict[str, object] | None
    confidence: float
    reason: str
    latency_ms: float


def _extract_proposal(
    result: dict[str, object],
    *,
    default_confidence: float,
    default_reason: str,
) -> tuple[dict[str, object] | None, float, str]:
    if "action" in result:
        raw_action = result.get("action")
        action = dict(raw_action) if isinstance(raw_action, dict) else None
    else:
        action = dict(result)
    raw_conf = result.get("confidence", default_confidence)
    try:
        confidence = as_float(raw_conf)
    except (TypeError, ValueError):
        confidence = 0.0
    reason = str(result.get("reason", default_reason))
    return action, confidence, reason


class CognitiveCascade:
    """Routes decisions through System-0 -> System-1 -> System-2 with sovereignty metrics."""

    def __init__(
        self,
        system0_fn: Callable[[dict[str, object]], dict[str, object] | None],
        system1_oracle: System1Oracle | None = None,
        confidence_threshold: float = 0.65,
    ) -> None:
        if not math.isfinite(confidence_threshold) or not (0.0 <= confidence_threshold <= 1.0):
            raise ValueError("confidence_threshold must be finite and within [0.0, 1.0]")
        self._system0_fn: Callable[[dict[str, object]], dict[str, object] | None] = system0_fn
        self._system1_oracle: System1Oracle | None = system1_oracle
        self.confidence_threshold: float = float(confidence_threshold)
        self._counts: dict[str, int] = {"system0": 0, "system1": 0, "system2": 0}

    def decide(self, context: dict[str, object]) -> CascadeDecision:
        """Evaluate System-0, then System-1, else escalate to System-2."""
        start_ns = time.perf_counter_ns()
        s0_res = self._system0_fn(context)
        escalate_conf = 0.0
        escalate_reason = "system0_miss"
        if s0_res is not None:
            action, conf, reason = _extract_proposal(
                s0_res,
                default_confidence=1.0,
                default_reason="system0_hit",
            )
            if action is not None and conf >= self.confidence_threshold:
                self._counts["system0"] += 1
                return CascadeDecision(
                    tier="system0",
                    action=action,
                    confidence=conf,
                    reason=reason,
                    latency_ms=(time.perf_counter_ns() - start_ns) / 1_000_000.0,
                )
            escalate_conf = conf
            escalate_reason = f"system0_below_threshold:{reason}"

        if self._system1_oracle is not None:
            s1_res = self._system1_oracle.propose(context)
            action, conf, reason = _extract_proposal(
                s1_res,
                default_confidence=0.0,
                default_reason="system1_proposal",
            )
            if action is not None and conf >= self.confidence_threshold:
                self._counts["system1"] += 1
                return CascadeDecision(
                    tier="system1",
                    action=action,
                    confidence=conf,
                    reason=reason,
                    latency_ms=(time.perf_counter_ns() - start_ns) / 1_000_000.0,
                )
            escalate_conf = conf
            escalate_reason = f"system1_below_threshold:{reason}"
        else:
            escalate_reason = f"{escalate_reason}:no_system1_oracle"

        self._counts["system2"] += 1
        return CascadeDecision(
            tier="system2",
            action=None,
            confidence=escalate_conf,
            reason=escalate_reason,
            latency_ms=(time.perf_counter_ns() - start_ns) / 1_000_000.0,
        )

    def stats(self) -> dict[str, object]:
        """Return per-tier counts and ``local_sovereignty_ratio`` = ``(s0 + s1) / total``."""
        s0 = self._counts["system0"]
        s1 = self._counts["system1"]
        s2 = self._counts["system2"]
        total = s0 + s1 + s2
        ratio = (s0 + s1) / float(total) if total > 0 else 0.0
        return {
            "counts": {"system0": s0, "system1": s1, "system2": s2},
            "total": total,
            "local_sovereignty_ratio": ratio,
        }
