"""Zero-dependency authenticated distributed FleetMesh for multi-machine Psycursis swarms."""

from __future__ import annotations

import asyncio
import json
import math
import os
import time
import urllib.parse
import urllib.request

from ._types import as_int, opt_str
from .backends.cdp_ws import _is_local_host
from .http_security import is_tailscale_host

_MCP_PROTO_VERSION = "2025-11-25"


def _http_get_json_auth(
    url: str,
    timeout: float = 3.0,
    auth_token: str | None = None,
) -> dict[str, object]:
    parsed = urllib.parse.urlparse(url)
    headers: dict[str, str] = {"Accept": "application/json"}
    if auth_token:
        headers["Authorization"] = f"Bearer {auth_token}"
    req = urllib.request.Request(url, method="GET", headers=headers)
    if _is_local_host(parsed.hostname or ""):
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(req, timeout=timeout) as resp:
            return dict(json.loads(resp.read().decode("utf-8")))
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return dict(json.loads(resp.read().decode("utf-8")))


def _post_json_rpc(
    url: str,
    payload: dict[str, object],
    timeout: float = 8.0,
    auth_token: str | None = None,
) -> dict[str, object]:
    parsed = urllib.parse.urlparse(url)
    body = json.dumps(payload).encode("utf-8")
    headers: dict[str, str] = {
        "Content-Type": "application/json",
        "Accept": "application/json",
        "Mcp-Protocol-Version": _MCP_PROTO_VERSION,
    }
    if auth_token:
        headers["Authorization"] = f"Bearer {auth_token}"
    req = urllib.request.Request(url, data=body, method="POST", headers=headers)
    if _is_local_host(parsed.hostname or ""):
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(req, timeout=timeout) as resp:
            return dict(json.loads(resp.read().decode("utf-8")))
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return dict(json.loads(resp.read().decode("utf-8")))


def _public_node(node: dict[str, object]) -> dict[str, object]:
    """Strip secret auth_token before returning node descriptors."""
    raw_tags = node.get("tags")
    return {
        "name": node["name"],
        "url": node["url"],
        "weight": node["weight"],
        "max_browsers": node["max_browsers"],
        "tags": list(raw_tags) if isinstance(raw_tags, (list, tuple)) else [],
        "has_auth": bool(node.get("auth_token")),
        "healthy": bool(node.get("healthy", True)),
        "latency_ms": node.get("latency_ms"),
        "available_slots": node.get("available_slots", node["max_browsers"]),
        "active_browsers": node.get("active_browsers", 0),
        "consecutive_failures": as_int(node.get("consecutive_failures", 0)),
    }


def _is_loopback_host(host: str) -> bool:
    return host.strip().lower() in {"127.0.0.1", "localhost", "::1"}


def _validate_node_url(
    url: str,
    *,
    auth_token: str | None,
    allowed_hosts: set[str] | None,
    allow_insecure_remote_token: bool,
    trust_tailscale_wireguard: bool = False,
) -> str:
    clean = str(url).strip().rstrip("/")
    if "://" in clean:
        after = clean.split("://", 1)[1]
        end = len(after)
        for i, ch in enumerate(after):
            if ch in "/?#":
                end = i
                break
        raw_auth = after[:end]
        if "\\" in raw_auth or "@" in raw_auth:
            raise ValueError("Fleet node URL authority must not contain embedded credentials or backslash")
    parsed = urllib.parse.urlparse(clean)
    if parsed.scheme not in ("http", "https"):
        raise ValueError(f"Unsupported fleet node URL scheme: {parsed.scheme!r} (expected http or https)")
    if parsed.username is not None or parsed.password is not None:
        raise ValueError("Fleet node URL must not contain embedded credentials")
    host = (parsed.hostname or "").strip().lower()
    if not host:
        raise ValueError(f"Fleet node URL missing hostname: {url!r}")
    if allowed_hosts is not None and host not in allowed_hosts:
        raise ValueError(f"Fleet node host {host!r} is not in allowed_fleet_hosts")
    is_wg_tailscale = trust_tailscale_wireguard and is_tailscale_host(host, allow_magic_dns=False)
    if (
        auth_token
        and parsed.scheme == "http"
        and not _is_loopback_host(host)
        and not is_wg_tailscale
        and not allow_insecure_remote_token
    ):
        raise ValueError(
            "Refusing to send Bearer auth_token over plaintext http:// to non-loopback host; "
            "use https://, enable trust_tailscale_wireguard=True for 100.64.0.0/10 / fd7a:115c:a1e0::/48, "
            "or pass allow_insecure_remote_token=True"
        )
    return clean


