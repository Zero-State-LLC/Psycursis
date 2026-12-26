//! Psycursis v9.0.0 ("Dual-Polarity Parity") zero-dependency Rust native engine.
//!
//! Exports a stable C ABI (`psy_abi_version() == 800`) loaded by Python `ctypes`:
//! - `psy_plan_swarm_step`: Boids inter-cursor separation + Co-Op Shield deflection + lease clamping
//! - `psy_smooth_trajectory`: Flash & Hogan 5th-order minimum-jerk curved trajectory + Human Bubble avoidance
//! - `psy_frame_diff_hotspots`: System-0 RGB frame-diff motion hotspot detector (BFS connected components)
//! - `psy_template_locate`: System-0 coarse-to-fine normalized SAD template grounder
//! - `psy_layout_overlaps_sweep`: O(n log n) sweep-line spatial rectangle overlap detector
//! - `psy_optical_flow_predict`: Dimension-12 optical-flow velocity & predictive intercept calculator
//! - `psy_render_overlay_rgba`: Software RGBA desktop overlay compositor (arrows + halos + Co-Op Shield)
//! - `psy_ssim_diff`: Perceptual 8×8 windowed luminance SSIM + 64-bit dHash Hamming distance + changed bbox
//! - `psy_roi_delta`: Sub-millisecond ROI MAD & changed-pixel ratio for visual watchers
//! - `psy_png_unfilter_to_rgb`: Native PNG scanline unfiltering (None/Sub/Up/Avg/Paeth) + RGBA->RGB strip
//! - `psy_png_pack_scanlines`: Native PNG scanline packer (prepends filter byte 0 per row)

pub mod json;
pub mod math_ext;
pub mod net_engine;
pub mod platform_ext;
pub mod reflex_ext;
pub mod wasm_vm;

pub use math_ext::*;
pub use platform_ext::*;
pub use reflex_ext::*;
pub use wasm_vm::*;

use std::collections::VecDeque;

pub const PSY_ABI_VERSION: u32 = 800;

/// C-ABI output struct for `psy_ssim_diff`.
#[repr(C)]
#[derive(Clone, Copy, Debug, Default)]
pub struct PsySsimResult {
    pub ssim: f64,
    pub dhash_dist: u32,
    pub bx: u32,
    pub by: u32,
    pub bw: u32,
    pub bh: u32,
    pub _pad: u32,
}

/// C-ABI output struct for `psy_roi_delta`.
#[repr(C)]
#[derive(Clone, Copy, Debug, Default)]
pub struct PsyRoiDeltaResult {
    pub mad: f64,
    pub changed_ratio: f64,
}

/// C-ABI cursor descriptor for `psy_render_overlay_rgba`.
#[repr(C)]
#[derive(Clone, Copy, Debug)]
pub struct PsyOverlayCursor {
    pub x: f64,
    pub y: f64,
    pub r: u8,
    pub g: u8,
    pub b: u8,
    pub is_esc: u8,
    pub _pad: u32,
}

/// C-ABI optical-flow prediction output for `psy_optical_flow_predict`.
#[repr(C)]
#[derive(Clone, Copy, Debug, Default)]
pub struct PsyFlowResult {
    pub cur_x: f64,
    pub cur_y: f64,
    pub vx: f64,
    pub vy: f64,
    pub pred_x: f64,
    pub pred_y: f64,
    pub score: f32,
    pub _pad: u32,
}

/// C-ABI cursor descriptor for `psy_plan_swarm_step`.
#[repr(C)]
#[derive(Clone, Copy, Debug)]
pub struct PsyCursorInput {
    pub x: f64,
    pub y: f64,
    pub tx: f64,
    pub ty: f64,
    pub min_x: f64,
    pub min_y: f64,
    pub max_x: f64,
    pub max_y: f64,
    pub has_lease: i32,
    pub _pad: i32,
}

/// C-ABI hotspot bounding box emitted by `psy_frame_diff_hotspots`.
#[repr(C)]
#[derive(Clone, Copy, Debug, Default)]
pub struct PsyHotspotBox {
    pub x: u32,
    pub y: u32,
    pub w: u32,
    pub h: u32,
    pub score: f32,
    pub _pad: u32,
}

/// C-ABI overlap pair emitted by `psy_layout_overlaps_sweep`.
#[repr(C)]
#[derive(Clone, Copy, Debug, Default)]
pub struct PsyOverlapPair {
    pub a: u32,
    pub b: u32,
}

/// C-ABI rectangle descriptor for `psy_layout_overlaps_sweep`.
#[repr(C)]
#[derive(Clone, Copy, Debug)]
pub struct PsyRect {
    pub x: f64,
    pub y: f64,
    pub w: f64,
    pub h: f64,
}

#[no_mangle]
pub extern "C" fn psy_abi_version() -> u32 {
    PSY_ABI_VERSION
}

/// Safe Rust implementation of Boids separation + attraction + Co-Op Shield + lease clamping.
pub fn plan_swarm_step_slice(
    cursors: &[PsyCursorInput],
    hx: f64,
    hy: f64,
    hr: f64,
    bubble_active: bool,
    repulsion_radius: f64,
    step_fraction: f64,
) -> Vec<(f64, f64)> {
    let n = cursors.len();
    if n == 0 {
        return Vec::new();
    }
    let sf = step_fraction.clamp(0.05, 1.0);
    let rep_r = repulsion_radius.max(1.0);
    let safe_r = hr.max(10.0) + 16.0;

    let mut out = Vec::with_capacity(n);
    for (i, c) in cursors.iter().enumerate() {
        let mut nx = c.x + (c.tx - c.x) * sf;
        let mut ny = c.y + (c.ty - c.y) * sf;

        // Pairwise inverse-distance inter-cursor repulsion (Boids separation)
        let mut rx = 0.0_f64;
        let mut ry = 0.0_f64;
        for (j, o) in cursors.iter().enumerate() {
            if i == j {
                continue;
            }
            let dx = nx - o.x;
            let dy = ny - o.y;
            let dist = (dx * dx + dy * dy).sqrt();
            if dist < rep_r {
                if dist < 1e-3 {
                    let angle = (i as f64) * 2.3999632297; // golden angle tie-breaker
                    rx += angle.cos() * rep_r * 0.5;
                    ry += angle.sin() * rep_r * 0.5;
                } else {
                    let push = ((rep_r - dist) / rep_r) * (rep_r * 0.55);
                    rx += (dx / dist) * push;
                    ry += (dy / dist) * push;
                }
            }
        }
        nx += rx;
        ny += ry;

        // Hard Co-Op Shield personal force-field deflection (Kerr ergosphere laminar routing)
        if bubble_active && hr > 0.0 {
            let (rx, ry) = kerr_laminar_deflect(nx, ny, c.tx, c.ty, hx, hy, safe_r, 0.9);
            nx = rx;
            ny = ry;
        }

        // Lease boundary clamping
        if c.has_lease != 0 {
            let min_x = c.min_x.min(c.max_x);
            let max_x = c.max_x.max(c.min_x);
            let min_y = c.min_y.min(c.max_y);
            let max_y = c.max_y.max(c.min_y);
            nx = nx.clamp(min_x, max_x);
            ny = ny.clamp(min_y, max_y);
        }

        out.push(((nx * 100.0).round() / 100.0, (ny * 100.0).round() / 100.0));
    }
    out
}

/// FFI wrapper for `plan_swarm_step_slice`.
///
/// # Safety
/// Caller must ensure `cursors_ptr` has `count` valid `PsyCursorInput` items,
/// and `out_x` / `out_y` each have space for `count` `f64` values.
#[no_mangle]
#[allow(clippy::too_many_arguments)]
pub unsafe extern "C" fn psy_plan_swarm_step(
    cursors_ptr: *const PsyCursorInput,
    count: usize,
    hx: f64,
    hy: f64,
    hr: f64,
    bubble_active: i32,
    repulsion_radius: f64,
    step_fraction: f64,
    out_x: *mut f64,
    out_y: *mut f64,
) -> usize {
    if count == 0 {
        return 0;
    }
    if !ranges_disjoint(out_x, count, out_y, count)
        || !ranges_disjoint(cursors_ptr, count, out_x, count)
        || !ranges_disjoint(cursors_ptr, count, out_y, count)
    {
        return 0;
    }
    let Some(slice) = slice_from_raw(cursors_ptr, count) else {
        return 0;
    };
    let Some(ox) = slice_from_raw_mut(out_x, count) else {
        return 0;
    };
    let Some(oy) = slice_from_raw_mut(out_y, count) else {
        return 0;
    };
    let results = plan_swarm_step_slice(
        slice,
        hx,
        hy,
        hr,
        bubble_active != 0,
        repulsion_radius,
        step_fraction,
    );
    for (i, (x, y)) in results.into_iter().enumerate() {
        ox[i] = x;
        oy[i] = y;
    }
    count
}

