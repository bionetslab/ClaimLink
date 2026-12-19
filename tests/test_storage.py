import copy
import json
import os
import stat
import sys
from pathlib import Path

import pytest

from claimlink.errors import ClaimLockError
from claimlink.storage import fingerprint, load, lock_path, project_root, save

ARTIFACT = {
    "name": "fig",
    "path": "artifacts/fig.pdf",
    "description": None,
    "file": {"sha256": "0" * 64, "size": 10},
}


def lock_with(tmp_path: Path, content: str | bytes) -> Path:
    path = lock_path(tmp_path)
    if isinstance(content, str):
        content = content.encode("utf-8")
    path.write_bytes(content)
    return path


@pytest.mark.parametrize(
    ("env", "expected"),
    [(None, "."), ("", "."), ("sub", "sub"), ("sub/..", ".")],
)
def test_project_root(tmp_path, monkeypatch, env, expected):
    monkeypatch.chdir(tmp_path)
    if env is None:
        monkeypatch.delenv("CLAIMLINK_ROOT", raising=False)
    else:
        monkeypatch.setenv("CLAIMLINK_ROOT", str(tmp_path / env) if env else "")

    assert project_root() == (tmp_path / expected).resolve()


def test_missing_lock_loads_empty(tmp_path):
    assert load(lock_path(tmp_path)) == {"schema_version": 1, "claims": {}}


def test_load_ignores_bom_and_defaults_schema_version(tmp_path):
    path = lock_with(tmp_path, b'\xef\xbb\xbf{"claims": {}}')

    save(path, load(path))

    assert path.read_bytes() == b'{\n  "claims": {},\n  "schema_version": 1\n}\n'


def test_save_writes_sorted_json_and_round_trips(tmp_path):
    registry = {
        "schema_version": 1,
        "future_key": {"kept": True},
        "claims": {
            "zeta": {"value": {"liste": ["ä", None, 1.5, True]}, "z": 1, "a": 2},
            "alpha": {"value": 1},
        },
        "artifacts": {"zeta": {**ARTIFACT, "name": "zeta"}, "alpha": ARTIFACT},
    }
    before = copy.deepcopy(registry)
    path = tmp_path / "nested" / "claim-lock.json"

    save(path, registry)

    expected = {
        **registry,
        "claims": dict(sorted(registry["claims"].items())),
        "artifacts": dict(sorted(registry["artifacts"].items())),
    }
    assert path.read_text(encoding="utf-8") == (
        json.dumps(expected, indent=2, ensure_ascii=False) + "\n"
    )
    assert load(path) == registry
    assert registry == before
    assert list(registry["claims"]) == ["zeta", "alpha"]
    assert [p.name for p in path.parent.iterdir()] == ["claim-lock.json"]


def test_fingerprint_is_pinned():
    registry = {"schema_version": 1, "claims": {"a": {"value": 1}}}

    assert fingerprint(registry) == (
        "a9def48698d91d98e9cd45b37b35c8eedd13836ee29a51813b2da90903326506"
    )


def artifacts(value: object) -> str:
    return json.dumps({"artifacts": value})


def without(key: str) -> dict:
    return {k: v for k, v in ARTIFACT.items() if k != key}


@pytest.mark.parametrize(
    ("content", "fragment"),
    [
        ("{not json", "Expecting"),
        ("[]", "top level"),
        ('{"claims": []}', "'claims'"),
        ('{"claims": {"a": "x"}}', "claim 'a'"),
        ('{"schema_version": 1, "schema_version": 2}', "'schema_version'"),
        ('{"claims": {"a": {"v": 1}, "a": {"v": 2}}}', "duplicate key 'a'"),
        ('{"claims": {"a": {"v": 1, "v": 2}}}', "duplicate key 'v'"),
        ('{"claims": {"größe": {}}}'.encode("latin-1"), "utf-8"),
        pytest.param(
            '{"claims": {"a": {"v": ' + "9" * 5000 + "}}}",
            "digits",
            marks=pytest.mark.skipif(
                not hasattr(sys, "get_int_max_str_digits"), reason="Python 3.11+"
            ),
        ),
        (artifacts(None), "'artifacts'"),
        (artifacts([]), "'artifacts'"),
        (artifacts({"a": "x"}), "artifact 'a'"),
        (artifacts({"a": {**ARTIFACT, "name": 1}}), "'name'"),
        (artifacts({"a": without("name")}), "'name'"),
        (artifacts({"a": without("path")}), "'path'"),
        (artifacts({"a": {**ARTIFACT, "path": None}}), "'path'"),
        (artifacts({"a": {**ARTIFACT, "description": 5}}), "'description'"),
        (artifacts({"a": {**ARTIFACT, "file": []}}), "'file'"),
    ],
)
def test_malformed_lock_raises_with_path(tmp_path, content, fragment):
    path = lock_with(tmp_path, content)
    original = path.read_bytes()

    with pytest.raises(ClaimLockError) as error:
        load(path)

    assert str(path) in str(error.value)
    assert fragment in str(error.value)
    assert path.read_bytes() == original


@pytest.mark.skipif(os.name == "nt", reason="POSIX file modes")
@pytest.mark.parametrize(("existing", "expected"), [(None, 0o644), (0o640, 0o640)])
def test_save_keeps_or_sets_file_mode(tmp_path, existing, expected):
    path = lock_path(tmp_path)
    if existing is not None:
        path.write_text("{}", encoding="utf-8")
        path.chmod(existing)

    save(path, {"claims": {}})

    assert stat.S_IMODE(path.stat().st_mode) == expected


def test_failed_replace_keeps_the_old_lock(tmp_path, monkeypatch):
    path = lock_path(tmp_path)
    save(path, {"claims": {"a": {"value": 1}}})
    original = path.read_bytes()

    def fail(src: str, dst: Path) -> None:
        raise OSError

    monkeypatch.setattr(os, "replace", fail)

    with pytest.raises(OSError):
        save(path, {"claims": {"a": {"value": 2}}})

    assert path.read_bytes() == original
    assert [p.name for p in tmp_path.iterdir()] == ["claim-lock.json"]
