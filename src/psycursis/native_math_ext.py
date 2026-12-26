"""Kerr spacetime routing, Beltrami flows, ReachabilityCone, and Tier 1+2 coherence kernels.

Optional additive C-ABI bindings into `libpsycursis_core` (ABI 800) with matching pure-Python
fallbacks. Split from `native_bridge.py` to stay strictly under the module LOC governance budget.
"""

from __future__ import annotations

import ctypes
import math
import threading
from typing import Any

from ._types import as_float

_GOLDEN_ANGLE = 2.399_963_229_7
_COHERENCE_EPS = 1e-12
_COHERENCE_MIN_WEIGHT = 1e-9
_COHERENCE_MAX_WEIGHT = 1e6
_DEFAULT_NYSTROM_RIDGE = 1e-3
_DEFAULT_XORSHIFT_SEED = 0x9E37_79B9_7F4A_7C15
_MASK64 = 0xFFFF_FFFF_FFFF_FFFF

_NATIVE_LIB: ctypes.CDLL | None = None
_CHECKED_FFI_SYMBOLS: set[str] = set()
_TLS_BOOT_BUFFERS = threading.local()


def _get_bootstrap_buffers(n: int) -> tuple[ctypes.Array[ctypes.c_double], ctypes.Array[ctypes.c_double], _PsyBootstrapCi]:
    cached = getattr(_TLS_BOOT_BUFFERS, "boot", None)
    if cached is not None and cached[0] >= n:
        return cached[1], cached[2], cached[3]
    cap = 64
    while cap < n:
        cap *= 2
    pair = (cap, (ctypes.c_double * cap)(), (ctypes.c_double * cap)(), _PsyBootstrapCi())
    _TLS_BOOT_BUFFERS.boot = pair
    return pair[1], pair[2], pair[3]


class _PsyReachabilityCone(ctypes.Structure):
    _fields_ = [
        ("max_vel", ctypes.c_double),
        ("max_accel", ctypes.c_double),
        ("dt", ctypes.c_double),
        ("horizon_steps", ctypes.c_uint32),
        ("_pad", ctypes.c_uint32),
    ]


class _PsyCoherenceMetrics(ctypes.Structure):
    _fields_ = [
        ("order_param", ctypes.c_double),
        ("pr", ctypes.c_double),
        ("alert", ctypes.c_int32),
        ("_pad", ctypes.c_int32),
    ]


class _PsyBootstrapCi(ctypes.Structure):
    _fields_ = [
        ("mean_diff", ctypes.c_double),
        ("lo", ctypes.c_double),
        ("hi", ctypes.c_double),
    ]


def optional_math_ffi_specs() -> list[tuple[str, list[object], Any]]:
    """Return optional additive C-ABI specs for Kerr, Beltrami, and Tier 1+2 coherence symbols."""
    return [
        ("psy_kerr_horizon_radius", [ctypes.c_double, ctypes.c_double], ctypes.c_double),
        ("psy_kerr_ergosphere_radius", [ctypes.c_double, ctypes.c_double, ctypes.c_double], ctypes.c_double),
        ("psy_kerr_frame_drag_omega", [ctypes.c_double, ctypes.c_double, ctypes.c_double], ctypes.c_double),
        (
            "psy_kerr_laminar_deflect",
            [
                ctypes.c_double, ctypes.c_double, ctypes.c_double, ctypes.c_double,
                ctypes.c_double, ctypes.c_double, ctypes.c_double, ctypes.c_double,
                ctypes.POINTER(ctypes.c_double), ctypes.POINTER(ctypes.c_double),
            ],
            ctypes.c_int32,
        ),
        (
            "psy_beltrami_curl_2d",
            [
                ctypes.c_double, ctypes.c_double, ctypes.c_double,
                ctypes.POINTER(ctypes.c_double), ctypes.POINTER(ctypes.c_double),
            ],
            ctypes.c_int32,
        ),
        (
            "psy_beltrami_abc_3d",
            [
                ctypes.c_double, ctypes.c_double, ctypes.c_double, ctypes.c_double,
                ctypes.POINTER(ctypes.c_double), ctypes.POINTER(ctypes.c_double), ctypes.POINTER(ctypes.c_double),
            ],
            ctypes.c_int32,
        ),
        (
            "psy_smooth_trajectory_constrained",
            [
                ctypes.c_double, ctypes.c_double, ctypes.c_double, ctypes.c_double,
                ctypes.c_size_t, ctypes.c_double, ctypes.c_double, ctypes.c_double, ctypes.c_double,
                ctypes.POINTER(_PsyReachabilityCone), ctypes.POINTER(ctypes.c_double), ctypes.c_size_t,
            ],
            ctypes.c_size_t,
        ),
        (
            "psy_step_coherence_ascent",
            [
                ctypes.POINTER(ctypes.c_double), ctypes.POINTER(ctypes.c_double), ctypes.c_size_t,
                ctypes.c_double, ctypes.c_double, ctypes.c_double, ctypes.c_double,
            ],
            ctypes.c_double,
        ),
        ("psy_participation_ratio", [ctypes.POINTER(ctypes.c_double), ctypes.c_size_t], ctypes.c_double),
        (
            "psy_evaluate_swarm_coherence",
            [
                ctypes.POINTER(ctypes.c_double), ctypes.POINTER(ctypes.c_double), ctypes.c_size_t,
                ctypes.POINTER(ctypes.c_double), ctypes.c_size_t, ctypes.POINTER(_PsyCoherenceMetrics),
            ],
            ctypes.c_int32,
        ),
        (
            "psy_nematic_dispersion_step",
            [
                ctypes.POINTER(ctypes.c_double), ctypes.POINTER(ctypes.c_double), ctypes.POINTER(ctypes.c_double),
                ctypes.c_size_t, ctypes.c_double, ctypes.c_double, ctypes.POINTER(ctypes.c_double),
            ],
            ctypes.c_int32,
        ),
        (
            "psy_paired_bootstrap_ci",
            [
                ctypes.POINTER(ctypes.c_double), ctypes.POINTER(ctypes.c_double), ctypes.c_size_t,
                ctypes.c_size_t, ctypes.c_uint64, ctypes.c_double, ctypes.POINTER(_PsyBootstrapCi),
            ],
            ctypes.c_int32,
        ),
        (
            "psy_nystrom_diag0_embed",
            [
                ctypes.POINTER(ctypes.c_double), ctypes.c_size_t, ctypes.c_size_t, ctypes.c_double,
                ctypes.POINTER(ctypes.c_double), ctypes.c_size_t,
            ],
            ctypes.c_int32,
        ),
    ]


