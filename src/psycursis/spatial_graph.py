"""Unified Spatial Graph, Foveated Tiles, Wait-Settled Oracle, and Transactional Batching.

Zero external runtime dependencies, zero ``Any``, and Rust-first compute via
``psycursis.native_platform_ext`` (with automatic pure-Python fallback parity).
"""

from __future__ import annotations

import json
import math
import os
import re
import shutil
import subprocess
import sys
import threading
from collections import OrderedDict
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Protocol, runtime_checkable

from ._types import as_float, as_int
from .native_platform_ext import (
    RectTuple,
    foveated_plan_tiles,
    rgb_crop_and_downscale,
    settle_frame_eval,
    sha256_hex,
    spatial_hit_test,
    spatial_nearest,
)
from .vision import encode_rgb_png

_INTERACTIVE_ROLES = frozenset(
    {
        "button",
        "link",
        "a",
        "input",
        "textbox",
        "text",
        "email",
        "password",
        "search",
        "searchbox",
        "checkbox",
        "radio",
        "combobox",
        "select",
        "textarea",
        "tab",
        "slider",
        "menuitem",
        "switch",
        "spinbutton",
        "option",
        "toggle",
    }
)
_MAX_SNAPSHOT_HISTORY = 64
_VALID_ON_FAIL = frozenset({"rollback", "delta_snap", "abort"})


def spatial_ref(window_id: str, node_id: str) -> str:
    """Format a unified cross-surface element reference ``@w<window_id>:e<node_id>``."""
    return f"@w{window_id}:e{node_id}"


@dataclass(frozen=True)
class SpatialNode:
    """Normalized addressable element within a browser, Electron, or native desktop window."""

    ref: str
    window_id: str
    node_id: str
    app: str
    title: str
    role: str
    label: str
    bounds: tuple[float, float, float, float]
    z_order: int = 0
    source: str = "cdp"
    value: str = ""
    enabled: bool = True
    focused: bool = False

    def to_dict(self) -> dict[str, object]:
        """Serialize this node into a JSON-compatible dictionary."""
        return {
            "ref": self.ref,
            "window_id": self.window_id,
            "node_id": self.node_id,
            "app": self.app,
            "title": self.title,
            "role": self.role,
            "label": self.label,
            "bounds": [self.bounds[0], self.bounds[1], self.bounds[2], self.bounds[3]],
            "z_order": self.z_order,
            "source": self.source,
            "value": self.value,
            "enabled": self.enabled,
            "focused": self.focused,
        }


@runtime_checkable
class SpatialAdapter(Protocol):
    """Port yielding normalized window descriptors for ingestion into a ``SpatialGraph``."""

    source: str

    def collect_windows(self) -> list[dict[str, object]]:
        """Return window payloads with ``window_id``, ``app``, ``title``, ``source``, and ``nodes``."""
        ...


class InMemorySpatialAdapter:
    """Deterministic in-memory ``SpatialAdapter`` for tests and synthetic harnesses."""

    def __init__(self, source: str = "memory") -> None:
        self.source = source
        self._windows: dict[str, dict[str, object]] = {}

    def set_window(
        self,
        window_id: str,
        app: str,
        title: str,
        nodes: Sequence[SpatialNode | Mapping[str, object]],
        *,
        source: str | None = None,
    ) -> None:
        """Insert or replace a window entry in memory."""
        self._windows[window_id] = {
            "window_id": window_id,
            "app": app,
            "title": title,
            "source": source if source is not None else self.source,
            "nodes": list(nodes),
        }

    def remove_window(self, window_id: str) -> None:
        """Remove a window entry if present."""
        self._windows.pop(window_id, None)

    def collect_windows(self) -> list[dict[str, object]]:
        """Return shallow copies of registered windows in insertion order."""
        return [dict(win) for win in self._windows.values()]


