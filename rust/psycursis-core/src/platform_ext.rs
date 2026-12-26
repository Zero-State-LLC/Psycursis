//! Wave 1A zero-dependency Rust native platform kernels for Psycursis (`PSY_ABI_VERSION == 800`).
//!
//! Exports panic-free C-ABI symbols loaded by `src/psycursis/native_platform_ext.py`:
//! - `psy_sha256_bytes`: RFC 6234 SHA-256 (empty-safe without dereferencing null)
//! - `psy_foveated_plan_tiles`: Padded/clamped tile merging with area priority & coverage ratio
//! - `psy_rgb_crop_and_downscale`: Clamped RGB crop + exact copy fast path or integer box-filter resize
//! - `psy_spatial_hit_test`: Highest-z_order hit test with later-index tie-breaker
//! - `psy_spatial_nearest`: Nearest enabled node center by Euclidean distance
//! - `psy_settle_frame_eval`: Frame settle gate combining crate SSIM and RGB MAD
//! - `psy_multi_bubble_deflect`: Iterative multi-bubble radial deflection with lease clamping
//! - `psy_taint_rate_check`: Sliding-window rate and parallel-fanout breach bitmask
//! - `psy_shadow_ssim_gate`: Change gate reusing crate SSIM

use crate::{ssim_diff_rgb, PsyCursorInput, PsyRect};

const BUBBLE_MARGIN_PX: f64 = 16.0;
const GOLDEN_ANGLE: f64 = 2.399_963_229_7;
const MAX_BUBBLE_PASSES: usize = 4;

/// Shared C-ABI validation helper: checks non-null, alignment, and `count * size_of::<T>() <= isize::MAX`.
///
/// # Safety
/// Caller guarantees `ptr` is valid for `count` initialized elements of `T` when non-empty.
pub(crate) unsafe fn slice_from_raw<'a, T>(ptr: *const T, count: usize) -> Option<&'a [T]> {
    if count == 0 {
        return Some(&[]);
    }
    if ptr.is_null() || !ptr.is_aligned() {
        return None;
    }
    let bytes = count.checked_mul(std::mem::size_of::<T>())?;
    if bytes > isize::MAX as usize {
        return None;
    }
    Some(std::slice::from_raw_parts(ptr, count))
}

/// Shared C-ABI validation helper for mutable slices.
///
/// # Safety
/// Caller guarantees `ptr` is uniquely valid for `count` initialized elements of `T` when non-empty.
pub(crate) unsafe fn slice_from_raw_mut<'a, T>(ptr: *mut T, count: usize) -> Option<&'a mut [T]> {
    if count == 0 {
        return Some(&mut []);
    }
    if ptr.is_null() || !ptr.is_aligned() {
        return None;
    }
    let bytes = count.checked_mul(std::mem::size_of::<T>())?;
    if bytes > isize::MAX as usize {
        return None;
    }
    Some(std::slice::from_raw_parts_mut(ptr, count))
}

/// Returns `true` if byte ranges `[a, a + a_count * sizeof(T))` and `[b, b + b_count * sizeof(U))`
/// do not overlap (or if either range is empty). Returns `false` on overlap or arithmetic overflow.
pub(crate) fn ranges_disjoint<T, U>(
    a: *const T,
    a_count: usize,
    b: *const U,
    b_count: usize,
) -> bool {
    if a_count == 0 || b_count == 0 {
        return true;
    }
    let Some(a_bytes) = a_count.checked_mul(std::mem::size_of::<T>()) else {
        return false;
    };
    let Some(b_bytes) = b_count.checked_mul(std::mem::size_of::<U>()) else {
        return false;
    };
    let a_start = a as usize;
    let b_start = b as usize;
    let Some(a_end) = a_start.checked_add(a_bytes) else {
        return false;
    };
    let Some(b_end) = b_start.checked_add(b_bytes) else {
        return false;
    };
    a_end <= b_start || b_end <= a_start
}

/// C-ABI spatial UI node descriptor for hit-testing and nearest-center lookup.
#[repr(C)]
#[derive(Clone, Copy, Debug, Default, PartialEq)]
pub struct PsySpatialNode {
    pub x: f64,
    pub y: f64,
    pub w: f64,
    pub h: f64,
    pub z_order: i32,
    pub enabled: i32,
}

/// C-ABI human bubble descriptor for multi-bubble deflection.
#[repr(C)]
#[derive(Clone, Copy, Debug, Default, PartialEq)]
pub struct PsyBubble {
    pub x: f64,
    pub y: f64,
    pub radius: f64,
    pub active: i32,
    pub _pad: i32,
}

// RFC 6234 Section 4.2.2 SHA-256 round constants.
const SHA256_K: [u32; 64] = [
    0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4, 0xab1c5ed5,
    0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3, 0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174,
    0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da,
    0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147, 0x06ca6351, 0x14292967,
    0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13, 0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85,
    0xa2bfe8a1, 0xa81a664b, 0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070,
    0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3,
    0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208, 0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2,
];

// RFC 6234 Section 5.3.3 SHA-256 initial hash values.
const SHA256_H0: [u32; 8] = [
    0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a, 0x510e527f, 0x9b05688c, 0x1f83d9ab, 0x5be0cd19,
];

#[inline]
fn sha256_compress(state: &mut [u32; 8], block: &[u8; 64]) {
    let mut w = [0u32; 64];
    for (i, word) in w.iter_mut().take(16).enumerate() {
        let j = i * 4;
        *word = u32::from_be_bytes([block[j], block[j + 1], block[j + 2], block[j + 3]]);
    }
    for i in 16..64 {
        let s0 = w[i - 15].rotate_right(7) ^ w[i - 15].rotate_right(18) ^ (w[i - 15] >> 3);
        let s1 = w[i - 2].rotate_right(17) ^ w[i - 2].rotate_right(19) ^ (w[i - 2] >> 10);
        w[i] = w[i - 16]
            .wrapping_add(s0)
            .wrapping_add(w[i - 7])
            .wrapping_add(s1);
    }

    let [mut a, mut b, mut c, mut d, mut e, mut f, mut g, mut h] = *state;
    for i in 0..64 {
        let s1 = e.rotate_right(6) ^ e.rotate_right(11) ^ e.rotate_right(25);
        let ch = (e & f) ^ ((!e) & g);
        let temp1 = h
            .wrapping_add(s1)
            .wrapping_add(ch)
            .wrapping_add(SHA256_K[i])
            .wrapping_add(w[i]);
        let s0 = a.rotate_right(2) ^ a.rotate_right(13) ^ a.rotate_right(22);
        let maj = (a & b) ^ (a & c) ^ (b & c);
        let temp2 = s0.wrapping_add(maj);

        h = g;
        g = f;
        f = e;
        e = d.wrapping_add(temp1);
        d = c;
        c = b;
        b = a;
        a = temp1.wrapping_add(temp2);
    }

    state[0] = state[0].wrapping_add(a);
    state[1] = state[1].wrapping_add(b);
    state[2] = state[2].wrapping_add(c);
    state[3] = state[3].wrapping_add(d);
    state[4] = state[4].wrapping_add(e);
    state[5] = state[5].wrapping_add(f);
    state[6] = state[6].wrapping_add(g);
    state[7] = state[7].wrapping_add(h);
}

