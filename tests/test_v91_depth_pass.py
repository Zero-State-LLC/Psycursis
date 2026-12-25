"""Verification suite for Psycursis v9.1.0 depth pass fixes and L2->L4 wiring."""

from __future__ import annotations

import asyncio
import json
import os
import stat
import subprocess
import urllib.error
from pathlib import Path
from typing import Any

from _http_helpers import http_request

from psycursis import __version__
from psycursis.action_cache import ActionCache
from psycursis.auth_profiles import AuthProfileStore
from psycursis.backends.cdp_extensions import SessionVault
from psycursis.backends.mock import MockMultiCursorBackend
from psycursis.coordinator import MultiCursorCoordinator
from psycursis.hitl_watch import CONTROL_REQUIRED_TOOLS, handle_hitl_telemetry
from psycursis.http_transport import StreamableHttpMcpServer
from psycursis.jev import JevClient, JevDecision
from psycursis.mcp_server import MultiCursorMcpServer
from psycursis.mesh import FleetMesh
from psycursis.overlay import load_overlay_runtime_js
from psycursis.policy import SecurityPolicy, redact_sensitive_data, redact_sensitive_text
from psycursis.smart_act import _compute_dom_sig, _compute_policy_version, execute_smart_act
from psycursis.storage import atomic_write_json
from psycursis.webmcp import WEBMCP_DISCOVER_JS, build_webmcp_call_js


def _req(
    url: str,
    method: str = "GET",
    body: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
    timeout: float = 5.0,
) -> tuple[int, dict[str, str], str]:
    try:
        return http_request(url, method, body, headers, timeout=timeout)
    except urllib.error.HTTPError as exc:
        return (
            exc.code,
            {k.lower(): v for k, v in exc.headers.items()},
            exc.read().decode("utf-8", errors="replace"),
        )


def test_version_is_9_1_0() -> None:
    assert __version__ == "9.1.0"


def test_watch_mesh_clearance_uses_list_nodes() -> None:
    async def _run() -> None:
        coord = MultiCursorCoordinator(MockMultiCursorBackend(latency_ms=0.0))
        await coord.init_pool(count=1)
        try:
            empty = await handle_hitl_telemetry(coord)
            assert empty["clearance"] == "PURE"

            assert isinstance(coord.mesh, FleetMesh)
            coord.mesh.register_node("node-1", "http://127.0.0.1:9999")
            with_node = await handle_hitl_telemetry(coord)
            assert with_node["clearance"] == "NET"

            # Plain mock fallback with `.nodes` attribute
            class _PlainMesh:
                nodes = {"mock-a": {}}

            coord.mesh = _PlainMesh()  # type: ignore[assignment]
            with_mock = await handle_hitl_telemetry(coord)
            assert with_mock["clearance"] == "NET"
        finally:
            await coord.close_pool()

    asyncio.run(_run())


def test_control_plane_tool_profile_gating() -> None:
    for route in ("approve-esc", "bubble", "command", "playbook", "webmcp", "act", "input", "pause", "resume", "pawl", "view"):
        assert route in CONTROL_REQUIRED_TOOLS

    async def _run() -> None:
        coord = MultiCursorCoordinator(MockMultiCursorBackend(latency_ms=0.0))
        await coord.init_pool(count=1)
        core_mcp = MultiCursorMcpServer(coord, tool_profile="core")
        srv = StreamableHttpMcpServer(core_mcp, host="127.0.0.1", port=0)
        host, port = await srv.start()
        base = f"http://{host}:{port}"
        try:
            for route in ("pause", "resume", "pawl", "view"):
                st, _h, body = await asyncio.to_thread(_req, f"{base}/control/{route}", "POST", {})
                assert st == 403, f"Expected 403 for POST /control/{route} under core profile, got {st}: {body}"
                assert "Forbidden" in body

            # Verify `input` is also gated when its required tool is absent
            orig = core_mcp._tools
            core_mcp._tools = [t for t in orig if t.get("name") != CONTROL_REQUIRED_TOOLS["input"]]
            try:
                st, _h, body = await asyncio.to_thread(_req, f"{base}/control/input", "POST", {"kind": "move", "x": 10, "y": 10})
                assert st == 403, f"Expected 403 for gated /control/input, got {st}: {body}"
            finally:
                core_mcp._tools = orig
        finally:
            await srv.stop()
            await coord.close_pool()

    asyncio.run(_run())