def bind_native_math_lib(lib: ctypes.CDLL | None, checked_symbols: set[str]) -> None:
    """Attach the loaded native library handle and verified optional symbol set."""
    global _NATIVE_LIB, _CHECKED_FFI_SYMBOLS
    _NATIVE_LIB = lib
    _CHECKED_FFI_SYMBOLS = checked_symbols


def _clamp_finite(x: float, lo: float, hi: float) -> float:
    if not math.isfinite(x):
        return lo
    return max(lo, min(hi, x))


def _xorshift64(state: int) -> int:
    x = (state & _MASK64) or _DEFAULT_XORSHIFT_SEED
    x = (x ^ ((x << 13) & _MASK64)) & _MASK64
    x = (x ^ (x >> 7)) & _MASK64
    x = (x ^ ((x << 17) & _MASK64)) & _MASK64
    return x


def _py_clamp_reachability_cone(
    pts: list[tuple[float, float, float]],
    max_vel: float,
    max_accel: float,
    dt: float,
    horizon_steps: int = 0,
) -> list[tuple[float, float, float]]:
    if len(pts) < 2 or not math.isfinite(dt) or dt <= 0.0:
        return pts
    check_vel = math.isfinite(max_vel) and max_vel > 0.0
    check_acc = math.isfinite(max_accel) and max_accel > 0.0
    if not check_vel and not check_acc:
        return pts
    eff_dt = max(dt, 1e-6)
    max_dv = max_accel * eff_dt if check_acc else math.inf
    limit = len(pts) if horizon_steps <= 0 else min(len(pts), int(horizon_steps) + 1)

    out = list(pts)
    pvx = 0.0
    pvy = 0.0
    for i in range(1, limit):
        px, py, pt = out[i]
        ppx, ppy, _ = out[i - 1]
        vx = (px - ppx) / eff_dt
        vy = (py - ppy) / eff_dt
        if check_acc:
            dvx = vx - pvx
            dvy = vy - pvy
            dv = math.hypot(dvx, dvy)
            if dv > max_dv and dv > _COHERENCE_EPS:
                s = max_dv / dv
                vx = pvx + dvx * s
                vy = pvy + dvy * s
        if check_vel:
            v = math.hypot(vx, vy)
            if v > max_vel and v > _COHERENCE_EPS:
                s = max_vel / v
                vx *= s
                vy *= s
        out[i] = (ppx + vx * eff_dt, ppy + vy * eff_dt, pt)
        pvx = vx
        pvy = vy
    return out


def _py_kerr_horizon_radius(m: float, a: float) -> float:
    m_pos = float(m) if math.isfinite(m) and m > 0.0 else 0.0
    s = _clamp_finite(float(a), -0.99, 0.99)
    a_eff = s * m_pos
    return m_pos + math.sqrt(max(0.0, m_pos * m_pos - a_eff * a_eff))


def _py_kerr_ergosphere_radius(m: float, a: float, theta: float) -> float:
    m_pos = float(m) if math.isfinite(m) and m > 0.0 else 0.0
    s = _clamp_finite(float(a), -0.99, 0.99)
    a_eff = s * m_pos
    ct = max(-1.0, min(1.0, math.cos(float(theta)))) if math.isfinite(theta) else 0.0
    return m_pos + math.sqrt(max(0.0, m_pos * m_pos - a_eff * a_eff * ct * ct))


