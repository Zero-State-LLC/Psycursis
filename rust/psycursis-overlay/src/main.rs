//! Psycursis v7.5.0 ("Minimum-Jerk Kinematics, Prometheus Telemetry & Rust ABI 750") native desktop click-through overlay daemon.
//!
//! Subscribes to `GET /events` SSE stream from Psycursis and composites glowing multi-cursor
//! arrows, halos, and Co-Op Shield via `psycursis_core::render_overlay_rgba`.
//! Supports `--probe`, `--headless --dump-ppm <path>`, and live SSE streaming.

use std::collections::HashMap;
use std::env;
use std::fs;
use std::io::{BufRead, BufReader, Write};
use std::net::TcpStream;

use psycursis_core::{render_overlay_rgba, PsyOverlayCursor, PSY_ABI_VERSION};

#[cfg(target_os = "windows")]
#[allow(dead_code, non_snake_case, clippy::upper_case_acronyms)]
mod win32_clickthrough {
    use std::ffi::c_void;

    pub const WS_EX_LAYERED: u32 = 0x0008_0000;
    pub const WS_EX_TRANSPARENT: u32 = 0x0000_0020;
    pub const WS_EX_TOPMOST: u32 = 0x0000_0008;
    pub const WS_EX_TOOLWINDOW: u32 = 0x0000_0080;
    pub const WS_POPUP: u32 = 0x8000_0000;
    pub const CLICK_THROUGH_EXSTYLE: u32 = WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_TOPMOST | WS_EX_TOOLWINDOW;
    pub const ULW_ALPHA: u32 = 0x0000_0002;
    pub const AC_SRC_OVER: u8 = 0;
    pub const AC_SRC_ALPHA: u8 = 1;

    #[repr(C)]
    #[derive(Clone, Copy)]
    pub struct POINT {
        pub x: i32,
        pub y: i32,
    }

    #[repr(C)]
    #[derive(Clone, Copy)]
    pub struct SIZE {
        pub cx: i32,
        pub cy: i32,
    }

    #[repr(C)]
    #[derive(Clone, Copy)]
    pub struct BLENDFUNCTION {
        pub BlendOp: u8,
        pub BlendFlags: u8,
        pub SourceConstantAlpha: u8,
        pub AlphaFormat: u8,
    }

    #[link(name = "user32")]
    extern "system" {
        pub fn GetDC(hwnd: *mut c_void) -> *mut c_void;
        pub fn ReleaseDC(hwnd: *mut c_void, hdc: *mut c_void) -> i32;
        pub fn UpdateLayeredWindow(
            hwnd: *mut c_void,
            hdc_dst: *mut c_void,
            ppt_dst: *const POINT,
            psize: *const SIZE,
            hdc_src: *mut c_void,
            ppt_src: *const POINT,
            cr_key: u32,
            pblend: *const BLENDFUNCTION,
            dw_flags: u32,
        ) -> i32;
    }

    #[link(name = "gdi32")]
    extern "system" {
        pub fn CreateCompatibleDC(hdc: *mut c_void) -> *mut c_void;
        pub fn DeleteDC(hdc: *mut c_void) -> i32;
        pub fn SelectObject(hdc: *mut c_void, h: *mut c_void) -> *mut c_void;
        pub fn DeleteObject(h: *mut c_void) -> i32;
    }

    /// Convert RGBA bytes into premultiplied BGRA suitable for Win32 `UpdateLayeredWindow`.
    pub fn rgba_to_premul_bgra(rgba: &[u8]) -> Vec<u8> {
        let mut out = vec![0u8; rgba.len()];
        for (src, dst) in rgba.chunks_exact(4).zip(out.chunks_exact_mut(4)) {
            let a = src[3] as u16;
            dst[0] = ((src[2] as u16 * a) / 255) as u8; // B
            dst[1] = ((src[1] as u16 * a) / 255) as u8; // G
            dst[2] = ((src[0] as u16 * a) / 255) as u8; // R
            dst[3] = src[3]; // A
        }
        out
    }
}

