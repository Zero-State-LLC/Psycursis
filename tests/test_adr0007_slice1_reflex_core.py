"""Unit tests for ADR-0007 Slice 1B: native_reflex_ext, reflex_core, and visual_grounder."""

from __future__ import annotations

import base64
import json
import math
import zlib

import pytest

from psycursis.jev import JevClient
from psycursis.native_reflex_ext import (
    adaptive_path_sample,
    loop_ring_check,
    optical_noise_mask,
    reflex_rust_status,
    roi_verify_stage1,
    tile_dhash_grid,
)
from psycursis.reflex_core import (
    AdaptivePathEvent,
    AppliedOutcome,
    Atomic,
    Checked,
    ConformalSettleOracle,
    FrameToken,
    LockedOutcome,
    NoGuard,
    OpticalFlowNoiseMasker,
    PerceptualLoopRing,
    Rect,
    RegionGuard,
    StaleOutcome,
    TargetLostOutcome,
    WholeTargetGuard,
    evaluate_input_guard,
    interpolate_data_only,
    parse_reflex_script,
    parse_reflex_step,
    quantize_box,
    sample_adaptive_path,
)
from psycursis.visual_grounder import (
    LOCATE_BOXES_GBNF,
    VERIFY_VISUAL_GBNF,
    BurstStep,
    BurstStopStatus,
    ConformalDualAxisGate,
    DirectPoint,
    ExtractSpansResult,
    InMemoryVisualGrounder,
    JevTriageGrounder,
    LlamaCppGrammarGrounder,
    LocateBox,
    LocateBoxes,
    LocateBoxResult,
    OnnxGuiActorGrounder,
    ReadText,
    ReadTextResult,
    ReflexBudget,
    ReflexBurstExecutor,
    RepeatSpec,
    SelectChoice,
    SelectChoiceResult,
    VerifyVisual,
    VerifyVisualResult,
    compute_foveated_zoom_crop,
    encode_rgb_png_capped,
    validate_grounder_url,
    verify_expect_ladder,
)


def _solid_rgb(w: int, h: int, r: int, g: int, b: int) -> bytes:
    return bytes((r, g, b)) * (w * h)


def _paint_rect(buf: bytes, w: int, h: int, x: int, y: int, rw: int, rh: int, r: int, g: int, b: int) -> bytes:
    arr = bytearray(buf)
    x0 = max(0, x)
    y0 = max(0, y)
    x1 = min(w, x + rw)
    y1 = min(h, y + rh)
    for py in range(y0, y1):
        row = py * w
        for px in range(x0, x1):
            idx = (row + px) * 3
            arr[idx] = r
            arr[idx + 1] = g
            arr[idx + 2] = b
    return bytes(arr)


def _gradient_rgb(w: int, h: int) -> bytes:
    arr = bytearray(w * h * 3)
    for y in range(h):
        for x in range(w):
            idx = (y * w + x) * 3
            arr[idx] = (x * 255) // max(1, w - 1)
            arr[idx + 1] = (y * 255) // max(1, h - 1)
            arr[idx + 2] = ((x + y) * 127) // max(1, w + h - 2)
    return bytes(arr)


# ---- native_reflex_ext tests ----


def test_reflex_status_reports_schema() -> None:
    st = reflex_rust_status()
    assert st["backend"] in {"rust_cdylib", "python_fallback"}
    assert isinstance(st["symbols"], list)
    assert isinstance(st["missing_symbols"], list)


