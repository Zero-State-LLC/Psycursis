"""Leaf catalog of MCP supported protocols, resources, prompts, and JSON type matching."""

from __future__ import annotations

from typing import Any

_SUPPORTED_PROTOCOLS = ("2024-11-05", "2025-03-26", "2025-06-18", "2025-11-25")

_PROMPT_DEFINITIONS: list[dict[str, object]] = [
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


def _render_prompt(name: str, arguments: dict[str, object]) -> dict[str, object]:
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
