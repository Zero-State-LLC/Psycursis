//! Psycursis native desktop click-through overlay daemon.
//!
//! Subscribes to `GET /events` SSE stream from Psycursis and composites glowing multi-cursor
//! arrows, halos, Pawl ratchet escalations, and Co-Op Shield via
//! `psycursis_core::render_overlay_rgba`.
//!
//! On Windows, creates a real topmost click-through layered popup window
//! (`WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_TOPMOST | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE`)
//! and presents premultiplied BGRA frames via `UpdateLayeredWindow`.
//! Supports `--probe`, `--headless --dump-ppm <path>`, `--no-window`, and live SSE streaming.

use std::collections::HashMap;
use std::env;
use std::fs;
use std::io::{BufRead, BufReader, Read, Write};
use std::net::TcpStream;
use std::sync::mpsc;
use std::thread;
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

/// Convert RGBA bytes into premultiplied BGRA into `out` (zero allocation per frame).
#[cfg(any(target_os = "windows", test))]
fn rgba_to_premul_bgra(rgba: &[u8], out: &mut [u8]) {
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
}

#[derive(Debug, Clone, PartialEq)]
enum OverlayEvent {
    Cursor {
        id: String,
        x: f64,
        y: f64,
        is_esc: u8,
    },
    PawlGate {
        id: String,
        blocked: bool,
    },
    HumanBubble {
        x: f64,
        y: f64,
        radius: f64,
        active: bool,
    },
}

fn parse_sse_event(json: &str) -> Option<OverlayEvent> {
    let val = JsonValue::parse(json).ok()?;
    let top_type = val.get("type").and_then(JsonValue::as_str).unwrap_or("");
    // Unwrap Psycursis EventBus envelope {"seq":..,"type":"...","data":{...}} when present.
    let payload = val.get("data").unwrap_or(&val);

    if top_type == "pawl_gate" || payload.get("tool").and_then(JsonValue::as_str) == Some("pawl") {
        let id = payload
            .get("cursor_id")
            .and_then(JsonValue::as_str)
            .map(|s| s.to_string())
            .or_else(|| {
                payload
                    .get("pointer_id")
                    .and_then(JsonValue::as_f64)
                    .map(|p| format!("p{}", p as i64))
            })
            .unwrap_or_else(|| "p101".to_string());
        let status = payload
            .get("status")
            .and_then(JsonValue::as_str)
            .unwrap_or("pass");
        let blocked = payload.get("blocked").and_then(JsonValue::as_bool) == Some(true)
            || (status != "pass" && status != "ok");
        return Some(OverlayEvent::PawlGate { id, blocked });
    }

    if top_type == "human_bubble"
        || (payload.get("radius").is_some() && payload.get("active").is_some())
    {
        let x = payload.get("x").and_then(JsonValue::as_f64).unwrap_or(0.0);
        let y = payload.get("y").and_then(JsonValue::as_f64).unwrap_or(0.0);
        let radius = payload
            .get("radius")
            .and_then(JsonValue::as_f64)
            .unwrap_or(0.0);
        let active = payload
            .get("active")
            .and_then(JsonValue::as_bool)
            .unwrap_or(false);
        return Some(OverlayEvent::HumanBubble {
            x,
            y,
            radius,
            active,
        });
    }

    let cid = payload
        .get("cursor_id")
        .and_then(JsonValue::as_str)?
        .to_string();
    let x = payload.get("x").and_then(JsonValue::as_f64)?;
    let y = payload.get("y").and_then(JsonValue::as_f64)?;
    let is_esc = payload.get("escalated").and_then(JsonValue::as_bool) == Some(true)
        || payload.get("status").and_then(JsonValue::as_str) == Some("escalated")
        || payload.get("event").and_then(JsonValue::as_str) == Some("escalated")
        || payload.get("state").and_then(JsonValue::as_str) == Some("escalated");
    Some(OverlayEvent::Cursor {
        id: cid,
        x,
        y,
        is_esc: if is_esc { 1 } else { 0 },
    })
}

