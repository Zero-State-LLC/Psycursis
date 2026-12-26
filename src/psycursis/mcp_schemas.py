"""MCP tool, resource, prompt schemas, profiles, and argument validation."""

from __future__ import annotations

from .mcp_catalog import (
    _PROMPT_DEFINITIONS,
    _RESOURCE_DEFINITIONS,
    _SUPPORTED_PROTOCOLS,
    _render_prompt,
    _type_matches,
)

__all__ = [
    "CHECKED_TOOLS",
    "CUA_PROFILE_TOOLS",
    "REFLEX_PROFILE_TOOLS",
    "TOOL_DEFINITIONS",
    "TOOL_PROFILES",
    "_PROMPT_DEFINITIONS",
    "_RESOURCE_DEFINITIONS",
    "_SUPPORTED_PROTOCOLS",
    "_render_prompt",
    "_type_matches",
    "filter_tools",
    "validate_tool_arguments",
]

_TARGET_SCHEMA: dict[str, object] = {
    "type": "object",
    "description": "Optional override for the target window.",
    "properties": {
        "pid": {"type": "integer"},
        "window_id": {"type": "integer"},
        "app": {"type": "string"},
        "cdp_url": {"type": "string"},
    },
}

_EXPECT_SCHEMA: dict[str, object] = {
    "type": "object",
    "description": (
        "Wait until the page visibly shows all of this, then add `check`: ok, missing, changes. "
        "value: what the field holds. change: any visible text, address or field state."
    ),
    "properties": {
        **{k: {"type": "string"} for k in ("text", "no_text", "selector", "no_selector", "url", "value")},
        "change": {"type": "boolean"},
        "timeout_ms": {"type": "integer"},
    },
}

# Tools that accept `expect`. cursor_batch accepts it on each of its actions.
CHECKED_TOOLS = frozenset(
    {"cursor_click", "cursor_type", "cdp_navigate", "cdp_press_key", "cdp_select_option"}
)

_BOUNDS_SCHEMA: dict[str, object] = {
    "type": "object",
    "required": ["x", "y", "width", "height"],
    "properties": {
        "x": {"type": "number"},
        "y": {"type": "number"},
        "width": {"type": "number"},
        "height": {"type": "number"},
    },
}

