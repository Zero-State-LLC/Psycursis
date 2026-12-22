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


def test_sci_fi_playground_assets() -> None:
    fx_path = ROOT / "examples" / "psycursis_fx.js"
    course_path = ROOT / "examples" / "obstacle_course.html"
    lab_path = ROOT / "examples" / "swarm_playground.html"

    assert fx_path.is_file()
    assert course_path.is_file()
    assert lab_path.is_file()

    fx_text = fx_path.read_text(encoding="utf-8")
    for token in ("PsyFx", "__psy_bg_canvas", "__psy_fx_canvas", "AudioContext"):
        assert token in fx_text, f"missing {token} in psycursis_fx.js"

    course_text = course_path.read_text(encoding="utf-8")
    for token in (
        "psycursis_fx.js",
        "btn-promo",
        "btn-sfx",
        "psy-threat-modal",
        "psy-wave-banner",
        "generateWaveConfig",
        "shuffle",
    ):
        assert token in course_text, f"missing {token} in obstacle_course.html"

    lab_text = lab_path.read_text(encoding="utf-8")
    for token in (
        "psycursis_fx.js",
        "swarm_blackboard.js",
        "swarm-blackboard",
        "btn-new-art",
        "btn-studio",
        "btn-promo",
        "btn-sfx",
        "getLivePeakX",
        "runAgentLoop",
    ):
        assert token in lab_text, f"missing {token} in swarm_playground.html"

    bb_path = ROOT / "examples" / "swarm_blackboard.js"
    assert bb_path.is_file()
    bb_text = bb_path.read_text(encoding="utf-8")
    assert "PsyBlackboard" in bb_text
    assert "Lorenz Strange Attractor" in bb_text