def test_tile_dhash_grid_ignore_mask_and_gradient() -> None:
    w, h = 64, 64
    img = _gradient_rgb(w, h)
    # Cover top-left 8x8 tile completely (tile area 64, overlap 64 >= 32)
    hashes, mask, backend = tile_dhash_grid(img, w, h, ignore_rects=[(0.0, 0.0, 8.0, 8.0)], force_python=True)
    assert backend == "python_fallback"
    assert len(hashes) == 64
    assert (mask & 1) == 1
    assert (mask & 2) == 0

    # Partial overlap < 50% does not set mask bit
    _h2, mask2, _b2 = tile_dhash_grid(img, w, h, ignore_rects=[(0.0, 0.0, 3.0, 8.0)], force_python=True)
    assert (mask2 & 1) == 0

    # Reversed horizontal gradient gives non-zero dHash bits
    inv = bytearray(w * h * 3)
    for y in range(h):
        for x in range(w):
            idx = (y * w + x) * 3
            v = ((w - 1 - x) * 255) // (w - 1)
            inv[idx] = v
            inv[idx + 1] = v
            inv[idx + 2] = v
    inv_hashes, _im, _ib = tile_dhash_grid(bytes(inv), w, h, force_python=True)
    assert any(hval != 0 for hval in inv_hashes)

    # Check parity against Rust cdylib if loaded
    if reflex_rust_status()["available"]:
        r_hashes, r_mask, r_backend = tile_dhash_grid(img, w, h, ignore_rects=[(0.0, 0.0, 8.0, 8.0)])
        assert r_backend == "rust_cdylib"
        assert r_mask == mask
        assert r_hashes == hashes


def test_loop_ring_check_matching_and_masking() -> None:
    pre = [0] * 64
    post = [0] * 64
    cand_pre = [0] * 64
    cand_post = [0] * 64
    # Mutate tile 0 heavily in candidate, then mask tile 0 out
    cand_pre[0] = 0xFFFF_FFFF_FFFF_FFFF
    entries = [(pre, post, 42, (1, 2, 3, 4))]
    cand = (cand_pre, cand_post, 42, (1, 2, 3, 4))

    idx_masked, backend = loop_ring_check(entries, cand, ignore_mask=1, hamming_max=2, force_python=True)
    assert backend == "python_fallback"
    assert idx_masked == 0

    # Without masking tile 0, mean Hamming over 64 tiles is 1.0 <= 2 -> still matches
    idx_unmasked, _b = loop_ring_check(entries, cand, ignore_mask=0, hamming_max=0, force_python=True)
    assert idx_unmasked == -1

    # Different step_hash or qbox never matches
    idx_step, _b = loop_ring_check(entries, (pre, post, 99, (1, 2, 3, 4)), ignore_mask=0, hamming_max=2, force_python=True)
    assert idx_step == -1
    idx_box, _b = loop_ring_check(entries, (pre, post, 42, (1, 2, 3, 9)), ignore_mask=0, hamming_max=2, force_python=True)
    assert idx_box == -1

    # All tiles masked returns -1
    all_masked = (1 << 64) - 1
    idx_all, _b = loop_ring_check(entries, cand, ignore_mask=all_masked, hamming_max=64, force_python=True)
    assert idx_all == -1


def test_optical_noise_mask_localized_vs_global_shift() -> None:
    w, h = 64, 64
    base = _solid_rgb(w, h, 20, 20, 20)
    blink = _paint_rect(base, w, h, 0, 0, 8, 8, 220, 220, 220)

    # Fewer than 3 frames returns empty
    empty, _b = optical_noise_mask([base, blink], w, h, force_python=True)
    assert empty == []

    # 3 frames with localized blinking in tile (0, 0)
    rects, backend = optical_noise_mask([base, blink, base], w, h, min_active_ratio=0.60, force_python=True)
    assert backend == "python_fallback"
    assert rects == [(0.0, 0.0, 8.0, 8.0)]

    # Global scene shift in latest transition suppresses mask
    shifted = _solid_rgb(w, h, 180, 180, 180)
    suppressed, _b = optical_noise_mask([base, blink, base, shifted], w, h, min_active_ratio=0.50, force_python=True)
    assert suppressed == []