class CdpWindowAdapter:
    """Concrete ``SpatialAdapter`` converting CDP snapshot dicts or element lists into ``SpatialNode``s."""

    def __init__(self, source: str = "cdp") -> None:
        self.source = source
        self._windows: dict[str, dict[str, object]] = {}

    def set_snapshot(
        self,
        snapshot: Mapping[str, object] | Sequence[Mapping[str, object]],
        *,
        window_id: str | None = None,
        app: str | None = None,
        title: str | None = None,
    ) -> str:
        """Register or replace a window derived from a CDP snapshot mapping or element list."""
        if isinstance(snapshot, Mapping):
            win_id = str(window_id or snapshot.get("window_id") or snapshot.get("tab_id") or "cdp-1")
            win_app = str(app or snapshot.get("app") or snapshot.get("url") or "chromium")
            win_title = str(title or snapshot.get("title") or win_id)
            raw_elems = snapshot.get("elements") or snapshot.get("nodes") or ()
            elems: Sequence[object] = (
                raw_elems if isinstance(raw_elems, Sequence) and not isinstance(raw_elems, (str, bytes)) else ()
            )
        else:
            win_id = str(window_id or "cdp-1")
            win_app = str(app or "chromium")
            win_title = str(title or win_id)
            elems = snapshot

        nodes: list[SpatialNode] = []
        for idx, raw in enumerate(elems):
            if not isinstance(raw, Mapping):
                continue
            node_id = str(raw.get("node_id") or raw.get("id") or raw.get("backendDOMNodeId") or f"n{idx + 1}")
            raw_bounds = raw.get("bounds") or raw.get("bbox")
            if raw_bounds is None:
                raw_bounds = (
                    as_float(raw.get("x", 0.0)),
                    as_float(raw.get("y", 0.0)),
                    as_float(raw.get("w", raw.get("width", 0.0))),
                    as_float(raw.get("h", raw.get("height", 0.0))),
                )
            bounds = _coerce_bounds(raw_bounds)
            nodes.append(
                SpatialNode(
                    ref=spatial_ref(win_id, node_id),
                    window_id=win_id,
                    node_id=node_id,
                    app=str(raw.get("app") or win_app),
                    title=str(raw.get("title") or win_title),
                    role=str(raw.get("role") or raw.get("tag") or "element"),
                    label=str(raw.get("label") or raw.get("text") or raw.get("name") or ""),
                    bounds=bounds,
                    z_order=as_int(raw.get("z_order", idx)),
                    source=str(raw.get("source") or self.source),
                    value=str(raw.get("value") or ""),
                    enabled=bool(raw.get("enabled", True)),
                    focused=bool(raw.get("focused", False)),
                )
            )
        self._windows[win_id] = {
            "window_id": win_id,
            "app": win_app,
            "title": win_title,
            "source": self.source,
            "nodes": nodes,
        }
        return win_id

    def remove_window(self, window_id: str) -> None:
        """Remove a registered CDP window snapshot if present."""
        self._windows.pop(window_id, None)

    def collect_windows(self) -> list[dict[str, object]]:
        """Return shallow copies of registered CDP windows in insertion order."""
        return [dict(win) for win in self._windows.values()]


class NativeAxProbe:
    """Honest pure-stdlib availability probe for OS native accessibility bridges."""

    def __init__(
        self,
        *,
        platform_name: str | None = None,
        which_fn: Callable[[str], str | None] | None = None,
        env: Mapping[str, str] | None = None,
        uia_available_fn: Callable[[], bool] | None = None,
    ) -> None:
        self._platform = platform_name if platform_name is not None else sys.platform
        self._which = which_fn if which_fn is not None else shutil.which
        self._env = env if env is not None else os.environ
        self._uia_available_fn = uia_available_fn

    def _probe_osascript(self) -> dict[str, object]:
        if self._platform != "darwin":
            return {"available": False, "binary": None, "reason": "not macOS"}
        binary = self._which("osascript")
        if not binary:
            return {"available": False, "binary": None, "reason": "osascript not found on PATH"}
        return {"available": True, "binary": binary, "reason": "osascript binary present"}

    def _probe_at_spi(self) -> dict[str, object]:
        if not self._platform.startswith("linux"):
            return {"available": False, "bus": None, "binary": None, "reason": "not Linux"}
        bus = self._env.get("AT_SPI_BUS_ADDRESS") or self._env.get("DBUS_SESSION_BUS_ADDRESS")
        binary = self._which("gdbus") or self._which("dbus-send")
        if not bus:
            return {
                "available": False,
                "bus": None,
                "binary": binary,
                "reason": "AT_SPI_BUS_ADDRESS and DBUS_SESSION_BUS_ADDRESS unset",
            }
        if not binary:
            return {
                "available": False,
                "bus": bus,
                "binary": None,
                "reason": "neither gdbus nor dbus-send found on PATH",
            }
        return {"available": True, "bus": bus, "binary": binary, "reason": "AT-SPI D-Bus endpoint reachable"}

    def _probe_uia(self) -> dict[str, object]:
        if self._platform != "win32":
            return {"available": False, "reason": "not Windows"}
        if self._uia_available_fn is not None:
            ok = bool(self._uia_available_fn())
            return {
                "available": ok,
                "reason": "Windows UIA runtime available" if ok else "Windows UIA runtime unavailable",
            }
        import ctypes

        has_windll = hasattr(ctypes, "windll")
        return {
            "available": has_windll,
            "reason": "ctypes.windll present" if has_windll else "ctypes.windll unavailable",
        }

    def probe(self) -> dict[str, object]:
        """Report honest availability for macOS ``osascript``, Linux ``at-spi``, and Windows ``uia``."""
        osascript = self._probe_osascript()
        at_spi = self._probe_at_spi()
        uia = self._probe_uia()
        available_backends: list[str] = []
        if osascript["available"] is True:
            available_backends.append("osascript")
        if at_spi["available"] is True:
            available_backends.append("at-spi")
        if uia["available"] is True:
            available_backends.append("uia")
        return {
            "platform": self._platform,
            "osascript": osascript,
            "at_spi": at_spi,
            "uia": uia,
            "available_backends": available_backends,
            "preferred": available_backends[0] if available_backends else None,
        }


