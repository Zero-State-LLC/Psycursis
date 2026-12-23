//! Psycursis v8.2.0 ("Apex Hardened") native desktop click-through overlay daemon.
//!
//! Subscribes to `GET /events` SSE stream from Psycursis and composites glowing multi-cursor
//! arrows, halos, and Co-Op Shield via `psycursis_core::render_overlay_rgba`.
//! Supports `--probe`, `--headless --dump-ppm <path>`, and live SSE streaming.

use std::collections::HashMap;
use std::env;
use std::fs;
use std::io::{BufRead, BufReader, Read, Write};
use std::net::TcpStream;
use std::time::Duration;

use psycursis_core::json::JsonValue;
use psycursis_core::{
    render_overlay_rgba, render_overlay_rgba_into, PsyOverlayCursor, PSY_ABI_VERSION,
};

const MAX_OVERLAY_DIM: usize = 16_384;
const MAX_OVERLAY_PIXELS: usize = 67_108_864;
const MAX_SSE_LINE_BYTES: usize = 65_536;

fn validate_overlay_dims(width: usize, height: usize) -> Result<usize, String> {
    if width == 0 || height == 0 {
        return Err(format!("invalid overlay dimensions: {width}x{height}"));
    }
    if width > MAX_OVERLAY_DIM || height > MAX_OVERLAY_DIM {
        return Err(format!(
            "overlay dimensions {width}x{height} exceed max {MAX_OVERLAY_DIM}"
        ));
    }
    let pixels = width
        .checked_mul(height)
        .ok_or_else(|| "overlay pixel count overflow".to_string())?;
    if pixels > MAX_OVERLAY_PIXELS {
        return Err(format!(
            "overlay pixel count {pixels} exceeds max {MAX_OVERLAY_PIXELS}"
        ));
    }
    pixels
        .checked_mul(4)
        .ok_or_else(|| "overlay byte size overflow".to_string())
}

fn read_line_bounded<R: BufRead>(
    reader: &mut R,
    max_bytes: usize,
) -> Result<Option<String>, &'static str> {
    let mut line = String::new();
    let n = reader
        .by_ref()
        .take(max_bytes as u64 + 1)
        .read_line(&mut line)
        .map_err(|_| "read_error")?;
    if n == 0 {
        return Ok(None);
    }
    if n > max_bytes || (line.len() == max_bytes && !line.ends_with('\n')) {
        return Err("line_too_long");
    }
    Ok(Some(line))
}

#[cfg(target_os = "windows")]
#[allow(dead_code, non_snake_case, clippy::upper_case_acronyms)]
mod win32_clickthrough {
    use std::ffi::c_void;

