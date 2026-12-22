"""Zero-dependency async JSON-RPC 2.0 MCP server over stdio."""

from __future__ import annotations

import asyncio
import json
import sys
from typing import Any

from ._version import __version__
from .coordinator import MultiCursorCoordinator
from .models import DragSpec, RegionBounds, TargetWindow
from .wsl_bridge import get_host_bridge_status

_SUPPORTED_PROTOCOLS = ("2024-11-05", "2025-03-26", "2025-06-18", "2025-11-25")

_PROMPT_DEFINITIONS: list[dict[str, Any]] = [
    {
        "name": "psycursis_quickstart",
        "description": "Fastest 1-turn parallel multi-cursor workflow and tool profile guide.",
        "arguments": [
            {"name": "goal", "description": "Optional task objective.", "required": False},
        ],
    },
    {
        "name": "parallel_form_fill",
        "description": "Navigate to a page, snapshot DOM refs, and fill multiple fields in parallel.",
        "arguments": [
            {"name": "url", "description": "Target page URL.", "required": True},
            {"name": "fields_hint", "description": "Fields or values to populate.", "required": False},
        ],
    },
    {
        "name": "chaos_qa_audit",
        "description": "Run WCAG A11y, layout overlap, race condition, and fault-injection QA checks.",
        "arguments": [
            {"name": "url", "description": "Target application URL.", "required": True},
        ],
    },
    {
        "name": "dag_orchestration",
        "description": "Plan and execute a parallel topological DAG and sketch it to the Cognitive Whiteboard.",
        "arguments": [
            {"name": "objective", "description": "Mission objective to decompose into waves.", "required": True},
        ],
    },
    {
        "name": "vision_intercept",
        "description": "Use Rust System-0 vision diff, template locate, and optical-flow intercept prediction.",
        "arguments": [
            {"name": "target_hint", "description": "Visual element or moving target to intercept.", "required": False},
        ],
    },
]


