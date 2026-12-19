import hashlib
import inspect
import os
import sys
import warnings
from pathlib import Path

import pytest

from claimlink import ArtifactRecord, artifact, claim, storage
from claimlink.errors import ArtifactError, ClaimLocationUnavailableWarning

OLD = "1999-01-01T00:00:00Z"


def payload(*methods: str, data: bytes = b"saved", fail: bool = False) -> object:
    calls: list[tuple[str, str, dict]] = []

    def method(name: str):
        def save(self: object, path: str, **options: object) -> None:
            calls.append((name, Path(path).suffix, options))
            Path(path).write_bytes(data)
            if fail:
                raise RuntimeError("save failed")

        return save

    instance = type("Payload", (), {name: method(name) for name in methods})()
    instance.calls = calls
    return instance


def entry(project: Path, name: str) -> dict:
    return storage.load(project / "claim-lock.json")["artifacts"][name]


def files(project: Path) -> list[str]:
    return sorted(path.name for path in (project / "artifacts").iterdir())


def snapshot(project: Path) -> dict[str, bytes | None]:
    return {
        str(path.relative_to(project)): path.read_bytes() if path.is_file() else None
        for path in sorted(project.rglob("*"))
    }


@pytest.mark.parametrize(
    ("methods", "options", "used", "suffix", "forwarded"),
    [
        (("savefig",), {}, "savefig", "pdf", {}),
        (("write_image",), {}, "write_image", "pdf", {}),
        (("to_latex",), {}, "to_latex", "tex", {}),
        (("save",), {}, "save", "pdf", {}),
        (("savefig", "save"), {}, "savefig", "pdf", {}),
        (("to_latex", "save"), {}, "to_latex", "tex", {}),
        (("savefig",), {"format": None}, "savefig", "pdf", {}),
        (
            ("savefig",),
            {"format": ".PNG", "dpi": 300},
            "savefig",
            "png",
            {"format": "png", "dpi": 300},
        ),
        (("write_image",), {"format": "svg"}, "write_image", "svg", {"format": "svg"}),
        (("save",), {"format": "jpg"}, "save", "jpg", {"format": "jpg"}),
        (("to_latex",), {"format": ".TEX"}, "to_latex", "tex", {}),
    ],
)
def test_artifact_picks_saver_and_suffix(
    project, methods, options, used, suffix, forwarded
):
    figure = payload(*methods)

    record = artifact("Plot", figure, **options)

    assert record.path == project / "artifacts" / f"plot.{suffix}"
    assert record.path.read_bytes() == b"saved"
    assert figure.calls == [(used, f".{suffix}", forwarded)]
    assert files(project) == [f"plot.{suffix}"]


def test_artifact_writes_a_full_record(project):
    line = inspect.currentframe().f_lineno + 1
    record = artifact("Raw Table", "größe & 1\n", description="A table")

    data = "größe & 1\n".encode()
    stored = entry(project, "Raw Table")
    location = stored.pop("location")
    created = stored.pop("created_at")
    assert stored == {
        "name": "Raw Table",
        "path": "artifacts/raw-table.tex",
        "description": "A table",
        "file": {"sha256": hashlib.sha256(data).hexdigest(), "size": len(data)},
        "updated_at": created,
    }
    assert (location["file"].endswith("test_artifacts.py"), location["line"]) == (
        True,
        line,
    )
    assert isinstance(record, ArtifactRecord)
    assert (record.key, record.sha256, record.size) == (
        "raw-table",
        hashlib.sha256(data).hexdigest(),
        len(data),
    )
    assert Path(record).read_bytes() == data
    assert repr(record) == "ArtifactRecord('Raw Table', artifacts/raw-table.tex)"
    assert record._ipython_display_() is None


@pytest.mark.parametrize(
    ("name", "content", "options", "error", "match"),
    [
        ("Plot", payload("to_latex"), {"format": "pdf"}, ArtifactError, "'tex' format"),
        (
            "Plot",
            payload("savefig"),
            {"format": ""},
            ArtifactError,
            "invalid artifact format",
        ),
        (
            "Plot",
            payload("savefig"),
            {"format": "a/b"},
            ArtifactError,
            "invalid artifact format",
        ),
        (
            "Plot",
            payload("savefig"),
            {"format": "tar.gz"},
            ArtifactError,
            "invalid artifact format",
        ),
        (
            "Plot",
            payload("savefig"),
            {"format": "x\0"},
            ArtifactError,
            "invalid artifact format",
        ),
        ("Plot", "text", {"format": "tex"}, ArtifactError, "save options"),
        ("Plot", "text", {"dpi": 300}, ArtifactError, "save options"),
        ("Plot", object(), {}, TypeError, "unsupported artifact payload type: object"),
        ("Plot", Path("figure.pdf"), {}, TypeError, "unsupported artifact payload"),
        ("!!!", "text", {}, ArtifactError, "no characters usable for a key"),
        (123, "text", {}, TypeError, "name must be a string, got int"),
        (" \t", "text", {}, ValueError, "must not be empty"),
        (
            "Plot",
            "text",
            {"description": []},
            TypeError,
            "description must be a string",
        ),
    ],
)
def test_invalid_artifact_writes_nothing(project, name, content, options, error, match):
    with pytest.raises(error, match=match):
        artifact(name, content, **options)

    assert getattr(content, "calls", []) == []
    assert not (project / "claim-lock.json").exists()
    assert not (project / "artifacts").exists()