def test_roi_verify_stage1_identical_vs_edge_change() -> None:
    w, h = 32, 32
    base = _solid_rgb(w, h, 40, 40, 40)
    ssim0, mad0, edge0, backend = roi_verify_stage1(base, base, w, h, roi=(4.0, 4.0, 16.0, 16.0), force_python=True)
    assert backend == "python_fallback"
    assert ssim0 == pytest.approx(1.0)
    assert mad0 == pytest.approx(0.0)
    assert edge0 == pytest.approx(0.0)

    modified = _paint_rect(base, w, h, 8, 8, 8, 8, 250, 250, 250)
    ssim1, mad1, edge1, _b = roi_verify_stage1(base, modified, w, h, roi=(4.0, 4.0, 16.0, 16.0), force_python=True)
    assert ssim1 < 0.9
    assert mad1 > 10.0
    assert 0.0 < edge1 <= 1.0

    # Out-of-ROI change leaves ROI pristine
    ssim_out, mad_out, edge_out, _b = roi_verify_stage1(base, modified, w, h, roi=(20.0, 20.0, 10.0, 10.0), force_python=True)
    assert ssim_out == pytest.approx(1.0)
    assert mad_out == pytest.approx(0.0)
    assert edge_out == pytest.approx(0.0)


def test_adaptive_path_sample_styles_hz_and_bubble_deflection() -> None:
    pts = [(0.0, 0.0), (120.0, 0.0), (120.0, 120.0)]
    s_linear, backend = adaptive_path_sample(pts, refresh_hz=120.0, style="linear", force_python=True)
    assert backend == "python_fallback"
    assert len(s_linear) >= 4
    assert s_linear[0][0] == pytest.approx(0.0)
    assert s_linear[-1][1] == pytest.approx(120.0)
    assert s_linear[1][2] == pytest.approx(1000.0 / 120.0)

    # Hz clamp [30, 240]
    s_low, _b = adaptive_path_sample([(0.0, 0.0), (100.0, 0.0)], refresh_hz=10.0, style="min_jerk", force_python=True)
    assert s_low[1][2] == pytest.approx(1000.0 / 30.0)
    s_high, _b = adaptive_path_sample([(0.0, 0.0), (100.0, 0.0)], refresh_hz=999.0, style="min_jerk", force_python=True)
    assert s_high[1][2] == pytest.approx(1000.0 / 240.0)

    # Beltrami curves away from straight chord
    s_bel, _b = adaptive_path_sample([(0.0, 0.0), (100.0, 0.0)], refresh_hz=60.0, style="beltrami", force_python=True)
    assert any(abs(pt[1]) > 0.5 for pt in s_bel[1:-1])

    # Bubble deflection keeps interior points outside horizon_r = radius + 16.0
    bubble = (100.0, 0.0, 20.0, 1)
    s_def, _b = adaptive_path_sample(
        [(0.0, 0.0), (200.0, 0.0)],
        refresh_hz=60.0,
        style="min_jerk",
        bubbles=[bubble],
        force_python=True,
    )
    for x, y, _dt, _p in s_def[1:-1]:
        assert math.hypot(x - 100.0, y - 0.0) >= 35.9

    with pytest.raises(ValueError):
        adaptive_path_sample(pts, style="bogus", force_python=True)


# ---- reflex_core tests ----


