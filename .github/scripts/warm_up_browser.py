"""Start the browser once before the tests run.

The first start on a fresh CI machine can take longer than the 15 seconds that the browser tests
allow, because nothing is in the disk cache yet. This never fails the job: that is up to the tests.
"""

from __future__ import annotations

import shutil
import socket
import subprocess
import time

from psycursis.browser_launcher import discover_running_cdp, launch_browser_cdp

LIMIT_S = 90.0


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def warm_up(enable_gpu: bool) -> None:
    port = _free_port()
    started = time.monotonic()
    browser = launch_browser_cdp(port=port, headless=True, enable_gpu=enable_gpu)
    proc = browser["process"]
    ready = False
    try:
        while not ready and proc.poll() is None and time.monotonic() - started < LIMIT_S:
            ready = discover_running_cdp(ports=[port], timeout=0.5) is not None
            if not ready:
                time.sleep(0.2)
    finally:
        took = time.monotonic() - started
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
        shutil.rmtree(browser["user_data_dir"], ignore_errors=True)
    outcome = "Browser ready" if ready else "::warning::Browser not ready"
    print(f"{outcome} after {took:.1f}s (gpu={enable_gpu})", flush=True)


if __name__ == "__main__":
    # The tests use both sets of flags, and each loads different libraries.
    for gpu in (False, True):
        try:
            warm_up(gpu)
        except (OSError, RuntimeError) as exc:
            print(f"::warning::Browser warm-up skipped: {exc}", flush=True)
