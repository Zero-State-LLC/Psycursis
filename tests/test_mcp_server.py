"""End-to-end subprocess test for the MCP JSON-RPC 2.0 stdio server."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _rpc(proc: subprocess.Popen[str], msg: dict) -> dict:
    assert proc.stdin is not None and proc.stdout is not None
    proc.stdin.write(json.dumps(msg) + "\n")
    proc.stdin.flush()
    line = proc.stdout.readline()
    assert line, f"Unexpected EOF from MCP server (stderr={proc.stderr.read() if proc.stderr else ''})"
    return json.loads(line)


def test_mcp_server_stdio_end_to_end() -> None:
    env = os.environ.copy()
    env["PYTHONPATH"] = str(ROOT / "src")
    proc = subprocess.Popen(
        [sys.executable, "-m", "psycursis.cli", "--backend", "mock"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        env=env,
    )
    try:
        # 1. Initialize
        init_resp = _rpc(
            proc,
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {"protocolVersion": "2024-11-05", "capabilities": {}, "clientInfo": {"name": "pytest"}},
            },
        )
        assert init_resp["result"]["serverInfo"]["name"] == "psycursis"
        assert init_resp["result"]["protocolVersion"] == "2024-11-05"

        # 2. Notification (no response expected)
        assert proc.stdin is not None
        proc.stdin.write(json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized", "params": {}}) + "\n")
        proc.stdin.flush()

        # 3. tools/list
        tools_resp = _rpc(proc, {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}})
        tool_names = [t["name"] for t in tools_resp["result"]["tools"]]
        expected = {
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
            "cdp_snapshot",
            "cdp_list_tabs",
            "cdp_attach_tabs",
            "fill_form_parallel",
            "cursor_lease",
            "cursor_release",
            "qa_race_test",
            "host_bridge_status",
            "swarm_step",
            "swarm_run",
            "cdp_navigate",
            "cdp_new_tab",
            "cdp_close_tab",
            "cdp_press_key",
            "cdp_select_option",
            "cdp_wait_for",
            "cdp_extract",
            "cdp_screenshot",
            "tuning_set",
            "course_benchmark",
            "policy_set",
            "swarm_resume",
            "trace_control",
            "swarm_fork",
            "swarm_relay",
            "qa_chaos_swarm",
            "cdp_layout_audit",
            "coop_set_human_bubble",
            "reflex_manage",
            "swarm_command",
            "portal_teleport",
            "ghost_compare",
            "mesh_dispatch",
            "blackboard_sketch",
            "cdp_network_fault",
            "cdp_state_checkpoint",
            "swarm_matrix",
            "cdp_hotfix_preview",
            "cdp_a11y_audit",
            "playbook_manage",
            "mission_control_status",
            "native_engine_status",
            "swarm_physics_plan",
            "vision_diff_hotspots",
            "vision_locate_template",
            "vision_predict_intercept",
            "swarm_plan_dag",
            "memory_manage",
            "overlay_render_frame",
            "cdp_context_manage",
            "cdp_session_vault",
            "cdp_upload_files",
            "cdp_wait_download",
            "cdp_network_capture",
            "cdp_network_mock",
            "cdp_locate_healed",
            "trace_compile_playbook",
            "vision_ssim_diff",
            "vision_watch",
            "cursor_trajectory_plan",
            "cdp_perf_audit",
            "cdp_windows",
            "fleet_manage",
        }
        assert set(tool_names) == expected

        # 3b. resources/list & resources/read
        res_list = _rpc(proc, {"jsonrpc": "2.0", "id": 201, "method": "resources/list", "params": {}})
        assert len(res_list["result"]["resources"]) == 14
        res_read = _rpc(
            proc,
            {"jsonrpc": "2.0", "id": 202, "method": "resources/read", "params": {"uri": "psycursis://capabilities"}},
        )
        assert "parallel_drag_mode" in res_read["result"]["contents"][0]["text"]

        # 3c. Strict schema validation error code
        bad_schema = _rpc(
            proc,
            {
                "jsonrpc": "2.0",
                "id": 203,
                "method": "tools/call",
                "params": {"name": "trace_control", "arguments": {"action": "invalid"}},
            },
        )
        assert bad_schema["result"]["isError"] is True
        assert json.loads(bad_schema["result"]["content"][0]["text"])["code"] == "invalid_arguments"

        # 4. pool_init(count=10)
        call_init = _rpc(
            proc,
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {
                    "name": "pool_init",
                    "arguments": {"count": 10, "target": {"pid": 777, "window_id": 1}},
                },
            },
        )
        assert call_init["result"]["isError"] is False
        init_data = json.loads(call_init["result"]["content"][0]["text"])
        assert init_data["count"] == 10
        assert init_data["cursors"][0]["label"] == "AI-01"

        # 5. pool_capabilities
        caps_resp = _rpc(
            proc,
            {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "pool_capabilities", "arguments": {}}},
        )
        caps = json.loads(caps_resp["result"]["content"][0]["text"])
        assert "parallel_drag_mode" in caps
        assert "display_server" in caps

        # 6. cursor_batch with 10 cursors (including AI-01 alias)
        actions = [
            {"cursor_id": "AI-01" if i == 1 else f"c{i}", "action": "move", "x": 50 * i, "y": 100}
            for i in range(1, 11)
        ]
        batch_resp = _rpc(
            proc,
            {"jsonrpc": "2.0", "id": 5, "method": "tools/call", "params": {"name": "cursor_batch", "arguments": {"actions": actions}}},
        )
        assert batch_resp["result"]["isError"] is False
        assert json.loads(batch_resp["result"]["content"][0]["text"])["count"] == 10

        # 7. cursor_parallel_drag with 5 cursors
        drags = [
            {"cursor_id": f"c{i}", "from_x": 10 * i, "from_y": 20, "to_x": 10 * i + 40, "to_y": 80, "steps": 2, "duration_ms": 0}
            for i in range(1, 6)
        ]
        drag_resp = _rpc(
            proc,
            {"jsonrpc": "2.0", "id": 6, "method": "tools/call", "params": {"name": "cursor_parallel_drag", "arguments": {"drags": drags}}},
        )
        assert drag_resp["result"]["isError"] is False
        drag_data = json.loads(drag_resp["result"]["content"][0]["text"])
        assert drag_data["execution_mode"] == "serialized_fallback"
        assert drag_data["count"] == 5

        # 8. pool_status
        status_resp = _rpc(
            proc,
            {"jsonrpc": "2.0", "id": 7, "method": "tools/call", "params": {"name": "pool_status", "arguments": {}}},
        )
        status_data = json.loads(status_resp["result"]["content"][0]["text"])
        assert status_data["initialized"] is True
        assert status_data["count"] == 10

        # 9. Error handling: unknown cursor & unknown tool
        bad_cursor = _rpc(
            proc,
            {"jsonrpc": "2.0", "id": 8, "method": "tools/call", "params": {"name": "cursor_move", "arguments": {"cursor_id": "c99", "x": 1, "y": 2}}},
        )
        assert bad_cursor["result"]["isError"] is True
        assert "c99" in bad_cursor["result"]["content"][0]["text"]

        bad_tool = _rpc(
            proc,
            {"jsonrpc": "2.0", "id": 9, "method": "tools/call", "params": {"name": "nope", "arguments": {}}},
        )
        assert bad_tool["result"]["isError"] is True

        # 10. New v0.2 tools: cursor_lease, cursor_release, fill_form_parallel, qa_race_test, host_bridge_status
        lease_resp = _rpc(
            proc,
            {
                "jsonrpc": "2.0",
                "id": 10,
                "method": "tools/call",
                "params": {"name": "cursor_lease", "arguments": {"cursor_id": "c1", "owner": "agent-a", "pane": "Book1"}},
            },
        )
        assert lease_resp["result"]["isError"] is False
        assert json.loads(lease_resp["result"]["content"][0]["text"])["owner"] == "agent-a"

        rel_resp = _rpc(
            proc,
            {
                "jsonrpc": "2.0",
                "id": 11,
                "method": "tools/call",
                "params": {"name": "cursor_release", "arguments": {"cursor_id": "c1", "owner": "agent-a"}},
            },
        )
        assert json.loads(rel_resp["result"]["content"][0]["text"])["released"] == ["c1"]

        fill_resp = _rpc(
            proc,
            {
                "jsonrpc": "2.0",
                "id": 12,
                "method": "tools/call",
                "params": {
                    "name": "fill_form_parallel",
                    "arguments": {
                        "fields": [
                            {"element_token": "f1", "value": "Alice"},
                            {"element_token": "f2", "value": "alice@example.com"},
                        ],
                        "observe": True,
                    },
                },
            },
        )
        fill_data = json.loads(fill_resp["result"]["content"][0]["text"])
        assert fill_data["count"] == 2
        assert fill_data["observation"]["source"] == "cua_driver_since_diff"

        race_resp = _rpc(
            proc,
            {
                "jsonrpc": "2.0",
                "id": 13,
                "method": "tools/call",
                "params": {
                    "name": "qa_race_test",
                    "arguments": {
                        "scenario": "simultaneous_click",
                        "targets": [{"element_token": "submit"}],
                    },
                },
            },
        )
        race_data = json.loads(race_resp["result"]["content"][0]["text"])
        assert race_data["error_count"] == 0

        bridge_resp = _rpc(
            proc,
            {
                "jsonrpc": "2.0",
                "id": 14,
                "method": "tools/call",
                "params": {"name": "host_bridge_status", "arguments": {"probe_ports": []}},
            },
        )
        bridge_data = json.loads(bridge_resp["result"]["content"][0]["text"])
        assert "networking_mode" in bridge_data
        assert "launch_commands" in bridge_data

        # 10b. Jev swarm tools: swarm_step and swarm_run
        step_resp = _rpc(
            proc,
            {
                "jsonrpc": "2.0",
                "id": 140,
                "method": "tools/call",
                "params": {
                    "name": "swarm_step",
                    "arguments": {
                        "goals": [{"cursor_id": "c1", "goal": "Submit form"}],
                        "confidence_threshold": 0.1,
                    },
                },
            },
        )
        assert step_resp["result"]["isError"] is False
        step_data = json.loads(step_resp["result"]["content"][0]["text"])
        assert len(step_data["results"]) == 1

        run_resp = _rpc(
            proc,
            {
                "jsonrpc": "2.0",
                "id": 141,
                "method": "tools/call",
                "params": {
                    "name": "swarm_run",
                    "arguments": {
                        "goals": [{"cursor_id": "c2", "goal": "Cancel dialog"}],
                        "max_steps": 3,
                        "confidence_threshold": 0.1,
                    },
                },
            },
        )
        assert run_resp["result"]["isError"] is False
        run_data = json.loads(run_resp["result"]["content"][0]["text"])
        assert run_data["steps_run"] >= 1

        # 10c. Tuning & benchmark tools
        tune_resp = _rpc(
            proc,
            {
                "jsonrpc": "2.0",
                "id": 142,
                "method": "tools/call",
                "params": {"name": "tuning_set", "arguments": {"preset": "turbo", "overrides": {"drag_steps": 5}}},
            },
        )
        assert tune_resp["result"]["isError"] is False
        tune_data = json.loads(tune_resp["result"]["content"][0]["text"])
        assert tune_data["preset"] == "turbo"
        assert tune_data["drag_steps"] == 5

        bench_resp = _rpc(
            proc,
            {
                "jsonrpc": "2.0",
                "id": 143,
                "method": "tools/call",
                "params": {"name": "course_benchmark", "arguments": {}},
            },
        )
        assert bench_resp["result"]["isError"] is False
        bench_data = json.loads(bench_resp["result"]["content"][0]["text"])
        assert bench_data["passed_stages"] == 6

        # 10d. v1.0 governance & replay tools
        pol_resp = _rpc(
            proc,
            {
                "jsonrpc": "2.0",
                "id": 144,
                "method": "tools/call",
                "params": {"name": "policy_set", "arguments": {"block_destructive": True}},
            },
        )
        assert json.loads(pol_resp["result"]["content"][0]["text"])["block_destructive"] is True

        tr_resp = _rpc(
            proc,
            {
                "jsonrpc": "2.0",
                "id": 145,
                "method": "tools/call",
                "params": {"name": "trace_control", "arguments": {"action": "status"}},
            },
        )
        assert tr_resp["result"]["isError"] is False

        sr_resp = _rpc(
            proc,
            {
                "jsonrpc": "2.0",
                "id": 146,
                "method": "tools/call",
                "params": {"name": "swarm_resume", "arguments": {"cursor_id": "c1", "decision": "abort"}},
            },
        )
        assert json.loads(sr_resp["result"]["content"][0]["text"])["decision"] == "abort"

        # 10e. v2.0 flagship tools
        rfx_resp = _rpc(
            proc,
            {"jsonrpc": "2.0", "id": 147, "method": "tools/call", "params": {"name": "reflex_manage", "arguments": {"action": "list"}}},
        )
        assert rfx_resp["result"]["isError"] is False

        bb_res = _rpc(
            proc,
            {"jsonrpc": "2.0", "id": 148, "method": "resources/read", "params": {"uri": "psycursis://blackboard"}},
        )
        assert "keys" in bb_res["result"]["contents"][0]["text"]

        # 10f. v3.0 hyper-swarm tools
        cmd_resp = _rpc(
            proc,
            {"jsonrpc": "2.0", "id": 149, "method": "tools/call", "params": {"name": "swarm_command", "arguments": {"utterance": "showcase"}}},
        )
        assert json.loads(cmd_resp["result"]["content"][0]["text"])["intent"] == "preset"

        mesh_res = _rpc(
            proc,
            {"jsonrpc": "2.0", "id": 150, "method": "resources/read", "params": {"uri": "psycursis://mesh"}},
        )
        assert "nodes" in mesh_res["result"]["contents"][0]["text"]

        # 11. pool_close
        close_resp = _rpc(
            proc,
            {"jsonrpc": "2.0", "id": 15, "method": "tools/call", "params": {"name": "pool_close", "arguments": {}}},
        )
        assert json.loads(close_resp["result"]["content"][0]["text"])["closed"] is True
    finally:
        if proc.stdin:
            proc.stdin.close()
        proc.wait(timeout=5)
