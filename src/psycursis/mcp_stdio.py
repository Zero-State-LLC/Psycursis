"""Leaf JSON-RPC 2.0 protocol helpers and stdio loop for MultiCursorMcpServer."""

from __future__ import annotations

import asyncio
import json
import sys
from collections.abc import Awaitable, Callable

from ._version import __version__
from .mcp_catalog import _PROMPT_DEFINITIONS, _RESOURCE_DEFINITIONS, _SUPPORTED_PROTOCOLS, _render_prompt
from .mcp_schemas import validate_tool_arguments


def rpc_ok(req_id: object, result: dict[str, object]) -> dict[str, object]:
    return {"jsonrpc": "2.0", "id": req_id, "result": result}


def rpc_err(req_id: object, code: int, message: str) -> dict[str, object]:
    return {"jsonrpc": "2.0", "id": req_id, "error": {"code": code, "message": message}}


def split_off_pictures(payload: dict[str, object]) -> tuple[dict[str, object], list[dict[str, object]]]:
    """Take desktop pictures out of a result, so that a model gets to see them instead of their base64 text."""
    images: list[dict[str, object]] = []

    def without(part: dict[str, object]) -> dict[str, object]:
        shot = part.get("screenshot")
        if not isinstance(shot, dict) or not isinstance(shot.get("data_base64"), str) or shot.get("format") != "png":
            return part
        images.append({"type": "image", "data": shot["data_base64"], "mimeType": "image/png"})
        rest = {k: v for k, v in shot.items() if k != "data_base64"}
        return {**part, "screenshot": {**rest, "sent_as": f"image {len(images)} of this result"}}

    slim = without(payload)
    raw_results = slim.get("results")
    if isinstance(raw_results, list):
        slim = {
            **slim,
            "results": [without(part) if isinstance(part, dict) else part for part in raw_results],
        }
    return slim, images


def format_tool_response(req_id: object, payload: dict[str, object], *, is_error: bool) -> dict[str, object]:
    payload, images = split_off_pictures(payload)
    return rpc_ok(
        req_id,
        {
            "content": [{"type": "text", "text": json.dumps(payload, indent=2)}, *images],
            "isError": is_error,
        },
    )


async def handle_protocol_message(
    msg: dict[str, object],
    *,
    tools: list[dict[str, object]],
    read_resource: Callable[[str], dict[str, object]],
    call_tool: Callable[[str, dict[str, object]], Awaitable[dict[str, object]]],
) -> dict[str, object] | None:
    """Process one decoded JSON-RPC 2.0 request or notification."""
    if not isinstance(msg, dict):
        return rpc_err(None, -32600, "Invalid Request: expected JSON object")
    method = msg.get("method")
    req_id = msg.get("id")
    raw_params = msg.get("params")
    params: dict[str, object] = raw_params if isinstance(raw_params, dict) else {}

    # Notifications have no id and produce no response.
    if (isinstance(method, str) and method.startswith("notifications/")) or req_id is None:
        return None

    if method == "initialize":
        requested = str(params.get("protocolVersion", _SUPPORTED_PROTOCOLS[-1]))
        protocol = requested if requested in _SUPPORTED_PROTOCOLS else _SUPPORTED_PROTOCOLS[-1]
        return rpc_ok(
            req_id,
            {
                "protocolVersion": protocol,
                "capabilities": {"tools": {}, "resources": {}, "prompts": {}},
                "serverInfo": {
                    "name": "psycursis",
                    "version": __version__,
                },
            },
        )

    if method == "ping":
        return rpc_ok(req_id, {})

    if method == "tools/list":
        return rpc_ok(req_id, {"tools": tools})

    if method == "prompts/list":
        return rpc_ok(req_id, {"prompts": _PROMPT_DEFINITIONS})

    if method == "prompts/get":
        prompt_name = params.get("name")
        if not isinstance(prompt_name, str):
            return rpc_err(req_id, -32602, "prompts/get requires string 'name'")
        prompt_args = params.get("arguments") or {}
        if not isinstance(prompt_args, dict):
            return rpc_err(req_id, -32602, "prompts/get 'arguments' must be an object")
        try:
            return rpc_ok(req_id, _render_prompt(prompt_name, prompt_args))
        except KeyError as exc:
            return rpc_err(req_id, -32602, str(exc))

    if method == "resources/list":
        return rpc_ok(req_id, {"resources": _RESOURCE_DEFINITIONS})

    if method == "resources/read":
        uri = params.get("uri")
        if not isinstance(uri, str):
            return rpc_err(req_id, -32602, "resources/read requires string 'uri'")
        try:
            data = read_resource(uri)
            return rpc_ok(
                req_id,
                {
                    "contents": [
                        {
                            "uri": uri,
                            "mimeType": "application/json",
                            "text": json.dumps(data, indent=2),
                        }
                    ]
                },
            )
        except KeyError as exc:
            return rpc_err(req_id, -32602, str(exc))

    if method == "tools/call":
        tool_name = params.get("name")
        raw_tool_args = params.get("arguments")
        if not isinstance(tool_name, str):
            return rpc_err(req_id, -32602, "tools/call requires string 'name'")
        if raw_tool_args is not None and not isinstance(raw_tool_args, dict):
            return rpc_err(req_id, -32602, "tools/call 'arguments' must be an object")
        tool_args: dict[str, object] = raw_tool_args if isinstance(raw_tool_args, dict) else {}
        validation_error = validate_tool_arguments(tool_name, tool_args)
        if validation_error is not None:
            return format_tool_response(
                req_id,
                {"error": validation_error, "code": "invalid_arguments", "tool": tool_name},
                is_error=True,
            )
        try:
            result = await call_tool(tool_name, tool_args)
            return format_tool_response(req_id, result, is_error=False)
        except Exception as exc:
            return format_tool_response(req_id, {"error": str(exc)}, is_error=True)

    return rpc_err(req_id, -32601, f"Method not found: {method!r}")


async def run_stdio_loop(handle_message: Callable[[dict[str, object]], Awaitable[dict[str, object] | None]]) -> None:
    """Serve newline-delimited JSON-RPC 2.0 messages on stdin/stdout."""
    loop = asyncio.get_running_loop()
    while True:
        line = await loop.run_in_executor(None, sys.stdin.readline)
        if not line:
            break
        raw = line.strip()
        if not raw:
            continue
        try:
            msg = json.loads(raw)
        except json.JSONDecodeError as exc:
            sys.stderr.write(f"[psycursis] invalid JSON: {exc}\n")
            resp = rpc_err(None, -32700, f"Parse error: {exc}")
            sys.stdout.write(json.dumps(resp) + "\n")
            sys.stdout.flush()
            continue
        maybe_resp = await handle_message(msg)
        if maybe_resp is not None:
            sys.stdout.write(json.dumps(maybe_resp) + "\n")
            sys.stdout.flush()