#[cfg(target_os = "windows")]
#[allow(dead_code, non_snake_case, clippy::upper_case_acronyms)]
mod win32_clickthrough {
    use std::ffi::c_void;
    use std::ptr;

    pub const WS_EX_LAYERED: u32 = 0x0008_0000;
    pub const WS_EX_TRANSPARENT: u32 = 0x0000_0020;
    pub const WS_EX_TOPMOST: u32 = 0x0000_0008;
    pub const WS_EX_TOOLWINDOW: u32 = 0x0000_0080;
    pub const WS_EX_NOACTIVATE: u32 = 0x0800_0000;
    pub const WS_POPUP: u32 = 0x8000_0000;
    pub const CLICK_THROUGH_EXSTYLE: u32 =
        WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_TOPMOST | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE;

    pub const ULW_ALPHA: u32 = 0x0000_0002;
    pub const AC_SRC_OVER: u8 = 0;
    pub const AC_SRC_ALPHA: u8 = 1;
    pub const BI_RGB: u32 = 0;
    pub const DIB_RGB_COLORS: u32 = 0;
    pub const PM_REMOVE: u32 = 0x0001;
    pub const SW_SHOWNOACTIVATE: i32 = 4;
    pub const WM_DESTROY: u32 = 0x0002;
    pub const WM_QUIT: u32 = 0x0012;
    pub const SM_XVIRTUALSCREEN: i32 = 76;
    pub const SM_YVIRTUALSCREEN: i32 = 77;
    pub const SM_CXVIRTUALSCREEN: i32 = 78;
    pub const SM_CYVIRTUALSCREEN: i32 = 79;

    type WndProc = Option<
        unsafe extern "system" fn(
            hwnd: *mut c_void,
            msg: u32,
            wparam: usize,
            lparam: isize,
        ) -> isize,
    >;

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

    #[repr(C)]
    pub struct WNDCLASSEXW {
        pub cbSize: u32,
        pub style: u32,
        pub lpfnWndProc: WndProc,
        pub cbClsExtra: i32,
        pub cbWndExtra: i32,
        pub hInstance: *mut c_void,
        pub hIcon: *mut c_void,
        pub hCursor: *mut c_void,
        pub hbrBackground: *mut c_void,
        pub lpszMenuName: *const u16,
        pub lpszClassName: *const u16,
        pub hIconSm: *mut c_void,
    }

    #[repr(C)]
    pub struct MSG {
        pub hwnd: *mut c_void,
        pub message: u32,
        pub wParam: usize,
        pub lParam: isize,
        pub time: u32,
        pub pt: POINT,
    }

    #[repr(C)]
    pub struct BITMAPINFOHEADER {
        pub biSize: u32,
        pub biWidth: i32,
        pub biHeight: i32,
        pub biPlanes: u16,
        pub biBitCount: u16,
        pub biCompression: u32,
        pub biSizeImage: u32,
        pub biXPelsPerMeter: i32,
        pub biYPelsPerMeter: i32,
        pub biClrUsed: u32,
        pub biClrImportant: u32,
    }

    #[repr(C)]
    pub struct BITMAPINFO {
        pub bmiHeader: BITMAPINFOHEADER,
        pub bmiColors: [u32; 1],
    }

    #[link(name = "kernel32")]
    extern "system" {
        pub fn GetModuleHandleW(lpModuleName: *const u16) -> *mut c_void;
    }

