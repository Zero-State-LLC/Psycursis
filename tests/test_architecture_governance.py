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


def _find_direct_os_replace(source: str, filename: str = "<mem>") -> list[str]:
    tree = ast.parse(source, filename=filename)
    hits: list[str] = []
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "replace"
            and isinstance(node.func.value, ast.Name)
            and node.func.value.id == "os"
        ):
            hits.append(f"{filename}:{node.lineno}:os.replace")
    return hits


def test_canonical_atomic_storage_used() -> None:
    violations: list[str] = []
    for path in sorted(SRC_ROOT.rglob("*.py")):
        if path.name == "storage.py":
            continue
        violations.extend(_find_direct_os_replace(path.read_text(encoding="utf-8"), str(path.relative_to(REPO_ROOT))))
    assert violations == [], f"Direct os.replace calls outside storage.py: {violations}"


def test_storage_detector_catches_direct_os_replace() -> None:
    assert _find_direct_os_replace("import os\nos.replace('a', 'b')\n", "x.py") == ["x.py:2:os.replace"]


def test_no_duplicate_http_proxy_helpers_in_tests() -> None:
    this_file = Path(__file__).resolve()
    violations: list[str] = []
    for path in sorted((REPO_ROOT / "tests").glob("test_*.py")):
        if path.resolve() == this_file:
            continue
        text = path.read_text(encoding="utf-8")
        if "ProxyHandler" in text:
            violations.append(path.name)
    assert violations == [], f"Duplicate ProxyHandler helpers found in: {violations}"


def test_mcp_tools_resources_prompts_parity() -> None:
    from psycursis.mcp_server import (
        _PROMPT_DEFINITIONS,
        _RESOURCE_DEFINITIONS,
        TOOL_DEFINITIONS,
        TOOL_PROFILES,
        _render_prompt,
    )

    src = (SRC_ROOT / "mcp_server.py").read_text(encoding="utf-8")
    tree = ast.parse(src)

    tool_names = [str(t["name"]) for t in TOOL_DEFINITIONS]
    assert len(tool_names) == len(set(tool_names)), "Duplicate tool names in TOOL_DEFINITIONS"

    server_cls = next(
        node
        for node in tree.body
        if isinstance(node, ast.ClassDef) and node.name == "MultiCursorMcpServer"
    )
    methods: dict[str, ast.AsyncFunctionDef | ast.FunctionDef] = {
        node.name: node
        for node in server_cls.body
        if isinstance(node, (ast.AsyncFunctionDef, ast.FunctionDef))
    }
    call_tool = methods["_call_tool"]
    helper_names: set[str] = set()
    for sub in ast.walk(call_tool):
        if (
            isinstance(sub, ast.Attribute)
            and isinstance(sub.value, ast.Name)
            and sub.value.id == "self"
            and sub.attr.startswith("_call_")
            and sub.attr.endswith("_tool")
        ):
            assert sub.attr in methods, f"Missing tool dispatch helper: {sub.attr!r}"
            helper_names.add(sub.attr)

    handled_tool_list: list[str] = []
    for fn in [call_tool, *[methods[h] for h in sorted(helper_names)]]:
        for sub in ast.walk(fn):
            if (
                isinstance(sub, ast.Compare)
                and isinstance(sub.left, ast.Name)
                and sub.left.id == "name"
                and sub.comparators
                and isinstance(sub.comparators[0], ast.Constant)
                and isinstance(sub.comparators[0].value, str)
            ):
                handled_tool_list.append(sub.comparators[0].value)

    assert len(handled_tool_list) == len(set(handled_tool_list)), (
        f"Duplicate tool dispatch branches found: {handled_tool_list}"
    )
    handled_tools = set(handled_tool_list)

    handled_resources: set[str] = set()
    for sub in ast.walk(methods["_read_resource"]):
        if (
            isinstance(sub, ast.Compare)
            and isinstance(sub.left, ast.Name)
            and sub.left.id == "uri"
            and sub.comparators
            and isinstance(sub.comparators[0], ast.Constant)
            and isinstance(sub.comparators[0].value, str)
        ):
            handled_resources.add(sub.comparators[0].value)

    assert set(tool_names) == handled_tools, (
        f"tool mismatch: missing={set(tool_names) - handled_tools}, extra={handled_tools - set(tool_names)}"
    )
    resource_uris = {str(r["uri"]) for r in _RESOURCE_DEFINITIONS}
    assert resource_uris == handled_resources, (
        f"resource mismatch: missing={resource_uris - handled_resources}, extra={handled_resources - resource_uris}"
    )
    for prof_name, allow in TOOL_PROFILES.items():
        if allow is not None:
            assert allow <= set(tool_names), f"Profile {prof_name!r} references unknown tools: {allow - set(tool_names)}"

    for prompt in _PROMPT_DEFINITIONS:
        rendered = _render_prompt(str(prompt["name"]), {})
        assert "messages" in rendered and rendered["messages"]


