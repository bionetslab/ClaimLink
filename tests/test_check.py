import json
from pathlib import Path

import pytest

from claimlink import artifact, claim, latex, storage
from claimlink.cli import main


@pytest.fixture
def exported(project: Path) -> Path:
    claim("papers", 42)
    artifact("results", "TABLE")
    assert main(["export", "--output", "paper"]) == 0
    return project


def usage(path: str, *claims: str, lock_hash: str | None = None) -> str:
    current = storage.fingerprint(storage.load(Path("claim-lock.json")))
    record = {"lock_hash": lock_hash or current, "uses": [{"claim": c} for c in claims]}
    Path(path).write_text(json.dumps(record), encoding="utf-8")
    return path


def edit(path: str, old: str, new: str) -> None:
    file = Path(path)
    file.write_text(
        file.read_text(encoding="utf-8").replace(old, new), encoding="utf-8"
    )


def consistent():
    return ["--export", "paper", usage("main.json", "papers", "results")]


def lock_only():
    return []


def edited_artifact():
    Path("artifacts/results.tex").write_text("EDITED", encoding="utf-8")
    return []


def deleted_artifact():
    Path("artifacts/results.tex").unlink()
    return []


def stale_export():
    claim("papers", 43)
    return ["--export", "paper"]


def other_version():
    edit(
        "paper/claimlink/claims.tex", f"CLAIMLINK {latex.VERSION}.", "CLAIMLINK 0.1.0."
    )
    return ["--export", "paper"]


def stale_usage():
    return [usage("main.json", "papers", lock_hash="0" * 64)]


def unused_artifact():
    return [usage("main.json", "papers"), usage("supplement.json")]


CASES = [
    (consistent, 0, []),
    (lock_only, 0, []),
    (edited_artifact, 1, ["error: artifact 'results': ", "does not match the lock"]),
    (deleted_artifact, 1, ["error: artifact 'results': file not found"]),
    (stale_export, 1, ["error: paper/claimlink/claims.tex is stale"]),
    (other_version, 1, [f"exported by ClaimLink 0.1.0, this is {latex.VERSION}"]),
    (stale_usage, 1, ["error: main.json is stale, rebuild the paper"]),
    (unused_artifact, 0, ["warning: unused artifact 'results'"]),
]


@pytest.mark.parametrize(
    ("setup", "code", "fragments"), CASES, ids=[setup.__name__ for setup, *_ in CASES]
)
def test_check(exported, capsys, setup, code, fragments):
    args = setup()
    capsys.readouterr()

    assert main(["check", *args]) == code

    lines = capsys.readouterr().err.splitlines()
    assert len(lines) == (1 if fragments else 0)
    assert all(fragment in "".join(lines) for fragment in fragments)


@pytest.mark.parametrize(
    ("args", "fragment"),
    [
        (["--lock", "missing.json"], "missing.json: file not found"),
        (["--export", "elsewhere"], "elsewhere/claimlink/claims.tex"),
        (["main.json"], "main.json: not a usage record"),
    ],
)
def test_check_rejects_unreadable_inputs(exported, capsys, args, fragment):
    Path("main.json").write_text("{}", encoding="utf-8")

    assert main(["check", *args]) == 1
    assert fragment in capsys.readouterr().err