@pytest.mark.parametrize(
    ("first", "second", "bumped"),
    [
        ({"content": "same"}, {"content": "same"}, False),
        ({"content": "one"}, {"content": "two"}, True),
        (
            {"content": "x", "description": "old"},
            {"content": "x", "description": "new"},
            True,
        ),
        (
            {"content": payload("savefig")},
            {"content": payload("savefig"), "format": "png"},
            True,
        ),
    ],
)
def test_updated_at_follows_content(project, first, second, bumped):
    artifact("Plot", first.pop("content"), **first)
    registry = storage.load(project / "claim-lock.json")
    registry["artifacts"]["Plot"].update(created_at=OLD, updated_at=OLD)
    storage.save(project / "claim-lock.json", registry)

    record = artifact("Plot", second.pop("content"), **second)

    stored = entry(project, "Plot")
    assert stored["created_at"] == OLD
    assert (stored["updated_at"] != OLD) is bumped
    assert stored["path"] == f"artifacts/{record.path.name}"


@pytest.mark.parametrize("broken", [{"created_at": None}, {"updated_at": ""}])
def test_artifact_repairs_damaged_timestamps(project, broken):
    artifact("Plot", "x")
    registry = storage.load(project / "claim-lock.json")
    registry["artifacts"]["Plot"].update(broken)
    storage.save(project / "claim-lock.json", registry)

    artifact("Plot", "x")

    stored = entry(project, "Plot")
    assert len(stored["created_at"]) == len(stored["updated_at"]) == 20


def claim_first(project: Path) -> None:
    claim("figure-one", 1)


def claim_name_first(project: Path) -> None:
    claim("Figure One", 1)


def artifact_first(project: Path) -> None:
    artifact("figure-one", "x")


def untracked_file(project: Path) -> None:
    (project / "artifacts").mkdir()
    (project / "artifacts" / "figure-one.tex").write_text("keep", encoding="utf-8")


def dangling_symlink(project: Path) -> None:
    (project / "artifacts").mkdir()
    (project / "artifacts" / "figure-one.tex").symlink_to(project / "missing.tex")


@pytest.mark.parametrize(
    ("setup", "match"),
    [
        (claim_first, "collides with claim 'figure-one'"),
        (claim_name_first, "collides with claim 'Figure One'"),
        (artifact_first, "collides with artifact 'figure-one'"),
        (untracked_file, "refusing to overwrite untracked"),
        pytest.param(
            dangling_symlink,
            "refusing to overwrite untracked",
            marks=pytest.mark.skipif(sys.platform == "win32", reason="symlinks"),
        ),
    ],
)
def test_artifact_never_overwrites_another_entry(project, setup, match):
    setup(project)
    before = snapshot(project)

    with pytest.raises(ArtifactError, match=match):
        artifact("Figure One", "new")

    assert snapshot(project) == before


def test_unkeyable_claim_names_do_not_block_artifacts(project):
    claim("!!!", 1)

    assert artifact("Plot", "x").key == "plot"


def test_format_change_replaces_the_old_file(project):
    for options in ({}, {"format": "png"}, {}):
        artifact("Plot", payload("savefig"), **options)

    assert files(project) == ["plot.pdf"]


def failing(target: object, attribute: str):
    def fail(*args: object, **kwargs: object) -> None:
        raise OSError(f"{attribute} failed")

    return target, attribute, fail


def replace_into_artifacts(src: str, dst: Path) -> None:
    if Path(dst).parent.name == "artifacts":
        raise OSError("replace failed")
    real_replace(src, dst)


real_replace = os.replace


@pytest.mark.parametrize(
    ("patch", "options"),
    [
        (None, {}),
        ((os, "replace", replace_into_artifacts), {}),
        (failing(storage, "save"), {}),
        (failing(storage, "save"), {"format": "png"}),
    ],
    ids=["saver", "replace", "lock", "lock-on-format-change"],
)
def test_failed_save_leaves_the_previous_state(project, monkeypatch, patch, options):
    artifact("Plot", payload("savefig", data=b"old"))
    before = snapshot(project)

    with monkeypatch.context() as patched, pytest.raises((OSError, RuntimeError)):
        if patch:
            patched.setattr(*patch)
        artifact("Plot", payload("savefig", data=b"new", fail=patch is None), **options)

    assert snapshot(project) == before
    retry = artifact("Plot", payload("savefig", data=b"retry"), **options)
    assert retry.path.read_bytes() == b"retry"


@pytest.mark.parametrize("verbose", ["true", ""])
def test_unknown_location_warns_only_when_verbose(project, monkeypatch, verbose):
    monkeypatch.setenv("CLAIMLINK_VERBOSE", verbose)

    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        code = compile("artifact('Plot', 'x')", "<string>", "exec")
        exec(code, {"artifact": artifact})  # noqa: S102

    messages = [
        str(w.message) for w in caught if w.category is ClaimLocationUnavailableWarning
    ]
    assert messages == (
        ["Artifact 'Plot': source file is not available."] if verbose else []
    )