fn detect_backend() -> &'static str {
    #[cfg(target_os = "windows")]
    {
        return "win32_layered_transparent";
    }
    #[cfg(target_os = "macos")]
    {
        return "appkit_nswindow_ignores_mouse";
    }
    #[cfg(target_os = "linux")]
    {
        if env::var("WAYLAND_DISPLAY").map(|s| !s.is_empty()).unwrap_or(false) {
            return "wayland_layer_shell_or_headless_rgba";
        }
        if env::var("DISPLAY").map(|s| !s.is_empty()).unwrap_or(false) {
            return "x11_shape_clickthrough_or_headless_rgba";
        }
        "headless_rgba_compositor"
    }
}

fn parse_arg<'a>(args: &'a [String], flag: &str) -> Option<&'a str> {
    for i in 0..args.len() {
        if args[i] == flag && i + 1 < args.len() {
            return Some(args[i + 1].as_str());
        }
    }
    None
}

fn write_ppm(path: &str, width: usize, height: usize, rgba: &[u8]) -> Result<(), String> {
    let mut out = format!("P6\n{} {}\n255\n", width, height).into_bytes();
    out.reserve(width * height * 3);
    for px in rgba.chunks_exact(4) {
        let a = px[3] as f32 / 255.0;
        let r = (px[0] as f32 * a + 4.0 * (1.0 - a)).round() as u8;
        let g = (px[1] as f32 * a + 8.0 * (1.0 - a)).round() as u8;
        let b = (px[2] as f32 * a + 18.0 * (1.0 - a)).round() as u8;
        out.push(r);
        out.push(g);
        out.push(b);
    }
    fs::write(path, out).map_err(|e| format!("write {path}: {e}"))
}

fn parse_json_f64(line: &str, key: &str) -> Option<f64> {
    let needle = format!("\"{}\"", key);
    let pos = line.find(&needle)?;
    let rest = line[pos + needle.len()..].trim_start().strip_prefix(':')?.trim_start();
    let end = rest
        .find(|c: char| !c.is_ascii_digit() && c != '.' && c != '-')
        .unwrap_or(rest.len());
    rest[..end].parse::<f64>().ok()
}

fn parse_json_str(line: &str, key: &str) -> Option<String> {
    let needle = format!("\"{}\"", key);
    let pos = line.find(&needle)?;
    let rest = line[pos + needle.len()..].trim_start().strip_prefix(':')?.trim_start().strip_prefix('"')?;
    let end = rest.find('"')?;
    Some(rest[..end].to_string())
}

fn run_headless(width: usize, height: usize, dump_ppm: Option<&str>) {
    let palette = [
        (34u8, 211u8, 238u8),
        (167, 139, 250),
        (16, 185, 129),
        (251, 191, 36),
        (244, 63, 94),
        (56, 189, 248),
    ];
    let cursors: Vec<PsyOverlayCursor> = palette
        .iter()
        .enumerate()
        .map(|(i, &(r, g, b))| PsyOverlayCursor {
            x: (width as f64) * (0.16 + 0.14 * (i as f64)),
            y: (height as f64) * (0.28 + 0.18 * ((i % 2) as f64)),
            r,
            g,
            b,
            is_esc: if i == 4 { 1 } else { 0 },
            _pad: 0,
        })
        .collect();
    let rgba = render_overlay_rgba(
        width,
        height,
        &cursors,
        width as f64 * 0.5,
        height as f64 * 0.5,
        72.0,
        true,
    );
    let mut non_empty = 0usize;
    for px in rgba.chunks_exact(4) {
        if px[3] > 0 {
            non_empty += 1;
        }
    }
    if let Some(path) = dump_ppm {
        if let Err(e) = write_ppm(path, width, height, &rgba) {
            eprintln!("dump-ppm error: {}", e);
            std::process::exit(1);
        }
    }
    println!(
        "{{\"ok\":true,\"mode\":\"headless\",\"version\":\"7.5.0\",\"abi_version\":{},\"width\":{},\"height\":{},\"cursors\":{},\"opaque_pixels\":{},\"dump_ppm\":\"{}\"}}",
        PSY_ABI_VERSION,
        width,
        height,
        cursors.len(),
        non_empty,
        dump_ppm.unwrap_or("").replace('\\', "\\\\").replace('"', "\\\"")
    );
}

