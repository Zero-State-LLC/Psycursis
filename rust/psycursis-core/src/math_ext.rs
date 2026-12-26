//! Kerr ergosphere laminar routing, Beltrami flows, ReachabilityCone kinematics,
//! Tier 1+2 coherence ascent, participation ratio, nematic dispersion,
//! deterministic paired bootstrap CI, and regularized diag=0 Nystrom embedding.
//!
//! Ported from the Blood reference implementations (`physics.blood`, `coherence.blood`)
//! with panic-free additive C-ABI exports preserving `PSY_ABI_VERSION == 800`.

pub const GOLDEN_ANGLE: f64 = 2.399_963_229_7;
const COHERENCE_EPS: f64 = 1e-12;
const COHERENCE_MIN_WEIGHT: f64 = 1e-9;
const COHERENCE_MAX_WEIGHT: f64 = 1e6;
const DEFAULT_NYSTROM_RIDGE: f64 = 1e-3;
const DEFAULT_XORSHIFT_SEED: u64 = 0x9E37_79B9_7F4A_7C15;

#[inline]
fn clamp_finite(x: f64, lo: f64, hi: f64) -> f64 {
    if !x.is_finite() {
        lo
    } else {
        x.clamp(lo, hi)
    }
}

#[inline]
fn xorshift64(state: u64) -> u64 {
    let mut x = if state == 0 {
        DEFAULT_XORSHIFT_SEED
    } else {
        state
    };
    x ^= x << 13;
    x ^= x >> 7;
    x ^= x << 17;
    x
}

/// C-ABI kinematic reachability constraint applied to smoothed trajectories.
#[repr(C)]
#[derive(Clone, Copy, Debug, Default, PartialEq)]
pub struct ReachabilityCone {
    pub max_vel: f64,
    pub max_accel: f64,
    pub dt: f64,
    pub horizon_steps: u32,
    pub _pad: u32,
}

impl ReachabilityCone {
    pub fn is_active(&self) -> bool {
        self.dt.is_finite()
            && self.dt > 0.0
            && ((self.max_vel.is_finite() && self.max_vel > 0.0)
                || (self.max_accel.is_finite() && self.max_accel > 0.0))
    }

    /// Enforces velocity and acceleration bounds in-place over `pts[1..limit]`.
    pub fn clamp_points(&self, pts: &mut [(f64, f64, f64)]) {
        if pts.len() < 2 || !self.is_active() {
            return;
        }
        let dt = self.dt.max(1e-6);
        let check_vel = self.max_vel.is_finite() && self.max_vel > 0.0;
        let check_acc = self.max_accel.is_finite() && self.max_accel > 0.0;
        let max_dv = if check_acc {
            self.max_accel * dt
        } else {
            f64::INFINITY
        };
        let limit = if self.horizon_steps == 0 {
            pts.len()
        } else {
            (self.horizon_steps as usize)
                .saturating_add(1)
                .min(pts.len())
        };

        let mut pvx = 0.0_f64;
        let mut pvy = 0.0_f64;
        for i in 1..limit {
            let mut vx = (pts[i].0 - pts[i - 1].0) / dt;
            let mut vy = (pts[i].1 - pts[i - 1].1) / dt;

            if check_acc {
                let dvx = vx - pvx;
                let dvy = vy - pvy;
                let dv = (dvx * dvx + dvy * dvy).sqrt();
                if dv > max_dv && dv > COHERENCE_EPS {
                    let s = max_dv / dv;
                    vx = pvx + dvx * s;
                    vy = pvy + dvy * s;
                }
            }

            if check_vel {
                let v = (vx * vx + vy * vy).sqrt();
                if v > self.max_vel && v > COHERENCE_EPS {
                    let s = self.max_vel / v;
                    vx *= s;
                    vy *= s;
                }
            }

            pts[i].0 = pts[i - 1].0 + vx * dt;
            pts[i].1 = pts[i - 1].1 + vy * dt;
            pvx = vx;
            pvy = vy;
        }
    }
}

/// Coupled S^1 phase-oscillator state on a complete undirected graph of `n` nodes.
/// Edge weights are stored in upper-triangular order `(i, j)` with `0 <= i < j < n`.
#[derive(Clone, Debug)]
pub struct CoherenceState {
    pub phases: Vec<f64>,
    pub weights: Vec<f64>,
    pub n: usize,
    pub maint_rate: f64,
    pub eta: f64,
}

/// C-ABI result struct for `psy_evaluate_swarm_coherence`.
#[repr(C)]
#[derive(Clone, Copy, Debug, Default)]
pub struct PsyCoherenceMetrics {
    pub order_param: f64,
    pub pr: f64,
    pub alert: i32,
    pub _pad: i32,
}

/// C-ABI result struct for `psy_paired_bootstrap_ci`.
#[repr(C)]
#[derive(Clone, Copy, Debug, Default)]
pub struct PsyBootstrapCi {
    pub mean_diff: f64,
    pub lo: f64,
    pub hi: f64,
}

// ---------------------------------------------------------------------------
// Kerr spacetime routing & Beltrami divergence-free flows
// ---------------------------------------------------------------------------