def _py_kerr_frame_drag_omega(m: float, a: float, r: float) -> float:
    m_pos = float(m) if math.isfinite(m) and m > 0.0 else 0.0
    r_val = float(r) if math.isfinite(r) and r > 0.0 else 0.0
    s = _clamp_finite(float(a), -0.99, 0.99)
    a_eff = s * m_pos
    delta = r_val * r_val - 2.0 * m_pos * r_val + a_eff * a_eff
    r2_a2 = r_val * r_val + a_eff * a_eff
    denom = r2_a2 * r2_a2 - a_eff * a_eff * delta
    if not math.isfinite(denom) or denom <= _COHERENCE_EPS:
        return 0.0
    return (2.0 * m_pos * a_eff * r_val) / denom


def _py_kerr_laminar_deflect(
    px: float,
    py: float,
    tx: float,
    ty: float,
    bx: float,
    by: float,
    radius: float,
    spin: float,
) -> tuple[float, float]:
    if not math.isfinite(radius) or radius <= 0.0:
        return (float(px), float(py))
    a_ratio = _clamp_finite(float(spin), 0.0, 0.9)
    m = radius / (1.0 + math.sqrt(1.0 - a_ratio * a_ratio))
    r_ergo = 2.0 * m
    dx = px - bx
    dy = py - by
    dist = math.hypot(dx, dy)
    if dist < r_ergo:
        cross = dx * (ty - by) - dy * (tx - bx)
        sign = 1.0 if cross >= 0.0 else -1.0
        tx_dir, ty_dir = (-dy / dist, dx / dist) if dist >= 1e-6 else (0.0, 1.0)
        r_eff = max(dist, radius)
        omega = _py_kerr_frame_drag_omega(m, a_ratio, r_eff)
        omega_h = _py_kerr_frame_drag_omega(radius, a_ratio, radius)
        swirl_frac = max(0.0, min(1.0, omega / omega_h)) if omega_h > 1e-9 else 0.0
        tang = swirl_frac * (r_ergo - radius) * 0.45 * sign
        nx = px + tx_dir * tang
        ny = py + ty_dir * tang
        dx_n = nx - bx
        dy_n = ny - by
        dist_n = math.hypot(dx_n, dy_n)
        if dist_n < radius:
            if dist_n < 1e-6:
                nx = bx + radius
                ny = by
            else:
                s = radius / dist_n
                nx = bx + dx_n * s
                ny = by + dy_n * s
        return (nx, ny)
    return (float(px), float(py))


def kerr_horizon_radius(m: float, a: float, *, force_python: bool = False) -> float:
    """Compute Kerr outer event horizon radius `r_+ = M + sqrt(M^2 - (a*M)^2)`."""
    if _NATIVE_LIB is not None and not force_python and "psy_kerr_horizon_radius" in _CHECKED_FFI_SYMBOLS:
        return float(_NATIVE_LIB.psy_kerr_horizon_radius(float(m), float(a)))
    return _py_kerr_horizon_radius(float(m), float(a))


def kerr_ergosphere_radius(m: float, a: float, theta: float, *, force_python: bool = False) -> float:
    """Compute Kerr outer ergosphere radius `r_E(theta) = M + sqrt(M^2 - (a*M)^2 cos^2(theta))`."""
    if _NATIVE_LIB is not None and not force_python and "psy_kerr_ergosphere_radius" in _CHECKED_FFI_SYMBOLS:
        return float(_NATIVE_LIB.psy_kerr_ergosphere_radius(float(m), float(a), float(theta)))
    return _py_kerr_ergosphere_radius(float(m), float(a), float(theta))


def kerr_frame_drag_omega(m: float, a: float, r: float, *, force_python: bool = False) -> float:
    """Compute Kerr equatorial Boyer-Lindquist frame-dragging angular velocity."""
    if _NATIVE_LIB is not None and not force_python and "psy_kerr_frame_drag_omega" in _CHECKED_FFI_SYMBOLS:
        return float(_NATIVE_LIB.psy_kerr_frame_drag_omega(float(m), float(a), float(r)))
    return _py_kerr_frame_drag_omega(float(m), float(a), float(r))


def kerr_laminar_deflect(
    px: float,
    py: float,
    tx: float,
    ty: float,
    bx: float,
    by: float,
    radius: float,
    spin: float = 0.9,
    *,
    force_python: bool = False,
) -> tuple[float, float]:
    """Tangential laminar deflection around a Kerr ergosphere enforcing `dist >= radius`."""
    if _NATIVE_LIB is not None and not force_python and "psy_kerr_laminar_deflect" in _CHECKED_FFI_SYMBOLS:
        ox = ctypes.c_double(0.0)
        oy = ctypes.c_double(0.0)
        rc = int(
            _NATIVE_LIB.psy_kerr_laminar_deflect(
                float(px), float(py), float(tx), float(ty),
                float(bx), float(by), float(radius), float(spin),
                ctypes.byref(ox), ctypes.byref(oy),
            )
        )
        if rc == 0:
            return (float(ox.value), float(oy.value))
    return _py_kerr_laminar_deflect(
        float(px), float(py), float(tx), float(ty), float(bx), float(by), float(radius), float(spin)
    )


