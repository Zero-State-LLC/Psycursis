//! Zero-crate RFC 6455 WebSocket client + standalone HTTP/1.1 MCP & SSE server for Psycursis v6.0.

use std::io::{BufRead, BufReader, Read, Write};
use std::net::{TcpListener, TcpStream};
use std::sync::atomic::{AtomicUsize, Ordering};
use std::sync::Arc;
use std::thread;
use std::time::{Duration, Instant};

use crate::json::{escape_json_string, JsonValue};
use crate::{
    frame_diff_hotspots_vec, layout_overlaps_sweep_vec, plan_swarm_step_slice, PsyCursorInput,
    PsyRect, PSY_ABI_VERSION,
};

const WS_GUID: &str = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11";
pub const DEFAULT_READ_TIMEOUT_SECS: u64 = 10;
pub const DEFAULT_WRITE_TIMEOUT_SECS: u64 = 10;
pub const DEFAULT_MAX_CONCURRENT_CONNS: usize = 64;
const MAX_HTTP_BODY_BYTES: usize = 1_048_576;
const MAX_HEADER_LINES: usize = 128;
const MAX_HEADER_LINE_BYTES: usize = 8192;
const MAX_WS_FRAME_BYTES: usize = 16 * 1024 * 1024;
const SUPPORTED_PROTOCOLS: &[&str] = &["2024-11-05", "2025-03-26", "2025-06-18", "2025-11-25"];
const PKG_VERSION: &str = env!("CARGO_PKG_VERSION");

/// Read a single HTTP/WS line bounded to `max_bytes` bytes (excluding trailing check byte).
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

/// Parse an HTTP Origin or Host authority into lowercase host and validate port/syntax.
fn parse_authority_host(authority: &str) -> Option<String> {
    if authority.is_empty()
        || !authority.is_ascii()
        || authority
            .bytes()
            .any(|b| b < 0x21 || b == 0x7f || matches!(b, b'@' | b'/' | b'?' | b'#' | b'\\'))
    {
        return None;
    }
    let (host, port_part) = if let Some(after_open) = authority.strip_prefix('[') {
        let close = after_open.find(']')?;
        let inner = &after_open[..close];
        let rest = &after_open[close + 1..];
        if rest.is_empty() {
            (inner, None)
        } else if let Some(p) = rest.strip_prefix(':') {
            (inner, Some(p))
        } else {
            return None;
        }
    } else if let Some((h, p)) = authority.split_once(':') {
        if p.contains(':') {
            return None;
        }
        (h, Some(p))
    } else {
        (authority, None)
    };
    if host.is_empty() {
        return None;
    }
    if let Some(p) = port_part {
        if p.is_empty() || !p.bytes().all(|b| b.is_ascii_digit()) {
            return None;
        }
        let port_num: u16 = p.parse().ok()?;
        if port_num == 0 {
            return None;
        }
    }
    Some(host.to_ascii_lowercase())
}

/// Allow missing Origin (non-browser) and strict `http(s)` loopback origins only.
/// Rejects `Origin: null`, empty Origin, control/non-ASCII chars, userinfo, paths/queries/fragments,
/// malformed IPv6 brackets, and non-numeric ports.
fn is_origin_allowed(origin: Option<&str>) -> bool {
    let Some(raw) = origin else {
        return true;
    };
    if !raw.is_ascii() || raw.bytes().any(|b| b < 0x20 || b == 0x7f) {
        return false;
    }
    let trimmed = raw.trim();
    if trimmed.is_empty() || trimmed.eq_ignore_ascii_case("null") {
        return false;
    }
    let lower = trimmed.to_ascii_lowercase();
    let rest = if lower.starts_with("http://") {
        &trimmed[7..]
    } else if lower.starts_with("https://") {
        &trimmed[8..]
    } else {
        return false;
    };
    let Some(host) = parse_authority_host(rest) else {
        return false;
    };
    matches!(host.as_str(), "127.0.0.1" | "localhost" | "::1")
}

/// Validate the HTTP `Host` header against loopback addresses plus optional configured bind host.
fn is_host_allowed(host_hdr: Option<&str>, bind_host: Option<&str>) -> bool {
    let Some(raw) = host_hdr else {
        return false;
    };
    if !raw.is_ascii() || raw.bytes().any(|b| b < 0x20 || b == 0x7f) {
        return false;
    }
    let trimmed = raw.trim();
    let Some(host) = parse_authority_host(trimmed) else {
        return false;
    };
    if matches!(host.as_str(), "127.0.0.1" | "localhost" | "::1") {
        return true;
    }
    if let Some(bh) = bind_host {
        let norm = bh
            .trim()
            .trim_start_matches('[')
            .trim_end_matches(']')
            .to_ascii_lowercase();
        if !norm.is_empty() && host == norm {
            return true;
        }
    }
    false
}