def test_rect_and_input_guard_rebase_rules() -> None:
    r1 = Rect(0.0, 0.0, 100.0, 100.0)
    r2 = Rect(50.0, 50.0, 100.0, 100.0)
    assert r1.area() == 10000.0
    assert r1.intersection_area(r2) == 2500.0
    assert r1.intersects(r2) is True

    basis = FrameToken("tok1", 1, 1000, 1000, 60.0)
    latest = FrameToken("tok2", 2, 1000, 1000, 60.0)
    target = Rect(100.0, 100.0, 200.0, 100.0)
    noise_zone = Rect(900.0, 0.0, 100.0, 100.0)
    guard = RegionGuard(rects=(target,), ignore=(noise_zone,))

    # Rect >= 90% covered by ignore is dropped, off-target small change rebases cleanly
    off_target = Rect(500.0, 500.0, 200.0, 200.0)  # 4% of 1000x1000 < 35%, disjoint from target
    noisy = Rect(900.0, 0.0, 100.0, 105.0)  # 95.2% covered by noise_zone
    out = evaluate_input_guard(guard, basis, latest, [off_target, noisy], freshness=Checked(gap_us=120))
    assert isinstance(out, AppliedOutcome)
    assert out.rebased_to == latest
    assert out.dropped_noise_rects == 1
    assert out.off_target_area_ratio == pytest.approx(0.04)

    # Intersecting guarded rect triggers StaleOutcome
    hit = evaluate_input_guard(guard, basis, latest, [Rect(150.0, 150.0, 20.0, 20.0)])
    assert isinstance(hit, StaleOutcome)
    assert hit.reason == "guarded_region_changed"
    assert hit.intersecting_count == 1

    # Excess off-target area >= 35% triggers StaleOutcome
    huge = evaluate_input_guard(guard, basis, latest, [Rect(0.0, 300.0, 700.0, 600.0)])
    assert isinstance(huge, StaleOutcome)
    assert huge.reason == "excess_off_target_change"

    # Special outcomes
    assert isinstance(evaluate_input_guard(guard, basis, latest, [], target_lost=True), TargetLostOutcome)
    assert isinstance(evaluate_input_guard(guard, basis, latest, [], lock_holder="human"), LockedOutcome)
    assert isinstance(evaluate_input_guard(NoGuard(), basis, latest, [Rect(0, 0, 999, 999)], freshness=Atomic()), AppliedOutcome)
    assert isinstance(evaluate_input_guard(WholeTargetGuard(), basis, latest, [Rect(1, 1, 5, 5)]), StaleOutcome)


def test_perceptual_loop_ring_and_noise_masker_and_settle_oracle() -> None:
    w, h = 64, 64
    f0 = _solid_rgb(w, h, 10, 10, 10)
    f1 = _paint_rect(f0, w, h, 8, 8, 16, 16, 200, 50, 50)
    box = Rect(0.0, 0.0, 32.0, 32.0)
    assert quantize_box(Rect(17.0, 33.0, 48.0, 15.0)) == (1, 2, 3, 0)

    ring = PerceptualLoopRing(capacity=4, hamming_max=2, ssim_min=0.992)
    ring.record(f0, f1, w, h, "click", "submit", box, force_python=True)
    is_loop, idx, ssim, _b = ring.check_loop(f0, f1, w, h, "click", "submit", box, force_python=True)
    assert is_loop is True
    assert idx == 0
    assert ssim is not None and ssim >= 0.999

    f2 = _paint_rect(f0, w, h, 8, 8, 16, 16, 20, 220, 20)
    is_loop2, _idx2, _s2, _b2 = ring.check_loop(f0, f2, w, h, "click", "submit", box, force_python=True)
    assert is_loop2 is False

    masker = OpticalFlowNoiseMasker(min_frames=3, min_active_ratio=0.60)
    blink = _paint_rect(f0, w, h, 0, 0, 8, 8, 250, 250, 250)
    assert masker.push_frame(f0, w, h, force_python=True) == []
    assert masker.push_frame(blink, w, h, force_python=True) == []
    detected = masker.push_frame(f0, w, h, force_python=True)
    assert len(detected) == 1
    assert detected[0] == Rect(0.0, 0.0, 8.0, 8.0)

    oracle = ConformalSettleOracle(window=16, alpha=0.10, cold_prior_ms=120.0)
    assert oracle.predict_quiet_ms("app", "click") == 120.0
    for ms in (40.0, 50.0, 60.0, 45.0, 55.0, 65.0, 70.0, 42.0):
        oracle.observe("app", "click", ms)
    quiet = oracle.predict_quiet_ms("app", "click")
    assert 25.0 <= quiet <= 800.0
    assert oracle.should_short_circuit_no_effect([], 0.9999, 95.0, "app", "click") is True
    assert oracle.should_short_circuit_no_effect([], 0.9900, 95.0, "app", "click") is False
    assert oracle.should_short_circuit_no_effect([box], 0.9999, 95.0, "app", "click") is False

    ev = AdaptivePathEvent(points=((0.0, 0.0), (80.0, 0.0)), style="min_jerk", yield_deflect=True)
    samples, _pb = sample_adaptive_path(ev, refresh_hz=60.0, force_python=True)
    assert len(samples) >= 2