/// Safe RFC 6234 SHA-256 digest over an arbitrary byte slice.
pub fn sha256_bytes_safe(data: &[u8]) -> [u8; 32] {
    let mut state = SHA256_H0;
    let bit_len = (data.len() as u64).wrapping_mul(8);

    let (chunks, rem) = data.as_chunks::<64>();
    for block in chunks {
        sha256_compress(&mut state, block);
    }

    let mut pad_buf = [0u8; 128];
    pad_buf[..rem.len()].copy_from_slice(rem);
    pad_buf[rem.len()] = 0x80;

    let pad_total = if rem.len() + 9 <= 64 { 64 } else { 128 };
    pad_buf[pad_total - 8..pad_total].copy_from_slice(&bit_len.to_be_bytes());

    let mut first = [0u8; 64];
    first.copy_from_slice(&pad_buf[..64]);
    sha256_compress(&mut state, &first);
    if pad_total == 128 {
        let mut second = [0u8; 64];
        second.copy_from_slice(&pad_buf[64..128]);
        sha256_compress(&mut state, &second);
    }

    let mut out = [0u8; 32];
    for (i, word) in state.iter().enumerate() {
        out[i * 4..i * 4 + 4].copy_from_slice(&word.to_be_bytes());
    }
    out
}

/// C-ABI SHA-256 digest over `data[..len]`. Handles `len == 0` without dereferencing null.
///
/// # Safety
/// Caller must ensure `out32` is writable for 32 bytes, and when `len > 0` that `data` is
/// readable for `len` bytes.
#[no_mangle]
pub unsafe extern "C" fn psy_sha256_bytes(data: *const u8, len: usize, out32: *mut u8) -> i32 {
    if !ranges_disjoint(data, len, out32, 32) {
        return -1;
    }
    let Some(slice) = slice_from_raw(data, len) else {
        return -1;
    };
    let Some(out_slice) = slice_from_raw_mut(out32, 32) else {
        return -1;
    };
    let digest = sha256_bytes_safe(slice);
    out_slice.copy_from_slice(&digest);
    0
}

#[inline]
fn boxes_overlap_or_touch(a: (f64, f64, f64, f64), b: (f64, f64, f64, f64)) -> bool {
    a.0 <= b.2 && b.0 <= a.2 && a.1 <= b.3 && b.1 <= a.3
}

/// Safe foveated tile planner: pads & clamps rects, merges overlapping/touching boxes,
/// keeps up to `max_tiles` largest-area tiles, and returns `(tiles, coverage_ratio)`.
pub fn foveated_plan_tiles_safe(
    rects: &[PsyRect],
    img_w: u32,
    img_h: u32,
    pad_px: u32,
    max_tiles: u32,
) -> (Vec<PsyRect>, f64) {
    if img_w == 0 || img_h == 0 || rects.is_empty() || max_tiles == 0 {
        return (Vec::new(), 0.0);
    }
    let wf = img_w as f64;
    let hf = img_h as f64;
    let pad = pad_px as f64;

    let mut boxes: Vec<(f64, f64, f64, f64)> = Vec::with_capacity(rects.len());
    for r in rects {
        if !r.x.is_finite()
            || !r.y.is_finite()
            || !r.w.is_finite()
            || !r.h.is_finite()
            || r.w <= 0.0
            || r.h <= 0.0
        {
            continue;
        }
        let x0 = (r.x - pad).clamp(0.0, wf);
        let y0 = (r.y - pad).clamp(0.0, hf);
        let x1 = (r.x + r.w + pad).clamp(0.0, wf);
        let y1 = (r.y + r.h + pad).clamp(0.0, hf);
        if x1 > x0 && y1 > y0 {
            boxes.push((x0, y0, x1, y1));
        }
    }

    if boxes.is_empty() {
        return (Vec::new(), 0.0);
    }

    loop {
        let mut merged_any = false;
        let mut next: Vec<(f64, f64, f64, f64)> = Vec::with_capacity(boxes.len());
        for cand in boxes {
            let mut cur = cand;
            let mut i = 0usize;
            while i < next.len() {
                if boxes_overlap_or_touch(cur, next[i]) {
                    let other = next.swap_remove(i);
                    cur = (
                        cur.0.min(other.0),
                        cur.1.min(other.1),
                        cur.2.max(other.2),
                        cur.3.max(other.3),
                    );
                    merged_any = true;
                } else {
                    i += 1;
                }
            }
            next.push(cur);
        }
        boxes = next;
        if !merged_any {
            break;
        }
    }

    boxes.sort_by(|a, b| {
        let area_a = (a.2 - a.0) * (a.3 - a.1);
        let area_b = (b.2 - b.0) * (b.3 - b.1);
        area_b
            .total_cmp(&area_a)
            .then_with(|| a.1.total_cmp(&b.1))
            .then_with(|| a.0.total_cmp(&b.0))
            .then_with(|| a.3.total_cmp(&b.3))
            .then_with(|| a.2.total_cmp(&b.2))
    });
    boxes.truncate(max_tiles as usize);

    let mut union_area = 0.0f64;
    let out: Vec<PsyRect> = boxes
        .into_iter()
        .map(|(x0, y0, x1, y1)| {
            let w = x1 - x0;
            let h = y1 - y0;
            union_area += w * h;
            PsyRect { x: x0, y: y0, w, h }
        })
        .collect();
    let ratio = (union_area / (wf * hf)).clamp(0.0, 1.0);
    (out, ratio)
}