def test_cdp_overlay_has_zero_innerhtml() -> None:
    from psycursis.backends.cdp import _OVERLAY_RUNTIME_JS

    assert ".innerHTML" not in _OVERLAY_RUNTIME_JS


def test_module_loc_budgets() -> None:
    coord_loc = len((SRC_ROOT / "coordinator.py").read_text(encoding="utf-8").splitlines())
    mcp_loc = len((SRC_ROOT / "mcp_server.py").read_text(encoding="utf-8").splitlines())
    swarm_loc = len((SRC_ROOT / "coord_swarm.py").read_text(encoding="utf-8").splitlines())
    fleet_loc = len((SRC_ROOT / "coord_fleet.py").read_text(encoding="utf-8").splitlines())
    qa_loc = len((SRC_ROOT / "coord_qa.py").read_text(encoding="utf-8").splitlines())
    schemas_loc = len((SRC_ROOT / "mcp_schemas.py").read_text(encoding="utf-8").splitlines())
    cdp_loc = len((SRC_ROOT / "backends" / "cdp.py").read_text(encoding="utf-8").splitlines())
    native_loc = len((SRC_ROOT / "native_bridge.py").read_text(encoding="utf-8").splitlines())
    http_loc = len((SRC_ROOT / "http_transport.py").read_text(encoding="utf-8").splitlines())
    http_rooms_loc = len((SRC_ROOT / "http_rooms.py").read_text(encoding="utf-8").splitlines())
    coord_platform_loc = len((SRC_ROOT / "coord_platform.py").read_text(encoding="utf-8").splitlines())
    watch_ui_loc = len((SRC_ROOT / "watch_ui.py").read_text(encoding="utf-8").splitlines())
    cli_loc = len((SRC_ROOT / "cli.py").read_text(encoding="utf-8").splitlines())
    assert coord_loc < 1200, f"coordinator.py exceeded LOC budget: {coord_loc} >= 1200"
    assert mcp_loc < 1000, f"mcp_server.py exceeded LOC budget: {mcp_loc} >= 1000"
    assert swarm_loc < 1200, f"coord_swarm.py exceeded LOC budget: {swarm_loc} >= 1200"
    assert fleet_loc < 1200, f"coord_fleet.py exceeded LOC budget: {fleet_loc} >= 1200"
    assert qa_loc < 1200, f"coord_qa.py exceeded LOC budget: {qa_loc} >= 1200"
    assert schemas_loc < 1800, f"mcp_schemas.py exceeded LOC budget: {schemas_loc} >= 1800"
    assert cdp_loc < 1800, f"backends/cdp.py exceeded LOC budget: {cdp_loc} >= 1800"
    assert native_loc < 1600, f"native_bridge.py exceeded LOC budget: {native_loc} >= 1600"
    assert http_loc < 1000, f"http_transport.py exceeded LOC budget: {http_loc} >= 1000"
    assert http_rooms_loc < 600, f"http_rooms.py exceeded LOC budget: {http_rooms_loc} >= 600"
    assert coord_platform_loc < 1000, f"coord_platform.py exceeded LOC budget: {coord_platform_loc} >= 1000"
    assert watch_ui_loc < 1000, f"watch_ui.py exceeded LOC budget: {watch_ui_loc} >= 1000"
    assert cli_loc < 800, f"cli.py exceeded LOC budget: {cli_loc} >= 800"


