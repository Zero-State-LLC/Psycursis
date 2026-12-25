"""Contract tests for Psycursis v9.2 typing paydown and _types.py invariants."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from psycursis._types import (
    JsonDict,
    JsonList,
    JsonScalar,
    JsonValue,
    ObjectDict,
    ObjectList,
    ObjectMap,
    ObjectSeq,
    as_dict,
    as_dict_list,
    as_float,
    as_int,
    as_list,
    as_str_dict,
    as_str_list,
    opt_dict,
    opt_dict_list,
    opt_float,
    opt_int,
    opt_list,
    opt_str,
    opt_str_dict,
    opt_str_list,
)

REPO_ROOT = Path(__file__).resolve().parent.parent
SRC_ROOT = REPO_ROOT / "src" / "psycursis"


def _count_ast_any(path: Path) -> int:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    return sum(1 for node in ast.walk(tree) if isinstance(node, ast.Name) and node.id == "Any")


def test_types_module_zero_any_and_zero_internal_imports() -> None:
    types_path = SRC_ROOT / "_types.py"
    assert types_path.is_file()
    assert _count_ast_any(types_path) == 0

    tree = ast.parse(types_path.read_text(encoding="utf-8"), filename=str(types_path))
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            assert node.level == 0, f"Unexpected relative import in _types.py: {node}"
            assert not (node.module or "").startswith("psycursis"), (
                f"Unexpected internal import in _types.py: {node.module}"
            )
        elif isinstance(node, ast.Import):
            for alias in node.names:
                assert not alias.name.startswith("psycursis"), (
                    f"Unexpected internal import in _types.py: {alias.name}"
                )


def test_src_ast_any_count_below_budget() -> None:
    total = sum(_count_ast_any(p) for p in sorted(SRC_ROOT.rglob("*.py")))
    assert total < 300, f"AST Any count regressed above 300: {total}"


def test_types_aliases_and_narrowing_helpers_runtime() -> None:
    assert JsonScalar is not None
    assert JsonValue is not None
    assert JsonDict is not None
    assert JsonList is not None
    assert ObjectDict is not None
    assert ObjectMap is not None
    assert ObjectList is not None
    assert ObjectSeq is not None

    assert as_int("42") == 42
    assert as_int(3.9) == 3
    assert opt_int(None) is None
    assert opt_int("7") == 7
    with pytest.raises(TypeError):
        as_int(object())

    assert as_float("1.5") == 1.5
    assert as_float(2) == 2.0
    assert opt_float(None) is None
    assert opt_float(4) == 4.0
    with pytest.raises(TypeError):
        as_float(object())

    assert opt_str(None) is None
    assert opt_str("ok") == "ok"
    assert opt_str(99) == "99"

    payload: dict[str, object] = {"a": 1}
    assert as_dict(payload) is payload
    assert opt_dict(None) is None
    assert opt_dict(payload) is payload
    with pytest.raises(TypeError):
        as_dict([1, 2])

    items: list[object] = [1, 2]
    assert as_list(items) is items
    assert opt_list(None) is None
    assert as_str_list([1, "two"]) == ["1", "two"]
    assert opt_str_list(None) is None
    assert as_str_dict({"k": 1}) == {"k": "1"}
    assert opt_str_dict(None) is None
    assert as_dict_list([payload]) == [payload]
    assert opt_dict_list(None) is None
