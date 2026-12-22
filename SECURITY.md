# Security Policy

## Supported Versions

| Version | Supported |
|---|---|
| `6.x` | Yes |
| `< 6.0` | No (please upgrade to the latest `6.x` release) |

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
- Redaction strips API keys/bearer tokens and invisible Unicode characters from traces, Blackboard entries, SwarmMemory, and Mission Control SSE events.
- `allowed_hosts` restricts CDP browser navigation targets.
- The CDP overlay runtime uses zero `.innerHTML` writes (CSP / Trusted-Types safe).
- Core Python runtime has zero required third-party dependencies, and Rust native crates (`psycursis-core`, `psycursis-overlay`) have zero external crates.