/// Kerr outer event horizon radius `r_+ = M + sqrt(M^2 - (a*M)^2)`
/// with dimensionless spin `a` clamped to `[-0.99, 0.99]`.
pub fn kerr_horizon_radius(m: f64, a: f64) -> f64 {
    let m_pos = if m.is_finite() && m > 0.0 { m } else { 0.0 };
    let s = clamp_finite(a, -0.99, 0.99);
    let a_eff = s * m_pos;
    m_pos + (m_pos * m_pos - a_eff * a_eff).max(0.0).sqrt()
}

/// Kerr outer ergosphere (static limit) radius `r_E(theta) = M + sqrt(M^2 - (a*M)^2 cos^2(theta))`.
/// At the equator (`theta = pi/2`), `r_E = 2*M` (Yield Field ratio `r_E / r_+ ≈ 1.39` at `a = 0.9`).
pub fn kerr_ergosphere_radius(m: f64, a: f64, theta: f64) -> f64 {
    let m_pos = if m.is_finite() && m > 0.0 { m } else { 0.0 };
    let s = clamp_finite(a, -0.99, 0.99);
    let a_eff = s * m_pos;
    let ct = if theta.is_finite() {
        theta.cos().clamp(-1.0, 1.0)
    } else {
        0.0
    };
    m_pos + (m_pos * m_pos - a_eff * a_eff * ct * ct).max(0.0).sqrt()
}

/// Kerr Boyer-Lindquist equatorial frame-dragging angular velocity
/// `omega = 2 M a_eff r / ((r^2 + a_eff^2)^2 - a_eff^2 Delta)`.
pub fn kerr_frame_drag_omega(m: f64, a: f64, r: f64) -> f64 {
    let m_pos = if m.is_finite() && m > 0.0 { m } else { 0.0 };
    let r_val = if r.is_finite() && r > 0.0 { r } else { 0.0 };
    let s = clamp_finite(a, -0.99, 0.99);
    let a_eff = s * m_pos;
    let delta = r_val * r_val - 2.0 * m_pos * r_val + a_eff * a_eff;
    let r2_a2 = r_val * r_val + a_eff * a_eff;
    let denom = r2_a2 * r2_a2 - a_eff * a_eff * delta;
    if !denom.is_finite() || denom <= COHERENCE_EPS {
        return 0.0;
    }
    (2.0 * m_pos * a_eff * r_val) / denom
}

/// Smooth tangential laminar deflection around a Kerr ergosphere centered at `(bx, by)`
/// whose event horizon `r_+` equals `radius` exactly, enforcing hard keep-out `dist >= radius`.
#[allow(clippy::too_many_arguments)]
pub fn kerr_laminar_deflect(
    px: f64,
    py: f64,
    tx: f64,
    ty: f64,
    bx: f64,
    by: f64,
    radius: f64,
    spin: f64,
) -> (f64, f64) {
    if !radius.is_finite() || radius <= 0.0 {
        return (px, py);
    }
    let a_ratio = clamp_finite(spin, 0.0, 0.9);
    let m = radius / (1.0 + (1.0 - a_ratio * a_ratio).sqrt());
    let r_ergo = 2.0 * m;
    let dx = px - bx;
    let dy = py - by;
    let dist = (dx * dx + dy * dy).sqrt();
    if dist < r_ergo {
        let cross = dx * (ty - by) - dy * (tx - bx);
        let sign = if cross >= 0.0 { 1.0 } else { -1.0 };
        let (tx_dir, ty_dir) = if dist >= 1e-6 {
            (-dy / dist, dx / dist)
        } else {
            (0.0, 1.0)
        };
        let r_eff = dist.max(radius);
        let omega = kerr_frame_drag_omega(m, a_ratio, r_eff);
        let omega_h = kerr_frame_drag_omega(radius, a_ratio, radius);
        let swirl_frac = if omega_h > 1e-9 {
            (omega / omega_h).clamp(0.0, 1.0)
        } else {
            0.0
        };
        let tang = swirl_frac * (r_ergo - radius) * 0.45 * sign;
        let mut nx = px + tx_dir * tang;
        let mut ny = py + ty_dir * tang;
        let dx_n = nx - bx;
        let dy_n = ny - by;
        let dist_n = (dx_n * dx_n + dy_n * dy_n).sqrt();
        if dist_n < radius {
            if dist_n < 1e-6 {
                nx = bx + radius;
                ny = by;
            } else {
                let s = radius / dist_n;
                nx = bx + dx_n * s;
                ny = by + dy_n * s;
            }
        }
        return (nx, ny);
    }
    (px, py)
}

/// Divergence-free 2D Beltrami curl field for symmetry-breaking swarm lane braiding.
pub fn beltrami_curl_2d(x: f64, y: f64, lam: f64) -> (f64, f64) {
    ((lam * y).sin(), (lam * x).sin())
}

/// Divergence-free 3D Arnold-Beltrami-Childress (ABC) flow (A = B = C = 1).
/// Satisfies `curl(A) = -lam * A` and `div(A) = 0`.
pub fn beltrami_abc_3d(x: f64, y: f64, z: f64, lam: f64) -> (f64, f64, f64) {
    (
        (lam * y).sin() + (lam * z).cos(),
        (lam * z).sin() + (lam * x).cos(),
        (lam * x).sin() + (lam * y).cos(),
    )
}

