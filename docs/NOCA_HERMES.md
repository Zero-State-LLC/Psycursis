# Psycursis + NOCA Lite + Hermes Integration Guide

Use this guide when you want **Hermes Agent** to control an audited **NOCA Lite** desktop VM — with Psycursis batching desktop actions, feeding VM screenshots into Rust `abi=800` vision, and optionally running up to **64 parallel browser cursors** alongside it.

Psycursis includes a zero-dependency **NOCA Lite backend** (`src/psycursis/backends/noca_lite.py`).

---

## Architecture Modes

### Mode A — Audited NOCA Lite Desktop + Rust `abi=800` Vision
Use this when Hermes needs direct, SQLite-audited desktop control over a linked NOCA VM (`DISPLAY=:1`, `Xvfb` + `Openbox`):
- `noca task view <sandbox>` captures VM PNGs and returns a visual `state_id` (30s expiry; Psycursis caches for `25.0s` and auto-retries once on `state_stale` / `state_expired`).
- `POST /accessibility/snapshot` (`retain: true`) supplies element `ref`s with their own AX `state_id`.
- `POST /actions` batches up to **20 homogeneous visual or accessibility actions** per call.
- Omitting image inputs in `vision_diff_hotspots`, `vision_locate_template`, or `vision_ssim_diff` falls back cleanly to `NocaLiteBackend.capture_screenshot_png()`, feeding NOCA VM screenshots straight into the Rust `abi=800` vision engine.

### Mode B — Hybrid Beast (NOCA Lite + 64-Cursor CDP Swarm)
Combine NOCA Lite's audited desktop control with Psycursis's parallel Chromium/Electron swarm on the same VM (`DISPLAY=:1`):
- Pass `--auto-connect` (probes `127.0.0.1:9222–9229`) or `--cdp-url http://127.0.0.1:9222`.
- Desktop actions route through `noca_lite` (audited, `state_id`-verified); browser tabs run in parallel across up to 64 labeled CDP cursors (`cursor_batch`, `fill_form_parallel`, `qa_race_test`, `cdp_a11y_audit`, `cdp_layout_audit`, `cdp_perf_audit`).

### Mode C — Local NOCA Router / Ollama
Psycursis itself has **zero LLM API dependencies** — Hermes handles planning via whichever provider you configure, including a local NOCA router (`http://host.openshell.internal:8090/v1`) or Ollama backend. Direct NOCA Lite calls (`noca task view`, `noca task send`) require no model route.

---

## Quick Setup for Hermes

1. **Generate the ready-to-paste config:**
   ```bash
   psycursis --print-config hermes-noca --noca-sandbox my-lite --tool-profile browser
   ```

2. **Add to `~/.hermes/config.yaml`** (example):
   ```yaml
   mcp_servers:
     psycursis:
       command: "python3"
       args:
         - "-m"
         - "psycursis.cli"
         - "--backend"
         - "noca-lite"
         - "--tool-profile"
         - "browser"
         - "--noca-sandbox"
         - "my-lite"
         - "--auto-connect"
       env:
         PYTHONPATH: "/path/to/Psycursis/src"
   ```

   Or register via CLI:
   ```bash
   hermes mcp add psycursis --command python3 --env PYTHONPATH=/path/to/Psycursis/src --args -m psycursis.cli --backend noca-lite --noca-sandbox my-lite --auto-connect --preset turbo --tool-profile browser
   ```

## Performance Tuning

- **Default `--preset turbo` on `hermes-noca`:** Instant dispatch (`move_steps=1`, `move_duration_ms=0`, faster drag/poll intervals).
- **`cursor_batch` → `POST /actions` coalescing:** Consecutive `click`, `scroll`, and `drag` actions of the same mode (visual or AX) are packed into a single NOCA `POST /actions` call (up to 20 actions/call), cutting per-action `noca` CLI subprocess overhead by **~5×** on multi-step desktop sequences.
- **`final_successor` inline PNG reuse:** Mutating NOCA visual actions return a fresh successor `state_id` and inline PNG. `capture_screenshot_png(max_age_s=1.0)` reuses that frame with zero extra `noca task view` round-trips.
- **Smart `--auto-connect` ranking:** Probes local ports `9222–9229` and prefers endpoints hosting real loaded `http://`/`https://` pages over idle `about:blank` background browsers.

3. **Verify NOCA Lite readiness before invoking desktop tools:**
   ```bash
   noca sandbox list
   noca sandbox info my-lite
   noca task session status my-lite
   # If no session is running (or after recovering an error-state sandbox):
   noca task session start my-lite
   ```

4. **Check Psycursis self-diagnostics:**
   ```bash
   psycursis --backend noca-lite --noca-sandbox my-lite --check-capabilities
   psycursis --backend noca-lite --noca-sandbox my-lite --doctor
   ```

---

## CLI Flags & Environment Variables

| Flag | Env Var | Default | Purpose |
|---|---|---|---|
| `--backend noca-lite` | — | `auto` | Select `NocaLiteBackend` as the primary desktop backend. |
| `--noca-sandbox <name>` | `PSYCURSIS_NOCA_SANDBOX` | `my-lite` | Target linked Lite sandbox name. |
| `--noca-bin <path>` | `PSYCURSIS_NOCA_BIN` | auto-discover | Override path to `noca` binary (`PATH`, `~/.local/bin/noca`, Windows `%USERPROFILE%\.local\bin\noca.cmd`). |
| `--auto-connect` | — | off | Probe `127.0.0.1:9222–9229` to attach a 64-cursor CDP swarm alongside NOCA Lite. |

---

## Safety Rules (NOCA Lite)

- **Audit log hygiene (`lite.sqlite3`):** NOCA Lite records request bodies and query parameters in `lite.sqlite3`. Never pass credentials, tokens, or passwords in `--json`, `--param`, keyboard typing, or browser forms.
- **No secret echoing in Psycursis:** `NocaLiteBackend.type_text()` never echoes raw typed text in return payloads, logs, or exceptions — it returns `{"typed_chars": <n>, "redacted": true}` and sanitizes errors via `redact_sensitive_text()`.
- **Screenshot sensitivity:** `noca task view` saves a PNG copy inside the sandbox. Keep raw responses and screenshots out of shared logs.
- **Session ownership:** Psycursis only calls `noca task session terminate` on close when `terminate_on_close=True` AND it started the session itself. Never run destructive NOCA commands (`sandbox destroy`, `vm destroy`, `vm remove`, `gateway destroy`, `sandbox unlink`) without explicit user confirmation.
- **Batch homogeneity:** Keep `POST /actions` batches strictly visual (`capture_px` / `focused`) or strictly accessibility (`ref`), max 20 actions per call. `NocaLiteBackend.batch_actions()` enforces this and chunks automatically.