def beltrami_curl_2d(
    x: float,
    y: float,
    lam: float,
    *,
    force_python: bool = False,
) -> tuple[float, float]:
    """Divergence-free 2D Beltrami curl field `(sin(lam*y), sin(lam*x))`."""
    if _NATIVE_LIB is not None and not force_python and "psy_beltrami_curl_2d" in _CHECKED_FFI_SYMBOLS:
        ox = ctypes.c_double(0.0)
        oy = ctypes.c_double(0.0)
        rc = int(
            _NATIVE_LIB.psy_beltrami_curl_2d(float(x), float(y), float(lam), ctypes.byref(ox), ctypes.byref(oy))
        )
        if rc == 0:
            return (float(ox.value), float(oy.value))
    return (math.sin(float(lam) * float(y)), math.sin(float(lam) * float(x)))


def beltrami_abc_3d(
    x: float,
    y: float,
    z: float,
    lam: float,
    *,
    force_python: bool = False,
) -> tuple[float, float, float]:
    """Divergence-free 3D ABC flow satisfying `curl(A) = -lam * A` and `div(A) = 0`.

    Evaluated directly in Python to avoid per-scalar ctypes marshaling overhead;
    matches the bound Rust `psy_beltrami_abc_3d` IEEE-754 formula identically.
    """
    _ = force_python
    fl = float(lam)
    fx, fy, fz = float(x), float(y), float(z)
    return (
        math.sin(fl * fy) + math.cos(fl * fz),
        math.sin(fl * fz) + math.cos(fl * fx),
        math.sin(fl * fx) + math.cos(fl * fy),
    )


def _free_capital_py(
    phases: list[float],
    weights: list[float],
    n: int,
    maint_rate: float,
    coupling: float,
) -> float:
    if n < 2:
        return 0.0
    e_count = n * (n - 1) // 2
    if len(phases) < n or len(weights) < e_count:
        return 0.0
    r = maint_rate if math.isfinite(maint_rate) and maint_rate > 0.0 else 0.0
    cpl = coupling if math.isfinite(coupling) and coupling > 0.0 else 1.0
    total = 0.0
    e_idx = 0
    for i in range(n):
        pi = phases[i]
        for j in range(i + 1, n):
            k_raw = weights[e_idx]
            k = k_raw if math.isfinite(k_raw) and k_raw > _COHERENCE_EPS else _COHERENCE_EPS
            maint = r * (k * math.log(k) - k) if r > 0.0 else 0.0
            total += cpl * k * math.cos(pi - phases[j]) - maint
            e_idx += 1
    return total


def step_coherence_ascent(
    phases: list[float],
    weights: list[float],
    maint_rate: float = 0.1,
    gain: float = 0.1,
    coupling: float = 1.0,
    dt: float = 0.05,
    *,
    force_python: bool = False,
) -> dict[str, object]:
    """Advance S^1 phase-oscillator state along exact free-capital gradient ascent."""
    n = len(phases)
    e_count = n * (n - 1) // 2
    ph = [float(p) for p in phases]
    wt = [float(w) for w in weights]
    if n < 2 or len(wt) < e_count:
        return {
            "backend": "rust_cdylib" if (_NATIVE_LIB is not None and not force_python) else "python_fallback",
            "phases": ph,
            "weights": wt,
            "free_capital": 0.0,
        }

    if _NATIVE_LIB is not None and not force_python and "psy_step_coherence_ascent" in _CHECKED_FFI_SYMBOLS:
        p_arr = (ctypes.c_double * n)(*ph)
        w_arr = (ctypes.c_double * e_count)(*wt[:e_count])
        f_val = float(
            _NATIVE_LIB.psy_step_coherence_ascent(
                p_arr, w_arr, n, float(maint_rate), float(gain), float(coupling), float(dt),
            )
        )
        return {
            "backend": "rust_cdylib",
            "phases": [float(p_arr[i]) for i in range(n)],
            "weights": [float(w_arr[i]) for i in range(e_count)],
            "free_capital": f_val,
        }

    r = float(maint_rate) if math.isfinite(maint_rate) and maint_rate > 0.0 else 0.0
    eta = float(gain) if math.isfinite(gain) and gain > 0.0 else 0.0
    cpl = float(coupling) if math.isfinite(coupling) and coupling > 0.0 else 1.0
    f_before = _free_capital_py(ph, wt, n, r, cpl)
    if not math.isfinite(dt) or dt <= 0.0:
        return {
            "backend": "python_fallback",
            "phases": ph,
            "weights": wt[:e_count],
            "free_capital": f_before,
        }

    g_phi = [0.0] * n
    g_k = [0.0] * e_count
    e_idx = 0
    for i in range(n):
        pi = ph[i]
        for j in range(i + 1, n):
            k = _clamp_finite(wt[e_idx], _COHERENCE_MIN_WEIGHT, _COHERENCE_MAX_WEIGHT)
            diff = pi - ph[j]
            s = math.sin(diff)
            c = math.cos(diff)
            g_phi[i] -= cpl * k * s
            g_phi[j] += cpl * k * s
            g_k[e_idx] = eta * k * (cpl * c - r * math.log(k))
            e_idx += 1

    step = _clamp_finite(float(dt), 0.0, 0.25)
    for _ in range(24):
        trial_p = [ph[i] + step * g_phi[i] for i in range(n)]
        trial_w = [
            _clamp_finite(
                _clamp_finite(wt[e], _COHERENCE_MIN_WEIGHT, _COHERENCE_MAX_WEIGHT) + step * g_k[e],
                _COHERENCE_MIN_WEIGHT,
                _COHERENCE_MAX_WEIGHT,
            )
            for e in range(e_count)
        ]
        f_trial = _free_capital_py(trial_p, trial_w, n, r, cpl)
        if math.isfinite(f_trial) and f_trial >= f_before - _COHERENCE_EPS:
            return {
                "backend": "python_fallback",
                "phases": trial_p,
                "weights": trial_w,
                "free_capital": f_trial,
            }
        step *= 0.5
    return {
        "backend": "python_fallback",
        "phases": ph,
        "weights": wt[:e_count],
        "free_capital": f_before,
    }