/// Safe Rust System-0 RGB frame-diff motion hotspot detector using grid-cell BFS merging.
pub fn frame_diff_hotspots_vec(
    frame_a: &[u8],
    frame_b: &[u8],
    width: usize,
    height: usize,
    threshold: u8,
    cell_size: usize,
    max_boxes: usize,
) -> Vec<PsyHotspotBox> {
    let needed = width.saturating_mul(height).saturating_mul(3);
    if width == 0
        || height == 0
        || max_boxes == 0
        || frame_a.len() < needed
        || frame_b.len() < needed
    {
        return Vec::new();
    }
    let cs = cell_size.max(4);
    let cols = width.div_ceil(cs);
    let rows = height.div_ceil(cs);
    let grid_len = match cols.checked_mul(rows) {
        Some(v) => v,
        None => return Vec::new(),
    };
    let mut cell_sum = vec![0u64; grid_len];
    let mut cell_hit = vec![0u32; grid_len];
    let thr = threshold as i32;

    for y in 0..height {
        let cy = y / cs;
        let row_off = y * width * 3;
        for x in 0..width {
            let idx = row_off + x * 3;
            let dr = (frame_a[idx] as i32 - frame_b[idx] as i32).abs();
            let dg = (frame_a[idx + 1] as i32 - frame_b[idx + 1] as i32).abs();
            let db = (frame_a[idx + 2] as i32 - frame_b[idx + 2] as i32).abs();
            let max_d = dr.max(dg).max(db);
            if max_d >= thr {
                let ci = cy * cols + (x / cs);
                cell_sum[ci] += max_d as u64;
                cell_hit[ci] += 1;
            }
        }
    }

    let mut visited = vec![false; cols * rows];
    let mut boxes = Vec::new();
    let mut queue = VecDeque::new();

    for sy in 0..rows {
        for sx in 0..cols {
            let start = sy * cols + sx;
            if visited[start] || cell_hit[start] == 0 {
                continue;
            }
            visited[start] = true;
            queue.push_back((sx, sy));
            let (mut min_cx, mut max_cx) = (sx, sx);
            let (mut min_cy, mut max_cy) = (sy, sy);
            let mut total_sum = 0u64;
            let mut total_hit = 0u64;

            while let Some((cx, cy)) = queue.pop_front() {
                let ci = cy * cols + cx;
                total_sum += cell_sum[ci];
                total_hit += cell_hit[ci] as u64;
                min_cx = min_cx.min(cx);
                max_cx = max_cx.max(cx);
                min_cy = min_cy.min(cy);
                max_cy = max_cy.max(cy);

                let ny0 = cy.saturating_sub(1);
                let ny1 = (cy + 1).min(rows - 1);
                let nx0 = cx.saturating_sub(1);
                let nx1 = (cx + 1).min(cols - 1);
                for ny in ny0..=ny1 {
                    for nx in nx0..=nx1 {
                        let ni = ny * cols + nx;
                        if !visited[ni] && cell_hit[ni] > 0 {
                            visited[ni] = true;
                            queue.push_back((nx, ny));
                        }
                    }
                }
            }

            let bx = (min_cx * cs) as u32;
            let by = (min_cy * cs) as u32;
            let bx2 = ((max_cx + 1) * cs).min(width) as u32;
            let by2 = ((max_cy + 1) * cs).min(height) as u32;
            let score = (total_sum as f32 / (total_hit.max(1) as f32 * 255.0)).clamp(0.0, 1.0);
            boxes.push(PsyHotspotBox {
                x: bx,
                y: by,
                w: bx2.saturating_sub(bx),
                h: by2.saturating_sub(by),
                score,
                _pad: 0,
            });
        }
    }

    boxes.sort_by(|a, b| {
        b.score
            .partial_cmp(&a.score)
            .unwrap_or(std::cmp::Ordering::Equal)
    });
    boxes.truncate(max_boxes);
    boxes
}

/// FFI wrapper for `frame_diff_hotspots_vec` with explicit buffer length checks.
///
/// # Safety
/// Caller must ensure `frame_a` has at least `frame_a_len` readable bytes,
/// `frame_b` has at least `frame_b_len` readable bytes, and `out_boxes` has
/// space for `max_boxes` `PsyHotspotBox` structs.
#[no_mangle]
#[allow(clippy::too_many_arguments)]
pub unsafe extern "C" fn psy_frame_diff_hotspots_checked(
    frame_a: *const u8,
    frame_a_len: usize,
    frame_b: *const u8,
    frame_b_len: usize,
    width: usize,
    height: usize,
    threshold: u8,
    cell_size: usize,
    out_boxes: *mut PsyHotspotBox,
    max_boxes: usize,
) -> usize {
    if frame_a.is_null() || frame_b.is_null() || out_boxes.is_null() || max_boxes == 0 {
        return 0;
    }
    let needed = match width.checked_mul(height).and_then(|v| v.checked_mul(3)) {
        Some(v) if v > 0 && v <= isize::MAX as usize => v,
        _ => return 0,
    };
    if frame_a_len < needed || frame_b_len < needed {
        return 0;
    }
    let a = std::slice::from_raw_parts(frame_a, needed);
    let b = std::slice::from_raw_parts(frame_b, needed);
    let found = frame_diff_hotspots_vec(a, b, width, height, threshold, cell_size, max_boxes);
    let out = std::slice::from_raw_parts_mut(out_boxes, max_boxes);
    for (i, item) in found.iter().enumerate() {
        out[i] = *item;
    }
    found.len()
}

/// FFI wrapper for `frame_diff_hotspots_vec`.
///
/// # Safety
/// Caller must ensure `frame_a`/`frame_b` contain at least `width * height * 3` bytes,
/// and `out_boxes` has space for `max_boxes` `PsyHotspotBox` structs.
#[no_mangle]
#[allow(clippy::too_many_arguments)]
pub unsafe extern "C" fn psy_frame_diff_hotspots(
    frame_a: *const u8,
    frame_b: *const u8,
    width: usize,
    height: usize,
    threshold: u8,
    cell_size: usize,
    out_boxes: *mut PsyHotspotBox,
    max_boxes: usize,
) -> usize {
    let len = match width.checked_mul(height).and_then(|v| v.checked_mul(3)) {
        Some(v) if v > 0 => v,
        _ => return 0,
    };
    psy_frame_diff_hotspots_checked(
        frame_a, len, frame_b, len, width, height, threshold, cell_size, out_boxes, max_boxes,
    )
}

/// Coarse-to-fine normalized SAD RGB template matching.
pub fn template_locate_rgb(
    screen: &[u8],
    sw: usize,
    sh: usize,
    template: &[u8],
    tw: usize,
    th: usize,
    stride: usize,
) -> Option<(u32, u32, f32)> {
    let s_need = sw.checked_mul(sh)?.checked_mul(3)?;
    let t_need = tw.checked_mul(th)?.checked_mul(3)?;
    if tw == 0 || th == 0 || tw > sw || th > sh || screen.len() < s_need || template.len() < t_need
    {
        return None;
    }
    let st = stride.max(1);
    let sample_step = if tw * th > 4096 { 2 } else { 1 };

    let calc_sad = |ox: usize, oy: usize, step: usize, abort_above: u64| -> u64 {
        let mut sad = 0u64;
        let mut ty = 0;
        while ty < th {
            let s_row = (oy + ty) * sw * 3;
            let t_row = ty * tw * 3;
            let mut tx = 0;
            while tx < tw {
                let si = s_row + (ox + tx) * 3;
                let ti = t_row + tx * 3;
                sad += (screen[si] as i32 - template[ti] as i32).unsigned_abs() as u64;
                sad += (screen[si + 1] as i32 - template[ti + 1] as i32).unsigned_abs() as u64;
                sad += (screen[si + 2] as i32 - template[ti + 2] as i32).unsigned_abs() as u64;
                tx += step;
            }
            if sad > abort_above {
                return sad;
            }
            ty += step;
        }
        sad
    };

    let max_x = sw - tw;
    let max_y = sh - th;
    let (mut best_x, mut best_y, mut best_sad) = (0usize, 0usize, u64::MAX);

    let mut y = 0;
    while y <= max_y {
        let mut x = 0;
        while x <= max_x {
            let sad = calc_sad(x, y, sample_step, best_sad);
            if sad < best_sad {
                best_sad = sad;
                best_x = x;
                best_y = y;
            }
            x += st;
        }
        y += st;
    }

    // 1-px local refinement window around coarse winner
    let rx0 = best_x.saturating_sub(st);
    let ry0 = best_y.saturating_sub(st);
    let rx1 = (best_x + st).min(max_x);
    let ry1 = (best_y + st).min(max_y);
    let mut exact_sad = u64::MAX;
    let (mut fx, mut fy) = (best_x, best_y);
    for ry in ry0..=ry1 {
        for rx in rx0..=rx1 {
            let sad = calc_sad(rx, ry, 1, exact_sad);
            if sad < exact_sad {
                exact_sad = sad;
                fx = rx;
                fy = ry;
            }
        }
    }

    let denom = (tw * th * 3 * 255) as f64;
    let score = (1.0 - (exact_sad as f64 / denom)).clamp(0.0, 1.0) as f32;
    Some((fx as u32, fy as u32, score))
}

