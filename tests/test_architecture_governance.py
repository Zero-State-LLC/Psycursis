"""Enforceable architectural governance and anti-regression checks."""

from __future__ import annotations

import ast
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SRC_ROOT = REPO_ROOT / "src" / "psycursis"


def _build_import_graph(root: Path) -> dict[str, list[str]]:
    edges: dict[str, list[str]] = {}
    for path in sorted(root.rglob("*.py")):
        mod = ".".join(path.relative_to(root.parent).with_suffix("").parts)
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        deps: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.level > 0:
                base = mod.split(".")[:-node.level]
                if node.module:
                    deps.add(".".join(base + node.module.split(".")))
                else:
                    for alias in node.names:
                        deps.add(".".join(base + [alias.name]))
            elif isinstance(node, ast.ImportFrom) and node.module and node.module.startswith("psycursis"):
                deps.add(node.module)
        edges[mod] = sorted(deps)
    return edges


def _find_cycles(edges: dict[str, list[str]]) -> list[list[str]]:
    visited: set[str] = set()
    stack: list[str] = []
    cycles: list[list[str]] = []

    def dfs(node: str) -> None:
        visited.add(node)
        stack.append(node)
        for nxt in edges.get(node, []):
            if nxt in stack:
                cycles.append(stack[stack.index(nxt):] + [nxt])
            elif nxt not in visited and nxt in edges:
                dfs(nxt)
        stack.pop()

    for mod in edges:
        if mod not in visited:
            dfs(mod)
    return cycles


def test_zero_circular_imports_in_src() -> None:
    edges = _build_import_graph(SRC_ROOT)
    cycles = _find_cycles(edges)
    assert cycles == [], f"Circular imports detected: {cycles}"


def test_cycle_detector_catches_reintroduced_cycle() -> None:
    synthetic = {"a": ["b"], "b": ["a"]}
    assert _find_cycles(synthetic) == [["a", "b", "a"]]