    #[link(name = "user32")]
    extern "system" {
        pub fn RegisterClassExW(lpwcx: *const WNDCLASSEXW) -> u16;
        pub fn CreateWindowExW(
            dwExStyle: u32,
            lpClassName: *const u16,
            lpWindowName: *const u16,
            dwStyle: u32,
            x: i32,
            y: i32,
            nWidth: i32,
            nHeight: i32,
            hWndParent: *mut c_void,
            hMenu: *mut c_void,
            hInstance: *mut c_void,
            lpParam: *mut c_void,
        ) -> *mut c_void;
        pub fn ShowWindow(hWnd: *mut c_void, nCmdShow: i32) -> i32;
        pub fn DestroyWindow(hWnd: *mut c_void) -> i32;
        pub fn DefWindowProcW(hWnd: *mut c_void, msg: u32, wParam: usize, lParam: isize) -> isize;
        pub fn PostQuitMessage(nExitCode: i32);
        pub fn PeekMessageW(
            lpMsg: *mut MSG,
            hWnd: *mut c_void,
            wMsgFilterMin: u32,
            wMsgFilterMax: u32,
            wRemoveMsg: u32,
        ) -> i32;
        pub fn TranslateMessage(lpMsg: *const MSG) -> i32;
        pub fn DispatchMessageW(lpMsg: *const MSG) -> isize;
        pub fn GetSystemMetrics(nIndex: i32) -> i32;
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
        pub fn CreateDIBSection(
            hdc: *mut c_void,
            pbmi: *const BITMAPINFO,
            usage: u32,
            ppvBits: *mut *mut c_void,
            hSection: *mut c_void,
            offset: u32,
        ) -> *mut c_void;
    }

    unsafe extern "system" fn wnd_proc(
        hwnd: *mut c_void,
        msg: u32,
        wparam: usize,
        lparam: isize,
    ) -> isize {
        if msg == WM_DESTROY {
            unsafe { PostQuitMessage(0) };
            return 0;
        }
        unsafe { DefWindowProcW(hwnd, msg, wparam, lparam) }
    }

    fn utf16_nul(s: &str) -> Vec<u16> {
        s.encode_utf16().chain(std::iter::once(0)).collect()
    }

    pub fn virtual_screen_bounds() -> (i32, i32, usize, usize) {
        unsafe {
            let x = GetSystemMetrics(SM_XVIRTUALSCREEN);
            let y = GetSystemMetrics(SM_YVIRTUALSCREEN);
            let w = GetSystemMetrics(SM_CXVIRTUALSCREEN);
            let h = GetSystemMetrics(SM_CYVIRTUALSCREEN);
            if w > 0 && h > 0 {
                (x, y, w as usize, h as usize)
            } else {
                (0, 0, 1920, 1080)
            }
        }
    }

    pub struct Win32LayeredOverlay {
        hwnd: *mut c_void,
        mem_dc: *mut c_void,
        dib_bmp: *mut c_void,
        old_obj: *mut c_void,
        dib_bits: *mut u8,
        origin_x: i32,
        origin_y: i32,
        width: usize,
        height: usize,
    }