// ---------------------------------------------------------------------------
// Tier 1+2 Coherence, Participation Ratio, Nematic Dispersion, Bootstrap, Nystrom
// ---------------------------------------------------------------------------

fn free_capital_from_buffers(
    phases: &[f64],
    weights: &[f64],
    n: usize,
    maint_rate: f64,
    coupling: f64,
) -> f64 {
    if n < 2 {
        return 0.0;
    }
    let e_count = n * (n - 1) / 2;
    if phases.len() < n || weights.len() < e_count {
        return 0.0;
    }
    let r = if maint_rate.is_finite() && maint_rate > 0.0 {
        maint_rate
    } else {
        0.0
    };
    let cpl = if coupling.is_finite() && coupling > 0.0 {
        coupling
    } else {
        1.0
    };
    let mut total = 0.0;
    let mut e_idx = 0usize;
    for i in 0..n {
        let pi = phases[i];
        for &pj in &phases[(i + 1)..n] {
            let k_raw = weights[e_idx];
            let k = if k_raw.is_finite() && k_raw > COHERENCE_EPS {
                k_raw
            } else {
                COHERENCE_EPS
            };
            let cos_d = (pi - pj).cos();
            let maint = if r > 0.0 { r * (k * k.ln() - k) } else { 0.0 };
            total += cpl * k * cos_d - maint;
            e_idx += 1;
        }
    }
    total
}

/// Advances `state` along the exact phase gradient and mirror-descent bond gradient
/// with backtracking line search so free coherence capital never decreases.
/// Returns the updated free coherence capital.
pub fn step_coherence_ascent(state: &mut CoherenceState, gain: f64, coupling: f64, dt: f64) -> f64 {
    let n = state.n;
    if n < 2 {
        return 0.0;
    }
    let e_count = n * (n - 1) / 2;
    if state.phases.len() < n || state.weights.len() < e_count {
        return 0.0;
    }
    let r = if state.maint_rate.is_finite() && state.maint_rate > 0.0 {
        state.maint_rate
    } else {
        0.0
    };
    let eta = if gain.is_finite() && gain > 0.0 {
        gain
    } else if state.eta.is_finite() && state.eta > 0.0 {
        state.eta
    } else {
        0.0
    };
    let cpl = if coupling.is_finite() && coupling > 0.0 {
        coupling
    } else {
        1.0
    };

    let f_before = free_capital_from_buffers(&state.phases, &state.weights, n, r, cpl);
    if !dt.is_finite() || dt <= 0.0 {
        return f_before;
    }

    let mut g_phi = vec![0.0_f64; n];
    let mut g_k = vec![0.0_f64; e_count];
    let mut e_idx = 0usize;
    for i in 0..n {
        let pi = state.phases[i];
        for j in (i + 1)..n {
            let k = clamp_finite(
                state.weights[e_idx],
                COHERENCE_MIN_WEIGHT,
                COHERENCE_MAX_WEIGHT,
            );
            let diff = pi - state.phases[j];
            let s = diff.sin();
            let c = diff.cos();
            g_phi[i] -= cpl * k * s;
            g_phi[j] += cpl * k * s;
            g_k[e_idx] = eta * k * (cpl * c - r * k.ln());
            e_idx += 1;
        }
    }

    let mut trial_phases = vec![0.0_f64; n];
    let mut trial_weights = vec![0.0_f64; e_count];
    let mut step = clamp_finite(dt, 0.0, 0.25);

    for _ in 0..24 {
        for i in 0..n {
            trial_phases[i] = state.phases[i] + step * g_phi[i];
        }
        for e in 0..e_count {
            let k_cur = clamp_finite(state.weights[e], COHERENCE_MIN_WEIGHT, COHERENCE_MAX_WEIGHT);
            trial_weights[e] = clamp_finite(
                k_cur + step * g_k[e],
                COHERENCE_MIN_WEIGHT,
                COHERENCE_MAX_WEIGHT,
            );
        }
        let f_trial = free_capital_from_buffers(&trial_phases, &trial_weights, n, r, cpl);
        if f_trial.is_finite() && f_trial >= f_before - COHERENCE_EPS {
            state.phases[..n].copy_from_slice(&trial_phases);
            state.weights[..e_count].copy_from_slice(&trial_weights);
            return f_trial;
        }
        step *= 0.5;
    }
    f_before
}

/// Participation ratio `(sum w)^2 / sum w^2`, returning `0.0` when degenerate or empty.
pub fn participation_ratio(weights: &[f64]) -> f64 {
    if weights.is_empty() {
        return 0.0;
    }
    let mut s1 = 0.0_f64;
    let mut s2 = 0.0_f64;
    for &w in weights {
        if w.is_finite() && w >= 0.0 {
            s1 += w;
            s2 += w * w;
        }
    }
    if !s1.is_finite() || !s2.is_finite() || s2 <= 1e-18 {
        return 0.0;
    }
    (s1 * s1) / s2
}

