//! Slice 1A (ADR-0007 / Spec 07 Subsystem A) zero-dependency Rust native reflex kernels
//! for Psycursis (`PSY_ABI_VERSION == 800`).
//!
//! Exports panic-free C-ABI symbols:
//! - `psy_tile_dhash_grid`: 8×8 tile grid of 64-bit gradient dHashes + ignore mask bitfield
//! - `psy_loop_ring_check`: Loop-ring matcher across unmasked tile dHashes + step_hash + qbox
//! - `psy_optical_noise_mask`: Persistent flicker/caret tile detector with global scene-shift guard
//! - `psy_roi_verify_stage1`: Clamped ROI SSIM (via `ssim_diff_rgb`) + RGB MAD + Sobel edge delta
//! - `psy_adaptive_path_sample`: Refresh-rate & curvature adaptive path sampler (min-jerk / Beltrami / linear + Kerr bubble keep-out)

use crate::math_ext::{beltrami_curl_2d, kerr_laminar_deflect};
use crate::platform_ext::{ranges_disjoint, slice_from_raw, slice_from_raw_mut, PsyBubble};
use crate::{ssim_diff_rgb, PsyRect};

const GRID_DIM: usize = 8;
const TILE_COUNT: usize = GRID_DIM * GRID_DIM;
const BUBBLE_MARGIN_PX: f64 = 16.0;
const NOISE_MAD_THRESHOLD: f64 = 4.0;
const SCENE_SHIFT_TILE_RATIO: f64 = 0.25;

/// C-ABI ring-buffer entry for `psy_loop_ring_check`.
#[repr(C)]
#[derive(Clone, Copy, Debug)]
pub struct PsyLoopEntry {
    pub pre_dhash: [u64; 64],  // 8x8 tile grid of 64-bit dHashes
    pub post_dhash: [u64; 64], // 8x8 tile grid of 64-bit dHashes
    pub step_hash: u64,
    pub qbox: [i32; 4], // quantised [qx, qy, qw, qh] (16 px grid)
}

/// C-ABI trajectory sample emitted by `psy_adaptive_path_sample`.
#[repr(C)]
#[derive(Clone, Copy, Debug, Default, PartialEq)]
pub struct PsyPathSample {
    pub x: f64,
    pub y: f64,
    pub dt_ms: f64,
    pub pressure: f64,
}

#[inline]
fn rgb_luma(rgb: &[u8], idx: usize) -> f64 {
    0.299 * (rgb[idx] as f64) + 0.587 * (rgb[idx + 1] as f64) + 0.114 * (rgb[idx + 2] as f64)
}

#[inline]
fn tile_bounds(tx: usize, ty: usize, w: u32, h: u32) -> (usize, usize, usize, usize) {
    let wu = w as u64;
    let hu = h as u64;
    let txu = tx as u64;
    let tyu = ty as u64;
    let x0 = ((txu * wu) / GRID_DIM as u64) as usize;
    let x1 = (((txu + 1) * wu) / GRID_DIM as u64) as usize;
    let y0 = ((tyu * hu) / GRID_DIM as u64) as usize;
    let y1 = (((tyu + 1) * hu) / GRID_DIM as u64) as usize;
    (x0, x1, y0, y1)
}

/// Safe Rust 8×8 tile grid of 64-bit gradient dHashes and ignore bitmask.
pub fn tile_dhash_grid_safe(
    rgb: &[u8],
    w: u32,
    h: u32,
    ignore: &[PsyRect],
    out_hashes: &mut [u64; TILE_COUNT],
) -> Option<u64> {
    if w == 0 || h == 0 {
        return None;
    }
    let ws = w as usize;
    let hs = h as usize;
    let need = ws.checked_mul(hs)?.checked_mul(3)?;
    if rgb.len() < need {
        return None;
    }

    let mut mask = 0u64;
    let mut grid = [0.0f64; 9 * 8];

    for ty in 0..GRID_DIM {
        for tx in 0..GRID_DIM {
            let k = ty * GRID_DIM + tx;
            let (x0, x1, y0, y1) = tile_bounds(tx, ty, w, h);
            let tw = x1 - x0;
            let th = y1 - y0;
            if tw == 0 || th == 0 {
                out_hashes[k] = 0;
                continue;
            }

            let tw_u = tw as u64;
            let th_u = th as u64;
            for gy in 0..8usize {
                let sy = y0 + (((gy as u64 * th_u) / 8).min(th_u - 1)) as usize;
                let row_off = sy * ws;
                for gx in 0..9usize {
                    let sx = x0 + (((gx as u64 * tw_u) / 9).min(tw_u - 1)) as usize;
                    let idx = (row_off + sx) * 3;
                    grid[gy * 9 + gx] = rgb_luma(rgb, idx);
                }
            }

            let mut bits = 0u64;
            let mut bit_idx = 0u32;
            for gy in 0..8usize {
                for gx in 0..8usize {
                    if grid[gy * 9 + gx] > grid[gy * 9 + gx + 1] {
                        bits |= 1u64 << bit_idx;
                    }
                    bit_idx += 1;
                }
            }
            out_hashes[k] = bits;

            // Compute clamped sum of ignore rect intersection areas with tile k.
            let tx0 = x0 as f64;
            let ty0 = y0 as f64;
            let tx1 = x1 as f64;
            let ty1 = y1 as f64;
            let tile_area = (tw as f64) * (th as f64);
            let mut covered = 0.0f64;
            for r in ignore {
                if !r.x.is_finite()
                    || !r.y.is_finite()
                    || !r.w.is_finite()
                    || !r.h.is_finite()
                    || r.w <= 0.0
                    || r.h <= 0.0
                {
                    continue;
                }
                let rx1 = r.x + r.w;
                let ry1 = r.y + r.h;
                if !rx1.is_finite() || !ry1.is_finite() {
                    continue;
                }
                let ix = tx1.min(rx1) - tx0.max(r.x);
                let iy = ty1.min(ry1) - ty0.max(r.y);
                if ix > 0.0 && iy > 0.0 {
                    covered = (covered + ix * iy).min(tile_area);
                }
            }
            if covered >= 0.5 * tile_area {
                mask |= 1u64 << k;
            }
        }
    }

    Some(mask)
}

