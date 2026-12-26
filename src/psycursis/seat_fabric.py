"""Hypervisor-agnostic Seat Fabric with copy-on-write snapshot/fork/collapse semantics.

Zero external runtime dependencies and strictly typed without untyped escape hatches.
"""

from __future__ import annotations

import json
import math
import re
import subprocess
import time
import uuid
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol, cast

from ._types import as_str_dict, opt_dict, opt_str
from .native_platform_ext import sha256_hex
from .policy import redact_sensitive_data, redact_sensitive_text
from .seat_fabric_bwrap import BwrapOverlaySeatProvider, probe_zero_docker_host
from .seat_fabric_microvm import (
    ApiRequestFn,
    CloudHypervisorApiClient,
    FirecrackerApiClient,
    UnixSocketHttpClient,
)

_MICROVM_BACKENDS: frozenset[str] = frozenset(
    {"firecracker", "cloud-hypervisor", "qemu-kvm", "lume", "windows-sandbox"}
)
_DEFAULT_MICROVM_BINARIES: dict[str, str] = {
    "firecracker": "firecracker",
    "cloud-hypervisor": "cloud-hypervisor",
    "qemu-kvm": "qemu-system-x86_64",
    "lume": "lume",
    "windows-sandbox": "WindowsSandbox",
}
_DISPLAY_MODES: frozenset[str] = frozenset({"xvfb", "wayland"})


@dataclass(frozen=True)
class CommandResult:
    """Result returned by an injected or default subprocess command runner."""

    returncode: int
    stdout: str = ""
    stderr: str = ""


CommandRunner = Callable[[Sequence[str]], CommandResult]
MeshRpcFn = Callable[[str, str, dict[str, object]], Mapping[str, object]]


def _default_command_runner(cmd: Sequence[str]) -> CommandResult:
    """Execute a command via subprocess without shell interpolation."""
    argv = [str(part) for part in cmd]
    if not argv:
        return CommandResult(returncode=127, stdout="", stderr="empty command")
    try:
        proc = subprocess.run(
            argv,
            capture_output=True,
            text=True,
            check=False,
        )
        return CommandResult(
            returncode=int(proc.returncode),
            stdout=proc.stdout or "",
            stderr=proc.stderr or "",
        )
    except FileNotFoundError:
        return CommandResult(returncode=127, stdout="", stderr=f"{argv[0]}: not found")
    except OSError as exc:
        return CommandResult(returncode=126, stdout="", stderr=str(exc))


_PATH_SEGMENT_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,62}$")


def _validate_identifier(value: str, field_name: str) -> str:
    clean = value.strip()
    if not clean:
        raise ValueError(f"{field_name} must be a non-empty string")
    if clean.startswith("-"):
        raise ValueError(f"{field_name} must not start with '-'")
    if any(ch.isspace() or ord(ch) < 32 for ch in clean):
        raise ValueError(f"{field_name} must not contain whitespace or control characters")
    return clean


def _validate_path_segment(value: str, field_name: str) -> str:
    clean = value.strip()
    if (
        not clean
        or clean in {".", ".."}
        or ".." in clean
        or "/" in clean
        or "\\" in clean
        or "," in clean
        or not _PATH_SEGMENT_RE.match(clean)
    ):
        raise ValueError(
            f"{field_name} must match ^[A-Za-z0-9][A-Za-z0-9._-]{{0,62}}$ without '.', '..', '/', '\\', or ','"
        )
    return clean


def _validate_microvm_path(
    value: str,
    field_name: str,
    overlay_dir: Path,
    *,
    confine: bool = True,
    allow_file_url: bool = False,
) -> str:
    if not value:
        raise ValueError(f"{field_name} must be non-empty")
    if "," in value or any(ord(ch) < 32 or ord(ch) == 127 for ch in value):
        raise ValueError(f"{field_name} must not contain ',' or control characters")
    path_str = value
    if allow_file_url and path_str.startswith("file://"):
        path_str = path_str[len("file://") :]
        if not path_str:
            raise ValueError(f"{field_name} file:// URL must include a path")
    if confine:
        overlay_root = overlay_dir.resolve()
        resolved = Path(path_str).resolve()
        if not resolved.is_relative_to(overlay_root):
            raise ValueError(f"{field_name} {value!r} escapes overlay_dir {overlay_dir}")
    return value


def _safe_labels(raw: object) -> dict[str, str]:
    if raw is None:
        return {}
    if isinstance(raw, Mapping):
        return {str(k): redact_sensitive_text(str(v)) for k, v in raw.items()}
    raise TypeError(f"Expected labels mapping, got {type(raw).__name__}")


def _canonical_digest(payload: Mapping[str, object]) -> str:
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return sha256_hex(encoded)


def _run_checked(runner: CommandRunner, cmd: Sequence[str], action: str) -> CommandResult:
    result = runner(list(cmd))
    if result.returncode != 0:
        detail = redact_sensitive_text((result.stderr or result.stdout or "").strip())
        binary = cmd[0] if cmd else "command"
        raise RuntimeError(
            f"{binary} {action} failed (exit {result.returncode}): {detail or 'no output'}"
        )
    return result