def participation_ratio(weights: list[float], *, force_python: bool = False) -> float:
    """Compute participation ratio `(sum w)^2 / sum w^2` (`0.0` when degenerate)."""
    vals = [float(w) for w in weights]
    n = len(vals)
    if n == 0:
        return 0.0
    if _NATIVE_LIB is not None and not force_python and "psy_participation_ratio" in _CHECKED_FFI_SYMBOLS:
        arr = (ctypes.c_double * n)(*vals)
        return float(_NATIVE_LIB.psy_participation_ratio(arr, n))
    s1 = 0.0
    s2 = 0.0
    for w in vals:
        if math.isfinite(w) and w >= 0.0:
            s1 += w
            s2 += w * w
    if not math.isfinite(s1) or not math.isfinite(s2) or s2 <= 1e-18:
        return 0.0
    return (s1 * s1) / s2


def evaluate_swarm_coherence(
    velocities: list[tuple[float, float]],
    weights: list[float] | None = None,
    *,
    force_python: bool = False,
) -> tuple[float, float, bool]:
    """Evaluate weighted swarm heading coherence `(order_param, pr, alert)`."""
    n = len(velocities)
    if n == 0:
        return (0.0, 0.0, False)
    w_list = [float(w) for w in (weights or [])]
    if _NATIVE_LIB is not None and not force_python and "psy_evaluate_swarm_coherence" in _CHECKED_FFI_SYMBOLS:
        vx_arr = (ctypes.c_double * n)(*(float(v[0]) for v in velocities))
        vy_arr = (ctypes.c_double * n)(*(float(v[1]) for v in velocities))
        w_arr = (ctypes.c_double * len(w_list))(*w_list) if w_list else None
        out = _PsyCoherenceMetrics()
        rc = int(
            _NATIVE_LIB.psy_evaluate_swarm_coherence(vx_arr, vy_arr, n, w_arr, len(w_list), ctypes.byref(out))
        )
        if rc == 0:
            return (float(out.order_param), float(out.pr), bool(out.alert != 0))

    eff_w = [
        1.0
        if not w_list
        else (w_list[i] if i < len(w_list) and math.isfinite(w_list[i]) and w_list[i] > 0.0 else 0.0)
        for i in range(n)
    ]
    pr = participation_ratio(eff_w, force_python=True)
    sum_cx = 0.0
    sum_sy = 0.0
    sum_w = 0.0
    for i, (vx, vy) in enumerate(velocities):
        w = eff_w[i]
        fvx, fvy = float(vx), float(vy)
        if w <= 0.0 or not math.isfinite(fvx) or not math.isfinite(fvy):
            continue
        spd = math.hypot(fvx, fvy)
        if spd > _COHERENCE_EPS:
            sum_cx += w * (fvx / spd)
            sum_sy += w * (fvy / spd)
            sum_w += w
    order_param = max(0.0, min(1.0, math.hypot(sum_cx, sum_sy) / sum_w)) if sum_w > _COHERENCE_EPS else 0.0
    alert = n >= 2 and (pr < 1.25 or order_param < 0.25)
    return (order_param, pr, alert)


def _nematic_energy_centered_py(zx: list[float], zy: list[float], gamma_n: float, c_target: float) -> float:
    n = len(zx)
    if n < 2:
        return 0.0
    g00 = g11 = g01 = 0.0
    for i in range(n):
        x, y = zx[i], zy[i]
        g00 += x * x
        g11 += y * y
        g01 += x * y
    tr_g = g00 + g11
    tr_g2 = g00 * g00 + g11 * g11 + 2.0 * g01 * g01
    frob2 = tr_g2 - 2.0 * c_target * tr_g + c_target * c_target * float(n - 1)
    e = (gamma_n / (4.0 * float(n))) * frob2
    return 0.0 if (not math.isfinite(e) or e < 0.0) else e


