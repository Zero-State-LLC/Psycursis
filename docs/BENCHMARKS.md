### Psycursis v9.2.1 Benchmark Results

- **ABI:** `abi=800` · **Backend:** `rust_cdylib` · **CLI:** `yes`

| Benchmark | Workload | Measured | Notes |
|---|---|---:|---|
| Boids separation | `64c` step (500 iters) | **7.64 µs** | Rust `psy_plan_swarm_step` |
| Frame-diff hotspots | `320×180` RGB (60 frames) | **96.36 µs** | BFS connected components |
| Optical-flow intercept | `320×180` patch lead | **49.13 µs** | Predictive `(vx, vy)` lead |
| Sweep-line overlap | `500` rects | **13.46 µs** | `O(n log n)` layout radar |
| Perceptual SSIM + dHash | `320×180` RGB (60 frames) | **205.1 µs** | 8×8 luminance + 64-bit dHash |
| Template locate | `320×180` ← `16×16` SAD | **908.37 µs** | Coarse-to-fine search |
| Min-jerk kinematics (`rust_cdylib`) | 32 steps (median of 50) | **24.83 µs** | vs 32.65 µs Python (**1.32×**) |

#### `platform_ext.rs` 9-Kernel Native Microbenchmarks (`rust_cdylib` vs `python_fallback`)

| Kernel | Workload | Rust Median | Rust p95 | Python Median | Speedup |
|---|---|---:|---:|---:|---:|
| `sha256_bytes` | 64 KiB buffer | **154.05 µs** | 301.78 µs | 26.45 µs | **0.17×** |
| `foveated_plan_tiles` | 32 dirty rects (1280×720) | **10.91 µs** | 17.14 µs | 12.23 µs | **1.12×** |
| `rgb_crop_and_downscale` | 320×180 → 80×45 crop | **33.08 µs** | 41.93 µs | 1902.74 µs | **57.52×** |
| `spatial_hit_test` | 256 nodes | **144.91 µs** | 164.74 µs | 51.42 µs | **0.35×** |
| `spatial_nearest` | 256 nodes | **143.23 µs** | 265.49 µs | 62.06 µs | **0.43×** |
| `settle_frame_eval` | 320×180 RGB pair | **245.2 µs** | 343.12 µs | 24362.27 µs | **99.36×** |
| `multi_bubble_deflect` | 32 cursors × 4 bubbles | **32.81 µs** | 40.45 µs | 27.41 µs | **0.84×** |
| `taint_rate_check` | 64 sliding-window events | **3.6 µs** | 4.42 µs | 2.23 µs | **0.62×** |
| `shadow_ssim_gate` | 320×180 RGB pair | **193.73 µs** | 207.14 µs | 19597.07 µs | **101.16×** |

_Browser benchmark skipped: --no-browser_

> **Note:** On `abi=800`, the image/pixel kernels (`shadow_ssim_gate`, `settle_frame_eval`, `rgb_crop_and_downscale`) deliver **57.5×–101.2×** speedups over pure Python. Conversely, `sha256_bytes` (64 KiB) is faster via OpenSSL C-accelerated `hashlib.sha256` (`26.45 µs` vs `154.05 µs` pure zero-crate Rust without SHA-NI), and small 64–256 element queries (`spatial_hit_test`, `spatial_nearest`, `multi_bubble_deflect`, `taint_rate_check`) are dominated by ctypes struct-packing overhead.

---

### Unreleased (ADR-0007 / Spec 07) — Sovereign Visual Reflex Benchmark Results

Reproducible run via `.venv/bin/python examples/reflex_benchmark.py --markdown` on `Linux x86_64`, Python `3.14.4`, `rust_cdylib` (`abi=800`, available=`True`).

#### 1. Grounding Accuracy (Synthetic Replay, `1920×1080`) & 2. Absent-Target FPR

