"""Tests for Kerr ergosphere routing, Beltrami flows, ReachabilityCone, Tier 1+2 coherence,
nematic dispersion, deterministic paired bootstrap CI, and diag=0 Nystrom embedding.
"""

from __future__ import annotations

import math

from psycursis.native_bridge import (
    EXPECTED_ABI_VERSION,
    beltrami_abc_3d,
    beltrami_curl_2d,
    evaluate_swarm_coherence,
    kerr_ergosphere_radius,
    kerr_frame_drag_omega,
    kerr_horizon_radius,
    kerr_laminar_deflect,
    native_status,
    nematic_dispersion_step,
    nystrom_diag0_embed,
    paired_bootstrap_ci,
    participation_ratio,
    plan_swarm_step,
    smooth_trajectory,
    step_coherence_ascent,
)


def _assert_close(a: float, b: float, tol: float = 1e-5) -> None:
    assert abs(a - b) <= tol, f"expected {a} ≈ {b} (|diff|={abs(a - b)} > {tol})"


def test_abi_version_remains_800() -> None:
    st = native_status()
    assert st["native_loaded"] is True
    assert st["backend"] == "rust_cdylib"
    assert st["abi_version"] == 800
    assert EXPECTED_ABI_VERSION == 800


def test_kerr_identities_and_parity() -> None:
    for m, a in [(1.0, 0.0), (1.0, 0.9), (10.0, 0.9), (50.0, -0.5)]:
        rh_rs = kerr_horizon_radius(m, a, force_python=False)
        rh_py = kerr_horizon_radius(m, a, force_python=True)
        _assert_close(rh_rs, rh_py)

        re_eq_rs = kerr_ergosphere_radius(m, a, math.pi * 0.5, force_python=False)
        re_eq_py = kerr_ergosphere_radius(m, a, math.pi * 0.5, force_python=True)
        _assert_close(re_eq_rs, re_eq_py)
        _assert_close(re_eq_rs, 2.0 * m, tol=1e-9)

        re_pole = kerr_ergosphere_radius(m, a, 0.0)
        _assert_close(re_pole, rh_rs, tol=1e-9)

    # Yield Field ~1.39x ratio at a = 0.9
    rh_90 = kerr_horizon_radius(10.0, 0.9)
    re_90 = kerr_ergosphere_radius(10.0, 0.9, math.pi * 0.5)
    assert 1.38 < (re_90 / rh_90) < 1.41

    # Frame dragging omega identities
    _assert_close(kerr_frame_drag_omega(10.0, 0.0, 25.0), 0.0, tol=1e-12)
    om_near = kerr_frame_drag_omega(10.0, 0.9, 15.0, force_python=False)
    om_near_py = kerr_frame_drag_omega(10.0, 0.9, 15.0, force_python=True)
    om_far = kerr_frame_drag_omega(10.0, 0.9, 40.0)
    om_neg = kerr_frame_drag_omega(10.0, -0.9, 15.0)
    _assert_close(om_near, om_near_py)
    assert om_near > om_far > 0.0
    _assert_close(om_neg, -om_near, tol=1e-12)

    # Laminar deflection: hard keep-out & Rust/Python parity & no-op outside ergosphere
    fx_rs, fy_rs = kerr_laminar_deflect(100.0, 100.0, 200.0, 100.0, 100.0, 100.0, 40.0, 0.9, force_python=False)
    fx_py, fy_py = kerr_laminar_deflect(100.0, 100.0, 200.0, 100.0, 100.0, 100.0, 40.0, 0.9, force_python=True)
    _assert_close(fx_rs, fx_py)
    _assert_close(fy_rs, fy_py)
    assert math.hypot(fx_rs - 100.0, fy_rs - 100.0) >= 40.0 - 1e-6

    # Far outside ergosphere => unchanged
    ox, oy = kerr_laminar_deflect(500.0, 500.0, 600.0, 600.0, 100.0, 100.0, 40.0, 0.9)
    _assert_close(ox, 500.0, tol=1e-12)
    _assert_close(oy, 500.0, tol=1e-12)

    # Inactive bubble preserves swarm step
    cursors = [{"x": 100.0, "y": 100.0}]
    targets = [{"x": 100.0, "y": 100.0}]
    res_off = plan_swarm_step(cursors, targets, bubble={"x": 100.0, "y": 100.0, "radius": 40.0, "active": False})
    res_zero = plan_swarm_step(cursors, targets, bubble={"x": 100.0, "y": 100.0, "radius": 0.0, "active": True})
    assert res_off["positions"] == [{"x": 100.0, "y": 100.0}]
    assert res_zero["positions"] == [{"x": 100.0, "y": 100.0}]


