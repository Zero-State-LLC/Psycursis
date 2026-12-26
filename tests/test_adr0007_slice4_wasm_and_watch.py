"""Tests for ADR-0007 Slice 4A/4B: Fuel-metered WASM cartridge VM, AG-UI reflex events, and Swarmsight /watch."""

from __future__ import annotations

import hashlib
import struct

from psycursis.ag_ui import (
    format_ag_ui_sse,
    make_reflex_cartridge_trace_event,
    make_reflex_distilled_event,
    make_reflex_grounding_event,
    make_reflex_noise_mask_event,
    make_reflex_sovereignty_event,
    parse_ag_ui_sse_lines,
    translate_bus_event_to_ag_ui,
)
from psycursis.native_reflex_ext import WASM_MAX_BINARY_BYTES, wasm_rust_status
from psycursis.reflex_vm import WasmCartridgeVm
from psycursis.watch_script import WATCH_JS
from psycursis.watch_styles import WATCH_CSS
from psycursis.watch_ui import build_watch_html


def _uleb(val: int) -> bytes:
    out = bytearray()
    while True:
        b = val & 0x7F
        val >>= 7
        if val:
            out.append(b | 0x80)
        else:
            out.append(b)
            return bytes(out)


def _sec(sec_id: int, payload: bytes) -> bytes:
    return bytes([sec_id]) + _uleb(len(payload)) + payload


def _str_enc(s: str) -> bytes:
    b = s.encode("utf-8")
    return _uleb(len(b)) + b


def _build_wasm(
    *,
    params: bytes,
    results: bytes,
    body: bytes,
    export_name: str = "run",
    imports: bytes = b"",
    memory_pages: int | None = None,
    extra_funcs: list[tuple[bytes, bytes, bytes]] | None = None,
) -> bytes:
    type_entries = [b"\x60" + _uleb(len(params)) + params + _uleb(len(results)) + results]
    func_idxs = [0]
    code_bodies = [body]
    for ep, er, eb in extra_funcs or []:
        type_entries.append(b"\x60" + _uleb(len(ep)) + ep + _uleb(len(er)) + er)
        func_idxs.append(len(type_entries) - 1)
        code_bodies.append(eb)

    out = bytearray(b"\x00asm\x01\x00\x00\x00")
    out += _sec(1, _uleb(len(type_entries)) + b"".join(type_entries))
    if imports:
        out += _sec(2, imports)
    out += _sec(3, _uleb(len(func_idxs)) + b"".join(_uleb(i) for i in func_idxs))
    if memory_pages is not None:
        out += _sec(5, _uleb(1) + b"\x00" + _uleb(memory_pages))
    out += _sec(7, _uleb(1) + _str_enc(export_name) + b"\x00\x00")
    encoded_bodies = []
    for cb in code_bodies:
        inner = b"\x00" + cb  # 0 local decls
        encoded_bodies.append(_uleb(len(inner)) + inner)
    out += _sec(10, _uleb(len(encoded_bodies)) + b"".join(encoded_bodies))
    return bytes(out)


# ---- Slice 4A: WASM Cartridge VM tests ----


def test_wasm_valid_add_and_receipt_digest() -> None:
    # (func (export "add") (param i64 i64) (result i64) local.get 0 local.get 1 i64.add end)
    wasm = _build_wasm(
        params=b"\x7e\x7e",
        results=b"\x7e",
        body=b"\x20\x00\x20\x01\x7c\x0b",
        export_name="add",
    )
    vm = WasmCartridgeVm()
    ok, err, digest, backend = vm.validate(wasm, force_python=True)
    assert ok is True
    assert err == ""
    assert backend == "python_fallback"
    assert digest == hashlib.sha256(wasm).hexdigest()

    res = vm.run_i64(wasm, "add", (19, 23), fuel_limit=100, force_python=True)
    assert res.ok is True
    assert res.value == 42
    assert res.fuel_used > 0
    assert res.sha256 == digest
    receipt = res.to_receipt()
    assert receipt["tier"] == "S0"
    assert receipt["runtime"] == "wasm"
    assert receipt["sha256"] == digest

    if wasm_rust_status()["available"]:
        rust_res = vm.run_i64(wasm, "add", (19, 23), fuel_limit=100)
        assert rust_res.backend == "rust_cdylib"
        assert rust_res.rc == res.rc
        assert rust_res.value == res.value
        assert rust_res.sha256 == res.sha256