_GOAL_ITEM_SCHEMA: dict[str, object] = {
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

TOOL_DEFINITIONS: list[dict[str, object]] = [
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
                "clicks": {"type": "integer", "minimum": 1, "maximum": 10, "default": 1},
                "intent": {"type": "string", "description": "Natural-language target resolved via ActionCache/AX/DOM/WebMCP."},
                "verify_visual": {"type": "boolean", "default": False, "description": "Run Rust SSIM visual critic before/after."},
                "owner": {"type": "string"},
                "expect": _EXPECT_SCHEMA,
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
                "intent": {"type": "string", "description": "Natural-language target resolved via ActionCache/AX/DOM/WebMCP."},
                "verify_visual": {"type": "boolean", "default": False, "description": "Run Rust SSIM visual critic before/after."},
                "owner": {"type": "string"},
                "expect": _EXPECT_SCHEMA,
                "target": _TARGET_SCHEMA,
            },
        },
    },
    {
        "name": "cursor_batch",
        "description": (
            "Dispatch heterogeneous actions (move, click, drag, scroll, type_text) across "
            "multiple cursors concurrently. Set observe=true to return DOM/AX delta changes. "
            "Action desktop_sort tidies a screen of icons into folders: arguments {mode: 'plan', "
            "assign: {name: folder}, keep: [names]} proposes and moves nothing; show the person the plan, then "
            "{mode: 'apply', plan_id} moves the files and closes the gaps (tidy: false leaves them), and {mode: 'undo'} "
            "puts everything back. "
            "Action desktop_windows works several Windows apps at once: {mode: 'arrange', windows: [ids or titles] or "
            "'all', layout: grid|split_h|split_v|focus_sidebar|cascade}, 'restore', 'wall' (one picture of them all), "
            "'read' (find), 'watch' (find, until: any|all), or {mode: 'run', lanes: [{window, steps: [{press: 'Save'}, "
            "{write: 'text {{total}}', into: 'Field'}, {read: 'Total', as: 'total'}, {wait_for: 'Done'}]}]}: one cursor "
            "per window, in parallel, and a value read in one window can be written in another."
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
                                "enum": [
                                    "move", "click", "drag", "scroll", "type", "type_text", "webmcp_call", "desktop_sort",
                                    "desktop_windows",
                                ],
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
                            "clicks": {"type": "integer", "minimum": 1, "maximum": 10},
                            "element_token": {"type": "string"},
                            "ref": {"type": "string"},
                            "text": {"type": "string"},
                            "intent": {"type": "string"},
                            "verify_visual": {"type": "boolean", "default": False},
                            "tool_name": {"type": "string"},
                            "arguments": {"type": "object"},
                            "owner": {"type": "string"},
                            "expect": {**_EXPECT_SCHEMA, "description": "As in cursor_click."},
                            "target": _TARGET_SCHEMA,
                        },
                    },
                },
                "observe": {"type": "boolean", "default": False},
                "mode": {"type": "string", "enum": ["parallel", "tx"]},
                "on_fail": {"type": "string", "enum": ["rollback", "delta_snap", "abort"]},
                "settle": {"type": "boolean", "default": False},
                "reflex_steps": {"type": "array", "items": {"type": "object"}},
                "guard": {"type": "object"},
                "ignore_rects": {"type": "array", "items": {"type": "object"}},
                "auto_mask_noise": {"type": "boolean"},
                "path_style": {"type": "string", "enum": ["min_jerk", "beltrami", "linear"]},
                "hz_override": {"type": "number"},
                "cartridge": {"type": "string"},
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
        "description": (
            "Snapshot the target window's accessibility tree, optional diff (`since`), and optional screenshot. "
            "On Windows, no target lists the open windows."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "cursor_id": {"type": "string"},
                "target": _TARGET_SCHEMA,
                "include_screenshot": {"type": "boolean", "default": False},
                "tree_format": {
                    "type": "string",
                    "default": "elements",
                    "description": "elements, or icons for every desktop icon with its position (Windows).",
                },
                "since": {"type": "string"},
                "spatial": {"type": "boolean", "default": False},
                "vision": {"type": "string", "enum": ["full", "foveated"]},
                "issue_frame_token": {"type": "boolean"},
                "include_noise_mask": {"type": "boolean"},
                "surface_backend": {"type": "string"},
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
                "all_tabs": {"type": "boolean", "default": False},
                "format": {"type": "string", "enum": ["json", "ax_compact", "webmcp"], "default": "json"},
                "interactive_only": {"type": "boolean", "default": False},
                "compact": {"type": "boolean", "default": False},
                "selector": {"type": "string"},
                "save_baseline": {"type": "string"},
                "diff_baseline": {"type": "string"},
                "include_webmcp": {"type": "boolean", "default": False},
                "spatial": {"type": "boolean", "default": False},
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
                "isolate_contexts": {"type": "boolean", "default": False},
                "url": {"type": "string", "default": "about:blank"},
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
                "coherence_dispersion": {"type": "boolean", "default": False},
                "cascade_mode": {"type": "boolean", "default": False},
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
                "expect": _EXPECT_SCHEMA,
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
                "isolated": {"type": "boolean", "default": False},
                "context_id": {"type": "string"},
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
                "expect": _EXPECT_SCHEMA,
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
                "expect": _EXPECT_SCHEMA,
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
                "schema": {"type": "object"},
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
                "annotate": {"type": "boolean", "default": False},
                "goal": {"type": "string"},
                "annotations": {"type": "array", "items": {"type": "object"}},
                "annotate_strategy": {"type": "string", "enum": ["auto", "direct", "jev", "llm", "heuristic"], "default": "auto"},
                "max_annotations": {"type": "integer", "minimum": 1, "maximum": 32, "default": 12},
                "show_live_annotations": {"type": "boolean", "default": False},
                "save_baseline": {"type": "string"},
                "diff_baseline": {"type": "string"},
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
                "capability_manifest": {"type": "object"},
                "taint_enforcement": {"type": "boolean"},
                "actor_id": {"type": "string"},
                "execution_mode": {"type": "string", "enum": ["fast", "governed"]},
                "conformal_alpha": {"type": "number"},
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
                "action": {
                    "type": "string",
                    "enum": [
                        "start", "stop", "status", "export",
                        "receipts", "verify_receipts", "export_proof",
                        "shadow_start", "shadow_event", "shadow_stop", "shadow_distill", "export_dagger",
                    ],
                },
                "path": {"type": "string"},
                "name": {"type": "string"},
                "format": {"type": "string", "enum": ["sft", "dpo"]},
                "app": {"type": "string"},
                "origin": {"type": "string"},
                "action_kind": {"type": "string"},
                "target_fingerprint": {"type": "string"},
                "value": {"type": "string"},
                "expect_hint": {"type": "string"},
                "limit": {"type": "integer", "minimum": 1, "maximum": 500},
                "record_video": {"type": "boolean", "default": False},
                "video_path": {"type": "string"},
                "video_fps": {"type": "number", "minimum": 1, "maximum": 60, "default": 30},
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
                "split_lease": {"type": "boolean", "default": False},
                "mitosis_bounds": {"type": "object"},
                "seat_id": {"type": "string"},
                "fork_seats": {"type": "boolean", "default": False},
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
                "human_id": {"type": "string"},
                "room_id": {"type": "string"},
                "display_name": {"type": "string"},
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
                "action": {
                    "type": "string",
                    "enum": [
                        "compile", "list", "run", "delete",
                        "cartridge_register", "cartridge_list", "cartridge_stats", "conformance_run",
                    ],
                },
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
                "cascade_mode": {"type": "boolean", "default": False},
                "grounder": {"type": "string", "enum": ["auto", "llamacpp", "onnx_gui_actor", "jev"]},
                "execution_mode": {"type": "string", "enum": ["fast", "governed"]},
                "distill_reflex": {"type": "boolean"},
                "target": _TARGET_SCHEMA,
            },
        },
    },
    {
        "name": "portal_teleport",
        "description": "Open a gravitational wormhole between cursors, OS windows, or remote fleet nodes to teleport text, JSON, session cookies/storage, form maps, or queued tasks.",
        "inputSchema": {
            "type": "object",
            "required": ["source_cursor_id", "dest_cursor_id", "key"],
            "properties": {
                "source_cursor_id": {"type": "string"},
                "dest_cursor_id": {"type": "string"},
                "key": {"type": "string"},
                "value": {},
                "payload_type": {
                    "type": "string",
                    "enum": ["auto", "text", "json", "session", "form_map", "task", "file"],
                    "default": "auto",
                },
                "channel": {"type": "string"},
                "dest_node": {"type": "string"},
                "pull_channel": {"type": "boolean", "default": False},
                "extract_mode": {"type": "string", "enum": ["text", "links", "tables"]},
                "paste_dest": {"type": "boolean"},
                "dest_ref": {"type": "string"},
                "source_path": {"type": "string"},
                "dest_filename": {"type": "string"},
                "dest_dir": {"type": "string"},
                "max_file_bytes": {"type": "integer", "default": 10485760},
                "upload_dest_ref": {"type": "string"},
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
        "description": "Register, health-check, or fan out authenticated capacity-weighted MCP calls across a distributed FleetMesh.",
        "inputSchema": {
            "type": "object",
            "required": ["action"],
            "properties": {
                "action": {"type": "string", "enum": ["register", "remove", "list", "health", "dispatch"]},
                "name": {"type": "string"},
                "url": {"type": "string"},
                "auth_token": {"type": "string"},
                "weight": {"type": "integer", "default": 1},
                "max_browsers": {"type": "integer", "default": 10},
                "tags": {"type": "array", "items": {"type": "string"}},
                "strategy": {"type": "string", "enum": ["capacity", "round_robin", "broadcast"], "default": "capacity"},
                "retry_failover": {"type": "boolean", "default": True},
                "required_tag": {"type": "string"},
                "tool_name": {"type": "string"},
                "calls": {"type": "array", "items": {"type": "object"}},
            },
        },
    },
    {
        "name": "cdp_windows",
        "description": "List, spawn, tile-arrange, attach across multiple CDP ports, focus, resize, or close real separate Chromium OS windows.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": ["list", "spawn", "arrange", "attach", "bounds", "focus", "close"],
                    "default": "list",
                },
                "cdp_url": {"type": "string"},
                "cdp_urls": {"type": "array", "items": {"type": "string"}},
                "count": {"type": "integer", "default": 2},
                "urls": {"type": "array", "items": {"type": "string"}},
                "layout": {
                    "type": "string",
                    "enum": ["grid", "split_h", "split_v", "focus_sidebar", "cascade"],
                    "default": "grid",
                },
                "screen_width": {"type": "integer", "default": 1920},
                "screen_height": {"type": "integer", "default": 1080},
                "isolated": {"type": "boolean", "default": True},
                "bind_cursors": {"type": "boolean", "default": True},
                "mode": {"type": "string", "enum": ["hybrid", "pointer", "touch"], "default": "pointer"},
                "window_id": {"type": "integer"},
                "bounds": {"type": "object"},
                "target_id": {"type": "string"},
            },
        },
    },
    {
        "name": "fleet_manage",
        "description": "Provision, scale, health-check, and fan out workloads across 20-30+ isolated browsers spanning local processes and remote worker machines.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": [
                        "status",
                        "spawn_local",
                        "scale_local",
                        "shutdown_local",
                        "heal",
                        "register_node",
                        "remove_node",
                        "health",
                        "provision_fleet",
                        "fanout",
                        "seat_provision",
                        "seat_snapshot",
                        "seat_fork",
                        "seat_collapse",
                        "seat_retire",
                        "seat_list",
                        "colleague_create",
                        "colleague_list",
                        "colleague_assign",
                        "colleague_inbox",
                        "colleague_call",
                    ],
                    "default": "status",
                },
                "seat_id": {"type": "string"},
                "sibling_seat_ids": {"type": "array", "items": {"type": "string"}},
                "role": {"type": "string"},
                "summary": {"type": "string"},
                "call_action": {"type": "string", "enum": ["join", "share", "leave"]},
                "call_id": {"type": "string"},
                "count": {"type": "integer"},
                "isolation": {"type": "string", "enum": ["context", "process"], "default": "context"},
                "contexts_per_browser": {"type": "integer", "default": 5},
                "headless": {"type": "boolean", "default": True},
                "base_url": {"type": "string", "default": "about:blank"},
                "name": {"type": "string"},
                "url": {"type": "string"},
                "auth_token": {"type": "string"},
                "weight": {"type": "integer", "default": 1},
                "max_browsers": {"type": "integer", "default": 10},
                "tags": {"type": "array", "items": {"type": "string"}},
                "tool_name": {"type": "string"},
                "calls": {"type": "array", "items": {"type": "object"}},
                "urls": {"type": "array", "items": {"type": "string"}},
                "strategy": {"type": "string", "enum": ["capacity", "round_robin", "broadcast"], "default": "capacity"},
                "retry_failover": {"type": "boolean", "default": True},
            },
        },
    },
    # ------------------------------------------------------------------
    # Orbital v4.0: Cognitive Whiteboard, Chaos Proxy, Checkpoints,
    # Reality Matrix, Auto-Heal, A11y Radar, Playbooks & Swarmsight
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
                "action": {"type": "string", "enum": ["save", "restore", "clone", "list", "delete", "save_profile", "load_profile", "list_profiles", "delete_profile"], "default": "list"},
                "name": {"type": "string"},
                "cursor_id": {"type": "string"},
                "dest_cursor_ids": {"type": "array", "items": {"type": "string"}},
                "target": {"type": "object"},
            },
        },
    },
    {
        "name": "swarm_matrix",
        "description": "Execute a flow across parallel realities (viewports, mobile/desktop, color schemes, URLs) and diff layout/a11y/error/SSIM divergences.",
        "inputSchema": {
            "type": "object",
            "required": ["realities"],
            "properties": {
                "realities": {"type": "array", "items": {"type": "object"}},
                "actions": {"type": "array", "items": {"type": "object"}},
                "capture_ssim": {"type": "boolean", "default": True},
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
        "description": "Return live Swarmsight SSE subscriber count, sketch revision, checkpoints, playbooks, heatmap density, and escalation state.",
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
                "mode": {"type": "string", "enum": ["boids", "nematic"], "default": "boids"},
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
                "redact": {"type": "boolean", "default": False},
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
                "cache_key": {"type": "string"},
                "use_cache": {"type": "boolean", "default": True},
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
        "description": "Compute perceptual 8x8 luminance SSIM, 64-bit dHash Hamming distance, and changed bbox (Rust abi=800).",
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
                "auto_poll": {"type": "boolean", "default": False},
                "interval_ms": {"type": "integer", "default": 500},
                "image_path": {"type": "string"},
                "image_b64": {"type": "string"},
            },
        },
    },
    {
        "name": "cursor_trajectory_plan",
        "description": "Plan (and optionally execute) a Flash & Hogan 5th-order minimum-jerk curved cursor path with Co-Op Human Bubble deflection (Rust abi=800).",
        "inputSchema": {
            "type": "object",
            "required": ["cursor_id", "x", "y"],
            "properties": {
                "cursor_id": {"type": "string"},
                "x": {"type": "number"},
                "y": {"type": "number"},
                "steps": {"type": "integer", "default": 16},
                "curvature": {"type": "number", "default": 0.14},
                "duration_ms": {"type": "integer", "default": 180},
                "avoid_human_bubble": {"type": "boolean", "default": True},
                "apply": {"type": "boolean", "default": False},
                "style": {"type": "string", "enum": ["min_jerk", "beltrami"], "default": "min_jerk"},
            },
        },
    },
    {
        "name": "cdp_perf_audit",
        "description": (
            "Measure parallel multi-tab Core Web Vitals (LCP, CLS, FCP, TTFB, long tasks, "
            "DOM node count, JS heap, resource timing) across active CDP tabs."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "cursor_id": {"type": "string"},
                "cursor_ids": {"type": "array", "items": {"type": "string"}},
                "include_resources": {"type": "boolean", "default": True},
                "max_resources": {"type": "integer", "minimum": 1, "maximum": 50, "default": 10},
                "capture_trace": {"type": "boolean", "default": False},
                "trace_duration_ms": {"type": "integer", "minimum": 100, "maximum": 8000, "default": 1200},
                "capture_heap": {"type": "boolean", "default": False},
                "css_selector": {"type": "string"},
                "include_lcp_breakdown": {"type": "boolean", "default": False},
                "include_network_waterfall": {"type": "boolean", "default": False},
                "include_findings": {"type": "boolean", "default": False},
                "target": _TARGET_SCHEMA,
            },
        },
    },
]

