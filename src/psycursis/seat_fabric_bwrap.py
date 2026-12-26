"""Rootless Bubblewrap + OverlayFS + Xvfb SeatProvider (zero Docker, zero deps, zero Any)."""

from __future__ import annotations

import importlib
import json
import os
import re
import shutil
import stat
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

_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,62}$")
_DISPLAY_RE = re.compile(r"^:\d+(\.\d+)?$")
_SCREEN_RE = re.compile(r"^\d{2,5}x\d{2,5}x(8|15|16|24|32)$")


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
    if not clean or clean in {".", ".."} or ".." in clean or not _ID_RE.match(clean):
        raise ValueError(f"{field_name} must match ^[A-Za-z0-9][A-Za-z0-9._-]{{0,62}}$ without '..'")
    return clean


def _validate_arg_token(value: str, field_name: str, *, forbid_leading_dash: bool = True) -> str:
    if not value:
        raise ValueError(f"{field_name} must be non-empty")
    if "\x00" in value or "\r" in value or "\n" in value:
        raise ValueError(f"{field_name} must not contain NUL or newline characters")
    if forbid_leading_dash and value.startswith("-"):
        raise ValueError(f"{field_name} must not start with '-'")
    return value


def _validate_display(display: str) -> str:
    clean = display.strip()
    if "\x00" in display or "\r" in display or "\n" in display or not _DISPLAY_RE.match(clean):
        raise ValueError(f"Invalid X11 display: {display!r}")
    return clean


def _validate_screen(screen: str) -> str:
    clean = screen.strip()
    if "\x00" in screen or "\r" in screen or "\n" in screen or not _SCREEN_RE.match(clean):
        raise ValueError(f"Invalid Xvfb screen spec: {screen!r}")
    return clean


def _parse_display_num(display: str) -> str | None:
    clean = _validate_display(display)
    num = clean[1:].split(".", 1)[0]
    return num if num.isdigit() else None


def _safe_labels(raw: object) -> dict[str, str]:
    if raw is None:
        return {}
    if isinstance(raw, Mapping):
        return {str(k): redact_sensitive_text(str(v)) for k, v in raw.items()}
    raise TypeError(f"Expected labels mapping, got {type(raw).__name__}")


def _copy_regular_file_nofollow(src_file: Path, dst_file: Path, mode: int) -> None:
    rflags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
    wflags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
    src_fd = os.open(src_file, rflags)
    try:
        st_fd = os.fstat(src_fd)
        if not stat.S_ISREG(st_fd.st_mode):
            raise ValueError(f"Refusing to copy non-regular file: {src_file}")
        dst_fd = os.open(dst_file, wflags, mode & 0o777)
        try:
            with os.fdopen(src_fd, "rb", closefd=False) as rf, os.fdopen(dst_fd, "wb", closefd=False) as wf:
                shutil.copyfileobj(rf, wf)
            try:
                os.fchmod(dst_fd, mode & 0o777)
            except (OSError, AttributeError):
                pass
        finally:
            os.close(dst_fd)
    finally:
        os.close(src_fd)