/// FFI wrapper for `template_locate_rgb` with explicit buffer length checks.
///
/// # Safety
/// Caller must ensure `screen` has at least `screen_len` readable bytes,
/// `template` has at least `template_len` readable bytes, and output pointers are valid.
#[no_mangle]
#[allow(clippy::too_many_arguments)]
pub unsafe extern "C" fn psy_template_locate_checked(
    screen: *const u8,
    screen_len: usize,
    sw: usize,
    sh: usize,
    template: *const u8,
    template_len: usize,
    tw: usize,
    th: usize,
    stride: usize,
    out_x: *mut u32,
    out_y: *mut u32,
    out_score: *mut f32,
) -> i32 {
    if screen.is_null()
        || template.is_null()
        || out_x.is_null()
        || out_y.is_null()
        || out_score.is_null()
    {
        return 0;
    }
    let s_len = match sw.checked_mul(sh).and_then(|v| v.checked_mul(3)) {
        Some(v) if v > 0 && v <= isize::MAX as usize => v,
        _ => return 0,
    };
    let t_len = match tw.checked_mul(th).and_then(|v| v.checked_mul(3)) {
        Some(v) if v > 0 && v <= isize::MAX as usize => v,
        _ => return 0,
    };
    if screen_len < s_len || template_len < t_len {
        return 0;
    }
    let s_slice = std::slice::from_raw_parts(screen, s_len);
    let t_slice = std::slice::from_raw_parts(template, t_len);
    match template_locate_rgb(s_slice, sw, sh, t_slice, tw, th, stride) {
        Some((x, y, score)) => {
            *out_x = x;
            *out_y = y;
            *out_score = score;
            1
        }
        None => 0,
    }
}

/// FFI wrapper for `template_locate_rgb`.
///
/// # Safety
/// Caller must ensure buffers match dimensions and output pointers are valid.
#[no_mangle]
#[allow(clippy::too_many_arguments)]
pub unsafe extern "C" fn psy_template_locate(
    screen: *const u8,
    sw: usize,
    sh: usize,
    template: *const u8,
    tw: usize,
    th: usize,
    stride: usize,
    out_x: *mut u32,
    out_y: *mut u32,
    out_score: *mut f32,
) -> i32 {
    let s_len = match sw.checked_mul(sh).and_then(|v| v.checked_mul(3)) {
        Some(v) if v > 0 => v,
        _ => return 0,
    };
    let t_len = match tw.checked_mul(th).and_then(|v| v.checked_mul(3)) {
        Some(v) if v > 0 => v,
        _ => return 0,
    };
    psy_template_locate_checked(
        screen, s_len, sw, sh, template, t_len, tw, th, stride, out_x, out_y, out_score,
    )
}

/// O(n log n) sweep-line rectangle overlap detector.
pub fn layout_overlaps_sweep_vec(
    rects: &[PsyRect],
    min_overlap: f64,
    max_pairs: usize,
) -> (usize, Vec<PsyOverlapPair>) {
    let n = rects.len();
    if n < 2 {
        return (0, Vec::new());
    }
    let mut order: Vec<usize> = (0..n).collect();
    order.sort_by(|&a, &b| {
        rects[a]
            .x
            .partial_cmp(&rects[b].x)
            .unwrap_or(std::cmp::Ordering::Equal)
    });

    let mut total = 0usize;
    let mut pairs = Vec::with_capacity(max_pairs.min(64));
    let min_ov = min_overlap.max(0.0);

    for (pos, &ia) in order.iter().enumerate() {
        let a = &rects[ia];
        let a_right = a.x + a.w;
        let a_bottom = a.y + a.h;
        for &ib in &order[(pos + 1)..n] {
            let b = &rects[ib];
            if b.x >= a_right {
                break; // sweep-line prune
            }
            let ox = a_right.min(b.x + b.w) - a.x.max(b.x);
            let oy = a_bottom.min(b.y + b.h) - a.y.max(b.y);
            if ox > min_ov && oy > min_ov {
                total += 1;
                if pairs.len() < max_pairs {
                    let (lo, hi) = if ia < ib { (ia, ib) } else { (ib, ia) };
                    pairs.push(PsyOverlapPair {
                        a: lo as u32,
                        b: hi as u32,
                    });
                }
            }
        }
    }
    (total, pairs)
}

/// FFI wrapper for `layout_overlaps_sweep_vec`. Returns total overlap count (writes up to `max_pairs`).
///
/// # Safety
/// Caller must ensure `rects_ptr` has `count` items and `out_pairs` has `max_pairs` capacity.
#[no_mangle]
pub unsafe extern "C" fn psy_layout_overlaps_sweep(
    rects_ptr: *const PsyRect,
    count: usize,
    min_overlap: f64,
    out_pairs: *mut PsyOverlapPair,
    max_pairs: usize,
) -> usize {
    if count < 2 || rects_ptr.is_null() {
        return 0;
    }
    let slice = std::slice::from_raw_parts(rects_ptr, count);
    let (total, pairs) = layout_overlaps_sweep_vec(slice, min_overlap, max_pairs);
    if !out_pairs.is_null() && max_pairs > 0 {
        let out = std::slice::from_raw_parts_mut(out_pairs, max_pairs);
        for (i, p) in pairs.iter().enumerate() {
            out[i] = *p;
        }
    }
    total
}

/// Dimension-12 optical-flow patch displacement + predictive future intercept point.
#[allow(clippy::too_many_arguments)]
pub fn optical_flow_predict_rgb(
    frame_a: &[u8],
    frame_b: &[u8],
    width: usize,
    height: usize,
    rx: usize,
    ry: usize,
    rw: usize,
    rh: usize,
    search_radius: usize,
    dt_ms: f64,
    lead_ms: f64,
) -> Option<PsyFlowResult> {
    let needed = width.checked_mul(height)?.checked_mul(3)?;
    if rw == 0
        || rh == 0
        || rx + rw > width
        || ry + rh > height
        || frame_a.len() < needed
        || frame_b.len() < needed
    {
        return None;
    }
    let sr = search_radius.max(1);
    let sx0 = rx.saturating_sub(sr);
    let sy0 = ry.saturating_sub(sr);
    let sx1 = (rx + sr).min(width - rw);
    let sy1 = (ry + sr).min(height - rh);
    let mut best_sad = u64::MAX;
    let (mut best_x, mut best_y) = (rx, ry);

    for cy in sy0..=sy1 {
        for cx in sx0..=sx1 {
            let mut sad = 0u64;
            for py in 0..rh {
                let row_a = ((ry + py) * width + rx) * 3;
                let row_b = ((cy + py) * width + cx) * 3;
                for px in 0..(rw * 3) {
                    sad += (frame_a[row_a + px] as i32 - frame_b[row_b + px] as i32).unsigned_abs()
                        as u64;
                }
                if sad > best_sad {
                    break;
                }
            }
            if sad < best_sad {
                best_sad = sad;
                best_x = cx;
                best_y = cy;
            }
        }
    }

    let dt_s = (dt_ms.max(1.0)) / 1000.0;
    let lead_s = lead_ms / 1000.0;
    let vx = (best_x as f64 - rx as f64) / dt_s;
    let vy = (best_y as f64 - ry as f64) / dt_s;
    let cur_x = best_x as f64 + rw as f64 * 0.5;
    let cur_y = best_y as f64 + rh as f64 * 0.5;
    let pred_x = (cur_x + vx * lead_s).clamp(0.0, width as f64);
    let pred_y = (cur_y + vy * lead_s).clamp(0.0, height as f64);
    let denom = (rw * rh * 3 * 255) as f64;
    let score = (1.0 - best_sad as f64 / denom).clamp(0.0, 1.0) as f32;
    Some(PsyFlowResult {
        cur_x,
        cur_y,
        vx,
        vy,
        pred_x,
        pred_y,
        score,
        _pad: 0,
    })
}

/// FFI wrapper for `optical_flow_predict_rgb` with explicit buffer length checks.
///
/// # Safety
/// Caller must ensure `frame_a` has `frame_a_len` readable bytes, `frame_b` has
/// `frame_b_len` readable bytes, and `out_ptr` is valid.
#[no_mangle]
#[allow(clippy::too_many_arguments)]
pub unsafe extern "C" fn psy_optical_flow_predict_checked(
    frame_a: *const u8,
    frame_a_len: usize,
    frame_b: *const u8,
    frame_b_len: usize,
    width: usize,
    height: usize,
    rx: usize,
    ry: usize,
    rw: usize,
    rh: usize,
    search_radius: usize,
    dt_ms: f64,
    lead_ms: f64,
    out_ptr: *mut PsyFlowResult,
) -> i32 {
    if frame_a.is_null() || frame_b.is_null() || out_ptr.is_null() {
        return 0;
    }
    let len = match width.checked_mul(height).and_then(|v| v.checked_mul(3)) {
        Some(v) if v > 0 && v <= isize::MAX as usize => v,
        _ => return 0,
    };
    if frame_a_len < len || frame_b_len < len {
        return 0;
    }
    let a = std::slice::from_raw_parts(frame_a, len);
    let b = std::slice::from_raw_parts(frame_b, len);
    match optical_flow_predict_rgb(
        a,
        b,
        width,
        height,
        rx,
        ry,
        rw,
        rh,
        search_radius,
        dt_ms,
        lead_ms,
    ) {
        Some(res) => {
            *out_ptr = res;
            1
        }
        None => 0,
    }
}

