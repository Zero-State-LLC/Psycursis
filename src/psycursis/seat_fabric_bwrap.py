"""Rootless Bubblewrap + OverlayFS + Xvfb SeatProvider (zero Docker, zero deps, zero Any)."""

from __future__ import annotations

import importlib
import json
import os
import shutil
import subprocess
import time
import uuid
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from ._types import opt_str
from .native_platform_ext import sha256_hex
from .policy import redact_sensitive_text


@dataclass(frozen=True)
class BwrapCommandResult:
    """Result returned by an injected or default subprocess command runner."""

    returncode: int
    stdout: str = ""
    stderr: str = ""


class _CommandResultLike(Protocol):
    @property
    def returncode(self) -> int: ...
    @property
    def stdout(self) -> str: ...
    @property
    def stderr(self) -> str: ...


BwrapRunner = Callable[[Sequence[str]], _CommandResultLike]
ProcessLauncher = Callable[[Sequence[str]], object]


def _default_bwrap_runner(cmd: Sequence[str]) -> BwrapCommandResult:
    argv = [str(part) for part in cmd]
    if not argv:
        return BwrapCommandResult(returncode=127, stderr="empty command")
    try:
        proc = subprocess.run(argv, capture_output=True, text=True, check=False)
        return BwrapCommandResult(int(proc.returncode), proc.stdout or "", proc.stderr or "")
    except FileNotFoundError:
        return BwrapCommandResult(returncode=127, stderr=f"{argv[0]}: not found")
    except OSError as exc:
        return BwrapCommandResult(returncode=126, stderr=str(exc))


def _default_process_launcher(cmd: Sequence[str]) -> subprocess.Popen[str]:
    return subprocess.Popen(
        [str(part) for part in cmd],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        text=True,
    )


def _validate_id(value: str, field_name: str) -> str:
    clean = value.strip()
    if not clean:
        raise ValueError(f"{field_name} must be a non-empty string")
    if clean.startswith("-"):
        raise ValueError(f"{field_name} must not start with '-'")
    if any(ch.isspace() or ord(ch) < 32 for ch in clean):
        raise ValueError(f"{field_name} must not contain whitespace or control characters")
    if "/" in clean or "\\" in clean or ".." in clean:
        raise ValueError(f"{field_name} must be a single path segment")
    return clean


def _parse_display_num(display: str) -> str | None:
    clean = display.strip()
    if not clean.startswith(":"):
        return None
    num = clean[1:].split(".", 1)[0]
    return num if num.isdigit() else None


def _safe_labels(raw: object) -> dict[str, str]:
    if raw is None:
        return {}
    if isinstance(raw, Mapping):
        return {str(k): redact_sensitive_text(str(v)) for k, v in raw.items()}
    raise TypeError(f"Expected labels mapping, got {type(raw).__name__}")


def _copy_layer_tree(src: Path, dst: Path) -> int:
    """Copy an upper overlay directory into an immutable snapshot layer directory."""
    if dst.exists():
        shutil.rmtree(dst)
    dst.mkdir(parents=True, exist_ok=True)
    if not src.exists():
        return 0
    count = 0
    for root, dirs, files in os.walk(src):
        rel = Path(root).relative_to(src)
        target_dir = dst / rel
        target_dir.mkdir(parents=True, exist_ok=True)
        for d in dirs:
            (target_dir / d).mkdir(parents=True, exist_ok=True)
        for f in files:
            src_file = Path(root) / f
            if src_file.is_symlink():
                os.symlink(os.readlink(src_file), target_dir / f)
            elif src_file.is_file():
                shutil.copy2(src_file, target_dir / f)
            count += 1
    return count


def _canonical_layer_digest(payload: Mapping[str, object]) -> str:
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return sha256_hex(raw)


