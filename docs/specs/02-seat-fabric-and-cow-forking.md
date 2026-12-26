# Spec 02 — Seat Fabric & Copy-on-Write Whole-Desktop Forking

## Goal & Domain Language

Generalize browser fleets into a hypervisor-agnostic **Seat Fabric** managing headed virtual computers (**Seats**) with copy-on-write snapshot/fork/collapse semantics and a lightweight in-guest agent mode (`--guest-agent`). Terms match `GLOSSARY.md`.

## Deep Module Interface & Adapters

- **Python (`src/psycursis/seat_fabric.py`, 0 `Any`):**
  - `VirtualSeat(seat_id, provider, state, display, cdp_url, guest_agent_url, snapshot_id, parent_seat_id, labels, created_at)`
  - `SeatSnapshot(snapshot_id, seat_id, provider, parent_snapshot_id, created_at, metadata)`
  - `SeatProvider` (`Protocol`): `provision(spec)`, `snapshot(seat)`, `fork(snapshot, new_seat_id)`, `retire(seat)`, `status(seat)`.
  - **Adapters (≥2):**
    1. `InMemorySeatProvider` — full deterministic state machine for tests and dry runs.
    2. `DockerHeadedSeatProvider` — builds rootless Xvfb/Wayland headed container commands and runs via injectable command runner.
    3. `MicroVmSeatProvider` — descriptor & CoW overlay builder for Firecracker / QEMU-KVM / macOS `lume` / Windows Sandbox.
    4. `NocaSeatProvider` — wraps `noca` CLI via injectable runner.
    5. `RemoteMeshSeatProvider` — delegates lifecycle calls through `FleetMesh`.
    6. `BwrapOverlaySeatProvider` (`src/psycursis/seat_fabric_bwrap.py`) — rootless Bubblewrap `0.11+` (`--unshare-all`, stacked `--overlay-src`/`--overlay`) + `Xvfb` CoW desktop Seats with zero Docker daemon; includes `probe_zero_docker_host()`.
    - Upgraded `MicroVmSeatProvider` with `"cloud-hypervisor"` and optional `use_api_socket=True` driving `FirecrackerApiClient` and `CloudHypervisorApiClient` over `AF_UNIX` HTTP (`src/psycursis/seat_fabric_microvm.py`).
  - `SeatFabric`: `provision_seat`, `snapshot_seat`, `fork_seat`, `collapse_fork(winner_seat_id, sibling_seat_ids)`, `retire_seat`, `list_seats`, `get_seat`.
- **Blood (`pkg/psy_domain/seat_fabric.blood`, `caps: []`):**
  - Pure `VirtualSeat`, `SeatSnapshot`, `SeatProviderKind` (incl. `BwrapOverlay`, `CloudHypervisor`), `SeatFabricState`, CoW snapshot/fork/collapse state transitions, Firecracker/Cloud Hypervisor/bwrap JSON builders, and `/guest/delta` JSON payload builder/validator.
  - Native `--guest-agent` flag in `app/psycursis/main.blood` + `/guest/delta` & `/guest/act` handlers in `pkg/psy_mcp/http_server.blood` (Bearer-auth gated).

## Additive Wiring Contract (`mcp_tool_count == 75`)

- `fleet_manage`: additive actions `seat_provision`, `seat_snapshot`, `seat_fork`, `seat_collapse`, `seat_retire`, `seat_list`.
- `swarm_fork`: additive `seat_id`, `fork_seats=True` to branch whole Seats before racing speculative branches and collapse losers on win.
- HTTP routes: `GET /control/seats`, `POST /control/seats`.

## Agreed Test Seams

| Seam | What It Catches | What It Misses |
|---|---|---|
| `SeatFabric` + `InMemorySeatProvider` | Provision, CoW snapshot lineage, N-way fork, collapse-keeps-winner, retire idempotency, unknown-ID errors | Real hypervisor boot timing |
| `DockerHeadedSeatProvider` / `MicroVmSeatProvider` with fake runner | Argument construction, flag safety, honest error reporting on missing binary | Kernel KVM/cgroups setup |
| Blood `seat_fabric` pure state machine | Exact parity of snapshot/fork/collapse rules under `caps: []` | Live VM networking |

## Verification Criteria

- Zero external deps in both repos; `InMemorySeatProvider` + CLI adapter command-builder tests green.
- `collapse_fork` retires every losing sibling while preserving the winning Seat and lineage metadata.
- Guest HTTP routes enforce Bearer-only auth (query-string token rejected with `401`).
