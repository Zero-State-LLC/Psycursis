"""Shared structural, JSON typing aliases, and runtime narrowing helpers.

Zero ``Any`` references and zero internal ``psycursis`` imports by design, so
every module can import these safely without introducing import cycles.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import TypeAlias

JsonScalar: TypeAlias = str | int | float | bool | None
JsonValue: TypeAlias = JsonScalar | list["JsonValue"] | dict[str, "JsonValue"]
JsonDict: TypeAlias = dict[str, JsonValue]
JsonList: TypeAlias = list[JsonValue]

ObjectDict: TypeAlias = dict[str, object]
ObjectMap: TypeAlias = Mapping[str, object]
ObjectList: TypeAlias = list[object]
ObjectSeq: TypeAlias = Sequence[object]


def as_int(value: object) -> int:
    """Narrow ``value`` to ``int`` with the same conversions as ``int(value)``."""
    if isinstance(value, int):
        return value
    if isinstance(value, (float, str, bytes, bytearray)):
        return int(value)
    raise TypeError(f"Expected int-compatible value, got {type(value).__name__}")


def opt_int(value: object) -> int | None:
    """Narrow ``value`` to ``int | None``."""
    if value is None:
        return None
    return as_int(value)


def as_float(value: object) -> float:
    """Narrow ``value`` to ``float`` with the same conversions as ``float(value)``."""
    if isinstance(value, float):
        return value
    if isinstance(value, (int, str, bytes, bytearray)):
        return float(value)
    raise TypeError(f"Expected float-compatible value, got {type(value).__name__}")


def opt_float(value: object) -> float | None:
    """Narrow ``value`` to ``float | None``."""
    if value is None:
        return None
    return as_float(value)


def opt_str(value: object) -> str | None:
    """Narrow ``value`` to ``str | None``."""
    if value is None:
        return None
    return value if isinstance(value, str) else str(value)


def as_dict(value: object) -> dict[str, object]:
    """Narrow ``value`` to ``dict[str, object]`` without copying."""
    if isinstance(value, dict):
        return value
    raise TypeError(f"Expected dict, got {type(value).__name__}")


def opt_dict(value: object) -> dict[str, object] | None:
    """Narrow ``value`` to ``dict[str, object] | None`` without copying."""
    if value is None:
        return None
    return as_dict(value)


def as_list(value: object) -> list[object]:
    """Narrow ``value`` to ``list[object]`` without copying."""
    if isinstance(value, list):
        return value
    raise TypeError(f"Expected list, got {type(value).__name__}")


def opt_list(value: object) -> list[object] | None:
    """Narrow ``value`` to ``list[object] | None`` without copying."""
    if value is None:
        return None
    return as_list(value)


def as_str_list(value: object) -> list[str]:
    """Narrow ``value`` to ``list[str]``."""
    if isinstance(value, list):
        return [str(v) for v in value]
    raise TypeError(f"Expected list, got {type(value).__name__}")


def opt_str_list(value: object) -> list[str] | None:
    """Narrow ``value`` to ``list[str] | None``."""
    if value is None:
        return None
    return as_str_list(value)


def as_str_dict(value: object) -> dict[str, str]:
    """Narrow ``value`` to ``dict[str, str]``."""
    if isinstance(value, dict):
        return {str(k): str(v) for k, v in value.items()}
    raise TypeError(f"Expected dict, got {type(value).__name__}")


def opt_str_dict(value: object) -> dict[str, str] | None:
    """Narrow ``value`` to ``dict[str, str] | None``."""
    if value is None:
        return None
    return as_str_dict(value)


def as_dict_list(value: object) -> list[dict[str, object]]:
    """Narrow ``value`` to ``list[dict[str, object]]`` keeping inner dicts intact."""
    if isinstance(value, list):
        return [as_dict(v) for v in value]
    raise TypeError(f"Expected list, got {type(value).__name__}")


def opt_dict_list(value: object) -> list[dict[str, object]] | None:
    """Narrow ``value`` to ``list[dict[str, object]] | None`` keeping inner dicts intact."""
    if value is None:
        return None
    return as_dict_list(value)