/// Pure-Rust SHA-1 (FIPS 180-4) used exclusively for RFC 6455 WebSocket handshakes.
pub fn sha1_digest(data: &[u8]) -> [u8; 20] {
    let mut h0: u32 = 0x6745_2301;
    let mut h1: u32 = 0xEFCD_AB89;
    let mut h2: u32 = 0x98BA_DCFE;
    let mut h3: u32 = 0x1032_5476;
    let mut h4: u32 = 0xC3D2_E1F0;

    let bit_len = (data.len() as u64).wrapping_mul(8);
    let mut msg = data.to_vec();
    msg.push(0x80);
    while (msg.len() % 64) != 56 {
        msg.push(0);
    }
    msg.extend_from_slice(&bit_len.to_be_bytes());

    for chunk in msg.as_chunks::<64>().0 {
        let mut w = [0u32; 80];
        for (i, word) in w.iter_mut().take(16).enumerate() {
            *word = u32::from_be_bytes([
                chunk[i * 4],
                chunk[i * 4 + 1],
                chunk[i * 4 + 2],
                chunk[i * 4 + 3],
            ]);
        }
        for i in 16..80 {
            w[i] = (w[i - 3] ^ w[i - 8] ^ w[i - 14] ^ w[i - 16]).rotate_left(1);
        }
        let (mut a, mut b, mut c, mut d, mut e) = (h0, h1, h2, h3, h4);
        for (i, &wi) in w.iter().enumerate() {
            let (f, k) = match i {
                0..=19 => ((b & c) | ((!b) & d), 0x5A82_7999),
                20..=39 => (b ^ c ^ d, 0x6ED9_EBA1),
                40..=59 => ((b & c) | (b & d) | (c & d), 0x8F1B_BCDC),
                _ => (b ^ c ^ d, 0xCA62_C1D6),
            };
            let temp = a
                .rotate_left(5)
                .wrapping_add(f)
                .wrapping_add(e)
                .wrapping_add(k)
                .wrapping_add(wi);
            e = d;
            d = c;
            c = b.rotate_left(30);
            b = a;
            a = temp;
        }
        h0 = h0.wrapping_add(a);
        h1 = h1.wrapping_add(b);
        h2 = h2.wrapping_add(c);
        h3 = h3.wrapping_add(d);
        h4 = h4.wrapping_add(e);
    }

    let mut out = [0u8; 20];
    out[0..4].copy_from_slice(&h0.to_be_bytes());
    out[4..8].copy_from_slice(&h1.to_be_bytes());
    out[8..12].copy_from_slice(&h2.to_be_bytes());
    out[12..16].copy_from_slice(&h3.to_be_bytes());
    out[16..20].copy_from_slice(&h4.to_be_bytes());
    out
}

/// Pure-Rust standard Base64 encoder.
pub fn base64_encode(input: &[u8]) -> String {
    const TABLE: &[u8; 64] = b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
    let mut out = String::with_capacity(input.len().div_ceil(3) * 4);
    for chunk in input.chunks(3) {
        let b0 = chunk[0] as usize;
        let b1 = if chunk.len() > 1 {
            chunk[1] as usize
        } else {
            0
        };
        let b2 = if chunk.len() > 2 {
            chunk[2] as usize
        } else {
            0
        };
        out.push(TABLE[b0 >> 2] as char);
        out.push(TABLE[((b0 & 0x03) << 4) | (b1 >> 4)] as char);
        if chunk.len() > 1 {
            out.push(TABLE[((b1 & 0x0F) << 2) | (b2 >> 6)] as char);
        } else {
            out.push('=');
        }
        if chunk.len() > 2 {
            out.push(TABLE[b2 & 0x3F] as char);
        } else {
            out.push('=');
        }
    }
    out
}

/// Compute the RFC 6455 `Sec-WebSocket-Accept` digest for a client key.
pub fn ws_accept_key(client_key: &str) -> String {
    let mut combined = String::with_capacity(client_key.len() + WS_GUID.len());
    combined.push_str(client_key.trim());
    combined.push_str(WS_GUID);
    base64_encode(&sha1_digest(combined.as_bytes()))
}

/// Read a single RFC 6455 WebSocket frame payload (supports 7-bit, 16-bit `126`, and 64-bit `127` lengths).
pub fn read_ws_frame<R: Read>(reader: &mut R) -> Result<Vec<u8>, String> {
    let mut hdr = [0u8; 2];
    reader.read_exact(&mut hdr).map_err(|e| e.to_string())?;
    let masked = (hdr[1] & 0x80) != 0;
    let len_code = hdr[1] & 0x7F;
    let len: usize = if len_code < 126 {
        len_code as usize
    } else if len_code == 126 {
        let mut b2 = [0u8; 2];
        reader.read_exact(&mut b2).map_err(|e| e.to_string())?;
        u16::from_be_bytes(b2) as usize
    } else {
        let mut b8 = [0u8; 8];
        reader.read_exact(&mut b8).map_err(|e| e.to_string())?;
        let len64 = u64::from_be_bytes(b8);
        if (len64 & (1u64 << 63)) != 0 {
            return Err("invalid 64-bit WebSocket payload length (MSB set)".to_string());
        }
        usize::try_from(len64).map_err(|_| "WebSocket payload length exceeds usize".to_string())?
    };
    if len > MAX_WS_FRAME_BYTES {
        return Err(format!(
            "WebSocket frame payload {len} exceeds maximum allowed {MAX_WS_FRAME_BYTES} bytes"
        ));
    }
    let mut srv_mask = [0u8; 4];
    if masked {
        reader
            .read_exact(&mut srv_mask)
            .map_err(|e| e.to_string())?;
    }
    let mut body = vec![0u8; len];
    reader.read_exact(&mut body).map_err(|e| e.to_string())?;
    if masked {
        for (i, b) in body.iter_mut().enumerate() {
            *b ^= srv_mask[i % 4];
        }
    }
    Ok(body)
}