/// Evaluates weighted swarm heading coherence `(order_param, pr, alert)`.
/// Alerts when `n >= 2` and either participation ratio collapses (`pr < 1.25`)
/// or weighted velocity alignment drops (`order_param < 0.25`).
pub fn evaluate_swarm_coherence(velocities: &[(f64, f64)], weights: &[f64]) -> (f64, f64, bool) {
    let n = velocities.len();
    if n == 0 {
        return (0.0, 0.0, false);
    }
    let eff_w: Vec<f64> = (0..n)
        .map(|i| {
            if weights.is_empty() {
                1.0
            } else if i < weights.len() && weights[i].is_finite() && weights[i] > 0.0 {
                weights[i]
            } else {
                0.0
            }
        })
        .collect();

    let pr = participation_ratio(&eff_w);
    let mut sum_cx = 0.0_f64;
    let mut sum_sy = 0.0_f64;
    let mut sum_w = 0.0_f64;

    for (i, &(vx, vy)) in velocities.iter().enumerate() {
        let w = eff_w[i];
        if w <= 0.0 || !vx.is_finite() || !vy.is_finite() {
            continue;
        }
        let speed = (vx * vx + vy * vy).sqrt();
        if speed > COHERENCE_EPS {
            sum_cx += w * (vx / speed);
            sum_sy += w * (vy / speed);
            sum_w += w;
        }
    }

    let order_param = if sum_w > COHERENCE_EPS {
        ((sum_cx * sum_cx + sum_sy * sum_sy).sqrt() / sum_w).clamp(0.0, 1.0)
    } else {
        0.0
    };
    let alert = n >= 2 && (pr < 1.25 || order_param < 0.25);
    (order_param, pr, alert)
}

fn nematic_energy_centered(zx: &[f64], zy: &[f64], gamma_n: f64, c_target: f64) -> f64 {
    let n = zx.len();
    if n < 2 {
        return 0.0;
    }
    let (mut g00, mut g11, mut g01) = (0.0_f64, 0.0_f64, 0.0_f64);
    for i in 0..n {
        let (x, y) = (zx[i], zy[i]);
        g00 += x * x;
        g11 += y * y;
        g01 += x * y;
    }
    let tr_g = g00 + g11;
    let tr_g2 = g00 * g00 + g11 * g11 + 2.0 * g01 * g01;
    let frob2 = tr_g2 - 2.0 * c_target * tr_g + c_target * c_target * ((n - 1) as f64);
    let e = (gamma_n / (4.0 * n as f64)) * frob2;
    if !e.is_finite() || e < 0.0 {
        0.0
    } else {
        e
    }
}