def test_beltrami_curl_and_div_identities() -> None:
    eps = 1e-6
    lam = 1.7
    x, y, z = 0.4, -0.7, 1.1

    # 2D parity & zero divergence
    vx_rs, vy_rs = beltrami_curl_2d(x, y, lam, force_python=False)
    vx_py, vy_py = beltrami_curl_2d(x, y, lam, force_python=True)
    _assert_close(vx_rs, vx_py)
    _assert_close(vy_rs, vy_py)
    dvx_dx = (beltrami_curl_2d(x + eps, y, lam)[0] - beltrami_curl_2d(x - eps, y, lam)[0]) / (2.0 * eps)
    dvy_dy = (beltrami_curl_2d(x, y + eps, lam)[1] - beltrami_curl_2d(x, y - eps, lam)[1]) / (2.0 * eps)
    _assert_close(dvx_dx + dvy_dy, 0.0, tol=1e-6)

    # 3D ABC parity, div(A) == 0, curl(A) + lam * A == 0
    ax, ay, az = beltrami_abc_3d(x, y, z, lam, force_python=False)
    ax_p, ay_p, az_p = beltrami_abc_3d(x, y, z, lam, force_python=True)
    _assert_close(ax, ax_p)
    _assert_close(ay, ay_p)
    _assert_close(az, az_p)

    def _d(axis: int) -> tuple[float, float, float]:
        p = [x, y, z]
        m = [x, y, z]
        p[axis] += eps
        m[axis] -= eps
        ap = beltrami_abc_3d(p[0], p[1], p[2], lam)
        am = beltrami_abc_3d(m[0], m[1], m[2], lam)
        inv = 0.5 / eps
        return ((ap[0] - am[0]) * inv, (ap[1] - am[1]) * inv, (ap[2] - am[2]) * inv)

    dx_a, dy_a, dz_a = _d(0), _d(1), _d(2)
    div_a = dx_a[0] + dy_a[1] + dz_a[2]
    curl_x = dy_a[2] - dz_a[1]
    curl_y = dz_a[0] - dx_a[2]
    curl_z = dx_a[1] - dy_a[0]

    _assert_close(div_a, 0.0, tol=1e-6)
    _assert_close(curl_x + lam * ax, 0.0, tol=1e-5)
    _assert_close(curl_y + lam * ay, 0.0, tol=1e-5)
    _assert_close(curl_z + lam * az, 0.0, tol=1e-5)


def test_reachability_cone_clamping_and_parity() -> None:
    cone = {"max_vel": 200.0, "max_accel": 400.0, "dt": 0.05, "horizon_steps": 0}
    rs = smooth_trajectory(0.0, 0.0, 1000.0, 0.0, steps=21, curvature=0.0, reachability_cone=cone, force_python=False)
    py = smooth_trajectory(0.0, 0.0, 1000.0, 0.0, steps=21, curvature=0.0, reachability_cone=cone, force_python=True)
    assert rs["backend"] == "rust_cdylib"
    assert py["backend"] == "python_fallback"
    assert len(rs["waypoints"]) == len(py["waypoints"]) == 21

    prev_vx = prev_vy = 0.0
    dt = cone["dt"]
    for i, (wr, wp) in enumerate(zip(rs["waypoints"], py["waypoints"], strict=True)):
        _assert_close(wr["x"], wp["x"], tol=1e-3)
        _assert_close(wr["y"], wp["y"], tol=1e-3)
        if i > 0:
            vx = (wr["x"] - rs["waypoints"][i - 1]["x"]) / dt
            vy = (wr["y"] - rs["waypoints"][i - 1]["y"]) / dt
            assert math.hypot(vx, vy) <= cone["max_vel"] + 0.5
            assert math.hypot(vx - prev_vx, vy - prev_vy) / dt <= cone["max_accel"] + 2.0
            prev_vx, prev_vy = vx, vy

    # Unconstrained trajectory reaches exact target
    free = smooth_trajectory(0.0, 0.0, 1000.0, 0.0, steps=21, curvature=0.0)
    _assert_close(free["waypoints"][-1]["x"], 1000.0, tol=1e-3)


