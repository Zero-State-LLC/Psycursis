"""v6.1.0 tests for Universal Agent Harness: profiles, configs, prompts, HTTP sessions, CLI & assets."""

from __future__ import annotations

import asyncio
import json
import subprocess
import sys
import urllib.request
from pathlib import Path

import pytest

from psycursis import __version__
from psycursis.backends.mock import MockMultiCursorBackend
from psycursis.coordinator import MultiCursorCoordinator
from psycursis.harness import SUPPORTED_CLIENTS, TOOL_PROFILES, filter_tools, render_client_config
from psycursis.http_transport import StreamableHttpMcpServer
from psycursis.mcp_server import TOOL_DEFINITIONS, MultiCursorMcpServer

REPO_ROOT = Path(__file__).resolve().parent.parent


def _http_req(
    url: str,
    method: str = "GET",
    body: dict | None = None,
    headers: dict[str, str] | None = None,
) -> tuple[int, dict[str, str], str]:
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(url, data=data, method=method, headers=headers or {})
    if data is not None and "Content-Type" not in (headers or {}):
        req.add_header("Content-Type", "application/json")
    with opener.open(req, timeout=5.0) as resp:
        return resp.status, {k.lower(): v for k, v in resp.headers.items()}, resp.read().decode("utf-8")


def test_tool_profiles_counts_and_validation() -> None:
    all_names = {t["name"] for t in TOOL_DEFINITIONS}
    assert len(TOOL_DEFINITIONS) == 61

    expected_counts = {"core": 14, "browser": 26, "qa": 35, "full": 61}
    for profile, expected in expected_counts.items():
        filtered = filter_tools(TOOL_DEFINITIONS, profile)
        assert len(filtered) == expected, f"profile {profile!r} expected {expected}, got {len(filtered)}"
        allow = TOOL_PROFILES[profile]
        if allow is not None:
            assert allow <= all_names, f"unknown tools in {profile!r}: {allow - all_names}"

    with pytest.raises(ValueError, match="Unknown tool_profile"):
        filter_tools(TOOL_DEFINITIONS, "nonexistent")


def test_mcp_protocol_prompts_profiles_and_notifications() -> None:
    async def _run() -> None:
        coord = MultiCursorCoordinator(primary_backend=MockMultiCursorBackend())
        try:
            core_srv = MultiCursorMcpServer(coord, tool_profile="core")
            tools_resp = await core_srv.handle_message(
                {"jsonrpc": "2.0", "id": 10, "method": "tools/list", "params": {}}
            )
            assert tools_resp is not None
            assert len(tools_resp["result"]["tools"]) == 14

            full_srv = MultiCursorMcpServer(coord)
            all_tools_resp = await full_srv.handle_message(
                {"jsonrpc": "2.0", "id": 11, "method": "tools/list", "params": {}}
            )
            assert all_tools_resp is not None
            assert len(all_tools_resp["result"]["tools"]) == 61

            # Protocol negotiation for 2025-06-18 and 2025-11-25
            for proto in ("2025-06-18", "2025-11-25"):
                init_resp = await full_srv.handle_message(
                    {
                        "jsonrpc": "2.0",
                        "id": 1,
                        "method": "initialize",
                        "params": {"protocolVersion": proto},
                    }
                )
                assert init_resp is not None
                res = init_resp["result"]
                assert res["protocolVersion"] == proto
                assert res["serverInfo"]["version"] == __version__
                assert "prompts" in res["capabilities"]
                assert "tools" in res["capabilities"]
                assert "resources" in res["capabilities"]

            # Unknown notifications return None cleanly
            for notif in ("notifications/initialized", "notifications/cancelled", "notifications/roots/list_changed"):
                assert await full_srv.handle_message({"jsonrpc": "2.0", "method": notif, "params": {}}) is None

            # Prompts list & get
            plist = await full_srv.handle_message(
                {"jsonrpc": "2.0", "id": 20, "method": "prompts/list", "params": {}}
            )
            assert plist is not None
            prompt_names = [p["name"] for p in plist["result"]["prompts"]]
            assert len(prompt_names) == 5
            for pname in prompt_names:
                pget = await full_srv.handle_message(
                    {
                        "jsonrpc": "2.0",
                        "id": 21,
                        "method": "prompts/get",
                        "params": {"name": pname, "arguments": {"url": "https://example.com", "objective": "audit"}},
                    }
                )
                assert pget is not None
                msgs = pget["result"]["messages"]
                assert len(msgs) == 1
                assert msgs[0]["role"] == "user"
                assert msgs[0]["content"]["type"] == "text"
                assert len(msgs[0]["content"]["text"]) > 20

            bad = await full_srv.handle_message(
                {"jsonrpc": "2.0", "id": 22, "method": "prompts/get", "params": {"name": "no_such_prompt"}}
            )
            assert bad is not None and bad["error"]["code"] == -32602
        finally:
            await coord.close_pool()

    asyncio.run(_run())


