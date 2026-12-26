"""Seam tests for Wave 1B Seat Fabric and copy-on-write seat forking."""

from __future__ import annotations

import pytest

from psycursis.native_platform_ext import sha256_hex
from psycursis.seat_fabric import (
    CommandResult,
    DockerHeadedSeatProvider,
    InMemorySeatProvider,
    MicroVmSeatProvider,
    NocaSeatProvider,
    RemoteMeshSeatProvider,
    SeatFabric,
    SeatSnapshot,
    VirtualSeat,
    build_guest_delta_payload,
)


class _FakeRunner:
    def __init__(self, responses: list[CommandResult] | None = None) -> None:
        self.commands: list[list[str]] = []
        self._responses = list(responses or [])

    def __call__(self, cmd: list[str] | tuple[str, ...]) -> CommandResult:
        self.commands.append(list(cmd))
        if self._responses:
            return self._responses.pop(0)
        return CommandResult(returncode=0, stdout="ok-id\n", stderr="")


def test_seat_fabric_provision_snapshot_fork_collapse_retire() -> None:
    now = [1000.0]
    fabric = SeatFabric(InMemorySeatProvider(), clock=lambda: now[0])

    root = fabric.provision_seat("seat-root", labels={"role": "browser"})
    assert isinstance(root, VirtualSeat)
    assert root.seat_id == "seat-root"
    assert root.provider == "in_memory"
    assert root.state == "running"
    assert root.labels == {"role": "browser"}
    assert root.created_at == 1000.0
    assert root.to_dict()["seat_id"] == "seat-root"

    now[0] = 1010.0
    snap1 = fabric.snapshot_seat("seat-root", "snap-1", metadata={"note": "login-ready"})
    assert isinstance(snap1, SeatSnapshot)
    assert snap1.snapshot_id == "snap-1"
    assert snap1.seat_id == "seat-root"
    assert snap1.parent_snapshot_id is None
    assert snap1.metadata["note"] == "login-ready"
    assert isinstance(snap1.metadata["digest"], str)
    assert len(str(snap1.metadata["digest"])) == 64

    now[0] = 1020.0
    branch_a = fabric.fork_seat("snap-1", "seat-a")
    branch_b = fabric.fork_seat("snap-1", "seat-b")
    branch_c = fabric.fork_seat("seat-root", "seat-c")

    assert branch_a.parent_seat_id == "seat-root"
    assert branch_a.snapshot_id == "snap-1"
    assert branch_b.parent_seat_id == "seat-root"
    assert branch_c.parent_seat_id == "seat-root"
    assert branch_c.snapshot_id is not None

    snap2 = fabric.snapshot_seat("seat-a", "snap-2")
    assert snap2.parent_snapshot_id == "snap-1"
    assert fabric.get_snapshot("snap-2").seat_id == "seat-a"

    collapse = fabric.collapse_fork("seat-a", ["seat-b", "seat-c", "seat-a"])
    assert collapse["winner_seat_id"] == "seat-a"
    assert collapse["retired_seat_ids"] == ["seat-b", "seat-c"]
    assert fabric.get_seat("seat-a").state == "running"
    assert fabric.get_seat("seat-b").state == "retired"
    assert fabric.get_seat("seat-c").state == "retired"

    # Retiring is idempotent.
    retired_again = fabric.retire_seat("seat-b")
    assert retired_again.state == "retired"

    running = fabric.list_seats(include_retired=False)
    assert [s.seat_id for s in running] == ["seat-root", "seat-a"]


def test_seat_fabric_unknown_ids_raise_key_error() -> None:
    fabric = SeatFabric(InMemorySeatProvider())
    with pytest.raises(KeyError):
        fabric.get_seat("missing")
    with pytest.raises(KeyError):
        fabric.get_snapshot("missing")
    with pytest.raises(KeyError):
        fabric.snapshot_seat("missing")
    with pytest.raises(KeyError):
        fabric.fork_seat("missing")
    with pytest.raises(KeyError):
        fabric.retire_seat("missing")

    fabric.provision_seat("winner")
    with pytest.raises(KeyError):
        fabric.collapse_fork("missing", ["winner"])
    with pytest.raises(KeyError):
        fabric.collapse_fork("winner", ["missing"])