/// Connect to a CDP/WebSocket server, send one masked JSON-RPC ping text frame, and read one reply.
pub fn cdp_ws_ping(host: &str, port: usize, path: &str) -> Result<String, String> {
    let addr = format!("{}:{}", host, port);
    let mut stream = TcpStream::connect(&addr).map_err(|e| format!("connect {addr}: {e}"))?;
    let _ = stream.set_read_timeout(Some(Duration::from_secs(DEFAULT_READ_TIMEOUT_SECS)));
    let _ = stream.set_write_timeout(Some(Duration::from_secs(DEFAULT_WRITE_TIMEOUT_SECS)));
    let ws_key = base64_encode(b"psycursis-600-ok");
    let req = format!(
        "GET {} HTTP/1.1\r\nHost: {}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Key: {}\r\nSec-WebSocket-Version: 13\r\n\r\n",
        path, addr, ws_key
    );
    stream
        .write_all(req.as_bytes())
        .map_err(|e| e.to_string())?;
    let mut reader = BufReader::new(stream.try_clone().map_err(|e| e.to_string())?);
    let status_line = match read_line_bounded(&mut reader, MAX_HEADER_LINE_BYTES) {
        Ok(Some(line)) => line,
        Ok(None) => return Err("unexpected EOF reading WebSocket upgrade status".to_string()),
        Err(e) => return Err(e.to_string()),
    };
    if !status_line.contains("101") {
        return Err(format!(
            "expected 101 Switching Protocols, got {status_line:?}"
        ));
    }
    for _ in 0..MAX_HEADER_LINES {
        match read_line_bounded(&mut reader, MAX_HEADER_LINE_BYTES) {
            Ok(None) => break,
            Ok(Some(line)) if line == "\r\n" || line == "\n" => break,
            Ok(Some(_)) => {}
            Err(e) => return Err(e.to_string()),
        }
    }
    let payload = br#"{"id":1,"method":"Browser.getVersion","params":{}}"#;
    let mask = [0x5Au8, 0xA5, 0x3C, 0xC3];
    let mut frame = Vec::with_capacity(6 + payload.len());
    frame.push(0x81);
    frame.push(0x80 | (payload.len() as u8));
    frame.extend_from_slice(&mask);
    for (i, &b) in payload.iter().enumerate() {
        frame.push(b ^ mask[i % 4]);
    }
    stream.write_all(&frame).map_err(|e| e.to_string())?;

    let body = read_ws_frame(&mut reader)?;
    String::from_utf8(body).map_err(|e| e.to_string())
}

fn write_http(stream: &mut TcpStream, status: &str, ctype: &str, body: &str) {
    write_http_cors(stream, status, ctype, body, Some("*"));
}

fn write_http_cors(
    stream: &mut TcpStream,
    status: &str,
    ctype: &str,
    body: &str,
    cors_origin: Option<&str>,
) {
    let acao = match cors_origin {
        Some(origin) => format!("Access-Control-Allow-Origin: {}\r\n", origin),
        None => String::new(),
    };
    let hdr = format!(
        "HTTP/1.1 {}\r\nContent-Type: {}\r\nContent-Length: {}\r\nCache-Control: no-cache\r\n{}Access-Control-Allow-Methods: GET, POST, OPTIONS\r\nAccess-Control-Allow-Headers: Content-Type, Accept, Authorization, Mcp-Session-Id, Mcp-Protocol-Version\r\nConnection: close\r\n\r\n",
        status,
        ctype,
        body.len(),
        acao
    );
    let _ = stream.write_all(hdr.as_bytes());
    let _ = stream.write_all(body.as_bytes());
    let _ = stream.flush();
}

