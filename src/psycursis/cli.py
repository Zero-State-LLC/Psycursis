"""CLI entrypoint for psycursis."""

from __future__ import annotations

import argparse
import asyncio
import functools
import http.server
import json
import logging
import os
import shutil
import socketserver
import sys
import threading
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, cast

from ._version import __version__

if TYPE_CHECKING:
    from .backends.base import CursorBackend
    from .coordinator import MultiCursorCoordinator
    from .http_transport import StreamableHttpMcpServer
    from .mcp_server import MultiCursorMcpServer

logger = logging.getLogger(__name__)

_LAZY_CLI_ATTRS: dict[str, tuple[str, str]] = {
    "StreamableHttpMcpServer": (".http_transport", "StreamableHttpMcpServer"),
    "discover_running_cdp": (".browser_launcher", "discover_running_cdp"),
    "launch_browser_cdp": (".browser_launcher", "launch_browser_cdp"),
    "launch_engine_cdp": (".browser_launcher", "launch_engine_cdp"),
}


def __getattr__(name: str) -> object:
    spec = _LAZY_CLI_ATTRS.get(name)
    if spec is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    import importlib

    mod_name, attr_name = spec
    value: object = getattr(importlib.import_module(mod_name, __package__), attr_name)
    globals()[name] = value
    return value


def _get_cli_attr(name: str) -> Callable[..., object]:
    val = globals().get(name)
    if val is None:
        val = __getattr__(name)
    return val  # type: ignore[return-value]