def test_docker_headed_seat_provider_commands_and_errors() -> None:
    runner = _FakeRunner(
        responses=[
            CommandResult(returncode=0, stdout="cid-123\n", stderr=""),
            CommandResult(returncode=0, stdout="sha256:abc\n", stderr=""),
            CommandResult(returncode=0, stdout="cid-fork\n", stderr=""),
            CommandResult(returncode=0, stdout="running\n", stderr=""),
            CommandResult(returncode=0, stdout="removed\n", stderr=""),
        ]
    )
    provider = DockerHeadedSeatProvider(image="psycursis/seat:latest", runner=runner)
    seat = provider.provision({"seat_id": "dock-1", "display": ":42", "labels": {"team": "qa"}})
    assert seat.provider == "docker"
    assert seat.display == ":42"
    assert runner.commands[0][0] == "docker"
    assert "run" in runner.commands[0]
    assert "-d" in runner.commands[0]
    assert "--name" in runner.commands[0]

    snap = provider.snapshot(seat, "snap-dock-1")
    assert snap.metadata["image_ref"] == "psycursis-seat-snap:snap-dock-1"
    assert runner.commands[1][:2] == ["docker", "commit"]

    forked = provider.fork(snap, "dock-2")
    assert forked.parent_seat_id == "dock-1"
    assert forked.snapshot_id == "snap-dock-1"
    assert "psycursis-seat-snap:snap-dock-1" in runner.commands[2]

    assert provider.status(forked) == "running"
    provider.retire(forked)
    assert runner.commands[4][:3] == ["docker", "rm", "-f"]

    with pytest.raises(ValueError):
        provider.provision({"seat_id": "--privileged"})

    failing = DockerHeadedSeatProvider(
        runner=_FakeRunner([CommandResult(returncode=127, stdout="", stderr="docker: not found")])
    )
    with pytest.raises(RuntimeError, match="docker"):
        failing.provision({"seat_id": "dock-fail"})


def test_microvm_seat_provider_backends_and_cow_descriptor() -> None:
    runner = _FakeRunner()
    provider = MicroVmSeatProvider(backend="firecracker", runner=runner)
    seat = provider.provision({"seat_id": "vm-1", "labels": {"os": "linux"}})
    assert seat.provider == "microvm:firecracker"
    assert seat.state == "running"
    assert runner.commands[0][0] == "firecracker"

    snap = provider.snapshot(seat, "vm-snap-1")
    assert snap.metadata["backend"] == "firecracker"
    assert snap.metadata["cow_overlay"] is True
    assert isinstance(snap.metadata["digest"], str)

    forked = provider.fork(snap, "vm-2")
    assert forked.parent_seat_id == "vm-1"
    assert forked.snapshot_id == "vm-snap-1"
    assert provider.status(forked) == "running"
    provider.retire(forked)
    assert provider.status(forked) == "retired"

    with pytest.raises(ValueError):
        MicroVmSeatProvider(backend="unknown-hv")

    qemu = MicroVmSeatProvider(backend="qemu-kvm", runner=_FakeRunner())
    qseat = qemu.provision({"seat_id": "q-1"})
    assert qseat.provider == "microvm:qemu-kvm"

    lume = MicroVmSeatProvider(backend="lume", runner=_FakeRunner())
    lseat = lume.provision({"seat_id": "l-1"})
    assert lseat.provider == "microvm:lume"


def test_noca_seat_provider_commands_and_error_path() -> None:
    runner = _FakeRunner(
        responses=[
            CommandResult(returncode=0, stdout="noca-seat-1\n", stderr=""),
            CommandResult(returncode=0, stdout="snap-noca-1\n", stderr=""),
            CommandResult(returncode=0, stdout="noca-seat-2\n", stderr=""),
            CommandResult(returncode=0, stdout="running\n", stderr=""),
            CommandResult(returncode=0, stdout="retired\n", stderr=""),
        ]
    )
    provider = NocaSeatProvider(runner=runner)
    seat = provider.provision({"seat_id": "noca-1"})
    assert seat.provider == "noca"
    assert runner.commands[0][0] == "noca"

    snap = provider.snapshot(seat, "snap-noca-1")
    assert snap.snapshot_id == "snap-noca-1"
    forked = provider.fork(snap, "noca-2")
    assert forked.seat_id == "noca-2"
    assert provider.status(forked) == "running"
    provider.retire(forked)

    failing = NocaSeatProvider(
        runner=_FakeRunner([CommandResult(returncode=127, stdout="", stderr="noca missing")])
    )
    with pytest.raises(RuntimeError, match="noca"):
        failing.provision({"seat_id": "noca-fail"})


