"""Universal agent harness helpers: tool profiles, client configs, and diagnostics."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .coordinator import MultiCursorCoordinator

_CORE_TOOLS: frozenset[str] = frozenset(
    {
        "pool_init",
        "pool_status",
        "pool_capabilities",
        "pool_close",
        "cursor_move",
        "cursor_click",
        "cursor_drag",
        "cursor_scroll",
        "cursor_type",
        "cursor_batch",
        "cursor_parallel_drag",
        "window_state",
        "cursor_lease",
        "cursor_release",
    }
)

_BROWSER_TOOLS: frozenset[str] = _CORE_TOOLS | frozenset(
    {
        "cdp_snapshot",
        "cdp_list_tabs",
        "cdp_attach_tabs",
        "cdp_navigate",
        "cdp_new_tab",
        "cdp_close_tab",
        "cdp_press_key",
        "cdp_select_option",
        "cdp_wait_for",
        "cdp_extract",
        "cdp_screenshot",
        "fill_form_parallel",
    }
)

_QA_TOOLS: frozenset[str] = _BROWSER_TOOLS | frozenset(
    {
        "qa_race_test",
        "qa_chaos_swarm",
        "cdp_layout_audit",
        "cdp_a11y_audit",
        "cdp_network_fault",
        "cdp_state_checkpoint",
        "cdp_hotfix_preview",
        "swarm_matrix",
        "trace_control",
    }
)

TOOL_PROFILES: dict[str, frozenset[str] | None] = {
    "core": _CORE_TOOLS,
    "browser": _BROWSER_TOOLS,
    "qa": _QA_TOOLS,
    "full": None,
}

SUPPORTED_CLIENTS: tuple[str, ...] = (
    "hermes",
    "openclaw",
    "codex",
    "claude",
    "cursor",
    "antigravity",
    "windsurf",
    "http",
)

_HARNESS_DIRS: dict[str, str] = {
    "hermes": ".hermes",
    "openclaw": ".openclaw",
    "codex": ".codex",
    "claude": ".claude",
    "cursor": ".cursor",
    "gemini": ".gemini",
}


def filter_tools(
    tool_definitions: list[dict[str, Any]],
    profile: str = "full",
) -> list[dict[str, Any]]:
    """Return tools permitted by `profile`, preserving declaration order."""
    if profile not in TOOL_PROFILES:
        valid = ", ".join(TOOL_PROFILES.keys())
        raise ValueError(f"Unknown tool_profile {profile!r}; expected one of: {valid}")
    allow = TOOL_PROFILES[profile]
    if allow is None:
        return list(tool_definitions)
    return [tool for tool in tool_definitions if tool.get("name") in allow]


def _toml_quote(value: str) -> str:
    return json.dumps(value)


def _yaml_quote(value: str) -> str:
    return json.dumps(value)


def render_client_config(
    client: str,
    *,
    backend: str = "auto",
    tool_profile: str = "full",
    transport: str = "stdio",
    host: str = "127.0.0.1",
    port: int = 8790,
    cdp_url: str | None = None,
    python_exe: str | None = None,
) -> str:
    """Render a ready-to-paste MCP client configuration snippet."""
    if client not in SUPPORTED_CLIENTS:
        valid = ", ".join(SUPPORTED_CLIENTS)
        raise ValueError(f"Unsupported client {client!r}; expected one of: {valid}")
    if tool_profile not in TOOL_PROFILES:
        valid = ", ".join(TOOL_PROFILES.keys())
        raise ValueError(f"Unknown tool_profile {tool_profile!r}; expected one of: {valid}")

    exe = python_exe or sys.executable
    src_path = str(Path(__file__).resolve().parent.parent)
    cli_args: list[str] = ["-m", "psycursis.cli", "--backend", backend]
    if tool_profile != "full":
        cli_args.extend(["--tool-profile", tool_profile])
    if cdp_url:
        cli_args.extend(["--cdp-url", cdp_url])

    http_url = f"http://{host}:{port}/mcp"

    if client == "http":
        start_cmd = [
            exe,
            "-m",
            "psycursis.cli",
            "--backend",
            backend,
            "--transport",
            "http",
            "--host",
            host,
            "--port",
            str(port),
        ]
        if tool_profile != "full":
            start_cmd.extend(["--tool-profile", tool_profile])
        if cdp_url:
            start_cmd.extend(["--cdp-url", cdp_url])
        return json.dumps(
            {
                "url": http_url,
                "health": f"http://{host}:{port}/health",
                "events": f"http://{host}:{port}/events",
                "start_command": start_cmd,
                "env": {"PYTHONPATH": src_path},
            },
            indent=2,
        ) + "\n"

    if client == "hermes":
        lines = [
            "# Paste into ~/.hermes/config.yaml",
            f"# Or run: hermes mcp add psycursis -- {exe} " + " ".join(cli_args),
            "mcp_servers:",
            "  psycursis:",
        ]
        if transport == "http":
            lines.append(f"    url: {_yaml_quote(http_url)}")
        else:
            lines.append(f"    command: {_yaml_quote(exe)}")
            lines.append("    args:")
            for arg in cli_args:
                lines.append(f"      - {_yaml_quote(arg)}")
            lines.append("    env:")
            lines.append(f"      PYTHONPATH: {_yaml_quote(src_path)}")
        return "\n".join(lines) + "\n"

    if client == "openclaw":
        if transport == "http":
            entry: dict[str, Any] = {"transport": "streamable-http", "url": http_url}
        else:
            entry = {
                "command": exe,
                "args": cli_args,
                "env": {"PYTHONPATH": src_path},
            }
        return json.dumps({"mcp": {"servers": {"psycursis": entry}}}, indent=2) + "\n"

    if client == "codex":
        lines = [
            "# Paste into ~/.codex/config.toml (or .codex/config.toml)",
        ]
        if transport == "http":
            lines.append(f"# Or run: codex mcp add psycursis --url {http_url}")
            lines.append("[mcp_servers.psycursis]")
            lines.append(f"url = {_toml_quote(http_url)}")
        else:
            lines.append(f"# Or run: codex mcp add psycursis -- {exe} " + " ".join(cli_args))
            lines.append("[mcp_servers.psycursis]")
            lines.append(f"command = {_toml_quote(exe)}")
            args_toml = ", ".join(_toml_quote(arg) for arg in cli_args)
            lines.append(f"args = [{args_toml}]")
            lines.append("")
            lines.append("[mcp_servers.psycursis.env]")
            lines.append(f"PYTHONPATH = {_toml_quote(src_path)}")
        return "\n".join(lines) + "\n"

    # claude, cursor, antigravity, windsurf -> standard mcpServers JSON
    if transport == "http":
        server_entry: dict[str, Any] = {"url": http_url}
    else:
        server_entry = {
            "command": exe,
            "args": cli_args,
            "env": {"PYTHONPATH": src_path},
        }
    return json.dumps({"mcpServers": {"psycursis": server_entry}}, indent=2) + "\n"


def detect_installed_harnesses(home: Path | None = None) -> dict[str, bool]:
    """Read-only probe for common agent harness configuration directories."""
    root = home if home is not None else Path.home()
    return {name: (root / rel).exists() for name, rel in _HARNESS_DIRS.items()}


async def run_doctor(
    coordinator: MultiCursorCoordinator,
    *,
    tool_profile: str = "full",
) -> dict[str, Any]:
    """Run environment, Rust core, capability, and in-process MCP self-tests."""
    from . import __version__
    from .mcp_server import TOOL_DEFINITIONS, MultiCursorMcpServer

    srv = MultiCursorMcpServer(coordinator, tool_profile=tool_profile)

    init_resp = await srv.handle_message(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {"protocolVersion": "2025-11-25", "capabilities": {}, "clientInfo": {"name": "doctor", "version": __version__}},
        }
    )
    notif_resp = await srv.handle_message(
        {"jsonrpc": "2.0", "method": "notifications/initialized", "params": {}}
    )
    tools_resp = await srv.handle_message(
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}}
    )
    resources_resp = await srv.handle_message(
        {"jsonrpc": "2.0", "id": 3, "method": "resources/list", "params": {}}
    )
    prompts_resp = await srv.handle_message(
        {"jsonrpc": "2.0", "id": 4, "method": "prompts/list", "params": {}}
    )

    init_result = (init_resp or {}).get("result") or {}
    tools_list = ((tools_resp or {}).get("result") or {}).get("tools") or []
    resources_list = ((resources_resp or {}).get("result") or {}).get("resources") or []
    prompts_list = ((prompts_resp or {}).get("result") or {}).get("prompts") or []

    profile_counts = {
        name: len(filter_tools(TOOL_DEFINITIONS, name))
        for name in TOOL_PROFILES
    }

    self_test_ok = (
        init_result.get("protocolVersion") == "2025-11-25"
        and notif_resp is None
        and len(tools_list) == profile_counts[tool_profile]
        and len(resources_list) > 0
        and len(prompts_list) > 0
    )

    return {
        "ok": self_test_ok,
        "version": __version__,
        "python": sys.version.split()[0],
        "tool_profile": tool_profile,
        "profile_counts": profile_counts,
        "native_core": coordinator.native_engine_status(run_bench=False),
        "capabilities": coordinator.capabilities().to_dict(),
        "harnesses_detected": detect_installed_harnesses(),
        "self_test": {
            "ok": self_test_ok,
            "protocol_version": init_result.get("protocolVersion"),
            "server_capabilities": list((init_result.get("capabilities") or {}).keys()),
            "notification_ignored": notif_resp is None,
            "tools": len(tools_list),
            "resources": len(resources_list),
            "prompts": len(prompts_list),
        },
    }
