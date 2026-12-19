import importlib.util
import inspect
import warnings
from pathlib import Path

import pytest

from claimlink import claim
from claimlink.errors import ClaimLocationUnavailableWarning, ClaimValueChangedWarning
from claimlink.storage import load, save

OLD = "1999-01-01T00:00:00Z"


def stored(project: Path, name: str) -> dict:
    return load(project / "claim-lock.json")["claims"][name]


def age(project: Path, name: str) -> None:
    registry = load(project / "claim-lock.json")
    registry["claims"][name].update(created_at=OLD, updated_at=OLD)
    save(project / "claim-lock.json", registry)


def run_script(path: Path, source: str) -> None:
    path.write_text(source, encoding="utf-8")
    spec = importlib.util.spec_from_file_location(path.stem, path)
    spec.loader.exec_module(importlib.util.module_from_spec(spec))


def test_claim_writes_a_full_record(project):
    line = inspect.currentframe().f_lineno + 1
    claim("papers", 124, unit="papers", description="Total papers.")

    record = stored(project, "papers")
    location = record.pop("location")
    created = record.pop("created_at")
    assert record == {
        "name": "papers",
        "value": 124,
        "value_type": "int",
        "unit": "papers",
        "description": "Total papers.",
        "updated_at": created,
    }
    assert len(created) == 20
    assert location["file"].endswith("tests/test_core.py")
    assert location["line"] == line


def call(value: object, **meta: str) -> dict:
    return {"value": value, **meta}


@pytest.mark.parametrize(
    ("first", "second", "bumped"),
    [
        (call(7), call(7), False),
        (call(0), call(0), False),
        (call(""), call(""), False),
        (call(None), call(None), False),
        (call([]), call([]), False),
        (call({"b": 1, "a": 2}), call({"a": 2, "b": 1}), False),
        (call(124), call(130), True),
        (call(True), call(1), True),
        (call(1), call(1.0), True),
        (call(1, unit="papers"), call(1, unit="articles"), True),
        (call(1, description="old"), call(1, description="new"), True),
        (call(1, unit="s", description="old"), call(1), True),
    ],
)
def test_updated_at_follows_content(project, first, second, bumped):
    claim("x", **first)
    age(project, "x")

    claim("x", **second)

    record = stored(project, "x")
    assert record["created_at"] == OLD
    assert (record["updated_at"] != OLD) is bumped
    assert record["value"] == (second if bumped else first)["value"]
    assert record["unit"] == second.get("unit")


def test_location_follows_the_latest_call_without_bumping(project):
    claim("shared", 1)
    age(project, "shared")

    run_script(
        project / "other.py", "from claimlink import claim\n\nclaim('shared', 1)\n"
    )

    record = stored(project, "shared")
    assert record["location"] == {"type": "script", "file": "other.py", "line": 3}
    assert record["updated_at"] == OLD


def test_claim_keeps_other_entries_and_exact_names(project):
    claim("untouched", 7)
    before = stored(project, "untouched")

    for name in ("Papers", "papers", "papers "):
        claim(name, 1)

    claims = load(project / "claim-lock.json")["claims"]
    assert sorted(claims) == ["Papers", "papers", "papers ", "untouched"]
    assert claims["untouched"] == before


@pytest.mark.parametrize(
    "broken",
    [
        {"location": None},
        {"location": "x.py:5"},
        {"location": {"file": 3}},
        {"name": "Stale"},
        {"created_at": 12345},
        {"updated_at": ""},
        {"value_type": None},
    ],
)
def test_claim_repairs_a_damaged_record(project, broken):
    claim("x", 1)
    registry = load(project / "claim-lock.json")
    registry["claims"]["x"].update(broken)
    save(project / "claim-lock.json", registry)

    with warnings.catch_warnings():
        warnings.simplefilter("error")
        claim("x", 1)

    record = stored(project, "x")
    assert record["name"] == "x"
    assert record["value_type"] == "int"
    assert record["location"]["file"].endswith("tests/test_core.py")
    assert len(record["created_at"]) == len(record["updated_at"]) == 20


@pytest.mark.parametrize(
    ("args", "kwargs", "error", "match"),
    [
        ((123, 1), {}, TypeError, "name must be a string, got int"),
        (("", 1), {}, ValueError, "must not be empty"),
        ((" \t", 1), {}, ValueError, "must not be empty"),
        (("x", 1), {"unit": 5}, TypeError, "unit must be a string or None"),
        (("x", 1), {"description": []}, TypeError, "description must be a string"),
        (("x", object()), {}, TypeError, "unsupported claim value type"),
    ],
)
def test_invalid_claim_writes_nothing(project, args, kwargs, error, match):
    with pytest.raises(error, match=match):
        claim(*args, **kwargs)

    assert not (project / "claim-lock.json").exists()


def test_value_change_warns_at_the_caller_when_verbose(project, monkeypatch):
    monkeypatch.setenv("CLAIMLINK_VERBOSE", "true")
    claim("papers", 124)

    line = inspect.currentframe().f_lineno + 2
    with pytest.warns(ClaimValueChangedWarning) as caught:
        claim("papers", 130)

    assert str(caught[0].message) == (
        "Claim 'papers' changed:\n"
        "  Previous value: 124\n"
        "  New value:      130\n\n"
        "The claim-lock.json file has been updated."
    )
    assert (Path(caught[0].filename).name, caught[0].lineno) == ("test_core.py", line)


@pytest.mark.parametrize("verbose", ["true", ""])
def test_unknown_location_warns_only_when_verbose(project, monkeypatch, verbose):
    monkeypatch.setenv("CLAIMLINK_VERBOSE", verbose)

    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        exec(compile("claim('x', 1)", "<string>", "exec"), {"claim": claim})  # noqa: S102

    messages = [
        str(w.message) for w in caught if w.category is ClaimLocationUnavailableWarning
    ]
    assert messages == (["Claim 'x': source file is not available."] if verbose else [])
    assert stored(project, "x")["location"] == {
        "type": "script",
        "file": None,
        "line": 1,
    }
