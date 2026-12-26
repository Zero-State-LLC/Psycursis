# Local-first Shadow Capture and Cognitive Cascade

We record human demonstrations locally through change-triggered `ShadowCapture` with pre-disk secret redaction and app/host exclusion lists, distilling workflows into parameterized zero-token reflexes and DAgger correction records owned by the user instead of streamed to external labs. Decisions route through a 3-tier `CognitiveCascade` (`System-0` local cache/reflex → `System-1` local open-weight model → `System-2` frontier model or Swarmsight human).

## Consequences

- Watching a user once immediately yields faster, private automation while preserving optional open SFT/DPO JSONL export.
- Closed-model outages or price shifts degrade gracefully to System-0 and local System-1 backends.