def nematic_dispersion_step(
    positions: list[tuple[float, float]],
    headings: list[float],
    strength: float = 1.0,
    dt: float = 0.1,
    *,
    min_spread: float | None = None,
    force_python: bool = False,
) -> dict[str, object]:
    """Run one convex nematic spatial dispersion and heading alignment step.

    The short axis widens until it matches the long one. The long axis grows only while its
    RMS spread is below `min_spread` (default: `strength`), so repeated steps settle.
    """
    if min_spread is not None and strength > 0.0 and math.isfinite(min_spread) and min_spread > 0.0:
        # The kernel's smallest spread is `strength`, so pick the length unit that makes them equal.
        unit = min_spread / min(float(strength), 10.0)
        scaled = nematic_dispersion_step(
            [(float(x) / unit, float(y) / unit) for x, y in positions], headings, strength, dt, force_python=force_python
        )
        pts = scaled["positions"]
        scaled["positions"] = [(x * unit, y * unit) for x, y in pts] if isinstance(pts, list) else []
        scaled["energy"] = as_float(scaled["energy"]) * unit**4
        return scaled
    n = min(len(positions), len(headings))
    if n == 0:
        return {
            "backend": "rust_cdylib" if (_NATIVE_LIB is not None and not force_python) else "python_fallback",
            "positions": [],
            "headings": [],
            "energy": 0.0,
        }
    pxs = [float(positions[i][0]) for i in range(n)]
    pys = [float(positions[i][1]) for i in range(n)]
    hs = [float(headings[i]) for i in range(n)]

    if _NATIVE_LIB is not None and not force_python and "psy_nematic_dispersion_step" in _CHECKED_FFI_SYMBOLS:
        px_arr = (ctypes.c_double * n)(*pxs)
        py_arr = (ctypes.c_double * n)(*pys)
        h_arr = (ctypes.c_double * n)(*hs)
        out_e = ctypes.c_double(0.0)
        rc = int(
            _NATIVE_LIB.psy_nematic_dispersion_step(
                px_arr, py_arr, h_arr, n, float(strength), float(dt), ctypes.byref(out_e)
            )
        )
        if rc == 0:
            return {
                "backend": "rust_cdylib",
                "positions": [(float(px_arr[i]), float(py_arr[i])) for i in range(n)],
                "headings": [float(h_arr[i]) for i in range(n)],
                "energy": float(out_e.value),
            }

    if n < 2 or not math.isfinite(strength) or not math.isfinite(dt) or dt <= 0.0:
        return {
            "backend": "python_fallback",
            "positions": list(zip(pxs, pys, strict=True)),
            "headings": hs,
            "energy": 0.0,
        }

    n_f = float(n)
    s = _clamp_finite(float(strength), -10.0, 10.0)
    step_dt = _clamp_finite(float(dt), 0.0, 0.5)

    q_xx = sum(math.cos(2.0 * (h if math.isfinite(h) else 0.0)) for h in hs) / n_f
    q_yy = sum(math.sin(2.0 * (h if math.isfinite(h) else 0.0)) for h in hs) / n_f
    align_rate = _clamp_finite(s * step_dt, -0.5, 0.5)
    out_h = [
        (h if math.isfinite(h) else 0.0)
        + align_rate * (q_yy * math.cos(2.0 * (h if math.isfinite(h) else 0.0)) - q_xx * math.sin(2.0 * (h if math.isfinite(h) else 0.0)))
        for h in hs
    ]

    mx = sum(x if math.isfinite(x) else 0.0 for x in pxs) / n_f
    my = sum(y if math.isfinite(y) else 0.0 for y in pys) / n_f
    zx = [(x if math.isfinite(x) else mx) - mx for x in pxs]
    zy = [(y if math.isfinite(y) else my) - my for y in pys]
    tr_init = sum(zx[i] * zx[i] + zy[i] * zy[i] for i in range(n))

    gamma_n = 1.0
    g00 = sum(x * x for x in zx)
    g11 = sum(y * y for y in zy)
    g01 = sum(zx[i] * zy[i] for i in range(n))
    # Aim both axes at the current long axis. Aiming at the total spread instead would
    # move the target outwards on every step and push the swarm away without limit.
    long_axis = 0.5 * (g00 + g11 + math.hypot(g00 - g11, 2.0 * g01))
    s2 = max(long_axis / n_f, max(s, 1e-6) ** 2)
    c_target = (n_f / gamma_n) * s2

    if tr_init < _COHERENCE_EPS:
        seed_r = math.sqrt(s2) * 1e-3
        for i in range(n):
            ang = float(i) * _GOLDEN_ANGLE
            zx[i] = math.cos(ang) * seed_r
            zy[i] = math.sin(ang) * seed_r

    e_cur = _nematic_energy_centered_py(zx, zy, gamma_n, c_target)
    if s > 0.0:
        g00 = sum(x * x for x in zx)
        g11 = sum(y * y for y in zy)
        g01 = sum(zx[i] * zy[i] for i in range(n))
        tr_g = g00 + g11
        coeff = gamma_n / n_f
        gx = [coeff * (zx[i] * g00 + zy[i] * g01) - s2 * zx[i] for i in range(n)]
        gy = [coeff * (zx[i] * g01 + zy[i] * g11) - s2 * zy[i] for i in range(n)]
        grad_norm2 = sum(gx[i] * gx[i] + gy[i] * gy[i] for i in range(n))
        if math.isfinite(grad_norm2) and grad_norm2 > 1e-24:
            cur_scale = coeff * tr_g + s2 + 1.0
            lr = (step_dt * min(s, 1.0)) / cur_scale
            for _ in range(24):
                tx = [zx[i] - lr * gx[i] for i in range(n)]
                ty = [zy[i] - lr * gy[i] for i in range(n)]
                tmx = sum(tx) / n_f
                tmy = sum(ty) / n_f
                tx = [v - tmx for v in tx]
                ty = [v - tmy for v in ty]
                e_trial = _nematic_energy_centered_py(tx, ty, gamma_n, c_target)
                if math.isfinite(e_trial) and e_trial <= e_cur:
                    zx, zy, e_cur = tx, ty, e_trial
                    break
                lr *= 0.5

    return {
        "backend": "python_fallback",
        "positions": [(mx + zx[i], my + zy[i]) for i in range(n)],
        "headings": out_h,
        "energy": e_cur,
    }