_SUPPORTED_CLIENTS: tuple[str, ...] = (
    "hermes",
    "hermes-noca",
    "openclaw",
    "codex",
    "claude",
    "cursor",
    "antigravity",
    "windsurf",
    "http",
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="psycursis",
        description="Cross-platform multi-cursor MCP server wrapping cua-driver.",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"%(prog)s {__version__}",
    )
    parser.add_argument(
        "--backend",
        choices=["auto", "windows", "cua-driver", "noca-lite", "mock"],
        default="auto",
        help="Desktop backend (default: auto = cua-driver if installed, else the built-in one on Windows).",
    )
    parser.add_argument(
        "--allow-foreground",
        action="store_true",
        help="Let the built-in Windows backend borrow your real mouse and keyboard when an app offers no other way.",
    )
    parser.add_argument(
        "--noca-sandbox",
        default=None,
        help="Target NOCA Lite sandbox name (falls back to PSYCURSIS_NOCA_SANDBOX or 'my-lite').",
    )
    parser.add_argument(
        "--noca-bin",
        default=None,
        help="Path to the `noca` CLI binary (falls back to PSYCURSIS_NOCA_BIN / auto-discovery).",
    )
    parser.add_argument(
        "--cua-transport",
        choices=["auto", "stdio", "sdk", "cli"],
        default="auto",
        help="Transport used by cua-driver backend (default: auto).",
    )
    parser.add_argument(
        "--cursors",
        type=int,
        default=5,
        help="Initial cursor count when auto-initializing (default: 5).",
    )
    parser.add_argument(
        "--label-prefix",
        default="AI-",
        help="Prefix for cursor badge labels (default: AI- -> AI-01, AI-02, ...).",
    )
    parser.add_argument(
        "--conflict-policy",
        choices=["switched", "parallel", "serialize"],
        default="switched",
        help="Same-window pixel conflict policy (default: switched).",
    )
    parser.add_argument(
        "--enable-multitouch",
        action="store_true",
        help="Enable OS multi-touch backend (Windows PT_TOUCH / Linux /dev/uinput MT).",
    )
    parser.add_argument(
        "--cdp-url",
        default=None,
        help="Optional Chromium/Electron CDP endpoint (http://127.0.0.1:9222 or ws://...).",
    )
    parser.add_argument(
        "--cdp-mode",
        choices=["hybrid", "pointer", "touch"],
        default="hybrid",
        help="CDP injection mode for Chromium/Electron targets (default: hybrid).",
    )
    parser.add_argument(
        "--engine",
        choices=["chromium", "lightpanda", "remote"],
        default="chromium",
        help="Browser CDP engine preset (default: chromium).",
    )
    parser.add_argument(
        "--check-capabilities",
        action="store_true",
        help="Print detected host capabilities as JSON and exit 0.",
    )
    parser.add_argument(
        "--print-mcp-config",
        action="store_true",
        help="Print a ready-to-paste mcpServers JSON block and exit 0.",
    )
    parser.add_argument(
        "--tool-profile",
        choices=["full", "core", "browser", "qa", "cua", "reflex"],
        default="full",
        help="Restrict exposed MCP tools to reduce prompt tokens (default: full).",
    )
    parser.add_argument(
        "--print-config",
        choices=list(_SUPPORTED_CLIENTS),
        default=None,
        help="Print ready-to-paste MCP config for a specific agent harness and exit 0.",
    )
    parser.add_argument(
        "--doctor",
        action="store_true",
        help="Run environment, Rust core, capability, and MCP self-test diagnostics as JSON and exit 0.",
    )
    parser.add_argument(
        "--wsl-bridge",
        action="store_true",
        help="Detect WSL2 networking, probe CDP endpoints, print Windows launch commands, and exit 0.",
    )
    parser.add_argument(
        "--jev-mode",
        choices=["auto", "typesafe", "heuristic"],
        default="auto",
        help="Jev System-1 decision provider (default: auto).",
    )
    parser.add_argument(
        "--jev-url",
        default="https://api.typesafe.ai/v1/systemone",
        help="TypeSafe Jev /v1/systemone endpoint URL.",
    )
    parser.add_argument(
        "--preset",
        choices=["turbo", "balanced", "careful", "showcase"],
        default="balanced",
        help="Initial SwarmTuning preset (default: balanced).",
    )
    parser.add_argument(
        "--transport",
        choices=["stdio", "http"],
        default="stdio",
        help="MCP transport mode (default: stdio).",
    )
    parser.add_argument(
        "--host",
        default="127.0.0.1",
        help="Bind host for --transport http (default: 127.0.0.1).",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=8790,
        help="Bind port for --transport http (default: 8790).",
    )
    parser.add_argument(
        "--allowed-origins",
        default=None,
        help="Comma-separated trusted Origin URLs for Streamable HTTP CORS / DNS-rebinding allowlist.",
    )
    parser.add_argument(
        "--auth-token",
        default=None,
        help="Optional Bearer token for Streamable HTTP; falls back to PSYCURSIS_AUTH_TOKEN env var.",
    )
    parser.add_argument(
        "--block-destructive",
        action="store_true",
        help="Enable SecurityPolicy destructive-action blocking across coordinator calls.",
    )
    parser.add_argument(
        "--trace-file",
        default=None,
        help="Optional JSONL file path to record redacted swarm execution traces.",
    )
    parser.add_argument(
        "--auto-connect",
        action="store_true",
        help="Auto-discover an existing local Chromium/Chrome/Edge/Brave DevTools endpoint on ports 9222-9229.",
    )
    parser.add_argument(
        "--launch-browser",
        action="store_true",
        help="Auto-discover and launch Chromium/Chrome with CDP remote debugging enabled.",
    )
    parser.add_argument(
        "--headless",
        action="store_true",
        default=True,
        help="Launch browser in headless mode when --launch-browser is set (default: true).",
    )
    parser.add_argument(
        "--serve-decks",
        action="store_true",
        help="Also serve the interactive web decks over local HTTP alongside MCP.",
    )
    parser.add_argument(
        "--decks-port",
        type=int,
        default=8789,
        help="Bind port for --serve-decks HTTP server (default: 8789).",
    )
    parser.add_argument(
        "--worker",
        action="store_true",
        help="Run as a Streamable HTTP worker node serving a local isolated browser fleet.",
    )
    parser.add_argument(
        "--guest-agent",
        action="store_true",
        help="Run in-guest HTTP mode exposing /guest/delta and /guest/act alongside MCP.",
    )
    parser.add_argument(
        "--browsers",
        type=int,
        default=None,
        help="Number of local isolated browsers to spawn when --worker is set (default: 4).",
    )
    parser.add_argument(
        "--browser-isolation",
        choices=["context", "process"],
        default="context",
        help="Isolation mode for --worker local browser fleet (default: context).",
    )
    parser.add_argument(
        "--contexts-per-browser",
        type=int,
        default=5,
        help="Isolated BrowserContexts per Chromium process in context mode (default: 5).",
    )
    parser.add_argument(
        "--fleet",
        default=None,
        help="Comma-separated remote Streamable HTTP Psycursis worker URLs to register on startup.",
    )
    parser.add_argument(
        "--allowed-fleet-hosts",
        default=None,
        help="Comma-separated allowed hostnames for FleetMesh SSRF guard (falls back to PSYCURSIS_ALLOWED_FLEET_HOSTS).",
    )
    parser.add_argument(
        "--join",
        default=None,
        help="Hub Streamable HTTP URL for --worker nodes to auto-register and send heartbeats.",
    )
    parser.add_argument(
        "--worker-name",
        default=None,
        help="Optional worker identifier used with --join (default: worker-<hostname>-<port>).",
    )
    parser.add_argument(
        "--advertise-url",
        default=None,
        help="Optional externally reachable URL this worker advertises when joining a hub.",
    )
    parser.add_argument(
        "--heartbeat-interval",
        type=float,
        default=30.0,
        help="Seconds between --join heartbeats (0 disables periodic heartbeats; default: 30).",
    )
    parser.add_argument(
        "--visual-profile",
        choices=("auto", "off", "minimal", "standard", "spectacle"),
        default="auto",
        help="Overlay visual engine profile (default: auto).",
    )
    parser.add_argument("--watch-ag-ui", default=None, help="Optional AG-UI 1.0 SSE endpoint URL to mirror onto the live WebGL2 overlay.")
    parser.add_argument("--ag-ui-token", default=None, help="Optional Bearer token for --watch-ag-ui (falls back to PSYCURSIS_AG_UI_TOKEN).")
    parser.add_argument("--watch-pawl", default=None, help="Optional directory to watch for Pawl JSON reports (.pawl/last-report.json, pawl-check.json).")
    from .cli_reflex import register_reflex_cli_flags
    from .otlp_export import add_otlp_args

    register_reflex_cli_flags(parser)
    add_otlp_args(parser)
    return parser