/// C-ABI foveated tile planner.
///
/// # Safety
/// Caller must ensure `rects` is readable for `count` items when `count > 0`, `out_tiles` is
/// writable for `max_tiles` items when non-null, and `out_ratio` is writable when non-null.
#[no_mangle]
#[allow(clippy::too_many_arguments)]
pub unsafe extern "C" fn psy_foveated_plan_tiles(
    rects: *const PsyRect,
    count: u32,
    img_w: u32,
    img_h: u32,
    pad_px: u32,
    max_tiles: u32,
    out_tiles: *mut PsyRect,
    out_ratio: *mut f64,
) -> u32 {
    if count == 0 || rects.is_null() || img_w == 0 || img_h == 0 || max_tiles == 0 {
        if !out_ratio.is_null() {
            *out_ratio = 0.0;
        }
        return 0;
    }
    if !out_tiles.is_null()
        && !ranges_disjoint(rects, count as usize, out_tiles, max_tiles as usize)
    {
        return 0;
    }
    if !out_ratio.is_null() && !ranges_disjoint(rects, count as usize, out_ratio, 1) {
        return 0;
    }
    if !out_tiles.is_null()
        && !out_ratio.is_null()
        && !ranges_disjoint(out_tiles, max_tiles as usize, out_ratio, 1)
    {
        return 0;
    }
    let Some(slice) = slice_from_raw(rects, count as usize) else {
        if !out_ratio.is_null() && out_ratio.is_aligned() {
            *out_ratio = 0.0;
        }
        return 0;
    };
    let (tiles, ratio) = foveated_plan_tiles_safe(slice, img_w, img_h, pad_px, max_tiles);
    if !out_ratio.is_null() && out_ratio.is_aligned() {
        *out_ratio = ratio;
    }
    if !out_tiles.is_null() && !tiles.is_empty() {
        let Some(out_slice) = slice_from_raw_mut(out_tiles, tiles.len()) else {
            return 0;
        };
        out_slice.copy_from_slice(&tiles);
    }
    tiles.len() as u32
}

/// Safe RGB crop + exact copy fast path or integer box-filter resize.
#[allow(clippy::too_many_arguments)]
pub fn rgb_crop_and_downscale_safe(
    rgb: &[u8],
    w: u32,
    h: u32,
    x: u32,
    y: u32,
    cw: u32,
    ch: u32,
    dst_w: u32,
    dst_h: u32,
    out_rgb: &mut [u8],
) -> bool {
    if w == 0 || h == 0 || cw == 0 || ch == 0 || dst_w == 0 || dst_h == 0 {
        return false;
    }
    let w_s = w as usize;
    let h_s = h as usize;
    let dw_s = dst_w as usize;
    let dh_s = dst_h as usize;

    let src_need = match w_s.checked_mul(h_s).and_then(|v| v.checked_mul(3)) {
        Some(v) => v,
        None => return false,
    };
    let dst_need = match dw_s.checked_mul(dh_s).and_then(|v| v.checked_mul(3)) {
        Some(v) => v,
        None => return false,
    };
    if rgb.len() < src_need || out_rgb.len() < dst_need {
        return false;
    }

    let x0 = (x as usize).min(w_s);
    let y0 = (y as usize).min(h_s);
    let x1 = (x as usize).saturating_add(cw as usize).min(w_s);
    let y1 = (y as usize).saturating_add(ch as usize).min(h_s);
    if x1 <= x0 || y1 <= y0 {
        return false;
    }

    let eff_w = x1 - x0;
    let eff_h = y1 - y0;
    let src_stride = w_s * 3;
    let dst_stride = dw_s * 3;

    if eff_w == dw_s && eff_h == dh_s {
        for row in 0..eff_h {
            let s_off = (y0 + row) * src_stride + x0 * 3;
            let d_off = row * dst_stride;
            out_rgb[d_off..d_off + dst_stride].copy_from_slice(&rgb[s_off..s_off + dst_stride]);
        }
        return true;
    }

    let eff_w_u = eff_w as u64;
    let eff_h_u = eff_h as u64;
    let dw_u = dw_s as u64;
    let dh_u = dh_s as u64;
    let x0_u = x0 as u64;
    let y0_u = y0 as u64;
    let x1_u = x1 as u64;
    let y1_u = y1 as u64;

    for dy in 0..dh_u {
        let sy0 = (y0_u + (dy * eff_h_u) / dh_u) as usize;
        let sy1 = (y0_u + ((dy + 1) * eff_h_u) / dh_u)
            .max(sy0 as u64 + 1)
            .min(y1_u) as usize;
        let dst_row = (dy as usize) * dst_stride;
        for dx in 0..dw_u {
            let sx0 = (x0_u + (dx * eff_w_u) / dw_u) as usize;
            let sx1 = (x0_u + ((dx + 1) * eff_w_u) / dw_u)
                .max(sx0 as u64 + 1)
                .min(x1_u) as usize;
            let mut sum_r = 0u64;
            let mut sum_g = 0u64;
            let mut sum_b = 0u64;
            let mut cnt = 0u64;
            for sy in sy0..sy1 {
                let row_off = sy * src_stride;
                for sx in sx0..sx1 {
                    let idx = row_off + sx * 3;
                    sum_r += rgb[idx] as u64;
                    sum_g += rgb[idx + 1] as u64;
                    sum_b += rgb[idx + 2] as u64;
                    cnt += 1;
                }
            }
            let half = cnt / 2;
            let d_idx = dst_row + (dx as usize) * 3;
            out_rgb[d_idx] = ((sum_r + half) / cnt) as u8;
            out_rgb[d_idx + 1] = ((sum_g + half) / cnt) as u8;
            out_rgb[d_idx + 2] = ((sum_b + half) / cnt) as u8;
        }
    }
    true
}

/// C-ABI clamped RGB crop and box-filter downscale with explicit buffer length checks.
///
/// # Safety
/// Caller must ensure `rgb` has at least `src_len` readable bytes and `out_rgb` has at least
/// `dst_len` writable bytes, and that input/output buffers do not overlap.
#[no_mangle]
#[allow(clippy::too_many_arguments)]
pub unsafe extern "C" fn psy_rgb_crop_and_downscale_checked(
    rgb: *const u8,
    src_len: usize,
    w: u32,
    h: u32,
    x: u32,
    y: u32,
    cw: u32,
    ch: u32,
    dst_w: u32,
    dst_h: u32,
    out_rgb: *mut u8,
    dst_len: usize,
) -> i32 {
    if w == 0 || h == 0 || dst_w == 0 || dst_h == 0 {
        return -1;
    }
    let src_need = match (w as usize)
        .checked_mul(h as usize)
        .and_then(|v| v.checked_mul(3))
    {
        Some(v) => v,
        None => return -1,
    };
    let dst_need = match (dst_w as usize)
        .checked_mul(dst_h as usize)
        .and_then(|v| v.checked_mul(3))
    {
        Some(v) => v,
        None => return -1,
    };
    if src_len < src_need || dst_len < dst_need {
        return -1;
    }
    if !ranges_disjoint(rgb, src_need, out_rgb, dst_need) {
        return -1;
    }
    let Some(src) = slice_from_raw(rgb, src_need) else {
        return -1;
    };
    let Some(dst) = slice_from_raw_mut(out_rgb, dst_need) else {
        return -1;
    };
    if rgb_crop_and_downscale_safe(src, w, h, x, y, cw, ch, dst_w, dst_h, dst) {
        0
    } else {
        -1
    }
}