def test_remote_mesh_seat_provider_dispatches_via_rpc() -> None:
    calls: list[tuple[str, str, dict[str, object]]] = []

    def fake_rpc(
        node_name: str,
        tool_name: str,
        arguments: dict[str, object],
    ) -> dict[str, object]:
        calls.append((node_name, tool_name, dict(arguments)))
        action = str(arguments.get("action", ""))
        if action == "seat_provision":
            return {
                "ok": True,
                "seat": {
                    "seat_id": str(arguments["seat_id"]),
                    "provider": "remote-mesh",
                    "state": "running",
                    "display": ":7",
                    "cdp_url": "http://10.0.0.2:9222",
                    "guest_agent_url": "http://10.0.0.2:9333",
                },
            }
        if action == "seat_snapshot":
            return {
                "ok": True,
                "snapshot": {
                    "snapshot_id": str(arguments["snapshot_id"]),
                    "seat_id": str(arguments["seat_id"]),
                    "provider": "remote-mesh",
                },
            }
        if action == "seat_fork":
            return {
                "ok": True,
                "seat": {
                    "seat_id": str(arguments["new_seat_id"]),
                    "provider": "remote-mesh",
                    "state": "running",
                    "parent_seat_id": "rem-1",
                    "snapshot_id": str(arguments["snapshot_id"]),
                },
            }
        if action == "seat_list":
            return {
                "ok": True,
                "seats": [{"seat_id": "rem-2", "state": "running"}],
            }
        if action == "seat_retire":
            return {"ok": True}
        return {"ok": False, "error": "unsupported"}

    provider = RemoteMeshSeatProvider(rpc_fn=fake_rpc, node_name="gpu-node-1")
    seat = provider.provision({"seat_id": "rem-1"})
    assert seat.seat_id == "rem-1"
    assert seat.cdp_url == "http://10.0.0.2:9222"

    snap = provider.snapshot(seat, "rem-snap-1")
    assert snap.snapshot_id == "rem-snap-1"

    forked = provider.fork(snap, "rem-2")
    assert forked.parent_seat_id == "rem-1"
    assert provider.status(forked) == "running"
    provider.retire(forked)

    assert [c[0] for c in calls] == ["gpu-node-1"] * 5
    assert [c[1] for c in calls] == ["fleet_manage"] * 5
    assert [c[2]["action"] for c in calls] == [
        "seat_provision",
        "seat_snapshot",
        "seat_fork",
        "seat_list",
        "seat_retire",
    ]

    def failing_rpc(
        _node: str,
        _tool: str,
        _args: dict[str, object],
    ) -> dict[str, object]:
        return {"ok": False, "error": "node unreachable"}

    with pytest.raises(RuntimeError, match="unreachable"):
        RemoteMeshSeatProvider(rpc_fn=failing_rpc, node_name="dead").provision({"seat_id": "x"})


def test_build_guest_delta_payload_and_validation() -> None:
    payload = build_guest_delta_payload(
        seat_id="seat-42",
        tile_count=4,
        token_ratio=0.18,
        ax_delta_count=12,
        pawl_caged=False,
    )
    assert payload["schema"] == "psycursis.guest_delta.v1"
    assert payload["seat_id"] == "seat-42"
    assert payload["tile_count"] == 4
    assert payload["token_ratio"] == 0.18
    assert payload["ax_delta_count"] == 12
    assert payload["pawl_caged"] is False
    digest = payload["digest"]
    assert isinstance(digest, str)
    assert len(digest) == 64

    # Deterministic digest matches Rust-first sha256_hex output.
    again = build_guest_delta_payload("seat-42", 4, 0.18, 12, False)
    assert again["digest"] == digest
    assert sha256_hex(b"") == "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"

    with pytest.raises(ValueError):
        build_guest_delta_payload("", 1, 0.1, 0, False)
    with pytest.raises(ValueError):
        build_guest_delta_payload("s1", -1, 0.1, 0, False)
    with pytest.raises(ValueError):
        build_guest_delta_payload("s1", 1, 1.5, 0, False)
    with pytest.raises(ValueError):
        build_guest_delta_payload("s1", 1, 0.5, -2, False)