/// Convex nematic dispersion and double-angle heading alignment step.
/// Keeps centroid strictly invariant and uses backtracking line search so the
/// convex Gram-matrix nematic energy never increases.
/// Widens the short axis until it matches the long one; the long axis itself only
/// grows while it is below `strength` (RMS), so repeated steps settle.
/// Returns `(updated_positions, updated_headings, final_energy)`.
pub fn nematic_dispersion_step(
    positions: &[(f64, f64)],
    headings: &[f64],
    strength: f64,
    dt: f64,
) -> (Vec<(f64, f64)>, Vec<f64>, f64) {
    let n = positions.len().min(headings.len());
    if n == 0 {
        return (Vec::new(), Vec::new(), 0.0);
    }
    if n < 2 || !strength.is_finite() || !dt.is_finite() || dt <= 0.0 {
        return (positions[..n].to_vec(), headings[..n].to_vec(), 0.0);
    }

    let n_f = n as f64;
    let s = strength.clamp(-10.0, 10.0);
    let step_dt = dt.clamp(0.0, 0.5);

    // 1. Nematic double-angle heading alignment (pi-symmetric Q-tensor gradient)
    let mut q_xx = 0.0_f64;
    let mut q_yy = 0.0_f64;
    for &th in &headings[..n] {
        let ang = if th.is_finite() { th } else { 0.0 };
        q_xx += (2.0 * ang).cos();
        q_yy += (2.0 * ang).sin();
    }
    q_xx /= n_f;
    q_yy /= n_f;

    let mut out_headings = Vec::with_capacity(n);
    let align_rate = (s * step_dt).clamp(-0.5, 0.5);
    for &th in &headings[..n] {
        let ang = if th.is_finite() { th } else { 0.0 };
        let grad = q_yy * (2.0 * ang).cos() - q_xx * (2.0 * ang).sin();
        out_headings.push(ang + align_rate * grad);
    }

    // 2. Convex Gram-matrix nematic spatial dispersion (centroid-invariant)
    let (mut mx, mut my) = (0.0_f64, 0.0_f64);
    for &(px, py) in &positions[..n] {
        mx += if px.is_finite() { px } else { 0.0 };
        my += if py.is_finite() { py } else { 0.0 };
    }
    mx /= n_f;
    my /= n_f;

    let mut zx = vec![0.0_f64; n];
    let mut zy = vec![0.0_f64; n];
    let mut tr_init = 0.0_f64;
    for i in 0..n {
        let px = if positions[i].0.is_finite() {
            positions[i].0
        } else {
            mx
        };
        let py = if positions[i].1.is_finite() {
            positions[i].1
        } else {
            my
        };
        zx[i] = px - mx;
        zy[i] = py - my;
        tr_init += zx[i] * zx[i] + zy[i] * zy[i];
    }

    let gamma_n = 1.0_f64;
    let (mut g00, mut g11, mut g01) = (0.0_f64, 0.0_f64, 0.0_f64);
    for i in 0..n {
        g00 += zx[i] * zx[i];
        g11 += zy[i] * zy[i];
        g01 += zx[i] * zy[i];
    }
    // Aim both axes at the current long axis. Aiming at the total spread instead would
    // move the target outwards on every step and push the swarm away without limit.
    let long_axis = 0.5 * (g00 + g11 + (g00 - g11).hypot(2.0 * g01));
    let floor = s.max(1e-6);
    let s2 = (long_axis / n_f).max(floor * floor);
    let c_target = (n_f / gamma_n) * s2;

    if tr_init < COHERENCE_EPS {
        let seed_r = s2.sqrt() * 1e-3;
        for i in 0..n {
            let ang = (i as f64) * GOLDEN_ANGLE;
            zx[i] = ang.cos() * seed_r;
            zy[i] = ang.sin() * seed_r;
        }
    }

    let mut e_cur = nematic_energy_centered(&zx, &zy, gamma_n, c_target);
    if s > 0.0 {
        let (mut g00, mut g11, mut g01) = (0.0_f64, 0.0_f64, 0.0_f64);
        for i in 0..n {
            g00 += zx[i] * zx[i];
            g11 += zy[i] * zy[i];
            g01 += zx[i] * zy[i];
        }
        let tr_g = g00 + g11;
        let coeff = gamma_n / n_f;
        let mut gx = vec![0.0_f64; n];
        let mut gy = vec![0.0_f64; n];
        let mut grad_norm2 = 0.0_f64;
        for i in 0..n {
            let dgx = coeff * (zx[i] * g00 + zy[i] * g01) - s2 * zx[i];
            let dgy = coeff * (zx[i] * g01 + zy[i] * g11) - s2 * zy[i];
            gx[i] = dgx;
            gy[i] = dgy;
            grad_norm2 += dgx * dgx + dgy * dgy;
        }
        if grad_norm2.is_finite() && grad_norm2 > 1e-24 {
            let cur_scale = coeff * tr_g + s2 + 1.0;
            let mut lr = (step_dt * s.min(1.0)) / cur_scale;
            let mut tx = vec![0.0_f64; n];
            let mut ty = vec![0.0_f64; n];
            for _ in 0..24 {
                let (mut tmx, mut tmy) = (0.0_f64, 0.0_f64);
                for i in 0..n {
                    tx[i] = zx[i] - lr * gx[i];
                    ty[i] = zy[i] - lr * gy[i];
                    tmx += tx[i];
                    tmy += ty[i];
                }
                tmx /= n_f;
                tmy /= n_f;
                for i in 0..n {
                    tx[i] -= tmx;
                    ty[i] -= tmy;
                }
                let e_trial = nematic_energy_centered(&tx, &ty, gamma_n, c_target);
                if e_trial.is_finite() && e_trial <= e_cur {
                    zx.copy_from_slice(&tx);
                    zy.copy_from_slice(&ty);
                    e_cur = e_trial;
                    break;
                }
                lr *= 0.5;
            }
        }
    }

    let out_pos = (0..n).map(|i| (mx + zx[i], my + zy[i])).collect();
    (out_pos, out_headings, e_cur)
}

/// Deterministic xorshift64 paired bootstrap confidence interval over `a[i] - b[i]`.
/// Returns `(mean_diff, lo, hi)`.
pub fn paired_bootstrap_ci(
    a: &[f64],
    b: &[f64],
    n_resamples: usize,
    seed: u64,
    alpha: f64,
) -> (f64, f64, f64) {
    let n = a.len().min(b.len());
    if n == 0 {
        return (0.0, 0.0, 0.0);
    }
    let mut diffs = Vec::with_capacity(n);
    let mut sum_diff = 0.0_f64;
    for i in 0..n {
        let d = a[i] - b[i];
        let df = if d.is_finite() { d } else { 0.0 };
        diffs.push(df);
        sum_diff += df;
    }
    let n_f = n as f64;
    let mean_diff = sum_diff / n_f;

    if n < 2 || n_resamples == 0 {
        return (mean_diff, mean_diff, mean_diff);
    }

    let r = n_resamples.min(100_000);
    let mut rng = if seed == 0 {
        DEFAULT_XORSHIFT_SEED
    } else {
        seed
    };
    let mut boot_means = Vec::with_capacity(r);
    for _ in 0..r {
        let mut acc = 0.0_f64;
        for _ in 0..n {
            rng = xorshift64(rng);
            let idx = (rng as usize) % n;
            acc += diffs[idx];
        }
        boot_means.push(acc / n_f);
    }

    boot_means.sort_by(|x, y| x.partial_cmp(y).unwrap_or(std::cmp::Ordering::Equal));
    let a_clamped = clamp_finite(alpha, 0.0001, 0.9999);
    let last_f = (r - 1) as f64;
    let lo_idx = ((a_clamped * 0.5) * last_f).floor().clamp(0.0, last_f) as usize;
    let hi_idx = ((1.0 - a_clamped * 0.5) * last_f).ceil().clamp(0.0, last_f) as usize;
    (mean_diff, boot_means[lo_idx], boot_means[hi_idx])
}