/// C-ABI clamped RGB crop and box-filter downscale (or exact copy when destination matches crop).
///
/// # Safety
/// Caller must ensure `rgb` has at least `w * h * 3` readable bytes and `out_rgb` has at least
/// `dst_w * dst_h * 3` writable bytes.
#[no_mangle]
#[allow(clippy::too_many_arguments)]
pub unsafe extern "C" fn psy_rgb_crop_and_downscale(
    rgb: *const u8,
    w: u32,
    h: u32,
    x: u32,
    y: u32,
    cw: u32,
    ch: u32,
    dst_w: u32,
    dst_h: u32,
    out_rgb: *mut u8,
) -> i32 {
    let src_need = match (w as usize)
        .checked_mul(h as usize)
        .and_then(|v| v.checked_mul(3))
    {
        Some(v) => v,
        None => return -1,
    };
    let dst_need = match (dst_w as usize)
        .checked_mul(dst_h as usize)
        .and_then(|v| v.checked_mul(3))
    {
        Some(v) => v,
        None => return -1,
    };
    psy_rgb_crop_and_downscale_checked(
        rgb, src_need, w, h, x, y, cw, ch, dst_w, dst_h, out_rgb, dst_need,
    )
}

/// Safe spatial hit-test: returns index of enabled node with highest `z_order` containing
/// `(px, py)` (later index wins ties), or `-1` if none.
pub fn spatial_hit_test_safe(nodes: &[PsySpatialNode], px: f64, py: f64) -> i32 {
    if nodes.is_empty() || !px.is_finite() || !py.is_finite() {
        return -1;
    }
    let mut best_idx = -1i32;
    let mut best_z = i32::MIN;
    for (i, n) in nodes.iter().enumerate() {
        if n.enabled == 0
            || !n.x.is_finite()
            || !n.y.is_finite()
            || !n.w.is_finite()
            || !n.h.is_finite()
            || n.w <= 0.0
            || n.h <= 0.0
        {
            continue;
        }
        if px >= n.x
            && px <= n.x + n.w
            && py >= n.y
            && py <= n.y + n.h
            && (best_idx < 0 || n.z_order >= best_z)
        {
            best_idx = i as i32;
            best_z = n.z_order;
        }
    }
    best_idx
}

/// C-ABI spatial hit-test over `nodes[..count]`.
///
/// # Safety
/// Caller must ensure `nodes` is readable for `count` items when `count > 0`.
#[no_mangle]
pub unsafe extern "C" fn psy_spatial_hit_test(
    nodes: *const PsySpatialNode,
    count: u32,
    px: f64,
    py: f64,
) -> i32 {
    let Some(slice) = slice_from_raw(nodes, count as usize) else {
        return -1;
    };
    spatial_hit_test_safe(slice, px, py)
}

/// Safe spatial nearest-center lookup: returns index of enabled node whose rect center is nearest
/// to `(px, py)` by Euclidean distance (earlier index wins exact ties), or `-1` if none.
pub fn spatial_nearest_safe(nodes: &[PsySpatialNode], px: f64, py: f64) -> i32 {
    if nodes.is_empty() || !px.is_finite() || !py.is_finite() {
        return -1;
    }
    let mut best_idx = -1i32;
    let mut best_d2 = f64::INFINITY;
    for (i, n) in nodes.iter().enumerate() {
        if n.enabled == 0
            || !n.x.is_finite()
            || !n.y.is_finite()
            || !n.w.is_finite()
            || !n.h.is_finite()
        {
            continue;
        }
        let cx = n.x + n.w * 0.5;
        let cy = n.y + n.h * 0.5;
        if !cx.is_finite() || !cy.is_finite() {
            continue;
        }
        let dx = cx - px;
        let dy = cy - py;
        let d2 = dx * dx + dy * dy;
        if best_idx < 0 || d2 < best_d2 {
            best_idx = i as i32;
            best_d2 = d2;
        }
    }
    best_idx
}

/// C-ABI nearest-center spatial lookup over `nodes[..count]`.
///
/// # Safety
/// Caller must ensure `nodes` is readable for `count` items when `count > 0`.
#[no_mangle]
pub unsafe extern "C" fn psy_spatial_nearest(
    nodes: *const PsySpatialNode,
    count: u32,
    px: f64,
    py: f64,
) -> i32 {
    let Some(slice) = slice_from_raw(nodes, count as usize) else {
        return -1;
    };
    spatial_nearest_safe(slice, px, py)
}

/// Safe frame settle evaluation reusing `crate::ssim_diff_rgb` plus per-channel RGB MAD (0..=255).
pub fn settle_frame_eval_safe(
    prev_rgb: &[u8],
    curr_rgb: &[u8],
    w: u32,
    h: u32,
    ssim_threshold: f64,
    mad_threshold: f64,
) -> Option<(bool, f64, f64)> {
    if w == 0 || h == 0 || !ssim_threshold.is_finite() || !mad_threshold.is_finite() {
        return None;
    }
    let need = (w as usize)
        .checked_mul(h as usize)
        .and_then(|v| v.checked_mul(3))?;
    if prev_rgb.len() < need || curr_rgb.len() < need {
        return None;
    }
    let ssim = ssim_diff_rgb(&prev_rgb[..need], &curr_rgb[..need], w as usize, h as usize).ssim;
    let mut abs_sum = 0u64;
    for i in 0..need {
        abs_sum += (prev_rgb[i] as i32 - curr_rgb[i] as i32).unsigned_abs() as u64;
    }
    let mad = (abs_sum as f64) / (need as f64);
    let settled = ssim >= ssim_threshold && mad <= mad_threshold;
    Some((settled, ssim, mad))
}