def _decks_dir() -> Path:
    """The web decks: inside an installed package, or `examples/` when running from a clone."""
    here = Path(__file__).resolve()
    packaged = here.parent / "decks"
    return packaged if packaged.is_dir() else here.parents[2] / "examples"


def start_decks_http_server(
    directory: Path | None = None,
    host: str = "127.0.0.1",
    port: int = 8789,
) -> tuple[socketserver.TCPServer, threading.Thread, str]:
    """Start a quiet daemon HTTP server serving Psycursis interactive web decks."""
    decks_dir = directory if directory is not None else _decks_dir()

    class _QuietHandler(http.server.SimpleHTTPRequestHandler):
        # Close a connection that stays silent this long, so that such connections cannot pile up.
        timeout = 10

        def do_GET(self) -> None:
            if self.path.split("?", 1)[0] == "/favicon.ico":
                self.send_response(204)
                self.end_headers()
                return
            super().do_GET()

        def log_message(self, format: str, *args: object) -> None:
            return None

    # Chrome sometimes opens a spare connection and sends nothing on it for minutes. Each connection gets its
    # own thread, so that one never holds up the pages or the shutdown.
    class _ReusableTCPServer(socketserver.ThreadingTCPServer):
        allow_reuse_address = True
        daemon_threads = True

    handler = functools.partial(_QuietHandler, directory=str(decks_dir))
    httpd = _ReusableTCPServer((host, int(port)), handler)
    actual_port = httpd.server_address[1]
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    return httpd, thread, f"http://{host}:{actual_port}/swarm_playground.html"


