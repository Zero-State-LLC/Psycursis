"""Zero-dependency distributed Streamable HTTP FleetMesh for multi-node Psycursis swarms."""

from __future__ import annotations

import asyncio
import json
import urllib.parse
import urllib.request
from typing import Any

from .backends.cdp_ws import _http_get_json, _is_local_host


def _post_json_rpc(url: str, payload: dict[str, Any], timeout: float = 8.0) -> dict[str, Any]:
    parsed = urllib.parse.urlparse(url)
    body = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=body,
        method="POST",
        headers={"Content-Type": "application/json", "Accept": "application/json"},
    )
    if _is_local_host(parsed.hostname or ""):
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


class FleetMesh:
    """Manages and fans out MCP tool calls across remote Streamable HTTP Psycursis nodes."""

    def __init__(self) -> None:
        self._nodes: dict[str, dict[str, Any]] = {}

    def register_node(self, name: str, url: str, weight: int = 1) -> dict[str, Any]:
        clean = str(url).rstrip("/")
        node_name = str(name)
        node: dict[str, Any] = {"name": node_name, "url": clean, "weight": max(1, int(weight))}
        self._nodes[node_name] = node
        return node

    def remove_node(self, name: str) -> bool:
        return self._nodes.pop(str(name), None) is not None

    def list_nodes(self) -> list[dict[str, Any]]:
        return list(self._nodes.values())

    async def health_check(self, timeout: float = 3.0) -> dict[str, Any]:
        nodes = self.list_nodes()

        async def _probe(node: dict[str, Any]) -> dict[str, Any]:
            try:
                data = await asyncio.to_thread(_http_get_json, f"{node['url']}/health", timeout)
                return {**node, "healthy": True, "health": data}
            except Exception as exc:
                return {**node, "healthy": False, "error": str(exc)}

        results = list(await asyncio.gather(*(_probe(n) for n in nodes))) if nodes else []
        healthy_count = sum(1 for r in results if r["healthy"])
        return {
            "total_nodes": len(results),
            "healthy_nodes": healthy_count,
            "nodes": results,
        }

    async def dispatch_tool(
        self,
        tool_name: str,
        arguments_list: list[dict[str, Any]] | None = None,
        timeout: float = 8.0,
    ) -> dict[str, Any]:
        nodes = self.list_nodes()
        if not nodes:
            raise RuntimeError("FleetMesh has no registered nodes (use mesh_dispatch action='register')")
        calls = arguments_list if arguments_list else [{}]

        async def _call_one(idx: int, args: dict[str, Any]) -> dict[str, Any]:
            node = nodes[idx % len(nodes)]
            rpc = {
                "jsonrpc": "2.0",
                "id": idx + 1,
                "method": "tools/call",
                "params": {"name": tool_name, "arguments": args},
            }
            try:
                resp = await asyncio.to_thread(_post_json_rpc, f"{node['url']}/mcp", rpc, timeout)
                return {"node": node["name"], "url": node["url"], "ok": True, "response": resp}
            except Exception as exc:
                return {"node": node["name"], "url": node["url"], "ok": False, "error": str(exc)}

        results = list(await asyncio.gather(*(_call_one(i, a) for i, a in enumerate(calls))))
        errors = sum(1 for r in results if not r["ok"])
        return {
            "nodes_queried": len(nodes),
            "total_dispatched": len(results),
            "errors": errors,
            "results": results,
        }
