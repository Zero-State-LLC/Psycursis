"""Compact/interactive/scoped Accessibility Tree snapshot formatter and CDP AX merger."""

from __future__ import annotations

from typing import Protocol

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
    }
)


def _matches_selector(el: dict[str, object], selector: str) -> bool:
    sel = selector.strip().lower()
    if not sel:
        return True
    hay = " ".join(
        str(el.get(k) or "")
        for k in ("css_path", "testid", "id", "pane", "tag", "role", "label")
    ).lower()
    if sel.startswith("#"):
        token = sel[1:]
        return f"#{token}" in str(el.get("css_path") or "").lower() or token == str(el.get("testid") or "").lower()
    if sel.startswith("[") and sel.endswith("]"):
        inner = sel[1:-1]
        return inner.replace('"', "").replace("'", "") in hay
    return sel in hay


def _is_interactive(el: dict[str, object]) -> bool:
    role = str(el.get("role") or "").strip().lower()
    tag = str(el.get("tag") or "").strip().lower()
    return role in _INTERACTIVE_ROLES or tag in _INTERACTIVE_ROLES


def format_ax_snapshot(
    elements: list[dict[str, object]],
    *,
    interactive_only: bool = True,
    compact: bool = True,
    selector: str | None = None,
    max_elements: int = 120,
    url: str = "",
    title: str = "",
) -> dict[str, object]:
    """Compress DOM/AX elements into token-efficient `@e1 [role] "label" (x,y)` lines."""
    limit = max(1, min(500, int(max_elements)))
    sel = (selector or "").strip() or None
    filtered: list[dict[str, object]] = []
    for el in elements:
        if not isinstance(el, dict):
            continue
        if interactive_only and not _is_interactive(el):
            continue
        if sel is not None and not _matches_selector(el, sel):
            continue
        if compact and el.get("in_viewport") is False:
            continue
        filtered.append(el)
        if len(filtered) >= limit:
            break

    # Fall back to include offscreen if compact viewport filtering dropped everything.
    if not filtered and compact and elements:
        for el in elements:
            if not isinstance(el, dict):
                continue
            if interactive_only and not _is_interactive(el):
                continue
            if sel is not None and not _matches_selector(el, sel):
                continue
            filtered.append(el)
            if len(filtered) >= limit:
                break

    lines: list[str] = []
    if title or url:
        head = " | ".join(part for part in (title.strip()[:80], url.strip()[:120]) if part)
        lines.append(f"# {head}")
    for el in filtered:
        ref = str(el.get("ref") or "").lstrip("@") or "?"
        role = str(el.get("role") or el.get("tag") or "node").strip().lower()
        label = " ".join(str(el.get("label") or "").split())[:64]
        val = el.get("value")
        x = el.get("x")
        y = el.get("y")
        parts = [f"@{ref}", f"[{role}]"]
        if label:
            parts.append(f'"{label}"')
        if isinstance(val, str) and val and not el.get("is_password"):
            parts.append(f"={val[:28]!r}")
        if x is not None and y is not None and isinstance(x, (int, float, str)) and isinstance(y, (int, float, str)):
            parts.append(f"({int(round(float(x)))},{int(round(float(y)))})")
        lines.append(" ".join(parts))

    ax_text = "\n".join(lines)
    return {
        "format": "ax_compact",
        "interactive_only": bool(interactive_only),
        "compact": bool(compact),
        "selector": sel,
        "element_count": len(filtered),
        "est_tokens": max(1, len(ax_text) // 4) if ax_text else 0,
        "ax_text": ax_text,
        "elements": filtered,
    }


class _AxCdpProto(Protocol):
    async def send(self, method: str, params: dict[str, object]) -> object: ...


async def fetch_cdp_ax_tree(cdp: _AxCdpProto, *, max_nodes: int = 250) -> list[dict[str, object]]:
    """Best-effort fetch of CDP Accessibility.getFullAXTree normalized to compact dicts."""
    try:
        resp = await cdp.send("Accessibility.getFullAXTree", {})
    except Exception:
        return []
    nodes = resp.get("nodes") if isinstance(resp, dict) else None
    if not isinstance(nodes, list):
        return []
    out: list[dict[str, object]] = []
    limit = max(1, min(1000, int(max_nodes)))
    for node in nodes:
        if not isinstance(node, dict) or node.get("ignored"):
            continue
        role_obj = node.get("role") or {}
        name_obj = node.get("name") or {}
        role = str(role_obj.get("value") or "").strip().lower()
        name = str(name_obj.get("value") or "").strip()
        if not role and not name:
            continue
        out.append(
            {
                "node_id": str(node.get("nodeId") or ""),
                "role": role,
                "name": name[:120],
                "backend_dom_node_id": node.get("backendDOMNodeId"),
            }
        )
        if len(out) >= limit:
            break
    return out


def merge_ax_names_into_elements(
    elements: list[dict[str, object]],
    ax_nodes: list[dict[str, object]],
) -> list[dict[str, object]]:
    """Enrich snapshot elements missing labels/roles with matching AXTree entries."""
    if not ax_nodes:
        return elements
    by_name: dict[str, str] = {}
    for node in ax_nodes:
        n = str(node.get("name") or "").strip().lower()
        r = str(node.get("role") or "").strip().lower()
        if n and r and r != "none" and r != "generic":
            by_name.setdefault(n, r)
    if not by_name:
        return elements
    for el in elements:
        lbl = str(el.get("label") or "").strip().lower()
        if lbl in by_name and not el.get("ax_role"):
            el["ax_role"] = by_name[lbl]
    return elements