| Metric | Subset / Config | Measured | Notes |
|---|---|---:|---|
| Concrete grounding | `n=64` | **100.0%** hit / **1.919 px** median | `{'S1': 64, 'S1_zoom': 0, 'S2': 0}` |
| Goal-relative grounding | `n=64` | **100.0%** hit / **5.911 px** median | `24` zoom-refined, `{'S1': 32, 'S1_zoom': 24, 'S2': 8}` |
| Absent-target FPR (cold) | `cold_prior=0.15`, `n=200` | **0.00%** | `ConformalDualAxisGate` |
| Absent-target FPR (calibrated) | `W=256`, `alpha=0.05`, `n=500` | **0.00%** | `q_alpha=0.1072`, `q_zoom=0.2359` |

#### 3. Cold `S1` vs. Warm `S0` Auto-Distilled Cartridge Latency

| Tier | Median | p95 | Model Calls | Cost | Status |
|---|---:|---:|---:|---:|---|
| Cold `S1` burst + distill (`n=2`) | **0.8204 ms** | — | replay stub | — | — |
| Warm `S0` (`StarlarkVm`, `n=50`, governed) | **0.1902 ms** | **0.4304 ms** | **0** | **$0.00** | `<5 ms`: `True` · drift fallback: `True` |

#### 4. Multi-Cursor Parallel Scaling (Kahn DAG + Relay Bridge, `s1_calls=3`)

| Cursors | Wave Sizes | Median | Throughput | Relayed |
|---:|---|---:|---:|---:|
| `1` | `[1, 1]` | **3.327 ms** | `300.6 cursors/s` | `1` |
| `4` | `[1, 4]` | **6.547 ms** | `610.9 cursors/s` | `4` |
| `16` | `[1, 16]` | **25.694 ms** | `622.7 cursors/s` | `16` |
| `64` | `[1, 64]` | **129.941 ms** | `492.5 cursors/s` | `64` |

#### 5. Continuous `AdaptivePathEvent` (`min_jerk` + Kerr Yield-Field, `0.0 px` max Rust↔Python delta)

| Refresh Hz | Samples | Rust Median | Rust Rate | Python Median | Python Rate | Speedup |
|---:|---:|---:|---:|---:|---:|---:|
| `60 Hz` | `106` | **68.75 µs** | `1,541,829.4 ev/s` | `207.04 µs` | `511,968.5 ev/s` | **3.01×** |
| `120 Hz` | `209` | **145.55 µs** | `1,435,932.7 ev/s` | `498.09 µs` | `419,605.0 ev/s` | **3.42×** |
| `144 Hz` | `249` | **164.59 µs** | `1,512,840.9 ev/s` | `590.39 µs` | `421,756.2 ev/s` | **3.59×** |

#### 6. `.psyproof.json` Receipt Hashing Overhead (`200` clicks)

| Mode | Measured | Notes |
|---|---:|---|
| `--mode fast` | **4.745 ms** | Approval pauses skipped |
| `--mode governed` + chain + verify + export | **18.332 ms** | Overhead: **13.586 ms** (`67.93 µs/action`), `175,015 B`, `chain_ok=True`, backend=`rust_cdylib` |

#### 7. Companion Native Blood (`0.0.23`, `-O3`) — `/tmp/psycursis-release reflex-bench`

- **Release binary size:** **`3,998,704 bytes`** (`3.813 MiB`; budget `< 5,242,880 bytes` / `5 MiB`, headroom **`1,244,176 bytes`**)

| Kernel / Check | Measured |
|---|---:|
| `dhash_grid_320x180_us` | **`12 µs`** |
| `loop_ring_check_us` | **`1 µs`** |
| `optical_noise_mask_us` | **`190 µs`** |
| `roi_verify_stage1_us` | **`75 µs`** |
| `adaptive_path_60hz` (`9` samples) | **`1 µs`** |
| `adaptive_path_120hz` (`16` samples) | **`0 µs`** |
| `adaptive_path_144hz` (`19` samples) | **`0 µs`** |
| `starlark_warm_s0_us` | **`46 µs`** (`0.046 ms`) |
| `wasm_add_loop_us` | **`8 µs`** |
| `receipt_sha256_overhead_us` | **`0 µs`** |
| `multi_cursor_dag_1_4_16_64_us` | **`[12, 2, 7, 16] µs`** |
