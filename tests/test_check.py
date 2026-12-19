"""Tests for the ``claimlink check`` command."""

import hashlib
import json
from pathlib import Path

import pytest

from claimlink import latex, storage
from claimlink.cli import main

TABLE = b"TABLE"


@pytest.fixture
def project(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "artifacts").mkdir()
    (tmp_path / "artifacts" / "result-table.tex").write_bytes(TABLE)
    registry = {
        "schema_version": 1,
        "claims": {"papers": {"name": "papers", "value": 42}},
        "artifacts": {
            "result table": {
                "name": "result table",
                "path": "artifacts/result-table.tex",
                "file": {"sha256": hashlib.sha256(TABLE).hexdigest(), "size": 5},
            }
        },
    }
    (tmp_path / "claim-lock.json").write_text(json.dumps(registry), encoding="utf-8")
    assert main(["export", "--output", "paper"]) == 0
    return tmp_path


def write_usage(path: Path, *claims: str, lock_hash: str | None = None) -> str:
    current = storage.fingerprint(storage.load(Path("claim-lock.json")))
    record = {"lock_hash": lock_hash or current, "uses": [{"claim": c} for c in claims]}
    path.write_text(json.dumps(record), encoding="utf-8")
    return str(path)


def run(capsys, *args: str) -> tuple[int, list[str]]:
    capsys.readouterr()
    code = main(["check", *args])
    return code, capsys.readouterr().err.splitlines()


def test_consistent_project_passes(project, capsys):
    usage = write_usage(project / "main.json", "papers", "result table")

    assert run(capsys, "--export", "paper", usage) == (0, [])


def test_lock_alone_passes(project, capsys):
    assert run(capsys) == (0, [])


def test_changed_artifact_fails(project, capsys):
    (project / "artifacts" / "result-table.tex").write_bytes(b"EDITED")

    code, err = run(capsys)

    assert code == 1
    table = project / "artifacts" / "result-table.tex"
    assert err == [
        f"claimlink: error: artifact 'result table': {table} does not match the lock"
    ]


def test_missing_artifact_fails(project, capsys):
    (project / "artifacts" / "result-table.tex").unlink()

    code, err = run(capsys)

    assert code == 1
    assert "artifact 'result table': file not found" in err[0]


def test_stale_export_fails(project, capsys):
    claims = project / "paper" / "claimlink" / "claims.tex"
    claims.write_text(claims.read_text(encoding="utf-8").replace("{42}", "{41}"))
    lock = project / "claim-lock.json"
    lock.write_text(lock.read_text(encoding="utf-8").replace("42", "43"))

    code, err = run(capsys, "--export", "paper")

    assert code == 1
    claims = Path("paper/claimlink/claims.tex")
    assert err == [f"claimlink: error: {claims} is stale, run claimlink export"]


def test_missing_export_fails(project, capsys):
    code, err = run(capsys, "--export", "elsewhere")

    assert code == 1
    assert err[0].startswith("claimlink: error:")


def test_export_from_another_version_fails(project, capsys):
    claims = project / "paper" / "claimlink" / "claims.tex"
    text = claims.read_text(encoding="utf-8")
    claims.write_text(text.replace(f"CLAIMLINK {latex.VERSION}.", "CLAIMLINK 0.1.0."))

    tex = Path("paper/claimlink/claims.tex")
    error = f"{tex} was exported by ClaimLink 0.1.0, this is {latex.VERSION}"
    assert run(capsys, "--export", "paper") == (1, [f"claimlink: error: {error}"])


def test_stale_usage_fails_without_unused_warnings(project, capsys):
    usage = write_usage(project / "main.json", lock_hash="0" * 64)

    code, err = run(capsys, usage)

    assert code == 1
    assert err == [
        f"claimlink: error: {usage} is stale, rebuild the paper and run claimlink usage"
    ]


def test_unused_entries_warn(project, capsys):
    main_usage = write_usage(project / "main.json", "papers")
    supplement = write_usage(project / "supplement.json")

    assert run(capsys, main_usage, supplement) == (
        0,
        ["claimlink: warning: unused artifact 'result table'"],
    )


def test_malformed_usage_fails(project, capsys):
    (project / "main.json").write_text("{}", encoding="utf-8")

    code, err = run(capsys, "main.json")

    assert code == 1
    assert err[0].startswith("claimlink: error: main.json: not a usage record")


def test_missing_lock_fails(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)

    code, err = run(capsys)

    assert code == 1
    assert "file not found" in err[0]
