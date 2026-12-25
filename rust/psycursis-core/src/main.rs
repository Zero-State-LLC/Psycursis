//! Standalone zero-dependency native CLI & MCP server for Psycursis v9.0.0 (`psycursis-core`).
//!
//! Subcommands:
//!   psycursis-core version
//!   psycursis-core probe
//!   psycursis-core bench [--cursors 64] [--frames 120]
//!   psycursis-core serve [--host 127.0.0.1] [--port 8791]
//!   psycursis-core cdp-ping --host 127.0.0.1 --port PORT [--path /]
//!   psycursis-core sse-tail [--host 127.0.0.1] [--port 8790]

use std::env;
use std::io::{BufRead, BufReader, Write};
use std::net::TcpStream;
use std::time::Instant;

use psycursis_core::{
    frame_diff_hotspots_vec, layout_overlaps_sweep_vec, net_engine, optical_flow_predict_rgb,
    plan_swarm_step_slice, template_locate_rgb, PsyCursorInput, PsyRect, PSY_ABI_VERSION,
};

fn parse_flag_usize(args: &[String], flag: &str, default: usize) -> usize {
    for i in 0..args.len() {
        if args[i] == flag && i + 1 < args.len() {
            if let Ok(v) = args[i + 1].parse::<usize>() {
                return v;
            }
        }
    }
    default
}

fn parse_flag_str(args: &[String], flag: &str, default: &str) -> String {
    for i in 0..args.len() {
        if args[i] == flag && i + 1 < args.len() {
            return args[i + 1].clone();
        }
    }
    default.to_string()
}

fn cmd_probe() {
    let threads = std::thread::available_parallelism()
        .map(|n| n.get())
        .unwrap_or(1);
    let wayland = env::var("WAYLAND_DISPLAY").unwrap_or_default();
    let display = env::var("DISPLAY").unwrap_or_default();
    println!(
        "{{\"ok\":true,\"name\":\"psycursis-core\",\"version\":\"{}\",\"abi_version\":{},\"os\":\"{}\",\"arch\":\"{}\",\"threads\":{},\"wayland\":\"{}\",\"display\":\"{}\"}}",
        env!("CARGO_PKG_VERSION"),
        PSY_ABI_VERSION,
        env::consts::OS,
        env::consts::ARCH,
        threads,
        wayland,
        display
    );
}

fn cmd_bench(args: &[String]) {
    let n_cursors = parse_flag_usize(args, "--cursors", 64).max(4);
    let n_frames = parse_flag_usize(args, "--frames", 120).max(10);

    // 1. Boids Physics benchmark
    let cursors: Vec<PsyCursorInput> = (0..n_cursors)
        .map(|i| PsyCursorInput {
            x: (i * 19 % 1200) as f64,
            y: (i * 31 % 720) as f64,
            tx: ((i * 53 + 200) % 1280) as f64,
            ty: ((i * 41 + 120) % 720) as f64,
            min_x: 0.0,
            min_y: 0.0,
            max_x: 1280.0,
            max_y: 720.0,
            has_lease: 1,
            _pad: 0,
        })
        .collect();
    let t0 = Instant::now();
    for _ in 0..500 {
        let _ = plan_swarm_step_slice(&cursors, 640.0, 360.0, 90.0, true, 48.0, 0.35);
    }
    let boids_us = t0.elapsed().as_secs_f64() * 1_000_000.0 / 500.0;

    // 2. System-0 Frame-Diff benchmark (320x180 RGB)
    let (w, h) = (320usize, 180usize);
    let frame_a = vec![12u8; w * h * 3];
    let mut frame_b = frame_a.clone();
    for y in 60..110 {
        for x in 100..180 {
            let i = (y * w + x) * 3;
            frame_b[i] = 240;
            frame_b[i + 1] = 200;
            frame_b[i + 2] = 60;
        }
    }
    let t1 = Instant::now();
    for _ in 0..n_frames {
        let _ = frame_diff_hotspots_vec(&frame_a, &frame_b, w, h, 24, 16, 16);
    }
    let diff_us = t1.elapsed().as_secs_f64() * 1_000_000.0 / (n_frames as f64);

    // 3. System-0 Template Locate benchmark (320x180 <- 16x16)
    let tpl = vec![200u8; 16 * 16 * 3];
    let t2 = Instant::now();
    for _ in 0..40 {
        let _ = template_locate_rgb(&frame_b, w, h, &tpl, 16, 16, 4);
    }
    let tpl_us = t2.elapsed().as_secs_f64() * 1_000_000.0 / 40.0;

    // 4. Sweep-Line Overlap benchmark (500 rects)
    let rects: Vec<PsyRect> = (0..500)
        .map(|i| PsyRect {
            x: (i * 37 % 1400) as f64,
            y: (i * 23 % 900) as f64,
            w: 44.0,
            h: 28.0,
        })
        .collect();
    let t3 = Instant::now();
    let mut last_ov = 0usize;
    for _ in 0..200 {
        last_ov = layout_overlaps_sweep_vec(&rects, 6.0, 64).0;
    }
    let sweep_us = t3.elapsed().as_secs_f64() * 1_000_000.0 / 200.0;

    // 5. Dimension-12 Optical Flow benchmark
    let t4 = Instant::now();
    for _ in 0..30 {
        let _ =
            optical_flow_predict_rgb(&frame_a, &frame_b, w, h, 100, 60, 16, 16, 12, 100.0, 100.0);
    }
    let flow_us = t4.elapsed().as_secs_f64() * 1_000_000.0 / 30.0;

    // 6. v7.0 Perceptual SSIM + dHash benchmark
    let t5 = Instant::now();
    for _ in 0..n_frames {
        let _ = psycursis_core::ssim_diff_rgb(&frame_a, &frame_b, w, h);
    }
    let ssim_us = t5.elapsed().as_secs_f64() * 1_000_000.0 / (n_frames as f64);

    println!(
        "{{\"ok\":true,\"version\":\"{}\",\"abi_version\":{},\"cursors\":{},\"frames\":{},\"boids_us_per_step\":{:.2},\"frame_diff_us\":{:.2},\"template_locate_us\":{:.2},\"sweep_500_us\":{:.2},\"optical_flow_us\":{:.2},\"ssim_diff_us\":{:.2},\"sweep_overlaps\":{}}}",
        env!("CARGO_PKG_VERSION"),
        PSY_ABI_VERSION, n_cursors, n_frames, boids_us, diff_us, tpl_us, sweep_us, flow_us, ssim_us, last_ov
    );
}