def test_http_session_lifecycle_and_health_profile() -> None:
    async def _run() -> None:
        coord = MultiCursorCoordinator(primary_backend=MockMultiCursorBackend())
        mcp = MultiCursorMcpServer(coord, tool_profile="qa")
        srv = StreamableHttpMcpServer(mcp, host="127.0.0.1", port=0)
        host, port = await srv.start()
        base = f"http://{host}:{port}"
        try:
            st, _hdrs, raw = await asyncio.to_thread(_http_req, f"{base}/health")
            health = json.loads(raw)
            assert st == 200
            assert health["version"] == __version__
            assert health["tools"] == 35
            assert health["tool_profile"] == "qa"
            assert health["sessions"] == 0

            st, hdrs, raw = await asyncio.to_thread(
                _http_req,
                f"{base}/mcp",
                "POST",
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "initialize",
                    "params": {"protocolVersion": "2025-11-25"},
                },
            )
            assert st == 200
            sid = hdrs.get("mcp-session-id")
            assert sid and len(sid) >= 16
            assert "mcp-session-id" in hdrs.get("access-control-expose-headers", "").lower()

            # Delete closes the session
            st, _hdrs, raw = await asyncio.to_thread(
                _http_req,
                f"{base}/mcp",
                "DELETE",
                None,
                {"Mcp-Session-Id": sid},
            )
            assert st == 200
            deleted = json.loads(raw)
            assert deleted["closed"] is True
            assert deleted["session_id"] == sid

            st, _hdrs, raw = await asyncio.to_thread(_http_req, f"{base}/health")
            assert json.loads(raw)["sessions"] == 0
        finally:
            await srv.stop()
            await coord.close_pool()

    asyncio.run(_run())


def test_render_client_config_all_clients() -> None:
    for client in SUPPORTED_CLIENTS:
        out = render_client_config(client, backend="auto", tool_profile="browser", python_exe="/usr/bin/python3")
        assert "psycursis" in out
        if client == "hermes":
            assert "mcp_servers:" in out
            assert "--tool-profile" in out
        elif client == "codex":
            assert "[mcp_servers.psycursis]" in out
            assert "PYTHONPATH" in out
        elif client == "openclaw":
            data = json.loads(out)
            assert "browser" in data["mcp"]["servers"]["psycursis"]["args"]
        elif client == "http":
            data = json.loads(out)
            assert data["url"].endswith("/mcp")
            assert data["events"].endswith("/events")
        else:
            data = json.loads(out)
            assert "psycursis" in data["mcpServers"]

    # HTTP transport variants
    oc_http = json.loads(render_client_config("openclaw", transport="http", port=9001))
    assert oc_http["mcp"]["servers"]["psycursis"]["transport"] == "streamable-http"
    assert oc_http["mcp"]["servers"]["psycursis"]["url"] == "http://127.0.0.1:9001/mcp"

    codex_http = render_client_config("codex", transport="http", port=9002)
    assert 'url = "http://127.0.0.1:9002/mcp"' in codex_http


def test_cli_print_config_and_doctor_subprocess() -> None:
    for client, marker in (
        ("hermes", "mcp_servers:"),
        ("codex", "[mcp_servers.psycursis]"),
        ("openclaw", '"servers"'),
    ):
        proc = subprocess.run(
            [sys.executable, "-m", "psycursis.cli", "--print-config", client, "--tool-profile", "browser"],
            capture_output=True,
            text=True,
            check=True,
        )
        assert marker in proc.stdout

    doc = subprocess.run(
        [sys.executable, "-m", "psycursis.cli", "--backend", "mock", "--doctor", "--tool-profile", "browser"],
        capture_output=True,
        text=True,
        check=True,
    )
    report = json.loads(doc.stdout)
    assert report["ok"] is True
    assert report["version"] == __version__
    assert report["tool_profile"] == "browser"
    assert report["self_test"]["tools"] == 26
    assert report["self_test"]["prompts"] == 5
    assert report["self_test"]["protocol_version"] == "2025-11-25"


def test_portable_harness_assets_valid() -> None:
    skill_path = REPO_ROOT / "skills" / "psycursis" / "SKILL.md"
    skill_text = skill_path.read_text(encoding="utf-8")
    assert skill_text.startswith("---\nname: psycursis\n")
    assert f"version: {__version__}" in skill_text

    openclaw = json.loads((REPO_ROOT / "openclaw.plugin.json").read_text(encoding="utf-8"))
    assert openclaw["id"] == "psycursis"
    assert openclaw["version"] == __version__
    assert "skills/psycursis" in openclaw["skills"]

    claude = json.loads((REPO_ROOT / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))
    assert claude["name"] == "psycursis"
    assert claude["version"] == __version__

    guide = (REPO_ROOT / "docs" / "AGENT_HARNESS.md").read_text(encoding="utf-8")
    assert "Hermes Agent" in guide and "OpenClaw" in guide and "Codex CLI" in guide

    bb = (REPO_ROOT / "examples" / "swarm_blackboard.js").read_text(encoding="utf-8")
    for tok in ("generateHarmonicPalette", "synthesizeProceduralSketch", "exportPng", "psycursis_vision_bag"):
        assert tok in bb, f"missing {tok} in swarm_blackboard.js"

    lab = (REPO_ROOT / "examples" / "swarm_playground.html").read_text(encoding="utf-8")
    for tok in ("btn-chaos-break", "btn-save-art", "g1-orbital-target", "ops-rate", "__psyPlayground"):
        assert tok in lab, f"missing {tok} in swarm_playground.html"