class FleetMesh:
    """Manages and fans out MCP tool calls across authenticated remote Psycursis nodes."""

    def __init__(
        self,
        *,
        allowed_hosts: set[str] | list[str] | None = None,
        allow_insecure_remote_token: bool = False,
        trust_tailscale_wireguard: bool = False,
    ) -> None:
        self._nodes: dict[str, dict[str, object]] = {}
        if allowed_hosts is not None:
            self.allowed_hosts: set[str] | None = {
                str(h).strip().lower() for h in allowed_hosts if str(h).strip()
            } or None
        else:
            env_hosts = os.environ.get("PSYCURSIS_ALLOWED_FLEET_HOSTS", "").strip()
            self.allowed_hosts = (
                {h.strip().lower() for h in env_hosts.split(",") if h.strip()} if env_hosts else None
            )
        self.allow_insecure_remote_token = bool(allow_insecure_remote_token)
        self.trust_tailscale_wireguard = bool(trust_tailscale_wireguard)

    def register_node(
        self,
        name: str,
        url: str,
        weight: int = 1,
        auth_token: str | None = None,
        max_browsers: int = 10,
        tags: list[str] | tuple[str, ...] | None = None,
        allow_insecure_remote_token: bool | None = None,
        trust_tailscale_wireguard: bool | None = None,
    ) -> dict[str, object]:
        node_name = str(name)
        tok = (auth_token.strip() or None) if isinstance(auth_token, str) else None
        allow_insecure = (
            self.allow_insecure_remote_token
            if allow_insecure_remote_token is None
            else bool(allow_insecure_remote_token)
        )
        trust_ts = (
            self.trust_tailscale_wireguard
            if trust_tailscale_wireguard is None
            else bool(trust_tailscale_wireguard)
        )
        clean = _validate_node_url(
            url,
            auth_token=tok,
            allowed_hosts=self.allowed_hosts,
            allow_insecure_remote_token=allow_insecure,
            trust_tailscale_wireguard=trust_ts,
        )
        cap = max(1, int(max_browsers))
        node: dict[str, object] = {
            "name": node_name,
            "url": clean,
            "weight": max(1, int(weight)),
            "max_browsers": cap,
            "auth_token": tok,
            "tags": [str(t) for t in (tags or ()) if str(t).strip()],
            "healthy": True,
            "latency_ms": None,
            "available_slots": cap,
            "active_browsers": 0,
            "consecutive_failures": 0,
        }
        self._nodes[node_name] = node
        return _public_node(node)

    def remove_node(self, name: str) -> bool:
        return self._nodes.pop(str(name), None) is not None

    def get_raw_node(self, name: str) -> dict[str, object] | None:
        return self._nodes.get(str(name))

    def list_nodes(self, include_secrets: bool = False) -> list[dict[str, object]]:
        if include_secrets:
            return list(self._nodes.values())
        return [_public_node(n) for n in self._nodes.values()]

    def _eligible_nodes(self, required_tag: str | None = None) -> list[dict[str, object]]:
        nodes = list(self._nodes.values())
        if required_tag:
            nodes = [n for n in nodes if isinstance((ts := n.get("tags")), (list, tuple)) and required_tag in ts]
        healthy = [n for n in nodes if n.get("healthy", True)]
        return healthy if healthy else nodes

    def _pick_node(
        self,
        pool: list[dict[str, object]],
        idx: int,
        strategy: str,
    ) -> dict[str, object]:
        if strategy == "capacity" and len(pool) > 1:
            # Smooth interleaved weighted round-robin so consecutive calls spread across nodes.
            quotas = [
                max(1, min(32, max(as_int(n.get("weight") or 1), as_int(n.get("available_slots") or 1))))
                for n in pool
            ]
            # Normalize by gcd so equal-capacity nodes strictly alternate (w1, w2, w1, w2).
            g = quotas[0]
            for q in quotas[1:]:
                g = math.gcd(g, q)
            quotas = [max(1, q // g) for q in quotas]
            schedule: list[dict[str, object]] = []
            max_q = max(quotas)
            for layer in range(max_q):
                for n, q in zip(pool, quotas):
                    if layer < q:
                        schedule.append(n)
            if schedule:
                return schedule[idx % len(schedule)]
        return pool[idx % len(pool)]

    async def health_check(self, timeout: float = 3.0) -> dict[str, object]:
        raw_nodes = list(self._nodes.values())

        async def _probe(node: dict[str, object]) -> dict[str, object]:
            t0 = time.monotonic()
            try:
                data = await asyncio.to_thread(
                    _http_get_json_auth,
                    f"{node['url']}/health",
                    timeout,
                    opt_str(node.get("auth_token")),
                )
                dt = round((time.monotonic() - t0) * 1000.0, 2)
                node["healthy"] = True
                node["latency_ms"] = dt
                node["consecutive_failures"] = 0
                lf = data.get("local_fleet") if isinstance(data, dict) else None
                if isinstance(lf, dict):
                    node["active_browsers"] = int(lf.get("total_browsers", 0))
                    node["available_slots"] = max(
                        1, int(lf.get("available_slots", node["max_browsers"]))
                    )
                return {**_public_node(node), "health": data}
            except Exception as exc:
                node["healthy"] = False
                node["consecutive_failures"] = as_int(node.get("consecutive_failures", 0)) + 1
                return {**_public_node(node), "error": str(exc)}

        results = list(await asyncio.gather(*(_probe(n) for n in raw_nodes))) if raw_nodes else []
        healthy_count = sum(1 for r in results if r["healthy"])
        return {
            "total_nodes": len(results),
            "healthy_nodes": healthy_count,
            "nodes": results,
        }

    async def dispatch_tool(
        self,
        tool_name: str,
        arguments_list: list[dict[str, object]] | None = None,
        timeout: float = 8.0,
        strategy: str = "capacity",
        retry_failover: bool = True,
        required_tag: str | None = None,
    ) -> dict[str, object]:
        if not self._nodes:
            raise RuntimeError(
                "FleetMesh has no registered nodes (use mesh_dispatch action='register')"
            )
        pool = self._eligible_nodes(required_tag=required_tag)
        if not pool:
            raise RuntimeError(f"No fleet nodes matched required_tag={required_tag!r}")

        calls = arguments_list if arguments_list else [{}]
        strat = str(strategy or "capacity").lower()

        if strat == "broadcast":
            targets: list[tuple[int, dict[str, object], dict[str, object]]] = []
            seq = 0
            for args in calls:
                for node in pool:
                    seq += 1
                    targets.append((seq, node, args))
        else:
            targets = [
                (idx + 1, self._pick_node(pool, idx, strat), args)
                for idx, args in enumerate(calls)
            ]

        async def _call_one(
            rpc_id: int,
            primary: dict[str, object],
            args: dict[str, object],
        ) -> dict[str, object]:
            rpc = {
                "jsonrpc": "2.0",
                "id": rpc_id,
                "method": "tools/call",
                "params": {"name": tool_name, "arguments": args},
            }
            candidates = [primary]
            if retry_failover and len(pool) > 1:
                candidates.extend(n for n in pool if n["name"] != primary["name"])

            last_err = ""
            for attempt, node in enumerate(candidates):
                try:
                    resp = await asyncio.to_thread(
                        _post_json_rpc,
                        f"{node['url']}/mcp",
                        rpc,
                        timeout,
                        opt_str(node.get("auth_token")),
                    )
                    node["healthy"] = True
                    node["consecutive_failures"] = 0
                    return {
                        "node": node["name"],
                        "url": node["url"],
                        "ok": True,
                        "failover": attempt > 0,
                        "attempt": attempt + 1,
                        "response": resp,
                    }
                except Exception as exc:
                    last_err = str(exc)
                    node["healthy"] = False
                    node["consecutive_failures"] = as_int(node.get("consecutive_failures", 0)) + 1
                    if not retry_failover:
                        break
            return {
                "node": primary["name"],
                "url": primary["url"],
                "ok": False,
                "failover": False,
                "error": last_err,
            }

        results = list(await asyncio.gather(*(_call_one(rid, node, args) for rid, node, args in targets)))
        errors = sum(1 for r in results if not r["ok"])
        failovers = sum(1 for r in results if r.get("failover"))
        return {
            "nodes_queried": len(pool),
            "total_dispatched": len(results),
            "strategy": strat,
            "failovers": failovers,
            "errors": errors,
            "results": results,
        }

    async def dispatch_to_node(
        self,
        node_name: str,
        tool_name: str,
        arguments: dict[str, object] | None = None,
        timeout: float = 8.0,
    ) -> dict[str, object]:
        """Dispatch one MCP tool call directly to a named registered node."""
        node = self._nodes.get(str(node_name))
        if node is None:
            raise KeyError(f"Unknown fleet node: {node_name!r}")
        rpc = {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": tool_name, "arguments": arguments or {}},
        }
        try:
            resp = await asyncio.to_thread(
                _post_json_rpc,
                f"{node['url']}/mcp",
                rpc,
                timeout,
                opt_str(node.get("auth_token")),
            )
            node["healthy"] = True
            node["consecutive_failures"] = 0
            return {"node": node["name"], "url": node["url"], "ok": True, "response": resp}
        except Exception as exc:
            node["healthy"] = False
            node["consecutive_failures"] = as_int(node.get("consecutive_failures", 0)) + 1
            return {"node": node["name"], "url": node["url"], "ok": False, "error": str(exc)}

    async def relay_wormhole(
        self,
        dest_node: str,
        key: str,
        value: object,
        payload_type: str = "auto",
        source_cursor_id: str = "c1",
        dest_cursor_id: str = "c1",
        channel: str | None = None,
        paste_dest: bool = False,
        dest_ref: str | None = None,
        dest_filename: str | None = None,
        dest_dir: str | None = None,
        max_file_bytes: int | None = None,
        timeout: float = 10.0,
    ) -> dict[str, object]:
        """Relay a wormhole packet directly to a remote worker node's `portal_teleport`."""
        node = self._nodes.get(str(dest_node))
        if node is None:
            raise KeyError(f"Unknown fleet node: {dest_node!r}")
        args: dict[str, object] = {
            "source_cursor_id": str(source_cursor_id),
            "dest_cursor_id": str(dest_cursor_id),
            "key": str(key),
            "value": value,
            "payload_type": str(payload_type or "auto"),
            "paste_dest": bool(paste_dest),
        }
        if channel:
            args["channel"] = str(channel)
        if dest_ref:
            args["dest_ref"] = str(dest_ref)
        if dest_filename:
            args["dest_filename"] = str(dest_filename)
        if dest_dir:
            args["dest_dir"] = str(dest_dir)
        if max_file_bytes is not None:
            args["max_file_bytes"] = int(max_file_bytes)
        rpc = {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": "portal_teleport", "arguments": args},
        }
        resp = await asyncio.to_thread(
            _post_json_rpc,
            f"{node['url']}/mcp",
            rpc,
            timeout,
            opt_str(node.get("auth_token")),
        )
        return {
            "relayed": True,
            "dest_node": node["name"],
            "url": node["url"],
            "response": resp,
        }
