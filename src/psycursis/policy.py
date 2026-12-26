"""Coordinator-level security policy, secret redaction, and invisible-text filtering."""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass
from typing import overload

from .jev import is_destructive_label, is_url_allowed

_INVISIBLE_CHARS_RE = re.compile(r"[\u200b-\u200f\u202a-\u202e\u2060-\u206f\ufeff]")

_SECRET_PATTERNS = (
    re.compile(r"(Bearer\s+)[A-Za-z0-9._\-+/=]{8,}", re.IGNORECASE),
    re.compile(r"\bsk-[A-Za-z0-9_\-]{12,}\b"),
    re.compile(r"\bghp_[A-Za-z0-9]{12,}\b"),
    re.compile(r"\bAIza[0-9A-Za-z_\-]{16,}\b"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"\bxox[baprs]-[A-Za-z0-9-]+\b"),
    re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b"),
)

_SECRET_QUICK_RE = re.compile(r"Bearer\s|sk-|ghp_|AIza|AKIA|xox[baprs]-|eyJ", re.IGNORECASE)

_SENSITIVE_KEY_RE = re.compile(
    r"(password|passwd|secret|token|api[_-]?key|authorization|set-cookie|cookie)",
    re.IGNORECASE,
)


@dataclass
class SecurityPolicy:
    """Enforced security and redaction boundaries across all coordinator actions."""

    allowed_hosts: list[str] | None = None
    block_destructive: bool = False
    redact_secrets: bool = True
    default_lease_ttl_s: float | None = None
    max_lease_ttl_s: float = 3600.0

    def to_dict(self) -> dict[str, object]:
        return asdict(self)


def strip_invisible_chars(text: str) -> str:
    """Remove zero-width and BiDi control characters used in prompt-injection tricks."""
    if text.isascii():
        return text
    return _INVISIBLE_CHARS_RE.sub("", text)


def redact_sensitive_text(text: str) -> str:
    """Mask common bearer tokens and API keys inside arbitrary text."""
    out = strip_invisible_chars(text)
    if len(out) < 6 or _SECRET_QUICK_RE.search(out) is None:
        return out
    out = _SECRET_PATTERNS[0].sub(r"\1[REDACTED]", out)
    for pat in _SECRET_PATTERNS[1:]:
        out = pat.sub("[REDACTED]", out)
    return out


@overload
def redact_sensitive_data(obj: str) -> str: ...
@overload
def redact_sensitive_data(obj: dict[str, object]) -> dict[str, object]: ...
@overload
def redact_sensitive_data(obj: list[dict[str, object]]) -> list[dict[str, object]]: ...
@overload
def redact_sensitive_data(obj: list[object]) -> list[object]: ...
@overload
def redact_sensitive_data(obj: object) -> object: ...
def redact_sensitive_data(obj: object) -> object:
    """Recursively mask sensitive dictionary keys and token-like strings."""
    if isinstance(obj, str):
        return redact_sensitive_text(obj)
    if obj is None or type(obj) in (int, float, bool):
        return obj
    if isinstance(obj, dict):
        result: dict[str, object] = {}
        for k, v in obj.items():
            key_str = str(k)
            if isinstance(v, (str, bytes)) and len(v) > 0 and _SENSITIVE_KEY_RE.search(key_str):
                result[key_str] = "[REDACTED]"
            else:
                result[key_str] = redact_sensitive_data(v)
        return result
    if isinstance(obj, list):
        return [redact_sensitive_data(item) for item in obj]
    if isinstance(obj, tuple):
        return [redact_sensitive_data(item) for item in obj]
    return obj


def enforce_url_policy(url: str, allowed_hosts: list[str] | None) -> None:
    """Raise PermissionError when `url` falls outside the configured host allowlist."""
    if not is_url_allowed(url, allowed_hosts):
        raise PermissionError(f"URL {url!r} is outside allowed_hosts={allowed_hosts!r}")


def enforce_destructive_policy(
    label: str | None,
    policy: SecurityPolicy,
    allow_destructive: bool = False,
) -> None:
    """Raise PermissionError when destructive gating blocks an element interaction."""
    if policy.block_destructive and not allow_destructive and is_destructive_label(label):
        raise PermissionError(
            f"Action on destructive target {label!r} blocked by SecurityPolicy.block_destructive"
        )