    impl Win32LayeredOverlay {
        pub fn new(
            origin_x: i32,
            origin_y: i32,
            width: usize,
            height: usize,
        ) -> Result<Self, String> {
            let class_name = utf16_nul("PsycursisClickThroughOverlay");
            let window_title = utf16_nul("Psycursis Overlay");
            let hinstance = unsafe { GetModuleHandleW(ptr::null()) };

            let wc = WNDCLASSEXW {
                cbSize: std::mem::size_of::<WNDCLASSEXW>() as u32,
                style: 0,
                lpfnWndProc: Some(wnd_proc),
                cbClsExtra: 0,
                cbWndExtra: 0,
                hInstance: hinstance,
                hIcon: ptr::null_mut(),
                hCursor: ptr::null_mut(),
                hbrBackground: ptr::null_mut(),
                lpszMenuName: ptr::null(),
                lpszClassName: class_name.as_ptr(),
                hIconSm: ptr::null_mut(),
            };
            // Ignore ERROR_CLASS_ALREADY_EXISTS if re-created inside the same process.
            let _atom = unsafe { RegisterClassExW(&wc) };

            let hwnd = unsafe {
                CreateWindowExW(
                    CLICK_THROUGH_EXSTYLE,
                    class_name.as_ptr(),
                    window_title.as_ptr(),
                    WS_POPUP,
                    origin_x,
                    origin_y,
                    width as i32,
                    height as i32,
                    ptr::null_mut(),
                    ptr::null_mut(),
                    hinstance,
                    ptr::null_mut(),
                )
            };
            if hwnd.is_null() {
                return Err("CreateWindowExW failed for click-through overlay".to_string());
            }
            unsafe { ShowWindow(hwnd, SW_SHOWNOACTIVATE) };

            let screen_dc = unsafe { GetDC(ptr::null_mut()) };
            if screen_dc.is_null() {
                unsafe { DestroyWindow(hwnd) };
                return Err("GetDC(NULL) failed".to_string());
            }
            let mem_dc = unsafe { CreateCompatibleDC(screen_dc) };
            if mem_dc.is_null() {
                unsafe {
                    ReleaseDC(ptr::null_mut(), screen_dc);
                    DestroyWindow(hwnd);
                }
                return Err("CreateCompatibleDC failed".to_string());
            }

            let bmi = BITMAPINFO {
                bmiHeader: BITMAPINFOHEADER {
                    biSize: std::mem::size_of::<BITMAPINFOHEADER>() as u32,
                    biWidth: width as i32,
                    biHeight: -(height as i32), // top-down DIB
                    biPlanes: 1,
                    biBitCount: 32,
                    biCompression: BI_RGB,
                    biSizeImage: 0,
                    biXPelsPerMeter: 0,
                    biYPelsPerMeter: 0,
                    biClrUsed: 0,
                    biClrImportant: 0,
                },
                bmiColors: [0],
            };
            let mut bits: *mut c_void = ptr::null_mut();
            let dib_bmp = unsafe {
                CreateDIBSection(
                    screen_dc,
                    &bmi,
                    DIB_RGB_COLORS,
                    &mut bits,
                    ptr::null_mut(),
                    0,
                )
            };
            unsafe { ReleaseDC(ptr::null_mut(), screen_dc) };
            if dib_bmp.is_null() || bits.is_null() {
                unsafe {
                    DeleteDC(mem_dc);
                    DestroyWindow(hwnd);
                }
                return Err("CreateDIBSection failed".to_string());
            }
            let old_obj = unsafe { SelectObject(mem_dc, dib_bmp) };

            Ok(Self {
                hwnd,
                mem_dc,
                dib_bmp,
                old_obj,
                dib_bits: bits as *mut u8,
                origin_x,
                origin_y,
                width,
                height,
            })
        }

        pub fn present_rgba(&mut self, rgba: &[u8]) -> Result<(), String> {
            let expected = self.width * self.height * 4;
            if rgba.len() != expected {
                return Err(format!(
                    "RGBA buffer size mismatch: got {}, expected {}",
                    rgba.len(),
                    expected
                ));
            }
            let dst = unsafe { std::slice::from_raw_parts_mut(self.dib_bits, expected) };
            super::rgba_to_premul_bgra(rgba, dst);

            let pt_dst = POINT {
                x: self.origin_x,
                y: self.origin_y,
            };
            let sz = SIZE {
                cx: self.width as i32,
                cy: self.height as i32,
            };
            let pt_src = POINT { x: 0, y: 0 };
            let blend = BLENDFUNCTION {
                BlendOp: AC_SRC_OVER,
                BlendFlags: 0,
                SourceConstantAlpha: 255,
                AlphaFormat: AC_SRC_ALPHA,
            };
            let screen_dc = unsafe { GetDC(ptr::null_mut()) };
            if screen_dc.is_null() {
                return Err("GetDC(NULL) failed in present_rgba".to_string());
            }
            let ok = unsafe {
                UpdateLayeredWindow(
                    self.hwnd,
                    screen_dc,
                    &pt_dst,
                    &sz,
                    self.mem_dc,
                    &pt_src,
                    0,
                    &blend,
                    ULW_ALPHA,
                )
            };
            unsafe { ReleaseDC(ptr::null_mut(), screen_dc) };
            if ok == 0 {
                return Err("UpdateLayeredWindow returned FALSE".to_string());
            }
            Ok(())
        }