def build_mcp_config(args: argparse.Namespace) -> dict[str, object]:
    """Generate a ready-to-paste mcpServers configuration dictionary."""
    from .harness import build_stdio_server_entry

    entry = build_stdio_server_entry(
        backend=args.backend,
        cua_transport=args.cua_transport,
        conflict_policy=args.conflict_policy,
        label_prefix=args.label_prefix,
        enable_multitouch=bool(args.enable_multitouch),
        tool_profile=getattr(args, "tool_profile", "full"),
        cdp_url=args.cdp_url,
        cdp_mode=args.cdp_mode,
        noca_sandbox=getattr(args, "noca_sandbox", None),
        auto_connect=bool(getattr(args, "auto_connect", False)),
        preset=args.preset if getattr(args, "preset", "balanced") != "balanced" else None,
        python_exe=sys.executable,
        allow_foreground=bool(getattr(args, "allow_foreground", False)),
    )
    if args.cdp_url and args.cdp_mode == "hybrid":
        # Preserve historical explicit --cdp-mode inclusion when --cdp-url is passed.
        entry_args = entry["args"]
        if isinstance(entry_args, list):
            entry_args.extend(["--cdp-mode", args.cdp_mode])
    return {"mcpServers": {"psycursis": entry}}


def _create_coordinator(args: argparse.Namespace) -> MultiCursorCoordinator:
    from .backends.cdp import CdpMultiPointerBackend
    from .backends.cua_driver import CuaDriverBackend
    from .backends.mock import MockMultiCursorBackend
    from .backends.multitouch import create_os_multitouch_backend
    from .backends.noca_lite import NocaLiteBackend
    from .backends.windows_desktop import WindowsDesktopBackend
    from .coordinator import MultiCursorCoordinator
    from .jev import JevClient
    from .models import ConflictPolicy, TargetWindow

    primary: CursorBackend
    if args.backend == "mock":
        primary = MockMultiCursorBackend()
    elif args.backend == "noca-lite":
        sandbox = (
            getattr(args, "noca_sandbox", None)
            or os.environ.get("PSYCURSIS_NOCA_SANDBOX")
            or "my-lite"
        )
        primary = NocaLiteBackend(
            sandbox=sandbox,
            noca_bin=getattr(args, "noca_bin", None),
        )
    elif args.backend == "cua-driver":
        primary = CuaDriverBackend(transport=args.cua_transport)
    else:
        primary = CuaDriverBackend(transport=args.cua_transport)
        built_in = WindowsDesktopBackend(allow_foreground=bool(getattr(args, "allow_foreground", False)))
        if args.backend == "windows" or (built_in.is_available() and not primary.is_available()):
            primary = built_in

    touch_backend = (
        create_os_multitouch_backend(max_contacts=max(args.cursors, 10))
        if args.enable_multitouch
        else None
    )
    vp = getattr(args, "visual_profile", "auto")
    overlay_cfg = {"profile": vp} if vp and vp != "auto" else None
    cdp_backend = (
        CdpMultiPointerBackend(args.cdp_url, mode=args.cdp_mode, overlay_config=overlay_cfg)
        if args.cdp_url
        else None
    )
    coordinator = MultiCursorCoordinator(
        primary_backend=primary,
        touch_backend=touch_backend,
        cdp_backend=cdp_backend,
        jev_client=JevClient(mode=args.jev_mode, api_url=args.jev_url),
    )
    coordinator.set_tuning(preset=args.preset)
    if args.block_destructive:
        coordinator.set_policy(block_destructive=True)
    if args.trace_file:
        coordinator.tracer.start(path=args.trace_file)
    coordinator.conflict_policy = ConflictPolicy(args.conflict_policy)
    if args.cdp_url:
        coordinator.default_target = TargetWindow(cdp_url=args.cdp_url)
    return coordinator