def test_ebnf_parser_and_data_only_templates() -> None:
    script = """
    # Login flow
    click "#login" expect "modal open"
    type "#user" "{{username}}" id u1 lane auth
    press "Enter" after u1 repeat 2
    """
    steps = parse_reflex_script(script)
    assert len(steps) == 3
    assert steps[0].verb == "click"
    assert steps[0].selector == "#login"
    assert steps[0].expect == "modal open"
    assert steps[1].step_id == "u1"
    assert steps[1].lane == "auth"
    assert steps[2].depends_on == ("u1",)
    assert steps[2].repeat == 2

    filled = interpolate_data_only(steps[1], {"username": "alice"})
    assert filled.value == "alice"

    expect_step = parse_reflex_step('click "#ok" expect "hello {{name}}"')
    assert interpolate_data_only(expect_step, {"name": "bob"}).expect == "hello bob"

    # Reject {{var}} in selector, key chord, URL, and script path
    with pytest.raises(ValueError):
        parse_reflex_step('click "{{sel}}"')
    with pytest.raises(ValueError):
        parse_reflex_step('type "{{sel}}" "val"')
    with pytest.raises(ValueError):
        parse_reflex_step('press "{{chord}}"')
    with pytest.raises(ValueError):
        parse_reflex_step('navigate "https://{{host}}/path"')
    with pytest.raises(ValueError):
        parse_reflex_step('script "flows/{{name}}.txt"')


# ---- visual_grounder tests ----


def test_png_encoder_caps_aspect_ratio_and_validates_ssrf() -> None:
    w, h = 400, 200
    img = _gradient_rgb(w, h)
    png, out_w, out_h = encode_rgb_png_capped(img, w, h, max_w=200, max_h=200)
    assert png.startswith(b"\x89PNG\r\n\x1a\n")
    assert (out_w, out_h) == (200, 100)
    # Basic sanity check that PNG carries IHDR and IEND
    assert b"IHDR" in png and b"IDAT" in png and b"IEND" in png
    assert len(zlib.decompress(png[png.index(b"IDAT") + 4 : png.index(b"IEND") - 8])) == out_h * (1 + out_w * 3)

    assert validate_grounder_url("http://127.0.0.1:8080") == "http://127.0.0.1:8080"
    with pytest.raises(ValueError):
        validate_grounder_url("http://example.com:8080")
    with pytest.raises(ValueError):
        validate_grounder_url("http://user:pass@127.0.0.1:8080")