AxCommandRunner = Callable[[Sequence[str]], tuple[int, str, str]]


def _default_ax_runner(cmd: Sequence[str]) -> tuple[int, str, str]:
    try:
        proc = subprocess.run(
            list(cmd),
            capture_output=True,
            text=True,
            timeout=5.0,
            check=False,
        )
        return proc.returncode, proc.stdout, proc.stderr
    except (OSError, subprocess.SubprocessError) as exc:
        return 127, "", str(exc)


def _parse_json_windows(raw_output: str, *, source: str) -> list[dict[str, object]]:
    """Parse JSON window list emitted by an OS accessibility bridge command."""
    text = raw_output.strip()
    if not text:
        return []
    try:
        decoded: object = json.loads(text)
    except json.JSONDecodeError:
        return []
    if isinstance(decoded, Mapping):
        raw_list: object = decoded.get("windows")
        if raw_list is None:
            return [dict(decoded)]
        if not isinstance(raw_list, Sequence) or isinstance(raw_list, (str, bytes)):
            return []
        items: Sequence[object] = raw_list
    elif isinstance(decoded, Sequence) and not isinstance(decoded, (str, bytes)):
        items = decoded
    else:
        return []
    windows: list[dict[str, object]] = []
    for idx, entry in enumerate(items):
        if not isinstance(entry, Mapping):
            continue
        win_id = str(entry.get("window_id") or entry.get("id") or f"{source}-{idx + 1}")
        win_app = str(entry.get("app") or entry.get("application") or source)
        win_title = str(entry.get("title") or entry.get("name") or win_app)
        raw_nodes = entry.get("nodes") or entry.get("elements") or []
        norm_nodes: list[SpatialNode] = []
        if isinstance(raw_nodes, Sequence) and not isinstance(raw_nodes, (str, bytes)):
            for n_idx, rn in enumerate(raw_nodes):
                if not isinstance(rn, Mapping):
                    continue
                node_id = str(rn.get("node_id") or rn.get("id") or f"e{n_idx + 1}")
                norm_nodes.append(
                    SpatialNode(
                        ref=spatial_ref(win_id, node_id),
                        window_id=win_id,
                        node_id=node_id,
                        app=win_app,
                        title=win_title,
                        role=str(rn.get("role") or "element"),
                        label=str(rn.get("label") or rn.get("name") or rn.get("title") or ""),
                        bounds=_coerce_bounds(rn.get("bounds") or rn.get("bbox") or (0.0, 0.0, 0.0, 0.0)),
                        z_order=as_int(rn.get("z_order", n_idx)),
                        source=source,
                        value=str(rn.get("value") or ""),
                        enabled=bool(rn.get("enabled", True)),
                        focused=bool(rn.get("focused", False)),
                    )
                )
        windows.append(
            {
                "window_id": win_id,
                "app": win_app,
                "title": win_title,
                "source": source,
                "nodes": norm_nodes,
            }
        )
    return windows


_GVARIANT_OBJ_RE = re.compile(r"\(\s*'([^']+)'\s*,\s*objectpath\s+'([^']+)'\s*\)")


def _parse_at_spi_gvariant_windows(raw_output: str, *, source: str) -> list[dict[str, object]]:
    """Parse ``gdbus`` GVariant ``GetChildren`` output into normalized window entries."""
    matches = _GVARIANT_OBJ_RE.findall(raw_output)
    if not matches:
        return []
    windows: list[dict[str, object]] = []
    for idx, (bus_name, obj_path) in enumerate(matches):
        tail = obj_path.rstrip("/").rsplit("/", 1)[-1] or str(idx + 1)
        win_id = f"{source}-{tail}"
        node = SpatialNode(
            ref=spatial_ref(win_id, "root"),
            window_id=win_id,
            node_id="root",
            app=bus_name,
            title=bus_name,
            role="window",
            label=bus_name,
            bounds=(0.0, 0.0, 0.0, 0.0),
            z_order=idx,
            source=source,
            value=obj_path,
        )
        windows.append(
            {
                "window_id": win_id,
                "app": bus_name,
                "title": bus_name,
                "source": source,
                "nodes": [node],
            }
        )
    return windows