/// C-ABI 8×8 tile grid dHash + ignore mask computation.
///
/// Returns `0` on success, `-1` on invalid arguments.
///
/// # Safety
/// Caller must ensure `rgb` is readable for `w * h * 3` bytes, `ignore` is readable for
/// `ignore_count` items when `ignore_count > 0`, `out_hashes` is writable for 64 `u64`s,
/// `out_mask` is writable for 1 `u64`, and output buffers do not overlap inputs or each other.
#[no_mangle]
pub unsafe extern "C" fn psy_tile_dhash_grid(
    rgb: *const u8,
    w: u32,
    h: u32,
    ignore: *const PsyRect,
    ignore_count: usize,
    out_hashes: *mut u64,
    out_mask: *mut u64,
) -> i32 {
    if w == 0 || h == 0 {
        return -1;
    }
    let Some(byte_len) = (w as usize)
        .checked_mul(h as usize)
        .and_then(|v| v.checked_mul(3))
    else {
        return -1;
    };
    if !ranges_disjoint(rgb, byte_len, out_hashes, TILE_COUNT)
        || !ranges_disjoint(rgb, byte_len, out_mask, 1)
        || !ranges_disjoint(ignore, ignore_count, out_hashes, TILE_COUNT)
        || !ranges_disjoint(ignore, ignore_count, out_mask, 1)
        || !ranges_disjoint(out_hashes, TILE_COUNT, out_mask, 1)
    {
        return -1;
    }
    let Some(rgb_slice) = slice_from_raw(rgb, byte_len) else {
        return -1;
    };
    let Some(ignore_slice) = slice_from_raw(ignore, ignore_count) else {
        return -1;
    };
    let Some(out_h) = slice_from_raw_mut(out_hashes, TILE_COUNT) else {
        return -1;
    };
    let Some(out_m) = slice_from_raw_mut(out_mask, 1) else {
        return -1;
    };
    let Some(hashes_arr) = <&mut [u64; TILE_COUNT]>::try_from(out_h).ok() else {
        return -1;
    };
    match tile_dhash_grid_safe(rgb_slice, w, h, ignore_slice, hashes_arr) {
        Some(mask) => {
            out_m[0] = mask;
            0
        }
        None => -1,
    }
}

/// Safe loop-ring matcher returning the first matching entry index (`0..entries.len()`).
pub fn loop_ring_check_safe(
    entries: &[PsyLoopEntry],
    candidate: &PsyLoopEntry,
    mask: u64,
    hamming_max: u32,
) -> Option<usize> {
    if entries.is_empty() || mask == u64::MAX {
        return None;
    }
    let unmasked = (!mask).count_ones() as f64;
    let max_h = hamming_max as f64;

    for (i, entry) in entries.iter().enumerate() {
        if entry.step_hash != candidate.step_hash || entry.qbox != candidate.qbox {
            continue;
        }
        let mut pre_dist = 0u64;
        let mut post_dist = 0u64;
        for k in 0..TILE_COUNT {
            if ((mask >> k) & 1) == 0 {
                pre_dist += (entry.pre_dhash[k] ^ candidate.pre_dhash[k]).count_ones() as u64;
                post_dist += (entry.post_dhash[k] ^ candidate.post_dhash[k]).count_ones() as u64;
            }
        }
        if (pre_dist as f64) / unmasked <= max_h && (post_dist as f64) / unmasked <= max_h {
            return Some(i);
        }
    }
    None
}

/// C-ABI loop-ring matcher.
///
/// Returns matching entry index (`>= 0`) on hit, `-1` on miss (or empty/all-masked),
/// and `-2` on invalid arguments.
///
/// # Safety
/// Caller must ensure `candidate` points to a valid aligned `PsyLoopEntry`, and `entries`
/// is readable for `entry_count` items when `entry_count > 0`.
#[no_mangle]
pub unsafe extern "C" fn psy_loop_ring_check(
    entries: *const PsyLoopEntry,
    entry_count: usize,
    candidate: *const PsyLoopEntry,
    mask: u64,
    hamming_max: u32,
) -> i32 {
    let Some(cand_slice) = slice_from_raw(candidate, 1) else {
        return -2;
    };
    if entry_count == 0 {
        return -1;
    }
    if entry_count > i32::MAX as usize {
        return -2;
    }
    let Some(entries_slice) = slice_from_raw(entries, entry_count) else {
        return -2;
    };
    if mask == u64::MAX {
        return -1;
    }
    match loop_ring_check_safe(entries_slice, &cand_slice[0], mask, hamming_max) {
        Some(idx) => idx as i32,
        None => -1,
    }
}

/// Safe persistent optical noise (flicker/caret) tile detector.
/// Returns `None` on invalid inputs, or `Some(emitted_count)`.
pub fn optical_noise_mask_safe(
    frames: &[u8],
    frame_count: usize,
    w: u32,
    h: u32,
    min_active_ratio: f64,
    out_rects: &mut [PsyRect],
) -> Option<usize> {
    if frame_count < 3 || w == 0 || h == 0 || !min_active_ratio.is_finite() {
        return None;
    }
    let ws = w as usize;
    let hs = h as usize;
    let frame_bytes = ws.checked_mul(hs)?.checked_mul(3)?;
    let total_bytes = frame_count.checked_mul(frame_bytes)?;
    if frames.len() < total_bytes {
        return None;
    }

    let mut bounds = [(0usize, 0usize, 0usize, 0usize); TILE_COUNT];
    for ty in 0..GRID_DIM {
        for tx in 0..GRID_DIM {
            bounds[ty * GRID_DIM + tx] = tile_bounds(tx, ty, w, h);
        }
    }

    let mut active_count = [0usize; TILE_COUNT];
    let mut valid_transitions = 0usize;
    let mut latest_shifted = false;

    for t in 1..frame_count {
        let prev = &frames[(t - 1) * frame_bytes..t * frame_bytes];
        let curr = &frames[t * frame_bytes..(t + 1) * frame_bytes];
        let mut tile_active = [false; TILE_COUNT];
        let mut active_tiles = 0usize;

        for (k, &(x0, x1, y0, y1)) in bounds.iter().enumerate() {
            let tw = x1 - x0;
            let th = y1 - y0;
            if tw == 0 || th == 0 {
                continue;
            }
            let mut sum_abs = 0u64;
            for y in y0..y1 {
                let row_off = (y * ws + x0) * 3;
                let row_len = tw * 3;
                let p_row = &prev[row_off..row_off + row_len];
                let c_row = &curr[row_off..row_off + row_len];
                for i in 0..row_len {
                    sum_abs += (c_row[i] as i32 - p_row[i] as i32).unsigned_abs() as u64;
                }
            }
            let mad = (sum_abs as f64) / ((tw * th * 3) as f64);
            if mad >= NOISE_MAD_THRESHOLD {
                tile_active[k] = true;
                active_tiles += 1;
            }
        }

        let is_shift = (active_tiles as f64) / (TILE_COUNT as f64) > SCENE_SHIFT_TILE_RATIO;
        if t == frame_count - 1 {
            latest_shifted = is_shift;
        }
        if !is_shift {
            valid_transitions += 1;
            for k in 0..TILE_COUNT {
                if tile_active[k] {
                    active_count[k] += 1;
                }
            }
        }
    }

    if valid_transitions == 0 || latest_shifted {
        return Some(0);
    }

    let thresh = min_active_ratio.clamp(0.0, 1.0);
    let max_rects = out_rects.len();
    let mut emitted = 0usize;

    for (k, &(x0, x1, y0, y1)) in bounds.iter().enumerate() {
        if emitted >= max_rects {
            break;
        }
        let tw = x1 - x0;
        let th = y1 - y0;
        if tw == 0 || th == 0 {
            continue;
        }
        if (active_count[k] as f64) / (valid_transitions as f64) >= thresh {
            out_rects[emitted] = PsyRect {
                x: x0 as f64,
                y: y0 as f64,
                w: tw as f64,
                h: th as f64,
            };
            emitted += 1;
        }
    }
    Some(emitted)
}