/// C-ABI frame settle evaluator with explicit buffer length checks.
///
/// # Safety
/// Caller must ensure `prev_rgb` has at least `prev_len` readable bytes, `curr_rgb` has at least
/// `curr_len` readable bytes, and `out_ssim` / `out_mad` are writable when non-null.
#[no_mangle]
#[allow(clippy::too_many_arguments)]
pub unsafe extern "C" fn psy_settle_frame_eval_checked(
    prev_rgb: *const u8,
    prev_len: usize,
    curr_rgb: *const u8,
    curr_len: usize,
    w: u32,
    h: u32,
    ssim_threshold: f64,
    mad_threshold: f64,
    out_ssim: *mut f64,
    out_mad: *mut f64,
) -> i32 {
    if w == 0 || h == 0 {
        return -1;
    }
    let need = match (w as usize)
        .checked_mul(h as usize)
        .and_then(|v| v.checked_mul(3))
    {
        Some(v) => v,
        None => return -1,
    };
    if prev_len < need || curr_len < need {
        return -1;
    }
    if !out_ssim.is_null()
        && (!out_ssim.is_aligned()
            || !ranges_disjoint(prev_rgb, need, out_ssim, 1)
            || !ranges_disjoint(curr_rgb, need, out_ssim, 1))
    {
        return -1;
    }
    if !out_mad.is_null()
        && (!out_mad.is_aligned()
            || !ranges_disjoint(prev_rgb, need, out_mad, 1)
            || !ranges_disjoint(curr_rgb, need, out_mad, 1))
    {
        return -1;
    }
    let Some(prev) = slice_from_raw(prev_rgb, need) else {
        return -1;
    };
    let Some(curr) = slice_from_raw(curr_rgb, need) else {
        return -1;
    };
    match settle_frame_eval_safe(prev, curr, w, h, ssim_threshold, mad_threshold) {
        Some((settled, ssim, mad)) => {
            if !out_ssim.is_null() {
                *out_ssim = ssim;
            }
            if !out_mad.is_null() {
                *out_mad = mad;
            }
            if settled {
                1
            } else {
                0
            }
        }
        None => -1,
    }
}

/// C-ABI frame settle evaluator. Returns `1` if settled, `0` if changing, `-1` on invalid input.
///
/// # Safety
/// Caller must ensure `prev_rgb` and `curr_rgb` each have `w * h * 3` readable bytes, and
/// `out_ssim` / `out_mad` are writable when non-null.
#[no_mangle]
#[allow(clippy::too_many_arguments)]
pub unsafe extern "C" fn psy_settle_frame_eval(
    prev_rgb: *const u8,
    curr_rgb: *const u8,
    w: u32,
    h: u32,
    ssim_threshold: f64,
    mad_threshold: f64,
    out_ssim: *mut f64,
    out_mad: *mut f64,
) -> i32 {
    let need = match (w as usize)
        .checked_mul(h as usize)
        .and_then(|v| v.checked_mul(3))
    {
        Some(v) => v,
        None => return -1,
    };
    psy_settle_frame_eval_checked(
        prev_rgb,
        need,
        curr_rgb,
        need,
        w,
        h,
        ssim_threshold,
        mad_threshold,
        out_ssim,
        out_mad,
    )
}

/// Safe multi-bubble deflection: iteratively pushes each cursor target outside every active bubble
/// with a small safety margin (up to 4 passes), then clamps to lease bounds when `has_lease != 0`.
pub fn multi_bubble_deflect_safe(
    cursors: &[PsyCursorInput],
    bubbles: &[PsyBubble],
) -> Vec<(f64, f64)> {
    let mut out = Vec::with_capacity(cursors.len());
    for (i, c) in cursors.iter().enumerate() {
        let mut nx = c.tx;
        let mut ny = c.ty;
        if nx.is_finite() && ny.is_finite() {
            for _ in 0..MAX_BUBBLE_PASSES {
                let mut moved = false;
                for b in bubbles {
                    if b.active == 0
                        || !b.x.is_finite()
                        || !b.y.is_finite()
                        || !b.radius.is_finite()
                        || b.radius <= 0.0
                    {
                        continue;
                    }
                    let safe_r = b.radius + BUBBLE_MARGIN_PX;
                    let dx = nx - b.x;
                    let dy = ny - b.y;
                    let dist = (dx * dx + dy * dy).sqrt();
                    if dist < safe_r {
                        if dist < 1e-6 {
                            let angle = (i as f64) * GOLDEN_ANGLE;
                            nx = b.x + angle.cos() * safe_r;
                            ny = b.y + angle.sin() * safe_r;
                        } else {
                            nx = b.x + (dx / dist) * safe_r;
                            ny = b.y + (dy / dist) * safe_r;
                        }
                        moved = true;
                    }
                }
                if !moved {
                    break;
                }
            }
        }
        if c.has_lease != 0
            && c.min_x.is_finite()
            && c.max_x.is_finite()
            && c.min_y.is_finite()
            && c.max_y.is_finite()
        {
            let lo_x = c.min_x.min(c.max_x);
            let hi_x = c.max_x.max(c.min_x);
            let lo_y = c.min_y.min(c.max_y);
            let hi_y = c.max_y.max(c.min_y);
            nx = nx.clamp(lo_x, hi_x);
            ny = ny.clamp(lo_y, hi_y);
        }
        out.push((nx, ny));
    }
    out
}

/// C-ABI multi-bubble cursor target deflection.
///
/// # Safety
/// Caller must ensure `cursors` is readable for `cursor_count` items, `bubbles` is readable for
/// `bubble_count` items when non-null and `bubble_count > 0`, and `out_x` / `out_y` are writable
/// for `cursor_count` `f64` values.
#[no_mangle]
pub unsafe extern "C" fn psy_multi_bubble_deflect(
    cursors: *const PsyCursorInput,
    cursor_count: u32,
    bubbles: *const PsyBubble,
    bubble_count: u32,
    out_x: *mut f64,
    out_y: *mut f64,
) -> u32 {
    let cn = cursor_count as usize;
    let bn = bubble_count as usize;
    if cn == 0 {
        return 0;
    }
    if !ranges_disjoint(out_x, cn, out_y, cn)
        || !ranges_disjoint(cursors, cn, out_x, cn)
        || !ranges_disjoint(cursors, cn, out_y, cn)
        || !ranges_disjoint(bubbles, bn, out_x, cn)
        || !ranges_disjoint(bubbles, bn, out_y, cn)
    {
        return 0;
    }
    let Some(c_slice) = slice_from_raw(cursors, cn) else {
        return 0;
    };
    let b_slice = if bn == 0 || bubbles.is_null() {
        &[]
    } else {
        match slice_from_raw(bubbles, bn) {
            Some(s) => s,
            None => return 0,
        }
    };
    let Some(ox) = slice_from_raw_mut(out_x, cn) else {
        return 0;
    };
    let Some(oy) = slice_from_raw_mut(out_y, cn) else {
        return 0;
    };
    let deflected = multi_bubble_deflect_safe(c_slice, b_slice);
    for (i, (x, y)) in deflected.into_iter().enumerate() {
        ox[i] = x;
        oy[i] = y;
    }
    cursor_count
}