def paired_bootstrap_ci(
    a: list[float],
    b: list[float],
    n_resamples: int = 1000,
    seed: int = 42,
    alpha: float = 0.05,
    *,
    force_python: bool = False,
) -> tuple[float, float, float]:
    """Deterministic xorshift64 paired bootstrap CI returning `(mean_diff, lo, hi)`."""
    n = min(len(a), len(b))
    if n == 0:
        return (0.0, 0.0, 0.0)
    fa = [float(a[i]) for i in range(n)]
    fb = [float(b[i]) for i in range(n)]
    r_cnt = max(0, int(n_resamples))
    u_seed = int(seed) & _MASK64

    if _NATIVE_LIB is not None and not force_python and "psy_paired_bootstrap_ci" in _CHECKED_FFI_SYMBOLS:
        a_arr, b_arr, out = _get_bootstrap_buffers(n)
        for i in range(n):
            a_arr[i] = fa[i]
            b_arr[i] = fb[i]
        rc = int(
            _NATIVE_LIB.psy_paired_bootstrap_ci(
                a_arr, b_arr, n, r_cnt, u_seed, float(alpha), ctypes.byref(out)
            )
        )
        if rc == 0:
            return (float(out.mean_diff), float(out.lo), float(out.hi))

    diffs = [d if math.isfinite(d := fa[i] - fb[i]) else 0.0 for i in range(n)]
    n_f = float(n)
    mean_diff = sum(diffs) / n_f
    if n < 2 or r_cnt == 0:
        return (mean_diff, mean_diff, mean_diff)

    r = min(100_000, r_cnt)
    rng = u_seed if u_seed != 0 else _DEFAULT_XORSHIFT_SEED
    boot_means: list[float] = []
    for _ in range(r):
        acc = 0.0
        for _ in range(n):
            rng = _xorshift64(rng)
            acc += diffs[rng % n]
        boot_means.append(acc / n_f)
    boot_means.sort()
    a_clamped = _clamp_finite(float(alpha), 0.0001, 0.9999)
    last_f = float(r - 1)
    lo_idx = max(0, min(r - 1, math.floor((a_clamped * 0.5) * last_f)))
    hi_idx = max(0, min(r - 1, math.ceil((1.0 - a_clamped * 0.5) * last_f)))
    return (mean_diff, boot_means[lo_idx], boot_means[hi_idx])