async def _run_early_mode(args: argparse.Namespace) -> int | None:
    if args.print_config:
        from .harness import render_client_config

        sys.stdout.write(
            render_client_config(
                args.print_config,
                backend=args.backend,
                tool_profile=args.tool_profile,
                transport=args.transport,
                host=args.host,
                port=args.port,
                cdp_url=args.cdp_url,
                noca_sandbox=getattr(args, "noca_sandbox", None),
                auto_connect=bool(getattr(args, "auto_connect", False)),
                preset=args.preset if getattr(args, "preset", "balanced") != "balanced" else None,
                allow_foreground=bool(getattr(args, "allow_foreground", False)),
            )
        )
        return 0
    if args.print_mcp_config:
        sys.stdout.write(json.dumps(build_mcp_config(args), indent=2) + "\n")
        return 0
    if args.wsl_bridge:
        from .wsl_bridge import get_host_bridge_status

        status = await get_host_bridge_status()
        sys.stdout.write(json.dumps(status, indent=2) + "\n")
        return 0
    return None


async def _configure_fleet(args: argparse.Namespace, coordinator: MultiCursorCoordinator) -> None:
    if getattr(args, "worker", False):
        args.transport = "http"
    if getattr(args, "allowed_fleet_hosts", None):
        coordinator.mesh.allowed_hosts = {
            h.strip().lower() for h in str(args.allowed_fleet_hosts).split(",") if h.strip()
        } or None
    fleet_urls = (
        [u.strip() for u in str(args.fleet).split(",") if u.strip()]
        if getattr(args, "fleet", None)
        else []
    )
    fleet_token = (
        args.auth_token
        or os.environ.get("PSYCURSIS_FLEET_TOKEN")
        or os.environ.get("PSYCURSIS_AUTH_TOKEN")
        or ""
    ).strip() or None
    for idx, peer_url in enumerate(fleet_urls):
        coordinator.mesh.register_node(
            name=f"worker-{idx + 1}",
            url=peer_url,
            auth_token=fleet_token,
            max_browsers=int(getattr(args, "browsers", None) or 10),
        )
    if getattr(args, "worker", False):
        spawn_n = int(getattr(args, "browsers", None) or 4)
        try:
            st = await coordinator.local_fleet.spawn(
                count=spawn_n,
                isolation=str(getattr(args, "browser_isolation", "context")),
                contexts_per_browser=int(getattr(args, "contexts_per_browser", 5)),
                headless=bool(args.headless),
            )
            raw_urls = st.get("cdp_urls")
            if not args.cdp_url and isinstance(raw_urls, list) and raw_urls:
                from .models import TargetWindow

                args.cdp_url = str(raw_urls[0])
                coordinator.default_target = TargetWindow(cdp_url=args.cdp_url)
            sys.stderr.write(
                f"[psycursis] Worker fleet ready: {st['total_browsers']} browsers "
                f"across {st['process_count']} Chromium process(es) ({st['isolation']})\n"
            )
        except Exception as exc:
            sys.stderr.write(f"[psycursis] WARNING: Worker browser spawn failed: {exc}\n")


def _start_background_watchers(
    args: argparse.Namespace,
    coordinator: MultiCursorCoordinator,
    bg_stop: asyncio.Event,
) -> list[asyncio.Task[object]]:
    tasks: list[asyncio.Task[object]] = []
    if getattr(args, "watch_ag_ui", None):
        from .ag_ui import AgUiVisualBridge

        ag_tok = (
            args.ag_ui_token or os.environ.get("PSYCURSIS_AG_UI_TOKEN") or ""
        ).strip() or None
        ag_bridge = AgUiVisualBridge(coordinator)
        tasks.append(
            asyncio.create_task(
                ag_bridge.watch_url(str(args.watch_ag_ui), auth_token=ag_tok, stop_event=bg_stop)
            )
        )
    if getattr(args, "watch_pawl", None):
        from .pawl_bridge import PawlReportWatcher

        pawl_watcher = PawlReportWatcher(coordinator, Path(str(args.watch_pawl)))
        tasks.append(asyncio.create_task(pawl_watcher.run(stop_event=bg_stop)))
    from .otlp_export import attach_otlp_exporter

    otlp_task = attach_otlp_exporter(args, coordinator, bg_stop)
    if otlp_task is not None:
        tasks.append(otlp_task)
    return tasks


