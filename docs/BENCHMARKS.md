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