class LinuxAtSpiAdapter:
    """Stdlib-only Linux AT-SPI ``SpatialAdapter`` with honest unavailable fallback."""

    source = "at-spi"

    def __init__(
        self,
        *,
        probe: NativeAxProbe | None = None,
        runner: AxCommandRunner | None = None,
    ) -> None:
        self._probe = probe if probe is not None else NativeAxProbe()
        self._runner = runner if runner is not None else _default_ax_runner
        self.last_status: dict[str, object] = {"available": False, "reason": "not_collected"}

    def collect_windows(self) -> list[dict[str, object]]:
        status = self._probe.probe()["at_spi"]
        if not isinstance(status, Mapping) or status.get("available") is not True:
            reason = str(status.get("reason", "at_spi_unavailable")) if isinstance(status, Mapping) else "at_spi_unavailable"
            self.last_status = {"available": False, "source": self.source, "reason": reason}
            return []
        binary = str(status.get("binary") or "gdbus")
        if binary.endswith("dbus-send"):
            cmd: tuple[str, ...] = (
                binary,
                "--session",
                "--print-reply",
                "--dest=org.a11y.atspi.Registry",
                "/org/a11y/atspi/accessible/root",
                "org.a11y.atspi.Accessible.GetChildren",
            )
        else:
            cmd = (
                binary,
                "call",
                "--session",
                "--dest",
                "org.a11y.atspi.Registry",
                "--object-path",
                "/org/a11y/atspi/accessible/root",
                "--method",
                "org.a11y.atspi.Accessible.GetChildren",
            )
        rc, stdout, stderr = self._runner(cmd)
        if rc != 0:
            self.last_status = {
                "available": False,
                "source": self.source,
                "reason": stderr.strip() or f"at_spi_exit_{rc}",
            }
            return []
        windows = _parse_json_windows(stdout, source=self.source)
        if not windows:
            windows = _parse_at_spi_gvariant_windows(stdout, source=self.source)
        self.last_status = {
            "available": True,
            "source": self.source,
            "window_count": len(windows),
            "reason": "ok" if windows else "at_spi_no_structured_windows",
        }
        return windows


class MacOsAxAdapter:
    """Stdlib-only macOS JXA ``osascript`` Accessibility ``SpatialAdapter``."""

    source = "osascript"

    _JXA_SCRIPT = (
        "const se = Application('System Events');"
        "const out = se.processes.whose({backgroundOnly: false})().map((p, pi) => ({"
        "window_id: 'ax-' + pi,"
        "app: p.name(),"
        "title: p.name(),"
        "nodes: []"
        "}));"
        "JSON.stringify(out);"
    )

    def __init__(
        self,
        *,
        probe: NativeAxProbe | None = None,
        runner: AxCommandRunner | None = None,
    ) -> None:
        self._probe = probe if probe is not None else NativeAxProbe()
        self._runner = runner if runner is not None else _default_ax_runner
        self.last_status: dict[str, object] = {"available": False, "reason": "not_collected"}

    def collect_windows(self) -> list[dict[str, object]]:
        status = self._probe.probe()["osascript"]
        if not isinstance(status, Mapping) or status.get("available") is not True:
            reason = str(status.get("reason", "osascript_unavailable")) if isinstance(status, Mapping) else "osascript_unavailable"
            self.last_status = {"available": False, "source": self.source, "reason": reason}
            return []
        binary = str(status.get("binary") or "osascript")
        rc, stdout, stderr = self._runner((binary, "-l", "JavaScript", "-e", self._JXA_SCRIPT))
        if rc != 0:
            self.last_status = {
                "available": False,
                "source": self.source,
                "reason": stderr.strip() or f"osascript_exit_{rc}",
            }
            return []
        windows = _parse_json_windows(stdout, source=self.source)
        self.last_status = {
            "available": True,
            "source": self.source,
            "window_count": len(windows),
            "reason": "ok" if windows else "osascript_no_windows",
        }
        return windows


def _coerce_bounds(raw: object) -> tuple[float, float, float, float]:
    if isinstance(raw, (list, tuple)) and len(raw) == 4:
        return (as_float(raw[0]), as_float(raw[1]), as_float(raw[2]), as_float(raw[3]))
    if isinstance(raw, Mapping):
        return (
            as_float(raw.get("x", 0.0)),
            as_float(raw.get("y", 0.0)),
            as_float(raw.get("w", raw.get("width", 0.0))),
            as_float(raw.get("h", raw.get("height", 0.0))),
        )
    raise ValueError(f"Invalid node bounds: {raw!r}")