def test_grounder_adapters_and_redaction() -> None:
    img = _solid_rgb(64, 64, 30, 60, 90)
    captured_payloads: list[dict[str, object]] = []

    def fake_llama(url: str, payload: dict[str, object], headers: dict[str, str], timeout: float) -> dict[str, object]:
        captured_payloads.append(payload)
        if "Locate" in str(payload.get("prompt", "")):
            return {
                "content": json.dumps(
                    {
                        "boxes": [
                            {
                                "query": "Save",
                                "x": 0.25,
                                "y": 0.5,
                                "w": 0.25,
                                "h": 0.125,
                                "found": 0.9,
                                "confidence": 0.85,
                                "evidence": "Bearer sk-secret1234567890abcdef",
                            },
                            {
                                "query": "Missing",
                                "x": 0.1,
                                "y": 0.1,
                                "w": 0.1,
                                "h": 0.1,
                                "found": 0.2,
                                "confidence": 0.2,
                                "evidence": "not visible",
                            },
                        ]
                    }
                )
            }
        return {"content": json.dumps({"passed": True, "score": 0.92, "confidence": 0.88, "evidence": "ok"})}

    assert "boxes" in LOCATE_BOXES_GBNF
    assert "passed" in VERIFY_VISUAL_GBNF
    llama = LlamaCppGrammarGrounder("http://127.0.0.1:8080", http_post=fake_llama)
    lres = llama.locate_boxes(LocateBoxes(("Save", "Missing"), img, 64, 64))
    assert len(lres.boxes) == 2
    assert lres.boxes[0].rect == Rect(16.0, 32.0, 16.0, 8.0)
    assert "[REDACTED]" in lres.boxes[0].evidence
    assert lres.boxes[1].rect is None  # forced None when found < 0.5
    assert captured_payloads[0]["cache_prompt"] is True
    img_data = captured_payloads[0]["image_data"]
    assert isinstance(img_data, list)
    first_img = img_data[0]
    assert isinstance(first_img, dict)
    raw_png = base64.b64decode(str(first_img["data"]))
    assert raw_png.startswith(b"\x89PNG\r\n\x1a\n")
    ver = llama.verify_visual(VerifyVisual("saved", img, 64, 64))
    assert ver.passed is True

    # ONNX GUI-Actor patch-grid decode
    def fake_actor(url: str, payload: dict[str, object], headers: dict[str, str], timeout: float) -> dict[str, object]:
        if url.endswith("/actor/locate"):
            grid = [0.0] * 16
            grid[5] = 0.95  # (px=1, py=1) in 4x4 grid
            return {"patch_grid": grid, "grid_w": 4, "grid_h": 4, "found": 1.0, "evidence": "peak"}
        return {"passed": True, "score": 0.9, "confidence": 0.9}

    actor = OnnxGuiActorGrounder("http://127.0.0.1:9090", http_post=fake_actor)
    ares = actor.locate_box(LocateBox("Icon", img, 64, 64))
    assert ares.rect == Rect(16.0, 16.0, 16.0, 16.0)
    assert actor.verify_visual(VerifyVisual("icon ok", img, 64, 64)).passed is True

    # JevTriageGrounder with heuristic JevClient and custom oracle
    jev_h = JevTriageGrounder(jev_client=JevClient(mode="heuristic"))
    sc = jev_h.select_choice(SelectChoice("click save button", ("save", "cancel"), img, 64, 64))
    assert sc.choice in {"save", "cancel"}
    jev_o = JevTriageGrounder(oracle=lambda p, c, s: {"choice": "true", "confidence": 0.91, "evidence": "ok"})
    assert jev_o.verify_visual(VerifyVisual("ok?", img, 64, 64)).passed is True


def test_conformal_dual_axis_gate_zoom_and_expect_ladder() -> None:
    gate = ConformalDualAxisGate(window=64, alpha=0.05, cold_prior=0.15)
    assert gate.nonconformity(1.0, 1.0) == pytest.approx(0.0)
    assert gate.nonconformity(0.0, 1.0) == pytest.approx(1.0)
    assert gate.route(0.95, 0.90) == "S1"
    assert gate.route(0.80, 0.70) == "S1_zoom"
    assert gate.route(0.40, 0.40) == "S2"

    for _ in range(25):
        gate.observe(0.98, 0.98, "g1", "1080p")
    qa, qz = gate.quantiles("g1", "1080p")
    assert qa < 0.05
    assert qz == pytest.approx(min(0.45, qa * 2.2))

    img = _gradient_rgb(100, 100)
    crop, crect, cw, ch = compute_foveated_zoom_crop(Rect(10.0, 10.0, 20.0, 20.0), img, 100, 100, pad_px=10)
    assert crect == Rect(0.0, 0.0, 40.0, 40.0)
    assert (cw, ch) == (40, 40)
    assert len(crop) == 40 * 40 * 3

    # 3-stage expect ladder
    base = _solid_rgb(32, 32, 10, 10, 10)
    changed = _paint_rect(base, 32, 32, 4, 4, 16, 16, 240, 240, 240)
    oracle = ConformalSettleOracle()
    res_a = verify_expect_ladder(
        "changed", base, base, 32, 32, settle_oracle=oracle, elapsed_ms=200.0, force_python=True
    )
    assert res_a["stage"] == "A"
    assert res_a["no_effect"] is True

    res_b = verify_expect_ladder("changed", base, changed, 32, 32, force_python=True)
    assert res_b["stage"] == "B"
    assert res_b["passed"] is True

    g = InMemoryVisualGrounder(
        verifications={"done": VerifyVisualResult(passed=True, score=0.95, confidence=0.95, grounder_id="mem")}
    )
    res_c = verify_expect_ladder("done", base, changed, 32, 32, grounder=g, force_python=True)
    assert res_c["stage"] == "C"
    assert res_c["passed"] is True


