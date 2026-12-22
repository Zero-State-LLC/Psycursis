"""Shared loopback HTTP helpers for tests (bypassing sandbox/environment proxies)."""

from __future__ import annotations

import json
import urllib.request
from typing import Any


def http_raw(
    url: str,
    method: str = "GET",
    body: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
    timeout: float = 5.0,
) -> tuple[int, dict[str, str], bytes]:
    """Perform a loopback HTTP request with ProxyHandler({}) and lowercase headers."""
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req_headers = dict(headers or {})
    if data is not None and not any(k.lower() == "content-type" for k in req_headers):
        req_headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, method=method, headers=req_headers)
    with opener.open(req, timeout=timeout) as resp:
        return resp.status, {k.lower(): v for k, v in resp.headers.items()}, resp.read()


def http_request(
    url: str,
    method: str = "GET",
    body: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
    timeout: float = 5.0,
) -> tuple[int, dict[str, str], str]:
    """Perform a loopback HTTP request and return `(status, headers, utf8_body)`."""
    status, resp_headers, raw = http_raw(url, method=method, body=body, headers=headers, timeout=timeout)
    return status, resp_headers, raw.decode("utf-8")


def http_json(
    url: str,
    method: str = "GET",
    payload: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
    timeout: float = 4.0,
) -> Any:
    """Perform a loopback HTTP request and decode the JSON response body."""
    _status, _headers, text = http_request(url, method=method, body=payload, headers=headers, timeout=timeout)
    return json.loads(text)
