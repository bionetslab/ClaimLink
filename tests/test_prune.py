import json

import pytest

from claimlink import prune, storage


@pytest.fixture(autouse=True)
def fresh_run(monkeypatch):
    monkeypatch.setattr(prune, "_written", {"claims": set(), "artifacts": set()})


def at(file: str | None) -> dict:
    return {"value": 1, "location": None if file is None else {"file": file}}


def table(path: str, file: str) -> dict:
    return {
        "name": path,
        "path": path,
        "description": None,
        "file": {},
        "location": {"file": file},
    }


def test_prune_removes_what_this_run_did_not_write(project):
    for path in ("artifacts/old.tex", "elsewhere/keep.tex"):
        (project / path).parent.mkdir(exist_ok=True)
        (project / path).write_text("x", encoding="utf-8")
    registry = {
        "claims": {
            "kept": at("nb.ipynb"),
            "dropped": at("nb.ipynb"),
            "other": at("other.ipynb"),
            "unlocated": at(None),
        },
        "artifacts": {
            "old": table("artifacts/old.tex", "nb.ipynb"),
            "outside": table("elsewhere/keep.tex", "nb.ipynb"),
            "written": table("artifacts/written.tex", "nb.ipynb"),
        },
    }
    storage.save(project / "claim-lock.json", registry)
    prune.record("claims", "kept")
    prune.record("artifacts", "written")

    removed = prune.prune(str(project / "nb.ipynb"))

    assert removed == [
        ("claim", "dropped"),
        ("artifact", "old"),
        ("artifact", "outside"),
    ]
    lock = storage.load(project / "claim-lock.json")
    assert sorted(lock["claims"]) == ["kept", "other", "unlocated"]
    assert list(lock["artifacts"]) == ["written"]
    assert not (project / "artifacts/old.tex").exists()
    assert (project / "elsewhere/keep.tex").exists()


def test_prune_without_stale_entries_writes_nothing(project):
    lock = project / "claim-lock.json"
    lock.write_text(json.dumps({"claims": {"kept": at("nb.ipynb")}}), encoding="utf-8")
    before = lock.read_bytes()
    prune.record("claims", "kept")

    assert prune.prune("nb.ipynb") == []
    assert lock.read_bytes() == before