def _normalize_node(
    window_id: str,
    app: str,
    title: str,
    source: str,
    raw: SpatialNode | Mapping[str, object],
    index: int,
) -> SpatialNode:
    if isinstance(raw, SpatialNode):
        node_id = raw.node_id or str(index)
        return SpatialNode(
            ref=spatial_ref(window_id, node_id),
            window_id=window_id,
            node_id=node_id,
            app=raw.app or app,
            title=raw.title or title,
            role=raw.role,
            label=raw.label,
            bounds=raw.bounds,
            z_order=raw.z_order,
            source=raw.source or source,
            value=raw.value,
            enabled=raw.enabled,
            focused=raw.focused,
        )
    node_id = str(raw.get("node_id") or raw.get("id") or index)
    return SpatialNode(
        ref=spatial_ref(window_id, node_id),
        window_id=window_id,
        node_id=node_id,
        app=str(raw.get("app") or app),
        title=str(raw.get("title") or title),
        role=str(raw.get("role") or ""),
        label=str(raw.get("label") or ""),
        bounds=_coerce_bounds(raw.get("bounds", (0.0, 0.0, 0.0, 0.0))),
        z_order=as_int(raw.get("z_order", 0)),
        source=str(raw.get("source") or source),
        value=str(raw.get("value") or ""),
        enabled=bool(raw.get("enabled", True)),
        focused=bool(raw.get("focused", False)),
    )


class SpatialGraph:
    """Cross-surface registry of windows and controls addressed via unified ``@w:e`` refs."""

    def __init__(self, *, force_python: bool = False) -> None:
        self._force_python = force_python
        self._lock = threading.RLock()
        self._windows: dict[str, list[SpatialNode]] = {}
        self._snapshots: OrderedDict[str, dict[str, dict[str, object]]] = OrderedDict()
        self._seq = 0
        self.last_backend = ""

    def register_window(
        self,
        window_id: str,
        app: str,
        title: str,
        source: str,
        nodes: Sequence[SpatialNode | Mapping[str, object]],
    ) -> int:
        """Register or replace all nodes belonging to ``window_id``."""
        normalized = [
            _normalize_node(window_id, app, title, source, raw, idx) for idx, raw in enumerate(nodes)
        ]
        with self._lock:
            self._windows[window_id] = normalized
        return len(normalized)

    def ingest_adapter(self, adapter: SpatialAdapter) -> int:
        """Collect all windows from ``adapter`` and register them into the graph."""
        total = 0
        collected = adapter.collect_windows()
        with self._lock:
            for win in collected:
                win_id = str(win["window_id"])
                app = str(win.get("app") or "")
                title = str(win.get("title") or "")
                src = str(win.get("source") or adapter.source)
                raw_nodes = win.get("nodes")
                if isinstance(raw_nodes, Sequence) and not isinstance(raw_nodes, (str, bytes)):
                    typed_nodes: list[SpatialNode | Mapping[str, object]] = []
                    for item in raw_nodes:
                        if isinstance(item, (SpatialNode, Mapping)):
                            typed_nodes.append(item)
                    total += self.register_window(win_id, app, title, src, typed_nodes)
        return total

    def _iter_nodes(self, window_id: str | None = None) -> list[SpatialNode]:
        with self._lock:
            if window_id is not None:
                return list(self._windows.get(window_id, ()))
            out: list[SpatialNode] = []
            for nodes in self._windows.values():
                out.extend(nodes)
            return out

    def snapshot(
        self,
        filter_app: str | None = None,
        interactive_only: bool = False,
        since_id: str | None = None,
    ) -> dict[str, object]:
        """Emit a snapshot with unified ``@w:e`` refs and optional diff against ``since_id``."""
        app_needle = filter_app.strip().lower() if filter_app else None
        with self._lock:
            filtered: list[SpatialNode] = []
            for node in self._iter_nodes():
                if app_needle is not None and node.app.lower() != app_needle:
                    continue
                if interactive_only and node.role.strip().lower() not in _INTERACTIVE_ROLES:
                    continue
                filtered.append(node)

            curr_map = {n.ref: n.to_dict() for n in filtered}
            serialized = list(curr_map.values())

            self._seq += 1
            digest_input = "|".join(sorted(curr_map.keys())).encode("utf-8")
            snap_id = f"snap-{self._seq}-{sha256_hex(digest_input, force_python=self._force_python)[:8]}"

            self._snapshots[snap_id] = curr_map
            while len(self._snapshots) > _MAX_SNAPSHOT_HISTORY:
                self._snapshots.popitem(last=False)

            payload: dict[str, object] = {
                "snapshot_id": snap_id,
                "node_count": len(serialized),
                "windows": sorted({n.window_id for n in filtered}),
                "nodes": serialized,
            }
            if since_id is not None:
                prev_map = self._snapshots.get(since_id)
                if prev_map is None:
                    payload["diff_base_found"] = False
                    payload["added"] = list(serialized)
                    payload["removed"] = []
                    payload["changed"] = []
                else:
                    payload["diff_base_found"] = True
                    payload["added"] = [curr_map[ref] for ref in curr_map if ref not in prev_map]
                    payload["removed"] = [ref for ref in prev_map if ref not in curr_map]
                    payload["changed"] = [
                        curr_map[ref]
                        for ref in curr_map
                        if ref in prev_map and curr_map[ref] != prev_map[ref]
                    ]
            return payload

    def find(
        self,
        query: str,
        window_id: str | None = None,
        role: str | None = None,
    ) -> list[SpatialNode]:
        """Case-insensitive substring search over label, role, app, title, and ref."""
        needle = query.strip().lower()
        role_needle = role.strip().lower() if role is not None else None
        matches: list[SpatialNode] = []
        for node in self._iter_nodes(window_id=window_id):
            if role_needle is not None and node.role.strip().lower() != role_needle:
                continue
            if needle:
                hay = f"{node.label}\n{node.role}\n{node.app}\n{node.title}\n{node.ref}".lower()
                if needle not in hay:
                    continue
            matches.append(node)
        return matches

    def _pack_nodes(self, nodes: Sequence[SpatialNode]) -> list[tuple[float, float, float, float, int, int]]:
        return [
            (
                n.bounds[0],
                n.bounds[1],
                n.bounds[2],
                n.bounds[3],
                n.z_order,
                1 if n.enabled else 0,
            )
            for n in nodes
        ]

    def hit_test(self, x: float, y: float, window_id: str | None = None) -> SpatialNode | None:
        """Return highest z-order enabled node containing ``(x, y)`` via Rust kernel."""
        candidates = self._iter_nodes(window_id=window_id)
        idx, backend = spatial_hit_test(
            self._pack_nodes(candidates),
            x,
            y,
            force_python=self._force_python,
        )
        self.last_backend = backend
        return candidates[idx] if 0 <= idx < len(candidates) else None

    def nearest(self, x: float, y: float, window_id: str | None = None) -> SpatialNode | None:
        """Return enabled node whose center is closest to ``(x, y)`` via Rust kernel."""
        candidates = self._iter_nodes(window_id=window_id)
        idx, backend = spatial_nearest(
            self._pack_nodes(candidates),
            x,
            y,
            force_python=self._force_python,
        )
        self.last_backend = backend
        return candidates[idx] if 0 <= idx < len(candidates) else None


