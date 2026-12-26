"""HTTP header parsing, Origin/Host validation, and CORS helpers.

Zero external runtime dependencies and zero ``Any`` annotations.
"""

from __future__ import annotations

import hmac
import urllib.parse

MAX_SSE_SUBSCRIBERS = 64
MAX_CONCURRENT_CONNECTIONS = 128

_LOOPBACK_HOSTS: frozenset[str] = frozenset({"127.0.0.1", "localhost", "::1"})
_MUTATING_METHODS: frozenset[str] = frozenset({"POST", "PUT", "PATCH", "DELETE"})


def has_control_or_non_ascii(value: str) -> bool:
    """Return True if ``value`` contains CR, LF, CTL chars, DEL, or non-ASCII bytes."""
    for ch in value:
        code = ord(ch)
        if code < 0x20 or code == 0x7F or code >= 0x80:
            return True
    return False


def has_header_ctl(value: str) -> bool:
    """Return True if ``value`` contains CR, LF, or NUL/control characters."""
    for ch in value:
        code = ord(ch)
        if code < 0x20 or code == 0x7F:
            return True
    return False


def split_http_head_lines(raw_head: bytes) -> list[str] | None:
    """Split an HTTP/1.x request head strictly on CRLF, rejecting bare CR or LF smuggling."""
    text = raw_head.decode("latin1")
    if text.endswith("\r\n\r\n"):
        text = text[:-4]
    elif text.endswith("\r\n"):
        text = text[:-2]
    stripped = text.replace("\r\n", "")
    if "\r" in stripped or "\n" in stripped:
        return None
    return text.split("\r\n")


def parse_http_headers(
    lines: list[str],
    max_header_lines: int,
) -> tuple[dict[str, str], int | None, tuple[int, str, bytes] | None]:
    """Parse HTTP headers strictly, rejecting smuggling, bad Content-Length, or chunked TE."""
    headers: dict[str, str] = {}
    content_length_val: int | None = None
    header_count = 0
    for line in lines:
        if not line:
            continue
        if ":" not in line:
            return headers, None, (400, "Bad Request", b'{"error":"Malformed header line"}')
        header_count += 1
        if header_count > max_header_lines:
            return headers, None, (431, "Request Header Fields Too Large", b'{"error":"Too many headers"}')
        k, v = line.split(":", 1)
        if not k or any(ch.isspace() for ch in k) or has_control_or_non_ascii(k):
            return headers, None, (400, "Bad Request", b'{"error":"Invalid header name"}')
        key = k.lower()
        val = v.strip()
        if has_header_ctl(val):
            return headers, None, (400, "Bad Request", b'{"error":"Invalid header value"}')
        if key == "content-length":
            try:
                parsed_len = int(val)
            except ValueError:
                parsed_len = -1
            if parsed_len < 0:
                return headers, None, (400, "Bad Request", b'{"error":"Invalid Content-Length"}')
            if content_length_val is not None and content_length_val != parsed_len:
                return headers, None, (400, "Bad Request", b'{"error":"Conflicting Content-Length headers"}')
            content_length_val = parsed_len
        elif key == "transfer-encoding" and "chunked" in val.lower():
            return headers, None, (501, "Not Implemented", b'{"error":"Chunked Transfer-Encoding not supported"}')
        elif key == "host" and "host" in headers:
            return headers, None, (400, "Bad Request", b'{"error":"Duplicate Host header"}')
        headers[key] = val
    return headers, content_length_val, None


def is_origin_allowed(origin: str | None, allowed_origins: frozenset[str]) -> bool:
    """Validate an HTTP Origin header strictly; reject null, empty, CTL, non-ASCII, and foreign hosts."""
    if origin is None:
        return True
    if has_control_or_non_ascii(origin):
        return False
    normalized = origin.strip().rstrip("/")
    if not normalized or normalized.lower() == "null":
        return False
    if "\\" in normalized:
        return False
    if normalized in allowed_origins:
        return True
    try:
        parsed = urllib.parse.urlparse(normalized)
    except ValueError:
        return False
    if parsed.scheme.lower() not in {"http", "https"}:
        return False
    if parsed.username is not None or parsed.password is not None:
        return False
    if parsed.path not in ("", "/") or parsed.query or parsed.fragment:
        return False
    hostname = (parsed.hostname or "").lower().rstrip(".")
    return hostname in _LOOPBACK_HOSTS


def _extract_host_header_hostname(host_val: str) -> str | None:
    """Extract normalized hostname from an HTTP Host header, rejecting userinfo/paths/bad ports."""
    val = host_val.strip()
    if not val or has_control_or_non_ascii(val):
        return None
    if any(ch in val for ch in ("/", "\\", "?", "#", "@", " ", "\t")):
        return None
    if val.startswith("["):
        end = val.find("]")
        if end < 0:
            return None
        ipv6 = val[1:end].lower()
        rest = val[end + 1 :]
        if rest:
            if not rest.startswith(":"):
                return None
            port_s = rest[1:]
            if not port_s.isdigit():
                return None
            port_n = int(port_s)
            if port_n < 1 or port_n > 65535:
                return None
        return ipv6
    if ":" in val:
        host_part, sep, port_s = val.rpartition(":")
        if ":" in host_part or not sep or not host_part:
            return None
        if not port_s.isdigit():
            return None
        port_n = int(port_s)
        if port_n < 1 or port_n > 65535:
            return None
        return host_part.lower().rstrip(".")
    return val.lower().rstrip(".")