_RO_LOCAL: dict[str, bool] = {
    "readOnlyHint": True,
    "destructiveHint": False,
    "idempotentHint": True,
    "openWorldHint": False,
}
_RO_CDP: dict[str, bool] = {
    "readOnlyHint": True,
    "destructiveHint": False,
    "idempotentHint": True,
    "openWorldHint": True,
}
_IDEM_LOCAL: dict[str, bool] = {
    "readOnlyHint": False,
    "destructiveHint": False,
    "idempotentHint": True,
    "openWorldHint": False,
}
_ND_LOCAL: dict[str, bool] = {
    "readOnlyHint": False,
    "destructiveHint": False,
    "idempotentHint": False,
    "openWorldHint": False,
}
_ND_CDP: dict[str, bool] = {
    "readOnlyHint": False,
    "destructiveHint": False,
    "idempotentHint": False,
    "openWorldHint": True,
}
_DESTR_LOCAL: dict[str, bool] = {
    "readOnlyHint": False,
    "destructiveHint": True,
    "idempotentHint": False,
    "openWorldHint": False,
}
_DESTR_CDP: dict[str, bool] = {
    "readOnlyHint": False,
    "destructiveHint": True,
    "idempotentHint": False,
    "openWorldHint": True,
}

_TOOL_ANNOTATIONS: dict[str, dict[str, bool]] = {
    # Read-only local (10)
    "pool_status": _RO_LOCAL,
    "pool_capabilities": _RO_LOCAL,
    "window_state": _RO_LOCAL,
    "host_bridge_status": _RO_LOCAL,
    "ghost_compare": _RO_LOCAL,
    "mission_control_status": _RO_LOCAL,
    "native_engine_status": _RO_LOCAL,
    "vision_diff_hotspots": _RO_LOCAL,
    "vision_ssim_diff": _RO_LOCAL,
    "overlay_render_frame": _RO_LOCAL,
    # Read-only browser/CDP (8)
    "cdp_snapshot": _RO_CDP,
    "cdp_list_tabs": _RO_CDP,
    "cdp_wait_for": _RO_CDP,
    "cdp_extract": _RO_CDP,
    "cdp_screenshot": _RO_CDP,
    "cdp_layout_audit": _RO_CDP,
    "cdp_a11y_audit": _RO_CDP,
    "cdp_perf_audit": _RO_CDP,
    # Idempotent config/pool (7)
    "pool_init": _IDEM_LOCAL,
    "pool_close": _IDEM_LOCAL,
    "tuning_set": _IDEM_LOCAL,
    "policy_set": _IDEM_LOCAL,
    "coop_set_human_bubble": _IDEM_LOCAL,
    "cursor_lease": _IDEM_LOCAL,
    "cursor_release": _IDEM_LOCAL,
    # Non-destructive local planning/recording (6)
    "swarm_physics_plan": _ND_LOCAL,
    "cursor_trajectory_plan": _ND_LOCAL,
    "blackboard_sketch": _ND_LOCAL,
    "trace_control": _ND_LOCAL,
    "trace_compile_playbook": _ND_LOCAL,
    "vision_watch": _ND_LOCAL,
    # Non-destructive browser/CDP (17)
    "cursor_move": _ND_CDP,
    "cursor_scroll": _ND_CDP,
    "cdp_attach_tabs": _ND_CDP,
    "cdp_navigate": _ND_CDP,
    "cdp_new_tab": _ND_CDP,
    "cdp_select_option": _ND_CDP,
    "cdp_upload_files": _ND_CDP,
    "cdp_wait_download": _ND_CDP,
    "cdp_network_capture": _ND_CDP,
    "cdp_network_mock": _ND_CDP,
    "cdp_network_fault": _ND_CDP,
    "cdp_hotfix_preview": _ND_CDP,
    "cdp_locate_healed": _ND_CDP,
    "vision_locate_template": _ND_CDP,
    "vision_predict_intercept": _ND_CDP,
    "course_benchmark": _ND_CDP,
    "swarm_matrix": _ND_CDP,
    # Potentially destructive local stores (3)
    "memory_manage": _DESTR_LOCAL,
    "reflex_manage": _DESTR_LOCAL,
    "playbook_manage": _DESTR_LOCAL,
    # Potentially destructive UI/browser/swarm (22)
    "cursor_click": _DESTR_CDP,
    "cursor_drag": _DESTR_CDP,
    "cursor_type": _DESTR_CDP,
    "cursor_batch": _DESTR_CDP,
    "cursor_parallel_drag": _DESTR_CDP,
    "fill_form_parallel": _DESTR_CDP,
    "cdp_press_key": _DESTR_CDP,
    "cdp_close_tab": _DESTR_CDP,
    "cdp_context_manage": _DESTR_CDP,
    "cdp_session_vault": _DESTR_CDP,
    "cdp_state_checkpoint": _DESTR_CDP,
    "qa_race_test": _DESTR_CDP,
    "qa_chaos_swarm": _DESTR_CDP,
    "swarm_step": _DESTR_CDP,
    "swarm_run": _DESTR_CDP,
    "swarm_resume": _DESTR_CDP,
    "swarm_fork": _DESTR_CDP,
    "swarm_relay": _DESTR_CDP,
    "swarm_command": _DESTR_CDP,
    "portal_teleport": _DESTR_CDP,
    "swarm_plan_dag": _DESTR_CDP,
    "mesh_dispatch": _DESTR_CDP,
    "cdp_windows": _DESTR_CDP,
    "fleet_manage": _DESTR_CDP,
}

