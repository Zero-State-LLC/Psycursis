# Security Policy

## Supported Versions

| Version | Supported |
|---|---|
| `8.x` | Yes |
| `< 8.0` | No (please upgrade to the latest `8.x` release) |

## Reporting a Vulnerability

Please **do not** open public GitHub issues for active security vulnerabilities.

Instead, report vulnerabilities privately using **GitHub Private Vulnerability Reporting** (Security Advisories) on this repository:

- https://github.com/Zero-State-LLC/Psycursis/security/advisories/new

Include:
1. A clear description of the vulnerability and potential impact.
2. Steps to reproduce, affected version, backend tier (`cdp`, `x11_mpx`, `os_multitouch`, `cua-driver`, `rust_cdylib`), and OS.
3. Any suggested fix or mitigation.

We aim to acknowledge reports within **72 hours** and share a remediation timeline within **7 days**.

## Security Design

- Coordinator `SecurityPolicy` (`policy_set`, `--block-destructive`) gates destructive automation actions.
- Redaction strips API keys/bearer tokens and invisible Unicode characters from traces, Blackboard entries, SwarmMemory, and Swarmsight SSE events.
- `is_url_allowed`, `allowed_hosts`, and `FleetMesh` (`_validate_node_url`) strip ASCII control characters, restrict CDP browser navigation targets, and unconditionally reject `javascript:`, `file:`, `data:`, and `vbscript:` schemes, embedded `@` credentials, and `\` authority confusion even when `allowed_hosts` is empty.
- Streamable HTTP (`http_transport.py`) enforces strict `Origin` checks (rejecting `\`, userinfo, paths, queries, and fragments), constant-time header-only `Authorization: Bearer` tokens (rejecting URL `?token=`), `--tool-profile` gating across `/control/*` (`403`), and `404` on unknown/closed `Mcp-Session-Id`.
- The CDP overlay runtime, Hallmark Wayfind Swarmsight console at `/watch` (`watch_ui.py`), and all packaged web decks (`examples/`) use zero `.innerHTML`, `.outerHTML`, `insertAdjacentHTML`, or `document.write` writes (CSP / Trusted-Types safe).
- Core Python runtime has zero required third-party dependencies, and Rust native crates (`psycursis-core`, `psycursis-overlay`) have zero external crates. See also the native Blood rewrite at [Zero-State-LLC/Psycursis-blood](https://github.com/Zero-State-LLC/Psycursis-blood) (note Blood's `std.crypto` is pre-alpha/unaudited).