def _copy_layer_tree(src: Path, dst: Path) -> int:
    """Copy an upper overlay directory into an immutable snapshot layer directory."""
    if dst.exists():
        raise ValueError(f"Snapshot layer directory already exists: {dst}")
    dst.mkdir(parents=True, exist_ok=False)
    if not src.exists():
        return 0
    src_resolved = src.resolve()
    count = 0
    for root, dirs, files in os.walk(src, followlinks=False):
        root_path = Path(root)
        rel = root_path.relative_to(src)
        target_dir = dst / rel
        target_dir.mkdir(parents=True, exist_ok=True)
        for d in list(dirs):
            src_dir = root_path / d
            st = os.lstat(src_dir)
            if stat.S_ISLNK(st.st_mode):
                dirs.remove(d)
                link_target = os.readlink(src_dir)
                resolved_target = (src_dir.parent / link_target).resolve()
                if not resolved_target.is_relative_to(src_resolved):
                    raise ValueError(f"Symlink directory {src_dir} escapes snapshot source {src}")
                os.symlink(link_target, target_dir / d)
            elif stat.S_ISDIR(st.st_mode):
                (target_dir / d).mkdir(parents=True, exist_ok=True)
            else:
                dirs.remove(d)
        for f in files:
            src_file = root_path / f
            st = os.lstat(src_file)
            if stat.S_ISLNK(st.st_mode):
                link_target = os.readlink(src_file)
                resolved_target = (src_file.parent / link_target).resolve()
                if not resolved_target.is_relative_to(src_resolved):
                    raise ValueError(f"Symlink {src_file} escapes snapshot source {src}")
                os.symlink(link_target, target_dir / f)
                count += 1
            elif stat.S_ISREG(st.st_mode):
                _copy_regular_file_nofollow(src_file, target_dir / f, st.st_mode)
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
    clean_binary = _validate_arg_token(binary, "binary", forbid_leading_dash=True)
    clean_target = _validate_arg_token(mount_target, "mount_target", forbid_leading_dash=True)
    if not clean_target.startswith("/"):
        raise ValueError("mount_target must be an absolute path starting with '/'")
    clean_upper = _validate_arg_token(str(upper_dir), "upper_dir", forbid_leading_dash=True)
    clean_work = _validate_arg_token(str(work_dir), "work_dir", forbid_leading_dash=True)
    clean_lowers = [
        _validate_arg_token(str(layer), "lower_dir", forbid_leading_dash=True)
        for layer in lower_dirs
    ]
    clean_binds: list[tuple[str, str]] = []
    for host_src, guest_dst in extra_ro_binds:
        hs = _validate_arg_token(str(host_src), "extra_ro_binds.host_src", forbid_leading_dash=True)
        gd = _validate_arg_token(str(guest_dst), "extra_ro_binds.guest_dst", forbid_leading_dash=True)
        if not gd.startswith("/"):
            raise ValueError("extra_ro_binds guest destination must start with '/'")
        clean_binds.append((hs, gd))
    clean_display: str | None = None
    if display is not None:
        clean_display = _validate_display(display)
    clean_proxy: str | None = None
    if egress_proxy_url is not None:
        clean_proxy = _validate_arg_token(
            egress_proxy_url, "egress_proxy_url", forbid_leading_dash=True
        )
    cmd: list[str] = [
        clean_binary,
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
    for host_src, guest_dst in clean_binds:
        cmd.extend(["--ro-bind", host_src, guest_dst])
    if clean_display is not None:
        num = _parse_display_num(clean_display)
        if num is not None:
            sock_path = f"/tmp/.X11-unix/X{num}"
            cmd.extend(["--ro-bind-try", sock_path, sock_path])
        cmd.extend(["--setenv", "DISPLAY", clean_display])
    if clean_proxy is not None:
        cmd.extend(
            [
                "--setenv",
                "HTTP_PROXY",
                clean_proxy,
                "--setenv",
                "HTTPS_PROXY",
                clean_proxy,
            ]
        )
    for layer in clean_lowers:
        cmd.extend(["--overlay-src", layer])
    cmd.extend(["--overlay", clean_upper, clean_work, clean_target])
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

    def _confine_lower_dir(self, candidate: Path) -> Path:
        root_resolved = self._state_dir.resolve()
        resolved = candidate.resolve()
        if not resolved.is_relative_to(root_resolved):
            raise ValueError(f"lower_dir {candidate} escapes state_dir {self._state_dir}")
        return resolved

    def _next_display(self) -> str:
        for _ in range(1024):
            num = self._display_seq
            self._display_seq += 1
            if not os.path.exists(f"/tmp/.X11-unix/X{num}"):
                return f":{num}"
        raise RuntimeError("No free X11 display slot found")

    def _start_xvfb(self, display: str, screen: str = "1280x720x24") -> object:
        clean_display = _validate_display(display)
        clean_screen = _validate_screen(screen)
        return self._launcher(
            [self._xvfb_binary, clean_display, "-screen", "0", clean_screen, "-nolisten", "tcp"]
        )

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
            except (subprocess.TimeoutExpired, OSError):
                pass
        if callable(kill):
            try:
                kill()
            except OSError:
                return
            if callable(wait):
                try:
                    wait(timeout=3.0)
                except (subprocess.TimeoutExpired, OSError):
                    pass

    def provision(self, spec: Mapping[str, object]) -> object:
        sf = importlib.import_module("psycursis.seat_fabric")
        virtual_seat_cls = sf.VirtualSeat

        raw_id = opt_str(spec.get("seat_id")) or f"bwrap-{uuid.uuid4().hex[:8]}"
        seat_id = _validate_id(raw_id, "seat_id")
        if seat_id in self._records and self._records[seat_id].state != "retired":
            raise ValueError(f"Seat {seat_id!r} already exists")

        raw_lowers = spec.get("lower_dirs")
        if isinstance(raw_lowers, Sequence) and not isinstance(raw_lowers, (str, bytes)):
            lower_dirs = [self._confine_lower_dir(Path(str(p))) for p in raw_lowers]
            if not lower_dirs:
                raise ValueError("lower_dirs must not be empty")
        else:
            lower_dirs = [self._base_dir.resolve()]

        raw_display = opt_str(spec.get("display"))
        display = _validate_display(raw_display) if raw_display is not None else self._next_display()
        raw_screen = opt_str(spec.get("screen")) or "1280x720x24"
        screen = _validate_screen(raw_screen)
        labels = _safe_labels(spec.get("labels"))
        raw_created = spec.get("created_at", 0.0)
        created_at = float(raw_created) if isinstance(raw_created, (int, float)) else time.time()
        cdp_url = opt_str(spec.get("cdp_url")) or f"http://127.0.0.1:0/seat/{seat_id}/cdp"
        guest_agent_url = (
            opt_str(spec.get("guest_agent_url")) or f"http://127.0.0.1:0/seat/{seat_id}/guest"
        )
        snapshot_id = opt_str(spec.get("snapshot_id"))
        parent_seat_id = opt_str(spec.get("parent_seat_id"))
        start_xvfb = bool(spec.get("start_xvfb", False))

        seat_dir = self._seats_root / seat_id
        upper_dir = seat_dir / "upper"
        work_dir = seat_dir / "work"
        upper_dir.mkdir(parents=True, exist_ok=True)
        work_dir.mkdir(parents=True, exist_ok=True)

        xvfb_proc: object | None = None
        try:
            if start_xvfb:
                xvfb_proc = self._start_xvfb(display, screen)
            seat = virtual_seat_cls(
                seat_id=seat_id,
                provider=self.name,
                state="running",
                display=display,
                cdp_url=cdp_url,
                guest_agent_url=guest_agent_url,
                snapshot_id=snapshot_id,
                parent_seat_id=parent_seat_id,
                labels=labels,
                created_at=created_at,
            )
            self._records[seat_id] = _BwrapSeatRecord(
                lower_dirs=lower_dirs,
                upper_dir=upper_dir,
                work_dir=work_dir,
                display=display,
                state="running",
                xvfb_proc=xvfb_proc,
            )
            return seat
        except Exception:
            self._stop_proc(xvfb_proc)
            raise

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
        if not layer_dir.resolve().is_relative_to(self._snaps_root.resolve()):
            raise ValueError(f"Snapshot layer path escapes snapshots root: {sid!r}")
        if layer_dir.exists():
            raise ValueError(f"Snapshot {sid!r} already exists on disk")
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
