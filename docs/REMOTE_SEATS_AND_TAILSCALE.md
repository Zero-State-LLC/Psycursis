# Non-KVM Seats & Running Psycursis Over Tailscale

KVM (`/dev/kvm`) is only required for `MicroVmSeatProvider` (Firecracker / Cloud Hypervisor live-RAM VM forking). All other Seat, capture, and multi-machine workflows run cleanly without KVM — and across machines over **Tailscale**.

## 1. Local Zero-KVM Seat Options

| Provider | Needs KVM? | Needs Docker? | Best For |
|---|---:|---:|---|
| **`bwrap-overlay`** (`BwrapOverlaySeatProvider`) | No | No | Rootless copy-on-write desktop Seats on Linux/WSL2 (`bwrap` + `Xvfb` + stacked `--overlay-src`/`--overlay`). |
| **`bwrap_headless_wayland`** (`BwrapHeadlessWaylandSeatAdapter`) | No | No | Isolated headless Wayland seats (`cage`/`weston`/`gamescope`) with private `XDG_RUNTIME_DIR` and `WAYLAND_DISPLAY`. |
| **`noca-lite`** (`NocaSeatProvider`) | No | No | External/hosted computer-use sandboxes and VMs managed via the NOCA CLI. |
| **`docker-headed`** (`DockerHeadedSeatProvider`) | No | Yes | Containerized headed desktop Seats when Docker is available. |
| **`remote-mesh`** (`RemoteMeshSeatProvider` + `FleetMesh`) | No | No | Delegating desktop/CDP/Seat work to another machine (Linux, Windows, or macOS) over **Tailscale**. |

Check what your current host supports without KVM:

```bash
psycursis --backend auto --check-capabilities
```

## 2. Running Over Tailscale (Recommended: `tailscale serve` HTTPS)

`tailscale serve` terminates real TLS certificates for your node's `*.ts.net` MagicDNS name and forwards to Psycursis bound strictly to loopback (`127.0.0.1`).

### On the remote worker machine (Linux, Windows, or macOS)

```bash
# 1. Start Psycursis bound to loopback with Bearer auth and your Tailscale origin
export PSYCURSIS_TOKEN="$(openssl rand -hex 24)"
psycursis --transport http --host 127.0.0.1 --port 8790 \
  --auth-token "$PSYCURSIS_TOKEN" \
  --allowed-origins "https://worker-01.tail1234.ts.net"

# 2. Expose privately to your tailnet over HTTPS (never Funnel to the public Internet)
tailscale serve --bg http://127.0.0.1:8790
```

Psycursis automatically accepts `Host: worker-01.tail1234.ts.net` because its hostname is explicitly listed in `--allowed-origins`, while continuing to block arbitrary unlisted `Host` headers against DNS rebinding.

### On your orchestrator machine

Register the remote node in `FleetMesh` (HTTPS MagicDNS works with default strict policy — no extra flags needed):

```python
from psycursis.mesh import FleetMesh

mesh = FleetMesh(allowed_hosts={"worker-01.tail1234.ts.net"})
mesh.register_node(
    "worker-01",
    "https://worker-01.tail1234.ts.net",
    auth_token="<PSYCURSIS_TOKEN>",
    tags=("windows", "uia"),
)
```

For `RemoteMeshSeatProvider`, pass a mesh RPC callable targeting `fleet_manage` on `"worker-01"` to run `seat_provision`, `seat_snapshot`, `seat_fork`, `seat_list`, and `seat_retire` remotely — useful for running live Windows WGC/UIA or macOS ScreenCaptureKit/AX E2E against real hardware on your tailnet without KVM.

## 3. Direct Tailscale WireGuard IP (`100.64.0.0/10` / `fd7a:115c:a1e0::/48`)

When you do not want to enable `tailscale serve` HTTPS certificates, you can bind directly to the node's Tailscale interface IP (`100.x.y.z` or `fd7a:115c:a1e0::...`). Traffic between Tailscale IPs is encrypted by WireGuard at the transport layer:

```bash
# On the remote worker (bind strictly to its tailscale0 IP, NOT 0.0.0.0)
TS_IP="$(tailscale ip -4)"
psycursis --transport http --host "$TS_IP" --port 8790 --auth-token "$PSYCURSIS_TOKEN"
```

On the orchestrator side, opt in explicitly with `trust_tailscale_wireguard=True`:

```python
from psycursis.mesh import FleetMesh

mesh = FleetMesh(trust_tailscale_wireguard=True)
mesh.register_node(
    "worker-01",
    "http://100.64.10.5:8790",
    auth_token="<PSYCURSIS_TOKEN>",
)
```

Safety rules enforced by `is_tailscale_host(...)`:
- `trust_tailscale_wireguard=True` permits plaintext `http://` Bearer tokens **only** for Tailscale WireGuard IPv4 (`100.64.0.0/10`) and IPv6 (`fd7a:115c:a1e0::/48`).
- Plaintext `http://` to `*.ts.net` MagicDNS names, RFC 1918 LAN IPs, `100.63.x.y`/`100.128.x.y`, or public hosts remains **rejected**.
- For Blood Edition (`Psycursis-blood`), `psy_domain.is_tailscale_host` and `psy_net.check_host_allowed_with_origins` provide the same `tailscale serve` + `allowed_origins` guard while keeping `std.sys.Net` TLS tracking under [Psycursis-blood#8](https://github.com/Zero-State-LLC/Psycursis-blood/issues/8).

## 4. Testing Real `/dev/kvm` Without Local KVM Hardware

Standard GitHub-hosted `ubuntu-latest` runners expose `/dev/kvm`. Trigger the manual-only smoke workflow (zero PR CI overhead) to verify live Firecracker boot/snapshot/load, Cloud Hypervisor API ping, and `bwrap-overlay` Seat lifecycle:

```bash
gh workflow run kvm-smoke.yml -R Zero-State-LLC/Psycursis
```

See [`.github/workflows/kvm-smoke.yml`](../.github/workflows/kvm-smoke.yml) and [`scripts/verify_kvm_smoke.py`](../scripts/verify_kvm_smoke.py).