/// FFI wrapper for `optical_flow_predict_rgb`.
///
/// # Safety
/// Caller must ensure frame buffers match `width * height * 3` and `out_ptr` is valid.
#[no_mangle]
#[allow(clippy::too_many_arguments)]
pub unsafe extern "C" fn psy_optical_flow_predict(
    frame_a: *const u8,
    frame_b: *const u8,
    width: usize,
    height: usize,
    rx: usize,
    ry: usize,
    rw: usize,
    rh: usize,
    search_radius: usize,
    dt_ms: f64,
    lead_ms: f64,
    out_ptr: *mut PsyFlowResult,
) -> i32 {
    let len = match width.checked_mul(height).and_then(|v| v.checked_mul(3)) {
        Some(v) if v > 0 => v,
        _ => return 0,
    };
    psy_optical_flow_predict_checked(
        frame_a,
        len,
        frame_b,
        len,
        width,
        height,
        rx,
        ry,
        rw,
        rh,
        search_radius,
        dt_ms,
        lead_ms,
        out_ptr,
    )
}

/// Software RGBA desktop overlay compositor writing into a caller-supplied buffer.
///
/// Clears `buf[..width * height * 4]` and composites glowing halos, pointer triangles,
/// and the Co-Op Shield directly in-place without allocating a temporary frame buffer.
#[allow(clippy::too_many_arguments)]
pub fn render_overlay_rgba_into(
    width: usize,
    height: usize,
    cursors: &[PsyOverlayCursor],
    hx: f64,
    hy: f64,
    hr: f64,
    bubble_active: bool,
    buf: &mut [u8],
) -> usize {
    let needed = match width.checked_mul(height).and_then(|v| v.checked_mul(4)) {
        Some(v) if v > 0 => v,
        _ => return 0,
    };
    if buf.len() < needed {
        return 0;
    }
    let frame = &mut buf[..needed];
    frame.fill(0);
    let blend_px = |buf: &mut [u8], x: i32, y: i32, r: u8, g: u8, b: u8, a: f32| {
        if x < 0 || y < 0 || x >= width as i32 || y >= height as i32 || a <= 0.005 {
            return;
        }
        let i = ((y as usize) * width + (x as usize)) * 4;
        let sa = a.clamp(0.0, 1.0);
        let da = buf[i + 3] as f32 / 255.0;
        let out_a = sa + da * (1.0 - sa);
        if out_a <= 1e-4 {
            return;
        }
        buf[i] = (((r as f32 * sa) + (buf[i] as f32 * da * (1.0 - sa))) / out_a) as u8;
        buf[i + 1] = (((g as f32 * sa) + (buf[i + 1] as f32 * da * (1.0 - sa))) / out_a) as u8;
        buf[i + 2] = (((b as f32 * sa) + (buf[i + 2] as f32 * da * (1.0 - sa))) / out_a) as u8;
        buf[i + 3] = (out_a * 255.0).clamp(0.0, 255.0) as u8;
    };

    // Dashed Co-Op Shield circle
    if bubble_active && hx.is_finite() && hy.is_finite() && hr.is_finite() && hr > 4.0 {
        let steps = ((hr.min(4096.0) * std::f64::consts::TAU) as i32).clamp(64, 4096);
        for s in 0..steps {
            if (s / 8) % 2 == 1 {
                continue;
            }
            let ang = (s as f64 / steps as f64) * std::f64::consts::TAU;
            let px = (hx + ang.cos() * hr).round() as i32;
            let py = (hy + ang.sin() * hr).round() as i32;
            for oy in -1..=1 {
                for ox in -1..=1 {
                    blend_px(
                        frame,
                        px.saturating_add(ox),
                        py.saturating_add(oy),
                        34,
                        211,
                        238,
                        0.72,
                    );
                }
            }
        }
    }

    // Glowing halo + crisp pointer marker for every cursor
    for c in cursors {
        if !c.x.is_finite() || !c.y.is_finite() {
            continue;
        }
        let (cx, cy) = (c.x.round() as i32, c.y.round() as i32);
        let (cr, cg, cb) = if c.is_esc != 0 {
            (245, 158, 11)
        } else {
            (c.r, c.g, c.b)
        };
        for dy in -18..=18 {
            for dx in -18..=18 {
                let d2 = (dx * dx + dy * dy) as f32;
                if d2 <= 324.0 {
                    let fall = (1.0 - d2.sqrt() / 18.0).powi(2) * 0.45;
                    blend_px(
                        frame,
                        cx.saturating_add(dx),
                        cy.saturating_add(dy),
                        cr,
                        cg,
                        cb,
                        fall,
                    );
                }
            }
        }
        // Stylized filled arrow tip pointing up-left at (cx, cy)
        for dy in 0..16 {
            let max_dx = (dy * 11) / 16;
            for dx in 0..=max_dx {
                let edge = dx == 0 || dx == max_dx || dy == 15;
                if edge {
                    blend_px(
                        frame,
                        cx.saturating_add(dx),
                        cy.saturating_add(dy),
                        248,
                        250,
                        252,
                        0.98,
                    );
                } else {
                    blend_px(
                        frame,
                        cx.saturating_add(dx),
                        cy.saturating_add(dy),
                        cr,
                        cg,
                        cb,
                        0.95,
                    );
                }
            }
        }
    }
    needed
}

/// Software RGBA desktop overlay compositor (glowing halos, pointer triangles, Co-Op Shield).
pub fn render_overlay_rgba(
    width: usize,
    height: usize,
    cursors: &[PsyOverlayCursor],
    hx: f64,
    hy: f64,
    hr: f64,
    bubble_active: bool,
) -> Vec<u8> {
    let needed = width.saturating_mul(height).saturating_mul(4);
    let mut buf = vec![0u8; needed];
    if width == 0 || height == 0 {
        return buf;
    }
    render_overlay_rgba_into(width, height, cursors, hx, hy, hr, bubble_active, &mut buf);
    buf
}

/// FFI wrapper for `render_overlay_rgba` with explicit output buffer length check.
///
/// # Safety
/// Caller must ensure `out_rgba` has `out_rgba_len` writable bytes and `cursors_ptr` has `count` items.
#[no_mangle]
#[allow(clippy::too_many_arguments)]
pub unsafe extern "C" fn psy_render_overlay_rgba_checked(
    width: usize,
    height: usize,
    cursors_ptr: *const PsyOverlayCursor,
    count: usize,
    hx: f64,
    hy: f64,
    hr: f64,
    bubble_active: i32,
    out_rgba: *mut u8,
    out_rgba_len: usize,
) -> usize {
    if out_rgba.is_null() || width == 0 || height == 0 {
        return 0;
    }
    let needed = match width.checked_mul(height).and_then(|v| v.checked_mul(4)) {
        Some(v) if v > 0 && v <= isize::MAX as usize => v,
        _ => return 0,
    };
    if out_rgba_len < needed {
        return 0;
    }
    let slice = if cursors_ptr.is_null() || count == 0 {
        &[]
    } else {
        std::slice::from_raw_parts(cursors_ptr, count)
    };
    let out = std::slice::from_raw_parts_mut(out_rgba, needed);
    render_overlay_rgba_into(width, height, slice, hx, hy, hr, bubble_active != 0, out)
}

/// FFI wrapper for `render_overlay_rgba`.
///
/// # Safety
/// Caller must ensure `out_rgba` has `width * height * 4` bytes and `cursors_ptr` has `count` items.
#[no_mangle]
#[allow(clippy::too_many_arguments)]
pub unsafe extern "C" fn psy_render_overlay_rgba(
    width: usize,
    height: usize,
    cursors_ptr: *const PsyOverlayCursor,
    count: usize,
    hx: f64,
    hy: f64,
    hr: f64,
    bubble_active: i32,
    out_rgba: *mut u8,
) -> usize {
    let needed = match width.checked_mul(height).and_then(|v| v.checked_mul(4)) {
        Some(v) if v > 0 => v,
        _ => return 0,
    };
    psy_render_overlay_rgba_checked(
        width,
        height,
        cursors_ptr,
        count,
        hx,
        hy,
        hr,
        bubble_active,
        out_rgba,
        needed,
    )
}

#[inline]
fn rgb_luma(rgb: &[u8], idx: usize) -> f64 {
    0.299 * (rgb[idx] as f64) + 0.587 * (rgb[idx + 1] as f64) + 0.114 * (rgb[idx + 2] as f64)
}

/// 64-bit gradient difference hash (dHash) over 9×8 bilinearly sampled luminance grid.
fn dhash64_rgb(rgb: &[u8], w: usize, h: usize) -> u64 {
    let needed = match w.checked_mul(h).and_then(|v| v.checked_mul(3)) {
        Some(v) if v > 0 => v,
        _ => return 0,
    };
    if rgb.len() < needed {
        return 0;
    }
    let mut grid = [0f64; 9 * 8];
    for gy in 0..8 {
        let sy = (gy * h) / 8;
        for gx in 0..9 {
            let sx = ((gx * w) / 9).min(w - 1);
            let idx = (sy * w + sx) * 3;
            grid[gy * 9 + gx] = rgb_luma(rgb, idx);
        }
    }
    let mut bits = 0u64;
    let mut bit_idx = 0u32;
    for gy in 0..8 {
        for gx in 0..8 {
            if grid[gy * 9 + gx] > grid[gy * 9 + gx + 1] {
                bits |= 1u64 << bit_idx;
            }
            bit_idx += 1;
        }
    }
    bits
}

