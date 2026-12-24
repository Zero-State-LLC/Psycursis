# Universal Agent Harness Guide

Psycursis plugs into any MCP-compatible coding agent or desktop assistant — **Hermes Agent**, **OpenClaw**, **OpenAI Codex CLI**, **Claude Code / Desktop**, **Cursor**, **Antigravity**, and **Windsurf**. It speaks standard **MCP JSON-RPC 2.0** (`2024-11-05`, `2025-03-26`, `2025-06-18`, and `2025-11-25`) over **stdio** and **Streamable HTTP (`Mcp-Session-Id` + `DELETE /mcp`)**, and ships a portable `SKILL.md` plus plugin manifests.

---

## Quick Start: Generate Your Client Config

```bash
psycursis --print-config hermes
psycursis --print-config hermes-noca --noca-sandbox my-lite
psycursis --print-config openclaw
psycursis --print-config codex
psycursis --print-config claude
psycursis --print-config cursor
psycursis --print-config antigravity
psycursis --print-config windsurf
psycursis --print-config http

# Trim token footprint for smaller/faster models:
psycursis --print-config codex --tool-profile browser

# Streamable HTTP variant for OpenClaw / Codex:
psycursis --print-config openclaw --transport http --port 8790
```

Run a full self-test anytime (Python, Rust core, host capabilities, installed harness dirs, and in-process MCP handshake):

```bash
psycursis --doctor
psycursis --backend mock --doctor --tool-profile browser
```

---

## Tool Profiles (`--tool-profile`)

| Profile | Tools | Recommended For |
|---|---:|---|
| `core` | **15** | Desktop cursor pool, leases, single/batch cursor control, `cursor_parallel_drag`, minimum-jerk kinematics. |
| `browser` | **35** | `core` + CDP multi-tab & multi-window (`cdp_windows`), isolated contexts, session vault, uploads/downloads, wire API capture/mock, 5-anchor self-healing locator. |
| `qa` | **47** | `browser` + race tests, chaos swarm, layout, WCAG A11y & `cdp_perf_audit` Core Web Vitals audits, HTTP fault proxy, checkpoints, hotfix preview, matrix diffs, traces, playbook compiler, SSIM/dHash diff. |
| `full` | **75** | Everything (default): wormhole nexus, multi-machine fleets (`fleet_manage`), Jev System-1 loops, Cognitive Whiteboard, DAG planner, swarm memory, Rust Boids physics, System-0 vision & ROI watchers, overlay renderer. All 75 tools emit MCP `annotations`. |

---

## Harness-Specific Setup

### Hermes Agent (Nous Research)
Paste the output of `psycursis --print-config hermes` into `~/.hermes/config.yaml`, or add via CLI:
```bash
hermes mcp add psycursis --command python3 --env PYTHONPATH=/path/to/Psycursis/src --args -m psycursis.cli --backend auto --tool-profile browser
```

For audited desktop control on a **NOCA Lite** sandbox (optionally paired with a 64-cursor CDP swarm via `--auto-connect`), use the `hermes-noca` preset — see [`docs/NOCA_HERMES.md`](NOCA_HERMES.md):
```bash
psycursis --print-config hermes-noca --noca-sandbox my-lite --tool-profile browser
```

### OpenClaw
Paste `psycursis --print-config openclaw` (or `--transport http`) into `openclaw.json`, or load the bundled plugin manifest at [`openclaw.plugin.json`](../openclaw.plugin.json).

### OpenAI Codex CLI
Paste `psycursis --print-config codex` into `~/.codex/config.toml` (or project `.codex/config.toml`), or run:
```bash
codex mcp add psycursis -- psycursis --backend auto --tool-profile browser
```

### Claude Code / Claude Desktop / Cursor / Antigravity / Windsurf
Paste `psycursis --print-config claude` (or `cursor` / `antigravity` / `windsurf`) into the client's MCP JSON configuration. Claude Code can also load [`.claude-plugin/plugin.json`](../.claude-plugin/plugin.json).