        pub fn pump_messages(&self) -> bool {
            let mut msg = MSG {
                hwnd: ptr::null_mut(),
                message: 0,
                wParam: 0,
                lParam: 0,
                time: 0,
                pt: POINT { x: 0, y: 0 },
            };
            unsafe {
                while PeekMessageW(&mut msg, ptr::null_mut(), 0, 0, PM_REMOVE) != 0 {
                    if msg.message == WM_QUIT {
                        return false;
                    }
                    TranslateMessage(&msg);
                    DispatchMessageW(&msg);
                }
            }
            true
        }
    }

    impl Drop for Win32LayeredOverlay {
        fn drop(&mut self) {
            unsafe {
                if !self.mem_dc.is_null() {
                    if !self.old_obj.is_null() {
                        SelectObject(self.mem_dc, self.old_obj);
                    }
                    if !self.dib_bmp.is_null() {
                        DeleteObject(self.dib_bmp);
                    }
                    DeleteDC(self.mem_dc);
                }
                if !self.hwnd.is_null() {
                    DestroyWindow(self.hwnd);
                }
            }
        }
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
        "{{\"ok\":true,\"mode\":\"headless\",\"version\":\"{}\",\"abi_version\":{},\"width\":{},\"height\":{},\"cursors\":{},\"opaque_pixels\":{},\"dump_ppm\":\"{}\"}}",
        env!("CARGO_PKG_VERSION"),
        PSY_ABI_VERSION,
        width,
        height,
        cursors.len(),
        non_empty,
        dump_ppm.unwrap_or("").replace('\\', "\\\\").replace('"', "\\\"")
    );
}

fn spawn_sse_reader(host: String, port: usize, tx: mpsc::Sender<OverlayEvent>) {
    thread::spawn(move || {
        let addr = format!("{}:{}", host, port);
        let mut stream = match TcpStream::connect(&addr) {
            Ok(s) => s,
            Err(e) => {
                eprintln!("overlay failed to connect to {}: {}", addr, e);
                return;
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
            return;
        }
        let mut reader = BufReader::new(stream);
        let status_line = match read_line_bounded(&mut reader, MAX_SSE_LINE_BYTES) {
            Ok(Some(line)) => line,
            _ => {
                eprintln!("overlay failed to read HTTP status line");
                return;
            }
        };
        if !status_line.contains(" 200") {
            eprintln!("overlay expected HTTP 200, got {}", status_line.trim());
            return;
        }
        for _ in 0..128 {
            match read_line_bounded(&mut reader, MAX_SSE_LINE_BYTES) {
                Ok(Some(line)) if line == "\r\n" || line == "\n" => break,
                Ok(Some(_)) => {}
                _ => {
                    eprintln!("overlay invalid HTTP headers");
                    return;
                }
            }
        }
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
            if let Some(ev) = parse_sse_event(json) {
                if tx.send(ev).is_err() {
                    break;
                }
            }
        }
    });
}

fn apply_event(
    ev: OverlayEvent,
    cursors: &mut HashMap<String, PsyOverlayCursor>,
    bubble: &mut (f64, f64, f64, bool),
) {
    match ev {
        OverlayEvent::Cursor { id, x, y, is_esc } => {
            cursors.insert(
                id,
                PsyOverlayCursor {
                    x,
                    y,
                    r: if is_esc == 1 { 239 } else { 34 },
                    g: if is_esc == 1 { 68 } else { 211 },
                    b: if is_esc == 1 { 68 } else { 238 },
                    is_esc,
                    _pad: 0,
                },
            );
        }
        OverlayEvent::PawlGate { id, blocked } => {
            if let Some(c) = cursors.get_mut(&id) {
                c.is_esc = if blocked { 1 } else { 0 };
                if blocked {
                    c.r = 239;
                    c.g = 68;
                    c.b = 68;
                } else {
                    c.r = 16;
                    c.g = 185;
                    c.b = 129;
                }
            }
        }
        OverlayEvent::HumanBubble {
            x,
            y,
            radius,
            active,
        } => {
            *bubble = (x, y, radius, active);
        }
    }
}