fn quick_bench_json() -> String {
    let cursors: Vec<PsyCursorInput> = (0..32)
        .map(|i| PsyCursorInput {
            x: (i * 19 % 800) as f64,
            y: (i * 29 % 600) as f64,
            tx: 400.0,
            ty: 300.0,
            min_x: 0.0,
            min_y: 0.0,
            max_x: 800.0,
            max_y: 600.0,
            has_lease: 1,
            _pad: 0,
        })
        .collect();
    let t0 = Instant::now();
    for _ in 0..100 {
        let _ = plan_swarm_step_slice(&cursors, 400.0, 300.0, 80.0, true, 48.0, 0.35);
    }
    let boids_us = t0.elapsed().as_secs_f64() * 1_000_000.0 / 100.0;

    let a = vec![10u8; 160 * 90 * 3];
    let mut b = a.clone();
    b[0] = 250;
    let t1 = Instant::now();
    let _ = frame_diff_hotspots_vec(&a, &b, 160, 90, 24, 16, 8);
    let diff_us = t1.elapsed().as_secs_f64() * 1_000_000.0;

    let rects: Vec<PsyRect> = (0..100)
        .map(|i| PsyRect {
            x: (i * 17) as f64,
            y: (i * 13) as f64,
            w: 30.0,
            h: 20.0,
        })
        .collect();
    let (ov, _) = layout_overlaps_sweep_vec(&rects, 4.0, 32);
    format!(
        "{{\"backend\":\"rust_standalone\",\"abi_version\":{},\"boids_32_us\":{:.2},\"diff_160x90_us\":{:.2},\"sweep_overlaps\":{}}}",
        PSY_ABI_VERSION, boids_us, diff_us, ov
    )
}

/// Route a JSON-RPC 2.0 MCP request body, returning `None` for notifications.
pub fn route_mcp_rpc_opt(body: &str) -> Option<String> {
    let parsed = match JsonValue::parse(body) {
        Ok(v) => v,
        Err(_) => {
            return Some(
                r#"{"jsonrpc":"2.0","id":null,"error":{"code":-32700,"message":"Parse error"}}"#
                    .to_string(),
            );
        }
    };
    let method = parsed.get("method").and_then(JsonValue::as_str);
    let id_opt = parsed.get("id");
    if id_opt.is_none()
        || method
            .map(|m| m.starts_with("notifications/"))
            .unwrap_or(false)
    {
        return None;
    }
    let id = match id_opt {
        Some(v @ (JsonValue::Null | JsonValue::Number(_, _) | JsonValue::String(_))) => {
            v.to_json_string()
        }
        _ => "null".to_string(),
    };
    let resp = match method {
        Some("initialize") => {
            let req_proto = parsed
                .get("params")
                .and_then(|p| p.get("protocolVersion"))
                .and_then(JsonValue::as_str);
            let proto = req_proto
                .filter(|p| SUPPORTED_PROTOCOLS.contains(p))
                .unwrap_or("2025-11-25");
            format!(
                "{{\"jsonrpc\":\"2.0\",\"id\":{},\"result\":{{\"protocolVersion\":\"{}\",\"capabilities\":{{\"tools\":{{}}}},\"serverInfo\":{{\"name\":\"psycursis-core\",\"version\":\"{}\"}}}}}}",
                id, proto, PKG_VERSION
            )
        }
        Some("ping") => format!("{{\"jsonrpc\":\"2.0\",\"id\":{},\"result\":{{}}}}", id),
        Some("tools/list") => format!(
            "{{\"jsonrpc\":\"2.0\",\"id\":{},\"result\":{{\"tools\":[{{\"name\":\"native_probe\",\"description\":\"Probe standalone Rust engine\",\"inputSchema\":{{\"type\":\"object\",\"properties\":{{}}}}}},{{\"name\":\"native_bench\",\"description\":\"Run standalone Rust Boids/vision benchmark\",\"inputSchema\":{{\"type\":\"object\",\"properties\":{{}}}}}}]}}}}",
            id
        ),
        Some("tools/call") => {
            let tool_name = parsed
                .get("params")
                .and_then(|p| p.get("name"))
                .and_then(JsonValue::as_str);
            if tool_name == Some("native_bench") {
                let bj = escape_json_string(&quick_bench_json());
                format!(
                    "{{\"jsonrpc\":\"2.0\",\"id\":{},\"result\":{{\"content\":[{{\"type\":\"text\",\"text\":{}}}],\"isError\":false}}}}",
                    id, bj
                )
            } else {
                format!(
                    "{{\"jsonrpc\":\"2.0\",\"id\":{},\"result\":{{\"content\":[{{\"type\":\"text\",\"text\":\"{{\\\"ok\\\":true,\\\"runtime\\\":\\\"rust_standalone\\\",\\\"abi_version\\\":{}}}\"}}],\"isError\":false}}}}",
                    id, PSY_ABI_VERSION
                )
            }
        }
        _ => format!(
            "{{\"jsonrpc\":\"2.0\",\"id\":{},\"error\":{{\"code\":-32601,\"message\":\"Method not found\"}}}}",
            id
        ),
    };
    Some(resp)
}

/// Route a JSON-RPC 2.0 MCP request body using the real JSON parser.
pub fn route_mcp_rpc(body: &str) -> String {
    route_mcp_rpc_opt(body).unwrap_or_default()
}

/// Bounded concurrency guard for incoming HTTP/SSE connections.
pub struct ConnectionLimiter {
    active: Arc<AtomicUsize>,
    max_conns: usize,
}

pub struct ConnectionPermit {
    active: Arc<AtomicUsize>,
}

impl Drop for ConnectionPermit {
    fn drop(&mut self) {
        self.active.fetch_sub(1, Ordering::AcqRel);
    }
}