def test_atomic_0600_storage_vault_and_auth_profiles(tmp_path: Path) -> None:
    target = tmp_path / "secret.json"
    atomic_write_json(target, {"ok": True}, mode=0o600)
    if os.name != "nt":
        assert stat.S_IMODE(target.stat().st_mode) == 0o600

    vault_path = tmp_path / "sessions.json"
    vault = SessionVault(vault_path)
    vault.save("s1", cookies=[{"name": "auth_token", "value": "tok-abc"}], redact=True)
    if os.name != "nt":
        assert stat.S_IMODE(vault_path.stat().st_mode) == 0o600
    loaded = vault.load("s1")
    assert loaded is not None
    assert loaded["cookies"][0]["value"] == "REDACTED"

    auth_dir = tmp_path / "auth_profiles"
    store = AuthProfileStore(base_dir=auth_dir)
    res = store.save_profile("work", {"origin": "https://app.test", "cookies": [{"name": "sid", "value": "123"}]})
    assert res["ok"] is True
    key_file = auth_dir / ".key"
    profile_file = auth_dir / "work.enc.json"
    if os.name != "nt":
        assert stat.S_IMODE(key_file.stat().st_mode) == 0o600
        assert stat.S_IMODE(profile_file.stat().st_mode) == 0o600
    assert key_file.is_file()
    assert profile_file.is_file()


