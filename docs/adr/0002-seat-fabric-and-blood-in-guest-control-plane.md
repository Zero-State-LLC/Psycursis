# Seat Fabric and lightweight native in-guest agent

We generalize browser fleets into a hypervisor-agnostic `SeatFabric` behind a `SeatProvider` seam supporting `InMemory`, `DockerHeaded`, `MicroVm`, `Noca`, and `RemoteMesh` adapters, paired with a lightweight native in-guest daemon (`--guest-agent`) serving `/guest/delta` and `/guest/act`. Running semantic deltas, foveated cropping, and containment locally inside each headed Seat avoids streaming raw full-screen frames across the control plane.

## Consequences

- Control planes orchestrate orders of magnitude more headed Seats per unit of bandwidth and tokens.
- Copy-on-write snapshot/fork semantics extend `swarm_fork` from single-tab branches to whole-desktop speculative branches.
