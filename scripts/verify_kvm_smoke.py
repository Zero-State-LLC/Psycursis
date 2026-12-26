"""Live /dev/kvm smoke test for Firecracker, Cloud Hypervisor, and BwrapOverlaySeatProvider.

Intended to run in GitHub-hosted `ubuntu-latest` via `.github/workflows/kvm-smoke.yml`
(`workflow_dispatch`). Uses Python 3.10+ stdlib only and zero `Any` annotations.
"""

from __future__ import annotations

import argparse
import fcntl
import json
import os
import subprocess
import tempfile
import time
from pathlib import Path

from psycursis.seat_fabric import SeatSnapshot, VirtualSeat
from psycursis.seat_fabric_bwrap import BwrapOverlaySeatProvider, probe_zero_docker_host
from psycursis.seat_fabric_microvm import FirecrackerApiClient, UnixSocketHttpClient

_KVM_GET_API_VERSION = 0xAE00


def _check_kvm_api() -> int:
    fd = os.open("/dev/kvm", os.O_RDWR)
    try:
        version = int(fcntl.ioctl(fd, _KVM_GET_API_VERSION, 0))
    finally:
        os.close(fd)
    if version != 12:
        raise RuntimeError(f"Unexpected KVM API version: {version} (expected 12)")
    return version


def _wait_for_socket(sock_path: Path, proc: subprocess.Popen[bytes], timeout_s: float = 5.0) -> None:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            raise RuntimeError(f"Process exited early with code {proc.returncode} before creating {sock_path}")
        if sock_path.exists():
            return
        time.sleep(0.05)
    raise TimeoutError(f"Timed out waiting for socket {sock_path}")


def _terminate_proc(proc: subprocess.Popen[bytes]) -> None:
    if proc.poll() is not None:
        return
    proc.terminate()
    try:
        proc.wait(timeout=3.0)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait(timeout=3.0)


def _run_bwrap_smoke(tmp_root: Path) -> dict[str, object]:
    provider = BwrapOverlaySeatProvider(tmp_root / "bwrap-seats")
    seat = provider.provision({"seat_id": "kvm-smoke-seat", "labels": {"ci": "kvm-smoke"}})
    snap = provider.snapshot(seat, "snap-1")
    forked = provider.fork(snap, "kvm-smoke-fork")
    if not isinstance(seat, VirtualSeat) or not isinstance(snap, SeatSnapshot) or not isinstance(forked, VirtualSeat):
        raise TypeError("Unexpected seat/snapshot types from BwrapOverlaySeatProvider")
    status_before = provider.status(seat)
    provider.retire(forked)
    provider.retire(seat)
    return {
        "ok": True,
        "seat_id": seat.seat_id,
        "snapshot_id": snap.snapshot_id,
        "fork_id": forked.seat_id,
        "status_before_retire": status_before,
    }


def _run_firecracker_smoke(
    binary: Path,
    kernel: Path,
    rootfs: Path,
    tmp_root: Path,
) -> dict[str, object]:
    sock1 = tmp_root / "fc1.sock"
    sock2 = tmp_root / "fc2.sock"
    vsock1 = tmp_root / "fc1.vsock"
    snap_path = tmp_root / "fc.snap"
    mem_path = tmp_root / "fc.mem"

    fc1 = subprocess.Popen(
        [str(binary), "--api-sock", str(sock1)],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
    )
    fc2: subprocess.Popen[bytes] | None = None
    try:
        _wait_for_socket(sock1, fc1)
        ver_resp = UnixSocketHttpClient(str(sock1)).request("GET", "/version")
        ver_data = json.loads(ver_resp.body) if ver_resp.body else {}

        client1 = FirecrackerApiClient(str(sock1), timeout=10.0)
        boot_resps = client1.configure_and_start(
            str(kernel),
            str(rootfs),
            vcpu_count=1,
            mem_size_mib=128,
            vsock_guest_cid=3,
            vsock_uds_path=str(vsock1),
        )
        time.sleep(0.3)
        snap_resps = client1.create_snapshot(str(snap_path), str(mem_path), diff=False)
        if not snap_path.is_file() or not mem_path.is_file():
            raise RuntimeError("Firecracker snapshot files were not created")
        snap_bytes = snap_path.stat().st_size
        mem_bytes = mem_path.stat().st_size
        _terminate_proc(fc1)
        vsock1.unlink(missing_ok=True)

        fc2 = subprocess.Popen(
            [str(binary), "--api-sock", str(sock2)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
        )
        _wait_for_socket(sock2, fc2)
        client2 = FirecrackerApiClient(str(sock2), timeout=10.0)
        load_resp = client2.load_snapshot(
            str(snap_path),
            str(mem_path),
            enable_diff=True,
            resume=True,
        )
        return {
            "ok": True,
            "version": ver_data.get("firecracker_version", "unknown"),
            "boot_statuses": [r.status for r in boot_resps],
            "snapshot_statuses": [r.status for r in snap_resps],
            "load_status": load_resp.status,
            "snapshot_bytes": snap_bytes,
            "mem_bytes": mem_bytes,
        }
    finally:
        _terminate_proc(fc1)
        vsock1.unlink(missing_ok=True)
        if fc2 is not None:
            _terminate_proc(fc2)


def _run_cloud_hypervisor_smoke(binary: Path, tmp_root: Path) -> dict[str, object]:
    sock = tmp_root / "ch.sock"
    proc = subprocess.Popen(
        [str(binary), "--api-socket", str(sock)],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
    )
    try:
        _wait_for_socket(sock, proc)
        ping_resp = UnixSocketHttpClient(str(sock)).request("GET", "/api/v1/vmm.ping")
        ping_data = json.loads(ping_resp.body) if ping_resp.body else {}
        if ping_resp.status != 200 or "version" not in ping_data:
            raise RuntimeError(f"Unexpected Cloud Hypervisor ping response: {ping_resp.status} {ping_resp.body!r}")
        return {
            "ok": True,
            "version": str(ping_data["version"]),
            "ping_status": ping_resp.status,
        }
    finally:
        _terminate_proc(proc)


def main() -> int:
    ap = argparse.ArgumentParser(description="Verify real /dev/kvm Firecracker, Cloud Hypervisor, and bwrap-overlay")
    ap.add_argument("--firecracker", type=Path, required=True)
    ap.add_argument("--cloud-hypervisor", type=Path, required=True)
    ap.add_argument("--kernel", type=Path, required=True)
    ap.add_argument("--rootfs", type=Path, required=True)
    args = ap.parse_args()

    kvm_api_version = _check_kvm_api()
    probe = probe_zero_docker_host()
    if not probe.get("kvm") or not probe.get("bwrap") or not probe.get("xvfb"):
        raise RuntimeError(f"Host missing expected capabilities for KVM smoke: {probe}")
    if probe.get("docker_required") is not False:
        raise RuntimeError(f"Expected docker_required=False, got: {probe}")

    with tempfile.TemporaryDirectory(prefix="psycursis-kvm-smoke-") as td:
        tmp_root = Path(td)
        bwrap_res = _run_bwrap_smoke(tmp_root)
        fc_res = _run_firecracker_smoke(args.firecracker, args.kernel, args.rootfs, tmp_root)
        ch_res = _run_cloud_hypervisor_smoke(args.cloud_hypervisor, tmp_root)

    summary: dict[str, object] = {
        "ok": True,
        "kvm_api_version": kvm_api_version,
        "probe": probe,
        "bwrap_overlay": bwrap_res,
        "firecracker": fc_res,
        "cloud_hypervisor": ch_res,
    }
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
