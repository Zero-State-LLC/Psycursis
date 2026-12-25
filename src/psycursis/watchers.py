"""v7.0 System-0 ROI visual watchers emitting EventBus alerts on thresholded frame deltas."""

from __future__ import annotations

import time
import uuid

from ._types import as_float, as_int
from .native_bridge import roi_delta


class VisionWatcherManager:
    """Tracks named visual ROI watchers across consecutive RGB frames."""

    def __init__(self) -> None:
        self._watchers: dict[str, dict[str, object]] = {}
        self._alerts: list[dict[str, object]] = []

    def start(
        self,
        name: str | None = None,
        *,
        cursor_id: str | None = None,
        roi: tuple[int, int, int, int] | list[int] | None = None,
        threshold: float = 0.08,
        mode: str = "roi_delta",
        auto_poll: bool = False,
        interval_ms: int = 500,
    ) -> dict[str, object]:
        wid = str(name or f"watch-{uuid.uuid4().hex[:6]}").strip()
        roi_vals = [int(v) for v in roi] if roi and len(roi) == 4 else None
        entry: dict[str, object] = {
            "id": wid,
            "cursor_id": cursor_id,
            "roi": roi_vals,
            "threshold": max(0.001, min(1.0, float(threshold))),
            "mode": str(mode or "roi_delta"),
            "auto_poll": bool(auto_poll),
            "interval_ms": max(50, int(interval_ms)),
            "active": True,
            "checks": 0,
            "triggers": 0,
            "last_delta": 0.0,
            "last_changed_ratio": 0.0,
            "last_triggered_at": None,
            "created_at": time.time(),
            "_baseline": None,
        }
        self._watchers[wid] = entry
        return self._public(entry)

    def stop(self, watcher_id: str | None = None) -> dict[str, object]:
        if watcher_id:
            entry = self._watchers.get(watcher_id)
            if entry is None:
                return {"ok": False, "error": f"Unknown watcher: {watcher_id}"}
            entry["active"] = False
            entry["_baseline"] = None
            return {"ok": True, "watcher": self._public(entry)}
        for entry in self._watchers.values():
            entry["active"] = False
            entry["_baseline"] = None
        return {"ok": True, "stopped": len(self._watchers)}

    def feed_frame(
        self,
        watcher_id: str,
        rgb: bytes,
        width: int,
        height: int,
    ) -> dict[str, object]:
        entry = self._watchers.get(watcher_id)
        if entry is None:
            raise KeyError(f"Unknown watcher: {watcher_id!r}")
        if not entry["active"]:
            return {"watcher_id": watcher_id, "triggered": False, "active": False}

        prev = entry["_baseline"]
        if not isinstance(prev, tuple) or len(prev) != 3 or prev[1] != width or prev[2] != height:
            entry["_baseline"] = (bytes(rgb), width, height)
            return {"watcher_id": watcher_id, "triggered": False, "baseline_set": True, "width": width, "height": height}

        raw_roi = entry["roi"]
        if isinstance(raw_roi, list) and len(raw_roi) == 4:
            rx, ry, rw, rh = (as_int(v) for v in raw_roi)
        else:
            rx, ry, rw, rh = (0, 0, width, height)
        res = roi_delta(prev[0], rgb, width, height, rx, ry, rw, rh)
        entry["_baseline"] = (bytes(rgb), width, height)
        entry["checks"] = as_int(entry["checks"]) + 1
        mad = as_float(res["mad"])
        changed_ratio = as_float(res["changed_ratio"])
        thresh = as_float(entry["threshold"])
        entry["last_delta"] = mad
        entry["last_changed_ratio"] = changed_ratio
        triggered = mad >= thresh or changed_ratio >= thresh
        alert = None
        if triggered:
            entry["triggers"] = as_int(entry["triggers"]) + 1
            entry["last_triggered_at"] = time.time()
            alert = {
                "watcher_id": watcher_id,
                "cursor_id": entry["cursor_id"],
                "roi": [rx, ry, rw, rh],
                "mad": mad,
                "changed_ratio": changed_ratio,
                "threshold": thresh,
                "engine": res["engine"],
                "ts": entry["last_triggered_at"],
            }
            self._alerts.append(alert)
            if len(self._alerts) > 100:
                self._alerts = self._alerts[-100:]
        return {
            "watcher_id": watcher_id,
            "triggered": triggered,
            "mad": res["mad"],
            "changed_ratio": res["changed_ratio"],
            "engine": res["engine"],
            "alert": alert,
        }

    def snapshot(self) -> dict[str, object]:
        return {
            "count": len(self._watchers),
            "active_count": sum(1 for w in self._watchers.values() if w["active"]),
            "watchers": [self._public(w) for w in self._watchers.values()],
            "recent_alerts": list(self._alerts[-20:]),
        }

    @staticmethod
    def _public(entry: dict[str, object]) -> dict[str, object]:
        return {k: v for k, v in entry.items() if not k.startswith("_")}