def test_burst_executor_dag_waves_batch_relay_and_loop_stop() -> None:
    w, h = 64, 64
    f0 = _solid_rgb(w, h, 0, 0, 0)
    frames = [
        _paint_rect(f0, w, h, i * 10, 0, 8, 8, 255, 255, 255) for i in range(1, 6)
    ]
    frame_idx = {"i": 0}

    def next_frame(step: BurstStep, it: int) -> bytes:
        idx = frame_idx["i"]
        frame_idx["i"] = min(len(frames) - 1, idx + 1)
        return frames[idx]

    grounder = InMemoryVisualGrounder(
        boxes={
            "A": LocateBoxResult("A", Rect(4.0, 4.0, 12.0, 12.0), 0.96, 0.95, grounder_id="in_memory"),
            "B": LocateBoxResult("B", Rect(24.0, 4.0, 12.0, 12.0), 0.96, 0.95, grounder_id="in_memory"),
            "C": LocateBoxResult("C", Rect(44.0, 4.0, 12.0, 12.0), 0.96, 0.95, grounder_id="in_memory"),
        },
        spans={
            "extract:s1": ExtractSpansResult(
                spans={"token": "sk-1234567890abcdef", "order_id": "ORD-42"},
                confidence=0.95,
                grounder_id="in_memory",
            )
        },
        verifications={
            "order visible": VerifyVisualResult(True, 0.98, 0.97, "ok", grounder_id="in_memory"),
        },
        choices={"pick": SelectChoiceResult("A", 0.9, grounder_id="in_memory")},
        texts={"default": ReadTextResult("hello", 0.9, grounder_id="in_memory")},
    )
    assert grounder.read_text(ReadText(f0, w, h)).text == "hello"

    fleet_calls: list[tuple[str, str]] = []
    exec_ = ReflexBurstExecutor(
        grounder,
        fleet_dispatch=lambda lane, step, fwd: (fleet_calls.append((lane, fwd.get("ref_order", ""))) or {"ok": True, "elapsed_ms": 40.0}),
    )

    steps = [
        BurstStep(
            id="s1",
            action="read",
            target="A",
            mutating=False,
            cursor_id="c1",
            extract_fields=("token", "order_id"),
            forward_to={"token": "ref_token", "order_id": "ref_order"},
        ),
        BurstStep(id="s2", action="click", target="B", mutating=True, cursor_id="c2"),
        BurstStep(
            id="s3",
            action="click",
            target=DirectPoint(10.0, 10.0),
            depends_on=("s1", "s2"),
            lane="worker-2",
            expect="order visible",
        ),
    ]
    res = exec_.execute_dag(steps, f0, w, h, budget=ReflexBudget(max_steps=10), post_frame_fn=next_frame)
    assert res.status == BurstStopStatus.COMPLETED
    assert res.waves == [["s1", "s2"], ["s3"]]
    assert res.forwarded_values["ref_order"] == "ORD-42"
    assert res.forwarded_values["ref_token"] == "[REDACTED]"
    assert fleet_calls == [("worker-2", "ORD-42")]
    # s1 (non-mutating) and s2 (mutating) batched into one locate_boxes call
    assert any(entry == "locate_boxes:2" for entry in grounder.call_log)
    assert res.clause_ledger["expect:s3"] is True

    # Loop detection stops burst
    loop_exec = ReflexBurstExecutor(
        InMemoryVisualGrounder(
            boxes={"X": LocateBoxResult("X", Rect(0.0, 0.0, 16.0, 16.0), 0.99, 0.99, grounder_id="in_memory")}
        )
    )
    loop_res = loop_exec.execute_dag(
        [BurstStep(id="lp", action="click", target="X", repeat=RepeatSpec(count=4))],
        f0,
        w,
        h,
        post_frame_fn=lambda _s, _i: f0,
    )
    assert loop_res.status == BurstStopStatus.LOOP_DETECTED
    assert loop_res.failed_step == "lp"

    # Cycle in DAG reports DAG_ERROR
    cyc = exec_.execute_dag(
        [
            BurstStep(id="a", action="click", target=DirectPoint(1, 1), depends_on=("b",)),
            BurstStep(id="b", action="click", target=DirectPoint(2, 2), depends_on=("a",)),
        ],
        f0,
        w,
        h,
    )
    assert cyc.status == BurstStopStatus.DAG_ERROR