fn cmd_sse_tail(args: &[String]) {
    let host = parse_flag_str(args, "--host", "127.0.0.1");
    let port = parse_flag_usize(args, "--port", 8790);
    let addr = format!("{}:{}", host, port);
    let mut stream = match TcpStream::connect(&addr) {
        Ok(s) => s,
        Err(e) => {
            eprintln!("failed to connect to {}: {}", addr, e);
            std::process::exit(1);
        }
    };
    let req = format!(
        "GET /events HTTP/1.1\r\nHost: {}\r\nAccept: text/event-stream\r\nConnection: keep-alive\r\n\r\n",
        addr
    );
    if let Err(e) = stream.write_all(req.as_bytes()) {
        eprintln!("write error: {}", e);
        std::process::exit(1);
    }
    let reader = BufReader::new(stream);
    for line in reader.lines() {
        match line {
            Ok(l) => println!("{}", l),
            Err(e) => {
                eprintln!("stream closed: {}", e);
                break;
            }
        }
    }
}

fn main() {
    let args: Vec<String> = env::args().collect();
    let sub = args.get(1).map(|s| s.as_str()).unwrap_or("probe");
    match sub {
        "version" | "--version" | "-V" => {
            println!(
                "psycursis-core {} (abi={})",
                env!("CARGO_PKG_VERSION"),
                PSY_ABI_VERSION
            )
        }
        "probe" => cmd_probe(),
        "bench" => cmd_bench(&args[2..]),
        "serve" => {
            let host = parse_flag_str(&args[2..], "--host", "127.0.0.1");
            let port = parse_flag_usize(&args[2..], "--port", 8791);
            if let Err(e) = net_engine::serve_native_mcp(&host, port) {
                eprintln!("serve error: {}", e);
                std::process::exit(1);
            }
        }
        "cdp-ping" => {
            let host = parse_flag_str(&args[2..], "--host", "127.0.0.1");
            let port = parse_flag_usize(&args[2..], "--port", 9222);
            let path = parse_flag_str(&args[2..], "--path", "/");
            match net_engine::cdp_ws_ping(&host, port, &path) {
                Ok(reply) => println!("{}", reply),
                Err(e) => {
                    eprintln!("cdp-ping error: {}", e);
                    std::process::exit(1);
                }
            }
        }
        "sse-tail" => cmd_sse_tail(&args[2..]),
        _ => {
            eprintln!("usage: psycursis-core [version|probe|bench|serve [--host H] [--port P]|cdp-ping --host H --port P|sse-tail]");
            std::process::exit(2);
        }
    }
}