/// C-ABI persistent optical noise tile mask detector.
///
/// Returns emitted rect count (`>= 0`) on success, `-1` on invalid arguments.
///
/// # Safety
/// Caller must ensure `frames` is readable for `frame_count * w * h * 3` bytes, `out_rects`
/// is writable for `max_rects` items when `max_rects > 0`, and input/output do not overlap.
#[no_mangle]
pub unsafe extern "C" fn psy_optical_noise_mask(
    frames: *const u8,
    frame_count: usize,
    w: u32,
    h: u32,
    min_active_ratio: f64,
    out_rects: *mut PsyRect,
    max_rects: usize,
) -> i32 {
    if frame_count < 3 || w == 0 || h == 0 || !min_active_ratio.is_finite() {
        return -1;
    }
    let Some(frame_bytes) = (w as usize)
        .checked_mul(h as usize)
        .and_then(|v| v.checked_mul(3))
    else {
        return -1;
    };
    let Some(total_bytes) = frame_count.checked_mul(frame_bytes) else {
        return -1;
    };
    if !ranges_disjoint(frames, total_bytes, out_rects, max_rects) {
        return -1;
    }
    let Some(frames_slice) = slice_from_raw(frames, total_bytes) else {
        return -1;
    };
    let Some(out_slice) = slice_from_raw_mut(out_rects, max_rects) else {
        return -1;
    };
    match optical_noise_mask_safe(frames_slice, frame_count, w, h, min_active_ratio, out_slice) {
        Some(n) => n as i32,
        None => -1,
    }
}

/// Safe Stage-1 ROI verifier combining crate `ssim_diff_rgb`, RGB MAD (`0..=255`),
/// and normalized 3×3 Sobel luminance edge magnitude delta (`0..=1`).
pub fn roi_verify_stage1_safe(
    prev_rgb: &[u8],
    curr_rgb: &[u8],
    w: u32,
    h: u32,
    roi: PsyRect,
) -> Option<(f64, f64, f64)> {
    if w == 0
        || h == 0
        || !roi.x.is_finite()
        || !roi.y.is_finite()
        || !roi.w.is_finite()
        || !roi.h.is_finite()
        || roi.w <= 0.0
        || roi.h <= 0.0
    {
        return None;
    }
    let ws = w as usize;
    let hs = h as usize;
    let full_bytes = ws.checked_mul(hs)?.checked_mul(3)?;
    if prev_rgb.len() < full_bytes || curr_rgb.len() < full_bytes {
        return None;
    }

    let rx1_f = roi.x + roi.w;
    let ry1_f = roi.y + roi.h;
    if !rx1_f.is_finite() || !ry1_f.is_finite() {
        return None;
    }
    let x0 = roi.x.floor().clamp(0.0, w as f64) as usize;
    let y0 = roi.y.floor().clamp(0.0, h as f64) as usize;
    let x1 = rx1_f.ceil().clamp(0.0, w as f64) as usize;
    let y1 = ry1_f.ceil().clamp(0.0, h as f64) as usize;
    if x1 <= x0 || y1 <= y0 {
        return None;
    }

    let rw = x1 - x0;
    let rh = y1 - y0;
    let roi_bytes = rw.checked_mul(rh)?.checked_mul(3)?;
    let mut prev_roi = vec![0u8; roi_bytes];
    let mut curr_roi = vec![0u8; roi_bytes];
    let row_bytes = rw * 3;
    let src_stride = ws * 3;

    for row in 0..rh {
        let s_off = (y0 + row) * src_stride + x0 * 3;
        let d_off = row * row_bytes;
        prev_roi[d_off..d_off + row_bytes].copy_from_slice(&prev_rgb[s_off..s_off + row_bytes]);
        curr_roi[d_off..d_off + row_bytes].copy_from_slice(&curr_rgb[s_off..s_off + row_bytes]);
    }

    let ssim = ssim_diff_rgb(&prev_roi, &curr_roi, rw, rh)
        .ssim
        .clamp(0.0, 1.0);

    let mut abs_sum = 0u64;
    for i in 0..roi_bytes {
        abs_sum += (prev_roi[i] as i32 - curr_roi[i] as i32).unsigned_abs() as u64;
    }
    let mad = (abs_sum as f64) / (roi_bytes as f64);

    let edge_delta = if rw < 3 || rh < 3 {
        0.0
    } else {
        let px_count = rw * rh;
        let mut luma_prev = Vec::with_capacity(px_count);
        let mut luma_curr = Vec::with_capacity(px_count);
        for p in 0..px_count {
            let idx = p * 3;
            luma_prev.push(rgb_luma(&prev_roi, idx));
            luma_curr.push(rgb_luma(&curr_roi, idx));
        }

        let mut delta_sum = 0.0f64;
        let mut interior = 0usize;
        for y in 1..(rh - 1) {
            let r0 = (y - 1) * rw;
            let r1 = y * rw;
            let r2 = (y + 1) * rw;
            for x in 1..(rw - 1) {
                let p_gx = (-luma_prev[r0 + x - 1] + luma_prev[r0 + x + 1])
                    + (-2.0 * luma_prev[r1 + x - 1] + 2.0 * luma_prev[r1 + x + 1])
                    + (-luma_prev[r2 + x - 1] + luma_prev[r2 + x + 1]);
                let p_gy =
                    (-luma_prev[r0 + x - 1] - 2.0 * luma_prev[r0 + x] - luma_prev[r0 + x + 1])
                        + (luma_prev[r2 + x - 1] + 2.0 * luma_prev[r2 + x] + luma_prev[r2 + x + 1]);
                let p_mag = (p_gx.abs() + p_gy.abs()) / 8.0;

                let c_gx = (-luma_curr[r0 + x - 1] + luma_curr[r0 + x + 1])
                    + (-2.0 * luma_curr[r1 + x - 1] + 2.0 * luma_curr[r1 + x + 1])
                    + (-luma_curr[r2 + x - 1] + luma_curr[r2 + x + 1]);
                let c_gy =
                    (-luma_curr[r0 + x - 1] - 2.0 * luma_curr[r0 + x] - luma_curr[r0 + x + 1])
                        + (luma_curr[r2 + x - 1] + 2.0 * luma_curr[r2 + x] + luma_curr[r2 + x + 1]);
                let c_mag = (c_gx.abs() + c_gy.abs()) / 8.0;

                delta_sum += (c_mag - p_mag).abs();
                interior += 1;
            }
        }
        ((delta_sum / (interior as f64)) / 255.0).clamp(0.0, 1.0)
    };

    Some((ssim, mad, edge_delta))
}