def build_bwrap_cmd(
    seat_id: str,
    argv: Sequence[str],
    *,
    lower_dirs: Sequence[Path | str],
    upper_dir: Path | str,
    work_dir: Path | str,
    mount_target: str = "/seat",
    binary: str = "bwrap",
    display: str | None = None,
    isolate_net: bool = False,
    egress_proxy_url: str | None = None,
    extra_ro_binds: Sequence[tuple[str, str]] = (),
    include_lib64: bool | None = None,
) -> list[str]:
    """Construct a deterministic rootless ``bwrap`` argv with stacked OverlayFS layers."""
    clean_id = _validate_id(seat_id, "seat_id")
    if not argv:
        raise ValueError("argv must contain at least one command token")
    if not lower_dirs:
        raise ValueError("lower_dirs must contain at least one read-only base layer")
    cmd: list[str] = [
        binary,
        "--unshare-user",
        "--unshare-pid",
        "--unshare-ipc",
        "--unshare-uts",
        "--hostname",
        f"seat-{clean_id}"[:63],
        "--die-with-parent",
        "--unshare-net" if isolate_net else "--share-net",
        "--ro-bind",
        "/usr",
        "/usr",
        "--ro-bind",
        "/lib",
        "/lib",
        "--ro-bind",
        "/bin",
        "/bin",
    ]
    use_lib64 = os.path.exists("/lib64") if include_lib64 is None else include_lib64
    if use_lib64:
        cmd.extend(["--ro-bind", "/lib64", "/lib64"])
    cmd.extend(["--proc", "/proc", "--dev", "/dev", "--tmpfs", "/tmp"])
    for host_src, guest_dst in extra_ro_binds:
        cmd.extend(["--ro-bind", str(host_src), str(guest_dst)])
    if display:
        num = _parse_display_num(display)
        if num is not None:
            sock_path = f"/tmp/.X11-unix/X{num}"
            cmd.extend(["--ro-bind-try", sock_path, sock_path])
        cmd.extend(["--setenv", "DISPLAY", display])
    if egress_proxy_url:
        cmd.extend(
            [
                "--setenv",
                "HTTP_PROXY",
                egress_proxy_url,
                "--setenv",
                "HTTPS_PROXY",
                egress_proxy_url,
            ]
        )
    for layer in lower_dirs:
        cmd.extend(["--overlay-src", str(layer)])
    cmd.extend(["--overlay", str(upper_dir), str(work_dir), mount_target])
    cmd.append("--")
    cmd.extend(str(part) for part in argv)
    return cmd


def probe_zero_docker_host(
    *,
    which_fn: Callable[[str], str | None] | None = None,
    path_exists: Callable[[str], bool] | None = None,
    runner: BwrapRunner | None = None,
) -> dict[str, object]:
    """Report honest host availability of zero-Docker Seat and userspace A/V primitives."""
    which = which_fn if which_fn is not None else shutil.which
    exists = path_exists if path_exists is not None else os.path.exists
    run = runner if runner is not None else _default_bwrap_runner

    bwrap_path = which("bwrap")
    bwrap_overlay = False
    if bwrap_path:
        help_res = run([bwrap_path, "--help"])
        bwrap_overlay = "--overlay-src" in (help_res.stdout + "\n" + help_res.stderr)

    xvfb_path = which("Xvfb")
    kvm_ok = exists("/dev/kvm")
    fuse_ok = exists("/dev/fuse")
    firecracker_path = which("firecracker")
    ch_path = which("cloud-hypervisor")
    qemu_path = which("qemu-system-x86_64")
    lume_path = which("lume")
    noca_path = which("noca")
    slirp_path = which("slirp4netns")
    pasta_path = which("pasta")
    pw_path = which("pw-cli")
    v4l2_ok = exists("/sys/devices/virtual/video4linux") or exists("/dev/video10")

    tiers_ready: list[str] = []
    if bwrap_path and bwrap_overlay:
        tiers_ready.append("bwrap-overlay")
    if kvm_ok and firecracker_path:
        tiers_ready.append("microvm:firecracker")
    if kvm_ok and ch_path:
        tiers_ready.append("microvm:cloud-hypervisor")
    if kvm_ok and qemu_path:
        tiers_ready.append("microvm:qemu-kvm")
    if lume_path:
        tiers_ready.append("microvm:lume")
    if noca_path:
        tiers_ready.append("noca")

    return {
        "docker_required": False,
        "tiers_ready": tiers_ready,
        "bwrap": {"available": bool(bwrap_path), "path": bwrap_path, "overlay_src": bwrap_overlay},
        "xvfb": {"available": bool(xvfb_path), "path": xvfb_path},
        "kvm": {"available": kvm_ok, "path": "/dev/kvm" if kvm_ok else None},
        "fuse": {"available": fuse_ok, "path": "/dev/fuse" if fuse_ok else None},
        "firecracker": {"available": bool(firecracker_path), "path": firecracker_path},
        "cloud_hypervisor": {"available": bool(ch_path), "path": ch_path},
        "qemu_kvm": {"available": bool(qemu_path), "path": qemu_path},
        "lume": {"available": bool(lume_path), "path": lume_path},
        "noca": {"available": bool(noca_path), "path": noca_path},
        "user_net": {
            "slirp4netns": bool(slirp_path),
            "pasta": bool(pasta_path),
        },
        "av": {
            "webrtc_browser": True,
            "pipewire_userspace": bool(pw_path),
            "v4l2loopback": v4l2_ok,
        },
    }


@dataclass
class _BwrapSeatRecord:
    lower_dirs: list[Path]
    upper_dir: Path
    work_dir: Path
    display: str
    state: str
    xvfb_proc: object | None = None


