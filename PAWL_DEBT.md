# Pawl debt log

Append-only record of every baseline change, newest last. Pawl writes this
file. A human reviews every entry marked LOOSENED.


## 2026-12-22 20:40 PST: update (tightened)

- tightened python-unit: recorded 0 failing, 162 collected (1 order(s))
- tightened overlay-browser-e2e: recorded 0 failing, 8 collected (1 order(s))
- tightened rust-core: recorded 0 failing, 23 collected (1 order(s))
- tightened rust-overlay: recorded 0 failing, 2 collected (1 order(s))
- tightened overlay_js_innerhtml_hits: recorded 0
- tightened mcp_tool_count: recorded 75
- tightened ruff_lint_issues: recorded 0
- tightened overlay_bundle_bytes: recorded 245915
- tightened ui_qa_a11y_min_score: recorded 100
- tightened screenshot_leak_pixels: recorded 0

## 2026-12-22 21:52 PST: update (tightened)

- tightened python-unit: collected 162 -> 164
- tightened rust-overlay: collected 2 -> 4
- tightened overlay_idle_raf_delta: recorded 0
- tightened overlay_gl_draw_sites: recorded 14
- tightened overlay_dom_nodes_16c: recorded 20

## 2026-12-22 22:58 PST: update (tightened)

- tightened python-unit: collected 164 -> 176

## 2026-12-23 22:16 PST: update (tightened)

- tightened python-unit: collected 232 -> 255

## 2026-12-23 22:26 PST: update (tightened)

- tightened python-unit: collected 255 -> 256

## 2026-12-24 02:01 PST: update (tightened)

- tightened python-unit: collected 256 -> 258

## 2026-12-24 18:09 PST: update (tightened)

- tightened python-unit: collected 258 -> 312

## 2026-12-24 18:48 PST: update (tightened)

- tightened python-unit: collected 312 -> 378

## 2026-12-24 19:01 PST: update (tightened)

- tightened python-unit: collected 378 -> 392

## 2026-12-24 19:29 PST: update (tightened)

- tightened python-unit: collected 392 -> 441

## 2026-12-24 19:43 PST: update (tightened)

- tightened python-unit: collected 441 -> 450

## 2026-12-24 20:23 PST: update (tightened)

- tightened python-unit: collected 450 -> 454

## 2026-12-24 20:57 PST: update (tightened)

- tightened python-unit: collected 454 -> 463

## 2026-12-25: update (tightened — 9.0.0 Dual-Polarity Swarmsight parity)

- tightened swarmsight_forbidden_ui_labels: recorded 0 (tolerance 0, direction down; scans rendered `watch_ui`, `src/psycursis/overlay/*.js`, and example decks for forbidden legacy/internal labels)
- intentional UI token update: migrated `src/psycursis/watch_ui.py` and `tests/test_moat_mission_console.py` from Wayfind `oklch(...)` tokens to 2035 Dual-Polarity Swarmsight (`#ECEFF3` Day / `#0B1018` Night / Auto, Aperture `0..3`, Finish `Line`/`Glass`/`Optic`, `/control/view`)
- parity version bump: `8.6.0` -> `9.0.0` across `VERSION`, `pyproject.toml`, `openclaw.plugin.json`, `.claude-plugin/plugin.json`, and `skills/psycursis/SKILL.md` (note: `server.json` requires matching bump outside Worker 2B ownership)

## 2026-12-24: tightened python-unit baseline (v9.0.0 bidirectional parity)

- tightened `python-unit`: collected `463 -> 487` (`+24` new test IDs across `test_conformal_parcel_domain.py`, `test_kerr_coherence_math.py`, `test_watch_live_frames.py`, and `test_watch_view_and_telemetry.py`; `0` existing IDs removed).
- added `swarmsight_forbidden_ui_labels`: `0` (`direction = "down"`, `tolerance = 0`).
- zero existing metric ceilings loosened (`overlay_bundle_bytes = 207725 <= 211403`, `overlay_gl_draw_sites = 14`, `overlay_js_innerhtml_hits = 0`, `mcp_tool_count = 75`).