### Streamable HTTP & Session Lifecycle
Start the HTTP server:
```bash
psycursis --transport http --host 127.0.0.1 --port 8790 --tool-profile full
```
- `GET /health` returns version, active `tool_profile`, filtered `tools` count, active `sessions`, `sse_subscribers`, `paused`, and `pending_escalations`.
- `POST /mcp` (`initialize`) mints and returns an `Mcp-Session-Id` response header (exposed via CORS `Access-Control-Expose-Headers`).
- `DELETE /mcp` closes the session named by `Mcp-Session-Id` and returns `{"closed": true, "session_id": ...}`.
- `GET /events` streams live Mission Control SSE events into the web decks.
- `GET /events?format=ag-ui` and `POST /ag-ui` expose a spec-compliant zero-dependency [**AG-UI 1.0**](https://github.com/ag-ui-protocol/ag-ui) (`https://ag-ui.com/spec/1.0/schema.json`, MIT) SSE stream for CopilotKit, LangGraph, CrewAI, PydanticAI, and custom frontends.
- `POST /control/pawl` accepts [**Pawl**](https://github.com/Zero-State-LLC/pawl) (`pawl-gate`, Apache-2.0) `schema_version: 1` JSON reports (`check`/`guard`/`mutate`) and locks offending cursors in the WebGL2 ratchet containment cage.
- `GET /watch` serves the live HITL Mission Control dashboard (`Viewport`, `2D Map`, `3D Strata`, Smart-Act bar, WebMCP drawer).
- `GET /control/telemetry`, `GET /control/webmcp`, `POST /control/webmcp`, and `POST /control/act` power Mission Control and the `psycursis do` daemon (`do webmcp list|call`, `do act "<intent>" --verify-visual`).
- `POST /control/approve-esc`, `/control/pause`, `/control/resume`, `/control/bubble`, `/control/command`, and `/control/input` provide bi-directional human takeover.
- `GET /stream/<cursor_id>` returns a live JPEG screenshot from the cursor's attached CDP tab.
- When `auth_token` / `--auth-token` is set, pass `Authorization: Bearer <token>` on all non-health routes (never query strings).

### Mirroring External AG-UI 1.0 Agents & Pawl Reports

```bash
# Drive the live WebGL2 overlay from any AG-UI 1.0 SSE backend:
psycursis --launch-browser --watch-ag-ui http://127.0.0.1:8000/ag-ui

# Watch local Pawl reports (.pawl/last-report.json, .pawl/last-guard.json):
psycursis --auto-connect --transport http --port 8790 --watch-pawl /path/to/repo
```

Remote `--watch-ag-ui` hosts require `PSYCURSIS_ALLOWED_AG_UI_HOSTS` and optionally `--ag-ui-token` / `PSYCURSIS_AG_UI_TOKEN`. See [`docs/AG_UI_AND_PAWL.md`](./AG_UI_AND_PAWL.md).

---

## MCP Prompts (`prompts/list` & `prompts/get`)

Psycursis exposes **5 built-in workflow prompts**:

1. `psycursis_quickstart` — Fastest 1-turn batching workflow and profile guide.
2. `parallel_form_fill` — Navigate, snapshot DOM refs, and populate fields concurrently.
3. `chaos_qa_audit` — Checkpoint, A11y + layout audit, HTTP 503 fault injection, and race test.
4. `dag_orchestration` — Dependency-wave execution visualized on the Cognitive Whiteboard.
5. `vision_intercept` — Rust System-0 diff, template locate, optical flow lead, and Boids plan.

---

## Portable Skill

The cross-agent skill lives at [`skills/psycursis/SKILL.md`](../skills/psycursis/SKILL.md) with standard YAML frontmatter (`name: psycursis`). Symlink or copy `skills/psycursis` into any skill-aware harness (`~/.hermes/skills/`, `~/.openclaw/skills/`, `~/.codex/skills/`, `~/.claude/skills/`, `~/.gemini/skills/`).
