"""Tests for CognitiveCascade and System1Oracle adapters."""

from __future__ import annotations

import ast
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from psycursis.cascade import (
    CascadeDecision,
    CognitiveCascade,
    InMemorySystem1Oracle,
    LocalOpenAiSystem1Oracle,
    System1Oracle,
)

REPO_ROOT = Path(__file__).resolve().parent.parent


def _ast_any_count(path: Path) -> int:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    count = 0
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and node.id == "Any":
            count += 1
        elif isinstance(node, ast.Attribute) and node.attr == "Any":
            count += 1
        elif isinstance(node, ast.alias) and node.name == "Any":
            count += 1
    return count


def test_cascade_module_has_zero_any() -> None:
    assert _ast_any_count(REPO_ROOT / "src" / "psycursis" / "cascade.py") == 0
    assert _ast_any_count(Path(__file__)) == 0


def test_cascade_s0_short_circuits_s1_and_s2() -> None:
    oracle = InMemorySystem1Oracle(
        default_response={"action": {"kind": "s1"}, "confidence": 0.99, "reason": "unused"}
    )
    assert isinstance(oracle, System1Oracle)

    def s0(ctx: dict[str, object]) -> dict[str, object] | None:
        return {"action": {"kind": "click", "target": ctx["target"]}, "confidence": 0.92, "reason": "reflex_hit"}

    cascade = CognitiveCascade(s0, system1_oracle=oracle, confidence_threshold=0.65)
    dec = cascade.decide({"target": "btn#ok"})
    assert isinstance(dec, CascadeDecision)
    assert dec.tier == "system0"
    assert dec.action == {"kind": "click", "target": "btn#ok"}
    assert dec.confidence == 0.92
    assert dec.reason == "reflex_hit"
    assert dec.latency_ms >= 0.0
    assert oracle.calls == []

    stats = cascade.stats()
    assert stats["counts"] == {"system0": 1, "system1": 0, "system2": 0}
    assert stats["local_sovereignty_ratio"] == 1.0


def test_cascade_escalation_order_and_ratio() -> None:
    oracle = InMemorySystem1Oracle(
        responses={
            "known": {"action": {"kind": "type", "text": "hi"}, "confidence": 0.80, "reason": "local_vlm"},
            "uncertain": {"action": {"kind": "guess"}, "confidence": 0.40, "reason": "low_conf"},
        }
    )

    def s0(ctx: dict[str, object]) -> dict[str, object] | None:
        key = ctx.get("state_sig")
        if key == "fast":
            return {"action": {"kind": "cached"}, "confidence": 0.70, "reason": "cache"}
        if key == "weak_s0":
            return {"action": {"kind": "stale"}, "confidence": 0.30, "reason": "weak"}
        return None

    cascade = CognitiveCascade(s0, system1_oracle=oracle, confidence_threshold=0.65)

    d0 = cascade.decide({"state_sig": "fast"})
    d1 = cascade.decide({"state_sig": "known"})
    d2_weak = cascade.decide({"state_sig": "weak_s0"})
    d2_unc = cascade.decide({"state_sig": "uncertain"})

    assert d0.tier == "system0"
    assert d1.tier == "system1"
    assert d1.action == {"kind": "type", "text": "hi"}
    assert d2_weak.tier == "system2"
    assert d2_weak.action is None
    assert d2_unc.tier == "system2"
    assert d2_unc.action is None

    stats = cascade.stats()
    assert stats["counts"] == {"system0": 1, "system1": 1, "system2": 2}
    assert stats["local_sovereignty_ratio"] == 0.5


def test_local_openai_oracle_security_and_loopback_http() -> None:
    for bad_url in ("http://api.openai.com", "http://example.com:8080/v1", "ftp://127.0.0.1:8000"):
        try:
            LocalOpenAiSystem1Oracle(bad_url)
        except ValueError:
            pass
        else:
            raise AssertionError(f"Expected ValueError for disallowed URL {bad_url}")

    # Private RFC1918 and https are permitted
    priv = LocalOpenAiSystem1Oracle("http://192.168.1.50:8080/v1")
    assert priv.model == "local-cua"
    https_oracle = LocalOpenAiSystem1Oracle("https://gpu.internal.example/v1")
    assert https_oracle.base_url.startswith("https://")
    explicit = LocalOpenAiSystem1Oracle("http://api.example.com", allow_remote_http=True)
    assert explicit.base_url == "http://api.example.com"

    received_paths: list[str] = []

    class _Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            length = int(self.headers.get("Content-Length", "0"))
            _ = self.rfile.read(length)
            received_paths.append(self.path)
            payload = {
                "choices": [
                    {
                        "message": {
                            "content": json.dumps(
                                {
                                    "action": {"kind": "click", "x": 12, "y": 34},
                                    "confidence": 0.88,
                                    "reason": "local_model",
                                }
                            )
                        }
                    }
                ]
            }
            data = json.dumps(payload).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, format: str, *args: object) -> None:
            return

    server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        oracle = LocalOpenAiSystem1Oracle(f"http://127.0.0.1:{port}", model="qwen-cua", timeout_s=3.0)
        res = oracle.propose({"intent": "submit"})
        assert received_paths == ["/v1/chat/completions"]
        assert res["action"] == {"kind": "click", "x": 12, "y": 34}
        assert res["confidence"] == 0.88
        assert res["reason"] == "local_model"
    finally:
        server.shutdown()
        server.server_close()
