import enum
import math
import sys

import pytest

from claimlink.serialization import canonical, normalize, value_type


class FakeNumpy:
    __module__ = "numpy"

    def __init__(self, ndim: int, item: object = None) -> None:
        self.ndim = ndim
        self._item = item

    def item(self) -> object:
        return self._item


class Color(enum.IntEnum):
    RED = 1


class Shade(str, enum.Enum):
    RED = "red"


class LyingInt(int):
    def __int__(self) -> int:
        return 999


class LyingFloat(float):
    def __float__(self) -> float:
        return 999.0


class LyingStr(str):
    def __str__(self) -> str:
        return "lie"


class ReversedStr(str):
    def __lt__(self, other: str) -> bool:
        return str(self) > str(other)


def nested(depth: int) -> list:
    value: list = []
    for _ in range(depth):
        value = [value]
    return value


def circular() -> list:
    value: list = []
    value.append(value)
    return value


shared = [1]


@pytest.mark.parametrize(
    ("raw", "expected", "kind"),
    [
        (None, None, "null"),
        (True, True, "bool"),
        (7, 7, "int"),
        (1.5, 1.5, "float"),
        ("claim", "claim", "str"),
        ([1, {"c": None}], [1, {"c": None}], "list"),
        ({"a": 1}, {"a": 1}, "dict"),
        ([shared, shared], [[1], [1]], "list"),
        (Color.RED, 1, "int"),
        (Shade.RED, "red", "str"),
        (LyingInt(7), 7, "int"),
        (LyingFloat(1.5), 1.5, "float"),
        (LyingStr("real"), "real", "str"),
        (FakeNumpy(0, 2.5), 2.5, "float"),
    ],
)
def test_normalize_returns_exact_builtins(raw, expected, kind):
    normalized = normalize(raw)

    assert normalized == expected
    assert type(normalized) is type(expected)
    assert value_type(normalized) == kind


@pytest.mark.parametrize(
    ("raw", "error", "match"),
    [
        (math.nan, ValueError, "non-finite float nan"),
        (-math.inf, ValueError, "non-finite float -inf"),
        (object(), TypeError, "object"),
        ({1, 2}, TypeError, "set"),
        ((1, 2), TypeError, "tuple"),
        (b"bytes", TypeError, "bytes"),
        ({1: "one"}, TypeError, "string keys, got int"),
        (FakeNumpy(1), TypeError, "only scalar numpy"),
        (nested(sys.getrecursionlimit() + 100), ValueError, "nested too deeply"),
        (circular(), ValueError, "nested too deeply"),
    ],
)
def test_normalize_rejects(raw, error, match):
    with pytest.raises(error, match=match):
        normalize(raw)


def test_value_type_rejects_unnormalized_values():
    with pytest.raises(TypeError, match="set"):
        value_type({1, 2})


def test_canonical_is_sorted_compact_and_typed():
    assert canonical({"b": 1, "a": "é"}) == '{"a":"é","b":1}'
    assert canonical([True]) != canonical([1])
    reversed_keys = normalize({ReversedStr("b"): 2, ReversedStr("a"): 1})
    assert canonical(reversed_keys) == '{"a":1,"b":2}'
