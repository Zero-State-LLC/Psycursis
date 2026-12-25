"""Cross-platform Chromium/Chrome discovery and CDP launch helper."""

from __future__ import annotations

import json
import logging
import os
import shutil
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

_LINUX_CANDIDATES = (
    ("google-chrome", "Google Chrome"),
    ("google-chrome-stable", "Google Chrome"),
    ("chrome", "Google Chrome"),
    ("chromium", "Chromium"),
    ("chromium-browser", "Chromium"),
    ("microsoft-edge", "Microsoft Edge"),
    ("brave-browser", "Brave"),
)

_MAC_CANDIDATES = (
    ("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome", "Google Chrome"),
    ("/Applications/Chromium.app/Contents/MacOS/Chromium", "Chromium"),
    ("/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge", "Microsoft Edge"),
    ("/Applications/Brave Browser.app/Contents/MacOS/Brave Browser", "Brave"),
)

_WIN_CANDIDATES = (
    (r"C:\Program Files\Google\Chrome\Application\chrome.exe", "Google Chrome"),
    (r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe", "Google Chrome"),
    (r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe", "Microsoft Edge"),
    (r"C:\Program Files\Microsoft\Edge\Application\msedge.exe", "Microsoft Edge"),
)

_WSL_CANDIDATES = (
    ("/mnt/c/Program Files/Google/Chrome/Application/chrome.exe", "Google Chrome (Windows)"),
    ("/mnt/c/Program Files (x86)/Microsoft/Edge/Application/msedge.exe", "Microsoft Edge (Windows)"),
)


def _is_snap_stub(path: str) -> bool:
    """Detect Ubuntu snap wrapper scripts that fail inside headless/sandboxed hosts."""
    try:
        p = Path(path)
        if not p.is_file() or p.stat().st_size > 16384:
            return False
        head = p.read_text(encoding="utf-8", errors="ignore")[:512]
        return "snap" in head and "chromium" in head
    except OSError:
        return False


def _playwright_candidates() -> list[tuple[str, str, str]]:
    """Scan Playwright browser cache directories for runnable Chromium binaries."""
    roots: list[Path] = []
    env_root = os.environ.get("PLAYWRIGHT_BROWSERS_PATH", "").strip()
    if env_root and env_root != "0":
        roots.append(Path(env_root))
    roots.append(Path.home() / ".cache" / "ms-playwright")
    if sys.platform.startswith("linux"):
        roots.append(Path("/root/.cache/ms-playwright"))

    globs = (
        ("chromium-*/chrome-linux*/chrome", "Playwright Chromium", "playwright"),
        ("chromium-*/chrome-mac*/Chromium.app/Contents/MacOS/Chromium", "Playwright Chromium", "playwright"),
        ("chromium-*/chrome-win*/chrome.exe", "Playwright Chromium", "playwright"),
        ("chromium_headless_shell-*/chrome-linux*/headless_shell", "Playwright Headless Shell", "playwright_shell"),
        ("chromium_headless_shell-*/chrome-*/chrome-headless-shell", "Playwright Headless Shell", "playwright_shell"),
    )
    out: list[tuple[str, str, str]] = []
    seen: set[str] = set()
    for root in roots:
        try:
            if not root.is_dir():
                continue
            for pat, label, tag in globs:
                for match in sorted(root.glob(pat), reverse=True):
                    try:
                        s = str(match)
                        if s not in seen and match.is_file():
                            seen.add(s)
                            out.append((s, label, tag))
                    except OSError as exc:
                        logger.debug("Skipping unreadable browser candidate %s: %s", match, exc)
                        continue
        except OSError as exc:
            logger.debug("Skipping unreadable browser root %s: %s", root, exc)
            continue
    return out


def discover_browsers() -> list[dict[str, Any]]:
    """Discover installed Chromium-family browsers across Linux, macOS, Windows, Playwright, and WSL2."""
    found: list[dict[str, Any]] = []
    seen_paths: set[str] = set()

    def _add(path: str, name: str, platform_hint: str) -> None:
        if path in seen_paths:
            return
        if not os.path.isfile(path):
            return
        seen_paths.add(path)
        found.append(
            {
                "name": name,
                "path": path,
                "platform": platform_hint,
                "is_snap_stub": _is_snap_stub(path),
            }
        )

    if sys.platform == "darwin":
        for path, name in _MAC_CANDIDATES:
            _add(path, name, "darwin")
    elif sys.platform == "win32":
        for path, name in _WIN_CANDIDATES:
            _add(path, name, "win32")
    else:
        for exe, name in _LINUX_CANDIDATES:
            resolved = shutil.which(exe)
            if resolved:
                _add(resolved, name, "linux")

    for path, name, tag in _playwright_candidates():
        _add(path, name, tag)

    if sys.platform != "darwin" and sys.platform != "win32":
        for path, name in _WSL_CANDIDATES:
            _add(path, name, "wsl_host")

    # Prefer runnable non-stub native binaries (full Chrome before headless_shell, native before wsl_host).
    rank = {"linux": 0, "darwin": 0, "win32": 0, "playwright": 1, "playwright_shell": 2, "wsl_host": 3}
    found.sort(key=lambda b: (bool(b["is_snap_stub"]), rank.get(str(b["platform"]), 2)))
    return found


_INTERNAL_URL_PREFIXES = ("about:", "chrome://", "chrome-extension://", "devtools://", "edge://")


def _score_cdp_targets(
    opener: urllib.request.OpenerDirector,
    host: str,
    port: int,
    timeout: float,
) -> tuple[int, int, str | None]:
    """Rank a CDP endpoint by whether it hosts real loaded pages vs idle about:blank."""
    list_url = f"http://{host}:{int(port)}/json/list"
    try:
        with opener.open(list_url, timeout=timeout) as resp:
            if getattr(resp, "status", 200) != 200:
                return (1, 0, None)
            targets = json.loads(resp.read().decode("utf-8"))
    except (urllib.error.URLError, TimeoutError, OSError, ValueError):
        return (1, 0, None)

    if not isinstance(targets, list):
        return (1, 0, None)

    active_pages = 0
    best_score = 1
    preferred_url: str | None = None
    for item in targets:
        if not isinstance(item, dict) or item.get("type") != "page":
            continue
        raw_url = str(item.get("url") or "").strip()
        if not raw_url or raw_url.startswith(_INTERNAL_URL_PREFIXES):
            continue
        active_pages += 1
        if raw_url.startswith(("http://", "https://")):
            if best_score < 3:
                best_score = 3
                preferred_url = raw_url
        elif best_score < 2:
            best_score = 2
            preferred_url = raw_url
    return (best_score, active_pages, preferred_url)


def discover_all_running_cdp(
    ports: Sequence[int] = range(9222, 9260),
    host: str = "127.0.0.1",
    timeout: float = 0.3,
) -> list[dict[str, Any]]:
    """Return all reachable local CDP browser endpoints ranked by live loaded pages."""
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    candidates: list[tuple[tuple[int, int], dict[str, Any]]] = []
    for port in ports:
        url = f"http://{host}:{int(port)}/json/version"
        try:
            with opener.open(url, timeout=timeout) as resp:
                if getattr(resp, "status", 200) != 200:
                    continue
                data = json.loads(resp.read().decode("utf-8"))
            if isinstance(data, dict) and (data.get("webSocketDebuggerUrl") or data.get("Browser")):
                score, active_pages, preferred_url = _score_cdp_targets(opener, host, int(port), timeout)
                candidates.append(
                    (
                        (score, -int(port)),
                        {
                            "cdp_url": f"http://{host}:{int(port)}",
                            "port": int(port),
                            "browser": str(data.get("Browser", "")),
                            "ws_url": data.get("webSocketDebuggerUrl"),
                            "active_pages": active_pages,
                            "preferred_url": preferred_url,
                        },
                    )
                )
        except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
            logger.debug("CDP probe failed for %s: %s", url, exc)
            continue
    candidates.sort(key=lambda pair: pair[0], reverse=True)
    return [item for _, item in candidates]


def discover_running_cdp(
    ports: Sequence[int] = range(9222, 9230),
    host: str = "127.0.0.1",
    timeout: float = 0.35,
) -> dict[str, Any] | None:
    """Probe local ports for CDP and prefer endpoints hosting real loaded pages."""
    found = discover_all_running_cdp(ports=ports, host=host, timeout=timeout)
    return found[0] if found else None


def _headless_gpu_flags(
    binary: str,
    *,
    enable_gpu: bool,
    platform: str | None = None,
    environ: Mapping[str, str] | None = None,
) -> list[str]:
    """Return Chromium headless GPU flags for the target binary, platform, and display env."""
    if not enable_gpu:
        return ["--disable-gpu"]
    plat = sys.platform if platform is None else platform
    if not plat.startswith("linux"):
        return []
    env = os.environ if environ is None else environ
    has_display = bool(env.get("DISPLAY", "").strip() or env.get("WAYLAND_DISPLAY", "").strip())
    if "/snap/" in binary or not has_display:
        return [
            "--use-gl=angle",
            "--use-angle=swiftshader",
            "--enable-unsafe-swiftshader",
            "--ignore-gpu-blocklist",
        ]
    return ["--use-gl=angle", "--use-angle=gl", "--ignore-gpu-blocklist"]


def launch_browser_cdp(
    port: int = 9222,
    url: str = "about:blank",
    headless: bool = True,
    binary: str | None = None,
    user_data_dir: str | None = None,
    enable_gpu: bool = False,
) -> dict[str, Any]:
    """Launch a Chromium-family browser configured for remote CDP debugging."""
    chosen = binary
    if not chosen:
        candidates = [
            b
            for b in discover_browsers()
            if not b["is_snap_stub"] and b.get("platform") != "wsl_host"
        ]
        if not candidates:
            raise RuntimeError(
                "No runnable Chromium-family browser found (install Chrome/Chromium or pass binary)."
            )
        chosen = str(candidates[0]["path"])

    profile_dir = user_data_dir or tempfile.mkdtemp(prefix="psycursis-cdp-")
    cmd = [
        chosen,
        f"--remote-debugging-port={int(port)}",
        f"--user-data-dir={profile_dir}",
        "--no-first-run",
        "--no-default-browser-check",
        "--no-proxy-server",
        "--disable-dev-shm-usage",
        "--disable-background-timer-throttling",
        "--disable-renderer-backgrounding",
    ]
    if headless:
        cmd.append("--headless=new")
        cmd.extend(_headless_gpu_flags(chosen, enable_gpu=enable_gpu))
    if sys.platform.startswith("linux") and (
        headless or (hasattr(os, "geteuid") and os.geteuid() == 0)
    ):
        cmd.append("--no-sandbox")
    cmd.append(url)

    proc = subprocess.Popen(
        cmd,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    return {
        "pid": proc.pid,
        "binary": chosen,
        "cdp_url": f"http://127.0.0.1:{int(port)}",
        "user_data_dir": profile_dir,
        "headless": headless,
        "url": url,
        "process": proc,
    }


def discover_lightpanda() -> str | None:
    """Return path to a local `lightpanda` binary if installed on PATH or common dirs."""
    found = shutil.which("lightpanda")
    if found:
        return found
    for cand in (Path.home() / ".local" / "bin" / "lightpanda", Path("/usr/local/bin/lightpanda")):
        if cand.is_file() and os.access(cand, os.X_OK):
            return str(cand)
    return None


def launch_engine_cdp(
    engine: str = "chromium",
    *,
    port: int = 9222,
    cdp_url: str | None = None,
    url: str = "about:blank",
    headless: bool = True,
    enable_gpu: bool = True,
) -> dict[str, Any]:
    """Launch or attach a CDP endpoint for `chromium`, `lightpanda`, or `remote` engines."""
    eng = str(engine or "chromium").strip().lower()
    if eng == "remote":
        if not cdp_url:
            raise ValueError("engine='remote' requires cdp_url")
        return {"engine": "remote", "cdp_url": cdp_url.rstrip("/"), "process": None, "user_data_dir": None}
    if eng == "lightpanda":
        binary = discover_lightpanda()
        if not binary:
            raise FileNotFoundError("lightpanda binary not found on PATH; install lightpanda or use --engine chromium")
        proc = subprocess.Popen(
            [binary, "serve", "--host", "127.0.0.1", "--port", str(int(port))],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        return {
            "engine": "lightpanda",
            "pid": proc.pid,
            "binary": binary,
            "cdp_url": f"http://127.0.0.1:{int(port)}",
            "user_data_dir": None,
            "headless": True,
            "url": url,
            "process": proc,
        }
    if eng != "chromium":
        raise ValueError(f"Unsupported engine {engine!r} (expected chromium|lightpanda|remote)")
    info = launch_browser_cdp(port=port, url=url, headless=headless, enable_gpu=enable_gpu)
    info["engine"] = "chromium"
    return info