/// Regularized `diag=0` Nystrom spectral embedding of a row-major `n x n` Gram matrix.
/// Zeroes the diagonal of `C` and sets `W_{aa} = reg` before symmetric Jacobi eigendecomposition,
/// embeds `Z = C * V * diag(1 / sqrt(|lambda_k| + reg))`, keeps the top `dim` components by
/// `|lambda_k|`, and L2-normalizes each row. Returns row-major `Vec<f64>` of length `n * dim`.
pub fn nystrom_diag0_embed(gram_rows: &[f64], n: usize, dim: usize, reg: f64) -> Vec<f64> {
    if n == 0 || dim == 0 || gram_rows.len() < n * n {
        return Vec::new();
    }
    let ridge = if reg.is_finite() && reg > 0.0 {
        reg
    } else {
        DEFAULT_NYSTROM_RIDGE
    };

    // Symmetrized cross-kernel C (diag = 0) and landmark kernel W (diag = ridge)
    let mut cross = vec![0.0_f64; n * n];
    let mut w = vec![0.0_f64; n * n];
    for i in 0..n {
        w[i * n + i] = ridge;
        for j in (i + 1)..n {
            let gij = if gram_rows[i * n + j].is_finite() {
                gram_rows[i * n + j]
            } else {
                0.0
            };
            let gji = if gram_rows[j * n + i].is_finite() {
                gram_rows[j * n + i]
            } else {
                0.0
            };
            let sym = 0.5 * (gij + gji);
            cross[i * n + j] = sym;
            cross[j * n + i] = sym;
            w[i * n + j] = sym;
            w[j * n + i] = sym;
        }
    }

    // Eigenvector matrix V (n x n), initialized to identity
    let mut v = vec![0.0_f64; n * n];
    for i in 0..n {
        v[i * n + i] = 1.0;
    }

    // Symmetric Jacobi eigendecomposition matching coherence.blood
    if n > 1 {
        for _ in 0..32 {
            let mut max_off = 0.0_f64;
            for p in 0..n {
                for q in (p + 1)..n {
                    let apq = w[p * n + q];
                    let abs_apq = apq.abs();
                    if abs_apq > max_off {
                        max_off = abs_apq;
                    }
                    if abs_apq <= COHERENCE_EPS {
                        continue;
                    }
                    let app = w[p * n + p];
                    let aqq = w[q * n + q];
                    let tau = (aqq - app) / (2.0 * apq);
                    let t_abs = 1.0 / (tau.abs() + (1.0 + tau * tau).sqrt());
                    let t = if tau >= 0.0 { t_abs } else { -t_abs };
                    let c = 1.0 / (1.0 + t * t).sqrt();
                    let s = t * c;

                    w[p * n + p] = app - t * apq;
                    w[q * n + q] = aqq + t * apq;
                    w[p * n + q] = 0.0;
                    w[q * n + p] = 0.0;

                    for k in 0..n {
                        if k == p || k == q {
                            continue;
                        }
                        let akp = w[k * n + p];
                        let akq = w[k * n + q];
                        let nkp = c * akp - s * akq;
                        let nkq = s * akp + c * akq;
                        w[k * n + p] = nkp;
                        w[p * n + k] = nkp;
                        w[k * n + q] = nkq;
                        w[q * n + k] = nkq;
                    }

                    for k in 0..n {
                        let vkp = v[k * n + p];
                        let vkq = v[k * n + q];
                        v[k * n + p] = c * vkp - s * vkq;
                        v[k * n + q] = s * vkp + c * vkq;
                    }
                }
            }
            if max_off <= 1e-10 {
                break;
            }
        }
    }

    // Order eigenpairs by |lambda_k| descending (deterministic tie-break by index)
    let mut order: Vec<usize> = (0..n).collect();
    order.sort_by(|&ia, &ib| {
        let la = if w[ia * n + ia].is_finite() {
            w[ia * n + ia].abs()
        } else {
            0.0
        };
        let lb = if w[ib * n + ib].is_finite() {
            w[ib * n + ib].abs()
        } else {
            0.0
        };
        lb.partial_cmp(&la)
            .unwrap_or(std::cmp::Ordering::Equal)
            .then_with(|| ia.cmp(&ib))
    });

    let k_use = dim.min(n);
    let mut inv_sqrt_lam = vec![0.0_f64; k_use];
    for c in 0..k_use {
        let k = order[c];
        let lam = w[k * n + k];
        let mag = if lam.is_finite() { lam.abs() } else { 0.0 };
        inv_sqrt_lam[c] = 1.0 / (mag + ridge).sqrt();
    }

    // Embed Z = C * V[:, order[:k_use]] * diag(inv_sqrt_lam) and L2-normalize each row
    let mut out = vec![0.0_f64; n * dim];
    for i in 0..n {
        let mut norm2 = 0.0_f64;
        for c in 0..k_use {
            let k = order[c];
            let mut acc = 0.0_f64;
            for j in 0..n {
                acc += cross[i * n + j] * v[j * n + k];
            }
            let val = acc * inv_sqrt_lam[c];
            let fv = if val.is_finite() { val } else { 0.0 };
            out[i * dim + c] = fv;
            norm2 += fv * fv;
        }
        let norm = norm2.sqrt();
        if norm.is_finite() && norm > COHERENCE_EPS {
            let inv_norm = 1.0 / norm;
            for c in 0..k_use {
                out[i * dim + c] *= inv_norm;
            }
        }
    }
    out
}

