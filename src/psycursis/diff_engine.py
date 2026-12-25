"""Named snapshot & screenshot baseline store plus structural/SSIM diff engine."""

from __future__ import annotations

import base64
import json
import re
from pathlib import Path

from ._types import as_float
from .annotator import render_annotated_png
from .native_bridge import frame_diff_hotspots, ssim_diff
from .storage import atomic_write_json
from .vision import decode_png_to_rgb

_SAFE_NAME_RE = re.compile(r"[^a-zA-Z0-9._-]+")


def _safe_name(name: str) -> str:
    cleaned = _SAFE_NAME_RE.sub("_", str(name or "default").strip()).strip("._")
    return cleaned[:64] or "default"


class BaselineStore:
    """Atomic filesystem store for named snapshot and PNG screenshot baselines."""

    def __init__(self, base_dir: Path | None = None) -> None:
        self.base_dir = Path(base_dir) if base_dir is not None else (Path.home() / ".psycursis" / "baselines")

    def _snap_path(self, name: str) -> Path:
        return self.base_dir / f"snap_{_safe_name(name)}.json"

    def _shot_path(self, name: str) -> Path:
        return self.base_dir / f"shot_{_safe_name(name)}.png"

    def save_snapshot(self, name: str, elements: list[dict[str, object]], *, url: str = "") -> Path:
        path = self._snap_path(name)
        atomic_write_json(path, {"name": _safe_name(name), "url": url, "elements": elements})
        return path

    def load_snapshot(self, name: str) -> dict[str, object] | None:
        path = self._snap_path(name)
        if not path.is_file():
            return None
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else None
        except Exception:
            return None

    def save_screenshot(self, name: str, png_bytes: bytes) -> Path:
        self.base_dir.mkdir(parents=True, exist_ok=True)
        path = self._shot_path(name)
        tmp = path.with_suffix(".png.tmp")
        tmp.write_bytes(png_bytes)
        tmp.replace(path)
        return path

    def load_screenshot(self, name: str) -> bytes | None:
        path = self._shot_path(name)
        return path.read_bytes() if path.is_file() else None


def _elem_key(el: dict[str, object]) -> str:
    return str(el.get("testid") or el.get("css_path") or el.get("label") or el.get("ref") or "")


def diff_snapshots(
    baseline_elements: list[dict[str, object]],
    current_elements: list[dict[str, object]],
    *,
    move_threshold_px: float = 4.0,
) -> dict[str, object]:
    """Compare two element lists and report added, removed, moved, and relabeled nodes."""
    base_map: dict[str, dict[str, object]] = {}
    curr_map: dict[str, dict[str, object]] = {}
    for el in baseline_elements:
        if isinstance(el, dict):
            k = _elem_key(el)
            if k:
                base_map[k] = el
    for el in current_elements:
        if isinstance(el, dict):
            k = _elem_key(el)
            if k:
                curr_map[k] = el

    added = [curr_map[k] for k in curr_map if k not in base_map]
    removed = [base_map[k] for k in base_map if k not in curr_map]
    moved: list[dict[str, object]] = []
    label_changed: list[dict[str, object]] = []
    for k in curr_map:
        if k not in base_map:
            continue
        b, c = base_map[k], curr_map[k]
        dx = as_float(c.get("x") or 0) - as_float(b.get("x") or 0)
        dy = as_float(c.get("y") or 0) - as_float(b.get("y") or 0)
        if abs(dx) > move_threshold_px or abs(dy) > move_threshold_px:
            moved.append({"key": k, "dx": round(dx, 1), "dy": round(dy, 1)})
        bl = str(b.get("label") or "").strip()
        cl = str(c.get("label") or "").strip()
        if bl != cl:
            label_changed.append({"key": k, "before": bl[:48], "after": cl[:48]})

    changed = bool(added or removed or moved or label_changed)
    return {
        "changed": changed,
        "added_count": len(added),
        "removed_count": len(removed),
        "moved_count": len(moved),
        "label_changed_count": len(label_changed),
        "added": [str(e.get("label") or e.get("ref") or "")[:48] for e in added[:20]],
        "removed": [str(e.get("label") or e.get("ref") or "")[:48] for e in removed[:20]],
        "moved": moved[:20],
        "label_changed": label_changed[:20],
    }


def diff_screenshots(
    baseline_png: bytes,
    current_png: bytes,
    *,
    threshold: float = 0.995,
    render_diff_png: bool = True,
) -> dict[str, object]:
    """Compute SSIM + hotspot boxes between two PNG screenshots and optionally render a diff overlay."""
    b_rgb, bw, bh = decode_png_to_rgb(baseline_png)
    c_rgb, cw, ch = decode_png_to_rgb(current_png)
    if (bw, bh) != (cw, ch):
        return {
            "changed": True,
            "reason": "dimension_mismatch",
            "baseline_size": [bw, bh],
            "current_size": [cw, ch],
            "ssim": 0.0,
            "hotspots": [],
        }
    ssim_res = ssim_diff(b_rgb, c_rgb, bw, bh)
    ssim = as_float(ssim_res.get("ssim", 1.0)) if isinstance(ssim_res, dict) else float(ssim_res)
    hs_res = frame_diff_hotspots(b_rgb, c_rgb, bw, bh, threshold=18, cell_size=32)
    raw_hs = hs_res.get("hotspots") if isinstance(hs_res, dict) else hs_res
    raw_hotspots = list(raw_hs) if isinstance(raw_hs, list) else []
    changed = ssim < float(threshold) or len(raw_hotspots) > 0
    out: dict[str, object] = {
        "changed": changed,
        "ssim": round(ssim, 5),
        "threshold": float(threshold),
        "hotspot_count": len(raw_hotspots),
        "hotspots": raw_hotspots[:24],
    }
    if render_diff_png and raw_hotspots:
        anns = [
            {
                "ref": f"d{i + 1}",
                "label": "DIFF",
                "reason": "changed region",
                "priority": min(1.0, float(hs.get("score", 0.6)) / 100.0 + 0.4),
                "destructive": True,
                "color": "#ef4444",
                "bounds": {
                    "x": float(hs.get("x", 0)),
                    "y": float(hs.get("y", 0)),
                    "width": float(hs.get("w") or hs.get("width") or 32),
                    "height": float(hs.get("h") or hs.get("height") or 32),
                },
            }
            for i, hs in enumerate(raw_hotspots[:12])
            if isinstance(hs, dict)
        ]
        if anns:
            out["diff_png_base64"] = base64.b64encode(
                render_annotated_png(current_png, anns, show_legend=False)
            ).decode("ascii")
    return out