/// C-ABI Stage-1 ROI verification returning SSIM, RGB MAD, and Sobel edge delta.
///
/// Returns `0` on success, `-1` on invalid arguments.
///
/// # Safety
/// Caller must ensure `prev_rgb` and `curr_rgb` are readable for `w * h * 3` bytes,
/// output pointers are valid, aligned, and disjoint from inputs and each other.
#[no_mangle]
#[allow(clippy::too_many_arguments)]
pub unsafe extern "C" fn psy_roi_verify_stage1(
    prev_rgb: *const u8,
    curr_rgb: *const u8,
    w: u32,
    h: u32,
    roi: PsyRect,
    out_ssim: *mut f64,
    out_mad: *mut f64,
    out_edge_delta: *mut f64,
) -> i32 {
    if w == 0 || h == 0 {
        return -1;
    }
    let Some(byte_len) = (w as usize)
        .checked_mul(h as usize)
        .and_then(|v| v.checked_mul(3))
    else {
        return -1;
    };
    if !ranges_disjoint(prev_rgb, byte_len, out_ssim, 1)
        || !ranges_disjoint(prev_rgb, byte_len, out_mad, 1)
        || !ranges_disjoint(prev_rgb, byte_len, out_edge_delta, 1)
        || !ranges_disjoint(curr_rgb, byte_len, out_ssim, 1)
        || !ranges_disjoint(curr_rgb, byte_len, out_mad, 1)
        || !ranges_disjoint(curr_rgb, byte_len, out_edge_delta, 1)
        || !ranges_disjoint(out_ssim, 1, out_mad, 1)
        || !ranges_disjoint(out_ssim, 1, out_edge_delta, 1)
        || !ranges_disjoint(out_mad, 1, out_edge_delta, 1)
    {
        return -1;
    }
    let Some(prev_slice) = slice_from_raw(prev_rgb, byte_len) else {
        return -1;
    };
    let Some(curr_slice) = slice_from_raw(curr_rgb, byte_len) else {
        return -1;
    };
    let Some(ssim_out) = slice_from_raw_mut(out_ssim, 1) else {
        return -1;
    };
    let Some(mad_out) = slice_from_raw_mut(out_mad, 1) else {
        return -1;
    };
    let Some(edge_out) = slice_from_raw_mut(out_edge_delta, 1) else {
        return -1;
    };
    match roi_verify_stage1_safe(prev_slice, curr_slice, w, h, roi) {
        Some((ssim, mad, edge_delta)) => {
            ssim_out[0] = ssim;
            mad_out[0] = mad;
            edge_out[0] = edge_delta;
            0
        }
        None => -1,
    }
}

#[inline]
fn turn_boost_pair(ax: f64, ay: f64, bx: f64, by: f64) -> f64 {
    let la = ax.hypot(ay);
    let lb = bx.hypot(by);
    if la < 1e-9 || lb < 1e-9 {
        return 0.0;
    }
    let cos_t = ((ax * bx + ay * by) / (la * lb)).clamp(-1.0, 1.0);
    (1.0 - cos_t) * 0.5
}