class BwrapOverlaySeatProvider:
    """Rootless Bubblewrap + OverlayFS + Xvfb SeatProvider requiring zero Docker daemon."""

    def __init__(
        self,
        state_dir: Path | str,
        *,
        base_dir: Path | str | None = None,
        binary: str = "bwrap",
        xvfb_binary: str = "Xvfb",
        mount_target: str = "/seat",
        isolate_net: bool = False,
        egress_proxy_url: str | None = None,
        runner: BwrapRunner | None = None,
        process_launcher: ProcessLauncher | None = None,
    ) -> None:
        self.name = "bwrap-overlay"
        self._state_dir = Path(state_dir)
        self._seats_root = self._state_dir / "seats"
        self._snaps_root = self._state_dir / "snapshots"
        self._base_dir = Path(base_dir) if base_dir is not None else self._state_dir / "base"
        self._binary = binary
        self._xvfb_binary = xvfb_binary
        self._mount_target = mount_target
        self._isolate_net = isolate_net
        self._egress_proxy_url = egress_proxy_url
        self._runner: BwrapRunner = runner if runner is not None else _default_bwrap_runner
        self._launcher: ProcessLauncher = (
            process_launcher if process_launcher is not None else _default_process_launcher
        )
        self._records: dict[str, _BwrapSeatRecord] = {}
        self._display_seq = 50
        self._state_dir.mkdir(parents=True, exist_ok=True)
        self._base_dir.mkdir(parents=True, exist_ok=True)
        self._seats_root.mkdir(parents=True, exist_ok=True)
        self._snaps_root.mkdir(parents=True, exist_ok=True)

    @property
    def base_dir(self) -> Path:
        return self._base_dir

    def _next_display(self) -> str:
        num = self._display_seq
        self._display_seq += 1
        return f":{num}"

    def _start_xvfb(self, display: str, screen: str = "1280x720x24") -> object:
        return self._launcher([self._xvfb_binary, display, "-screen", "0", screen, "-nolisten", "tcp"])

    def _stop_proc(self, proc: object | None) -> None:
        if proc is None:
            return
        terminate = getattr(proc, "terminate", None)
        wait = getattr(proc, "wait", None)
        kill = getattr(proc, "kill", None)
        if callable(terminate):
            try:
                terminate()
            except OSError:
                return
        if callable(wait):
            try:
                wait(timeout=3.0)
                return
            except Exception:
                pass
        if callable(kill):
            try:
                kill()
            except OSError:
                pass

    def provision(self, spec: Mapping[str, object]) -> object:
        sf = importlib.import_module("psycursis.seat_fabric")
        virtual_seat_cls = sf.VirtualSeat

        raw_id = opt_str(spec.get("seat_id")) or f"bwrap-{uuid.uuid4().hex[:8]}"
        seat_id = _validate_id(raw_id, "seat_id")
        if seat_id in self._records and self._records[seat_id].state != "retired":
            raise ValueError(f"Seat {seat_id!r} already exists")
        seat_dir = self._seats_root / seat_id
        upper_dir = seat_dir / "upper"
        work_dir = seat_dir / "work"
        upper_dir.mkdir(parents=True, exist_ok=True)
        work_dir.mkdir(parents=True, exist_ok=True)

        raw_lowers = spec.get("lower_dirs")
        if isinstance(raw_lowers, Sequence) and not isinstance(raw_lowers, (str, bytes)):
            lower_dirs = [Path(str(p)) for p in raw_lowers]
        else:
            lower_dirs = [self._base_dir]

        display = opt_str(spec.get("display")) or self._next_display()
        xvfb_proc: object | None = None
        if bool(spec.get("start_xvfb", False)):
            xvfb_proc = self._start_xvfb(display, opt_str(spec.get("screen")) or "1280x720x24")

        self._records[seat_id] = _BwrapSeatRecord(
            lower_dirs=lower_dirs,
            upper_dir=upper_dir,
            work_dir=work_dir,
            display=display,
            state="running",
            xvfb_proc=xvfb_proc,
        )
        raw_created = spec.get("created_at", 0.0)
        created_at = float(raw_created) if isinstance(raw_created, (int, float)) else time.time()
        return virtual_seat_cls(
            seat_id=seat_id,
            provider=self.name,
            state="running",
            display=display,
            cdp_url=opt_str(spec.get("cdp_url")) or f"http://127.0.0.1:0/seat/{seat_id}/cdp",
            guest_agent_url=opt_str(spec.get("guest_agent_url"))
            or f"http://127.0.0.1:0/seat/{seat_id}/guest",
            snapshot_id=opt_str(spec.get("snapshot_id")),
            parent_seat_id=opt_str(spec.get("parent_seat_id")),
            labels=_safe_labels(spec.get("labels")),
            created_at=created_at,
        )

    def seat_command(self, seat_id: str, argv: Sequence[str], *, isolate_net: bool | None = None) -> list[str]:
        rec = self._records.get(seat_id)
        if rec is None:
            raise KeyError(f"Unknown bwrap seat: {seat_id!r}")
        return build_bwrap_cmd(
            seat_id,
            argv,
            lower_dirs=rec.lower_dirs,
            upper_dir=rec.upper_dir,
            work_dir=rec.work_dir,
            mount_target=self._mount_target,
            binary=self._binary,
            display=rec.display,
            isolate_net=self._isolate_net if isolate_net is None else isolate_net,
            egress_proxy_url=self._egress_proxy_url,
        )

    def exec_in_seat(
        self,
        seat_id: str,
        argv: Sequence[str],
        *,
        isolate_net: bool | None = None,
    ) -> _CommandResultLike:
        rec = self._records.get(seat_id)
        if rec is None:
            raise KeyError(f"Unknown bwrap seat: {seat_id!r}")
        if rec.state != "running":
            raise ValueError(f"Seat {seat_id!r} is not running (state={rec.state})")
        return self._runner(self.seat_command(seat_id, argv, isolate_net=isolate_net))

    def snapshot(self, seat: object, snapshot_id: str) -> object:
        sf = importlib.import_module("psycursis.seat_fabric")
        seat_snapshot_cls = sf.SeatSnapshot
        virtual_seat_cls = sf.VirtualSeat

        if not isinstance(seat, virtual_seat_cls):
            raise TypeError("Expected VirtualSeat")
        sid = _validate_id(snapshot_id, "snapshot_id")
        rec = self._records.get(seat.seat_id)
        if rec is None:
            raise KeyError(f"Unknown bwrap seat: {seat.seat_id!r}")
        layer_dir = self._snaps_root / sid / "layer"
        copied = _copy_layer_tree(rec.upper_dir, layer_dir)
        # Stack snapshot layer on top of parent lower_dirs (first --overlay-src is highest priority in bwrap).
        stacked_lowers = [str(layer_dir), *[str(p) for p in rec.lower_dirs]]
        digest = _canonical_layer_digest(
            {
                "provider": self.name,
                "seat_id": seat.seat_id,
                "snapshot_id": sid,
                "lower_dirs": stacked_lowers,
                "copied_files": copied,
            }
        )
        return seat_snapshot_cls(
            snapshot_id=sid,
            seat_id=seat.seat_id,
            provider=self.name,
            parent_snapshot_id=seat.snapshot_id,
            created_at=seat.created_at,
            metadata={
                "cow": True,
                "layer_dir": str(layer_dir),
                "lower_dirs": stacked_lowers,
                "copied_files": copied,
                "digest": digest,
            },
        )

    def fork(self, snap: object, new_seat_id: str) -> object:
        sf = importlib.import_module("psycursis.seat_fabric")
        seat_snapshot_cls = sf.SeatSnapshot

        if not isinstance(snap, seat_snapshot_cls):
            raise TypeError("Expected SeatSnapshot")
        nid = _validate_id(new_seat_id, "new_seat_id")
        raw_lowers = snap.metadata.get("lower_dirs")
        lowers = (
            [str(p) for p in raw_lowers]
            if isinstance(raw_lowers, Sequence) and not isinstance(raw_lowers, (str, bytes))
            else [str(self._base_dir)]
        )
        return self.provision(
            {
                "seat_id": nid,
                "lower_dirs": lowers,
                "snapshot_id": snap.snapshot_id,
                "parent_seat_id": snap.seat_id,
                "created_at": snap.created_at,
            }
        )

    def retire(self, seat: object) -> None:
        sf = importlib.import_module("psycursis.seat_fabric")
        virtual_seat_cls = sf.VirtualSeat

        if not isinstance(seat, virtual_seat_cls):
            raise TypeError("Expected VirtualSeat")
        rec = self._records.get(seat.seat_id)
        if rec is None:
            return
        self._stop_proc(rec.xvfb_proc)
        rec.xvfb_proc = None
        rec.state = "retired"

    def status(self, seat: object) -> str:
        sf = importlib.import_module("psycursis.seat_fabric")
        virtual_seat_cls = sf.VirtualSeat

        if not isinstance(seat, virtual_seat_cls):
            return "unknown"
        rec = self._records.get(seat.seat_id)
        return rec.state if rec is not None else "unknown"


__all__ = [
    "BwrapCommandResult",
    "BwrapOverlaySeatProvider",
    "BwrapRunner",
    "ProcessLauncher",
    "build_bwrap_cmd",
    "probe_zero_docker_host",
]