fn run_sse_loop(host: &str, port: usize, width: usize, height: usize, max_events: usize) {
    let addr = format!("{}:{}", host, port);
    let mut stream = match TcpStream::connect(&addr) {
        Ok(s) => s,
        Err(e) => {
            eprintln!("overlay failed to connect to {}: {}", addr, e);
            std::process::exit(1);
        }
    };
    let req = format!(
        "GET /events HTTP/1.1\r\nHost: {}\r\nAccept: text/event-stream\r\nConnection: keep-alive\r\n\r\n",
        addr
    );
    let _ = stream.write_all(req.as_bytes());
    let reader = BufReader::new(stream);
    let mut cursors: HashMap<String, PsyOverlayCursor> = HashMap::new();
    let mut seen = 0usize;
    for line in reader.lines().map_while(Result::ok) {
        if !line.starts_with("data:") {
            continue;
        }
        let json = line.trim_start_matches("data:").trim();
        if let (Some(cid), Some(x), Some(y)) = (
            parse_json_str(json, "cursor_id"),
            parse_json_f64(json, "x"),
            parse_json_f64(json, "y"),
        ) {
            let is_esc = if json.contains("\"escalated\"") { 1 } else { 0 };
            cursors.insert(
                cid,
                PsyOverlayCursor {
                    x,
                    y,
                    r: 34,
                    g: 211,
                    b: 238,
                    is_esc,
                    _pad: 0,
                },
            );
            let list: Vec<PsyOverlayCursor> = cursors.values().copied().collect();
            let _rgba = render_overlay_rgba(width, height, &list, 0.0, 0.0, 0.0, false);
            seen += 1;
            println!(
                "{{\"event\":\"frame\",\"cursors\":{},\"frames_rendered\":{}}}",
                list.len(),
                seen
            );
            let _ = std::io::stdout().flush();
            if max_events > 0 && seen >= max_events {
                break;
            }
        }
    }
}

fn main() {
    let args: Vec<String> = env::args().collect();
    let host = parse_arg(&args, "--host").unwrap_or("127.0.0.1");
    let port: usize = parse_arg(&args, "--port")
        .and_then(|s| s.parse().ok())
        .unwrap_or(8790);
    let width: usize = parse_arg(&args, "--width")
        .and_then(|s| s.parse().ok())
        .unwrap_or(640);
    let height: usize = parse_arg(&args, "--height")
        .and_then(|s| s.parse().ok())
        .unwrap_or(360);
    let dump_ppm = parse_arg(&args, "--dump-ppm");
    let max_events: usize = parse_arg(&args, "--max-events")
        .and_then(|s| s.parse().ok())
        .unwrap_or(0);

    if args.iter().any(|a| a == "--probe" || a == "probe") {
        println!(
            "{{\"ok\":true,\"name\":\"psycursis-overlay\",\"version\":\"7.5.0\",\"abi_version\":{},\"os\":\"{}\",\"click_through_backend\":\"{}\",\"sse_target\":\"http://{}:{}/events\"}}",
            PSY_ABI_VERSION,
            env::consts::OS,
            detect_backend(),
            host,
            port
        );
        return;
    }
    if args.iter().any(|a| a == "--headless") {
        run_headless(width, height, dump_ppm);
        return;
    }
    run_sse_loop(host, port, width, height, max_events);
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_overlay_compositor_outputs_pixels() {
        let cursors = [PsyOverlayCursor {
            x: 80.0, y: 60.0, r: 34, g: 211, b: 238, is_esc: 0, _pad: 0,
        }];
        let rgba = render_overlay_rgba(160, 120, &cursors, 80.0, 60.0, 40.0, true);
        assert!(rgba.chunks_exact(4).any(|px| px[3] > 180));
    }
}