fn run_sse_loop(
    host: &str,
    port: usize,
    explicit_width: Option<usize>,
    explicit_height: Option<usize>,
    max_events: usize,
    no_window: bool,
) {
    #[cfg(target_os = "windows")]
    let (origin_x, origin_y, default_w, default_h) = if !no_window {
        win32_clickthrough::virtual_screen_bounds()
    } else {
        (0, 0, 640, 360)
    };
    #[cfg(not(target_os = "windows"))]
    let (_origin_x, _origin_y, default_w, default_h) = (0i32, 0i32, 640usize, 360usize);

    let width = explicit_width.unwrap_or(default_w);
    let height = explicit_height.unwrap_or(default_h);
    let buf_bytes = match validate_overlay_dims(width, height) {
        Ok(b) => b,
        Err(e) => {
            eprintln!("overlay dimension error: {}", e);
            std::process::exit(1);
        }
    };

    #[cfg(target_os = "windows")]
    let mut win_overlay = if !no_window {
        match win32_clickthrough::Win32LayeredOverlay::new(origin_x, origin_y, width, height) {
            Ok(w) => Some(w),
            Err(e) => {
                eprintln!("win32 overlay init failed (falling back headless): {}", e);
                None
            }
        }
    } else {
        None
    };
    #[cfg(not(target_os = "windows"))]
    let _ = no_window;

    let (tx, rx) = mpsc::channel::<OverlayEvent>();
    spawn_sse_reader(host.to_string(), port, tx);

    let mut cursors: HashMap<String, PsyOverlayCursor> = HashMap::new();
    let mut bubble = (0.0f64, 0.0f64, 0.0f64, false);
    let mut scratch_rgba = vec![0u8; buf_bytes];
    let mut seen = 0usize;

    loop {
        #[cfg(target_os = "windows")]
        if let Some(ref w) = win_overlay {
            if !w.pump_messages() {
                break;
            }
        }
        let first = match rx.recv_timeout(Duration::from_millis(16)) {
            Ok(ev) => ev,
            Err(mpsc::RecvTimeoutError::Timeout) => continue,
            Err(mpsc::RecvTimeoutError::Disconnected) => break,
        };
        apply_event(first, &mut cursors, &mut bubble);
        seen += 1;
        while let Ok(ev) = rx.try_recv() {
            apply_event(ev, &mut cursors, &mut bubble);
            seen += 1;
        }
        let list: Vec<PsyOverlayCursor> = cursors.values().copied().collect();
        let _written = render_overlay_rgba_into(
            width,
            height,
            &list,
            bubble.0,
            bubble.1,
            bubble.2,
            bubble.3,
            &mut scratch_rgba,
        );
        #[cfg(target_os = "windows")]
        if let Some(ref mut w) = win_overlay {
            if let Err(e) = w.present_rgba(&scratch_rgba) {
                eprintln!("win32 present_rgba failed: {}", e);
            }
        }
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

fn main() {
    let args: Vec<String> = env::args().collect();
    let host = parse_arg(&args, "--host").unwrap_or("127.0.0.1");
    let port: usize = parse_arg(&args, "--port")
        .and_then(|s| s.parse().ok())
        .unwrap_or(8790);
    let explicit_width: Option<usize> = parse_arg(&args, "--width").and_then(|s| s.parse().ok());
    let explicit_height: Option<usize> = parse_arg(&args, "--height").and_then(|s| s.parse().ok());
    let dump_ppm = parse_arg(&args, "--dump-ppm");
    let max_events: usize = parse_arg(&args, "--max-events")
        .and_then(|s| s.parse().ok())
        .unwrap_or(0);
    let no_window = args.iter().any(|a| a == "--no-window");

    if args.iter().any(|a| a == "--probe" || a == "probe") {
        println!(
            "{{\"ok\":true,\"name\":\"psycursis-overlay\",\"version\":\"{}\",\"abi_version\":{},\"os\":\"{}\",\"click_through_backend\":\"{}\",\"sse_target\":\"http://{}:{}/events\"}}",
            env!("CARGO_PKG_VERSION"),
            PSY_ABI_VERSION,
            env::consts::OS,
            detect_backend(),
            host,
            port
        );
        return;
    }
    if args.iter().any(|a| a == "--headless") {
        let width = explicit_width.unwrap_or(640);
        let height = explicit_height.unwrap_or(360);
        if let Err(e) = validate_overlay_dims(width, height) {
            eprintln!("overlay dimension error: {}", e);
            std::process::exit(1);
        }
        run_headless(width, height, dump_ppm);
        return;
    }
    run_sse_loop(
        host,
        port,
        explicit_width,
        explicit_height,
        max_events,
        no_window,
    );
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
    fn test_rgba_to_premul_bgra() {
        let rgba = [200u8, 100, 50, 128, 255, 0, 128, 0];
        let mut out = [0u8; 8];
        rgba_to_premul_bgra(&rgba, &mut out);
        // B, G, R premultiplied by 128/255
        assert_eq!(out[0], 25);
        assert_eq!(out[1], 50);
        assert_eq!(out[2], 100);
        assert_eq!(out[3], 128);
        // Fully transparent pixel zeroes RGB
        assert_eq!(&out[4..8], &[0, 0, 0, 0]);
    }

    #[test]
    fn test_parse_sse_cursor_event_real_json() {
        // Direct cursor payload with escaped string must NOT set is_esc
        let normal = r#"{"cursor_id":"c1","x":12.5,"y":-4.25e1,"note":"\"escalated\""}"#;
        match parse_sse_event(normal).unwrap() {
            OverlayEvent::Cursor { id, x, y, is_esc } => {
                assert_eq!(id, "c1");
                assert!((x - 12.5).abs() < 1e-9);
                assert!((y + 42.5).abs() < 1e-9);
                assert_eq!(is_esc, 0);
            }
            other => panic!("unexpected: {other:?}"),
        }

        // Actual escalated boolean / status sets is_esc = 1
        let escalated = r#"{"cursor_id":"c2","x":100,"y":200,"escalated":true}"#;
        assert!(matches!(
            parse_sse_event(escalated),
            Some(OverlayEvent::Cursor { is_esc: 1, .. })
        ));

        let status_esc = r#"{"cursor_id":"c3","x":10,"y":20,"status":"escalated"}"#;
        assert!(matches!(
            parse_sse_event(status_esc),
            Some(OverlayEvent::Cursor { is_esc: 1, .. })
        ));

        // Malformed JSON rejected
        assert!(parse_sse_event("{bad").is_none());
    }

    #[test]
    fn test_parse_pawl_and_bubble_envelopes() {
        // EventBus envelope wrapping pawl_gate block & pass
        let pawl_block = r#"{"seq":4,"type":"pawl_gate","data":{"cursor_id":"c1","status":"fail","blocked":true}}"#;
        assert_eq!(
            parse_sse_event(pawl_block),
            Some(OverlayEvent::PawlGate {
                id: "c1".to_string(),
                blocked: true
            })
        );

        let pawl_pass = r#"{"seq":5,"type":"pawl_gate","data":{"pointer_id":103,"status":"pass","blocked":false}}"#;
        assert_eq!(
            parse_sse_event(pawl_pass),
            Some(OverlayEvent::PawlGate {
                id: "p103".to_string(),
                blocked: false
            })
        );

        // Human bubble event
        let bubble =
            r#"{"type":"human_bubble","data":{"x":300,"y":200,"radius":96,"active":true}}"#;
        assert_eq!(
            parse_sse_event(bubble),
            Some(OverlayEvent::HumanBubble {
                x: 300.0,
                y: 200.0,
                radius: 96.0,
                active: true
            })
        );
    }
}