/// Safe refresh-rate & curvature adaptive path sampler.
///
/// `pts` holds `[x0, y0, x1, y1, ...]` (`pt_count * 2` f64 values).
/// `style`: `0` = minimum-jerk, `1` = minimum-jerk + Beltrami curl braid, `2` = linear.
pub fn adaptive_path_sample_safe(
    pts: &[f64],
    pt_count: usize,
    refresh_hz: f64,
    style: i32,
    bubbles: &[PsyBubble],
    out_samples: &mut [PsyPathSample],
) -> Option<usize> {
    if pt_count < 2 || !refresh_hz.is_finite() || !(0..=2).contains(&style) {
        return None;
    }
    let needed = pt_count.checked_mul(2)?;
    if pts.len() < needed {
        return None;
    }
    if pts[..needed].iter().any(|v| !v.is_finite()) {
        return None;
    }

    let hz = refresh_hz.clamp(30.0, 240.0);
    let dt_ms = 1000.0 / hz;
    let cap = out_samples.len().min(i32::MAX as usize);
    if cap == 0 {
        return Some(0);
    }

    let seg_count = pt_count - 1;
    let mut emitted = 0usize;

    for s in 0..seg_count {
        let x0 = pts[2 * s];
        let y0 = pts[2 * s + 1];
        let x1 = pts[2 * (s + 1)];
        let y1 = pts[2 * (s + 1) + 1];
        let dx = x1 - x0;
        let dy = y1 - y0;
        let len = dx.hypot(dy);

        let mut turn_boost = 0.0f64;
        if s > 0 {
            let px0 = pts[2 * (s - 1)];
            let py0 = pts[2 * (s - 1) + 1];
            turn_boost = turn_boost.max(turn_boost_pair(x0 - px0, y0 - py0, dx, dy));
        }
        if s + 1 < seg_count {
            let nx1 = pts[2 * (s + 2)];
            let ny1 = pts[2 * (s + 2) + 1];
            turn_boost = turn_boost.max(turn_boost_pair(dx, dy, nx1 - x1, ny1 - y1));
        }

        let seg_samples = ((len / 24.0) * (hz / 60.0) * (1.0 + turn_boost))
            .ceil()
            .clamp(2.0, 64.0) as usize;

        for j in 0..=seg_samples {
            if s > 0 && j == 0 {
                continue;
            }
            if emitted >= cap {
                return Some(emitted);
            }
            let u = (j as f64) / (seg_samples as f64);
            let alpha = match style {
                0 | 1 => u * u * u * (10.0 + u * (-15.0 + 6.0 * u)),
                _ => u,
            };
            let mut px = x0 + dx * alpha;
            let mut py = y0 + dy * alpha;

            if style == 1 {
                let (cx, cy) = beltrami_curl_2d(px, py, 0.015);
                let amp = (std::f64::consts::PI * u).sin() * (len * 0.08).min(18.0);
                px += cx * amp;
                py += cy * amp;
            }

            let is_global_endpoint = (s == 0 && j == 0) || (s == seg_count - 1 && j == seg_samples);
            for b in bubbles {
                if b.active != 0
                    && b.x.is_finite()
                    && b.y.is_finite()
                    && b.radius.is_finite()
                    && b.radius > 0.0
                {
                    let safe_r = b.radius + BUBBLE_MARGIN_PX;
                    let inside = (px - b.x).hypot(py - b.y) < safe_r;
                    if !is_global_endpoint || inside {
                        let (rx, ry) = kerr_laminar_deflect(px, py, x1, y1, b.x, b.y, safe_r, 0.9);
                        px = rx;
                        py = ry;
                    }
                }
            }

            out_samples[emitted] = PsyPathSample {
                x: px,
                y: py,
                dt_ms,
                pressure: if s == 0 && j == 0 { 0.5 } else { 1.0 },
            };
            emitted += 1;
        }
    }

    Some(emitted)
}