@dataclass(frozen=True)
class FoveatedTile:
    """Native-resolution PNG crop covering one merged ROI."""

    x: int
    y: int
    width: int
    height: int
    png: bytes

    def to_dict(self) -> dict[str, object]:
        """Serialize tile geometry and byte size without raw image payload."""
        return {
            "x": self.x,
            "y": self.y,
            "width": self.width,
            "height": self.height,
            "png_bytes": len(self.png),
        }


@dataclass(frozen=True)
class FoveatedObservation:
    """Low-resolution overview PNG paired with native-DPI changed-region tiles."""

    overview_png: bytes
    overview_width: int
    overview_height: int
    tiles: list[FoveatedTile]
    token_ratio: float
    backend: str


def build_foveated_observation(
    prev_rgb: bytes,
    curr_rgb: bytes,
    width: int,
    height: int,
    rects: Sequence[RectTuple],
    *,
    overview_max_w: int = 480,
    pad_px: int = 16,
    max_tiles: int = 8,
    force_python: bool = False,
) -> FoveatedObservation:
    """Build a low-res overview and merged native-DPI ROI tiles using Rust kernels."""
    if width <= 0 or height <= 0 or overview_max_w <= 0:
        raise ValueError("width, height, and overview_max_w must be positive")
    expected_len = width * height * 3
    if len(curr_rgb) != expected_len:
        raise ValueError(f"Expected {expected_len} curr_rgb bytes, got {len(curr_rgb)}")
    if prev_rgb and len(prev_rgb) != expected_len:
        raise ValueError(f"Expected {expected_len} prev_rgb bytes, got {len(prev_rgb)}")

    planned, _tile_area_ratio, plan_backend = foveated_plan_tiles(
        rects,
        width,
        height,
        pad_px=pad_px,
        max_tiles=max_tiles,
        force_python=force_python,
    )

    ov_w = min(width, overview_max_w)
    ov_h = max(1, round(height * (ov_w / float(width))))
    ov_rgb, crop_backend = rgb_crop_and_downscale(
        curr_rgb,
        width,
        height,
        0,
        0,
        width,
        height,
        ov_w,
        ov_h,
        force_python=force_python,
    )
    overview_png = encode_rgb_png(ov_rgb, ov_w, ov_h)

    tiles: list[FoveatedTile] = []
    tile_area = 0
    for tx, ty, tw, th in planned:
        ix = max(0, min(width - 1, int(math.floor(tx))))
        iy = max(0, min(height - 1, int(math.floor(ty))))
        ix1 = max(ix + 1, min(width, int(math.ceil(tx + tw))))
        iy1 = max(iy + 1, min(height, int(math.ceil(ty + th))))
        iw = ix1 - ix
        ih = iy1 - iy
        tile_rgb, _tb = rgb_crop_and_downscale(
            curr_rgb,
            width,
            height,
            ix,
            iy,
            iw,
            ih,
            iw,
            ih,
            force_python=force_python,
        )
        tiles.append(FoveatedTile(x=ix, y=iy, width=iw, height=ih, png=encode_rgb_png(tile_rgb, iw, ih)))
        tile_area += iw * ih

    full_area = float(width * height)
    token_ratio = max(0.0, min(1.0, (float(ov_w * ov_h) + float(tile_area)) / full_area))
    backend = plan_backend if plan_backend == crop_backend else crop_backend
    return FoveatedObservation(
        overview_png=overview_png,
        overview_width=ov_w,
        overview_height=ov_h,
        tiles=tiles,
        token_ratio=token_ratio,
        backend=backend,
    )