/// Pure-Rust 8×8 windowed luminance SSIM + 64-bit dHash Hamming distance + changed block bbox.
pub fn ssim_diff_rgb(a: &[u8], b: &[u8], w: usize, h: usize) -> PsySsimResult {
    let need = w.saturating_mul(h).saturating_mul(3);
    if w == 0 || h == 0 || a.len() < need || b.len() < need {
        return PsySsimResult::default();
    }
    let c1 = (0.01f64 * 255.0).powi(2);
    let c2 = (0.03f64 * 255.0).powi(2);
    let bw = 8usize.min(w);
    let bh = 8usize.min(h);
    let mut ssim_sum = 0.0f64;
    let mut blocks = 0usize;
    let mut min_x = w;
    let mut min_y = h;
    let mut max_x = 0usize;
    let mut max_y = 0usize;
    let mut any_changed = false;

    let mut y0 = 0usize;
    while y0 < h {
        let y1 = (y0 + bh).min(h);
        let mut x0 = 0usize;
        while x0 < w {
            let x1 = (x0 + bw).min(w);
            let mut n = 0.0f64;
            let mut sum_a = 0.0f64;
            let mut sum_b = 0.0f64;
            for y in y0..y1 {
                for x in x0..x1 {
                    let idx = (y * w + x) * 3;
                    sum_a += rgb_luma(a, idx);
                    sum_b += rgb_luma(b, idx);
                    n += 1.0;
                }
            }
            let mu_a = sum_a / n;
            let mu_b = sum_b / n;
            let mut var_a = 0.0f64;
            let mut var_b = 0.0f64;
            let mut cov = 0.0f64;
            for y in y0..y1 {
                for x in x0..x1 {
                    let idx = (y * w + x) * 3;
                    let da = rgb_luma(a, idx) - mu_a;
                    let db = rgb_luma(b, idx) - mu_b;
                    var_a += da * da;
                    var_b += db * db;
                    cov += da * db;
                }
            }
            let denom = (n - 1.0).max(1.0);
            var_a /= denom;
            var_b /= denom;
            cov /= denom;
            let num = (2.0 * mu_a * mu_b + c1) * (2.0 * cov + c2);
            let den = (mu_a * mu_a + mu_b * mu_b + c1) * (var_a + var_b + c2);
            let s = (num / den).clamp(0.0, 1.0);
            ssim_sum += s;
            blocks += 1;
            if s < 0.985 {
                any_changed = true;
                min_x = min_x.min(x0);
                min_y = min_y.min(y0);
                max_x = max_x.max(x1);
                max_y = max_y.max(y1);
            }
            x0 += bw;
        }
        y0 += bh;
    }

    let ha = dhash64_rgb(a, w, h);
    let hb = dhash64_rgb(b, w, h);
    PsySsimResult {
        ssim: if blocks > 0 {
            ssim_sum / (blocks as f64)
        } else {
            1.0
        },
        dhash_dist: (ha ^ hb).count_ones(),
        bx: if any_changed { min_x as u32 } else { 0 },
        by: if any_changed { min_y as u32 } else { 0 },
        bw: if any_changed {
            (max_x - min_x) as u32
        } else {
            0
        },
        bh: if any_changed {
            (max_y - min_y) as u32
        } else {
            0
        },
        _pad: 0,
    }
}

/// Fast ROI mean absolute difference and changed-pixel ratio for visual watchers.
#[allow(clippy::too_many_arguments)]
pub fn roi_delta_rgb(
    a: &[u8],
    b: &[u8],
    w: usize,
    h: usize,
    rx: usize,
    ry: usize,
    rw: usize,
    rh: usize,
) -> PsyRoiDeltaResult {
    let need = w.saturating_mul(h).saturating_mul(3);
    if w == 0 || h == 0 || a.len() < need || b.len() < need {
        return PsyRoiDeltaResult::default();
    }
    let x0 = rx.min(w);
    let y0 = ry.min(h);
    let x1 = rx.saturating_add(rw).min(w);
    let y1 = ry.saturating_add(rh).min(h);
    if x1 <= x0 || y1 <= y0 {
        return PsyRoiDeltaResult::default();
    }
    let mut sum = 0.0f64;
    let mut changed = 0usize;
    let mut total = 0usize;
    for y in y0..y1 {
        for x in x0..x1 {
            let idx = (y * w + x) * 3;
            let dr = (a[idx] as i32 - b[idx] as i32).abs();
            let dg = (a[idx + 1] as i32 - b[idx + 1] as i32).abs();
            let db = (a[idx + 2] as i32 - b[idx + 2] as i32).abs();
            let px_d = (dr + dg + db) as f64 / (3.0 * 255.0);
            sum += px_d;
            if px_d >= (12.0 / 255.0) {
                changed += 1;
            }
            total += 1;
        }
    }
    if total == 0 {
        return PsyRoiDeltaResult::default();
    }
    PsyRoiDeltaResult {
        mad: sum / (total as f64),
        changed_ratio: (changed as f64) / (total as f64),
    }
}

/// FFI wrapper for `ssim_diff_rgb` with explicit buffer length checks.
///
/// # Safety
/// Caller must ensure `a_ptr` has `a_len` readable bytes, `b_ptr` has `b_len` readable bytes,
/// and `out_ptr` is valid.
#[no_mangle]
pub unsafe extern "C" fn psy_ssim_diff_checked(
    a_ptr: *const u8,
    a_len: usize,
    b_ptr: *const u8,
    b_len: usize,
    w: u32,
    h: u32,
    out_ptr: *mut PsySsimResult,
) -> i32 {
    if a_ptr.is_null() || b_ptr.is_null() || out_ptr.is_null() {
        return -1;
    }
    let needed = match (w as usize)
        .checked_mul(h as usize)
        .and_then(|v| v.checked_mul(3))
    {
        Some(v) if v > 0 && v <= isize::MAX as usize => v,
        _ => return -1,
    };
    if a_len < needed || b_len < needed {
        return -1;
    }
    let a = std::slice::from_raw_parts(a_ptr, needed);
    let b = std::slice::from_raw_parts(b_ptr, needed);
    *out_ptr = ssim_diff_rgb(a, b, w as usize, h as usize);
    0
}

/// FFI wrapper for `ssim_diff_rgb`.
///
/// # Safety
/// Caller must ensure `a_ptr`/`b_ptr` have `w * h * 3` readable bytes and `out_ptr` is valid.
#[no_mangle]
pub unsafe extern "C" fn psy_ssim_diff(
    a_ptr: *const u8,
    b_ptr: *const u8,
    w: u32,
    h: u32,
    out_ptr: *mut PsySsimResult,
) -> i32 {
    let needed = match (w as usize)
        .checked_mul(h as usize)
        .and_then(|v| v.checked_mul(3))
    {
        Some(v) if v > 0 => v,
        _ => return -1,
    };
    psy_ssim_diff_checked(a_ptr, needed, b_ptr, needed, w, h, out_ptr)
}

/// FFI wrapper for `roi_delta_rgb` with explicit buffer length checks.
///
/// # Safety
/// Caller must ensure `a_ptr` has `a_len` readable bytes, `b_ptr` has `b_len` readable bytes,
/// and `out_ptr` is valid.
#[no_mangle]
#[allow(clippy::too_many_arguments)]
pub unsafe extern "C" fn psy_roi_delta_checked(
    a_ptr: *const u8,
    a_len: usize,
    b_ptr: *const u8,
    b_len: usize,
    w: u32,
    h: u32,
    rx: u32,
    ry: u32,
    rw: u32,
    rh: u32,
    out_ptr: *mut PsyRoiDeltaResult,
) -> i32 {
    if a_ptr.is_null() || b_ptr.is_null() || out_ptr.is_null() {
        return -1;
    }
    let needed = match (w as usize)
        .checked_mul(h as usize)
        .and_then(|v| v.checked_mul(3))
    {
        Some(v) if v > 0 && v <= isize::MAX as usize => v,
        _ => return -1,
    };
    if a_len < needed || b_len < needed {
        return -1;
    }
    let a = std::slice::from_raw_parts(a_ptr, needed);
    let b = std::slice::from_raw_parts(b_ptr, needed);
    *out_ptr = roi_delta_rgb(
        a,
        b,
        w as usize,
        h as usize,
        rx as usize,
        ry as usize,
        rw as usize,
        rh as usize,
    );
    0
}

/// FFI wrapper for `roi_delta_rgb`.
///
/// # Safety
/// Caller must ensure `a_ptr`/`b_ptr` have `w * h * 3` readable bytes and `out_ptr` is valid.
#[no_mangle]
#[allow(clippy::too_many_arguments)]
pub unsafe extern "C" fn psy_roi_delta(
    a_ptr: *const u8,
    b_ptr: *const u8,
    w: u32,
    h: u32,
    rx: u32,
    ry: u32,
    rw: u32,
    rh: u32,
    out_ptr: *mut PsyRoiDeltaResult,
) -> i32 {
    let needed = match (w as usize)
        .checked_mul(h as usize)
        .and_then(|v| v.checked_mul(3))
    {
        Some(v) if v > 0 => v,
        _ => return -1,
    };
    psy_roi_delta_checked(a_ptr, needed, b_ptr, needed, w, h, rx, ry, rw, rh, out_ptr)
}