def nystrom_diag0_embed(
    gram_rows: list[float],
    n: int,
    dim: int,
    reg: float = _DEFAULT_NYSTROM_RIDGE,
    *,
    force_python: bool = False,
) -> list[float]:
    """Regularized `diag=0` Nystrom spectral embedding of a row-major `n x n` Gram matrix."""
    n_i, d_i = int(n), int(dim)
    if n_i <= 0 or d_i <= 0 or len(gram_rows) < n_i * n_i:
        return []
    g_vals = [float(gram_rows[i]) for i in range(n_i * n_i)]

    if _NATIVE_LIB is not None and not force_python and "psy_nystrom_diag0_embed" in _CHECKED_FFI_SYMBOLS:
        g_arr = (ctypes.c_double * (n_i * n_i))(*g_vals)
        out_len = n_i * d_i
        out_arr = (ctypes.c_double * out_len)()
        rc = int(
            _NATIVE_LIB.psy_nystrom_diag0_embed(g_arr, n_i, d_i, float(reg), out_arr, out_len)
        )
        if rc == 0:
            return [float(out_arr[i]) for i in range(out_len)]

    ridge = float(reg) if math.isfinite(reg) and reg > 0.0 else _DEFAULT_NYSTROM_RIDGE
    cross = [0.0] * (n_i * n_i)
    w = [0.0] * (n_i * n_i)
    for i in range(n_i):
        w[i * n_i + i] = ridge
        for j in range(i + 1, n_i):
            gij = g_vals[i * n_i + j] if math.isfinite(g_vals[i * n_i + j]) else 0.0
            gji = g_vals[j * n_i + i] if math.isfinite(g_vals[j * n_i + i]) else 0.0
            sym = 0.5 * (gij + gji)
            cross[i * n_i + j] = sym
            cross[j * n_i + i] = sym
            w[i * n_i + j] = sym
            w[j * n_i + i] = sym

    v = [0.0] * (n_i * n_i)
    for i in range(n_i):
        v[i * n_i + i] = 1.0

    if n_i > 1:
        for _ in range(32):
            max_off = 0.0
            for p in range(n_i):
                for q in range(p + 1, n_i):
                    apq = w[p * n_i + q]
                    abs_apq = abs(apq)
                    if abs_apq > max_off:
                        max_off = abs_apq
                    if abs_apq <= _COHERENCE_EPS:
                        continue
                    app = w[p * n_i + p]
                    aqq = w[q * n_i + q]
                    tau = (aqq - app) / (2.0 * apq)
                    t_abs = 1.0 / (abs(tau) + math.sqrt(1.0 + tau * tau))
                    t = t_abs if tau >= 0.0 else -t_abs
                    c = 1.0 / math.sqrt(1.0 + t * t)
                    s = t * c

                    w[p * n_i + p] = app - t * apq
                    w[q * n_i + q] = aqq + t * apq
                    w[p * n_i + q] = 0.0
                    w[q * n_i + p] = 0.0

                    for k in range(n_i):
                        if k == p or k == q:
                            continue
                        akp = w[k * n_i + p]
                        akq = w[k * n_i + q]
                        nkp = c * akp - s * akq
                        nkq = s * akp + c * akq
                        w[k * n_i + p] = nkp
                        w[p * n_i + k] = nkp
                        w[k * n_i + q] = nkq
                        w[q * n_i + k] = nkq

                    for k in range(n_i):
                        vkp = v[k * n_i + p]
                        vkq = v[k * n_i + q]
                        v[k * n_i + p] = c * vkp - s * vkq
                        v[k * n_i + q] = s * vkp + c * vkq
            if max_off <= 1e-10:
                break

    order = sorted(
        range(n_i),
        key=lambda idx: (
            -(abs(w[idx * n_i + idx]) if math.isfinite(w[idx * n_i + idx]) else 0.0),
            idx,
        ),
    )
    k_use = min(d_i, n_i)
    inv_sqrt_lam = [
        1.0 / math.sqrt((abs(w[order[c] * n_i + order[c]]) if math.isfinite(w[order[c] * n_i + order[c]]) else 0.0) + ridge)
        for c in range(k_use)
    ]

    out = [0.0] * (n_i * d_i)
    for i in range(n_i):
        norm2 = 0.0
        for c in range(k_use):
            k = order[c]
            acc = sum(cross[i * n_i + j] * v[j * n_i + k] for j in range(n_i))
            val = acc * inv_sqrt_lam[c]
            fv = val if math.isfinite(val) else 0.0
            out[i * d_i + c] = fv
            norm2 += fv * fv
        norm = math.sqrt(norm2)
        if math.isfinite(norm) and norm > _COHERENCE_EPS:
            inv_norm = 1.0 / norm
            for c in range(k_use):
                out[i * d_i + c] *= inv_norm
    return out


def _py_trajectory_hits_bubble(
    fx0: float, fy0: float, fx1: float, fy1: float,
    n: int, fcurv: float, fax: float, fay: float, far: float,
) -> bool:
    """Zero-allocation check for whether an undeflected minimum-jerk curve enters a bubble."""
    if far <= 0.0 or n <= 2:
        return False
    dx = fx1 - fx0
    dy = fy1 - fy0
    dist = math.hypot(dx, dy)
    has_bow = dist > 1e-9 and abs(fcurv) > 1e-12
    perp_x, perp_y = (-dy / dist, dx / dist) if dist > 1e-9 else (0.0, -1.0)
    bow_scale = 4.0 * fcurv * dist
    denom = float(n - 1)
    far_sq = far * far
    for i in range(1, n - 1):
        t = i / denom
        s = t * t * t * (10.0 - 15.0 * t + 6.0 * t * t)
        px = fx0 + dx * s
        py = fy0 + dy * s
        if has_bow:
            bow = s * (1.0 - s) * bow_scale
            px += perp_x * bow
            py += perp_y * bow
        ddx = px - fax
        ddy = py - fay
        if ddx * ddx + ddy * ddy < far_sq:
            return True
    return False


__all__ = [
    "_PsyBootstrapCi",
    "_PsyCoherenceMetrics",
    "_PsyReachabilityCone",
    "_py_clamp_reachability_cone",
    "_py_kerr_laminar_deflect",
    "_py_trajectory_hits_bubble",
    "beltrami_abc_3d",
    "beltrami_curl_2d",
    "bind_native_math_lib",
    "evaluate_swarm_coherence",
    "kerr_ergosphere_radius",
    "kerr_frame_drag_omega",
    "kerr_horizon_radius",
    "kerr_laminar_deflect",
    "nematic_dispersion_step",
    "nystrom_diag0_embed",
    "optional_math_ffi_specs",
    "paired_bootstrap_ci",
    "participation_ratio",
    "step_coherence_ascent",
]