/// Safe taint rate/fanout breach checker. Returns `(code, window_count)` or `None` if invalid.
pub fn taint_rate_check_safe(
    timestamps_ms: &[f64],
    now_ms: f64,
    window_ms: f64,
    max_actions: u32,
    parallel_fanout: u32,
    max_fanout: u32,
) -> Option<(i32, u32)> {
    if !now_ms.is_finite() || !window_ms.is_finite() || window_ms < 0.0 {
        return None;
    }
    let start_ms = now_ms - window_ms;
    let mut window_count = 0u32;
    for &ts in timestamps_ms {
        if ts.is_finite() && ts >= start_ms && ts <= now_ms {
            window_count = window_count.saturating_add(1);
        }
    }
    let mut code = 0i32;
    if window_count >= max_actions {
        code |= 1;
    }
    if parallel_fanout > max_fanout {
        code |= 2;
    }
    Some((code, window_count))
}

/// C-ABI sliding-window taint rate & fanout breach check.
/// Returns bitmask: `1` rate breach, `2` fanout breach, `3` both, `0` ok, `-1` invalid input.
///
/// # Safety
/// Caller must ensure `timestamps_ms` is readable for `count` items when non-null and `count > 0`,
/// and `out_window_count` is writable when non-null.
#[no_mangle]
#[allow(clippy::too_many_arguments)]
pub unsafe extern "C" fn psy_taint_rate_check(
    timestamps_ms: *const f64,
    count: u32,
    now_ms: f64,
    window_ms: f64,
    max_actions: u32,
    parallel_fanout: u32,
    max_fanout: u32,
    out_window_count: *mut u32,
) -> i32 {
    let cnt = count as usize;
    if !out_window_count.is_null()
        && (!out_window_count.is_aligned()
            || !ranges_disjoint(timestamps_ms, cnt, out_window_count, 1))
    {
        return -1;
    }
    let slice = if cnt == 0 || timestamps_ms.is_null() {
        &[]
    } else {
        match slice_from_raw(timestamps_ms, cnt) {
            Some(s) => s,
            None => return -1,
        }
    };
    match taint_rate_check_safe(
        slice,
        now_ms,
        window_ms,
        max_actions,
        parallel_fanout,
        max_fanout,
    ) {
        Some((code, win_cnt)) => {
            if !out_window_count.is_null() {
                *out_window_count = win_cnt;
            }
            code
        }
        None => {
            if !out_window_count.is_null() {
                *out_window_count = 0;
            }
            -1
        }
    }
}

/// C-ABI shadow SSIM change gate with explicit buffer length checks.
///
/// # Safety
/// Caller must ensure `prev_rgb` has `prev_len` readable bytes, `curr_rgb` has `curr_len`
/// readable bytes, and `out_ssim` is writable when non-null.
#[no_mangle]
#[allow(clippy::too_many_arguments)]
pub unsafe extern "C" fn psy_shadow_ssim_gate_checked(
    prev_rgb: *const u8,
    prev_len: usize,
    curr_rgb: *const u8,
    curr_len: usize,
    w: u32,
    h: u32,
    min_change_ssim: f64,
    out_ssim: *mut f64,
) -> i32 {
    if w == 0 || h == 0 || !min_change_ssim.is_finite() {
        return -1;
    }
    let need = match (w as usize)
        .checked_mul(h as usize)
        .and_then(|v| v.checked_mul(3))
    {
        Some(v) => v,
        None => return -1,
    };
    if prev_len < need || curr_len < need {
        return -1;
    }
    if !out_ssim.is_null()
        && (!out_ssim.is_aligned()
            || !ranges_disjoint(prev_rgb, need, out_ssim, 1)
            || !ranges_disjoint(curr_rgb, need, out_ssim, 1))
    {
        return -1;
    }
    let Some(prev) = slice_from_raw(prev_rgb, need) else {
        return -1;
    };
    let Some(curr) = slice_from_raw(curr_rgb, need) else {
        return -1;
    };
    let ssim = ssim_diff_rgb(prev, curr, w as usize, h as usize).ssim;
    if !out_ssim.is_null() {
        *out_ssim = ssim;
    }
    if ssim < min_change_ssim {
        1
    } else {
        0
    }
}

/// C-ABI shadow SSIM change gate. Returns `1` if `ssim < min_change_ssim`, `0` if idle, `-1` invalid.
///
/// # Safety
/// Caller must ensure `prev_rgb` and `curr_rgb` each have `w * h * 3` readable bytes, and
/// `out_ssim` is writable when non-null.
#[no_mangle]
pub unsafe extern "C" fn psy_shadow_ssim_gate(
    prev_rgb: *const u8,
    curr_rgb: *const u8,
    w: u32,
    h: u32,
    min_change_ssim: f64,
    out_ssim: *mut f64,
) -> i32 {
    let need = match (w as usize)
        .checked_mul(h as usize)
        .and_then(|v| v.checked_mul(3))
    {
        Some(v) => v,
        None => return -1,
    };
    psy_shadow_ssim_gate_checked(
        prev_rgb,
        need,
        curr_rgb,
        need,
        w,
        h,
        min_change_ssim,
        out_ssim,
    )
}

#[cfg(test)]
mod tests {
    use super::*;

    fn to_hex(bytes: &[u8; 32]) -> String {
        let mut s = String::with_capacity(64);
        for b in bytes {
            s.push_str(&format!("{b:02x}"));
        }
        s
    }

    #[test]
    fn sha256_nist_vectors_and_null_empty() {
        let mut out = [0u8; 32];
        let rc = unsafe { psy_sha256_bytes(std::ptr::null(), 0, out.as_mut_ptr()) };
        assert_eq!(rc, 0);
        assert_eq!(
            to_hex(&out),
            "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
        );

        let abc = b"abc";
        let rc_abc = unsafe { psy_sha256_bytes(abc.as_ptr(), abc.len(), out.as_mut_ptr()) };
        assert_eq!(rc_abc, 0);
        assert_eq!(
            to_hex(&out),
            "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
        );

        let multi = b"abcdbcdecdefdefgefghfghighijhijkijkljklmklmnlmnomnopnopq";
        let rc_multi = unsafe { psy_sha256_bytes(multi.as_ptr(), multi.len(), out.as_mut_ptr()) };
        assert_eq!(rc_multi, 0);
        assert_eq!(
            to_hex(&out),
            "248d6a61d20638b8e5c026930c3e6039a33ce45964ff2167f6ecedd419db06c1"
        );

        // Non-zero length with null data must fail cleanly.
        assert_eq!(
            unsafe { psy_sha256_bytes(std::ptr::null(), 4, out.as_mut_ptr()) },
            -1
        );
        // Null output buffer must fail cleanly.
        assert_eq!(
            unsafe { psy_sha256_bytes(abc.as_ptr(), abc.len(), std::ptr::null_mut()) },
            -1
        );
    }