def test_coherence_ascent_pr_and_swarm_eval() -> None:
    # Participation ratio exact identities
    _assert_close(participation_ratio([], force_python=False), 0.0, tol=1e-12)
    _assert_close(participation_ratio([0.0, 0.0, 0.0], force_python=False), 0.0, tol=1e-12)
    _assert_close(participation_ratio([2.5, 2.5, 2.5, 2.5], force_python=False), 4.0, tol=1e-9)
    _assert_close(participation_ratio([2.5, 2.5, 2.5, 2.5], force_python=True), 4.0, tol=1e-9)
    _assert_close(participation_ratio([7.0, 0.0, 0.0, 0.0], force_python=False), 1.0, tol=1e-9)

    # Coherence ascent monotonicity & parity
    phases = [0.0, 1.1, -0.8, 2.0]
    weights = [1.0, 0.8, 1.2, 0.5, 0.9, 1.1]
    r1_rs = step_coherence_ascent(phases, weights, maint_rate=0.1, gain=0.15, coupling=1.0, dt=0.05, force_python=False)
    r1_py = step_coherence_ascent(phases, weights, maint_rate=0.1, gain=0.15, coupling=1.0, dt=0.05, force_python=True)
    assert r1_rs["backend"] == "rust_cdylib"
    _assert_close(r1_rs["free_capital"], r1_py["free_capital"], tol=1e-8)
    for a, b in zip(r1_rs["phases"], r1_py["phases"], strict=True):
        _assert_close(a, b, tol=1e-8)
    for a, b in zip(r1_rs["weights"], r1_py["weights"], strict=True):
        _assert_close(a, b, tol=1e-8)

    r2_rs = step_coherence_ascent(r1_rs["phases"], r1_rs["weights"], maint_rate=0.1, gain=0.15, coupling=1.0, dt=0.05)
    assert r2_rs["free_capital"] >= r1_rs["free_capital"] - 1e-9

    # Swarm coherence evaluation
    op_rs, pr_rs, alert_rs = evaluate_swarm_coherence(
        [(1.0, 0.0), (2.0, 0.0), (3.0, 0.0), (4.0, 0.0)],
        [1.0, 1.0, 1.0, 1.0],
        force_python=False,
    )
    op_py, pr_py, alert_py = evaluate_swarm_coherence(
        [(1.0, 0.0), (2.0, 0.0), (3.0, 0.0), (4.0, 0.0)],
        [1.0, 1.0, 1.0, 1.0],
        force_python=True,
    )
    _assert_close(op_rs, 1.0, tol=1e-9)
    _assert_close(pr_rs, 4.0, tol=1e-9)
    _assert_close(op_rs, op_py)
    _assert_close(pr_rs, pr_py)
    assert alert_rs is False and alert_py is False

    # Concentrated weights trigger alert
    _, pr_c, alert_c = evaluate_swarm_coherence(
        [(1.0, 0.0), (1.0, 0.0), (1.0, 0.0)],
        [1.0, 0.0, 0.0],
    )
    _assert_close(pr_c, 1.0, tol=1e-9)
    assert alert_c is True

    # Opposing headings trigger alert
    op_o, _, alert_o = evaluate_swarm_coherence([(1.0, 0.0), (-1.0, 0.0)], [1.0, 1.0])
    _assert_close(op_o, 0.0, tol=1e-9)
    assert alert_o is True