for _tool in TOOL_DEFINITIONS:
    _tool["annotations"] = dict(_TOOL_ANNOTATIONS[str(_tool["name"])])

_TOOL_SCHEMAS: dict[str, dict[str, object]] = {
    str(t["name"]): dict(s) if isinstance((s := t.get("inputSchema")), dict) else {} for t in TOOL_DEFINITIONS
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
        "cursor_trajectory_plan",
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
        "cdp_windows",
    }
)

_QA_TOOLS: frozenset[str] = _BROWSER_TOOLS | frozenset(
    {
        "qa_race_test",
        "qa_chaos_swarm",
        "cdp_layout_audit",
        "cdp_a11y_audit",
        "cdp_perf_audit",
        "cdp_network_fault",
        "cdp_state_checkpoint",
        "cdp_hotfix_preview",
        "swarm_matrix",
        "trace_control",
        "trace_compile_playbook",
        "vision_ssim_diff",
    }
)

CUA_PROFILE_TOOLS: frozenset[str] = frozenset(
    {
        "pool_init", "window_state", "cdp_snapshot", "cursor_batch", "cursor_click",
        "cursor_type", "swarm_command", "portal_teleport", "fleet_manage",
        "policy_set", "trace_control", "pool_close",
    }
)

REFLEX_PROFILE_TOOLS: frozenset[str] = frozenset(
    {"window_state", "cursor_batch", "swarm_command", "policy_set", "trace_control"}
)