    #[test]
    fn foveated_plan_tiles_merge_priority_and_ratio() {
        let rects = [
            PsyRect {
                x: 10.0,
                y: 10.0,
                w: 20.0,
                h: 20.0,
            },
            PsyRect {
                x: 35.0,
                y: 10.0,
                w: 20.0,
                h: 20.0,
            },
            PsyRect {
                x: 150.0,
                y: 150.0,
                w: 10.0,
                h: 10.0,
            },
            PsyRect {
                x: 0.0,
                y: 180.0,
                w: 100.0,
                h: 40.0,
            },
        ];
        let mut out_tiles = [PsyRect {
            x: 0.0,
            y: 0.0,
            w: 0.0,
            h: 0.0,
        }; 2];
        let mut ratio = 0.0f64;
        // pad=5 causes first two rects [5..35] and [30..60] to merge into [5..60] x [5..35] (55x30=1650)
        // fourth rect clamps to [0..105] x [175..200] (105x25=2625)
        // third rect is [145..165] x [145..165] (20x20=400) -> dropped when max_tiles=2
        let emitted = unsafe {
            psy_foveated_plan_tiles(
                rects.as_ptr(),
                rects.len() as u32,
                200,
                200,
                5,
                2,
                out_tiles.as_mut_ptr(),
                &mut ratio,
            )
        };
        assert_eq!(emitted, 2);
        assert_eq!(
            (
                out_tiles[0].x,
                out_tiles[0].y,
                out_tiles[0].w,
                out_tiles[0].h
            ),
            (0.0, 175.0, 105.0, 25.0)
        );
        assert_eq!(
            (
                out_tiles[1].x,
                out_tiles[1].y,
                out_tiles[1].w,
                out_tiles[1].h
            ),
            (5.0, 5.0, 55.0, 30.0)
        );
        assert!((ratio - (2625.0 + 1650.0) / 40_000.0).abs() < 1e-12);
    }

    #[test]
    fn rgb_crop_and_downscale_exact_and_box_filter() {
        // 4x4 image with four 2x2 solid quadrants
        let mut img = [0u8; 4 * 4 * 3];
        for y in 0..4usize {
            for x in 0..4usize {
                let idx = (y * 4 + x) * 3;
                let (r, g, b) = match (x < 2, y < 2) {
                    (true, true) => (200, 10, 20),
                    (false, true) => (40, 220, 60),
                    (true, false) => (0, 80, 240),
                    (false, false) => (100, 100, 100),
                };
                img[idx] = r;
                img[idx + 1] = g;
                img[idx + 2] = b;
            }
        }
        let mut down = vec![0u8; 2 * 2 * 3];
        let rc = unsafe {
            psy_rgb_crop_and_downscale(img.as_ptr(), 4, 4, 0, 0, 4, 4, 2, 2, down.as_mut_ptr())
        };
        assert_eq!(rc, 0);
        assert_eq!(
            down,
            vec![200, 10, 20, 40, 220, 60, 0, 80, 240, 100, 100, 100]
        );

        // Exact crop copy fast path (clamped to bounds)
        let mut crop = vec![0u8; 2 * 2 * 3];
        let rc2 = unsafe {
            psy_rgb_crop_and_downscale(img.as_ptr(), 4, 4, 2, 2, 10, 10, 2, 2, crop.as_mut_ptr())
        };
        assert_eq!(rc2, 0);
        assert_eq!(crop, vec![100; 12]);

        // Invalid dimensions fail cleanly
        assert_eq!(
            unsafe {
                psy_rgb_crop_and_downscale(
                    img.as_ptr(),
                    4,
                    4,
                    10,
                    10,
                    2,
                    2,
                    2,
                    2,
                    crop.as_mut_ptr(),
                )
            },
            -1
        );
    }

    #[test]
    fn spatial_hit_test_and_nearest() {
        let nodes = [
            PsySpatialNode {
                x: 0.0,
                y: 0.0,
                w: 100.0,
                h: 100.0,
                z_order: 1,
                enabled: 1,
            },
            PsySpatialNode {
                x: 20.0,
                y: 20.0,
                w: 50.0,
                h: 50.0,
                z_order: 5,
                enabled: 1,
            },
            PsySpatialNode {
                x: 25.0,
                y: 25.0,
                w: 40.0,
                h: 40.0,
                z_order: 5,
                enabled: 1,
            },
            PsySpatialNode {
                x: 30.0,
                y: 30.0,
                w: 20.0,
                h: 20.0,
                z_order: 10,
                enabled: 0,
            },
        ];
        // At (40,40), node 3 is disabled, nodes 1 & 2 tie at z_order=5 -> later index 2 wins
        assert_eq!(
            unsafe { psy_spatial_hit_test(nodes.as_ptr(), nodes.len() as u32, 40.0, 40.0) },
            2
        );
        // Outside all nodes
        assert_eq!(
            unsafe { psy_spatial_hit_test(nodes.as_ptr(), nodes.len() as u32, 500.0, 500.0) },
            -1
        );
        // Nearest to (45,45): node 1 & 2 both centered at (45,45), earlier index 1 wins
        assert_eq!(
            unsafe { psy_spatial_nearest(nodes.as_ptr(), nodes.len() as u32, 45.0, 45.0) },
            1
        );
        // Nearest to (5,5): node 0 centered at (50,50) vs 1/2 at (45,45) -> node 1 is closer
        assert_eq!(
            unsafe { psy_spatial_nearest(nodes.as_ptr(), nodes.len() as u32, 5.0, 5.0) },
            1
        );
        assert_eq!(
            unsafe { psy_spatial_nearest(std::ptr::null(), 0, 0.0, 0.0) },
            -1
        );
    }