def is_host_allowed(host_header: str | None, server_host: str) -> bool:
    """Validate Host header against loopback hosts plus the configured bind ``server_host``."""
    if host_header is None:
        return True
    hostname = _extract_host_header_hostname(host_header)
    if not hostname:
        return False
    allowed = set(_LOOPBACK_HOSTS)
    norm_bind = server_host.strip().lower().strip("[]").rstrip(".")
    if norm_bind:
        allowed.add(norm_bind)
    return hostname in allowed


def is_mutating_method(method: str) -> bool:
    """Return True for HTTP methods that mutate server state."""
    return method.upper() in _MUTATING_METHODS


def cors_origin_for_request(
    origin: str | None,
    *,
    method: str,
    auth_required: bool,
) -> str | None:
    """Compute Access-Control-Allow-Origin; never emit ``*`` on mutating or authenticated routes."""
    if origin is not None:
        clean = origin.strip()
        if clean and not has_control_or_non_ascii(clean):
            return clean
        return None
    if is_mutating_method(method) or auth_required:
        return None
    return "*"


def has_json_content_type(headers: dict[str, str]) -> bool:
    """Return True if the Content-Type header specifies ``application/json``."""
    ct = headers.get("content-type", "")
    media_type = ct.split(";", 1)[0].strip().lower()
    return media_type == "application/json"


def is_bearer_authorized(headers: dict[str, str], auth_token: str | None) -> bool:
    """Constant-time Bearer token check; returns True when no auth_token is configured."""
    if auth_token is None:
        return True
    auth_header = headers.get("authorization", "").strip()
    if len(auth_header) < 7 or auth_header[:7].lower() != "bearer ":
        return False
    provided = auth_header[7:].strip()
    if not provided:
        return False
    return hmac.compare_digest(provided.encode("utf-8"), auth_token.encode("utf-8"))


def sanitize_header_value(value: str) -> str:
    """Strip CR/LF/CTL characters to prevent HTTP response header injection."""
    return "".join(ch for ch in value if ord(ch) >= 0x20 and ord(ch) != 0x7F)


def format_http_response_head(
    status: int,
    reason: str,
    content_type: str,
    content_length: int,
    extra_headers: dict[str, str] | None = None,
    cors_origin: str | None = None,
) -> bytes:
    """Format an HTTP/1.1 response header block with safe CORS and sanitized headers."""
    extra = ""
    has_cc = False
    if extra_headers:
        for k, v in extra_headers.items():
            safe_k = sanitize_header_value(k)
            safe_v = sanitize_header_value(v)
            if safe_k.lower() == "cache-control":
                has_cc = True
            extra += f"{safe_k}: {safe_v}\r\n"
    cc_line = "" if has_cc else "Cache-Control: no-cache\r\n"
    safe_cors = sanitize_header_value(cors_origin) if cors_origin is not None else None
    cors_line = f"Access-Control-Allow-Origin: {safe_cors}\r\n" if safe_cors else ""
    safe_reason = sanitize_header_value(reason)
    safe_ct = sanitize_header_value(content_type)
    return (
        f"HTTP/1.1 {status} {safe_reason}\r\n"
        f"Content-Type: {safe_ct}\r\n"
        f"Content-Length: {content_length}\r\n"
        f"{cc_line}"
        f"{cors_line}"
        "Access-Control-Allow-Methods: GET, POST, DELETE, OPTIONS\r\n"
        "Access-Control-Allow-Headers: Content-Type, Accept, Authorization, Mcp-Session-Id, Mcp-Protocol-Version\r\n"
        "Access-Control-Expose-Headers: Mcp-Session-Id, Mcp-Protocol-Version\r\n"
        f"{extra}"
        "Connection: close\r\n\r\n"
    ).encode("ascii")


def format_stream_head(content_type: str, cache_control: str, cors_origin: str | None, connection: str) -> bytes:
    """Format streaming HTTP/1.1 response headers without emitting unsafe wildcard CORS."""
    safe_cors = sanitize_header_value(cors_origin) if cors_origin is not None else None
    cors_line = f"Access-Control-Allow-Origin: {safe_cors}\r\n" if safe_cors else ""
    return (
        "HTTP/1.1 200 OK\r\n"
        f"Content-Type: {sanitize_header_value(content_type)}\r\n"
        f"Cache-Control: {sanitize_header_value(cache_control)}\r\n"
        f"{cors_line}"
        f"Connection: {sanitize_header_value(connection)}\r\n\r\n"
    ).encode("ascii")
