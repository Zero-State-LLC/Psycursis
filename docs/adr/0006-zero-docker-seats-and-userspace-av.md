# Zero-Docker Seat Fabric and userspace A/V pipes

Docker is optional, not a runtime requirement. Psycursis adds rootless `BwrapOverlaySeatProvider` (`bwrap 0.11+` `--unshare-all` + stacked `--overlay-src`/`--overlay` + `Xvfb`) for daemonless CoW desktop Seats on Linux/WSL2 today, upgrades `MicroVmSeatProvider` with official Firecracker and Cloud Hypervisor Unix-socket HTTP lifecycle APIs (`/snapshot/create`, `/snapshot/load`, `/api/v1/vm.*`) for kernel + live-RAM CoW forking on `/dev/kvm`, and adds pure-userspace `WebRtcBrowserAvPipe` (synthetic `canvas.captureStream()` + WebAudio `MediaStreamDestination`) and `PipeWireUserspaceAvPipe` so Colleague Seats join web calls without `v4l2loopback` or Docker.

## Consequences

- Full Seat CoW snapshot/fork/collapse runs with zero root daemon on Linux/WSL2 today via `bwrap` + `Xvfb`.
- Production untrusted browsing upgrades cleanly to hardware-isolated KVM microVMs without changing MCP tool schemas (`75` tools unchanged).
- Browser-hosted calls (Meet, Zoom Web, Teams Web) run purely in userspace; native Linux video apps can optionally attach userspace PipeWire.
