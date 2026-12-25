"""Universal agent harness helpers: tool profiles, client configs, and diagnostics."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import TYPE_CHECKING

from .mcp_server import TOOL_PROFILES, filter_tools

if TYPE_CHECKING:
    from .coordinator import MultiCursorCoordinator

SUPPORTED_CLIENTS: tuple[str, ...] = (
    "hermes",
    "hermes-noca",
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


def build_stdio_server_entry(
    *,
    backend: str = "auto",
    cua_transport: str = "auto",
    conflict_policy: str = "switched",
    label_prefix: str = "AI-",
    enable_multitouch: bool = False,
    tool_profile: str = "full",
    cdp_url: str | None = None,
    cdp_mode: str = "hybrid",
    noca_sandbox: str | None = None,
    auto_connect: bool = False,
    preset: str | None = None,
    python_exe: str | None = None,
    allow_foreground: bool = False,
) -> dict[str, object]:
    """Canonical builder for stdio MCP server configuration entries."""
    if tool_profile not in TOOL_PROFILES:
        valid = ", ".join(TOOL_PROFILES.keys())
        raise ValueError(f"Unknown tool_profile {tool_profile!r}; expected one of: {valid}")
    exe = python_exe or sys.executable
    src_path = str(Path(__file__).resolve().parent.parent)
    cli_args: list[str] = ["-m", "psycursis.cli", "--backend", backend]
    if cua_transport != "auto":
        cli_args.extend(["--cua-transport", cua_transport])
    if conflict_policy != "switched":
        cli_args.extend(["--conflict-policy", conflict_policy])
    if label_prefix != "AI-":
        cli_args.extend(["--label-prefix", label_prefix])
    if enable_multitouch:
        cli_args.append("--enable-multitouch")
    if allow_foreground:
        cli_args.append("--allow-foreground")
    if tool_profile != "full":
        cli_args.extend(["--tool-profile", tool_profile])
    if noca_sandbox or backend == "noca-lite":
        cli_args.extend(["--noca-sandbox", noca_sandbox or "my-lite"])
    if auto_connect:
        cli_args.append("--auto-connect")
    if preset and preset != "balanced":
        cli_args.extend(["--preset", preset])
    if cdp_url:
        cli_args.extend(["--cdp-url", cdp_url])
        if cdp_mode != "hybrid":
            cli_args.extend(["--cdp-mode", cdp_mode])
    return {
        "command": exe,
        "args": cli_args,
        "env": {"PYTHONPATH": src_path},
    }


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
    noca_sandbox: str | None = None,
    auto_connect: bool = False,
    preset: str | None = None,
    python_exe: str | None = None,
    allow_foreground: bool = False,
) -> str:
    """Render a ready-to-paste MCP client configuration snippet."""
    if client not in SUPPORTED_CLIENTS:
        valid = ", ".join(SUPPORTED_CLIENTS)
        raise ValueError(f"Unsupported client {client!r}; expected one of: {valid}")
    if tool_profile not in TOOL_PROFILES:
        valid = ", ".join(TOOL_PROFILES.keys())
        raise ValueError(f"Unknown tool_profile {tool_profile!r}; expected one of: {valid}")

    effective_backend = backend
    effective_sandbox = noca_sandbox
    effective_auto_connect = auto_connect
    effective_preset = preset
    if client == "hermes-noca":
        if backend == "auto":
            effective_backend = "noca-lite"
        effective_sandbox = noca_sandbox or "my-lite"
        effective_auto_connect = True
        if preset is None:
            effective_preset = "turbo"

    stdio_entry = build_stdio_server_entry(
        backend=effective_backend,
        tool_profile=tool_profile,
        cdp_url=cdp_url,
        noca_sandbox=effective_sandbox,
        auto_connect=effective_auto_connect,
        preset=effective_preset,
        python_exe=python_exe,
        allow_foreground=allow_foreground,
    )
    exe = str(stdio_entry["command"])
    raw_args = stdio_entry["args"]
    cli_args = list(raw_args) if isinstance(raw_args, list) else []
    raw_env = stdio_entry["env"]
    src_path = str(raw_env["PYTHONPATH"]) if isinstance(raw_env, dict) else ""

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
        if allow_foreground:
            start_cmd.append("--allow-foreground")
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

    if client in {"hermes", "hermes-noca"}:
        if transport == "http":
            hermes_add_cmd = f"hermes mcp add psycursis --url {http_url}"
        else:
            hermes_add_cmd = (
                f"hermes mcp add psycursis --command {exe} "
                f"--env PYTHONPATH={src_path} --args " + " ".join(cli_args)
            )
        lines = [
            "# Paste into ~/.hermes/config.yaml",
            f"# Or run: {hermes_add_cmd}",
        ]
        if client == "hermes-noca":
            lines.append(
                f"# Prerequisite: ensure a running Lite session via `noca task session start {effective_sandbox}`"
            )
        lines.extend(
            [
                "mcp_servers:",
                "  psycursis:",
            ]
        )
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
        entry: dict[str, object] = (
            {"transport": "streamable-http", "url": http_url}
            if transport == "http"
            else stdio_entry
        )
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
    server_entry: dict[str, object] = {"url": http_url} if transport == "http" else stdio_entry
    return json.dumps({"mcpServers": {"psycursis": server_entry}}, indent=2) + "\n"


def detect_installed_harnesses(home: Path | None = None) -> dict[str, bool]:
    """Read-only probe for common agent harness configuration directories."""
    root = home if home is not None else Path.home()
    return {name: (root / rel).exists() for name, rel in _HARNESS_DIRS.items()}


async def run_doctor(
    coordinator: MultiCursorCoordinator,
    *,
    tool_profile: str = "full",
) -> dict[str, object]:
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

    raw_init_res = (init_resp or {}).get("result")
    init_result: dict[str, object] = raw_init_res if isinstance(raw_init_res, dict) else {}
    raw_tools_res = (tools_resp or {}).get("result")
    raw_tools = raw_tools_res.get("tools") if isinstance(raw_tools_res, dict) else None
    tools_list = raw_tools if isinstance(raw_tools, list) else []
    raw_resources_res = (resources_resp or {}).get("result")
    raw_resources = raw_resources_res.get("resources") if isinstance(raw_resources_res, dict) else None
    resources_list = raw_resources if isinstance(raw_resources, list) else []
    raw_prompts_res = (prompts_resp or {}).get("result")
    raw_prompts = raw_prompts_res.get("prompts") if isinstance(raw_prompts_res, dict) else None
    prompts_list = raw_prompts if isinstance(raw_prompts, list) else []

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
            "server_capabilities": list(caps.keys()) if isinstance((caps := init_result.get("capabilities")), dict) else [],
            "notification_ignored": notif_resp is None,
            "tools": len(tools_list),
            "resources": len(resources_list),
            "prompts": len(prompts_list),
        },
    }