def test_wasm_canonical_nan_and_security_caps() -> None:
    # 1. Canonical NaN from signaling/non-canonical f64.const
    non_canon_nan = struct.pack("<Q", 0x7FF8_0000_0000_1234)
    wasm_nan = _build_wasm(
        params=b"",
        results=b"\x7e",
        body=b"\x44" + non_canon_nan + b"\xbd\x0b",  # f64.const; i64.reinterpret_f64; end
        export_name="nan",
    )
    vm = WasmCartridgeVm()
    nan_res = vm.run_i64(wasm_nan, "nan", (), force_python=True)
    assert nan_res.ok is True
    assert nan_res.value == 0x7FF8_0000_0000_0000

    # 2. WASI import rejection (-3)
    wasi_imp = _uleb(1) + _str_enc("wasi_snapshot_preview1") + _str_enc("fd_write") + b"\x00\x00"
    wasm_wasi = _build_wasm(params=b"", results=b"\x7e", body=b"\x42\x00\x0b", imports=wasi_imp)
    wasi_res = vm.run_i64(wasm_wasi, "run", (), force_python=True)
    assert wasi_res.rc == -3
    assert wasi_res.error_code == "import_rejected"

    # 3. Fuel exhaustion (-4)
    wasm_fuel = _build_wasm(params=b"\x7e\x7e", results=b"\x7e", body=b"\x20\x00\x20\x01\x7c\x0b")
    fuel_res = vm.run_i64(wasm_fuel, "run", (1, 2), fuel_limit=2, force_python=True)
    assert fuel_res.rc == -4
    assert fuel_res.error_code == "fuel_exhausted"

    # 4. Memory OOB (-5) and > 256 pages (-5)
    wasm_oob = _build_wasm(
        params=b"",
        results=b"\x7e",
        body=b"\x41\x00\x29\x03" + _uleb(70000) + b"\x0b",  # i32.const 0; i64.load offset=70000
        memory_pages=1,
    )
    oob_res = vm.run_i64(wasm_oob, "run", (), force_python=True)
    assert oob_res.rc == -5
    assert oob_res.error_code == "memory_oob"

    wasm_big_mem = _build_wasm(params=b"", results=b"\x7e", body=b"\x42\x00\x0b", memory_pages=300)
    big_mem_res = vm.run_i64(wasm_big_mem, "run", (), force_python=True)
    assert big_mem_res.rc == -5
    assert big_mem_res.error_code == "memory_oob"

    # 5. Stack overflow > 256 (-6)
    wasm_rec = _build_wasm(params=b"", results=b"\x7e", body=b"\x10\x00\x0b")  # infinite self-call
    rec_res = vm.run_i64(wasm_rec, "run", (), fuel_limit=100_000, force_python=True)
    assert rec_res.rc == -6
    assert rec_res.error_code == "stack_overflow"

    # 6. > 1 MiB binary rejected (-2)
    huge = b"\x00asm\x01\x00\x00\x00" + (b"\x00" * (WASM_MAX_BINARY_BYTES + 1))
    huge_res = vm.run_i64(huge, "run", (), force_python=True)
    assert huge_res.rc == -2
    assert huge_res.error_code == "validation_error"

    # 7. Missing export (-8)
    miss_res = vm.run_i64(wasm_fuel, "nope", (), force_python=True)
    assert miss_res.rc == -8
    assert miss_res.error_code == "export_missing"


# ---- Slice 4B: AG-UI 1.0 Reflex events tests ----


def test_ag_ui_reflex_custom_events_sse_and_redaction() -> None:
    secret = "sk-secret1234567890abcdef"
    ev_g = make_reflex_grounding_event("c1", f"find {secret}", {"x": 10, "y": 20, "w": 50, "h": 24}, "S1", 0.94, 0.91, 0.05, 12.34)
    ev_n = make_reflex_noise_mask_event("win-1", [{"x": 0, "y": 0, "w": 8, "h": 8}], auto_masked=True)
    ev_s = make_reflex_sovereignty_event(7, 2, 1, window_s=60.0)
    ev_t = make_reflex_cartridge_trace_event("wf_1", "wasm", 42, 1000, 3, "deadbeef" * 8)
    ev_d = make_reflex_distilled_event("wf_1", 2, ["query"], 0.92, "cafebabe" * 8)

    assert ev_g["type"] == "CUSTOM" and ev_g["name"] == "reflex.grounding"
    assert "[REDACTED]" in str(ev_g["value"]["query"])
    assert ev_n["name"] == "reflex.noise_mask"
    assert ev_s["name"] == "reflex.sovereignty"
    assert ev_s["value"]["local_sovereignty_ratio"] == 0.9
    assert ev_t["name"] == "reflex.cartridge_trace"
    assert ev_d["name"] == "reflex.distilled"

    for ev in (ev_g, ev_n, ev_s, ev_t, ev_d):
        wire = format_ag_ui_sse(ev).decode("utf-8")
        parsed = parse_ag_ui_sse_lines(wire.splitlines())
        assert len(parsed) == 1
        assert parsed[0]["name"] == ev["name"]

    # translate_bus_event_to_ag_ui supports all 5 event names
    for bus_type, expected_name in (
        ("reflex.grounding", "reflex.grounding"),
        ("reflex.noise_mask", "reflex.noise_mask"),
        ("reflex.sovereignty", "reflex.sovereignty"),
        ("reflex.cartridge_trace", "reflex.cartridge_trace"),
        ("reflex.distilled", "reflex.distilled"),
    ):
        translated = translate_bus_event_to_ag_ui({"type": bus_type, "data": {}}, thread_id="t1", run_id="r1")
        assert len(translated) == 1
        assert translated[0]["name"] == expected_name


# ---- Slice 4B: Swarmsight /watch Reflex Observatory tests ----


def test_watch_ui_reflex_observatory_security_and_deslop() -> None:
    html = build_watch_html(["c1", "c2"], auth_required=False)

    # All 5 AG-UI reflex handlers wired in watch JS
    for name in (
        "reflex.grounding",
        "reflex.noise_mask",
        "reflex.sovereignty",
        "reflex.cartridge_trace",
        "reflex.distilled",
    ):
        assert name in WATCH_JS

    # Aperture 0..3 gating markers & reduced motion
    assert 'id="panel-reflex"' in html
    assert 'data-reflex-level="1"' in html
    assert 'data-reflex-level="2"' in html
    assert 'data-reflex-level="3"' in html
    assert '[data-aperture="0"] .reflex-band { display: none; }' in WATCH_CSS
    assert "prefers-reduced-motion" in WATCH_CSS

    # Zero unsafe DOM sinks, zero external CDNs, zero forbidden labels
    for sink in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval(", "new Function"):
        assert sink not in WATCH_JS
    for cdn in ("cdn.jsdelivr.net", "unpkg.com", "fonts.googleapis.com", "cdnjs.cloudflare.com"):
        assert cdn not in html
    for forbidden in ("Mission Control", "Blood"):
        assert forbidden.lower() not in html.lower()