    #[test]
    fn settle_frame_eval_and_shadow_ssim_gate() {
        let w = 16u32;
        let h = 16u32;
        let prev = vec![120u8; (w * h * 3) as usize];
        let mut curr = prev.clone();
        let mut ssim = 0.0f64;
        let mut mad = 0.0f64;

        assert_eq!(
            unsafe {
                psy_settle_frame_eval(
                    prev.as_ptr(),
                    curr.as_ptr(),
                    w,
                    h,
                    0.995,
                    1.5,
                    &mut ssim,
                    &mut mad,
                )
            },
            1
        );
        assert!((ssim - 1.0).abs() < 1e-12);
        assert!(mad.abs() < 1e-12);

        // Shadow gate should return 0 (redundant) for identical frames
        let mut g_ssim = 0.0f64;
        assert_eq!(
            unsafe { psy_shadow_ssim_gate(prev.as_ptr(), curr.as_ptr(), w, h, 0.985, &mut g_ssim) },
            0
        );
        assert!((g_ssim - 1.0).abs() < 1e-12);

        // Perturb strongly -> unsettled and shadow gate captures
        for (i, px) in curr.iter_mut().enumerate() {
            *px = if (i / 3) % 2 == 0 { 0 } else { 255 };
        }
        assert_eq!(
            unsafe {
                psy_settle_frame_eval(
                    prev.as_ptr(),
                    curr.as_ptr(),
                    w,
                    h,
                    0.995,
                    1.5,
                    &mut ssim,
                    &mut mad,
                )
            },
            0
        );
        assert!(ssim < 0.5);
        assert!(mad > 100.0);

        assert_eq!(
            unsafe { psy_shadow_ssim_gate(prev.as_ptr(), curr.as_ptr(), w, h, 0.985, &mut g_ssim) },
            1
        );
        assert!(g_ssim < 0.5);
    }

    #[test]
    fn multi_bubble_deflect_separates_and_clamps_lease() {
        let cursors = [
            PsyCursorInput {
                x: 0.0,
                y: 0.0,
                tx: 100.0,
                ty: 100.0,
                min_x: 0.0,
                min_y: 0.0,
                max_x: 130.0,
                max_y: 130.0,
                has_lease: 1,
                _pad: 0,
            },
            PsyCursorInput {
                x: 0.0,
                y: 0.0,
                tx: 100.0,
                ty: 100.0,
                min_x: 0.0,
                min_y: 0.0,
                max_x: 500.0,
                max_y: 500.0,
                has_lease: 0,
                _pad: 0,
            },
        ];
        let bubbles = [
            PsyBubble {
                x: 100.0,
                y: 100.0,
                radius: 30.0,
                active: 1,
                _pad: 0,
            },
            PsyBubble {
                x: 140.0,
                y: 100.0,
                radius: 20.0,
                active: 1,
                _pad: 0,
            },
            PsyBubble {
                x: 300.0,
                y: 300.0,
                radius: 100.0,
                active: 0,
                _pad: 0,
            },
        ];
        let mut ox = [0.0f64; 2];
        let mut oy = [0.0f64; 2];
        let n = unsafe {
            psy_multi_bubble_deflect(
                cursors.as_ptr(),
                2,
                bubbles.as_ptr(),
                3,
                ox.as_mut_ptr(),
                oy.as_mut_ptr(),
            )
        };
        assert_eq!(n, 2);
        // Cursor 0 is clamped to [0, 130]
        assert!(ox[0] >= 0.0 && ox[0] <= 130.0);
        assert!(oy[0] >= 0.0 && oy[0] <= 130.0);
        // Cursor 1 (unleased) must be pushed outside both active bubbles (safe radii 46 and 36)
        let d0 = ((ox[1] - 100.0).powi(2) + (oy[1] - 100.0).powi(2)).sqrt();
        let d1 = ((ox[1] - 140.0).powi(2) + (oy[1] - 100.0).powi(2)).sqrt();
        assert!(d0 >= 45.999, "d0={d0}");
        assert!(d1 >= 35.999, "d1={d1}");
    }

    #[test]
    fn taint_rate_check_bitmasks() {
        let ts = [1_000.0, 2_000.0, 5_000.0, 10_000.0];
        let mut cnt = 0u32;
        assert_eq!(
            unsafe { psy_taint_rate_check(ts.as_ptr(), 4, 10_000.0, 5_000.0, 3, 2, 4, &mut cnt) },
            0
        );
        assert_eq!(cnt, 2); // 5_000 and 10_000

        // Rate breach only (1)
        assert_eq!(
            unsafe { psy_taint_rate_check(ts.as_ptr(), 4, 10_000.0, 9_000.0, 4, 4, 4, &mut cnt) },
            1
        );
        assert_eq!(cnt, 4);

        // Fanout breach only (2)
        assert_eq!(
            unsafe { psy_taint_rate_check(ts.as_ptr(), 4, 10_000.0, 4_000.0, 3, 5, 4, &mut cnt) },
            2
        );
        assert_eq!(cnt, 1);

        // Both breaches (3)
        assert_eq!(
            unsafe { psy_taint_rate_check(ts.as_ptr(), 4, 10_000.0, 9_000.0, 4, 5, 4, &mut cnt) },
            3
        );
        assert_eq!(cnt, 4);
    }

    #[test]
    fn ffi_helpers_reject_overlap_and_short_checked_buffers() {
        let mut buf = [0u8; 64];
        unsafe {
            // Overlapping src and out in psy_sha256_bytes must fail.
            assert_eq!(psy_sha256_bytes(buf.as_ptr(), 32, buf.as_mut_ptr()), -1);

            // Short checked buffers must fail cleanly.
            let mut out = [0u8; 12];
            assert_eq!(
                psy_rgb_crop_and_downscale_checked(
                    buf.as_ptr(),
                    4,
                    4,
                    4,
                    0,
                    0,
                    2,
                    2,
                    2,
                    2,
                    out.as_mut_ptr(),
                    out.len(),
                ),
                -1
            );
            assert_eq!(
                psy_settle_frame_eval_checked(
                    buf.as_ptr(),
                    4,
                    buf.as_ptr(),
                    4,
                    4,
                    4,
                    0.99,
                    1.0,
                    std::ptr::null_mut(),
                    std::ptr::null_mut(),
                ),
                -1
            );
            assert_eq!(
                psy_shadow_ssim_gate_checked(
                    buf.as_ptr(),
                    4,
                    buf.as_ptr(),
                    4,
                    4,
                    4,
                    0.98,
                    std::ptr::null_mut(),
                ),
                -1
            );
        }
        assert!(ranges_disjoint(
            buf.as_ptr(),
            16,
            unsafe { buf.as_ptr().add(16) },
            16
        ));
        assert!(!ranges_disjoint(
            buf.as_ptr(),
            16,
            unsafe { buf.as_ptr().add(8) },
            16
        ));
    }
}