async def _start_worker_heartbeat(
    args: argparse.Namespace,
    host: str,
    port: int,
    auth_token: str | None,
) -> asyncio.Task[None] | None:
    join_url = getattr(args, "join", None)
    if not (getattr(args, "worker", False) and join_url):
        return None
    import socket as _sock

    from .fleet import register_with_hub

    worker_name = str(getattr(args, "worker_name", None) or f"worker-{_sock.gethostname()}-{port}")
    adv_host = "127.0.0.1" if host in {"0.0.0.0", "::"} else host
    adv_url = str(getattr(args, "advertise_url", None) or f"http://{adv_host}:{port}")
    max_b = int(getattr(args, "browsers", None) or 4)
    hb_interval = max(0.0, float(getattr(args, "heartbeat_interval", 30.0)))
    try:
        await register_with_hub(
            str(join_url),
            worker_name=worker_name,
            advertise_url=adv_url,
            max_browsers=max_b,
            auth_token=auth_token,
        )
        sys.stderr.write(f"[psycursis] Worker '{worker_name}' joined hub {join_url} as {adv_url}\n")
    except Exception as exc:
        sys.stderr.write(f"[psycursis] WARNING: Failed to join hub {join_url}: {exc}\n")

    if hb_interval <= 0:
        return None

    async def _heartbeat_loop() -> None:
        while True:
            await asyncio.sleep(hb_interval)
            try:
                await register_with_hub(
                    str(join_url),
                    worker_name=worker_name,
                    advertise_url=adv_url,
                    max_browsers=max_b,
                    auth_token=auth_token,
                )
            except Exception as exc:
                sys.stderr.write(f"[psycursis] WARNING: Hub heartbeat failed for '{worker_name}': {exc}\n")

    return asyncio.create_task(_heartbeat_loop())


async def _serve_http_mode(
    args: argparse.Namespace,
    server: MultiCursorMcpServer,
) -> None:
    allowed_origins = (
        [o.strip() for o in args.allowed_origins.split(",") if o.strip()]
        if args.allowed_origins
        else None
    )
    auth_token = (args.auth_token or os.environ.get("PSYCURSIS_AUTH_TOKEN") or "").strip() or None
    if args.host not in {"127.0.0.1", "localhost", "::1"} and not auth_token:
        sys.stderr.write(
            f"[psycursis] WARNING: Binding Streamable HTTP MCP to non-loopback host "
            f"'{args.host}' without --auth-token or PSYCURSIS_AUTH_TOKEN.\n"
        )
    http_srv = cast(
        "StreamableHttpMcpServer",
        _get_cli_attr("StreamableHttpMcpServer")(
            server,
            host=args.host,
            port=args.port,
            allowed_origins=allowed_origins,
            auth_token=auth_token,
        ),
    )
    host, port = await http_srv.start()
    sys.stderr.write(f"[psycursis] Streamable HTTP MCP listening on http://{host}:{port}/mcp\n")
    heartbeat_task = await _start_worker_heartbeat(args, host, port, auth_token)
    try:
        await http_srv.serve_forever()
    finally:
        if heartbeat_task is not None:
            heartbeat_task.cancel()
            try:
                await heartbeat_task
            except asyncio.CancelledError as exc:
                logger.debug("Heartbeat task cancelled during CLI shutdown: %s", exc)
        if hasattr(http_srv, "stop"):
            try:
                await http_srv.stop()
            except (OSError, RuntimeError, TimeoutError, ValueError, TypeError, AttributeError) as exc:
                logger.debug("HTTP server stop failed during CLI shutdown: %s", exc)


async def _cleanup_runtime(
    args: argparse.Namespace,
    coordinator: MultiCursorCoordinator,
    bg_stop: asyncio.Event,
    bg_tasks: list[asyncio.Task[object]],
    decks_httpd: socketserver.TCPServer | None,
    launched_proc: object,
    launched_profile_dir: str | None,
) -> None:
    bg_stop.set()
    for t in bg_tasks:
        t.cancel()
    for t in bg_tasks:
        try:
            await t
        except (asyncio.CancelledError, OSError, RuntimeError, TimeoutError, ValueError, TypeError, AttributeError) as exc:
            logger.debug("Background task did not exit cleanly: %s", exc)
    await coordinator.close_pool()
    if getattr(args, "worker", False):
        await coordinator.close_local_fleet()
    if decks_httpd is not None:
        decks_httpd.shutdown()
        decks_httpd.server_close()
    if launched_proc is not None:
        terminate_fn = getattr(launched_proc, "terminate", None)
        if callable(terminate_fn):
            terminate_fn()
    if launched_profile_dir is not None:
        shutil.rmtree(launched_profile_dir, ignore_errors=True)