@dataclass
class VirtualSeat:
    """An isolated, headed virtual computer or desktop session."""

    seat_id: str
    provider: str
    state: str
    display: str = ""
    cdp_url: str = ""
    guest_agent_url: str = ""
    snapshot_id: str | None = None
    parent_seat_id: str | None = None
    labels: dict[str, str] = field(default_factory=dict)
    created_at: float = 0.0

    def to_dict(self) -> dict[str, object]:
        return {
            "seat_id": self.seat_id,
            "provider": self.provider,
            "state": self.state,
            "display": self.display,
            "cdp_url": self.cdp_url,
            "guest_agent_url": self.guest_agent_url,
            "snapshot_id": self.snapshot_id,
            "parent_seat_id": self.parent_seat_id,
            "labels": dict(self.labels),
            "created_at": self.created_at,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, object], *, default_provider: str = "in_memory") -> VirtualSeat:
        raw_labels = data.get("labels")
        labels = as_str_dict(raw_labels) if isinstance(raw_labels, dict) else _safe_labels(raw_labels)
        raw_created = data.get("created_at", 0.0)
        created_at = float(raw_created) if isinstance(raw_created, (int, float)) else 0.0
        return cls(
            seat_id=str(data["seat_id"]),
            provider=str(data.get("provider") or default_provider),
            state=str(data.get("state") or "running"),
            display=str(data.get("display") or ""),
            cdp_url=str(data.get("cdp_url") or ""),
            guest_agent_url=str(data.get("guest_agent_url") or ""),
            snapshot_id=opt_str(data.get("snapshot_id")),
            parent_seat_id=opt_str(data.get("parent_seat_id")),
            labels=labels,
            created_at=created_at,
        )


@dataclass
class SeatSnapshot:
    """Copy-on-write snapshot record capturing Seat lineage and digest metadata."""

    snapshot_id: str
    seat_id: str
    provider: str
    parent_snapshot_id: str | None = None
    created_at: float = 0.0
    metadata: dict[str, object] = field(default_factory=dict)

    def to_dict(self) -> dict[str, object]:
        return {
            "snapshot_id": self.snapshot_id,
            "seat_id": self.seat_id,
            "provider": self.provider,
            "parent_snapshot_id": self.parent_snapshot_id,
            "created_at": self.created_at,
            "metadata": dict(self.metadata),
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, object], *, default_provider: str = "in_memory") -> SeatSnapshot:
        raw_meta = opt_dict(data.get("metadata"))
        raw_created = data.get("created_at", 0.0)
        created_at = float(raw_created) if isinstance(raw_created, (int, float)) else 0.0
        return cls(
            snapshot_id=str(data["snapshot_id"]),
            seat_id=str(data["seat_id"]),
            provider=str(data.get("provider") or default_provider),
            parent_snapshot_id=opt_str(data.get("parent_snapshot_id")),
            created_at=created_at,
            metadata=dict(raw_meta) if raw_meta is not None else {},
        )


class SeatProvider(Protocol):
    """Port implemented by each Seat execution backend."""

    name: str

    def provision(self, spec: Mapping[str, object]) -> VirtualSeat: ...

    def snapshot(self, seat: VirtualSeat, snapshot_id: str) -> SeatSnapshot: ...

    def fork(self, snap: SeatSnapshot, new_seat_id: str) -> VirtualSeat: ...

    def retire(self, seat: VirtualSeat) -> None: ...

    def status(self, seat: VirtualSeat) -> str: ...