/// Flash & Hogan 5th-order minimum-jerk curved trajectory with optional Co-Op Human Bubble
/// Kerr laminar deflection and optional `ReachabilityCone` velocity/acceleration bounds.
#[allow(clippy::too_many_arguments)]
pub fn smooth_trajectory_vec_constrained(
    x0: f64,
    y0: f64,
    x1: f64,
    y1: f64,
    steps: usize,
    curvature: f64,
    avoid_x: f64,
    avoid_y: f64,
    avoid_radius: f64,
    cone: Option<&ReachabilityCone>,
) -> Vec<(f64, f64, f64)> {
    let n = steps.clamp(2, 512);
    let dx = x1 - x0;
    let dy = y1 - y0;
    let dist = (dx * dx + dy * dy).sqrt();
    let (perp_x, perp_y) = if dist > 1e-9 {
        (-dy / dist, dx / dist)
    } else {
        (0.0, -1.0)
    };
    let mut out = Vec::with_capacity(n);
    for i in 0..n {
        let t = (i as f64) / ((n - 1) as f64);
        let s = t * t * t * (10.0 - 15.0 * t + 6.0 * t * t);
        let mut px = x0 + dx * s;
        let mut py = y0 + dy * s;
        if dist > 1e-9 && curvature.abs() > 1e-12 {
            let bow = 4.0 * s * (1.0 - s) * curvature * dist;
            px += perp_x * bow;
            py += perp_y * bow;
        }
        if avoid_radius > 0.0 && i > 0 && i + 1 < n {
            let clear_r = avoid_radius + 1.5;
            let (rx, ry) = kerr_laminar_deflect(px, py, x1, y1, avoid_x, avoid_y, clear_r, 0.9);
            px = rx;
            py = ry;
            let vx = px - avoid_x;
            let vy = py - avoid_y;
            let d = (vx * vx + vy * vy).sqrt();
            if d < clear_r {
                let (nx, ny) = if d > 1e-6 {
                    (vx / d, vy / d)
                } else {
                    (perp_x, perp_y)
                };
                px = avoid_x + nx * clear_r;
                py = avoid_y + ny * clear_r;
            }
        }
        out.push((px, py, t));
    }
    if let Some(c) = cone {
        c.clamp_points(&mut out);
    }
    out
}

/// Flash & Hogan 5th-order minimum-jerk curved trajectory with optional Co-Op Human Bubble deflection.
#[allow(clippy::too_many_arguments)]
pub fn smooth_trajectory_vec(
    x0: f64,
    y0: f64,
    x1: f64,
    y1: f64,
    steps: usize,
    curvature: f64,
    avoid_x: f64,
    avoid_y: f64,
    avoid_radius: f64,
) -> Vec<(f64, f64, f64)> {
    smooth_trajectory_vec_constrained(
        x0,
        y0,
        x1,
        y1,
        steps,
        curvature,
        avoid_x,
        avoid_y,
        avoid_radius,
        None,
    )
}

/// Additive FFI wrapper for `smooth_trajectory_vec_constrained`.
///
/// # Safety
/// Caller must ensure `cone_ptr` is null or valid, and `out_xyt` has space for `out_cap * 3` `f64` values.
#[no_mangle]
#[allow(clippy::too_many_arguments)]
pub unsafe extern "C" fn psy_smooth_trajectory_constrained(
    x0: f64,
    y0: f64,
    x1: f64,
    y1: f64,
    steps: usize,
    curvature: f64,
    avoid_x: f64,
    avoid_y: f64,
    avoid_radius: f64,
    cone_ptr: *const ReachabilityCone,
    out_xyt: *mut f64,
    out_cap: usize,
) -> usize {
    if out_xyt.is_null() || out_cap == 0 {
        return 0;
    }
    let cone = if cone_ptr.is_null() {
        None
    } else {
        Some(&*cone_ptr)
    };
    let pts = smooth_trajectory_vec_constrained(
        x0,
        y0,
        x1,
        y1,
        steps,
        curvature,
        avoid_x,
        avoid_y,
        avoid_radius,
        cone,
    );
    let count = pts.len().min(out_cap);
    let dst = std::slice::from_raw_parts_mut(out_xyt, count * 3);
    for (i, &(x, y, t)) in pts.iter().take(count).enumerate() {
        let base = i * 3;
        dst[base] = x;
        dst[base + 1] = y;
        dst[base + 2] = t;
    }
    count
}

/// FFI wrapper for `smooth_trajectory_vec`.
///
/// # Safety
/// Caller must ensure `out_xyt` has space for at least `out_cap * 3` `f64` values.
#[no_mangle]
#[allow(clippy::too_many_arguments)]
pub unsafe extern "C" fn psy_smooth_trajectory(
    x0: f64,
    y0: f64,
    x1: f64,
    y1: f64,
    steps: usize,
    curvature: f64,
    avoid_x: f64,
    avoid_y: f64,
    avoid_radius: f64,
    out_xyt: *mut f64,
    out_cap: usize,
) -> usize {
    if out_xyt.is_null() || out_cap == 0 {
        return 0;
    }
    let pts = smooth_trajectory_vec(
        x0,
        y0,
        x1,
        y1,
        steps,
        curvature,
        avoid_x,
        avoid_y,
        avoid_radius,
    );
    let count = pts.len().min(out_cap);
    let dst = std::slice::from_raw_parts_mut(out_xyt, count * 3);
    for (i, &(x, y, t)) in pts.iter().take(count).enumerate() {
        let base = i * 3;
        dst[base] = x;
        dst[base + 1] = y;
        dst[base + 2] = t;
    }
    count
}

#[inline]
fn paeth_predictor(a: u8, b: u8, c: u8) -> u8 {
    let ai = i32::from(a);
    let bi = i32::from(b);
    let ci = i32::from(c);
    let p = ai + bi - ci;
    let pa = (p - ai).abs();
    let pb = (p - bi).abs();
    let pc = (p - ci).abs();
    if pa <= pb && pa <= pc {
        a
    } else if pb <= pc {
        b
    } else {
        c
    }
}

/// Unfilter raw PNG scanlines (filter bytes 0..=4) into packed 8-bit RGB bytes.
/// Returns `0` on success, `-1` on invalid dimensions/buffer sizes, `-2` on invalid filter byte.
pub fn png_unfilter_to_rgb_into(
    raw: &[u8],
    width: usize,
    height: usize,
    bpp: usize,
    out_rgb: &mut [u8],
) -> i32 {
    if width == 0 || height == 0 || (bpp != 3 && bpp != 4) {
        return -1;
    }
    let Some(row_len) = width.checked_mul(bpp) else {
        return -1;
    };
    let Some(stride) = row_len.checked_add(1) else {
        return -1;
    };
    let Some(expected_raw) = height.checked_mul(stride) else {
        return -1;
    };
    let Some(expected_rgb) = width.checked_mul(height).and_then(|px| px.checked_mul(3)) else {
        return -1;
    };
    if raw.len() < expected_raw || out_rgb.len() < expected_rgb {
        return -1;
    }

    let mut prev = vec![0u8; row_len];
    let mut cur = vec![0u8; row_len];
    for y in 0..height {
        let src_base = y * stride;
        let flt = raw[src_base];
        cur.copy_from_slice(&raw[src_base + 1..src_base + 1 + row_len]);
        match flt {
            0 => {}
            1 => {
                for i in bpp..row_len {
                    cur[i] = cur[i].wrapping_add(cur[i - bpp]);
                }
            }
            2 => {
                for (c, p) in cur.iter_mut().zip(prev.iter()) {
                    *c = c.wrapping_add(*p);
                }
            }
            3 => {
                for i in 0..row_len {
                    let left = if i >= bpp { u16::from(cur[i - bpp]) } else { 0 };
                    let avg = ((left + u16::from(prev[i])) >> 1) as u8;
                    cur[i] = cur[i].wrapping_add(avg);
                }
            }
            4 => {
                for i in 0..row_len {
                    let left = if i >= bpp { cur[i - bpp] } else { 0 };
                    let up = prev[i];
                    let up_left = if i >= bpp { prev[i - bpp] } else { 0 };
                    cur[i] = cur[i].wrapping_add(paeth_predictor(left, up, up_left));
                }
            }
            _ => return -2,
        }
        let dst_base = y * width * 3;
        if bpp == 3 {
            out_rgb[dst_base..dst_base + row_len].copy_from_slice(&cur);
        } else {
            let out_row = &mut out_rgb[dst_base..dst_base + width * 3];
            for x in 0..width {
                let si = x * 4;
                let di = x * 3;
                out_row[di] = cur[si];
                out_row[di + 1] = cur[si + 1];
                out_row[di + 2] = cur[si + 2];
            }
        }
        std::mem::swap(&mut prev, &mut cur);
    }
    0
}

