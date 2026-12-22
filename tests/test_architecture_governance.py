"""Enforceable architectural governance and anti-regression checks."""

from __future__ import annotations

import ast
import json
import re
from pathlib import Path

from psycursis import __version__

REPO_ROOT = Path(__file__).resolve().parent.parent
SRC_ROOT = REPO_ROOT / "src" / "psycursis"
_SEMVER_RE = re.compile(r"^\d+\.\d+\.\d+$")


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


def _find_hardcoded_versions(source: str, filename: str = "<mem>") -> list[str]:
    tree = ast.parse(source, filename=filename)
    hits: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if (
                    isinstance(target, ast.Name)
                    and target.id == "__version__"
                    and isinstance(node.value, ast.Constant)
                    and isinstance(node.value.value, str)
                    and _SEMVER_RE.match(node.value.value)
                ):
                    hits.append(f"{filename}:{node.lineno}:__version__={node.value.value}")
        elif isinstance(node, ast.Dict):
            for key, val in zip(node.keys, node.values):
                if (
                    isinstance(key, ast.Constant)
                    and key.value in ("serverInfo", "clientInfo")
                    and isinstance(val, ast.Dict)
                ):
                    for sk, sv in zip(val.keys, val.values):
                        if (
                            isinstance(sk, ast.Constant)
                            and sk.value == "version"
                            and isinstance(sv, ast.Constant)
                            and isinstance(sv.value, str)
                            and _SEMVER_RE.match(sv.value)
                        ):
                            hits.append(f"{filename}:{sv.lineno}:{key.value}.version={sv.value}")
    return hits


def test_single_source_of_truth_version() -> None:
    violations: list[str] = []
    for path in sorted(SRC_ROOT.rglob("*.py")):
        if path.name == "_version.py":
            continue
        violations.extend(_find_hardcoded_versions(path.read_text(encoding="utf-8"), str(path.relative_to(REPO_ROOT))))
    assert violations == [], f"Hardcoded version literals found: {violations}"

    expected = (REPO_ROOT / "VERSION").read_text(encoding="utf-8").strip()
    assert __version__ == expected

    pyproject = (REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert f'version = "{expected}"' in pyproject
    openclaw = json.loads((REPO_ROOT / "openclaw.plugin.json").read_text(encoding="utf-8"))
    assert openclaw["version"] == expected
    claude = json.loads((REPO_ROOT / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))
    assert claude["version"] == expected
    skill = (REPO_ROOT / "skills" / "psycursis" / "SKILL.md").read_text(encoding="utf-8")
    assert f"version: {expected}" in skill


def test_version_detector_catches_reintroduced_hardcode() -> None:
    bad = '__version__ = "9.9.9"\nmeta = {"serverInfo": {"name": "x", "version": "1.2.3"}}\n'
    hits = _find_hardcoded_versions(bad, "bad.py")
    assert len(hits) == 2