def test_nematic_bootstrap_and_nystrom_parity() -> None:
    # Nematic dispersion step: centroid invariant, energy non-increasing, heading alignment
    positions = [(10.0, 20.0), (10.5, 20.1), (9.8, 19.7), (10.2, 20.4)]
    headings = [0.1, 0.4, -0.3, 0.2]
    n_rs = nematic_dispersion_step(positions, headings, strength=1.5, dt=0.1, force_python=False)
    n_py = nematic_dispersion_step(positions, headings, strength=1.5, dt=0.1, force_python=True)
    assert n_rs["backend"] == "rust_cdylib"
    _assert_close(n_rs["energy"], n_py["energy"], tol=1e-8)
    for pr, pp in zip(n_rs["positions"], n_py["positions"], strict=True):
        _assert_close(pr[0], pp[0], tol=1e-8)
        _assert_close(pr[1], pp[1], tol=1e-8)
    for hr, hp in zip(n_rs["headings"], n_py["headings"], strict=True):
        _assert_close(hr, hp, tol=1e-8)

    mx0 = sum(p[0] for p in positions) / len(positions)
    my0 = sum(p[1] for p in positions) / len(positions)
    mx1 = sum(p[0] for p in n_rs["positions"]) / len(positions)
    my1 = sum(p[1] for p in n_rs["positions"]) / len(positions)
    _assert_close(mx0, mx1, tol=1e-9)
    _assert_close(my0, my1, tol=1e-9)

    s0 = math.hypot(sum(math.cos(2 * h) for h in headings), sum(math.sin(2 * h) for h in headings)) / len(headings)
    s1 = math.hypot(sum(math.cos(2 * h) for h in n_rs["headings"]), sum(math.sin(2 * h) for h in n_rs["headings"])) / len(headings)
    assert s1 >= s0 - 1e-9

    # Deterministic paired bootstrap CI
    a = [10.0, 12.0, 11.5, 13.0, 10.5, 14.0]
    b = [7.0, 8.5, 8.0, 9.0, 7.5, 10.0]
    ci_rs1 = paired_bootstrap_ci(a, b, n_resamples=500, seed=12345, alpha=0.05, force_python=False)
    ci_rs2 = paired_bootstrap_ci(a, b, n_resamples=500, seed=12345, alpha=0.05, force_python=False)
    ci_py = paired_bootstrap_ci(a, b, n_resamples=500, seed=12345, alpha=0.05, force_python=True)
    assert ci_rs1 == ci_rs2
    for vr, vp in zip(ci_rs1, ci_py, strict=True):
        _assert_close(vr, vp, tol=1e-9)
    assert ci_rs1[1] > 0.0 and ci_rs1[1] <= ci_rs1[0] <= ci_rs1[2]

    # Nystrom diag=0 embedding: finite, L2-normalized rows, invariant to diagonal entries
    g1 = [
        1.0, 0.8, 0.2, 0.1,
        0.8, 1.0, 0.3, 0.15,
        0.2, 0.3, 1.0, 0.75,
        0.1, 0.15, 0.75, 1.0,
    ]
    g2 = [
        99.0, 0.8, 0.2, 0.1,
        0.8, -5.0, 0.3, 0.15,
        0.2, 0.3, 42.0, 0.75,
        0.1, 0.15, 0.75, 0.0,
    ]
    emb_rs = nystrom_diag0_embed(g1, n=4, dim=2, reg=1e-3, force_python=False)
    emb_py = nystrom_diag0_embed(g1, n=4, dim=2, reg=1e-3, force_python=True)
    emb_d2 = nystrom_diag0_embed(g2, n=4, dim=2, reg=1e-3, force_python=False)
    assert len(emb_rs) == 8
    for vr, vp, vd in zip(emb_rs, emb_py, emb_d2, strict=True):
        assert math.isfinite(vr)
        _assert_close(vr, vp, tol=1e-7)
        _assert_close(vr, vd, tol=1e-12)
    for row in range(4):
        norm = math.hypot(emb_rs[row * 2], emb_rs[row * 2 + 1])
        _assert_close(norm, 1.0, tol=1e-6)