// ---------------------------------------------------------------------------
// Additive C-ABI exports (no panics across FFI)
// ---------------------------------------------------------------------------

#[no_mangle]
pub extern "C" fn psy_kerr_horizon_radius(m: f64, a: f64) -> f64 {
    kerr_horizon_radius(m, a)
}

#[no_mangle]
pub extern "C" fn psy_kerr_ergosphere_radius(m: f64, a: f64, theta: f64) -> f64 {
    kerr_ergosphere_radius(m, a, theta)
}

#[no_mangle]
pub extern "C" fn psy_kerr_frame_drag_omega(m: f64, a: f64, r: f64) -> f64 {
    kerr_frame_drag_omega(m, a, r)
}

/// # Safety
/// Caller must ensure `out_x` and `out_y` are valid writable pointers.
#[no_mangle]
#[allow(clippy::too_many_arguments)]
pub unsafe extern "C" fn psy_kerr_laminar_deflect(
    px: f64,
    py: f64,
    tx: f64,
    ty: f64,
    bx: f64,
    by: f64,
    radius: f64,
    spin: f64,
    out_x: *mut f64,
    out_y: *mut f64,
) -> i32 {
    if out_x.is_null() || out_y.is_null() {
        return -1;
    }
    let (fx, fy) = kerr_laminar_deflect(px, py, tx, ty, bx, by, radius, spin);
    *out_x = fx;
    *out_y = fy;
    0
}

/// # Safety
/// Caller must ensure `out_vx` and `out_vy` are valid writable pointers.
#[no_mangle]
pub unsafe extern "C" fn psy_beltrami_curl_2d(
    x: f64,
    y: f64,
    lam: f64,
    out_vx: *mut f64,
    out_vy: *mut f64,
) -> i32 {
    if out_vx.is_null() || out_vy.is_null() {
        return -1;
    }
    let (vx, vy) = beltrami_curl_2d(x, y, lam);
    *out_vx = vx;
    *out_vy = vy;
    0
}

/// # Safety
/// Caller must ensure `out_ax`, `out_ay`, and `out_az` are valid writable pointers.
#[no_mangle]
pub unsafe extern "C" fn psy_beltrami_abc_3d(
    x: f64,
    y: f64,
    z: f64,
    lam: f64,
    out_ax: *mut f64,
    out_ay: *mut f64,
    out_az: *mut f64,
) -> i32 {
    if out_ax.is_null() || out_ay.is_null() || out_az.is_null() {
        return -1;
    }
    let (ax, ay, az) = beltrami_abc_3d(x, y, z, lam);
    *out_ax = ax;
    *out_ay = ay;
    *out_az = az;
    0
}

/// # Safety
/// Caller must ensure `phases_ptr` has `n` elements and `weights_ptr` has `n*(n-1)/2` elements.
#[no_mangle]
pub unsafe extern "C" fn psy_step_coherence_ascent(
    phases_ptr: *mut f64,
    weights_ptr: *mut f64,
    n: usize,
    maint_rate: f64,
    gain: f64,
    coupling: f64,
    dt: f64,
) -> f64 {
    if n < 2 || phases_ptr.is_null() || weights_ptr.is_null() {
        return 0.0;
    }
    let Some(e_count) = n
        .checked_mul(n.saturating_sub(1))
        .map(|v| v / 2)
        .filter(|&v| v <= isize::MAX as usize / std::mem::size_of::<f64>())
    else {
        return 0.0;
    };
    let phases_slice = std::slice::from_raw_parts_mut(phases_ptr, n);
    let weights_slice = std::slice::from_raw_parts_mut(weights_ptr, e_count);
    let mut state = CoherenceState {
        phases: phases_slice.to_vec(),
        weights: weights_slice.to_vec(),
        n,
        maint_rate,
        eta: gain,
    };
    let f_val = step_coherence_ascent(&mut state, gain, coupling, dt);
    phases_slice.copy_from_slice(&state.phases);
    weights_slice.copy_from_slice(&state.weights);
    f_val
}

/// # Safety
/// Caller must ensure `weights_ptr` has `len` readable `f64` elements.
#[no_mangle]
pub unsafe extern "C" fn psy_participation_ratio(weights_ptr: *const f64, len: usize) -> f64 {
    if len == 0 || weights_ptr.is_null() {
        return 0.0;
    }
    let weights = std::slice::from_raw_parts(weights_ptr, len);
    participation_ratio(weights)
}

