# Rust-first native kernels for the Python edition

All compute-intensive, vision, image cropping/downscaling, SHA-256 hashing, spatial hit-testing, frame stability evaluation, multi-bubble physics deflection, and rate/fanout anomaly checks in the Python edition are implemented in zero-crate Rust (`rust/psycursis-core/src/platform_ext.rs`, `PSY_ABI_VERSION == 800`) and bound through the 0-`Any` leaf module `src/psycursis/native_platform_ext.py`. Pure-Python equivalents exist solely as bit-exact fallbacks when the compiled shared library is unavailable.

## Consequences

- Hot paths execute natively at microsecond latency with reusable thread-local `ctypes` buffers while preserving zero required Python runtime dependencies.
- Parity tests assert both live `rust_cdylib` execution and exact Rust-vs-Python agreement on identical inputs.