async def _run_async(args: argparse.Namespace) -> int:
    early_rc = await _run_early_mode(args)
    if early_rc is not None:
        return early_rc

    if args.auto_connect and not args.cdp_url:
        found = _get_cli_attr("discover_running_cdp")()
        if isinstance(found, dict):
            args.cdp_url = str(found["cdp_url"])
            sys.stderr.write(
                f"[psycursis] Auto-connected to {found.get('browser') or 'Chromium'} at {args.cdp_url}\n"
            )
        else:
            sys.stderr.write("[psycursis] --auto-connect found no running CDP endpoint on ports 9222-9229\n")

    launched_proc = None
    launched_profile_dir: str | None = None
    if args.launch_browser and not args.cdp_url:
        eng = str(getattr(args, "engine", "chromium"))
        if eng == "chromium":
            info = _get_cli_attr("launch_browser_cdp")(port=9222, headless=bool(args.headless))
        else:
            info = _get_cli_attr("launch_engine_cdp")(engine=eng, port=9222, headless=bool(args.headless))
        assert isinstance(info, dict)
        launched_proc = info.get("process")
        launched_profile_dir = str(info.get("user_data_dir") or "") or None
        args.cdp_url = str(info["cdp_url"])

    coordinator = _create_coordinator(args)
    if callable(getattr(coordinator, "set_reflex_policy", None)):
        coordinator.set_reflex_policy(execution_mode=args.mode, grounder_mode=args.grounder)
    decks_httpd = None
    bg_stop = asyncio.Event()
    bg_tasks: list[asyncio.Task[object]] = []
    try:
        await _configure_fleet(args, coordinator)
        if args.doctor:
            from .harness import run_doctor

            report = await run_doctor(coordinator, tool_profile=args.tool_profile)
            sys.stdout.write(json.dumps(report, indent=2) + "\n")
            return 0 if report.get("ok") else 1
        if args.check_capabilities:
            sys.stdout.write(json.dumps(coordinator.capabilities().to_dict(), indent=2) + "\n")
            return 0

        from .mcp_server import MultiCursorMcpServer

        server = MultiCursorMcpServer(coordinator, tool_profile=args.tool_profile)
        if getattr(args, "serve_decks", False):
            decks_httpd, _decks_thread, decks_url = start_decks_http_server(
                host=args.host,
                port=int(getattr(args, "decks_port", 8789)),
            )
            base = decks_url.rsplit("/", 1)[0]
            sys.stderr.write(
                f"[psycursis] Web decks ready:\n"
                f"  • Obstacle Deck: {base}/obstacle_course.html\n"
                f"  • Playground:    {base}/swarm_playground.html\n"
                f"  • Trace Cinema:  {base}/trace_cinema.html\n"
            )
        bg_tasks = _start_background_watchers(args, coordinator, bg_stop)
        if getattr(args, "guest_agent", False):
            sys.stderr.write(
                f"[psycursis] guest-agent mode active on http://{args.host}:{args.port} (/guest/delta, /guest/act)\n"
            )
            await _serve_http_mode(args, server)
        elif args.transport == "http":
            await _serve_http_mode(args, server)
        else:
            await server.run_stdio()
    finally:
        await _cleanup_runtime(
            args, coordinator, bg_stop, bg_tasks, decks_httpd, launched_proc, launched_profile_dir
        )
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    raw = list(argv) if argv is not None else sys.argv[1:]
    if raw and raw[0] == "do":
        from .cli_daemon import handle_do_command

        return handle_do_command(raw[1:])
    parser = build_parser()
    args = parser.parse_args(raw)
    return asyncio.run(_run_async(args))


if __name__ == "__main__":
    raise SystemExit(main())