def test_rust_vs_python_reflex_kernel_parity() -> None:
    st = reflex_rust_status()
    assert st["available"] is True
    assert st["backend"] == "rust_cdylib"

    w, h = 64, 64
    f0 = _gradient_rgb(w, h)
    f1 = _paint_rect(f0, w, h, 0, 0, 8, 8, 250, 20, 20)
    f2 = _paint_rect(f1, w, h, 12, 12, 20, 20, 10, 240, 10)

    # 1. tile_dhash_grid
    ig = [(0.0, 0.0, 8.0, 8.0)]
    ph, pm, pb = tile_dhash_grid(f1, w, h, ignore_rects=ig, force_python=True)
    rh, rm, rb = tile_dhash_grid(f1, w, h, ignore_rects=ig)
    assert (pb, rb) == ("python_fallback", "rust_cdylib")
    assert pm == rm
    assert ph == rh

    # 2. loop_ring_check
    entries = [(ph, ph, 7, (0, 0, 2, 2))]
    cand = (ph, ph, 7, (0, 0, 2, 2))
    pi, plb = loop_ring_check(entries, cand, ignore_mask=pm, hamming_max=2, force_python=True)
    ri, rlb = loop_ring_check(entries, cand, ignore_mask=rm, hamming_max=2)
    assert (plb, rlb) == ("python_fallback", "rust_cdylib")
    assert pi == ri == 0

    # 3. optical_noise_mask
    pr, pob = optical_noise_mask([f0, f1, f0], w, h, min_active_ratio=0.60, force_python=True)
    rr, rob = optical_noise_mask([f0, f1, f0], w, h, min_active_ratio=0.60)
    assert (pob, rob) == ("python_fallback", "rust_cdylib")
    assert pr == rr == [(0.0, 0.0, 8.0, 8.0)]

    # 4. roi_verify_stage1
    roi = (4.0, 4.0, 32.0, 32.0)
    ps, pmad, pe, pvb = roi_verify_stage1(f0, f2, w, h, roi=roi, force_python=True)
    rs, rmad, re_, rvb = roi_verify_stage1(f0, f2, w, h, roi=roi)
    assert (pvb, rvb) == ("python_fallback", "rust_cdylib")
    assert ps == pytest.approx(rs, abs=1e-6)
    assert pmad == pytest.approx(rmad, abs=1e-6)
    assert pe == pytest.approx(re_, abs=1e-6)

    # 5. adaptive_path_sample (all 3 styles + bubble)
    pts = [(0.0, 0.0), (100.0, 0.0), (100.0, 100.0)]
    bub = [(50.0, 0.0, 12.0, 1)]
    for style in ("min_jerk", "beltrami", "linear"):
        psamp, psb = adaptive_path_sample(pts, refresh_hz=120.0, style=style, bubbles=bub, force_python=True)
        rsamp, rsb = adaptive_path_sample(pts, refresh_hz=120.0, style=style, bubbles=bub)
        assert (psb, rsb) == ("python_fallback", "rust_cdylib")
        assert len(psamp) == len(rsamp)
        for p_pt, r_pt in zip(psamp, rsamp, strict=True):
            assert p_pt[0] == pytest.approx(r_pt[0], abs=1e-6)
            assert p_pt[1] == pytest.approx(r_pt[1], abs=1e-6)
            assert p_pt[2] == pytest.approx(r_pt[2], abs=1e-6)
            assert p_pt[3] == pytest.approx(r_pt[3], abs=1e-6)