/// C-ABI refresh-rate & curvature adaptive path sampler.
///
/// Returns total emitted samples (`>= 0`) on success, `-1` on invalid arguments.
///
/// # Safety
/// Caller must ensure `pts` is readable for `pt_count * 2` `f64`s, `bubbles` is readable
/// for `bubble_count` items when `bubble_count > 0`, `out_samples` is writable for `max_samples`
/// items when `max_samples > 0`, and output does not overlap inputs.
#[no_mangle]
#[allow(clippy::too_many_arguments)]
pub unsafe extern "C" fn psy_adaptive_path_sample(
    pts: *const f64,
    pt_count: usize,
    refresh_hz: f64,
    style: i32,
    bubbles: *const PsyBubble,
    bubble_count: usize,
    out_samples: *mut PsyPathSample,
    max_samples: usize,
) -> i32 {
    if pt_count < 2 || !refresh_hz.is_finite() || !(0..=2).contains(&style) {
        return -1;
    }
    let Some(pts_len) = pt_count.checked_mul(2) else {
        return -1;
    };
    if !ranges_disjoint(pts, pts_len, out_samples, max_samples)
        || !ranges_disjoint(bubbles, bubble_count, out_samples, max_samples)
    {
        return -1;
    }
    let Some(pts_slice) = slice_from_raw(pts, pts_len) else {
        return -1;
    };
    let Some(bubbles_slice) = slice_from_raw(bubbles, bubble_count) else {
        return -1;
    };
    let Some(out_slice) = slice_from_raw_mut(out_samples, max_samples) else {
        return -1;
    };
    match adaptive_path_sample_safe(
        pts_slice,
        pt_count,
        refresh_hz,
        style,
        bubbles_slice,
        out_slice,
    ) {
        Some(n) => n as i32,
        None => -1,
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn make_gradient_rgb(w: u32, h: u32, shift: i32) -> Vec<u8> {
        let mut buf = Vec::with_capacity((w * h * 3) as usize);
        for y in 0..h {
            for x in 0..w {
                let r = (((x * 3 + y) as i32 + shift).clamp(0, 255)) as u8;
                let g = (((x * 2 + y * 2) as i32 + shift).clamp(0, 255)) as u8;
                let b = (((x + y * 3) as i32 + shift).clamp(0, 255)) as u8;
                buf.extend_from_slice(&[r, g, b]);
            }
        }
        buf
    }

    fn fill_rect_rgb(
        buf: &mut [u8],
        w: usize,
        x0: usize,
        y0: usize,
        x1: usize,
        y1: usize,
        c: [u8; 3],
    ) {
        for y in y0..y1 {
            for x in x0..x1 {
                let idx = (y * w + x) * 3;
                buf[idx..idx + 3].copy_from_slice(&c);
            }
        }
    }

    #[test]
    fn test_tile_dhash_grid_and_loop_ring_antialiasing() {
        let (w, h) = (160u32, 160u32);
        let base = make_gradient_rgb(w, h, 0);
        // Simulate 1-LSB antialiasing noise across the entire frame.
        let aa: Vec<u8> = base
            .iter()
            .enumerate()
            .map(|(i, &v)| {
                if i % 2 == 0 {
                    v.saturating_add(1)
                } else {
                    v.saturating_sub(1)
                }
            })
            .collect();

        let mut h_base = [0u64; TILE_COUNT];
        let mut h_aa = [0u64; TILE_COUNT];
        let mut mask_base = u64::MAX;
        let mut mask_aa = u64::MAX;

        unsafe {
            assert_eq!(
                psy_tile_dhash_grid(
                    base.as_ptr(),
                    w,
                    h,
                    std::ptr::null(),
                    0,
                    h_base.as_mut_ptr(),
                    &mut mask_base
                ),
                0
            );
            assert_eq!(
                psy_tile_dhash_grid(
                    aa.as_ptr(),
                    w,
                    h,
                    std::ptr::null(),
                    0,
                    h_aa.as_mut_ptr(),
                    &mut mask_aa
                ),
                0
            );
        }
        assert_eq!(mask_base, 0);
        assert_eq!(mask_aa, 0);

        let entry0 = PsyLoopEntry {
            pre_dhash: [0u64; TILE_COUNT],
            post_dhash: [0u64; TILE_COUNT],
            step_hash: 999,
            qbox: [0, 0, 16, 16],
        };
        let entry1 = PsyLoopEntry {
            pre_dhash: h_base,
            post_dhash: h_base,
            step_hash: 42,
            qbox: [16, 32, 48, 16],
        };
        let candidate = PsyLoopEntry {
            pre_dhash: h_aa,
            post_dhash: h_aa,
            step_hash: 42,
            qbox: [16, 32, 48, 16],
        };
        let ring = [entry0, entry1];

        let hit = unsafe { psy_loop_ring_check(ring.as_ptr(), ring.len(), &candidate, 0, 6) };
        assert_eq!(hit, 1);

        // Mismatched qbox misses.
        let mut bad_qbox = candidate;
        bad_qbox.qbox[0] = 32;
        let miss = unsafe { psy_loop_ring_check(ring.as_ptr(), ring.len(), &bad_qbox, 0, 64) };
        assert_eq!(miss, -1);

        // Mismatched step_hash misses.
        let mut bad_step = candidate;
        bad_step.step_hash = 43;
        let miss2 = unsafe { psy_loop_ring_check(ring.as_ptr(), ring.len(), &bad_step, 0, 64) };
        assert_eq!(miss2, -1);
    }

    #[test]
    fn test_ignore_mask_threshold_and_all_masked() {
        let (w, h) = (80u32, 80u32); // each tile is 10x10 (area 100)
        let img = make_gradient_rgb(w, h, 0);
        let ignores = [
            // Covers 50% of tile (0,0) -> k=0 MUST be set
            PsyRect {
                x: 0.0,
                y: 0.0,
                w: 5.0,
                h: 10.0,
            },
            // Covers 49% of tile (1,0) -> k=1 MUST NOT be set
            PsyRect {
                x: 10.0,
                y: 0.0,
                w: 4.9,
                h: 10.0,
            },
            // Two rects totaling 60% of tile (2,0) -> k=2 MUST be set
            PsyRect {
                x: 20.0,
                y: 0.0,
                w: 3.0,
                h: 10.0,
            },
            PsyRect {
                x: 23.0,
                y: 0.0,
                w: 3.0,
                h: 10.0,
            },
            // Invalid rects ignored safely
            PsyRect {
                x: 30.0,
                y: 0.0,
                w: -5.0,
                h: 10.0,
            },
            PsyRect {
                x: f64::NAN,
                y: 0.0,
                w: 10.0,
                h: 10.0,
            },
        ];
        let mut hashes = [0u64; TILE_COUNT];
        let mut mask = 0u64;
        let rc = unsafe {
            psy_tile_dhash_grid(
                img.as_ptr(),
                w,
                h,
                ignores.as_ptr(),
                ignores.len(),
                hashes.as_mut_ptr(),
                &mut mask,
            )
        };
        assert_eq!(rc, 0);
        assert_eq!(mask & 1, 1);
        assert_eq!((mask >> 1) & 1, 0);
        assert_eq!((mask >> 2) & 1, 1);
        assert_eq!((mask >> 3) & 1, 0);

        let entry = PsyLoopEntry {
            pre_dhash: hashes,
            post_dhash: hashes,
            step_hash: 7,
            qbox: [0, 0, 16, 16],
        };
        // All-masked returns -1 even on exact match.
        let rc_all = unsafe { psy_loop_ring_check(&entry, 1, &entry, u64::MAX, 64) };
        assert_eq!(rc_all, -1);

        // Masked tile ignores huge Hamming difference in tile 0.
        let mut cand = entry;
        cand.pre_dhash[0] = !entry.pre_dhash[0];
        let hit_masked = unsafe { psy_loop_ring_check(&entry, 1, &cand, 1u64, 0) };
        assert_eq!(hit_masked, 0);
    }

    #[test]
    fn test_optical_noise_mask_caret_and_scene_shift() {
        let (w, h) = (80u32, 80u32); // 10x10 tiles
        let fb = (w * h * 3) as usize;
        let frame_count = 5usize;
        let mut frames = vec![20u8; frame_count * fb];

        // Blinking caret inside tile (2, 1) -> x in [20, 30), y in [10, 20)
        for t in 0..frame_count {
            if t % 2 == 1 {
                let slice = &mut frames[t * fb..(t + 1) * fb];
                fill_rect_rgb(slice, w as usize, 20, 10, 30, 20, [240, 240, 240]);
            }
        }

        let mut rects = [PsyRect {
            x: 0.0,
            y: 0.0,
            w: 0.0,
            h: 0.0,
        }; 16];
        let n = unsafe {
            psy_optical_noise_mask(
                frames.as_ptr(),
                frame_count,
                w,
                h,
                0.75,
                rects.as_mut_ptr(),
                rects.len(),
            )
        };
        assert_eq!(n, 1);
        assert_eq!(rects[0].x, 20.0);
        assert_eq!(rects[0].y, 10.0);
        assert_eq!(rects[0].w, 10.0);
        assert_eq!(rects[0].h, 10.0);

        // Global scene shift in the latest frame suppresses masking (returns 0).
        let last = &mut frames[(frame_count - 1) * fb..frame_count * fb];
        last.fill(200);
        let n_shift = unsafe {
            psy_optical_noise_mask(
                frames.as_ptr(),
                frame_count,
                w,
                h,
                0.5,
                rects.as_mut_ptr(),
                rects.len(),
            )
        };
        assert_eq!(n_shift, 0);
    }

    #[test]
    fn test_roi_verify_stage1_glyph_edge_delta() {
        let (w, h) = (48u32, 48u32);
        let fb = (w * h * 3) as usize;
        let prev = vec![245u8; fb];
        let mut curr = prev.clone();

        // Identical ROI yields SSIM ~ 1.0, MAD 0, edge_delta 0.
        let roi = PsyRect {
            x: 8.0,
            y: 8.0,
            w: 32.0,
            h: 32.0,
        };
        let (mut ssim, mut mad, mut edge) = (0.0, 0.0, 0.0);
        let rc_same = unsafe {
            psy_roi_verify_stage1(
                prev.as_ptr(),
                curr.as_ptr(),
                w,
                h,
                roi,
                &mut ssim,
                &mut mad,
                &mut edge,
            )
        };
        assert_eq!(rc_same, 0);
        assert!((ssim - 1.0).abs() < 1e-6);
        assert_eq!(mad, 0.0);
        assert_eq!(edge, 0.0);

        // Draw high-contrast glyph strokes inside ROI.
        fill_rect_rgb(&mut curr, w as usize, 16, 14, 19, 34, [15, 15, 15]);
        fill_rect_rgb(&mut curr, w as usize, 16, 14, 30, 17, [15, 15, 15]);
        fill_rect_rgb(&mut curr, w as usize, 16, 22, 28, 25, [15, 15, 15]);

        let rc_diff = unsafe {
            psy_roi_verify_stage1(
                prev.as_ptr(),
                curr.as_ptr(),
                w,
                h,
                roi,
                &mut ssim,
                &mut mad,
                &mut edge,
            )
        };
        assert_eq!(rc_diff, 0);
        assert!(ssim < 0.99);
        assert!(mad > 5.0);
        assert!(edge > 0.01 && edge <= 1.0);
    }

    #[test]
    fn test_adaptive_path_sample_hz_styles_curvature_and_bubble() {
        let straight = [0.0f64, 0.0, 480.0, 0.0];
        let mut counts = Vec::new();
        for &hz in &[60.0f64, 120.0, 144.0, 240.0] {
            let mut out = vec![PsyPathSample::default(); 256];
            let n = unsafe {
                psy_adaptive_path_sample(
                    straight.as_ptr(),
                    2,
                    hz,
                    0,
                    std::ptr::null(),
                    0,
                    out.as_mut_ptr(),
                    out.len(),
                )
            };
            assert!(n >= 3);
            let expected_dt = 1000.0 / hz;
            assert!((out[0].dt_ms - expected_dt).abs() < 1e-9);
            assert_eq!(out[0].pressure, 0.5);
            assert_eq!(out[n as usize - 1].pressure, 1.0);
            assert!((out[0].x - 0.0).abs() < 1e-9);
            assert!((out[n as usize - 1].x - 480.0).abs() < 1e-9);
            counts.push(n);
        }
        assert!(counts[0] < counts[1] && counts[1] < counts[2] && counts[2] < counts[3]);

        // All 3 styles emit valid bounded paths.
        let mut p_min_jerk = vec![PsyPathSample::default(); 128];
        let mut p_beltrami = vec![PsyPathSample::default(); 128];
        let mut p_linear = vec![PsyPathSample::default(); 128];
        unsafe {
            let n0 = psy_adaptive_path_sample(
                straight.as_ptr(),
                2,
                60.0,
                0,
                std::ptr::null(),
                0,
                p_min_jerk.as_mut_ptr(),
                128,
            );
            let n1 = psy_adaptive_path_sample(
                straight.as_ptr(),
                2,
                60.0,
                1,
                std::ptr::null(),
                0,
                p_beltrami.as_mut_ptr(),
                128,
            );
            let n2 = psy_adaptive_path_sample(
                straight.as_ptr(),
                2,
                60.0,
                2,
                std::ptr::null(),
                0,
                p_linear.as_mut_ptr(),
                128,
            );
            assert_eq!(n0, n1);
            assert_eq!(n1, n2);
            // Style 2 (linear) midpoints lie strictly on y == 0.
            assert!(p_linear[..(n2 as usize)].iter().all(|s| s.y.abs() < 1e-12));
            // Style 1 (beltrami) introduces nonzero lateral braid.
            assert!(p_beltrami[..(n1 as usize)].iter().any(|s| s.y.abs() > 1e-3));
        }

        // Curvature density boost: 180-degree reversal emits more samples than colinear path of same total length.
        let colinear = [0.0f64, 0.0, 120.0, 0.0, 240.0, 0.0];
        let hairpin = [0.0f64, 0.0, 120.0, 0.0, 0.0, 0.0];
        let mut out_a = vec![PsyPathSample::default(); 256];
        let mut out_b = vec![PsyPathSample::default(); 256];
        let na = unsafe {
            psy_adaptive_path_sample(
                colinear.as_ptr(),
                3,
                60.0,
                0,
                std::ptr::null(),
                0,
                out_a.as_mut_ptr(),
                256,
            )
        };
        let nb = unsafe {
            psy_adaptive_path_sample(
                hairpin.as_ptr(),
                3,
                60.0,
                0,
                std::ptr::null(),
                0,
                out_b.as_mut_ptr(),
                256,
            )
        };
        assert!(nb > na);

        // Kerr bubble keep-out: no interior sample enters radius + 16.0.
        let bubble = PsyBubble {
            x: 240.0,
            y: 0.0,
            radius: 40.0,
            active: 1,
            _pad: 0,
        };
        let mut out_bub = vec![PsyPathSample::default(); 256];
        let n_bub = unsafe {
            psy_adaptive_path_sample(
                straight.as_ptr(),
                2,
                120.0,
                0,
                &bubble,
                1,
                out_bub.as_mut_ptr(),
                256,
            )
        };
        assert!(n_bub > 2);
        let safe_r = bubble.radius + BUBBLE_MARGIN_PX;
        for s in &out_bub[..(n_bub as usize)] {
            let d = (s.x - bubble.x).hypot(s.y - bubble.y);
            assert!(
                d >= safe_r - 1e-9,
                "sample entered bubble keep-out: d={d} < {safe_r}"
            );
        }
    }

    #[test]
    fn test_invalid_null_overlapping_and_overflow_pointers() {
        let mut buf = vec![0u8; 64 * 64 * 3];
        let mut hashes = [0u64; TILE_COUNT];
        let mut mask = 0u64;
        let mut rects = [PsyRect {
            x: 0.0,
            y: 0.0,
            w: 0.0,
            h: 0.0,
        }; 4];
        let (mut ssim, mut mad, mut edge) = (0.0, 0.0, 0.0);
        let mut samples = [PsyPathSample::default(); 16];
        let pts = [0.0f64, 0.0, 100.0, 100.0];
        let roi = PsyRect {
            x: 0.0,
            y: 0.0,
            w: 16.0,
            h: 16.0,
        };

        unsafe {
            // psy_tile_dhash_grid
            assert_eq!(
                psy_tile_dhash_grid(
                    std::ptr::null(),
                    64,
                    64,
                    std::ptr::null(),
                    0,
                    hashes.as_mut_ptr(),
                    &mut mask
                ),
                -1
            );
            assert_eq!(
                psy_tile_dhash_grid(
                    buf.as_ptr(),
                    0,
                    64,
                    std::ptr::null(),
                    0,
                    hashes.as_mut_ptr(),
                    &mut mask
                ),
                -1
            );
            assert_eq!(
                psy_tile_dhash_grid(
                    buf.as_ptr(),
                    u32::MAX,
                    u32::MAX,
                    std::ptr::null(),
                    0,
                    hashes.as_mut_ptr(),
                    &mut mask
                ),
                -1
            );
            assert_eq!(
                psy_tile_dhash_grid(
                    buf.as_ptr(),
                    64,
                    64,
                    std::ptr::null(),
                    1,
                    hashes.as_mut_ptr(),
                    &mut mask
                ),
                -1
            );
            // Overlapping out_hashes and out_mask
            assert_eq!(
                psy_tile_dhash_grid(
                    buf.as_ptr(),
                    64,
                    64,
                    std::ptr::null(),
                    0,
                    hashes.as_mut_ptr(),
                    hashes.as_mut_ptr()
                ),
                -1
            );
            // Overlapping rgb and out_hashes
            assert_eq!(
                psy_tile_dhash_grid(
                    buf.as_ptr(),
                    64,
                    64,
                    std::ptr::null(),
                    0,
                    buf.as_mut_ptr() as *mut u64,
                    &mut mask
                ),
                -1
            );

            // psy_loop_ring_check
            let entry = PsyLoopEntry {
                pre_dhash: hashes,
                post_dhash: hashes,
                step_hash: 1,
                qbox: [0; 4],
            };
            assert_eq!(psy_loop_ring_check(&entry, 1, std::ptr::null(), 0, 4), -2);
            assert_eq!(psy_loop_ring_check(std::ptr::null(), 1, &entry, 0, 4), -2);
            assert_eq!(psy_loop_ring_check(std::ptr::null(), 0, &entry, 0, 4), -1);
            assert_eq!(psy_loop_ring_check(&entry, usize::MAX, &entry, 0, 4), -2);

            // psy_optical_noise_mask
            assert_eq!(
                psy_optical_noise_mask(std::ptr::null(), 3, 8, 8, 0.5, rects.as_mut_ptr(), 4),
                -1
            );
            assert_eq!(
                psy_optical_noise_mask(buf.as_ptr(), 2, 8, 8, 0.5, rects.as_mut_ptr(), 4),
                -1
            );
            assert_eq!(
                psy_optical_noise_mask(
                    buf.as_ptr(),
                    3,
                    u32::MAX,
                    u32::MAX,
                    0.5,
                    rects.as_mut_ptr(),
                    4
                ),
                -1
            );
            assert_eq!(
                psy_optical_noise_mask(buf.as_ptr(), 3, 8, 8, f64::NAN, rects.as_mut_ptr(), 4),
                -1
            );
            assert_eq!(
                psy_optical_noise_mask(
                    buf.as_ptr(),
                    3,
                    8,
                    8,
                    0.5,
                    buf.as_mut_ptr() as *mut PsyRect,
                    4
                ),
                -1
            );

            // psy_roi_verify_stage1
            assert_eq!(
                psy_roi_verify_stage1(
                    std::ptr::null(),
                    buf.as_ptr(),
                    64,
                    64,
                    roi,
                    &mut ssim,
                    &mut mad,
                    &mut edge
                ),
                -1
            );
            assert_eq!(
                psy_roi_verify_stage1(
                    buf.as_ptr(),
                    buf.as_ptr(),
                    u32::MAX,
                    u32::MAX,
                    roi,
                    &mut ssim,
                    &mut mad,
                    &mut edge
                ),
                -1
            );
            assert_eq!(
                psy_roi_verify_stage1(
                    buf.as_ptr(),
                    buf.as_ptr(),
                    64,
                    64,
                    PsyRect {
                        x: 100.0,
                        y: 100.0,
                        w: 10.0,
                        h: 10.0
                    },
                    &mut ssim,
                    &mut mad,
                    &mut edge
                ),
                -1
            );
            assert_eq!(
                psy_roi_verify_stage1(
                    buf.as_ptr(),
                    buf.as_ptr(),
                    64,
                    64,
                    roi,
                    &mut ssim,
                    &mut ssim,
                    &mut edge
                ),
                -1
            );
            assert_eq!(
                psy_roi_verify_stage1(
                    buf.as_ptr(),
                    buf.as_ptr(),
                    64,
                    64,
                    roi,
                    buf.as_mut_ptr() as *mut f64,
                    &mut mad,
                    &mut edge
                ),
                -1
            );

            // psy_adaptive_path_sample
            assert_eq!(
                psy_adaptive_path_sample(
                    std::ptr::null(),
                    2,
                    60.0,
                    0,
                    std::ptr::null(),
                    0,
                    samples.as_mut_ptr(),
                    16
                ),
                -1
            );
            assert_eq!(
                psy_adaptive_path_sample(
                    pts.as_ptr(),
                    1,
                    60.0,
                    0,
                    std::ptr::null(),
                    0,
                    samples.as_mut_ptr(),
                    16
                ),
                -1
            );
            assert_eq!(
                psy_adaptive_path_sample(
                    pts.as_ptr(),
                    usize::MAX,
                    60.0,
                    0,
                    std::ptr::null(),
                    0,
                    samples.as_mut_ptr(),
                    16
                ),
                -1
            );
            assert_eq!(
                psy_adaptive_path_sample(
                    pts.as_ptr(),
                    2,
                    f64::INFINITY,
                    0,
                    std::ptr::null(),
                    0,
                    samples.as_mut_ptr(),
                    16
                ),
                -1
            );
            assert_eq!(
                psy_adaptive_path_sample(
                    pts.as_ptr(),
                    2,
                    60.0,
                    3,
                    std::ptr::null(),
                    0,
                    samples.as_mut_ptr(),
                    16
                ),
                -1
            );
            assert_eq!(
                psy_adaptive_path_sample(
                    pts.as_ptr(),
                    2,
                    60.0,
                    0,
                    std::ptr::null(),
                    1,
                    samples.as_mut_ptr(),
                    16
                ),
                -1
            );
            assert_eq!(
                psy_adaptive_path_sample(
                    pts.as_ptr(),
                    2,
                    60.0,
                    0,
                    std::ptr::null(),
                    0,
                    pts.as_ptr() as *mut PsyPathSample,
                    2
                ),
                -1
            );
        }
    }
}
