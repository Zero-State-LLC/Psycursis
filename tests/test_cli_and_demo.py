"""Tests for CLI config generation and the 8-cursor swarm demo script."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def test_cli_print_mcp_config() -> None:
    env = os.environ.copy()
    env["PYTHONPATH"] = str(ROOT / "src")
    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "psycursis.cli",
            "--print-mcp-config",
            "--backend",
            "auto",
            "--cdp-url",
            "http://127.0.0.1:9222",
            "--cdp-mode",
            "pointer",
        ],
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    data = json.loads(proc.stdout)
    server = data["mcpServers"]["psycursis"]
    assert server["command"] == sys.executable
    assert "--cdp-url" in server["args"]
    assert "http://127.0.0.1:9222" in server["args"]
    assert server["env"]["PYTHONPATH"] == str(ROOT / "src")


def test_swarm_demo_dry_run() -> None:
    env = os.environ.copy()
    env["PYTHONPATH"] = str(ROOT / "src")
    proc = subprocess.run(
        [sys.executable, str(ROOT / "examples" / "run_cdp_swarm_demo.py"), "--dry-run"],
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    summary = json.loads(proc.stdout)
    assert summary["cursors"] == 8
    assert summary["dry_run"] is True
    assert summary["moves_dispatched"] == 8
    assert summary["parallel_drag_count"] == 8
    assert summary["clicks_dispatched"] == 3