def test_static_code_quality_ast_gate() -> None:
    wildcards: list[str] = []
    bare_excepts: list[str] = []
    for path in sorted(SRC_ROOT.rglob("*.py")):
        src = path.read_text(encoding="utf-8")
        tree = ast.parse(src, filename=str(path))
        compile(tree, filename=str(path), mode="exec")
        rel = str(path.relative_to(REPO_ROOT))
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom):
                if any(alias.name == "*" for alias in node.names):
                    wildcards.append(f"{rel}:{node.lineno}")
            elif isinstance(node, ast.ExceptHandler) and node.type is None:
                bare_excepts.append(f"{rel}:{node.lineno}")
    assert wildcards == [], f"Wildcard imports detected: {wildcards}"
    assert bare_excepts == [], f"Bare except clauses detected: {bare_excepts}"


def test_web_decks_use_shared_chrome_css() -> None:
    examples_dir = REPO_ROOT / "examples"
    chrome = examples_dir / "psycursis_chrome.css"
    assert chrome.is_file(), "Missing shared examples/psycursis_chrome.css"
    for deck in ("obstacle_course.html", "swarm_playground.html", "trace_cinema.html"):
        html = (examples_dir / deck).read_text(encoding="utf-8")
        assert 'href="psycursis_chrome.css"' in html, f"{deck} does not link psycursis_chrome.css"


def test_zero_optional_third_party_imports_in_tests() -> None:
    banned = {"PIL", "numpy", "cv2"}
    hits: list[str] = []
    for path in sorted((REPO_ROOT / "tests").glob("test_*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in tree.body:
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name.split(".")[0] in banned:
                        hits.append(f"{path.name}:{node.lineno}:{alias.name}")
            elif isinstance(node, ast.ImportFrom) and node.module:
                if node.module.split(".")[0] in banned:
                    hits.append(f"{path.name}:{node.lineno}:{node.module}")
    assert hits == [], f"Optional third-party imports found in tests: {hits}"


def test_server_json_registry_parity() -> None:
    server_json_path = REPO_ROOT / "server.json"
    assert server_json_path.is_file(), "Missing server.json for Official MCP Registry"

    expected = (REPO_ROOT / "VERSION").read_text(encoding="utf-8").strip()
    data = json.loads(server_json_path.read_text(encoding="utf-8"))

    assert data["name"] == "io.github.Zero-State-LLC/psycursis"
    assert data["version"] == expected

    packages = data["packages"]
    assert isinstance(packages, list) and packages, "server.json packages must be a non-empty list"
    for pkg in packages:
        assert pkg["version"] == expected, f"Package version mismatch: {pkg}"

    transports = {pkg["transport"]["type"] for pkg in packages}
    assert {"stdio", "streamable-http"} <= transports, (
        f"Missing required transports in server.json: {transports}"
    )


def test_all_mcp_tools_have_valid_annotations() -> None:
    from psycursis.mcp_server import TOOL_DEFINITIONS

    required_keys = ("readOnlyHint", "destructiveHint", "idempotentHint", "openWorldHint")
    for tool in TOOL_DEFINITIONS:
        name = tool.get("name")
        annotations = tool.get("annotations")
        assert isinstance(annotations, dict), f"Tool {name!r} missing dict 'annotations'"
        for key in required_keys:
            assert key in annotations, f"Tool {name!r} annotations missing {key!r}"
            assert isinstance(annotations[key], bool), (
                f"Tool {name!r} annotations[{key!r}] must be bool, got {type(annotations[key]).__name__}"
            )