/// Pack raw RGB/RGBA pixels into PNG scanlines with filter byte `0` prepended per row.
/// Returns `0` on success, `-1` on invalid dimensions/buffer sizes.
pub fn png_pack_scanlines_into(
    pixels: &[u8],
    width: usize,
    height: usize,
    bpp: usize,
    out_raw: &mut [u8],
) -> i32 {
    if width == 0 || height == 0 || (bpp != 3 && bpp != 4) {
        return -1;
    }
    let Some(row_len) = width.checked_mul(bpp) else {
        return -1;
    };
    let Some(expected_pixels) = height.checked_mul(row_len) else {
        return -1;
    };
    let Some(stride) = row_len.checked_add(1) else {
        return -1;
    };
    let Some(expected_raw) = height.checked_mul(stride) else {
        return -1;
    };
    if pixels.len() < expected_pixels || out_raw.len() < expected_raw {
        return -1;
    }
    for y in 0..height {
        let src = y * row_len;
        let dst = y * stride;
        out_raw[dst] = 0;
        out_raw[dst + 1..dst + 1 + row_len].copy_from_slice(&pixels[src..src + row_len]);
    }
    0
}

/// C-ABI entry point for native PNG scanline unfiltering into packed RGB.
///
/// # Safety
/// Caller must ensure `raw_ptr` points to `raw_len` readable bytes and `out_rgb_ptr` points
/// to `out_rgb_len` writable bytes.
#[no_mangle]
pub unsafe extern "C" fn psy_png_unfilter_to_rgb(
    raw_ptr: *const u8,
    raw_len: usize,
    width: u32,
    height: u32,
    bpp: u32,
    out_rgb_ptr: *mut u8,
    out_rgb_len: usize,
) -> i32 {
    if raw_ptr.is_null() || out_rgb_ptr.is_null() || raw_len == 0 || out_rgb_len == 0 {
        return -1;
    }
    let raw = unsafe { std::slice::from_raw_parts(raw_ptr, raw_len) };
    let out_rgb = unsafe { std::slice::from_raw_parts_mut(out_rgb_ptr, out_rgb_len) };
    png_unfilter_to_rgb_into(raw, width as usize, height as usize, bpp as usize, out_rgb)
}