impl ConnectionLimiter {
    pub fn new(max_conns: usize) -> Self {
        Self {
            active: Arc::new(AtomicUsize::new(0)),
            max_conns: max_conns.max(1),
        }
    }

    pub fn try_acquire(&self) -> Option<ConnectionPermit> {
        loop {
            let cur = self.active.load(Ordering::Acquire);
            if cur >= self.max_conns {
                return None;
            }
            if self
                .active
                .compare_exchange(cur, cur + 1, Ordering::AcqRel, Ordering::Acquire)
                .is_ok()
            {
                return Some(ConnectionPermit {
                    active: Arc::clone(&self.active),
                });
            }
        }
    }

    pub fn active_count(&self) -> usize {
        self.active.load(Ordering::Acquire)
    }
}

#[cfg(test)]
fn handle_client(stream: TcpStream) {
    handle_client_with_bind_host(stream, None);
}

fn handle_client_with_bind_host(mut stream: TcpStream, bind_host: Option<&str>) {
    let deadline = Instant::now() + Duration::from_secs(DEFAULT_READ_TIMEOUT_SECS);
    let _ = stream.set_read_timeout(Some(Duration::from_secs(DEFAULT_READ_TIMEOUT_SECS)));
    let _ = stream.set_write_timeout(Some(Duration::from_secs(DEFAULT_WRITE_TIMEOUT_SECS)));
    let mut reader = match stream.try_clone() {
        Ok(s) => BufReader::new(s),
        Err(_) => return,
    };
    let apply_deadline = |s: &TcpStream| -> bool {
        let Some(remaining) = deadline.checked_duration_since(Instant::now()) else {
            return false;
        };
        if remaining.is_zero() {
            return false;
        }
        let _ = s.set_read_timeout(Some(remaining));
        true
    };
    if !apply_deadline(&stream) {
        write_http(
            &mut stream,
            "408 Request Timeout",
            "application/json",
            "{\"error\":\"Request Timeout\"}",
        );
        return;
    }
    let req_line = match read_line_bounded(&mut reader, MAX_HEADER_LINE_BYTES) {
        Ok(Some(line)) => line,
        Ok(None) => return,
        Err("line_too_long") => {
            write_http(
                &mut stream,
                "431 Request Header Fields Too Large",
                "application/json",
                "{\"error\":\"Request line too long\"}",
            );
            return;
        }
        Err(_) => return,
    };
    let parts: Vec<&str> = req_line.split_whitespace().collect();
    if parts.len() < 2 {
        write_http(&mut stream, "400 Bad Request", "text/plain", "Bad Request");
        return;
    }
    let method = parts[0].to_uppercase();
    let path = parts[1].split('?').next().unwrap_or("/");
    let mut content_len: Option<usize> = None;
    let mut origin: Option<String> = None;
    let mut host_hdr: Option<String> = None;
    let mut header_count = 0usize;
    loop {
        if !apply_deadline(&stream) {
            write_http(
                &mut stream,
                "408 Request Timeout",
                "application/json",
                "{\"error\":\"Request Timeout\"}",
            );
            return;
        }
        let line = match read_line_bounded(&mut reader, MAX_HEADER_LINE_BYTES) {
            Ok(Some(l)) => l,
            Ok(None) => break,
            Err("line_too_long") => {
                write_http(
                    &mut stream,
                    "431 Request Header Fields Too Large",
                    "application/json",
                    "{\"error\":\"Header line too long\"}",
                );
                return;
            }
            Err(_) => return,
        };
        if line == "\r\n" || line == "\n" {
            break;
        }
        header_count += 1;
        if header_count > MAX_HEADER_LINES {
            write_http(
                &mut stream,
                "431 Request Header Fields Too Large",
                "application/json",
                "{\"error\":\"Too many headers\"}",
            );
            return;
        }
        if let Some((k, v)) = line.split_once(':') {
            let key = k.trim();
            let val_s = v.trim();
            if key.eq_ignore_ascii_case("content-length") {
                let parsed_len = match val_s.parse::<usize>() {
                    Ok(val) => val,
                    Err(_) => {
                        write_http(
                            &mut stream,
                            "400 Bad Request",
                            "application/json",
                            "{\"error\":\"Invalid Content-Length\"}",
                        );
                        return;
                    }
                };
                if let Some(prev) = content_len {
                    if prev != parsed_len {
                        write_http(
                            &mut stream,
                            "400 Bad Request",
                            "application/json",
                            "{\"error\":\"Conflicting Content-Length headers\"}",
                        );
                        return;
                    }
                }
                content_len = Some(parsed_len);
            } else if key.eq_ignore_ascii_case("transfer-encoding")
                && val_s.to_ascii_lowercase().contains("chunked")
            {
                write_http(
                    &mut stream,
                    "501 Not Implemented",
                    "application/json",
                    "{\"error\":\"Chunked Transfer-Encoding not supported\"}",
                );
                return;
            } else if key.eq_ignore_ascii_case("origin") {
                origin = Some(val_s.to_string());
            } else if key.eq_ignore_ascii_case("host") {
                host_hdr = Some(val_s.to_string());
            }
        }
    }
    if !is_host_allowed(host_hdr.as_deref(), bind_host) {
        write_http_cors(
            &mut stream,
            "403 Forbidden",
            "application/json",
            "{\"error\":\"Forbidden host\"}",
            None,
        );
        return;
    }
    if !is_origin_allowed(origin.as_deref()) {
        write_http_cors(
            &mut stream,
            "403 Forbidden",
            "application/json",
            "{\"error\":\"Forbidden origin\"}",
            None,
        );
        return;
    }
    let body_len = content_len.unwrap_or(0);
    if body_len > MAX_HTTP_BODY_BYTES {
        write_http(
            &mut stream,
            "413 Payload Too Large",
            "application/json",
            "{\"error\":\"Payload Too Large\"}",
        );
        return;
    }
    if !apply_deadline(&stream) {
        write_http(
            &mut stream,
            "408 Request Timeout",
            "application/json",
            "{\"error\":\"Request Timeout\"}",
        );
        return;
    }
    let mut body_buf = vec![0u8; body_len];
    if !body_buf.is_empty() && reader.read_exact(&mut body_buf).is_err() {
        write_http(
            &mut stream,
            "400 Bad Request",
            "application/json",
            "{\"error\":\"Truncated request body\"}",
        );
        return;
    }
    let body = match std::str::from_utf8(&body_buf) {
        Ok(s) => s,
        Err(_) => {
            write_http(
                &mut stream,
                "400 Bad Request",
                "application/json",
                "{\"error\":\"Invalid UTF-8 body\"}",
            );
            return;
        }
    };

    if method == "OPTIONS" {
        write_http_cors(
            &mut stream,
            "204 No Content",
            "text/plain",
            "",
            origin.as_deref().or(Some("*")),
        );
        return;
    }
    if method == "GET" && path == "/health" {
        let payload = format!(
            "{{\"ok\":true,\"name\":\"psycursis-core\",\"version\":\"{}\",\"abi_version\":{},\"runtime\":\"rust_standalone\"}}",
            PKG_VERSION, PSY_ABI_VERSION
        );
        write_http(&mut stream, "200 OK", "application/json", &payload);
        return;
    }
    if method == "GET" && path == "/events" {
        let hdr = "HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\nCache-Control: no-cache\r\nAccess-Control-Allow-Origin: *\r\nConnection: close\r\n\r\n";
        let hello = format!(
            "event: hello\ndata: {{\"ok\":true,\"runtime\":\"rust_standalone\",\"version\":\"{}\",\"abi_version\":{}}}\n\n",
            PKG_VERSION, PSY_ABI_VERSION
        );
        let _ = stream.write_all(hdr.as_bytes());
        let _ = stream.write_all(hello.as_bytes());
        let _ = stream.flush();
        return;
    }
    if method == "POST" && path == "/mcp" {
        match route_mcp_rpc_opt(body) {
            Some(resp) => write_http(&mut stream, "200 OK", "application/json", &resp),
            None => write_http(&mut stream, "202 Accepted", "application/json", ""),
        }
        return;
    }
    write_http(
        &mut stream,
        "404 Not Found",
        "application/json",
        "{\"error\":\"Not Found\"}",
    );
}