/// # Safety
/// Caller must ensure `vx_ptr`/`vy_ptr` have `n` elements, `weights_ptr` is null or has `w_len`
/// elements, and `out_ptr` is valid.
#[no_mangle]
pub unsafe extern "C" fn psy_evaluate_swarm_coherence(
    vx_ptr: *const f64,
    vy_ptr: *const f64,
    n: usize,
    weights_ptr: *const f64,
    w_len: usize,
    out_ptr: *mut PsyCoherenceMetrics,
) -> i32 {
    if out_ptr.is_null() {
        return -1;
    }
    if n == 0 || vx_ptr.is_null() || vy_ptr.is_null() {
        *out_ptr = PsyCoherenceMetrics::default();
        return 0;
    }
    let vxs = std::slice::from_raw_parts(vx_ptr, n);
    let vys = std::slice::from_raw_parts(vy_ptr, n);
    let vels: Vec<(f64, f64)> = vxs.iter().copied().zip(vys.iter().copied()).collect();
    let weights = if weights_ptr.is_null() || w_len == 0 {
        &[]
    } else {
        std::slice::from_raw_parts(weights_ptr, w_len)
    };
    let (order_param, pr, alert) = evaluate_swarm_coherence(&vels, weights);
    *out_ptr = PsyCoherenceMetrics {
        order_param,
        pr,
        alert: if alert { 1 } else { 0 },
        _pad: 0,
    };
    0
}

/// # Safety
/// Caller must ensure `px_ptr`, `py_ptr`, `headings_ptr` each have `n` writable `f64` elements.
#[no_mangle]
pub unsafe extern "C" fn psy_nematic_dispersion_step(
    px_ptr: *mut f64,
    py_ptr: *mut f64,
    headings_ptr: *mut f64,
    n: usize,
    strength: f64,
    dt: f64,
    out_energy: *mut f64,
) -> i32 {
    if n == 0 {
        if !out_energy.is_null() && out_energy.is_aligned() {
            *out_energy = 0.0;
        }
        return 0;
    }
    if !crate::platform_ext::ranges_disjoint(px_ptr, n, py_ptr, n)
        || !crate::platform_ext::ranges_disjoint(px_ptr, n, headings_ptr, n)
        || !crate::platform_ext::ranges_disjoint(py_ptr, n, headings_ptr, n)
    {
        return -1;
    }
    if !out_energy.is_null()
        && (!out_energy.is_aligned()
            || !crate::platform_ext::ranges_disjoint(px_ptr, n, out_energy, 1)
            || !crate::platform_ext::ranges_disjoint(py_ptr, n, out_energy, 1)
            || !crate::platform_ext::ranges_disjoint(headings_ptr, n, out_energy, 1))
    {
        return -1;
    }
    let Some(pxs) = crate::platform_ext::slice_from_raw_mut(px_ptr, n) else {
        return -1;
    };
    let Some(pys) = crate::platform_ext::slice_from_raw_mut(py_ptr, n) else {
        return -1;
    };
    let Some(hs) = crate::platform_ext::slice_from_raw_mut(headings_ptr, n) else {
        return -1;
    };
    let pos: Vec<(f64, f64)> = pxs.iter().copied().zip(pys.iter().copied()).collect();
    let (new_pos, new_h, energy) = nematic_dispersion_step(&pos, hs, strength, dt);
    for i in 0..n {
        pxs[i] = new_pos[i].0;
        pys[i] = new_pos[i].1;
        hs[i] = new_h[i];
    }
    if !out_energy.is_null() {
        *out_energy = energy;
    }
    0
}

/// # Safety
/// Caller must ensure `a_ptr`/`b_ptr` have `n` readable elements and `out_ptr` is valid.
#[no_mangle]
pub unsafe extern "C" fn psy_paired_bootstrap_ci(
    a_ptr: *const f64,
    b_ptr: *const f64,
    n: usize,
    n_resamples: usize,
    seed: u64,
    alpha: f64,
    out_ptr: *mut PsyBootstrapCi,
) -> i32 {
    if out_ptr.is_null() {
        return -1;
    }
    if n == 0 || a_ptr.is_null() || b_ptr.is_null() {
        *out_ptr = PsyBootstrapCi::default();
        return 0;
    }
    let a = std::slice::from_raw_parts(a_ptr, n);
    let b = std::slice::from_raw_parts(b_ptr, n);
    let (mean_diff, lo, hi) = paired_bootstrap_ci(a, b, n_resamples, seed, alpha);
    *out_ptr = PsyBootstrapCi { mean_diff, lo, hi };
    0
}

/// # Safety
/// Caller must ensure `gram_ptr` has `n * n` readable elements and `out_ptr` has `n * dim`
/// writable elements.
#[no_mangle]
pub unsafe extern "C" fn psy_nystrom_diag0_embed(
    gram_ptr: *const f64,
    n: usize,
    dim: usize,
    reg: f64,
    out_ptr: *mut f64,
    out_len: usize,
) -> i32 {
    if gram_ptr.is_null() || out_ptr.is_null() || n == 0 || dim == 0 {
        return -1;
    }
    let Some(gram_len) = n.checked_mul(n) else {
        return -1;
    };
    let Some(req_out) = n.checked_mul(dim) else {
        return -1;
    };
    if out_len < req_out {
        return -1;
    }
    let gram = std::slice::from_raw_parts(gram_ptr, gram_len);
    let emb = nystrom_diag0_embed(gram, n, dim, reg);
    if emb.len() != req_out {
        return -1;
    }
    let out = std::slice::from_raw_parts_mut(out_ptr, req_out);
    out.copy_from_slice(&emb);
    0
}