def test_cdp_session_vault_live_default_and_origin_restore(tmp_path: Path) -> None:
    class _FakeVaultCdp:
        mode = "pointer"

        def __init__(self) -> None:
            self.cdp_url = "http://127.0.0.1:9222"
            self.cookies_set: list[dict[str, Any]] = []
            self.evals: list[str] = []

        def is_available(self) -> bool:
            return True

        async def close(self) -> None:
            return None

        async def get_all_cookies(self) -> list[dict[str, Any]]:
            return [{"name": "auth_token", "value": "live-jwt-value"}]

        async def set_cookies(self, cookies: list[dict[str, Any]]) -> dict[str, Any]:
            self.cookies_set.extend(cookies)
            return {"ok": True, "set_count": len(cookies)}

        async def send(self, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
            if method == "Runtime.evaluate" and isinstance(params, dict):
                self.evals.append(str(params.get("expression") or ""))
                return {"result": {"value": 3}}
            return {}

    async def _run() -> None:
        coord = MultiCursorCoordinator(MockMultiCursorBackend(latency_ms=0.0))
        coord.session_vault = SessionVault(tmp_path / "live_vault.json")
        fake_cdp = _FakeVaultCdp()
        coord.cdp_backend = fake_cdp  # type: ignore[assignment]
        await coord.init_pool(count=1)
        try:
            # Default redact=False preserves live cookie value on disk (protected by 0o600)
            saved = await coord.cdp_session_vault(
                action="save",
                name="live",
                cookies=[{"name": "auth_token", "value": "real-token"}],
                origins={
                    "https://app.test": {
                        "localStorage": {"theme": "night", "jwt": "abc"},
                        "sessionStorage": {"tab": "main"},
                    }
                },
            )
            assert saved["redacted"] is False
            raw_entry = coord.session_vault.load("live")
            assert raw_entry is not None
            assert raw_entry["cookies"][0]["value"] == "real-token"

            # Explicit redact=True still redacts
            saved_red = await coord.cdp_session_vault(
                action="save",
                name="redacted",
                cookies=[{"name": "auth_token", "value": "real-token"}],
                redact=True,
            )
            assert saved_red["redacted"] is True
            red_entry = coord.session_vault.load("redacted")
            assert red_entry is not None
            assert red_entry["cookies"][0]["value"] == "REDACTED"

            # Load restores cookies and origins via Runtime.evaluate
            loaded = await coord.cdp_session_vault(action="load", name="live")
            assert loaded["ok"] is True
            assert loaded["cookies_applied"] == 1
            assert loaded["origins_loaded"] == 1
            assert loaded["origins_applied"] == 3
            assert len(fake_cdp.evals) == 1
            assert "localStorage.setItem" in fake_cdp.evals[0]
            assert "sessionStorage.setItem" in fake_cdp.evals[0]
            assert "https://app.test" in fake_cdp.evals[0]
        finally:
            await coord.close_pool()

    asyncio.run(_run())


def test_policy_redacts_aws_slack_jwt_and_cookies() -> None:
    aws_key = "AKIA1234567890ABCDEF"
    slack_tok = "xoxb-1234567890-abcdef"
    jwt_tok = "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.dozjgNryP4J3jVmNHl0w5N_XgL0n3I9PlFUP0THsR8U"

    redacted = redact_sensitive_text(f"aws={aws_key} slack={slack_tok} jwt={jwt_tok}")
    assert aws_key not in redacted
    assert slack_tok not in redacted
    assert jwt_tok not in redacted
    assert redacted.count("[REDACTED]") == 3

    data = redact_sensitive_data(
        {
            "Cookie": "sid=supersecret",
            "set-cookie": "auth=xyz; HttpOnly",
            "safe": "hello",
            "nested": {"note": f"key {aws_key}"},
        }
    )
    assert data["Cookie"] == "[REDACTED]"
    assert data["set-cookie"] == "[REDACTED]"
    assert data["safe"] == "hello"
    assert aws_key not in data["nested"]["note"]


def test_smart_act_ramp_cache_and_rolling_calibration(tmp_path: Path) -> None:
    class _SmartCoord:
        def __init__(self, policy: SecurityPolicy, elements: list[dict[str, Any]], *, click_ok: bool = True) -> None:
            self.policy = policy
            self.elements = elements
            self.click_ok = click_ok
            self.slots = {"c1": object()}
            self._cal_residuals: list[float] = []
            self.transfer_status = "OK"
            self.conformal_action = "UNKNOWN"
            self.calls = 0

        def _require_cdp(self, cid: str | None) -> tuple[Any, Any]:
            return self.slots["c1"], None

        async def cdp_snapshot(self, cursor_id: str | None = None) -> dict[str, Any]:
            return {"url": "https://app.test/checkout", "elements": self.elements}

        async def click(self, cursor_id: str | None = None, x: float = 0.0, y: float = 0.0, ref: str | None = None) -> dict[str, Any]:
            self.calls += 1
            return {"ok": self.click_ok}

    async def _run() -> None:
        cache = ActionCache(tmp_path / "acache.json")
        el_v1 = [{"ref": "e1", "tag": "button", "role": "button", "label": "Open dashboard", "css_path": "#dash", "testid": "dash-btn", "x": 100, "y": 200}]
        el_v2 = [{"ref": "e1", "tag": "button", "role": "button", "label": "Open dashboard", "css_path": "#dash-v2", "testid": "dash-v2", "x": 100, "y": 200}, {"ref": "e2", "tag": "a", "role": "link", "label": "Back", "css_path": "#back", "x": 20, "y": 20}]
        assert _compute_dom_sig(el_v1) != _compute_dom_sig(el_v2)

        pol_v1 = SecurityPolicy(block_destructive=False)
        pol_v2 = SecurityPolicy(block_destructive=True)
        assert _compute_policy_version(pol_v1) != _compute_policy_version(pol_v2)

        coord = _SmartCoord(pol_v1, el_v1)
        r1 = await execute_smart_act(coord, "c1", "click Open dashboard", cache=cache)
        assert r1["ok"] is True
        assert r1["cache_hit"] is False

        # Matching DOM + policy -> qualified cache hit
        r2 = await execute_smart_act(coord, "c1", "click Open dashboard", cache=cache)
        assert r2["ok"] is True
        assert r2["cache_hit"] is True

        # Different DOM signature (same policy) -> RAMP guard rejects stale boost & auto-heals selector
        coord.elements = el_v2
        r3 = await execute_smart_act(coord, "c1", "click Open dashboard", cache=cache)
        assert r3["ok"] is True
        assert r3["cache_hit"] is False
        assert r3["healed"] is True

        # Different policy_version -> RAMP guard rejects cached entry without healing across policies
        coord.policy = pol_v2
        r4 = await execute_smart_act(coord, "c1", "click Open dashboard", cache=cache)
        assert r4["ok"] is True
        assert r4["cache_hit"] is False
        assert r4["healed"] is False

        # Failed action must not poison cache
        fail_cache = ActionCache(tmp_path / "fail_acache.json")
        fail_coord = _SmartCoord(pol_v1, el_v1, click_ok=False)
        rf = await execute_smart_act(fail_coord, "c1", "click Open dashboard", cache=fail_cache)
        assert rf["ok"] is False
        assert fail_cache.stats()["entries"] == 0

    asyncio.run(_run())


def test_swarm_step_live_calibration_bootstrap_ci_and_trueing_directive() -> None:
    class _DirectiveCdp:
        mode = "pointer"

        def __init__(self) -> None:
            self.cdp_url = "http://127.0.0.1:9222"
            self.evals: list[str] = []
            self._ref_cache: dict[str, Any] = {"e1": {"x": 150.0, "y": 240.0}}

        async def resolve_ref(self, ref: str) -> tuple[float, float]:
            return (150.0, 240.0)

        async def click(self, slot: Any, x: float, y: float, button: str = "left", clicks: int = 1) -> dict[str, Any]:
            slot.x, slot.y = x, y
            return {"ok": True}

        def is_available(self) -> bool:
            return True

        async def close(self) -> None:
            return None

        def _pointer_id(self, slot: Any) -> int:
            return 7

        async def snapshot_dom(self, max_elements: int = 120, ttl_ms: int = 0) -> dict[str, Any]:
            return {
                "url": "https://app.test",
                "title": "Test",
                "elements": [
                    {"ref": "e1", "tag": "button", "role": "button", "label": "Save", "x": 150.0, "y": 240.0, "bounds": {"x": 120, "y": 220, "width": 60, "height": 40}}
                ],
            }

        async def extract(self, mode: str = "text", max_chars: int = 600) -> dict[str, Any]:
            return {"text": "Save button"}

        async def show_candidates(self, slot: Any, cands: list[dict[str, Any]]) -> None:
            return None

        async def set_cursor_meta(self, slot: Any, meta: dict[str, Any]) -> None:
            return None

        async def update_hud(self, stats: dict[str, Any]) -> None:
            return None

        async def _eval_runtime(self, js_expr: str) -> dict[str, Any]:
            self.evals.append(js_expr)
            return {"result": {"value": {"ok": True}}}

    class _MockJev(JevClient):
        def __init__(self) -> None:
            super().__init__()
            self.escalate_reason: str | None = None

        async def decide_action(self, **kwargs: Any) -> JevDecision:
            actions = kwargs["actions"]
            chosen_id = actions[0].action_id if actions else "done"
            probs = {a.action_id: (0.85 if i == 0 else 0.15) for i, a in enumerate(actions)}
            esc = self.escalate_reason is not None
            return JevDecision(
                chosen_id=chosen_id,
                probabilities=probs,
                confidence=0.32 if esc else 0.85,
                latency_ms=12.5,
                provider="mock",
                escalated=esc,
                escalation_reason=self.escalate_reason,
            )

    async def _run() -> None:
        coord = MultiCursorCoordinator(MockMultiCursorBackend(latency_ms=0.0))
        fake_cdp = _DirectiveCdp()
        coord.cdp_backend = fake_cdp  # type: ignore[assignment]
        mock_jev = _MockJev()
        coord.jev_client = mock_jev
        await coord.init_pool(count=1)
        try:
            # Run 4 healthy steps -> fills rolling residuals and computes bootstrap CI
            for idx in range(4):
                await coord.swarm_step(goals=[{"goal": "save"}], step_index=idx)
            assert len(coord._cal_residuals) == 4
            assert isinstance(coord.bootstrap_ci, dict)
            assert {"mean_diff", "lo", "hi", "n"} <= set(coord.bootstrap_ci.keys())
            assert coord.transfer_status == "OK"

            # Trigger drift escalation at step_index=5 -> real dx, dy, tooth=5 + applyDirective JS
            coord.slots["c1"].x = 10.0
            coord.slots["c1"].y = 20.0
            mock_jev.escalate_reason = "Element drifted off target"
            await coord.swarm_step(goals=[{"goal": "save"}], step_index=5)
            trueing_events = [e for e in coord.event_bus.recent(20) if e.get("type") == "trueing"]
            assert trueing_events
            directive = trueing_events[-1]["data"]["directive"]
            assert directive["kind"] == "trueing_arc"
            assert directive["dx"] == 140.0
            assert directive["dy"] == 220.0
            assert coord.transfer_status == "DOM_DRIFT"
            assert any("window.__psycursis.applyDirective(" in expr for expr in fake_cdp.evals)

            # Trigger occlusion escalation -> interference_mode becomes SPATIAL
            mock_jev.escalate_reason = "Target occluded by banner"
            await coord.swarm_step(goals=[{"goal": "save"}], step_index=6)
            assert coord.interference_mode == "SPATIAL"
            last_dir = [e for e in coord.event_bus.recent(20) if e.get("type") == "trueing"][-1]["data"]["directive"]
            assert last_dir["kind"] == "focus_lens_peel"

            # Trigger ratchet escalation -> tooth matches step_index (not hardcoded 12)
            mock_jev.escalate_reason = "Low confidence threshold"
            await coord.swarm_step(goals=[{"goal": "save"}], step_index=7)
            ratchet_dir = [e for e in coord.event_bus.recent(20) if e.get("type") == "trueing"][-1]["data"]["directive"]
            assert ratchet_dir["kind"] == "engage_pawl_catch"
            assert ratchet_dir["tooth"] == 7
        finally:
            await coord.close_pool()

    asyncio.run(_run())


def test_overlay_directive_and_shadow_dom_js_contracts() -> None:
    js = load_overlay_runtime_js()
    assert len(js.encode("utf-8")) <= 211_403
    assert "innerHTML" not in js
    assert "outerHTML" not in js
    assert "insertAdjacentHTML" not in js
    assert "document.write" not in js
    assert "applyDirective(" in js
    for kind in (
        "focus_lens_peel",
        "trueing_arc",
        "sightline_denied",
        "engage_pawl_catch",
        "yield_and_dim",
    ):
        assert kind in js

    # extract() traverses open shadow roots via collectRoots
    extract_idx = js.index("extract(mode = 'text'")
    extract_body = js[extract_idx : extract_idx + 2200]
    assert "collectRoots(document, 0, 0, roots)" in extract_body
    assert "r.nodeType === 11" in extract_body

    # WebMCP discovery and invocation traverse open shadow roots
    assert "el.shadowRoot" in WEBMCP_DISCOVER_JS
    call_js = build_webmcp_call_js("search_docs", {"q": "hello"})
    assert "el.shadowRoot" in call_js

    # Optional Node syntax validation via stdin (avoids ARG_MAX limits)
    script = f"new Function({json.dumps(js)}); new Function({json.dumps(WEBMCP_DISCOVER_JS)}); new Function({json.dumps(call_js)});"
    try:
        proc = subprocess.run(
            ["node", "-"],
            input=script,
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
    except FileNotFoundError:
        return
    assert proc.returncode == 0, f"JS syntax error: {proc.stderr}"