/// Bind and run the standalone multi-threaded Rust HTTP/MCP/SSE server with bounded concurrency.
pub fn serve_native_mcp(host: &str, port: usize) -> Result<(), String> {
    let addr = format!("{}:{}", host, port);
    let listener = TcpListener::bind(&addr).map_err(|e| format!("bind {addr}: {e}"))?;
    let bound = listener.local_addr().map_err(|e| e.to_string())?;
    let limiter = ConnectionLimiter::new(DEFAULT_MAX_CONCURRENT_CONNS);
    println!(
        "{{\"ok\":true,\"event\":\"listening\",\"name\":\"psycursis-core\",\"version\":\"{}\",\"addr\":\"{}\",\"max_connections\":{}}}",
        PKG_VERSION, bound, DEFAULT_MAX_CONCURRENT_CONNS
    );
    let _ = std::io::stdout().flush();
    let bind_host = host.to_string();
    for mut stream in listener.incoming().flatten() {
        if let Some(permit) = limiter.try_acquire() {
            let bh = bind_host.clone();
            let spawn_res = thread::Builder::new().spawn(move || {
                let _permit = permit;
                handle_client_with_bind_host(stream, Some(bh.as_str()));
            });
            if spawn_res.is_err() {
                // Re-acquire stream not possible after move; OS exhaustion logged cleanly
                eprintln!("psycursis-core: failed to spawn worker thread");
            }
        } else {
            let _ = stream.set_write_timeout(Some(Duration::from_millis(200)));
            write_http(
                &mut stream,
                "503 Service Unavailable",
                "application/json",
                "{\"error\":\"Server busy\"}",
            );
        }
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_rfc6455_accept_vector() {
        // Official RFC 6455 Section 1.3 test vector
        assert_eq!(
            ws_accept_key("dGhlIHNhbXBsZSBub25jZQ=="),
            "s3pPLMBiTxaQ9kYGzzhZRbK+xOo="
        );
    }

    #[test]
    fn test_native_http_health_and_mcp() {
        let listener = TcpListener::bind("127.0.0.1:0").unwrap();
        let port = listener.local_addr().unwrap().port();
        thread::spawn(move || {
            for s in listener.incoming().take(2).flatten() {
                handle_client(s);
            }
        });

        let mut s1 = TcpStream::connect(("127.0.0.1", port)).unwrap();
        s1.write_all(b"GET /health HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n")
            .unwrap();
        let mut out1 = String::new();
        s1.read_to_string(&mut out1).unwrap();
        assert!(out1.contains("200 OK"));
        assert!(out1.contains("rust_standalone"));

        let rpc = r#"{"jsonrpc":"2.0","id":7,"method":"initialize","params":{}}"#;
        let req2 = format!(
            "POST /mcp HTTP/1.1\r\nHost: 127.0.0.1\r\nContent-Length: {}\r\n\r\n{}",
            rpc.len(),
            rpc
        );
        let mut s2 = TcpStream::connect(("127.0.0.1", port)).unwrap();
        s2.write_all(req2.as_bytes()).unwrap();
        let mut out2 = String::new();
        s2.read_to_string(&mut out2).unwrap();
        assert!(out2.contains("psycursis-core"));
        assert!(out2.contains(PKG_VERSION));
    }

    #[test]
    fn test_http_hardening_origin_line_cap_conflict_and_notification() {
        let listener = TcpListener::bind("127.0.0.1:0").unwrap();
        let port = listener.local_addr().unwrap().port();
        thread::spawn(move || {
            for s in listener.incoming().take(4).flatten() {
                handle_client(s);
            }
        });

        // 1. Spoofed Origin -> 403 without ACAO
        let mut s_orig = TcpStream::connect(("127.0.0.1", port)).unwrap();
        s_orig
            .write_all(
                b"GET /health HTTP/1.1\r\nHost: 127.0.0.1\r\nOrigin: https://evil.example.com\r\n\r\n",
            )
            .unwrap();
        let mut out_orig = String::new();
        s_orig.read_to_string(&mut out_orig).unwrap();
        assert!(out_orig.starts_with("HTTP/1.1 403"));
        assert!(!out_orig
            .to_ascii_lowercase()
            .contains("access-control-allow-origin"));

        // 2. Oversized header line -> 431
        let long_hdr = format!(
            "GET /health HTTP/1.1\r\nHost: 127.0.0.1\r\nX-Pad: {}\r\n\r\n",
            "a".repeat(MAX_HEADER_LINE_BYTES + 64)
        );
        let mut s_line = TcpStream::connect(("127.0.0.1", port)).unwrap();
        s_line.write_all(long_hdr.as_bytes()).unwrap();
        let mut out_line = String::new();
        s_line.read_to_string(&mut out_line).unwrap();
        assert!(out_line.starts_with("HTTP/1.1 431"));

        // 3. Conflicting Content-Length headers -> 400
        let mut s_cl = TcpStream::connect(("127.0.0.1", port)).unwrap();
        s_cl.write_all(
            b"POST /mcp HTTP/1.1\r\nHost: 127.0.0.1\r\nContent-Length: 2\r\nContent-Length: 4\r\n\r\n{}",
        )
        .unwrap();
        let mut out_cl = String::new();
        s_cl.read_to_string(&mut out_cl).unwrap();
        assert!(out_cl.starts_with("HTTP/1.1 400"));

        // 4. JSON-RPC notification -> 202 Accepted
        let notif = r#"{"jsonrpc":"2.0","method":"notifications/initialized","params":{}}"#;
        let req_n = format!(
            "POST /mcp HTTP/1.1\r\nHost: 127.0.0.1\r\nContent-Length: {}\r\n\r\n{}",
            notif.len(),
            notif
        );
        let mut s_n = TcpStream::connect(("127.0.0.1", port)).unwrap();
        s_n.write_all(req_n.as_bytes()).unwrap();
        let mut out_n = String::new();
        s_n.read_to_string(&mut out_n).unwrap();
        assert!(out_n.starts_with("HTTP/1.1 202"));
        assert!(route_mcp_rpc_opt(notif).is_none());
    }

    #[test]
    fn test_route_mcp_rpc_rejects_substring_spoofing() {
        // A string parameter containing "\"initialize\"" must NOT route to initialize
        let spoof =
            r#"{"jsonrpc":"2.0","id":9,"method":"unknown/op","params":{"note":"\"initialize\""}}"#;
        let resp = route_mcp_rpc(spoof);
        let v = JsonValue::parse(&resp).unwrap();
        assert_eq!(v.get("id").unwrap().to_json_string(), "9");
        assert_eq!(
            v.get("error")
                .and_then(|e| e.get("code"))
                .and_then(JsonValue::as_f64),
            Some(-32601.0)
        );

        // String id and nested params.name for tools/call
        let call_probe = r#"{"jsonrpc":"2.0","id":"req-1","method":"tools/call","params":{"name":"native_probe","note":"native_bench"}}"#;
        let resp_probe = route_mcp_rpc(call_probe);
        let vp = JsonValue::parse(&resp_probe).unwrap();
        assert_eq!(vp.get("id").and_then(JsonValue::as_str), Some("req-1"));
        let txt = vp
            .get("result")
            .and_then(|r| r.get("content"))
            .and_then(|c| match c {
                JsonValue::Array(items) => items.first(),
                _ => None,
            })
            .and_then(|i| i.get("text"))
            .and_then(JsonValue::as_str)
            .unwrap();
        assert!(txt.contains("rust_standalone"));
        assert!(!txt.contains("boids_32_us"));

        // Invalid JSON -> -32700 Parse error
        let bad = route_mcp_rpc("{not json");
        let vb = JsonValue::parse(&bad).unwrap();
        assert_eq!(
            vb.get("error")
                .and_then(|e| e.get("code"))
                .and_then(JsonValue::as_f64),
            Some(-32700.0)
        );
    }

    #[test]
    fn test_read_ws_frame_7bit_16bit_64bit_and_limits() {
        // 7-bit payload
        let mut f7 = vec![0x81, 5];
        f7.extend_from_slice(b"hello");
        assert_eq!(read_ws_frame(&mut f7.as_slice()).unwrap(), b"hello");

        // 16-bit (126) payload
        let p16 = vec![b'a'; 300];
        let mut f16 = vec![0x81, 126];
        f16.extend_from_slice(&(p16.len() as u16).to_be_bytes());
        f16.extend_from_slice(&p16);
        assert_eq!(read_ws_frame(&mut f16.as_slice()).unwrap(), p16);

        // 64-bit (127) payload (masked)
        let p64 = vec![b'z'; 70_000];
        let mask = [0x12u8, 0x34, 0x56, 0x78];
        let mut f64 = vec![0x81, 0x80 | 127];
        f64.extend_from_slice(&(p64.len() as u64).to_be_bytes());
        f64.extend_from_slice(&mask);
        for (i, &b) in p64.iter().enumerate() {
            f64.push(b ^ mask[i % 4]);
        }
        assert_eq!(read_ws_frame(&mut f64.as_slice()).unwrap(), p64);

        // Invalid 64-bit length with MSB set
        let mut f_msb = vec![0x81, 127];
        f_msb.extend_from_slice(&(1u64 << 63).to_be_bytes());
        assert!(read_ws_frame(&mut f_msb.as_slice()).is_err());

        // Oversized 64-bit frame rejected cleanly
        let mut f_big = vec![0x81, 127];
        f_big.extend_from_slice(&((MAX_WS_FRAME_BYTES as u64) + 1).to_be_bytes());
        assert!(read_ws_frame(&mut f_big.as_slice()).is_err());
    }

    #[test]
    fn test_connection_limiter_bounds_and_releases() {
        let limiter = ConnectionLimiter::new(2);
        let p1 = limiter.try_acquire().expect("first permit");
        let p2 = limiter.try_acquire().expect("second permit");
        assert_eq!(limiter.active_count(), 2);
        assert!(limiter.try_acquire().is_none());
        drop(p1);
        assert_eq!(limiter.active_count(), 1);
        let _p3 = limiter.try_acquire().expect("permit after release");
        assert_eq!(limiter.active_count(), 2);
        drop(p2);
    }

    #[test]
    fn test_strict_origin_and_host_validation() {
        assert!(is_origin_allowed(None));
        assert!(is_origin_allowed(Some("http://127.0.0.1:8080")));
        assert!(is_origin_allowed(Some("https://localhost")));
        assert!(is_origin_allowed(Some("http://[::1]:3000")));

        for bad in [
            "",
            "   ",
            "null",
            "NULL",
            "http://127.0.0.1\r\nX-Evil: 1",
            "http://127.0.0.1/path",
            "http://127.0.0.1?q=1",
            "http://127.0.0.1#frag",
            "http://user@127.0.0.1",
            "http://[::1]evil.com",
            "http://127.0.0.1:abc",
            "http://127.0.0.1:0",
            "http://127.0.0.1:99999",
            "http://evil.example.com",
            "http://127.0.0.1/\u{00e9}",
            "ftp://127.0.0.1",
        ] {
            assert!(
                !is_origin_allowed(Some(bad)),
                "expected rejected origin: {bad:?}"
            );
        }

        assert!(is_host_allowed(Some("127.0.0.1:8080"), None));
        assert!(is_host_allowed(Some("localhost"), None));
        assert!(is_host_allowed(Some("[::1]:8080"), None));
        assert!(is_host_allowed(Some("10.0.0.5:8080"), Some("10.0.0.5")));
        assert!(!is_host_allowed(None, None));
        assert!(!is_host_allowed(Some("evil.com"), None));
        assert!(!is_host_allowed(Some("[::1]evil.com"), None));
        assert!(!is_host_allowed(Some("127.0.0.1:notaport"), None));
        assert!(!is_host_allowed(Some("user@127.0.0.1"), None));
    }
}