@dataclass(frozen=True)
class SettleStatus:
    """Result from one ``WaitSettledOracle.observe`` evaluation step."""

    settled: bool
    reason: str
    quiet_elapsed_ms: float
    total_elapsed_ms: float
    ssim: float
    mad: float
    timed_out: bool
    backend: str


class WaitSettledOracle:
    """Combines network, DOM mutation, and Rust SSIM/MAD frame stability into a quiet-window oracle."""

    def __init__(
        self,
        quiet_ms: float = 150.0,
        ssim_threshold: float = 0.995,
        mad_threshold: float = 1.5,
        timeout_ms: float = 3000.0,
        *,
        force_python: bool = False,
    ) -> None:
        self.quiet_ms = float(quiet_ms)
        self.ssim_threshold = float(ssim_threshold)
        self.mad_threshold = float(mad_threshold)
        self.timeout_ms = float(timeout_ms)
        self._force_python = force_python
        self._start_ts: float | None = None
        self._quiet_since_ts: float | None = None

    def reset(self) -> None:
        """Clear accumulated timers for a fresh observation cycle."""
        self._start_ts = None
        self._quiet_since_ts = None

    def observe(
        self,
        ts_ms: float,
        inflight_requests: int,
        dom_mutated: bool,
        prev_rgb: bytes,
        curr_rgb: bytes,
        width: int,
        height: int,
    ) -> SettleStatus:
        """Evaluate one frame tick against network, DOM, visual stability, and timeout gates."""
        now = float(ts_ms)
        if self._start_ts is None:
            self._start_ts = now
        total_elapsed = max(0.0, now - self._start_ts)

        eval_res = settle_frame_eval(
            prev_rgb,
            curr_rgb,
            width,
            height,
            ssim_threshold=self.ssim_threshold,
            mad_threshold=self.mad_threshold,
            force_python=self._force_python,
        )
        frame_stable = bool(eval_res["settled"])
        ssim = as_float(eval_res["ssim"])
        mad = as_float(eval_res["mad"])
        backend = str(eval_res["backend"])

        quiet_elapsed = 0.0
        if inflight_requests > 0:
            self._quiet_since_ts = None
            reason = "network_inflight"
        elif dom_mutated:
            self._quiet_since_ts = None
            reason = "dom_mutating"
        elif not frame_stable:
            self._quiet_since_ts = None
            reason = "frame_changing"
        else:
            if self._quiet_since_ts is None:
                self._quiet_since_ts = now
            quiet_elapsed = max(0.0, now - self._quiet_since_ts)
            if quiet_elapsed >= self.quiet_ms:
                return SettleStatus(
                    settled=True,
                    reason="settled",
                    quiet_elapsed_ms=quiet_elapsed,
                    total_elapsed_ms=total_elapsed,
                    ssim=ssim,
                    mad=mad,
                    timed_out=False,
                    backend=backend,
                )
            reason = "quiet_wait"

        if total_elapsed >= self.timeout_ms:
            return SettleStatus(
                settled=False,
                reason="timeout",
                quiet_elapsed_ms=quiet_elapsed,
                total_elapsed_ms=total_elapsed,
                ssim=ssim,
                mad=mad,
                timed_out=True,
                backend=backend,
            )

        return SettleStatus(
            settled=False,
            reason=reason,
            quiet_elapsed_ms=quiet_elapsed,
            total_elapsed_ms=total_elapsed,
            ssim=ssim,
            mad=mad,
            timed_out=False,
            backend=backend,
        )


@dataclass
class TxBatchResult:
    """Outcome summary of a transactional conditional action batch."""

    ok: bool
    status: str
    completed_steps: list[dict[str, object]]
    skipped_steps: list[int]
    extracted: dict[str, object]
    failed_step_index: int | None = None
    error: str = ""
    rolled_back: bool = False
    delta_snapshot: dict[str, object] | None = None
    settle_events: list[dict[str, object]] = field(default_factory=list)