def _render_prompt(name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    """Render an MCP prompt definition into a user prompt message."""
    goal = str(arguments.get("goal") or "explore and automate the active target")
    url = str(arguments.get("url") or "http://127.0.0.1:8789/swarm_playground.html")
    fields_hint = str(arguments.get("fields_hint") or "all visible form inputs")
    objective = str(arguments.get("objective") or "audit, optimize, and verify the workspace")
    target_hint = str(arguments.get("target_hint") or "primary moving target")

    prompts: dict[str, tuple[str, str]] = {
        "psycursis_quickstart": (
            "Fastest 1-turn parallel multi-cursor workflow and tool profile guide.",
            (
                f"Use Psycursis to {goal}. Start with `pool_init` (5-8 cursors, e.g. AI-01..AI-08) "
                "and `pool_capabilities` to verify the active backend tier. For web/Electron targets, "
                "call `cdp_snapshot` once to stamp compact DOM refs (`e1`, `e2`, ...), then batch "
                "concurrent work via `cursor_batch` or `fill_form_parallel` with `observe: true`. "
                "Finish with `pool_close`. Use `--tool-profile core|browser|qa|full` to trim token cost."
            ),
        ),
        "parallel_form_fill": (
            "Navigate to a page, snapshot DOM refs, and fill multiple fields in parallel.",
            (
                f"1. Call `pool_init` with `cdp_url` attached and 4-6 cursors.\n"
                f"2. Call `cdp_navigate` to `{url}` and `cdp_snapshot` to collect DOM refs.\n"
                f"3. Call `fill_form_parallel` to populate {fields_hint} simultaneously with one cursor per field.\n"
                "4. Verify state via `cdp_extract` or `observe: true` and finish with `pool_close`."
            ),
        ),
        "chaos_qa_audit": (
            "Run WCAG A11y, layout overlap, race condition, and fault-injection QA checks.",
            (
                f"Audit `{url}` with Psycursis QA swarm:\n"
                "1. Call `cdp_state_checkpoint` to capture a clean baseline.\n"
                "2. Run `cdp_a11y_audit` and `cdp_layout_audit` to detect contrast, ARIA, target-size, and overlap issues.\n"
                "3. Run `cdp_network_fault` (e.g. HTTP 503 on API routes) to verify graceful degradation, then clear faults.\n"
                "4. Run `qa_race_test` on submit/checkout controls to catch double-submit bugs.\n"
                "5. Restore state if needed via `cdp_state_checkpoint` and report verified findings."
            ),
        ),
        "dag_orchestration": (
            "Plan and execute a parallel topological DAG and sketch it to the Cognitive Whiteboard.",
            (
                f"Decompose `{objective}` into a dependency graph and call `swarm_plan_dag` with "
                "`sketch: true` and `execute: true` so independent nodes run concurrently in waves "
                "and visualize on the Cognitive Whiteboard (`psycursis://dag`, `psycursis://sketch`). "
                "Persist outcomes with `memory_manage` (`psycursis://memory`)."
            ),
        ),
        "vision_intercept": (
            "Use Rust System-0 vision diff, template locate, and optical-flow intercept prediction.",
            (
                f"Track and intercept `{target_hint}` using the zero-crate Rust native engine:\n"
                "1. Confirm acceleration via `native_engine_status` (`psycursis://native`).\n"
                "2. Detect motion hotspots with `vision_diff_hotspots` or match regions with `vision_locate_template`.\n"
                "3. Predict lead coordinates with `vision_predict_intercept` and avoid collisions via `swarm_physics_plan`.\n"
                "4. Execute the intercept with `cursor_batch` or `cursor_click`."
            ),
        ),
    }
    if name not in prompts:
        raise KeyError(f"Unknown prompt: {name!r}")
    description, text = prompts[name]
    return {
        "description": description,
        "messages": [{"role": "user", "content": {"type": "text", "text": text}}],
    }

_TARGET_SCHEMA: dict[str, Any] = {
    "type": "object",
    "description": "Optional override for the target window.",
    "properties": {
        "pid": {"type": "integer"},
        "window_id": {"type": "integer"},
        "app": {"type": "string"},
        "cdp_url": {"type": "string"},
    },
}

_BOUNDS_SCHEMA: dict[str, Any] = {
    "type": "object",
    "required": ["x", "y", "width", "height"],
    "properties": {
        "x": {"type": "number"},
        "y": {"type": "number"},
        "width": {"type": "number"},
        "height": {"type": "number"},
    },
}

_GOAL_ITEM_SCHEMA: dict[str, Any] = {
    "type": "object",
    "required": ["goal"],
    "properties": {
        "cursor_id": {"type": "string"},
        "goal": {"type": "string"},
        "pane": {"type": "string"},
        "bounds": _BOUNDS_SCHEMA,
        "preset_values": {"type": "object", "additionalProperties": {"type": "string"}},
        "max_elements": {"type": "integer", "minimum": 1, "default": 80},
        "max_actions": {"type": "integer", "minimum": 1, "default": 12},
    },
}

TOOL_DEFINITIONS: list[dict[str, Any]] = [
    {
        "name": "pool_init",
        "description": (
            "Initialize or resize the virtual cursor pool (1-64 cursors, e.g. 5-16 or 32-64) "
            "with colored badges (AI-01, AI-02, ...), optional pane labels, conflict policy, "
            "lease enforcement, and optional CDP / OS multi-touch backends."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "count": {"type": "integer", "minimum": 1, "maximum": 64, "default": 5},
                "target": _TARGET_SCHEMA,
                "conflict_policy": {
                    "type": "string",
                    "enum": ["switched", "parallel", "serialize"],
                    "default": "switched",
                },
                "enforce_leases": {"type": "boolean", "default": False},
                "allowed_hosts": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Optional host allowlist for browser navigation and Jev link safety.",
                },
                "cdp_url": {"type": "string"},
                "cdp_mode": {"type": "string", "enum": ["hybrid", "pointer", "touch"], "default": "hybrid"},
                "enable_multitouch": {"type": "boolean", "default": False},
                "label_prefix": {"type": "string", "default": "AI-"},
                "panes": {
                    "type": "object",
                    "additionalProperties": {"type": "string"},
                    "description": "Optional map from cursor_id/label (e.g. 'c1' or 'AI-01') to pane name.",
                },
            },
        },
    },
    {
        "name": "pool_status",
        "description": "Return current cursor pool state, positions, labels, panes, leases, and capabilities.",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "pool_capabilities",
        "description": "Report honest host/target multi-cursor capabilities and active parallel drag mode.",
        "inputSchema": {
            "type": "object",
            "properties": {"target": _TARGET_SCHEMA},
        },
    },
    {
        "name": "pool_close",
        "description": "Close active backends, clean up virtual pointers/tabs/leases, and clear the cursor pool.",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "cursor_move",
        "description": "Move a cursor concurrently to (x, y), optionally interpolating smoothly over steps.",
        "inputSchema": {
            "type": "object",
            "required": ["cursor_id", "x", "y"],
            "properties": {
                "cursor_id": {"type": "string", "description": "Cursor ID (e.g. 'c1') or label (e.g. 'AI-01')."},
                "x": {"type": "number"},
                "y": {"type": "number"},
                "steps": {"type": "integer", "minimum": 1, "default": 1},
                "duration_ms": {"type": "integer", "minimum": 0, "default": 0},
                "owner": {"type": "string"},
                "target": _TARGET_SCHEMA,
            },
        },
    },
    {
        "name": "cursor_click",
        "description": (
            "Click using an accessibility element_token (concurrent), a CDP DOM ref (e.g. 'e1'), "
            "or pixel coordinates (guarded by conflict_policy on native windows)."
        ),
        "inputSchema": {
            "type": "object",
            "required": ["cursor_id"],
            "properties": {
                "cursor_id": {"type": "string"},
                "x": {"type": "number"},
                "y": {"type": "number"},
                "element_token": {"type": "string"},
                "ref": {"type": "string", "description": "DOM ref stamped by cdp_snapshot (e.g. 'e3')."},
                "button": {"type": "string", "enum": ["left", "right", "middle"], "default": "left"},
                "clicks": {"type": "integer", "minimum": 1, "default": 1},
                "owner": {"type": "string"},
                "target": _TARGET_SCHEMA,
            },
        },
    },
    {
        "name": "cursor_drag",
        "description": "Drag a single cursor from (from_x, from_y) to (to_x, to_y).",
        "inputSchema": {
            "type": "object",
            "required": ["cursor_id", "from_x", "from_y", "to_x", "to_y"],
            "properties": {
                "cursor_id": {"type": "string"},
                "from_x": {"type": "number"},
                "from_y": {"type": "number"},
                "to_x": {"type": "number"},
                "to_y": {"type": "number"},
                "steps": {"type": "integer", "minimum": 1, "default": 12},
                "duration_ms": {"type": "integer", "minimum": 0, "default": 250},
                "button": {"type": "string", "enum": ["left", "right", "middle"], "default": "left"},
                "owner": {"type": "string"},
                "target": _TARGET_SCHEMA,
            },
        },
    },
    {
        "name": "cursor_scroll",
        "description": "Scroll at (x, y) using the specified cursor.",
        "inputSchema": {
            "type": "object",
            "required": ["cursor_id", "x", "y"],
            "properties": {
                "cursor_id": {"type": "string"},
                "x": {"type": "number"},
                "y": {"type": "number"},
                "dx": {"type": "number", "default": 0},
                "dy": {"type": "number", "default": 0},
                "owner": {"type": "string"},
                "target": _TARGET_SCHEMA,
            },
        },
    },
    {
        "name": "cursor_type",
        "description": "Type text into a CDP DOM ref, (x, y), accessibility element_token, or focused window.",
        "inputSchema": {
            "type": "object",
            "required": ["cursor_id", "text"],
            "properties": {
                "cursor_id": {"type": "string"},
                "text": {"type": "string"},
                "element_token": {"type": "string"},
                "ref": {"type": "string"},
                "x": {"type": "number"},
                "y": {"type": "number"},
                "owner": {"type": "string"},
                "target": _TARGET_SCHEMA,
            },
        },
    },
    {
        "name": "cursor_batch",
        "description": (
            "Dispatch heterogeneous actions (move, click, drag, scroll, type_text) across "
            "multiple cursors concurrently. Set observe=true to return DOM/AX delta changes."
        ),
        "inputSchema": {
            "type": "object",
            "required": ["actions"],
            "properties": {
                "actions": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "required": ["cursor_id", "action"],
                        "properties": {
                            "cursor_id": {"type": "string"},
                            "action": {
                                "type": "string",
                                "enum": ["move", "click", "drag", "scroll", "type", "type_text"],
                            },
                            "x": {"type": "number"},
                            "y": {"type": "number"},
                            "from_x": {"type": "number"},
                            "from_y": {"type": "number"},
                            "to_x": {"type": "number"},
                            "to_y": {"type": "number"},
                            "dx": {"type": "number"},
                            "dy": {"type": "number"},
                            "steps": {"type": "integer"},
                            "duration_ms": {"type": "integer"},
                            "button": {"type": "string"},
                            "clicks": {"type": "integer"},
                            "element_token": {"type": "string"},
                            "ref": {"type": "string"},
                            "text": {"type": "string"},
                            "owner": {"type": "string"},
                            "target": _TARGET_SCHEMA,
                        },
                    },
                },
                "observe": {"type": "boolean", "default": False},
                "target": _TARGET_SCHEMA,
            },
        },
    },
    {
        "name": "cursor_parallel_drag",
        "description": (
            "Execute multiple simultaneous drags using the best available tier: "
            "CDP browser/Electron -> Linux X11 MPX -> OS multi-touch -> serialized fallback."
        ),
        "inputSchema": {
            "type": "object",
            "required": ["drags"],
            "properties": {
                "drags": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "required": ["cursor_id", "from_x", "from_y", "to_x", "to_y"],
                        "properties": {
                            "cursor_id": {"type": "string"},
                            "from_x": {"type": "number"},
                            "from_y": {"type": "number"},
                            "to_x": {"type": "number"},
                            "to_y": {"type": "number"},
                            "steps": {"type": "integer", "minimum": 1, "default": 12},
                            "duration_ms": {"type": "integer", "minimum": 0, "default": 250},
                            "button": {"type": "string", "default": "left"},
                        },
                    },
                },
                "observe": {"type": "boolean", "default": False},
                "target": _TARGET_SCHEMA,
                "preferred_tier": {
                    "type": "string",
                    "enum": [
                        "auto",
                        "cdp_browser",
                        "linux_mpx",
                        "windows_touch",
                        "linux_uinput_touch",
                        "os_multitouch",
                    ],
                    "default": "auto",
                },
            },
        },
    },
    {
        "name": "window_state",
        "description": "Snapshot the target window's accessibility tree, optional diff (`since`), and optional screenshot.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "cursor_id": {"type": "string"},
                "target": _TARGET_SCHEMA,
                "include_screenshot": {"type": "boolean", "default": False},
                "tree_format": {"type": "string", "default": "elements"},
                "since": {"type": "string"},
            },
        },
    },
    {
        "name": "cdp_snapshot",
        "description": "Scan interactive DOM elements in the active CDP page, assign refs (e1..eN), and return bounding boxes.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "cursor_id": {"type": "string"},
                "max_elements": {"type": "integer", "minimum": 1, "maximum": 500, "default": 120},
            },
        },
    },
    {
        "name": "cdp_list_tabs",
        "description": "List open Chromium/Electron page targets exposed by a CDP endpoint.",
        "inputSchema": {
            "type": "object",
            "properties": {"cdp_url": {"type": "string"}},
        },
    },
    {
        "name": "cdp_attach_tabs",
        "description": "Attach pool cursors to individual browser tabs (1 cursor = 1 tab, round-robin or explicit map).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "cdp_url": {"type": "string"},
                "mapping": {
                    "type": "object",
                    "additionalProperties": {"type": "string"},
                    "description": "Optional map from cursor_id/label to CDP target_id.",
                },
                "mode": {"type": "string", "enum": ["hybrid", "pointer", "touch"], "default": "hybrid"},
            },
        },
    },
    {
        "name": "fill_form_parallel",
        "description": "Fill or toggle multiple form fields concurrently across cursors in one call (auto round-robin).",
        "inputSchema": {
            "type": "object",
            "required": ["fields"],
            "properties": {
                "fields": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "cursor_id": {"type": "string"},
                            "ref": {"type": "string"},
                            "element_token": {"type": "string"},
                            "x": {"type": "number"},
                            "y": {"type": "number"},
                            "value": {"type": "string"},
                            "text": {"type": "string"},
                            "click": {"type": "boolean"},
                            "owner": {"type": "string"},
                        },
                    },
                },
                "observe": {"type": "boolean", "default": False},
                "target": _TARGET_SCHEMA,
            },
        },
    },
    {
        "name": "cursor_lease",
        "description": "Claim exclusive ownership of a cursor and optional pane or bounding box region for a subagent.",
        "inputSchema": {
            "type": "object",
            "required": ["owner"],
            "properties": {
                "owner": {"type": "string"},
                "cursor_id": {"type": "string"},
                "pane": {"type": "string"},
                "bounds": _BOUNDS_SCHEMA,
                "target": _TARGET_SCHEMA,
            },
        },
    },
    {
        "name": "cursor_release",
        "description": "Release a leased cursor (by cursor_id) or all leases held by an owner.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "cursor_id": {"type": "string"},
                "owner": {"type": "string"},
            },
        },
    },
    {
        "name": "qa_race_test",
        "description": (
            "Fire synchronized concurrent clicks, competing drags, or a form storm across "
            "multiple cursors to surface UI race conditions and return anomalies + delta observation."
        ),
        "inputSchema": {
            "type": "object",
            "required": ["scenario", "targets"],
            "properties": {
                "scenario": {
                    "type": "string",
                    "enum": ["simultaneous_click", "competing_drags", "form_storm"],
                },
                "targets": {"type": "array", "items": {"type": "object"}},
                "cursor_ids": {"type": "array", "items": {"type": "string"}},
                "iterations": {"type": "integer", "minimum": 1, "default": 1},
                "observe": {"type": "boolean", "default": True},
                "target": _TARGET_SCHEMA,
            },
        },
    },
    {
        "name": "host_bridge_status",
        "description": (
            "Detect WSL2 networking mode (mirrored vs nat), probe reachable Windows/local CDP "
            "endpoints, and return PowerShell launch commands for Windows Chrome/Edge/cua-driver."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "probe_ports": {
                    "type": "array",
                    "items": {"type": "integer"},
                    "default": [9222, 9223, 9229],
                }
            },
        },
    },
    {
        "name": "swarm_step",
        "description": (
            "Run one parallel System-1 Jev decision + execution cycle across multiple cursors, "
            "rendering candidate probability heatmaps, lock-on reticles, live confidence pills, "
            "and updating the Swarm Brain HUD."
        ),
        "inputSchema": {
            "type": "object",
            "required": ["goals"],
            "properties": {
                "goals": {"type": "array", "items": _GOAL_ITEM_SCHEMA},
                "confidence_threshold": {"type": "number", "minimum": 0, "maximum": 1, "default": 0.65},
                "allow_destructive": {"type": "boolean", "default": False},
                "allowed_hosts": {"type": "array", "items": {"type": "string"}},
                "step_index": {"type": "integer", "minimum": 0, "default": 0},
                "target": _TARGET_SCHEMA,
            },
        },
    },
    {
        "name": "swarm_run",
        "description": (
            "Execute autonomous parallel System-1 Jev loops across multiple cursors until each "
            "cursor completes, pauses for System-2 escalation, or reaches max_steps."
        ),
        "inputSchema": {
            "type": "object",
            "required": ["goals"],
            "properties": {
                "goals": {"type": "array", "items": _GOAL_ITEM_SCHEMA},
                "max_steps": {"type": "integer", "minimum": 1, "maximum": 50, "default": 6},
                "confidence_threshold": {"type": "number", "minimum": 0, "maximum": 1, "default": 0.65},
                "allow_destructive": {"type": "boolean", "default": False},
                "allowed_hosts": {"type": "array", "items": {"type": "string"}},
                "target": _TARGET_SCHEMA,
            },
        },
    },
    {
        "name": "cdp_navigate",
        "description": "Navigate a CDP tab to a URL (enforces allowed_hosts), waiting for load and auto-reinjecting the overlay.",
        "inputSchema": {
            "type": "object",
            "required": ["url"],
            "properties": {
                "url": {"type": "string"},
                "cursor_id": {"type": "string"},
                "wait_ms": {"type": "integer", "minimum": 0, "default": 8000},
            },
        },
    },
    {
        "name": "cdp_new_tab",
        "description": "Open a new Chromium/Electron tab via /json/new and optionally bind it to a cursor.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "url": {"type": "string", "default": "about:blank"},
                "cdp_url": {"type": "string"},
                "cursor_id": {"type": "string"},
                "mode": {"type": "string", "enum": ["hybrid", "pointer", "touch"], "default": "hybrid"},
            },
        },
    },
    {
        "name": "cdp_close_tab",
        "description": "Close a Chromium/Electron tab by target_id and detach any bound cursor.",
        "inputSchema": {
            "type": "object",
            "required": ["target_id"],
            "properties": {
                "target_id": {"type": "string"},
                "cdp_url": {"type": "string"},
            },
        },
    },
    {
        "name": "cdp_press_key",
        "description": "Send a trusted CDP keyboard event (Enter, Tab, Escape, arrows, modifiers, or character).",
        "inputSchema": {
            "type": "object",
            "required": ["cursor_id", "key"],
            "properties": {
                "cursor_id": {"type": "string"},
                "key": {"type": "string"},
                "modifiers": {"type": "array", "items": {"type": "string"}},
            },
        },
    },
    {
        "name": "cdp_select_option",
        "description": "Select an option on a native <select> element by ref and value or visible text.",
        "inputSchema": {
            "type": "object",
            "required": ["cursor_id", "ref", "value"],
            "properties": {
                "cursor_id": {"type": "string"},
                "ref": {"type": "string"},
                "value": {"type": "string"},
            },
        },
    },
    {
        "name": "cdp_wait_for",
        "description": "Poll until a CSS selector and/or visible text appears in the page (supports Shadow DOM & same-origin iframes).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "cursor_id": {"type": "string"},
                "selector": {"type": "string"},
                "text": {"type": "string"},
                "timeout_ms": {"type": "integer", "minimum": 0, "default": 5000},
                "poll_ms": {"type": "integer", "minimum": 20, "default": 120},
            },
        },
    },
    {
        "name": "cdp_extract",
        "description": "Extract compact visible text, links, or tables from a CDP tab (excluding scripts, styles, and Psycursis overlay).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "cursor_id": {"type": "string"},
                "mode": {"type": "string", "enum": ["text", "links", "tables"], "default": "text"},
                "max_chars": {"type": "integer", "minimum": 100, "maximum": 50000, "default": 4000},
            },
        },
    },
    {
        "name": "cdp_screenshot",
        "description": "Capture a screenshot of a CDP tab (optionally saving to out_path to avoid large inline base64).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "cursor_id": {"type": "string"},
                "format": {"type": "string", "enum": ["png", "jpeg"], "default": "png"},
                "quality": {"type": "integer", "minimum": 1, "maximum": 100, "default": 80},
                "full_page": {"type": "boolean", "default": False},
                "out_path": {"type": "string"},
            },
        },
    },
    {
        "name": "tuning_set",
        "description": "Apply a named tuning preset (turbo, balanced, careful, showcase) and/or override numeric parameters.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "preset": {"type": "string", "enum": ["turbo", "balanced", "careful", "showcase"]},
                "overrides": {"type": "object"},
            },
        },
    },
    {
        "name": "course_benchmark",
        "description": (
            "Run the 6-stage scored Psycursis benchmark suite (snapshot coalescing, parallel form fill, "
            "parallel multi-drag, lease isolation, destructive guardrail, race harness) and return recommendations."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "cdp_url": {"type": "string"},
                "preset": {"type": "string", "enum": ["turbo", "balanced", "careful", "showcase"]},
                "target": _TARGET_SCHEMA,
            },
        },
    },
    {
        "name": "policy_set",
        "description": "Configure coordinator-level SecurityPolicy (host allowlist, destructive blocking, secret redaction, default lease TTL).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "allowed_hosts": {"type": "array", "items": {"type": "string"}},
                "block_destructive": {"type": "boolean"},
                "redact_secrets": {"type": "boolean"},
                "default_lease_ttl_s": {"type": "number"},
            },
        },
    },
    {
        "name": "swarm_resume",
        "description": "Resolve an ESC-paused cursor from swarm_step/swarm_run via approve, override, or abort.",
        "inputSchema": {
            "type": "object",
            "required": ["cursor_id", "decision"],
            "properties": {
                "cursor_id": {"type": "string"},
                "decision": {"type": "string", "enum": ["approve", "override", "abort"]},
                "override_action": {"type": "object"},
                "reason": {"type": "string"},
                "target": _TARGET_SCHEMA,
            },
        },
    },
    {
        "name": "trace_control",
        "description": "Start, stop, inspect, or export redacted JSONL swarm execution traces for replay.",
        "inputSchema": {
            "type": "object",
            "required": ["action"],
            "properties": {
                "action": {"type": "string", "enum": ["start", "stop", "status", "export"]},
                "path": {"type": "string"},
                "limit": {"type": "integer", "minimum": 1, "maximum": 500},
            },
        },
    },
    {
        "name": "swarm_fork",
        "description": "Speculatively race multiple hypothesis branches concurrently across cursors and collapse losers on win.",
        "inputSchema": {
            "type": "object",
            "required": ["branches"],
            "properties": {
                "branches": {"type": "array", "items": {"type": "object"}},
                "collapse_on_win": {"type": "boolean"},
                "confidence_threshold": {"type": "number"},
                "target": _TARGET_SCHEMA,
            },
        },
    },
    {
        "name": "swarm_relay",
        "description": "Run a cursor-to-cursor relay pipeline sharing redacted values over the Swarm Blackboard with data-packet visuals.",
        "inputSchema": {
            "type": "object",
            "required": ["stages"],
            "properties": {
                "stages": {"type": "array", "items": {"type": "object"}},
                "target": _TARGET_SCHEMA,
            },
        },
    },
    {
        "name": "qa_chaos_swarm",
        "description": "Unleash concurrent chaos QA agents with optional network perturbation, layout overlap radar, Jev verdict, and pytest reproducer.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "url": {"type": "string"},
                "targets": {"type": "array", "items": {"type": "object"}},
                "cursor_count": {"type": "integer"},
                "duration_ms": {"type": "integer"},
                "network_chaos": {"type": "boolean"},
                "layout_audit": {"type": "boolean"},
                "target": _TARGET_SCHEMA,
            },
        },
    },
    {
        "name": "cdp_layout_audit",
        "description": "Run spatial geometry audit detecting overlapping interactive elements, clipped text, and offscreen controls.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "cursor_id": {"type": "string"},
                "highlight": {"type": "boolean"},
            },
        },
    },
    {
        "name": "coop_set_human_bubble",
        "description": "Set the human operator's moving personal force-field bubble so AI cursors yield around it in co-op play.",
        "inputSchema": {
            "type": "object",
            "required": ["x", "y"],
            "properties": {
                "x": {"type": "number"},
                "y": {"type": "number"},
                "radius": {"type": "number"},
                "active": {"type": "boolean"},
                "target": _TARGET_SCHEMA,
            },
        },
    },
    {
        "name": "reflex_manage",
        "description": "Compile, list, run (zero-token fast path with Jev self-healing), or delete muscle-memory reflexes.",
        "inputSchema": {
            "type": "object",
            "required": ["action"],
            "properties": {
                "action": {"type": "string", "enum": ["compile", "list", "run", "delete"]},
                "name": {"type": "string"},
                "steps": {"type": "array", "items": {"type": "object"}},
                "fallback_to_jev": {"type": "boolean"},
                "target": _TARGET_SCHEMA,
            },
        },
    },
    {
        "name": "swarm_command",
        "description": "Natural-language Voice/Text Conductor routing directives (turbo, shield, gremlins, radar, fork, safe mode) directly to the swarm.",
        "inputSchema": {
            "type": "object",
            "required": ["utterance"],
            "properties": {
                "utterance": {"type": "string"},
                "x": {"type": "number"},
                "y": {"type": "number"},
                "target": _TARGET_SCHEMA,
            },
        },
    },
    {
        "name": "portal_teleport",
        "description": "Open a visual wormhole between two cursors/tabs and teleport a redacted Blackboard value.",
        "inputSchema": {
            "type": "object",
            "required": ["source_cursor_id", "dest_cursor_id", "key"],
            "properties": {
                "source_cursor_id": {"type": "string"},
                "dest_cursor_id": {"type": "string"},
                "key": {"type": "string"},
                "value": {},
                "extract_mode": {"type": "string", "enum": ["text", "links", "tables"]},
                "paste_dest": {"type": "boolean"},
                "dest_ref": {"type": "string"},
                "target": _TARGET_SCHEMA,
            },
        },
    },
    {
        "name": "ghost_compare",
        "description": "Diff a compiled baseline reflex against live trace events to detect pixel drift, latency regressions, or missing steps.",
        "inputSchema": {
            "type": "object",
            "required": ["baseline_name"],
            "properties": {
                "baseline_name": {"type": "string"},
                "current_events": {"type": "array", "items": {"type": "object"}},
                "tolerance_px": {"type": "number"},
                "tolerance_ms": {"type": "number"},
            },
        },
    },
    {
        "name": "mesh_dispatch",
        "description": "Register, health-check, or fan out MCP tool calls across a distributed Streamable HTTP FleetMesh.",
        "inputSchema": {
            "type": "object",
            "required": ["action"],
            "properties": {
                "action": {"type": "string", "enum": ["register", "remove", "list", "health", "dispatch"]},
                "name": {"type": "string"},
                "url": {"type": "string"},
                "tool_name": {"type": "string"},
                "calls": {"type": "array", "items": {"type": "object"}},
            },
        },
    },
    # ------------------------------------------------------------------
    # Orbital v4.0: Cognitive Whiteboard, Chaos Proxy, Checkpoints,
    # Reality Matrix, Auto-Heal, A11y Radar, Playbooks & Mission Control
    # ------------------------------------------------------------------
    {
        "name": "blackboard_sketch",
        "description": "Draw, read, or clear a live architecture/thinking diagram on the AI Blackboard (redacted, streamed over SSE /events).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["draw", "get", "clear"], "default": "draw"},
                "title": {"type": "string"},
                "nodes": {"type": "array", "items": {"type": "object"}},
                "edges": {"type": "array", "items": {"type": "object"}},
                "callouts": {"type": "array", "items": {"type": "object"}},
            },
        },
    },
    {
        "name": "cdp_network_fault",
        "description": "Inject, list, or clear deterministic CDP Fetch fault-injection rules (503, delay_ms, fail_reason) against URL patterns.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["set", "clear", "list"], "default": "list"},
                "cursor_id": {"type": "string"},
                "rules": {"type": "array", "items": {"type": "object"}},
                "target": {"type": "object"},
            },
        },
    },
    {
        "name": "cdp_state_checkpoint",
        "description": "Save, restore, clone across tabs, list, or delete named browser state checkpoints (URL, cookies, storage, scroll, non-password forms).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["save", "restore", "clone", "list", "delete"], "default": "list"},
                "name": {"type": "string"},
                "cursor_id": {"type": "string"},
                "dest_cursor_ids": {"type": "array", "items": {"type": "string"}},
                "target": {"type": "object"},
            },
        },
    },
    {
        "name": "swarm_matrix",
        "description": "Execute a flow across parallel realities (viewports, mobile/desktop, color schemes, URLs) and diff layout/a11y/error divergences.",
        "inputSchema": {
            "type": "object",
            "required": ["realities"],
            "properties": {
                "realities": {"type": "array", "items": {"type": "object"}},
                "actions": {"type": "array", "items": {"type": "object"}},
                "target": {"type": "object"},
            },
        },
    },
    {
        "name": "cdp_hotfix_preview",
        "description": "Inject or revert a reversible live CSS hotfix preview and optionally re-run Layout Radar to confirm the fix delta.",
        "inputSchema": {
            "type": "object",
            "required": ["hotfix_id"],
            "properties": {
                "hotfix_id": {"type": "string"},
                "css": {"type": "string"},
                "revert": {"type": "boolean", "default": False},
                "cursor_id": {"type": "string"},
                "verify_audit": {"type": "boolean", "default": True},
                "target": {"type": "object"},
            },
        },
    },
    {
        "name": "cdp_a11y_audit",
        "description": "Audit WCAG contrast ratios, missing accessible names, tiny touch targets (<24px), tabindex hazards, and optionally return the friction heatmap.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "cursor_id": {"type": "string"},
                "highlight": {"type": "boolean", "default": True},
                "include_heatmap": {"type": "boolean", "default": True},
                "target": {"type": "object"},
            },
        },
    },
    {
        "name": "playbook_manage",
        "description": "Save, list, load, delete, or replay persistent parameterized JSON swarm playbooks on disk with Jev self-healing fallback.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["save", "list", "load", "run", "delete"], "default": "list"},
                "name": {"type": "string"},
                "steps": {"type": "array", "items": {"type": "object"}},
                "params": {"type": "object"},
                "description": {"type": "string"},
                "fallback_to_jev": {"type": "boolean", "default": True},
                "target": {"type": "object"},
            },
        },
    },
    {
        "name": "mission_control_status",
        "description": "Return live Mission Control SSE subscriber count, sketch revision, checkpoints, playbooks, heatmap density, and escalation state.",
        "inputSchema": {"type": "object", "properties": {}},
    },
    # ------------------------------------------------------------------
    # Dimension-11 v5.0: Rust Native Core, Boids Physics & System-0 Vision
    # ------------------------------------------------------------------
    {
        "name": "native_engine_status",
        "description": "Return Rust native `libpsycursis_core` ABI/load status and optionally run a live Boids + System-0 frame-diff micro-benchmark.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "run_bench": {"type": "boolean", "default": False},
                "cursors": {"type": "integer", "default": 64},
                "frames": {"type": "integer", "default": 40},
            },
        },
    },
    {
        "name": "swarm_physics_plan",
        "description": "Plan collision-free Boids cursor trajectories with Co-Op Shield deflection and lease clamping (Rust-accelerated).",
        "inputSchema": {
            "type": "object",
            "required": ["targets"],
            "properties": {
                "targets": {"type": "array", "items": {"type": "object"}},
                "steps": {"type": "integer", "default": 4},
                "repulsion_radius": {"type": "number", "default": 44.0},
                "step_fraction": {"type": "number", "default": 0.4},
                "apply": {"type": "boolean", "default": False},
                "target": {"type": "object"},
            },
        },
    },
    {
        "name": "vision_diff_hotspots",
        "description": "Detect System-0 RGB motion hotspots between two PNG frames or live CDP screenshots using Rust BFS connected components.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "image_a_path": {"type": "string"},
                "image_b_path": {"type": "string"},
                "image_a_b64": {"type": "string"},
                "image_b_b64": {"type": "string"},
                "cursor_id": {"type": "string"},
                "delay_ms": {"type": "integer", "default": 250},
                "threshold": {"type": "integer", "default": 24},
                "cell_size": {"type": "integer", "default": 16},
            },
        },
    },
    {
        "name": "vision_locate_template",
        "description": "Locate a visual PNG template patch inside a screen PNG or live CDP screenshot (Rust coarse-to-fine SAD) and optionally click its centroid.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "template_path": {"type": "string"},
                "template_b64": {"type": "string"},
                "screen_path": {"type": "string"},
                "screen_b64": {"type": "string"},
                "cursor_id": {"type": "string"},
                "min_score": {"type": "number", "default": 0.75},
                "click": {"type": "boolean", "default": False},
                "target": {"type": "object"},
            },
        },
    },
    # ------------------------------------------------------------------
    # Singularity v6.0 (Beyond Dimension 11): Optical Flow, DAGs,
    # Persistent Swarm Memory & Software RGBA Overlay Compositor
    # ------------------------------------------------------------------
    {
        "name": "vision_predict_intercept",
        "description": "Predict future `(pred_x, pred_y)` intercept point of a moving RGB patch across two PNG frames via Rust optical flow and optionally click ahead of the target.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "image_a_b64": {"type": "string"},
                "image_b_b64": {"type": "string"},
                "image_a_path": {"type": "string"},
                "image_b_path": {"type": "string"},
                "roi": {"type": "object"},
                "search_radius": {"type": "integer", "default": 24},
                "dt_ms": {"type": "number", "default": 100.0},
                "lead_ms": {"type": "number", "default": 100.0},
                "cursor_id": {"type": "string"},
                "click": {"type": "boolean", "default": False},
                "target": {"type": "object"},
            },
        },
    },
    {
        "name": "swarm_plan_dag",
        "description": "Topologically sort a task DAG into parallel waves, execute concurrently across cursors, record SwarmMemory metrics, and auto-sketch the graph to the Cognitive Whiteboard.",
        "inputSchema": {
            "type": "object",
            "required": ["nodes"],
            "properties": {
                "nodes": {"type": "array", "items": {"type": "object"}},
                "title": {"type": "string", "default": "Swarm DAG"},
                "execute": {"type": "boolean", "default": True},
                "sketch": {"type": "boolean", "default": True},
                "target": {"type": "object"},
            },
        },
    },
    {
        "name": "memory_manage",
        "description": "Record, query, list, or clear persistent atomic JSON episodic SwarmMemory entries keyed by (domain, key).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["record", "query", "list", "clear"], "default": "list"},
                "domain": {"type": "string"},
                "key": {"type": "string"},
                "success": {"type": "boolean", "default": True},
                "latency_ms": {"type": "number", "default": 0.0},
                "selector": {"type": "string"},
                "note": {"type": "string"},
            },
        },
    },
    {
        "name": "overlay_render_frame",
        "description": "Composite active swarm cursors + Co-Op Shield into a transparent RGBA PNG frame via the Rust native overlay compositor.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "width": {"type": "integer", "default": 640},
                "height": {"type": "integer", "default": 360},
                "include_png_b64": {"type": "boolean", "default": True},
            },
        },
    },
    {
        "name": "cdp_context_manage",
        "description": "Create, list, bind, or dispose isolated incognito browser contexts (1 persona/cookie jar per cursor).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["create", "list", "bind", "dispose"], "default": "list"},
                "context_id": {"type": "string"},
                "label": {"type": "string"},
                "cursor_id": {"type": "string"},
            },
        },
    },
    {
        "name": "cdp_session_vault",
        "description": "Save, load, list, or delete redacted cookie & storage auth session snapshots in atomic JSON vault.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["save", "load", "list", "delete"], "default": "list"},
                "name": {"type": "string"},
                "cursor_id": {"type": "string"},
                "cookies": {"type": "array"},
                "origins": {"type": "object"},
                "redact": {"type": "boolean", "default": True},
            },
        },
    },
    {
        "name": "cdp_upload_files",
        "description": "Attach one or more local files to a file input element via DOM.setFileInputFiles.",
        "inputSchema": {
            "type": "object",
            "required": ["selector", "files"],
            "properties": {
                "selector": {"type": "string"},
                "files": {"type": "array", "items": {"type": "string"}},
                "cursor_id": {"type": "string"},
            },
        },
    },
    {
        "name": "cdp_wait_download",
        "description": "Configure Chromium downloads and wait until a completed file lands in download_dir.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "download_dir": {"type": "string"},
                "timeout_s": {"type": "number", "default": 10.0},
                "cursor_id": {"type": "string"},
                "before_files": {"type": "array", "items": {"type": "string"}},
            },
        },
    },
    {
        "name": "cdp_network_capture",
        "description": "Start, list, clear, or stop redacted wire-level XHR/fetch/JSON response capture.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["start", "list", "clear", "stop"], "default": "list"},
                "url_pattern": {"type": "string", "default": "*"},
                "include_bodies": {"type": "boolean", "default": True},
                "limit": {"type": "integer", "default": 50},
                "cursor_id": {"type": "string"},
            },
        },
    },
    {
        "name": "cdp_network_mock",
        "description": "Add, list, or clear deterministic URL-pattern HTTP mock responses via CDP Fetch.fulfillRequest.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["add", "list", "clear"], "default": "list"},
                "url_pattern": {"type": "string"},
                "status": {"type": "integer", "default": 200},
                "body": {"type": "string"},
                "json_body": {"type": "object"},
                "headers": {"type": "object"},
                "cursor_id": {"type": "string"},
            },
        },
    },
    {
        "name": "cdp_locate_healed",
        "description": "Resolve, click, or type via 5-anchor self-healing DOM locator (ref, testid, role+name, css_path, rel_bbox).",
        "inputSchema": {
            "type": "object",
            "required": ["anchors"],
            "properties": {
                "anchors": {"type": "object"},
                "action": {"type": "string", "enum": ["locate", "click", "type"], "default": "locate"},
                "text": {"type": "string"},
                "cursor_id": {"type": "string"},
                "elements": {"type": "array"},
                "domain": {"type": "string", "default": "default"},
            },
        },
    },
    {
        "name": "trace_compile_playbook",
        "description": "Auto-compile recorded JSONL trace events into a reusable parameterized playbook with secret redaction.",
        "inputSchema": {
            "type": "object",
            "required": ["name"],
            "properties": {
                "name": {"type": "string"},
                "events": {"type": "array"},
                "parameterize": {"type": "boolean", "default": True},
            },
        },
    },
    {
        "name": "vision_ssim_diff",
        "description": "Compute perceptual 8x8 luminance SSIM, 64-bit dHash Hamming distance, and changed bbox (Rust abi=700).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "image_a_path": {"type": "string"},
                "image_b_path": {"type": "string"},
                "image_a_b64": {"type": "string"},
                "image_b_b64": {"type": "string"},
            },
        },
    },
    {
        "name": "vision_watch",
        "description": "Manage System-0 ROI visual watchers emitting EventBus alerts on thresholded frame deltas.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["start", "poll", "status", "stop"], "default": "status"},
                "watcher_id": {"type": "string"},
                "name": {"type": "string"},
                "cursor_id": {"type": "string"},
                "roi": {"type": "array", "items": {"type": "integer"}},
                "threshold": {"type": "number", "default": 0.08},
                "image_path": {"type": "string"},
                "image_b64": {"type": "string"},
            },
        },
    },
]