/// C-ABI entry point for packing RGB/RGBA rows into PNG scanlines (filter byte `0`).
///
/// # Safety
/// Caller must ensure `pixels_ptr` points to `pixels_len` readable bytes and `out_raw_ptr`
/// points to `out_raw_len` writable bytes.
#[no_mangle]
pub unsafe extern "C" fn psy_png_pack_scanlines(
    pixels_ptr: *const u8,
    pixels_len: usize,
    width: u32,
    height: u32,
    bpp: u32,
    out_raw_ptr: *mut u8,
    out_raw_len: usize,
) -> i32 {
    if pixels_ptr.is_null() || out_raw_ptr.is_null() || pixels_len == 0 || out_raw_len == 0 {
        return -1;
    }
    let pixels = unsafe { std::slice::from_raw_parts(pixels_ptr, pixels_len) };
    let out_raw = unsafe { std::slice::from_raw_parts_mut(out_raw_ptr, out_raw_len) };
    png_pack_scanlines_into(
        pixels,
        width as usize,
        height as usize,
        bpp as usize,
        out_raw,
    )
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_abi_version() {
        assert_eq!(psy_abi_version(), 800);
    }

    #[test]
    fn test_png_pack_and_unfilter_all_modes_rgb_and_rgba() {
        let w = 4usize;
        let h = 5usize;
        for bpp in [3usize, 4usize] {
            let row_len = w * bpp;
            let mut pixels = vec![0u8; h * row_len];
            for (idx, byte) in pixels.iter_mut().enumerate() {
                *byte = ((idx * 37 + 13) & 0xFF) as u8;
            }
            let mut packed = vec![0u8; h * (1 + row_len)];
            assert_eq!(png_pack_scanlines_into(&pixels, w, h, bpp, &mut packed), 0);

            // Apply filter modes 0, 1, 2, 3, 4 on rows 0..5 respectively.
            let mut filtered = vec![0u8; h * (1 + row_len)];
            for y in 0..h {
                let flt = y as u8;
                let dst = y * (1 + row_len);
                filtered[dst] = flt;
                let cur = &pixels[y * row_len..(y + 1) * row_len];
                let prev = if y > 0 {
                    &pixels[(y - 1) * row_len..y * row_len]
                } else {
                    &[][..]
                };
                for i in 0..row_len {
                    let left = if i >= bpp { cur[i - bpp] } else { 0 };
                    let up = if y > 0 { prev[i] } else { 0 };
                    let up_left = if y > 0 && i >= bpp { prev[i - bpp] } else { 0 };
                    let pred = match flt {
                        0 => 0,
                        1 => left,
                        2 => up,
                        3 => ((u16::from(left) + u16::from(up)) >> 1) as u8,
                        4 => paeth_predictor(left, up, up_left),
                        _ => unreachable!(),
                    };
                    filtered[dst + 1 + i] = cur[i].wrapping_sub(pred);
                }
            }

            let mut out_rgb = vec![0u8; w * h * 3];
            assert_eq!(
                png_unfilter_to_rgb_into(&filtered, w, h, bpp, &mut out_rgb),
                0
            );
            for y in 0..h {
                for x in 0..w {
                    let si = (y * w + x) * bpp;
                    let di = (y * w + x) * 3;
                    assert_eq!(&out_rgb[di..di + 3], &pixels[si..si + 3]);
                }
            }

            // Invalid filter byte returns -2; short output returns -1.
            filtered[0] = 9;
            assert_eq!(
                png_unfilter_to_rgb_into(&filtered, w, h, bpp, &mut out_rgb),
                -2
            );
            assert_eq!(
                png_unfilter_to_rgb_into(&packed, w, h, bpp, &mut out_rgb[..2]),
                -1
            );
        }
    }

    #[test]
    fn test_smooth_trajectory_endpoints_and_bubble_avoidance() {
        let pts = smooth_trajectory_vec(100.0, 200.0, 500.0, 200.0, 21, 0.15, 300.0, 200.0, 60.0);
        assert_eq!(pts.len(), 21);
        assert!(
            (pts[0].0 - 100.0).abs() < 1e-9
                && (pts[0].1 - 200.0).abs() < 1e-9
                && (pts[0].2 - 0.0).abs() < 1e-9
        );
        assert!(
            (pts[20].0 - 500.0).abs() < 1e-9
                && (pts[20].1 - 200.0).abs() < 1e-9
                && (pts[20].2 - 1.0).abs() < 1e-9
        );

        let mid = pts[10];
        assert!(
            (mid.1 - 200.0).abs() > 40.0,
            "expected curved lateral deviation, got {}",
            mid.1
        );
        for &(px, py, _t) in &pts[1..20] {
            let d = ((px - 300.0).powi(2) + (py - 200.0).powi(2)).sqrt();
            assert!(
                d >= 60.0,
                "interior waypoint ({px},{py}) entered bubble (d={d})"
            );
        }

        let straight = smooth_trajectory_vec(0.0, 0.0, 400.0, 0.0, 21, 0.0, 0.0, 0.0, 0.0);
        let d_start = straight[1].0 - straight[0].0;
        let d_mid = straight[11].0 - straight[10].0;
        let d_end = straight[20].0 - straight[19].0;
        assert!(
            d_start < d_mid && d_end < d_mid,
            "expected bell-shaped velocity: {d_start}, {d_mid}, {d_end}"
        );
    }

    #[test]
    fn test_optical_flow_predict_moving_patch() {
        let (w, h) = (96usize, 64usize);
        let mut a = vec![8u8; w * h * 3];
        let mut b = vec![8u8; w * h * 3];
        let (rw, rh) = (10usize, 10usize);
        for y in 0..rh {
            for x in 0..rw {
                let ia = ((20 + y) * w + (20 + x)) * 3;
                let ib = ((24 + y) * w + (32 + x)) * 3;
                let val = [240u8, (x * 20) as u8, (y * 22) as u8];
                a[ia..ia + 3].copy_from_slice(&val);
                b[ib..ib + 3].copy_from_slice(&val);
            }
        }
        let res = optical_flow_predict_rgb(&a, &b, w, h, 20, 20, rw, rh, 20, 100.0, 100.0).unwrap();
        assert!((res.vx - 120.0).abs() < 0.5);
        assert!((res.vy - 40.0).abs() < 0.5);
        assert!((res.pred_x - 49.0).abs() < 0.5);
        assert!((res.pred_y - 33.0).abs() < 0.5);
        assert!(res.score > 0.99);
    }

    #[test]
    fn test_render_overlay_rgba_draws_cursor_and_bubble() {
        let cursors = vec![PsyOverlayCursor {
            x: 64.0,
            y: 48.0,
            r: 34,
            g: 211,
            b: 238,
            is_esc: 0,
            _pad: 0,
        }];
        let buf = render_overlay_rgba(160, 120, &cursors, 100.0, 60.0, 30.0, true);
        assert_eq!(buf.len(), 160 * 120 * 4);
        let tip_alpha = buf[(48 * 160 + 64) * 4 + 3];
        assert!(tip_alpha > 200);
        let corner_alpha = buf[3];
        assert_eq!(corner_alpha, 0);
    }

    #[test]
    fn test_boids_separation_bubble_and_lease_clamp() {
        let cursors = vec![
            PsyCursorInput {
                x: 100.0,
                y: 100.0,
                tx: 100.0,
                ty: 100.0,
                min_x: 0.0,
                min_y: 0.0,
                max_x: 500.0,
                max_y: 500.0,
                has_lease: 1,
                _pad: 0,
            },
            PsyCursorInput {
                x: 105.0,
                y: 100.0,
                tx: 105.0,
                ty: 100.0,
                min_x: 0.0,
                min_y: 0.0,
                max_x: 500.0,
                max_y: 500.0,
                has_lease: 1,
                _pad: 0,
            },
            PsyCursorInput {
                x: 300.0,
                y: 300.0,
                tx: 300.0,
                ty: 300.0,
                min_x: 200.0,
                min_y: 200.0,
                max_x: 360.0,
                max_y: 360.0,
                has_lease: 1,
                _pad: 0,
            },
        ];
        let out = plan_swarm_step_slice(&cursors, 300.0, 300.0, 40.0, true, 50.0, 0.5);
        let sep = ((out[0].0 - out[1].0).powi(2) + (out[0].1 - out[1].1).powi(2)).sqrt();
        assert!(sep > 20.0, "expected separation > 20px, got {sep}");
        let bd = ((out[2].0 - 300.0).powi(2) + (out[2].1 - 300.0).powi(2)).sqrt();
        assert!(bd >= 55.9, "expected deflection >= 56px, got {bd}");
        assert!(out[2].0 >= 200.0 && out[2].0 <= 360.0);
        assert!(out[2].1 >= 200.0 && out[2].1 <= 360.0);
    }

    #[test]
    fn test_frame_diff_detects_moved_region() {
        let (w, h) = (64usize, 64usize);
        let a = vec![10u8; w * h * 3];
        let mut b = a.clone();
        for y in 20..36 {
            for x in 16..32 {
                let i = (y * w + x) * 3;
                b[i] = 250;
                b[i + 1] = 20;
                b[i + 2] = 200;
            }
        }
        let boxes = frame_diff_hotspots_vec(&a, &b, w, h, 30, 8, 8);
        assert!(!boxes.is_empty());
        assert_eq!(boxes[0].x, 16);
        assert_eq!(boxes[0].y, 24 - 8);
        assert!(boxes[0].score > 0.8);
    }

    #[test]
    fn test_template_locate_exact_patch() {
        let (sw, sh) = (96usize, 72usize);
        let mut screen = vec![5u8; sw * sh * 3];
        let (tw, th) = (12usize, 10usize);
        let mut tpl = vec![0u8; tw * th * 3];
        for y in 0..th {
            for x in 0..tw {
                let ti = (y * tw + x) * 3;
                tpl[ti] = (x * 20) as u8;
                tpl[ti + 1] = (y * 24) as u8;
                tpl[ti + 2] = 220;
                let si = ((27 + y) * sw + (43 + x)) * 3;
                screen[si] = tpl[ti];
                screen[si + 1] = tpl[ti + 1];
                screen[si + 2] = tpl[ti + 2];
            }
        }
        let (bx, by, score) = template_locate_rgb(&screen, sw, sh, &tpl, tw, th, 4).unwrap();
        assert_eq!((bx, by), (43, 27));
        assert!(score > 0.999);
    }

    #[test]
    fn test_sweep_line_overlaps() {
        let rects = vec![
            PsyRect {
                x: 0.0,
                y: 0.0,
                w: 50.0,
                h: 50.0,
            },
            PsyRect {
                x: 20.0,
                y: 20.0,
                w: 50.0,
                h: 50.0,
            },
            PsyRect {
                x: 200.0,
                y: 200.0,
                w: 30.0,
                h: 30.0,
            },
        ];
        let (total, pairs) = layout_overlaps_sweep_vec(&rects, 6.0, 16);
        assert_eq!(total, 1);
        assert_eq!((pairs[0].a, pairs[0].b), (0, 1));
    }

    #[test]
    fn test_ssim_identical_and_changed() {
        let (w, h) = (32usize, 32usize);
        let a = vec![40u8; w * h * 3];
        let r_same = ssim_diff_rgb(&a, &a, w, h);
        assert!((r_same.ssim - 1.0).abs() < 1e-6);
        assert_eq!(r_same.dhash_dist, 0);
        assert_eq!(r_same.bw, 0);

        let mut b = a.clone();
        for y in 8..24 {
            for x in 8..24 {
                let i = (y * w + x) * 3;
                b[i] = 240;
                b[i + 1] = 240;
                b[i + 2] = 240;
            }
        }
        let r_diff = ssim_diff_rgb(&a, &b, w, h);
        assert!(
            r_diff.ssim < 0.85,
            "expected lower SSIM, got {}",
            r_diff.ssim
        );
        assert!(r_diff.dhash_dist > 0);
        assert!(r_diff.bw > 0 && r_diff.bh > 0);
    }

    #[test]
    fn test_roi_delta_detects_change() {
        let (w, h) = (32usize, 32usize);
        let a = vec![20u8; w * h * 3];
        let mut b = a.clone();
        for y in 2..10 {
            for x in 2..10 {
                let i = (y * w + x) * 3;
                b[i] = 220;
                b[i + 1] = 220;
                b[i + 2] = 220;
            }
        }
        let r_inside = roi_delta_rgb(&a, &b, w, h, 2, 2, 8, 8);
        let r_outside = roi_delta_rgb(&a, &b, w, h, 16, 16, 8, 8);
        assert!(r_inside.mad > 0.7);
        assert!(r_inside.changed_ratio > 0.99);
        assert_eq!(r_outside.mad, 0.0);
        assert_eq!(r_outside.changed_ratio, 0.0);
    }

    #[test]
    fn test_checked_ffi_rejects_short_buffers_and_zero_dims() {
        let short = [0u8; 7];
        let mut boxes = [PsyHotspotBox::default(); 4];
        unsafe {
            assert_eq!(
                psy_frame_diff_hotspots_checked(
                    short.as_ptr(),
                    short.len(),
                    short.as_ptr(),
                    short.len(),
                    16,
                    16,
                    10,
                    8,
                    boxes.as_mut_ptr(),
                    4
                ),
                0
            );
            assert_eq!(
                psy_frame_diff_hotspots_checked(
                    short.as_ptr(),
                    short.len(),
                    short.as_ptr(),
                    short.len(),
                    0,
                    16,
                    10,
                    8,
                    boxes.as_mut_ptr(),
                    4
                ),
                0
            );

            let (mut ox, mut oy, mut score) = (0u32, 0u32, 0.0f32);
            assert_eq!(
                psy_template_locate_checked(
                    short.as_ptr(),
                    short.len(),
                    16,
                    16,
                    short.as_ptr(),
                    short.len(),
                    4,
                    4,
                    3,
                    &mut ox,
                    &mut oy,
                    &mut score
                ),
                0
            );

            let mut flow = PsyFlowResult::default();
            assert_eq!(
                psy_optical_flow_predict_checked(
                    short.as_ptr(),
                    short.len(),
                    short.as_ptr(),
                    short.len(),
                    16,
                    16,
                    2,
                    2,
                    4,
                    4,
                    4,
                    100.0,
                    100.0,
                    &mut flow
                ),
                0
            );

            let mut out_rgba = [0u8; 8];
            assert_eq!(
                psy_render_overlay_rgba_checked(
                    16,
                    16,
                    std::ptr::null(),
                    0,
                    0.0,
                    0.0,
                    0.0,
                    0,
                    out_rgba.as_mut_ptr(),
                    out_rgba.len()
                ),
                0
            );

            let mut ssim = PsySsimResult::default();
            assert_eq!(
                psy_ssim_diff_checked(
                    short.as_ptr(),
                    short.len(),
                    short.as_ptr(),
                    short.len(),
                    16,
                    16,
                    &mut ssim
                ),
                -1
            );

            let mut roi = PsyRoiDeltaResult::default();
            assert_eq!(
                psy_roi_delta_checked(
                    short.as_ptr(),
                    short.len(),
                    short.as_ptr(),
                    short.len(),
                    16,
                    16,
                    0,
                    0,
                    4,
                    4,
                    &mut roi
                ),
                -1
            );
        }
    }

    #[test]
    fn test_render_overlay_clamps_non_finite_and_huge_radius() {
        let mut buf = vec![0u8; 64 * 48 * 4];
        for hr in [f64::INFINITY, f64::NAN, 1e9] {
            let written = render_overlay_rgba_into(64, 48, &[], 32.0, 24.0, hr, true, &mut buf);
            assert_eq!(written, buf.len());
        }
        let bad_cursors = [
            PsyOverlayCursor {
                x: f64::NAN,
                y: 10.0,
                r: 255,
                g: 0,
                b: 0,
                is_esc: 0,
                _pad: 0,
            },
            PsyOverlayCursor {
                x: 1e12,
                y: -1e12,
                r: 0,
                g: 255,
                b: 0,
                is_esc: 0,
                _pad: 0,
            },
        ];
        assert_eq!(
            render_overlay_rgba_into(
                64,
                48,
                &bad_cursors,
                f64::NAN,
                f64::INFINITY,
                20.0,
                true,
                &mut buf
            ),
            buf.len()
        );
    }
}