def _target_present(target: object, snapshot: Mapping[str, object] | None) -> bool:
    if isinstance(target, bool):
        return target
    if not isinstance(target, str) or not target:
        return True
    if snapshot is None:
        return True
    if target in snapshot:
        return True
    nodes = snapshot.get("nodes")
    if isinstance(nodes, Sequence) and not isinstance(nodes, (str, bytes)):
        for item in nodes:
            if isinstance(item, Mapping):
                if item.get("ref") == target or item.get("label") == target or item.get("node_id") == target:
                    return True
            elif item == target:
                return True
    return False


def _check_expect(expect: object, result: Mapping[str, object]) -> tuple[bool, str]:
    if expect is None:
        return True, ""
    if callable(expect):
        return (True, "") if bool(expect(result)) else (False, "expect predicate returned False")
    if isinstance(expect, Mapping):
        for key, expected_val in expect.items():
            actual = result.get(key)
            if actual != expected_val:
                return False, f"expect mismatch for {key!r}: got {actual!r}, expected {expected_val!r}"
        return True, ""
    return True, ""


def _apply_extract(extract: object, result: Mapping[str, object], extracted: dict[str, object]) -> None:
    if extract is None:
        return
    if isinstance(extract, str):
        extracted[extract] = result.get(extract)
    elif isinstance(extract, Mapping):
        for out_key, src_key in extract.items():
            extracted[str(out_key)] = result.get(str(src_key))
    elif isinstance(extract, Sequence) and not isinstance(extract, (str, bytes)):
        for key in extract:
            k_str = str(key)
            extracted[k_str] = result.get(k_str)


def execute_tx_batch(
    steps: Sequence[Mapping[str, object]],
    executor: Callable[[Mapping[str, object]], Mapping[str, object]],
    *,
    on_fail: str = "delta_snap",
    snapshot_fn: Callable[[], dict[str, object]] | None = None,
) -> TxBatchResult:
    """Execute conditional steps with ``if_present``, ``settle``, ``expect``, ``extract``, and ``on_fail``."""
    if on_fail not in _VALID_ON_FAIL:
        raise ValueError(f"Unsupported on_fail mode {on_fail!r}; expected one of {sorted(_VALID_ON_FAIL)}")

    completed: list[dict[str, object]] = []
    skipped: list[int] = []
    extracted: dict[str, object] = {}
    settle_events: list[dict[str, object]] = []
    undo_stack: list[Mapping[str, object]] = []

    for idx, step in enumerate(steps):
        if "if_present" in step:
            cond = step["if_present"]
            snap = snapshot_fn() if (snapshot_fn is not None and isinstance(cond, str)) else None
            if not _target_present(cond, snap):
                skipped.append(idx)
                continue

        error_msg = ""
        result: Mapping[str, object] | None = None
        try:
            result = executor(step)
            if result.get("ok") is False:
                error_msg = str(result.get("error") or "step returned ok=False")
            else:
                ok_expect, expect_err = _check_expect(step.get("expect"), result)
                if not ok_expect:
                    error_msg = expect_err
        except Exception as exc:
            error_msg = str(exc) or type(exc).__name__

        if error_msg:
            if on_fail == "rollback":
                for undo_step in reversed(undo_stack):
                    try:
                        executor(undo_step)
                    except Exception:
                        pass
                return TxBatchResult(
                    ok=False,
                    status="rolled_back",
                    completed_steps=completed,
                    skipped_steps=skipped,
                    extracted=extracted,
                    failed_step_index=idx,
                    error=error_msg,
                    rolled_back=True,
                    delta_snapshot=None,
                    settle_events=settle_events,
                )
            if on_fail == "delta_snap":
                delta_snap = snapshot_fn() if snapshot_fn is not None else None
                return TxBatchResult(
                    ok=False,
                    status="delta_snap",
                    completed_steps=completed,
                    skipped_steps=skipped,
                    extracted=extracted,
                    failed_step_index=idx,
                    error=error_msg,
                    rolled_back=False,
                    delta_snapshot=delta_snap,
                    settle_events=settle_events,
                )
            return TxBatchResult(
                ok=False,
                status="aborted",
                completed_steps=completed,
                skipped_steps=skipped,
                extracted=extracted,
                failed_step_index=idx,
                error=error_msg,
                rolled_back=False,
                delta_snapshot=None,
                settle_events=settle_events,
            )

        assert result is not None
        completed.append(dict(result))
        if step.get("settle"):
            settle_events.append(
                {
                    "step_index": idx,
                    "requested": step["settle"],
                    "settled": bool(result.get("settled", True)),
                }
            )
        _apply_extract(step.get("extract"), result, extracted)
        raw_undo = step.get("undo")
        if isinstance(raw_undo, Mapping):
            undo_stack.append(raw_undo)

    return TxBatchResult(
        ok=True,
        status="completed",
        completed_steps=completed,
        skipped_steps=skipped,
        extracted=extracted,
        settle_events=settle_events,
    )