TOOL_PROFILES: dict[str, frozenset[str] | None] = {
    "core": _CORE_TOOLS,
    "browser": _BROWSER_TOOLS,
    "qa": _QA_TOOLS,
    "full": None,
}


def filter_tools(
    tool_definitions: list[dict[str, object]],
    profile: str = "full",
) -> list[dict[str, object]]:
    """Return tools permitted by `profile`, preserving declaration order."""
    if profile == "cua":
        return [tool for tool in tool_definitions if tool.get("name") in CUA_PROFILE_TOOLS]
    if profile == "reflex":
        return [tool for tool in tool_definitions if tool.get("name") in REFLEX_PROFILE_TOOLS]
    if profile not in TOOL_PROFILES:
        valid = ", ".join((*TOOL_PROFILES.keys(), "cua", "reflex"))
        raise ValueError(f"Unknown tool_profile {profile!r}; expected one of: {valid}")
    allow = TOOL_PROFILES[profile]
    if allow is None:
        return list(tool_definitions)
    return [tool for tool in tool_definitions if tool.get("name") in allow]

def validate_tool_arguments(tool_name: str, args: dict[str, object]) -> str | None:
    """Validate incoming tool arguments against TOOL_DEFINITIONS schema; return error or None."""
    schema = _TOOL_SCHEMAS.get(tool_name)
    if schema is None:
        return None
    if not isinstance(args, dict):
        return "arguments must be an object"
    req_list = schema.get("required")
    for req in req_list if isinstance(req_list, list) else []:
        if req not in args or args[req] is None:
            return f"missing required argument {req!r}"
    raw_props = schema.get("properties")
    props = raw_props if isinstance(raw_props, dict) else {}
    for key, val in args.items():
        if key not in props or val is None:
            continue
        spec = props[key]
        if not isinstance(spec, dict):
            continue
        expected_type = spec.get("type")
        if isinstance(expected_type, str) and not _type_matches(val, expected_type):
            return f"argument {key!r} must be of type {expected_type}"
        enum_vals = spec.get("enum")
        if enum_vals is not None and val not in enum_vals:
            return f"argument {key!r} must be one of {enum_vals}"
    return None