_TOOL_SCHEMAS: dict[str, dict[str, Any]] = {
    str(t["name"]): dict(t.get("inputSchema", {})) for t in TOOL_DEFINITIONS
}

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
        "cdp_context_manage",
        "cdp_session_vault",
        "cdp_upload_files",
        "cdp_wait_download",
        "cdp_network_capture",
        "cdp_network_mock",
        "cdp_locate_healed",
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
        "trace_compile_playbook",
        "vision_ssim_diff",
    }
)

TOOL_PROFILES: dict[str, frozenset[str] | None] = {
    "core": _CORE_TOOLS,
    "browser": _BROWSER_TOOLS,
    "qa": _QA_TOOLS,
    "full": None,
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

_RESOURCE_DEFINITIONS: list[dict[str, str]] = [
    {"uri": "psycursis://status", "name": "Pool Status", "mimeType": "application/json"},
    {"uri": "psycursis://capabilities", "name": "Host Capabilities", "mimeType": "application/json"},
    {"uri": "psycursis://tuning", "name": "Swarm Tuning", "mimeType": "application/json"},
    {"uri": "psycursis://trace/latest", "name": "Latest Swarm Trace", "mimeType": "application/json"},
    {"uri": "psycursis://blackboard", "name": "Swarm Blackboard", "mimeType": "application/json"},
    {"uri": "psycursis://reflexes", "name": "Compiled Reflexes", "mimeType": "application/json"},
    {"uri": "psycursis://mesh", "name": "Distributed Fleet Mesh", "mimeType": "application/json"},
    {"uri": "psycursis://sketch", "name": "AI Cognitive Whiteboard", "mimeType": "application/json"},
    {"uri": "psycursis://playbooks", "name": "Persistent Swarm Playbooks", "mimeType": "application/json"},
    {"uri": "psycursis://heatmap", "name": "Cursor Friction Heatmap", "mimeType": "application/json"},
    {"uri": "psycursis://native", "name": "Rust Native Core Status", "mimeType": "application/json"},
    {"uri": "psycursis://memory", "name": "Persistent Swarm Memory", "mimeType": "application/json"},
    {"uri": "psycursis://dag", "name": "Latest Swarm DAG Execution", "mimeType": "application/json"},
    {"uri": "psycursis://watchers", "name": "System-0 Visual Watchers", "mimeType": "application/json"},
]


def _type_matches(value: Any, expected: str) -> bool:
    if expected == "string":
        return isinstance(value, str)
    if expected == "boolean":
        return isinstance(value, bool)
    if expected == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if expected == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if expected == "array":
        return isinstance(value, list)
    if expected == "object":
        return isinstance(value, dict)
    return True


def validate_tool_arguments(tool_name: str, args: dict[str, Any]) -> str | None:
    """Validate incoming tool arguments against TOOL_DEFINITIONS schema; return error or None."""
    schema = _TOOL_SCHEMAS.get(tool_name)
    if schema is None:
        return None
    if not isinstance(args, dict):
        return "arguments must be an object"
    for req in schema.get("required", []):
        if req not in args or args[req] is None:
            return f"missing required argument {req!r}"
    props = schema.get("properties", {})
    for key, val in args.items():
        if key not in props or val is None:
            continue
        spec = props[key]
        expected_type = spec.get("type")
        if isinstance(expected_type, str) and not _type_matches(val, expected_type):
            return f"argument {key!r} must be of type {expected_type}"
        enum_vals = spec.get("enum")
        if enum_vals is not None and val not in enum_vals:
            return f"argument {key!r} must be one of {enum_vals}"
    return None


class MultiCursorMcpServer:
    """MCP server exposing the MultiCursorCoordinator over JSON-RPC 2.0."""

    def __init__(
        self,
        coordinator: MultiCursorCoordinator,
        *,
        tool_profile: str = "full",
    ) -> None:
        self.coordinator = coordinator
        self.tool_profile = tool_profile
        self._tools = filter_tools(TOOL_DEFINITIONS, tool_profile)

    def _ok(self, req_id: Any, result: dict[str, Any]) -> dict[str, Any]:
        return {"jsonrpc": "2.0", "id": req_id, "result": result}

    def _err(self, req_id: Any, code: int, message: str) -> dict[str, Any]:
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "error": {"code": code, "message": message},
        }

    async def _call_tool(self, name: str, args: dict[str, Any]) -> dict[str, Any]:
        target = TargetWindow.from_dict(args.get("target"))
        if name == "pool_init":
            return await self.coordinator.init_pool(
                count=int(args.get("count", 5)),
                target=target,
                conflict_policy=str(args.get("conflict_policy", "switched")),
                cdp_url=args.get("cdp_url"),
                cdp_mode=str(args.get("cdp_mode", "pointer")),
                enable_multitouch=bool(args.get("enable_multitouch", False)),
                label_prefix=str(args.get("label_prefix", "AI-")),
                panes=args.get("panes"),
                enforce_leases=bool(args.get("enforce_leases", False)),
                allowed_hosts=args.get("allowed_hosts"),
            )
        if name == "pool_status":
            return self.coordinator.status()
        if name == "pool_capabilities":
            return self.coordinator.capabilities(target=target).to_dict()
        if name == "pool_close":
            return await self.coordinator.close_pool()
        if name == "cursor_move":
            return await self.coordinator.move(
                cursor_id=str(args["cursor_id"]),
                x=float(args["x"]),
                y=float(args["y"]),
                steps=int(args.get("steps", 1)),
                duration_ms=int(args.get("duration_ms", 0)),
                target=target,
                owner=args.get("owner"),
            )
        if name == "cursor_click":
            return await self.coordinator.click(
                cursor_id=str(args["cursor_id"]),
                x=float(args["x"]) if args.get("x") is not None else None,
                y=float(args["y"]) if args.get("y") is not None else None,
                element_token=args.get("element_token"),
                ref=args.get("ref"),
                button=str(args.get("button", "left")),
                clicks=int(args.get("clicks", 1)),
                target=target,
                owner=args.get("owner"),
            )
        if name == "cursor_drag":
            return await self.coordinator.drag(
                cursor_id=str(args["cursor_id"]),
                from_x=float(args["from_x"]),
                from_y=float(args["from_y"]),
                to_x=float(args["to_x"]),
                to_y=float(args["to_y"]),
                steps=int(args.get("steps", 12)),
                duration_ms=int(args.get("duration_ms", 250)),
                button=str(args.get("button", "left")),
                target=target,
                owner=args.get("owner"),
            )
        if name == "cursor_scroll":
            return await self.coordinator.scroll(
                cursor_id=str(args["cursor_id"]),
                x=float(args["x"]),
                y=float(args["y"]),
                dx=float(args.get("dx", 0.0)),
                dy=float(args.get("dy", 0.0)),
                target=target,
                owner=args.get("owner"),
            )
        if name == "cursor_type":
            return await self.coordinator.type_text(
                cursor_id=str(args["cursor_id"]),
                text=str(args["text"]),
                element_token=args.get("element_token"),
                ref=args.get("ref"),
                x=float(args["x"]) if args.get("x") is not None else None,
                y=float(args["y"]) if args.get("y") is not None else None,
                target=target,
                owner=args.get("owner"),
            )
        if name == "cursor_batch":
            return await self.coordinator.batch(
                actions=list(args.get("actions", [])),
                target=target,
                observe=bool(args.get("observe", False)),
            )
        if name == "cursor_parallel_drag":
            specs = [DragSpec.from_dict(item) for item in args.get("drags", [])]
            return await self.coordinator.parallel_drag(
                drags=specs,
                target=target,
                preferred_tier=str(args.get("preferred_tier", "auto")),
                observe=bool(args.get("observe", False)),
            )
        if name == "window_state":
            return await self.coordinator.window_state(
                cursor_id=args.get("cursor_id"),
                target=target,
                include_screenshot=bool(args.get("include_screenshot", False)),
                tree_format=str(args.get("tree_format", "elements")),
                since=args.get("since"),
            )
        if name == "cdp_snapshot":
            return await self.coordinator.cdp_snapshot(
                cursor_id=args.get("cursor_id"),
                max_elements=int(args.get("max_elements", 120)),
            )
        if name == "cdp_list_tabs":
            return await self.coordinator.cdp_list_tabs(cdp_url=args.get("cdp_url"))
        if name == "cdp_attach_tabs":
            return await self.coordinator.cdp_attach_tabs(
                cdp_url=args.get("cdp_url"),
                mapping=args.get("mapping"),
                mode=str(args.get("mode", "pointer")),
            )
        if name == "fill_form_parallel":
            return await self.coordinator.fill_form_parallel(
                fields=list(args.get("fields", [])),
                target=target,
                observe=bool(args.get("observe", False)),
            )
        if name == "cursor_lease":
            return self.coordinator.lease_cursor(
                cursor_id=args.get("cursor_id"),
                owner=str(args["owner"]),
                pane=args.get("pane"),
                bounds=RegionBounds.from_dict(args.get("bounds")),
                target=target,
            )
        if name == "cursor_release":
            return self.coordinator.release_cursor(
                cursor_id=args.get("cursor_id"),
                owner=args.get("owner"),
            )
        if name == "qa_race_test":
            return await self.coordinator.qa_race_test(
                scenario=str(args["scenario"]),
                targets=list(args.get("targets", [])),
                cursor_ids=args.get("cursor_ids"),
                iterations=int(args.get("iterations", 1)),
                target=target,
                observe=bool(args.get("observe", True)),
            )
        if name == "host_bridge_status":
            ports = args.get("probe_ports") or [9222, 9223, 9229]
            return await get_host_bridge_status(probe_ports=[int(p) for p in ports])
        if name == "swarm_step":
            return await self.coordinator.swarm_step(
                goals=list(args.get("goals", [])),
                confidence_threshold=float(args.get("confidence_threshold", 0.65)),
                allow_destructive=bool(args.get("allow_destructive", False)),
                allowed_hosts=args.get("allowed_hosts"),
                target=target,
                step_index=int(args.get("step_index", 0)),
            )
        if name == "swarm_run":
            return await self.coordinator.swarm_run(
                goals=list(args.get("goals", [])),
                max_steps=int(args.get("max_steps", 6)),
                confidence_threshold=float(args.get("confidence_threshold", 0.65)),
                allow_destructive=bool(args.get("allow_destructive", False)),
                allowed_hosts=args.get("allowed_hosts"),
                target=target,
            )
        if name == "cdp_navigate":
            return await self.coordinator.cdp_navigate(
                url=str(args["url"]),
                cursor_id=args.get("cursor_id"),
                wait_ms=int(args.get("wait_ms", 8000)),
            )
        if name == "cdp_new_tab":
            return await self.coordinator.cdp_new_tab(
                url=str(args.get("url", "about:blank")),
                cdp_url=args.get("cdp_url"),
                cursor_id=args.get("cursor_id"),
                mode=str(args.get("mode", "hybrid")),
            )
        if name == "cdp_close_tab":
            return await self.coordinator.cdp_close_tab(
                target_id=str(args["target_id"]),
                cdp_url=args.get("cdp_url"),
            )
        if name == "cdp_press_key":
            return await self.coordinator.cdp_press_key(
                cursor_id=str(args["cursor_id"]),
                key=str(args["key"]),
                modifiers=args.get("modifiers"),
            )
        if name == "cdp_select_option":
            return await self.coordinator.cdp_select_option(
                cursor_id=str(args["cursor_id"]),
                ref=str(args["ref"]),
                value=str(args["value"]),
            )
        if name == "cdp_wait_for":
            return await self.coordinator.cdp_wait_for(
                cursor_id=args.get("cursor_id"),
                selector=args.get("selector"),
                text=args.get("text"),
                timeout_ms=int(args.get("timeout_ms", 5000)),
                poll_ms=int(args.get("poll_ms", 120)),
            )
        if name == "cdp_extract":
            return await self.coordinator.cdp_extract(
                cursor_id=args.get("cursor_id"),
                mode=str(args.get("mode", "text")),
                max_chars=int(args.get("max_chars", 4000)),
            )
        if name == "cdp_screenshot":
            return await self.coordinator.cdp_screenshot(
                cursor_id=args.get("cursor_id"),
                fmt=str(args.get("format", "png")),
                quality=int(args.get("quality", 80)),
                full_page=bool(args.get("full_page", False)),
                out_path=args.get("out_path"),
            )
        if name == "tuning_set":
            return self.coordinator.set_tuning(
                preset=args.get("preset"),
                overrides=args.get("overrides"),
            )
        if name == "course_benchmark":
            return await self.coordinator.course_benchmark(
                cdp_url=args.get("cdp_url"),
                preset=args.get("preset"),
                target=target,
            )
        if name == "policy_set":
            return self.coordinator.set_policy(
                allowed_hosts=args.get("allowed_hosts"),
                block_destructive=args.get("block_destructive"),
                redact_secrets=args.get("redact_secrets"),
                default_lease_ttl_s=args.get("default_lease_ttl_s"),
            )
        if name == "swarm_resume":
            return await self.coordinator.swarm_resume(
                cursor_id=str(args["cursor_id"]),
                decision=str(args["decision"]),
                override_action=args.get("override_action"),
                reason=args.get("reason"),
                target=target,
            )
        if name == "trace_control":
            action = str(args["action"])
            if action == "start":
                return self.coordinator.tracer.start(path=args.get("path"))
            if action == "stop":
                return self.coordinator.tracer.stop()
            if action == "export":
                return self.coordinator.tracer.export_events(limit=int(args.get("limit", 200)))
            return self.coordinator.tracer.status()
        if name == "swarm_fork":
            return await self.coordinator.swarm_fork(
                branches=list(args.get("branches", [])),
                collapse_on_win=bool(args.get("collapse_on_win", True)),
                confidence_threshold=float(args.get("confidence_threshold", 0.65)),
                target=target,
            )
        if name == "swarm_relay":
            return await self.coordinator.swarm_relay(
                stages=list(args.get("stages", [])),
                target=target,
            )
        if name == "qa_chaos_swarm":
            return await self.coordinator.qa_chaos_swarm(
                url=args.get("url"),
                targets=args.get("targets"),
                cursor_count=int(args.get("cursor_count", 6)),
                duration_ms=int(args.get("duration_ms", 800)),
                network_chaos=bool(args.get("network_chaos", False)),
                layout_audit=bool(args.get("layout_audit", True)),
                target=target,
            )
        if name == "cdp_layout_audit":
            return await self.coordinator.cdp_layout_audit(
                cursor_id=args.get("cursor_id"),
                highlight=bool(args.get("highlight", True)),
            )
        if name == "coop_set_human_bubble":
            return await self.coordinator.coop_set_human_bubble(
                x=float(args["x"]),
                y=float(args["y"]),
                radius=float(args.get("radius", 110.0)),
                active=bool(args.get("active", True)),
                target=target,
            )
        if name == "reflex_manage":
            return await self.coordinator.reflex_manage(
                action=str(args["action"]),
                name=args.get("name"),
                steps=args.get("steps"),
                fallback_to_jev=bool(args.get("fallback_to_jev", True)),
                target=target,
            )
        if name == "swarm_command":
            return await self.coordinator.swarm_command(
                utterance=str(args["utterance"]),
                x=float(args["x"]) if args.get("x") is not None else None,
                y=float(args["y"]) if args.get("y") is not None else None,
                target=target,
            )
        if name == "portal_teleport":
            return await self.coordinator.portal_teleport(
                source_cursor_id=str(args["source_cursor_id"]),
                dest_cursor_id=str(args["dest_cursor_id"]),
                key=str(args["key"]),
                value=args.get("value"),
                extract_mode=args.get("extract_mode"),
                paste_dest=bool(args.get("paste_dest", False)),
                dest_ref=args.get("dest_ref"),
                target=target,
            )
        if name == "ghost_compare":
            return self.coordinator.ghost_compare(
                baseline_name=str(args["baseline_name"]),
                current_events=args.get("current_events"),
                tolerance_px=float(args.get("tolerance_px", 24.0)),
                tolerance_ms=float(args.get("tolerance_ms", 50.0)),
            )
        if name == "mesh_dispatch":
            return await self.coordinator.mesh_dispatch(
                action=str(args["action"]),
                name=args.get("name"),
                url=args.get("url"),
                tool_name=args.get("tool_name"),
                calls=args.get("calls"),
            )
        if name == "blackboard_sketch":
            return self.coordinator.blackboard_sketch(
                action=str(args.get("action", "draw")),
                title=args.get("title"),
                nodes=args.get("nodes"),
                edges=args.get("edges"),
                callouts=args.get("callouts"),
            )
        if name == "cdp_network_fault":
            return await self.coordinator.cdp_network_fault(
                action=str(args.get("action", "list")),
                cursor_id=args.get("cursor_id"),
                rules=args.get("rules"),
                target=target,
            )
        if name == "cdp_state_checkpoint":
            return await self.coordinator.cdp_state_checkpoint(
                action=str(args.get("action", "list")),
                name=args.get("name"),
                cursor_id=args.get("cursor_id"),
                dest_cursor_ids=args.get("dest_cursor_ids"),
                target=target,
            )
        if name == "swarm_matrix":
            return await self.coordinator.swarm_matrix(
                realities=list(args.get("realities", [])),
                actions=args.get("actions"),
                target=target,
            )
        if name == "cdp_hotfix_preview":
            return await self.coordinator.cdp_hotfix_preview(
                hotfix_id=str(args["hotfix_id"]),
                css=str(args.get("css", "")),
                revert=bool(args.get("revert", False)),
                cursor_id=args.get("cursor_id"),
                verify_audit=bool(args.get("verify_audit", True)),
                target=target,
            )
        if name == "cdp_a11y_audit":
            return await self.coordinator.cdp_a11y_audit(
                cursor_id=args.get("cursor_id"),
                highlight=bool(args.get("highlight", True)),
                include_heatmap=bool(args.get("include_heatmap", True)),
                target=target,
            )
        if name == "playbook_manage":
            return await self.coordinator.playbook_manage(
                action=str(args.get("action", "list")),
                name=args.get("name"),
                steps=args.get("steps"),
                params=args.get("params"),
                description=str(args.get("description", "")),
                fallback_to_jev=bool(args.get("fallback_to_jev", True)),
                target=target,
            )
        if name == "mission_control_status":
            return self.coordinator.mission_control_status()
        if name == "native_engine_status":
            return self.coordinator.native_engine_status(
                run_bench=bool(args.get("run_bench", False)),
                cursors=int(args.get("cursors", 64)),
                frames=int(args.get("frames", 40)),
            )
        if name == "swarm_physics_plan":
            return await self.coordinator.swarm_physics_plan(
                targets=list(args.get("targets", [])),
                steps=int(args.get("steps", 4)),
                repulsion_radius=float(args.get("repulsion_radius", 44.0)),
                step_fraction=float(args.get("step_fraction", 0.4)),
                apply=bool(args.get("apply", False)),
                target=target,
            )
        if name == "vision_diff_hotspots":
            return await self.coordinator.vision_diff_hotspots(
                image_a_path=args.get("image_a_path"),
                image_b_path=args.get("image_b_path"),
                image_a_b64=args.get("image_a_b64"),
                image_b_b64=args.get("image_b_b64"),
                cursor_id=args.get("cursor_id"),
                delay_ms=int(args.get("delay_ms", 250)),
                threshold=int(args.get("threshold", 24)),
                cell_size=int(args.get("cell_size", 16)),
            )
        if name == "vision_locate_template":
            return await self.coordinator.vision_locate_template(
                template_path=args.get("template_path"),
                template_b64=args.get("template_b64"),
                screen_path=args.get("screen_path"),
                screen_b64=args.get("screen_b64"),
                cursor_id=args.get("cursor_id"),
                min_score=float(args.get("min_score", 0.75)),
                click=bool(args.get("click", False)),
                target=target,
            )
        if name == "vision_predict_intercept":
            return await self.coordinator.vision_predict_intercept(
                image_a_b64=args.get("image_a_b64"),
                image_b_b64=args.get("image_b_b64"),
                image_a_path=args.get("image_a_path"),
                image_b_path=args.get("image_b_path"),
                roi=args.get("roi"),
                search_radius=int(args.get("search_radius", 24)),
                dt_ms=float(args.get("dt_ms", 100.0)),
                lead_ms=float(args.get("lead_ms", 100.0)),
                cursor_id=args.get("cursor_id"),
                click=bool(args.get("click", False)),
                target=target,
            )
        if name == "swarm_plan_dag":
            return await self.coordinator.swarm_plan_dag(
                nodes=list(args.get("nodes", [])),
                title=str(args.get("title", "Swarm DAG")),
                execute=bool(args.get("execute", True)),
                sketch=bool(args.get("sketch", True)),
                target=target,
            )
        if name == "memory_manage":
            return self.coordinator.memory_manage(
                action=str(args.get("action", "list")),
                domain=args.get("domain"),
                key=args.get("key"),
                success=bool(args.get("success", True)),
                latency_ms=float(args.get("latency_ms", 0.0)),
                selector=args.get("selector"),
                note=str(args.get("note", "")),
            )
        if name == "overlay_render_frame":
            return self.coordinator.overlay_render_frame(
                width=int(args.get("width", 640)),
                height=int(args.get("height", 360)),
                include_png_b64=bool(args.get("include_png_b64", True)),
            )
        if name == "cdp_context_manage":
            return await self.coordinator.cdp_context_manage(
                action=str(args.get("action", "list")),
                context_id=args.get("context_id"),
                label=args.get("label"),
                cursor_id=args.get("cursor_id"),
            )
        if name == "cdp_session_vault":
            return await self.coordinator.cdp_session_vault(
                action=str(args.get("action", "list")),
                name=args.get("name"),
                cursor_id=args.get("cursor_id"),
                cookies=args.get("cookies"),
                origins=args.get("origins"),
                redact=bool(args.get("redact", True)),
            )
        if name == "cdp_upload_files":
            return await self.coordinator.cdp_upload_files(
                selector=str(args["selector"]),
                files=list(args["files"]),
                cursor_id=args.get("cursor_id"),
            )
        if name == "cdp_wait_download":
            return await self.coordinator.cdp_wait_download(
                download_dir=args.get("download_dir"),
                timeout_s=float(args.get("timeout_s", 10.0)),
                cursor_id=args.get("cursor_id"),
                before_files=args.get("before_files"),
            )
        if name == "cdp_network_capture":
            return await self.coordinator.cdp_network_capture(
                action=str(args.get("action", "list")),
                url_pattern=str(args.get("url_pattern", "*")),
                include_bodies=bool(args.get("include_bodies", True)),
                limit=int(args.get("limit", 50)),
                cursor_id=args.get("cursor_id"),
            )
        if name == "cdp_network_mock":
            return await self.coordinator.cdp_network_mock(
                action=str(args.get("action", "list")),
                url_pattern=args.get("url_pattern"),
                status=int(args.get("status", 200)),
                body=args.get("body"),
                json_body=args.get("json_body"),
                headers=args.get("headers"),
                cursor_id=args.get("cursor_id"),
            )
        if name == "cdp_locate_healed":
            return await self.coordinator.cdp_locate_healed(
                anchors=dict(args["anchors"]),
                action=str(args.get("action", "locate")),
                text=args.get("text"),
                cursor_id=args.get("cursor_id"),
                elements=args.get("elements"),
                domain=str(args.get("domain", "default")),
            )
        if name == "trace_compile_playbook":
            return await self.coordinator.trace_compile_playbook(
                name=str(args["name"]),
                events=args.get("events"),
                parameterize=bool(args.get("parameterize", True)),
            )
        if name == "vision_ssim_diff":
            return await self.coordinator.vision_ssim_diff(
                image_a_path=args.get("image_a_path"),
                image_b_path=args.get("image_b_path"),
                image_a_b64=args.get("image_a_b64"),
                image_b_b64=args.get("image_b_b64"),
            )
        if name == "vision_watch":
            return await self.coordinator.vision_watch(
                action=str(args.get("action", "status")),
                watcher_id=args.get("watcher_id"),
                name=args.get("name"),
                cursor_id=args.get("cursor_id"),
                roi=args.get("roi"),
                threshold=float(args.get("threshold", 0.08)),
                image_path=args.get("image_path"),
                image_b64=args.get("image_b64"),
            )
        raise KeyError(f"Unknown tool: {name!r}")

    def _read_resource(self, uri: str) -> dict[str, Any]:
        if uri == "psycursis://status":
            return self.coordinator.status()
        if uri == "psycursis://capabilities":
            return self.coordinator.capabilities().to_dict()
        if uri == "psycursis://tuning":
            return self.coordinator.get_tuning()
        if uri == "psycursis://trace/latest":
            return self.coordinator.tracer.export_events(limit=200)
        if uri == "psycursis://blackboard":
            return self.coordinator.blackboard.snapshot()
        if uri == "psycursis://reflexes":
            return {"reflexes": self.coordinator.reflexes.list_reflexes()}
        if uri == "psycursis://mesh":
            return {"nodes": self.coordinator.mesh.list_nodes()}
        if uri == "psycursis://sketch":
            return self.coordinator.sketch_board.snapshot()
        if uri == "psycursis://playbooks":
            return {"playbooks": self.coordinator.playbooks.list_playbooks()}
        if uri == "psycursis://heatmap":
            return self.coordinator.heatmap.snapshot()
        if uri == "psycursis://native":
            return self.coordinator.native_engine_status(run_bench=False)
        if uri == "psycursis://memory":
            return self.coordinator.memory.snapshot()
        if uri == "psycursis://dag":
            return dict(self.coordinator._last_dag)
        if uri == "psycursis://watchers":
            return self.coordinator.watchers.snapshot()
        raise KeyError(f"Unknown resource URI: {uri!r}")

    def notify_progress(
        self, token: str | int, progress: float, total: float | None = None, message: str | None = None
    ) -> dict[str, Any]:
        """Build an MCP notifications/progress payload."""
        params: dict[str, Any] = {"progressToken": token, "progress": progress}
        if total is not None:
            params["total"] = total
        if message is not None:
            params["message"] = message
        return {"jsonrpc": "2.0", "method": "notifications/progress", "params": params}

    async def handle_message(self, msg: dict[str, Any]) -> dict[str, Any] | None:
        """Process one decoded JSON-RPC 2.0 request or notification."""
        method = msg.get("method")
        req_id = msg.get("id")
        params = msg.get("params") or {}

        # Notifications have no id and produce no response.
        if (isinstance(method, str) and method.startswith("notifications/")) or req_id is None:
            return None

        if method == "initialize":
            requested = str(params.get("protocolVersion", _SUPPORTED_PROTOCOLS[-1]))
            protocol = requested if requested in _SUPPORTED_PROTOCOLS else _SUPPORTED_PROTOCOLS[-1]
            return self._ok(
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
            return self._ok(req_id, {})

        if method == "tools/list":
            return self._ok(req_id, {"tools": self._tools})

        if method == "prompts/list":
            return self._ok(req_id, {"prompts": _PROMPT_DEFINITIONS})

        if method == "prompts/get":
            prompt_name = params.get("name")
            if not isinstance(prompt_name, str):
                return self._err(req_id, -32602, "prompts/get requires string 'name'")
            prompt_args = params.get("arguments") or {}
            if not isinstance(prompt_args, dict):
                return self._err(req_id, -32602, "prompts/get 'arguments' must be an object")
            try:
                return self._ok(req_id, _render_prompt(prompt_name, prompt_args))
            except KeyError as exc:
                return self._err(req_id, -32602, str(exc))

        if method == "resources/list":
            return self._ok(req_id, {"resources": _RESOURCE_DEFINITIONS})

        if method == "resources/read":
            uri = params.get("uri")
            if not isinstance(uri, str):
                return self._err(req_id, -32602, "resources/read requires string 'uri'")
            try:
                data = self._read_resource(uri)
                return self._ok(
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
                return self._err(req_id, -32602, str(exc))

        if method == "tools/call":
            tool_name = params.get("name")
            tool_args = params.get("arguments") or {}
            if not isinstance(tool_name, str):
                return self._err(req_id, -32602, "tools/call requires string 'name'")
            validation_error = validate_tool_arguments(tool_name, tool_args)
            if validation_error is not None:
                return self._ok(
                    req_id,
                    {
                        "content": [
                            {
                                "type": "text",
                                "text": json.dumps(
                                    {
                                        "error": validation_error,
                                        "code": "invalid_arguments",
                                        "tool": tool_name,
                                    },
                                    indent=2,
                                ),
                            }
                        ],
                        "isError": True,
                    },
                )
            try:
                result = await self._call_tool(tool_name, tool_args)
                return self._ok(
                    req_id,
                    {
                        "content": [
                            {"type": "text", "text": json.dumps(result, indent=2)}
                        ],
                        "isError": False,
                    },
                )
            except Exception as exc:
                return self._ok(
                    req_id,
                    {
                        "content": [
                            {
                                "type": "text",
                                "text": json.dumps({"error": str(exc)}, indent=2),
                            }
                        ],
                        "isError": True,
                    },
                )

        return self._err(req_id, -32601, f"Method not found: {method!r}")

    async def run_stdio(self) -> None:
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
                resp = self._err(None, -32700, f"Parse error: {exc}")
                sys.stdout.write(json.dumps(resp) + "\n")
                sys.stdout.flush()
                continue
            resp = await self.handle_message(msg)
            if resp is not None:
                sys.stdout.write(json.dumps(resp) + "\n")
                sys.stdout.flush()