class InMemorySeatProvider:
    """Deterministic in-memory SeatProvider for tests and dry runs."""

    def __init__(self, name: str = "in_memory") -> None:
        self.name = name
        self._seats: dict[str, VirtualSeat] = {}
        self._snapshots: dict[str, SeatSnapshot] = {}
        self._display_seq = 10

    def _next_display(self) -> str:
        idx = self._display_seq
        self._display_seq += 1
        return f":{idx}"

    def provision(self, spec: Mapping[str, object]) -> VirtualSeat:
        raw_id = opt_str(spec.get("seat_id")) or f"seat-{uuid.uuid4().hex[:8]}"
        seat_id = _validate_identifier(raw_id, "seat_id")
        if seat_id in self._seats:
            raise ValueError(f"Seat {seat_id!r} already exists")
        display = opt_str(spec.get("display")) or self._next_display()
        raw_created = spec.get("created_at", 0.0)
        created_at = float(raw_created) if isinstance(raw_created, (int, float)) else 0.0
        seat = VirtualSeat(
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
        self._seats[seat_id] = seat
        return seat

    def snapshot(self, seat: VirtualSeat, snapshot_id: str) -> SeatSnapshot:
        sid = _validate_identifier(snapshot_id, "snapshot_id")
        digest = _canonical_digest(
            {
                "provider": self.name,
                "seat_id": seat.seat_id,
                "snapshot_id": sid,
                "parent_snapshot_id": seat.snapshot_id,
            }
        )
        snap = SeatSnapshot(
            snapshot_id=sid,
            seat_id=seat.seat_id,
            provider=self.name,
            parent_snapshot_id=seat.snapshot_id,
            created_at=seat.created_at,
            metadata={"digest": digest, "cow": True},
        )
        self._snapshots[sid] = snap
        return snap

    def fork(self, snap: SeatSnapshot, new_seat_id: str) -> VirtualSeat:
        nid = _validate_path_segment(new_seat_id, "new_seat_id")
        parent = self._seats.get(snap.seat_id)
        base_labels = dict(parent.labels) if parent is not None else {}
        return self.provision(
            {
                "seat_id": nid,
                "labels": base_labels,
                "snapshot_id": snap.snapshot_id,
                "parent_seat_id": snap.seat_id,
                "created_at": snap.created_at,
            }
        )

    def retire(self, seat: VirtualSeat) -> None:
        existing = self._seats.get(seat.seat_id)
        if existing is not None:
            existing.state = "retired"

    def status(self, seat: VirtualSeat) -> str:
        existing = self._seats.get(seat.seat_id)
        if existing is None:
            return "unknown"
        return existing.state


class DockerHeadedSeatProvider:
    """Rootless Xvfb/Wayland headed container adapter driven by an injectable runner."""

    def __init__(
        self,
        image: str = "psycursis/seat:latest",
        *,
        binary: str = "docker",
        display_mode: str = "xvfb",
        rootless: bool = True,
        runner: CommandRunner | None = None,
    ) -> None:
        if display_mode not in _DISPLAY_MODES:
            raise ValueError(f"Unsupported display_mode: {display_mode!r}")
        self.name = "docker"
        self._image = _validate_identifier(image, "image")
        self._binary = _validate_identifier(binary, "binary")
        self._display_mode = display_mode
        self._rootless = rootless
        self._runner: CommandRunner = runner if runner is not None else _default_command_runner

    def _build_run_cmd(
        self,
        seat_id: str,
        image: str,
        display: str,
        labels: Mapping[str, str],
    ) -> list[str]:
        cmd = [self._binary, "run", "-d", "--name", seat_id]
        if self._rootless:
            cmd.extend(["--security-opt", "no-new-privileges:true"])
        cmd.extend(["-e", f"DISPLAY={display}", "-e", f"PSY_DISPLAY_MODE={self._display_mode}"])
        for key, value in sorted(labels.items()):
            cmd.extend(["--label", f"{key}={value}"])
        cmd.append(image)
        return cmd

    def provision(self, spec: Mapping[str, object]) -> VirtualSeat:
        raw_id = opt_str(spec.get("seat_id")) or f"seat-{uuid.uuid4().hex[:8]}"
        seat_id = _validate_identifier(raw_id, "seat_id")
        image = _validate_identifier(opt_str(spec.get("image")) or self._image, "image")
        display = opt_str(spec.get("display")) or ":99"
        labels = _safe_labels(spec.get("labels"))
        _run_checked(self._runner, self._build_run_cmd(seat_id, image, display, labels), "run")
        raw_created = spec.get("created_at", 0.0)
        created_at = float(raw_created) if isinstance(raw_created, (int, float)) else 0.0
        return VirtualSeat(
            seat_id=seat_id,
            provider=self.name,
            state="running",
            display=display,
            cdp_url=opt_str(spec.get("cdp_url")) or f"http://127.0.0.1:9222/{seat_id}",
            guest_agent_url=opt_str(spec.get("guest_agent_url"))
            or f"http://127.0.0.1:9333/{seat_id}",
            snapshot_id=opt_str(spec.get("snapshot_id")),
            parent_seat_id=opt_str(spec.get("parent_seat_id")),
            labels=labels,
            created_at=created_at,
        )

    def snapshot(self, seat: VirtualSeat, snapshot_id: str) -> SeatSnapshot:
        sid = _validate_path_segment(snapshot_id, "snapshot_id")
        seat_id = _validate_path_segment(seat.seat_id, "seat_id")
        image_ref = f"psycursis-seat-snap:{sid}"
        _run_checked(self._runner, [self._binary, "commit", seat_id, image_ref], "commit")
        digest = _canonical_digest(
            {"provider": self.name, "seat_id": seat_id, "snapshot_id": sid, "image_ref": image_ref}
        )
        return SeatSnapshot(
            snapshot_id=sid,
            seat_id=seat_id,
            provider=self.name,
            parent_snapshot_id=seat.snapshot_id,
            created_at=seat.created_at,
            metadata={"image_ref": image_ref, "digest": digest, "display_mode": self._display_mode},
        )

    def fork(self, snap: SeatSnapshot, new_seat_id: str) -> VirtualSeat:
        nid = _validate_path_segment(new_seat_id, "new_seat_id")
        image_ref = opt_str(snap.metadata.get("image_ref")) or f"psycursis-seat-snap:{snap.snapshot_id}"
        return self.provision(
            {
                "seat_id": nid,
                "image": image_ref,
                "snapshot_id": snap.snapshot_id,
                "parent_seat_id": snap.seat_id,
                "created_at": snap.created_at,
            }
        )

    def retire(self, seat: VirtualSeat) -> None:
        seat_id = _validate_path_segment(seat.seat_id, "seat_id")
        _run_checked(self._runner, [self._binary, "rm", "-f", seat_id], "rm")

    def status(self, seat: VirtualSeat) -> str:
        seat_id = _validate_identifier(seat.seat_id, "seat_id")
        res = self._runner([self._binary, "inspect", "-f", "{{.State.Status}}", seat_id])
        if res.returncode != 0:
            return "unknown"
        return res.stdout.strip() or "unknown"


class MicroVmSeatProvider:
    """Descriptor, CoW overlay, and Unix-socket API adapter for microVMs."""

    def __init__(
        self,
        backend: str = "firecracker",
        *,
        binary: str | None = None,
        overlay_dir: Path | None = None,
        runner: CommandRunner | None = None,
        use_api_socket: bool = False,
        api_socket_path: str | None = None,
        api_transport: ApiRequestFn | None = None,
    ) -> None:
        if backend not in _MICROVM_BACKENDS:
            raise ValueError(
                f"Unsupported microVM backend {backend!r}; expected one of {sorted(_MICROVM_BACKENDS)}"
            )
        self.backend = backend
        self.name = f"microvm:{backend}"
        self._binary = _validate_identifier(binary or _DEFAULT_MICROVM_BINARIES[backend], "binary")
        self._overlay_dir = overlay_dir or Path("seats/overlays")
        self._runner: CommandRunner = runner if runner is not None else _default_command_runner
        self._use_api_socket = bool(use_api_socket)
        self._api_socket_path = api_socket_path
        self._api_transport = api_transport
        self._states: dict[str, str] = {}
        self._api_meta: dict[str, dict[str, object]] = {}

    def _socket_for(self, seat_id: str) -> str:
        return self._api_socket_path or f"{self._overlay_path(seat_id)}.sock"

    def _overlay_path(self, name: str) -> str:
        clean = _validate_path_segment(name, "overlay_name")
        target = self._overlay_dir / f"{clean}.cow"
        if not target.resolve().is_relative_to(self._overlay_dir.resolve()):
            raise ValueError(f"Overlay path for {name!r} escapes overlay_dir {self._overlay_dir}")
        return str(target)

    def _build_launch_cmd(
        self,
        seat_id: str,
        overlay_path: str,
        parent_overlay: str | None = None,
    ) -> list[str]:
        if self.backend == "firecracker":
            cmd = [self._binary, "--id", seat_id, "--api-sock", f"{overlay_path}.sock"]
            if parent_overlay:
                cmd.extend(["--config-file", f"{parent_overlay}.json"])
            return cmd
        if self.backend == "cloud-hypervisor":
            cmd = [self._binary, "--api-socket", f"{overlay_path}.sock"]
            if parent_overlay:
                cmd.extend(["--restore", f"source_url=file://{parent_overlay}"])
            return cmd
        if self.backend == "qemu-kvm":
            drive = f"file={overlay_path},if=virtio,cache=writeback"
            return [self._binary, "-name", seat_id, "-enable-kvm", "-drive", drive]
        if self.backend == "lume":
            cmd = [self._binary, "run", seat_id]
            if parent_overlay:
                cmd.extend(["--clone", parent_overlay])
            return cmd
        return [self._binary, f"{overlay_path}.wsb"]

    def provision(self, spec: Mapping[str, object]) -> VirtualSeat:
        raw_id_val = spec.get("seat_id")
        if raw_id_val is None:
            raw_id = f"vm-{uuid.uuid4().hex[:8]}"
        elif isinstance(raw_id_val, str):
            raw_id = raw_id_val
        else:
            raise TypeError(f"Expected string for seat_id, got {type(raw_id_val).__name__}")
        seat_id = _validate_path_segment(raw_id, "seat_id")
        raw_parent_overlay = opt_str(spec.get("parent_overlay"))
        parent_overlay = (
            _validate_microvm_path(raw_parent_overlay, "parent_overlay", self._overlay_dir)
            if raw_parent_overlay is not None
            else None
        )
        raw_kernel = opt_str(spec.get("kernel_image_path"))
        kernel_image_path = (
            _validate_microvm_path(
                raw_kernel, "kernel_image_path", self._overlay_dir, confine=False
            )
            if raw_kernel is not None
            else "/opt/psycursis/vmlinux"
        )
        raw_rootfs = opt_str(spec.get("rootfs_path"))
        rootfs_path = (
            _validate_microvm_path(raw_rootfs, "rootfs_path", self._overlay_dir, confine=False)
            if raw_rootfs is not None
            else None
        )
        overlay = self._overlay_path(seat_id)
        if self._use_api_socket and self.backend in {"firecracker", "cloud-hypervisor"}:
            sock = self._socket_for(seat_id)
            if self.backend == "firecracker":
                fc = FirecrackerApiClient(sock, transport=self._api_transport)
                raw_snap = opt_str(spec.get("snapshot_path"))
                raw_mem = opt_str(spec.get("mem_file_path"))
                snap_path = (
                    _validate_microvm_path(raw_snap, "snapshot_path", self._overlay_dir)
                    if raw_snap is not None
                    else None
                )
                mem_path = (
                    _validate_microvm_path(raw_mem, "mem_file_path", self._overlay_dir)
                    if raw_mem is not None
                    else None
                )
                if snap_path and mem_path:
                    fc.load_snapshot(snap_path, mem_path, enable_diff=True, resume=True)
                else:
                    raw_vsock = opt_str(spec.get("vsock_uds_path"))
                    vsock_path = (
                        _validate_microvm_path(raw_vsock, "vsock_uds_path", self._overlay_dir)
                        if raw_vsock is not None
                        else f"{overlay}.vsock"
                    )
                    raw_cid = spec.get("guest_cid", 3)
                    guest_cid = int(raw_cid) if isinstance(raw_cid, int) else 3
                    fc.configure_and_start(
                        kernel_image_path,
                        rootfs_path or f"{overlay}.ext4",
                        vsock_guest_cid=guest_cid,
                        vsock_uds_path=vsock_path,
                    )
                    self._api_meta[seat_id] = {
                        "api_socket_path": sock,
                        "vsock_uds_path": vsock_path,
                        "guest_cid": guest_cid,
                    }
            else:
                ch = CloudHypervisorApiClient(sock, transport=self._api_transport)
                raw_restore = opt_str(spec.get("source_url"))
                restore_url = (
                    _validate_microvm_path(
                        raw_restore,
                        "source_url",
                        self._overlay_dir,
                        allow_file_url=True,
                    )
                    if raw_restore is not None
                    else None
                )
                if restore_url:
                    ch.restore_snapshot(restore_url)
                else:
                    ch.create_and_boot(
                        {
                            "cpus": {"boot_vcpus": 2, "max_vcpus": 2},
                            "memory": {"size": 1024 * 1024 * 1024},
                            "payload": {"kernel": kernel_image_path},
                            "disks": [{"path": rootfs_path or f"{overlay}.raw"}],
                        }
                    )
                    self._api_meta[seat_id] = {"api_socket_path": sock}
        else:
            _run_checked(
                self._runner,
                self._build_launch_cmd(seat_id, overlay, parent_overlay=parent_overlay),
                "provision",
            )
        self._states[seat_id] = "running"
        raw_created = spec.get("created_at", 0.0)
        created_at = float(raw_created) if isinstance(raw_created, (int, float)) else 0.0
        return VirtualSeat(
            seat_id=seat_id,
            provider=self.name,
            state="running",
            display=opt_str(spec.get("display")) or ":0",
            cdp_url=opt_str(spec.get("cdp_url")) or f"http://127.0.0.1:9222/{seat_id}",
            guest_agent_url=opt_str(spec.get("guest_agent_url"))
            or f"http://127.0.0.1:9333/{seat_id}",
            snapshot_id=opt_str(spec.get("snapshot_id")),
            parent_seat_id=opt_str(spec.get("parent_seat_id")),
            labels=_safe_labels(spec.get("labels")),
            created_at=created_at,
        )

    def snapshot(self, seat: VirtualSeat, snapshot_id: str) -> SeatSnapshot:
        sid = _validate_path_segment(snapshot_id, "snapshot_id")
        seat_id = _validate_path_segment(seat.seat_id, "seat_id")
        overlay = self._overlay_path(sid)
        meta: dict[str, object] = {
            "backend": self.backend,
            "cow_overlay": True,
            "overlay_path": overlay,
        }
        if self._use_api_socket and self.backend in {"firecracker", "cloud-hypervisor"}:
            sock = self._socket_for(seat_id)
            if self.backend == "firecracker":
                snap_path = f"{overlay}.vmstate"
                mem_path = f"{overlay}.mem"
                FirecrackerApiClient(sock, transport=self._api_transport).create_snapshot(
                    snap_path, mem_path, diff=False
                )
                meta["snapshot_path"] = snap_path
                meta["mem_file_path"] = mem_path
                meta.update(self._api_meta.get(seat_id, {}))
            else:
                dest_url = f"file://{overlay}"
                CloudHypervisorApiClient(sock, transport=self._api_transport).create_snapshot(
                    dest_url
                )
                meta["source_url"] = dest_url
                meta["api_socket_path"] = sock
        else:
            _run_checked(
                self._runner,
                [self._binary, "snapshot", "--id", seat_id, "--out", overlay],
                "snapshot",
            )
        digest = _canonical_digest(
            {
                "provider": self.name,
                "backend": self.backend,
                "seat_id": seat_id,
                "snapshot_id": sid,
                "overlay_path": overlay,
            }
        )
        meta["digest"] = digest
        return SeatSnapshot(
            snapshot_id=sid,
            seat_id=seat_id,
            provider=self.name,
            parent_snapshot_id=seat.snapshot_id,
            created_at=seat.created_at,
            metadata=meta,
        )

    def fork(self, snap: SeatSnapshot, new_seat_id: str) -> VirtualSeat:
        nid = _validate_path_segment(new_seat_id, "new_seat_id")
        parent_overlay = opt_str(snap.metadata.get("overlay_path"))
        spec: dict[str, object] = {
            "seat_id": nid,
            "parent_overlay": parent_overlay,
            "snapshot_id": snap.snapshot_id,
            "parent_seat_id": snap.seat_id,
            "created_at": snap.created_at,
        }
        if "snapshot_path" in snap.metadata:
            spec["snapshot_path"] = snap.metadata["snapshot_path"]
        if "mem_file_path" in snap.metadata:
            spec["mem_file_path"] = snap.metadata["mem_file_path"]
        if "source_url" in snap.metadata:
            spec["source_url"] = snap.metadata["source_url"]
        return self.provision(spec)

    def retire(self, seat: VirtualSeat) -> None:
        seat_id = _validate_path_segment(seat.seat_id, "seat_id")
        if self._use_api_socket and self.backend in {"firecracker", "cloud-hypervisor"}:
            sock = self._socket_for(seat_id)
            if self.backend == "firecracker":
                FirecrackerApiClient(sock, transport=self._api_transport).shutdown()
            else:
                CloudHypervisorApiClient(sock, transport=self._api_transport).shutdown()
        else:
            _run_checked(self._runner, [self._binary, "stop", seat_id], "stop")
        self._states[seat_id] = "retired"

    def status(self, seat: VirtualSeat) -> str:
        return self._states.get(seat.seat_id, "unknown")


class NocaSeatProvider:
    """Adapter wrapping the `noca` CLI through an injectable command runner."""

    def __init__(
        self,
        *,
        binary: str = "noca",
        runner: CommandRunner | None = None,
    ) -> None:
        self.name = "noca"
        self._binary = _validate_identifier(binary, "binary")
        self._runner: CommandRunner = runner if runner is not None else _default_command_runner

    def provision(self, spec: Mapping[str, object]) -> VirtualSeat:
        raw_id = opt_str(spec.get("seat_id")) or f"noca-{uuid.uuid4().hex[:8]}"
        seat_id = _validate_identifier(raw_id, "seat_id")
        cmd = [self._binary, "seat", "provision", seat_id]
        display = opt_str(spec.get("display"))
        if display:
            cmd.extend(["--display", display])
        _run_checked(self._runner, cmd, "seat provision")
        raw_created = spec.get("created_at", 0.0)
        created_at = float(raw_created) if isinstance(raw_created, (int, float)) else 0.0
        return VirtualSeat(
            seat_id=seat_id,
            provider=self.name,
            state="running",
            display=display or ":0",
            cdp_url=opt_str(spec.get("cdp_url")) or "",
            guest_agent_url=opt_str(spec.get("guest_agent_url")) or "",
            snapshot_id=opt_str(spec.get("snapshot_id")),
            parent_seat_id=opt_str(spec.get("parent_seat_id")),
            labels=_safe_labels(spec.get("labels")),
            created_at=created_at,
        )

    def snapshot(self, seat: VirtualSeat, snapshot_id: str) -> SeatSnapshot:
        sid = _validate_path_segment(snapshot_id, "snapshot_id")
        seat_id = _validate_path_segment(seat.seat_id, "seat_id")
        _run_checked(self._runner, [self._binary, "seat", "snapshot", seat_id, sid], "seat snapshot")
        digest = _canonical_digest({"provider": self.name, "seat_id": seat_id, "snapshot_id": sid})
        return SeatSnapshot(
            snapshot_id=sid,
            seat_id=seat_id,
            provider=self.name,
            parent_snapshot_id=seat.snapshot_id,
            created_at=seat.created_at,
            metadata={"digest": digest},
        )

    def fork(self, snap: SeatSnapshot, new_seat_id: str) -> VirtualSeat:
        nid = _validate_path_segment(new_seat_id, "new_seat_id")
        sid = _validate_identifier(snap.snapshot_id, "snapshot_id")
        _run_checked(self._runner, [self._binary, "seat", "fork", sid, nid], "seat fork")
        return VirtualSeat(
            seat_id=nid,
            provider=self.name,
            state="running",
            snapshot_id=sid,
            parent_seat_id=snap.seat_id,
            created_at=snap.created_at,
        )

    def retire(self, seat: VirtualSeat) -> None:
        seat_id = _validate_path_segment(seat.seat_id, "seat_id")
        _run_checked(self._runner, [self._binary, "seat", "retire", seat_id], "seat retire")

    def status(self, seat: VirtualSeat) -> str:
        seat_id = _validate_identifier(seat.seat_id, "seat_id")
        res = self._runner([self._binary, "seat", "status", seat_id])
        if res.returncode != 0:
            return "unknown"
        return res.stdout.strip() or "unknown"


class RemoteMeshSeatProvider:
    """Delegate Seat lifecycle calls through a FleetMesh-compatible RPC callable."""

    def __init__(
        self,
        rpc_fn: MeshRpcFn,
        *,
        node_name: str = "default",
        provider_name: str = "remote-mesh",
    ) -> None:
        self._rpc_fn = rpc_fn
        self._node_name = _validate_identifier(node_name, "node_name")
        self.name = provider_name

    def _dispatch(self, action: str, arguments: dict[str, object]) -> Mapping[str, object]:
        payload: dict[str, object] = {"action": action, **arguments}
        response = self._rpc_fn(self._node_name, "fleet_manage", payload)
        if not bool(response.get("ok", False)):
            err = redact_sensitive_text(str(response.get("error") or "remote mesh call failed"))
            raise RuntimeError(f"RemoteMeshSeatProvider {action} on {self._node_name!r} failed: {err}")
        return response

    def provision(self, spec: Mapping[str, object]) -> VirtualSeat:
        raw_id = opt_str(spec.get("seat_id")) or f"remote-{uuid.uuid4().hex[:8]}"
        seat_id = _validate_identifier(raw_id, "seat_id")
        resp = self._dispatch("seat_provision", {"seat_id": seat_id, "spec": dict(spec)})
        raw_seat = resp.get("seat")
        if isinstance(raw_seat, dict):
            return VirtualSeat.from_dict(raw_seat, default_provider=self.name)
        return VirtualSeat(
            seat_id=seat_id,
            provider=self.name,
            state="running",
            labels=_safe_labels(spec.get("labels")),
        )

    def snapshot(self, seat: VirtualSeat, snapshot_id: str) -> SeatSnapshot:
        sid = _validate_identifier(snapshot_id, "snapshot_id")
        resp = self._dispatch("seat_snapshot", {"seat_id": seat.seat_id, "snapshot_id": sid})
        raw_snap = resp.get("snapshot")
        if isinstance(raw_snap, dict):
            return SeatSnapshot.from_dict(raw_snap, default_provider=self.name)
        return SeatSnapshot(
            snapshot_id=sid,
            seat_id=seat.seat_id,
            provider=self.name,
            parent_snapshot_id=seat.snapshot_id,
            created_at=seat.created_at,
        )

    def fork(self, snap: SeatSnapshot, new_seat_id: str) -> VirtualSeat:
        nid = _validate_path_segment(new_seat_id, "new_seat_id")
        resp = self._dispatch(
            "seat_fork",
            {"snapshot_id": snap.snapshot_id, "new_seat_id": nid, "parent_seat_id": snap.seat_id},
        )
        raw_seat = resp.get("seat")
        if isinstance(raw_seat, dict):
            return VirtualSeat.from_dict(raw_seat, default_provider=self.name)
        return VirtualSeat(
            seat_id=nid,
            provider=self.name,
            state="running",
            snapshot_id=snap.snapshot_id,
            parent_seat_id=snap.seat_id,
            created_at=snap.created_at,
        )

    def retire(self, seat: VirtualSeat) -> None:
        self._dispatch("seat_retire", {"seat_id": seat.seat_id})

    def status(self, seat: VirtualSeat) -> str:
        resp = self._dispatch("seat_list", {})
        raw_seats = resp.get("seats")
        if isinstance(raw_seats, list):
            for entry in raw_seats:
                if isinstance(entry, dict) and str(entry.get("seat_id")) == seat.seat_id:
                    return str(entry.get("state") or "unknown")
        return "unknown"


class SeatFabric:
    """Control plane managing Seat provisioning, CoW snapshots, forks, and collapses."""

    def __init__(
        self,
        provider: SeatProvider | None = None,
        *,
        clock: Callable[[], float] | None = None,
    ) -> None:
        self._provider: SeatProvider = provider if provider is not None else InMemorySeatProvider()
        self._clock: Callable[[], float] = clock if clock is not None else time.time
        self._seats: dict[str, VirtualSeat] = {}
        self._snapshots: dict[str, SeatSnapshot] = {}

    def provision_seat(
        self,
        seat_id: str | None = None,
        *,
        labels: Mapping[str, str] | None = None,
        spec: Mapping[str, object] | None = None,
    ) -> VirtualSeat:
        merged: dict[str, object] = dict(spec) if spec is not None else {}
        sid = seat_id or opt_str(merged.get("seat_id")) or f"seat-{uuid.uuid4().hex[:8]}"
        merged["seat_id"] = _validate_identifier(sid, "seat_id")
        if merged["seat_id"] in self._seats:
            raise ValueError(f"Seat {merged['seat_id']!r} already exists")
        if labels is not None:
            merged["labels"] = _safe_labels(labels)
        merged.setdefault("created_at", self._clock())
        seat = self._provider.provision(merged)
        seat.created_at = float(merged["created_at"]) if isinstance(merged["created_at"], (int, float)) else seat.created_at
        self._seats[seat.seat_id] = seat
        return seat

    def snapshot_seat(
        self,
        seat_id: str,
        snapshot_id: str | None = None,
        *,
        metadata: Mapping[str, object] | None = None,
    ) -> SeatSnapshot:
        seat = self.get_seat(seat_id)
        if seat.state == "retired":
            raise ValueError(f"Cannot snapshot retired seat {seat_id!r}")
        sid = _validate_identifier(snapshot_id or f"snap-{uuid.uuid4().hex[:8]}", "snapshot_id")
        if sid in self._snapshots:
            raise ValueError(f"Snapshot {sid!r} already exists")
        snap = self._provider.snapshot(seat, sid)
        snap.created_at = self._clock()
        if snap.parent_snapshot_id is None and seat.snapshot_id is not None:
            snap.parent_snapshot_id = seat.snapshot_id
        merged_meta = dict(snap.metadata)
        if metadata is not None:
            for key, value in metadata.items():
                merged_meta[str(key)] = value
        redacted_obj: object = redact_sensitive_data(merged_meta)
        safe_meta: dict[str, object] = dict(redacted_obj) if isinstance(redacted_obj, Mapping) else {}
        safe_meta.setdefault(
            "digest",
            _canonical_digest(
                {
                    "snapshot_id": snap.snapshot_id,
                    "seat_id": snap.seat_id,
                    "provider": snap.provider,
                    "parent_snapshot_id": snap.parent_snapshot_id,
                }
            ),
        )
        snap.metadata = safe_meta
        self._snapshots[snap.snapshot_id] = snap
        seat.snapshot_id = snap.snapshot_id
        return snap

    def fork_seat(
        self,
        source_or_snapshot_id: str,
        new_seat_id: str | None = None,
        *,
        labels: Mapping[str, str] | None = None,
    ) -> VirtualSeat:
        if source_or_snapshot_id in self._snapshots:
            snap = self._snapshots[source_or_snapshot_id]
        elif source_or_snapshot_id in self._seats:
            snap = self.snapshot_seat(source_or_snapshot_id)
        else:
            raise KeyError(f"Unknown seat or snapshot ID: {source_or_snapshot_id!r}")
        nid = _validate_identifier(new_seat_id or f"seat-{uuid.uuid4().hex[:8]}", "new_seat_id")
        if nid in self._seats:
            raise ValueError(f"Seat {nid!r} already exists")
        forked = self._provider.fork(snap, nid)
        forked.parent_seat_id = forked.parent_seat_id or snap.seat_id
        forked.snapshot_id = snap.snapshot_id
        forked.created_at = self._clock()
        if labels is not None:
            forked.labels.update(_safe_labels(labels))
        self._seats[forked.seat_id] = forked
        return forked

    def retire_seat(self, seat_id: str) -> VirtualSeat:
        seat = self.get_seat(seat_id)
        if seat.state == "retired":
            return seat
        self._provider.retire(seat)
        seat.state = "retired"
        return seat

    def collapse_fork(
        self,
        winner_seat_id: str,
        sibling_seat_ids: Sequence[str],
    ) -> dict[str, object]:
        winner = self.get_seat(winner_seat_id)
        if winner.state == "retired":
            raise ValueError(f"Winner seat {winner_seat_id!r} is already retired")
        retired_ids: list[str] = []
        already_retired: list[str] = []
        seen: set[str] = set()
        for sid in sibling_seat_ids:
            if sid == winner.seat_id or sid in seen:
                continue
            seen.add(sid)
            sibling = self.get_seat(sid)
            if sibling.state == "retired":
                already_retired.append(sid)
            else:
                self.retire_seat(sid)
                retired_ids.append(sid)
        return {
            "winner_seat_id": winner.seat_id,
            "winner": winner.to_dict(),
            "retired_seat_ids": retired_ids,
            "already_retired_ids": already_retired,
            "parent_seat_id": winner.parent_seat_id,
            "snapshot_id": winner.snapshot_id,
        }

    def get_seat(self, seat_id: str) -> VirtualSeat:
        seat = self._seats.get(seat_id)
        if seat is None:
            raise KeyError(f"Unknown seat ID: {seat_id!r}")
        return seat

    def get_snapshot(self, snapshot_id: str) -> SeatSnapshot:
        snap = self._snapshots.get(snapshot_id)
        if snap is None:
            raise KeyError(f"Unknown snapshot ID: {snapshot_id!r}")
        return snap

    def list_seats(
        self,
        *,
        include_retired: bool = True,
        state: str | None = None,
    ) -> list[VirtualSeat]:
        out: list[VirtualSeat] = []
        for seat in self._seats.values():
            if not include_retired and seat.state == "retired":
                continue
            if state is not None and seat.state != state:
                continue
            out.append(seat)
        return out


def build_guest_delta_payload(
    seat_id: str,
    tile_count: int,
    token_ratio: float,
    ax_delta_count: int,
    pawl_caged: bool,
) -> dict[str, object]:
    """Build a canonical, digest-stamped `/guest/delta` payload."""
    clean_seat_id = _validate_identifier(seat_id, "seat_id")
    if tile_count < 0:
        raise ValueError("tile_count must be non-negative")
    if ax_delta_count < 0:
        raise ValueError("ax_delta_count must be non-negative")
    if not math.isfinite(token_ratio) or token_ratio < 0.0 or token_ratio > 1.0:
        raise ValueError("token_ratio must be a finite float in [0.0, 1.0]")
    core: dict[str, object] = {
        "schema": "psycursis.guest_delta.v1",
        "seat_id": clean_seat_id,
        "tile_count": int(tile_count),
        "token_ratio": float(token_ratio),
        "ax_delta_count": int(ax_delta_count),
        "pawl_caged": bool(pawl_caged),
    }
    digest = _canonical_digest(core)
    return {**core, "digest": digest}


def create_seat_provider(
    provider: str = "in-memory",
    *,
    state_dir: Path | None = None,
    overlay_dir: Path | None = None,
    rpc_fn: MeshRpcFn | None = None,
) -> SeatProvider:
    """Instantiate a concrete SeatProvider by canonical provider name."""
    key = provider.strip().lower()
    if key in {"in-memory", "memory", "in_memory"}:
        return InMemorySeatProvider()
    if key in {"bwrap-overlay", "bwrap"}:
        root = state_dir if state_dir is not None else Path.home() / ".psycursis" / "seats" / "bwrap"
        return cast(SeatProvider, BwrapOverlaySeatProvider(root))
    if key == "microvm":
        return MicroVmSeatProvider(backend="firecracker", overlay_dir=overlay_dir)
    if key in {"firecracker", "cloud-hypervisor", "qemu-kvm"}:
        return MicroVmSeatProvider(backend=key, overlay_dir=overlay_dir)
    if key == "docker":
        return DockerHeadedSeatProvider()
    if key == "noca":
        return NocaSeatProvider()
    if key == "remote-mesh":
        if rpc_fn is None:
            raise ValueError("remote-mesh provider requires an rpc_fn callable")
        return RemoteMeshSeatProvider(rpc_fn)
    raise ValueError(f"Unsupported seat provider: {provider!r}")


__all__ = [
    "BwrapOverlaySeatProvider",
    "CloudHypervisorApiClient",
    "CommandResult",
    "CommandRunner",
    "DockerHeadedSeatProvider",
    "FirecrackerApiClient",
    "InMemorySeatProvider",
    "MeshRpcFn",
    "MicroVmSeatProvider",
    "NocaSeatProvider",
    "RemoteMeshSeatProvider",
    "SeatFabric",
    "SeatProvider",
    "SeatSnapshot",
    "UnixSocketHttpClient",
    "VirtualSeat",
    "build_guest_delta_payload",
    "create_seat_provider",
    "probe_zero_docker_host",
]
