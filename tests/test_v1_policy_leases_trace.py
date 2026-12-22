"""v1.0.0 tests for SecurityPolicy, redaction, lease TTLs, swarm_resume, and TraceRecorder."""

from __future__ import annotations

import asyncio
import time
from pathlib import Path

import pytest

from psycursis.backends.mock import MockMultiCursorBackend
from psycursis.coordinator import MultiCursorCoordinator
from psycursis.policy import (
    SecurityPolicy,
    redact_sensitive_data,
    redact_sensitive_text,
    strip_invisible_chars,
)
from psycursis.trace import TraceRecorder, build_replay_summary, load_trace


def test_secret_redaction_and_invisible_char_stripping() -> None:
    raw = "Authorization: Bearer abcdef1234567890 key=sk-1234567890abcdef\u200b\u202ehidden"
    cleaned = redact_sensitive_text(raw)
    assert "abcdef1234567890" not in cleaned
    assert "sk-1234567890abcdef" not in cleaned
    assert "[REDACTED]" in cleaned
    assert "\u200b" not in strip_invisible_chars(raw)
    assert "\u202e" not in strip_invisible_chars(raw)

    data = {"password": "super-secret-value", "nested": {"api_key": "xyz987"}, "ok": "hello"}
    redacted = redact_sensitive_data(data)
    assert redacted["password"] == "[REDACTED]"
    assert redacted["nested"]["api_key"] == "[REDACTED]"
    assert redacted["ok"] == "hello"


def test_coordinator_policy_blocking_and_lease_ttl() -> None:
    async def _run() -> None:
        coord = MultiCursorCoordinator(primary_backend=MockMultiCursorBackend())
        await coord.init_pool(count=2, enforce_leases=True)
        coord.set_policy(allowed_hosts=["example.com"], block_destructive=True)

        with pytest.raises(PermissionError):
            await coord.click("c1", element_token="Delete All Data")

        with pytest.raises(PermissionError):
            await coord.cdp_navigate("https://evil.org/phish")

        # Lease TTL expiry pruning
        lease = coord.lease_cursor("c1", owner="agent-a", ttl_s=0.05)
        assert lease["expires_at"] is not None
        assert "c1" in coord.leases
        await asyncio.sleep(0.08)
        status = coord.status()
        assert status["leases"] == []
        # New owner can now claim c1 without error
        lease2 = coord.lease_cursor("c1", owner="agent-b")
        assert lease2["owner"] == "agent-b"
        await coord.close_pool()

    asyncio.run(_run())


def test_swarm_resume_and_trace_replay(tmp_path: Path) -> None:
    async def _run() -> None:
        coord = MultiCursorCoordinator(primary_backend=MockMultiCursorBackend())
        trace_file = tmp_path / "swarm.jsonl"
        coord.tracer.start(path=trace_file)
        await coord.init_pool(count=2)

        # Force an escalation via high confidence threshold
        step = await coord.swarm_step(
            goals=[{"cursor_id": "c1", "goal": "Do ambiguous thing"}],
            confidence_threshold=0.99,
        )
        assert step["results"][0]["status"] == "escalated"
        assert "c1" in coord.status()["escalations"]

        resumed = await coord.swarm_resume("c1", decision="approve", reason="human verified")
        assert resumed["had_pending_escalation"] is True
        assert resumed["decision"] == "approve"
        assert "c1" not in coord.status()["escalations"]

        # Record a secret-bearing payload and verify JSONL redaction
        coord.tracer.record("type_text", {"cursor_id": "c2", "password": "my-secret-password"})
        coord.tracer.stop()

        events = load_trace(trace_file)
        assert len(events) >= 3
        assert "my-secret-password" not in trace_file.read_text(encoding="utf-8")
        summary = build_replay_summary(events)
        assert summary["total_events"] == len(events)
        assert summary["escalations"] >= 1
        assert "swarm_resume" in summary["by_type"]
        await coord.close_pool()

    asyncio.run(_run())