    pub const WS_EX_LAYERED: u32 = 0x0008_0000;
    pub const WS_EX_TRANSPARENT: u32 = 0x0000_0020;
    pub const WS_EX_TOPMOST: u32 = 0x0000_0008;
    pub const WS_EX_TOOLWINDOW: u32 = 0x0000_0080;
    pub const WS_POPUP: u32 = 0x8000_0000;
    pub const CLICK_THROUGH_EXSTYLE: u32 =
        WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_TOPMOST | WS_EX_TOOLWINDOW;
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
        for (src, dst) in rgba
            .as_chunks::<4>()
            .0
            .iter()
            .zip(out.as_chunks_mut::<4>().0.iter_mut())
        {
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
        "win32_layered_transparent"
    }
    #[cfg(target_os = "macos")]
    {
        "appkit_nswindow_ignores_mouse"
    }
    #[cfg(target_os = "linux")]
    {
        if env::var("WAYLAND_DISPLAY")
            .map(|s| !s.is_empty())
            .unwrap_or(false)
        {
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
    let rgb_len = width
        .checked_mul(height)
        .and_then(|v| v.checked_mul(3))
        .ok_or_else(|| "PPM byte size overflow".to_string())?;
    let mut out = format!("P6\n{} {}\n255\n", width, height).into_bytes();
    out.reserve(rgb_len);
    for px in rgba.as_chunks::<4>().0 {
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

fn parse_sse_cursor_event(json: &str) -> Option<(String, f64, f64, u8)> {
    let val = JsonValue::parse(json).ok()?;
    let cid = val
        .get("cursor_id")
        .and_then(JsonValue::as_str)?
        .to_string();
    let x = val.get("x").and_then(JsonValue::as_f64)?;
    let y = val.get("y").and_then(JsonValue::as_f64)?;
    let is_esc = val.get("escalated").and_then(JsonValue::as_bool) == Some(true)
        || val.get("status").and_then(JsonValue::as_str) == Some("escalated")
        || val.get("event").and_then(JsonValue::as_str) == Some("escalated")
        || val.get("state").and_then(JsonValue::as_str) == Some("escalated");
    Some((cid, x, y, if is_esc { 1 } else { 0 }))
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
    for px in rgba.as_chunks::<4>().0 {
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
        "{{\"ok\":true,\"mode\":\"headless\",\"version\":\"8.2.0\",\"abi_version\":{},\"width\":{},\"height\":{},\"cursors\":{},\"opaque_pixels\":{},\"dump_ppm\":\"{}\"}}",
        PSY_ABI_VERSION,
        width,
        height,
        cursors.len(),
        non_empty,
        dump_ppm.unwrap_or("").replace('\\', "\\\\").replace('"', "\\\"")
    );
}

fn run_sse_loop(host: &str, port: usize, width: usize, height: usize, max_events: usize) {
    let buf_bytes = match validate_overlay_dims(width, height) {
        Ok(b) => b,
        Err(e) => {
            eprintln!("overlay dimension error: {}", e);
            std::process::exit(1);
        }
    };
    let addr = format!("{}:{}", host, port);
    let mut stream = match TcpStream::connect(&addr) {
        Ok(s) => s,
        Err(e) => {
            eprintln!("overlay failed to connect to {}: {}", addr, e);
            std::process::exit(1);
        }
    };
    let _ = stream.set_read_timeout(Some(Duration::from_secs(30)));
    let _ = stream.set_write_timeout(Some(Duration::from_secs(10)));
    let req = format!(
        "GET /events HTTP/1.1\r\nHost: {}\r\nAccept: text/event-stream\r\nConnection: keep-alive\r\n\r\n",
        addr
    );
    if let Err(e) = stream.write_all(req.as_bytes()) {
        eprintln!("overlay write failed: {}", e);
        std::process::exit(1);
    }
    let mut reader = BufReader::new(stream);
    let status_line = match read_line_bounded(&mut reader, MAX_SSE_LINE_BYTES) {
        Ok(Some(line)) => line,
        _ => {
            eprintln!("overlay failed to read HTTP status line");
            std::process::exit(1);
        }
    };
    if !status_line.contains(" 200") {
        eprintln!("overlay expected HTTP 200, got {}", status_line.trim());
        std::process::exit(1);
    }
    for _ in 0..128 {
        match read_line_bounded(&mut reader, MAX_SSE_LINE_BYTES) {
            Ok(Some(line)) if line == "\r\n" || line == "\n" => break,
            Ok(Some(_)) => {}
            _ => {
                eprintln!("overlay invalid HTTP headers");
                std::process::exit(1);
            }
        }
    }
    let mut cursors: HashMap<String, PsyOverlayCursor> = HashMap::new();
    let mut scratch_rgba = vec![0u8; buf_bytes];
    let mut seen = 0usize;
    loop {
        let line = match read_line_bounded(&mut reader, MAX_SSE_LINE_BYTES) {
            Ok(Some(l)) => l,
            Ok(None) => break,
            Err("line_too_long") => continue,
            Err(_) => break,
        };
        if !line.starts_with("data:") {
            continue;
        }
        let json = line.trim_start_matches("data:").trim();
        if let Some((cid, x, y, is_esc)) = parse_sse_cursor_event(json) {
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
            let _written = render_overlay_rgba_into(
                width,
                height,
                &list,
                0.0,
                0.0,
                0.0,
                false,
                &mut scratch_rgba,
            );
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
            "{{\"ok\":true,\"name\":\"psycursis-overlay\",\"version\":\"8.2.0\",\"abi_version\":{},\"os\":\"{}\",\"click_through_backend\":\"{}\",\"sse_target\":\"http://{}:{}/events\"}}",
            PSY_ABI_VERSION,
            env::consts::OS,
            detect_backend(),
            host,
            port
        );
        return;
    }
    if args.iter().any(|a| a == "--headless") {
        if let Err(e) = validate_overlay_dims(width, height) {
            eprintln!("overlay dimension error: {}", e);
            std::process::exit(1);
        }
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
            x: 80.0,
            y: 60.0,
            r: 34,
            g: 211,
            b: 238,
            is_esc: 0,
            _pad: 0,
        }];
        let rgba = render_overlay_rgba(160, 120, &cursors, 80.0, 60.0, 40.0, true);
        assert!(rgba.as_chunks::<4>().0.iter().any(|px| px[3] > 180));
    }

    #[test]
    fn test_parse_sse_cursor_event_real_json() {
        // String value containing "\"escalated\"" must NOT set is_esc
        let normal = r#"{"cursor_id":"c1","x":12.5,"y":-4.25e1,"note":"\"escalated\""}"#;
        let (cid, x, y, esc) = parse_sse_cursor_event(normal).unwrap();
        assert_eq!(cid, "c1");
        assert!((x - 12.5).abs() < 1e-9);
        assert!((y + 42.5).abs() < 1e-9);
        assert_eq!(esc, 0);

        // Actual escalated boolean / status sets is_esc = 1
        let escalated = r#"{"cursor_id":"c2","x":100,"y":200,"escalated":true}"#;
        assert_eq!(parse_sse_cursor_event(escalated).unwrap().3, 1);

        let status_esc = r#"{"cursor_id":"c3","x":10,"y":20,"status":"escalated"}"#;
        assert_eq!(parse_sse_cursor_event(status_esc).unwrap().3, 1);

        // Malformed JSON rejected
        assert!(parse_sse_cursor_event("{bad").is_none());
    }
}
