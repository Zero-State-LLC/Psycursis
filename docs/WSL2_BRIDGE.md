# WSL2 → Windows Host Bridge

Use this guide when you run **Psycursis inside WSL2** and want it to drive your **Windows Chrome, Edge, Electron, or desktop apps** instead of only Linux/WSLg windows. Run the built-in detector first to see which host address WSL2 should connect to:

```bash
psycursis --wsl-bridge
```

Or call the `host_bridge_status` MCP tool directly.

## Networking Modes

| Mode | Detection Signal | Host Candidate | Setup Needed |
|---|---|---|---|
| **Mirrored** | `nameserver 10.255.255.254` in `/etc/resolv.conf` | `127.0.0.1` (shared loopback) | None — launch Windows Chrome/Edge with `--remote-debugging-port=9222` |
| **NAT** | Standard gateway IP in `ip route` / `/etc/resolv.conf` | Default gateway IP | Add a Windows `netsh interface portproxy` rule (printed automatically by `--wsl-bridge`) |

## Launch Windows Chrome / Edge for CDP

Run in PowerShell on Windows:

```powershell
# Chrome
& "$env:ProgramFiles\Google\Chrome\Application\chrome.exe" --remote-debugging-port=9222 --remote-debugging-address=127.0.0.1 --user-data-dir="$env:TEMP\cua-chrome-profile"

# Edge
& "$env:ProgramFiles(x86)\Microsoft\Edge\Application\msedge.exe" --remote-debugging-port=9222 --remote-debugging-address=127.0.0.1 --user-data-dir="$env:TEMP\cua-edge-profile"
```

Then confirm reachability from WSL2:

```bash
psycursis --wsl-bridge
```

Reachable endpoints appear under `probed_cdp_endpoints` (with proxy bypass enabled for loopback and RFC 1918 local addresses).

## Windows Native `cua-driver`

To automate native Windows desktop apps alongside CDP browser tabs:

```powershell
irm https://cua.ai/driver/install.ps1 | iex; cua-driver serve
```
