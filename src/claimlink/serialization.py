"""Normalization and deterministic comparison of claim values."""

import json
import math


def normalize(value: object) -> object:
    """Convert a supported value into plain JSON-compatible data."""
    try:
        return _normalize(value)
    except RecursionError:
        raise ValueError("claim value is nested too deeply") from None


def _normalize(value: object) -> object:
    if value is None or isinstance(value, bool):
        return value

    if type(value).__module__ == "numpy":
        if getattr(value, "ndim", 0) == 0 and hasattr(value, "item"):
            return _normalize(value.item())
        raise TypeError(
            "unsupported claim value type: "
            f"{type(value).__name__}; only scalar numpy values are supported"
        )

    if isinstance(value, int):
        return int.__int__(value)

    if isinstance(value, float):
        number = float.__float__(value)
        if not math.isfinite(number):
            raise ValueError(f"non-finite float {number!r} is not a valid JSON number")
        return number

    if isinstance(value, str):
        return str.__str__(value)

    if isinstance(value, list):
        return [_normalize(item) for item in value]

    if isinstance(value, dict):
        normalized = {}
        for key, item in value.items():
            if not isinstance(key, str):
                raise TypeError(
                    f"claim dictionaries need string keys, got {type(key).__name__}"
                )
            normalized[str.__str__(key)] = _normalize(item)
        return normalized

    raise TypeError(f"unsupported claim value type: {type(value).__name__}")


def value_type(value: object) -> str:
    """Return the ClaimLink type name of an already-normalized value."""
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "bool"
    if isinstance(value, int):
        return "int"
    if isinstance(value, float):
        return "float"
    if isinstance(value, str):
        return "str"
    if isinstance(value, list):
        return "list"
    if isinstance(value, dict):
        return "dict"
    raise TypeError(f"unsupported claim value type: {type(value).__name__}")


def canonical(value: object) -> str:
    """Return a deterministic JSON string for an already-normalized value."""
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