## 2026-12-24: tightened python-unit baseline (v9 polish #44/#45/#46)

- tightened `python-unit`: collected `487 -> 516` (`+16` in `tests/test_browser_launcher_gpu.py`, `+13` in `tests/test_hardware_backends_coverage.py`; `0` existing IDs removed, `0` existing test files modified).
- verified `swarmsight_forbidden_ui_labels = 0`, `overlay_js_innerhtml_hits = 0`, `overlay_bundle_bytes = 207725`, `overlay_gl_draw_sites = 14`, `mcp_tool_count = 75`.

## 2026-12-25: v9.0.1 test stability note (steady — 0 tests removed/loosened)

- owner-approved `tests/test_moat_mission_console.py` Windows SSE retry loop fix (`0` tests removed or loosened; `python-unit` steady at `516`).
- version bump `9.0.0 -> 9.0.1` across `VERSION`, `pyproject.toml`, `server.json`, `openclaw.plugin.json`, `.claude-plugin/plugin.json`, `skills/psycursis/SKILL.md`, `src/psycursis/_version.py`, `rust/psycursis-core/Cargo.toml`, `rust/psycursis-overlay/Cargo.toml`, and `examples/{obstacle_course,swarm_playground,trace_cinema}.html`.

## 2026-12-25 01:02 PST: update (tightened)

- tightened python-unit: collected 525 -> 527

## 2026-12-25 22:44 PST: update (tightened)

- tightened python-unit: collected 548 -> 611
- tightened rust-core: collected 23 -> 30
- tightened ast_any_count: 181 -> 180

## 2026-12-26 06:06 PST: update (tightened)

- Reason: Add 6 nematic settling tests
- tightened python-unit: collected 611 -> 617

## 2026-12-26 06:21 PST: update (tightened)

- Reason: 2027 CLI/AX parity, live /watch E2E, benchmarks, and Any paydown
- tightened python-unit: collected 617 -> 619
- tightened ast_any_count: 180 -> 145

## 2026-12-26 07:12 PST: update (tightened)

- Reason: Add zero-Docker Seat Fabric (bwrap overlay, Firecracker/Cloud Hypervisor API) and userspace A/V
- tightened python-unit: collected 619 -> 625

## 2026-12-26 08:45 PST: update (tightened)

- tightened python-unit: collected 625 -> 642
- tightened rust-core: collected 30 -> 32

## 2026-12-26 09:40 PST: update (tightened)

- tightened python-unit: collected 642 -> 674
- tightened rust-core: collected 32 -> 45

## 2026-12-26 10:22 PST: update (tightened)

- tightened ast_any_count: 145 -> 76

## 2026-12-26 11:54 PST: update (tightened)

- Reason: Tighten ast_any_count 76->19 and add Tailscale/remote-seat tests
- tightened python-unit: collected 674 -> 678
- tightened ast_any_count: 76 -> 19

## 2026-12-27 00:22 PST: update (LOOSENED)

- Reason: F-018: rename 17 legacy test_v1..v8 files to semantic names and remove 7 unused noqa comments (0 tests dropped)
- LOOSENED python-unit: tests removed: tests/test_v1_cdp_hardening.py::test_oopif_dialog_telemetry_and_hybrid_focus_lock, tests/test_v1_cdp_hardening.py::test_overlay_js_is_csp_safe_and_masks_passwords, tests/test_v1_cdp_hardening.py::test_ws_fragmented_frames_and_ping_pong, tests/test_v1_mcp_http_and_launcher.py::test_schema_validation_and_helpers, tests/test_v1_mcp_http_and_launcher.py::test_streamable_http_mcp_health_json_sse_and_resources, tests/test_v1_policy_leases_trace.py::test_coordinator_policy_blocking_and_lease_ttl, tests/test_v1_policy_leases_trace.py::test_secret_redaction_and_invisible_char_stripping, tests/test_v1_policy_leases_trace.py::test_swarm_resume_and_trace_replay (+63 more)

## 2026-12-27 01:42 PST: update (tightened)

- tightened python-unit: collected 678 -> 683

## 2026-12-27 02:15 PST: update (tightened)

- tightened python-unit: collected 683 -> 685
