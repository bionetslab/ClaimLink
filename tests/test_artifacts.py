"""Tests for saving figures and tables as tracked artifacts."""

import hashlib
import inspect
import sys
import warnings
from pathlib import Path
from types import SimpleNamespace

import pytest

import claimlink.artifacts as artifacts_module
from claimlink import ArtifactRecord, artifact, claim
from claimlink.errors import (
    ArtifactError,
    ClaimLocationUnavailableWarning,
)
from claimlink.storage import load, save

LOCK = "claim-lock.json"


@pytest.fixture(autouse=True)
def _isolated_project(tmp_path, monkeypatch):
    monkeypatch.delenv("CLAIMLINK_ROOT", raising=False)
    monkeypatch.setenv("CLAIMLINK_VERBOSE", "true")
    monkeypatch.chdir(tmp_path)
    return tmp_path


class _Payload:
    data = b"payload"

    def __init__(self, data=None):
        if data is not None:
            self.data = data
        self.calls = []

    def _record(self, path, **kwargs):
        self.calls.append((Path(path), kwargs))
        Path(path).write_bytes(self.data)


class SavefigPayload(_Payload):
    def savefig(self, path, **kwargs):
        self._record(path, **kwargs)


class WriteImagePayload(_Payload):
    def write_image(self, path, **kwargs):
        self._record(path, **kwargs)


class ToLatexPayload(_Payload):
    def to_latex(self, path, **kwargs):
        self._record(path, **kwargs)


class StrictToLatexPayload(_Payload):
    def to_latex(self, path, *, index=True):
        self._record(path)


class SavefigAndSavePayload(_Payload):
    def savefig(self, path, **kwargs):
        self._record(path, **kwargs)

    def save(self, path, **kwargs):
        raise AssertionError("save() must not be used when savefig() exists")


class LatexAndSavePayload(_Payload):
    def to_latex(self, path, **kwargs):
        self._record(path, **kwargs)

    def save(self, path, **kwargs):
        raise AssertionError("save() must not be used when to_latex() exists")


class SavePayload(_Payload):
    def save(self, path, **kwargs):
        self._record(path, **kwargs)


class UnsupportedPayload:
    pass


class FailingSavefigPayload(SavefigPayload):
    def savefig(self, path, **kwargs):
        Path(path).write_bytes(b"partial")
        raise RuntimeError("save failed")


@pytest.mark.parametrize(
    ("payload_cls", "suffix"),
    [
        (SavefigPayload, "pdf"),
        (WriteImagePayload, "pdf"),
        (ToLatexPayload, "tex"),
        (SavePayload, "pdf"),
    ],
)
def test_each_saver_uses_its_default_suffix(tmp_path, payload_cls, suffix):
    payload = payload_cls(b"saved")

    path = artifact("Figure One", payload).path

    assert path == tmp_path / "artifacts" / f"figure-one.{suffix}"
    assert path.read_bytes() == b"saved"
    temp_path, kwargs = payload.calls[0]
    assert kwargs == {}
    assert temp_path.parent == tmp_path / "artifacts"
    assert temp_path.suffix == f".{suffix}"
    assert not temp_path.exists()


def test_artifact_returns_record_matching_lock(tmp_path):
    record = artifact("Figure One", SavefigPayload(b"saved"))

    entry = load(tmp_path / LOCK)["artifacts"]["Figure One"]
    assert isinstance(record, ArtifactRecord)
    assert record.name == "Figure One"
    assert record.key == "figure-one"
    assert record.path == tmp_path / entry["path"]
    assert record.sha256 == entry["file"]["sha256"]
    assert record.size == entry["file"]["size"]


def test_artifact_record_is_path_like_and_displays_nothing(tmp_path):
    record = artifact("Figure One", SavefigPayload(b"saved"))

    assert Path(record) == record.path
    with open(record, "rb") as handle:
        assert handle.read() == b"saved"
    assert record._ipython_display_() is None
    assert repr(record) == "ArtifactRecord('Figure One', artifacts/figure-one.pdf)"
    assert str(tmp_path) not in repr(record)


def test_string_payload_writes_utf8_tex(tmp_path):
    path = artifact("Raw Table", "größe & 1\n").path

    assert path == tmp_path / "artifacts" / "raw-table.tex"
    assert path.read_bytes() == "größe & 1\n".encode()

    registry = load(tmp_path / LOCK)
    assert registry["artifacts"]["Raw Table"]["file"] == {
        "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        "size": len(path.read_bytes()),
    }


def test_save_options_are_forwarded_and_format_overrides_suffix(tmp_path):
    payload = SavefigPayload()

    path = artifact("Plot", payload, format=".PNG", dpi=300, bbox_inches="tight").path

    assert path.name == "plot.png"
    temp_path, kwargs = payload.calls[0]
    assert kwargs == {"format": "png", "dpi": 300, "bbox_inches": "tight"}
    assert temp_path.suffix == ".png"


@pytest.mark.parametrize(
    ("payload_cls", "suffix"),
    [(WriteImagePayload, "svg"), (SavePayload, "jpg")],
)
def test_format_overrides_other_savers(tmp_path, payload_cls, suffix):
    path = artifact("Graph", payload_cls(), format=suffix).path
    assert path.name == f"graph.{suffix}"


def test_to_latex_exports_tex_and_rejects_other_formats(tmp_path):
    payload = ToLatexPayload(b"\\begin{tabular}data\\end{tabular}")

    path = artifact("Results Table", payload, format=".TEX").path

    assert path.name == "results-table.tex"
    assert path.read_bytes() == b"\\begin{tabular}data\\end{tabular}"
    assert payload.calls[0][1] == {}

    with pytest.raises(ArtifactError, match="tex"):
        artifact("Other Table", ToLatexPayload(), format="pdf")
    assert not (tmp_path / "artifacts" / "other-table.pdf").exists()


@pytest.mark.parametrize("fmt", ["tex", ".TEX"])
def test_to_latex_strict_saver_never_receives_format(tmp_path, fmt):
    payload = StrictToLatexPayload()

    path = artifact("Strict Table", payload, format=fmt).path

    assert path.name == "strict-table.tex"
    temp_path, kwargs = payload.calls[0]
    assert kwargs == {}
    assert temp_path.suffix == ".tex"


def test_to_latex_strict_saver_rejects_other_format_before_calling(tmp_path):
    payload = StrictToLatexPayload()

    with pytest.raises(ArtifactError, match="tex"):
        artifact("Strict Table", payload, format="pdf")

    assert payload.calls == []
    assert not (tmp_path / LOCK).exists()
    assert not (tmp_path / "artifacts").exists()


def test_format_none_uses_default_suffix_and_is_not_forwarded(tmp_path):
    payload = SavefigPayload()

    path = artifact("Figure", payload, format=None).path

    assert path.name == "figure.pdf"
    assert payload.calls[0][1] == {}


@pytest.mark.parametrize("fmt", ["", " ", "a/b", "tar.gz", "x\0"])
def test_invalid_format_raises_and_writes_nothing(tmp_path, fmt):
    with pytest.raises(ArtifactError, match="invalid artifact format"):
        artifact("Figure", SavefigPayload(), format=fmt)

    assert not (tmp_path / LOCK).exists()
    assert not (tmp_path / "artifacts").exists()


def test_detection_order_prefers_savefig_over_save(tmp_path):
    payload = SavefigAndSavePayload()

    path = artifact("Figure", payload).path

    assert path.name == "figure.pdf"
    assert payload.calls[0][1] == {}


def test_detection_order_prefers_to_latex_over_save(tmp_path):
    payload = LatexAndSavePayload()

    path = artifact("Table", payload).path

    assert path.name == "table.tex"
    assert payload.calls[0][1] == {}


@pytest.mark.parametrize("options", [{"format": "tex"}, {"dpi": 300}])
def test_string_payload_rejects_save_options(tmp_path, options):
    with pytest.raises(ArtifactError, match="save options"):
        artifact("Raw Table", "text", **options)
    assert not (tmp_path / LOCK).exists()


def test_lock_record_has_contract_fields_hash_and_location(tmp_path):
    payload = SavefigPayload(b"abc")

    line = inspect.currentframe().f_lineno + 1
    path = artifact("Figure One", payload, description="A plot").path

    record = load(tmp_path / LOCK)["artifacts"]["Figure One"]
    assert list(record) == [
        "name",
        "path",
        "description",
        "location",
        "file",
        "created_at",
        "updated_at",
    ]
    assert record["name"] == "Figure One"
    assert record["path"] == "artifacts/figure-one.pdf"
    assert record["description"] == "A plot"
    assert record["file"] == {
        "sha256": hashlib.sha256(b"abc").hexdigest(),
        "size": 3,
    }
    assert record["created_at"] == record["updated_at"]
    assert len(record["updated_at"]) == 20
    assert record["location"]["type"] == "script"
    assert (
        Path(record["location"]["file"]).as_posix().endswith("tests/test_artifacts.py")
    )
    assert record["location"]["line"] == line
    assert path == tmp_path / record["path"]
    assert "kind" not in record
    assert "format" not in record
    assert "bytes" not in record


def test_reregistration_preserves_created_at_and_overwrites_file(tmp_path):
    path = artifact("Figure", SavefigPayload(b"one")).path
    lock = tmp_path / LOCK
    registry = load(lock)
    registry["artifacts"]["Figure"]["created_at"] = "2000-01-01T00:00:00Z"
    registry["artifacts"]["Figure"]["updated_at"] = "2000-01-01T00:00:00Z"
    save(lock, registry)

    second = artifact("Figure", SavefigPayload(b"two")).path

    record = load(lock)["artifacts"]["Figure"]
    assert second == path
    assert path.read_bytes() == b"two"
    assert record["created_at"] == "2000-01-01T00:00:00Z"
    assert record["updated_at"] != "2000-01-01T00:00:00Z"
    assert record["file"]["size"] == 3
    assert sorted(p.name for p in (tmp_path / "artifacts").iterdir()) == ["figure.pdf"]


def test_reregistration_updates_path_when_format_changes(tmp_path):
    artifact("Figure", SavefigPayload(), format="pdf")

    path = artifact("Figure", SavefigPayload(), format="png").path

    assert path.name == "figure.png"
    assert load(tmp_path / LOCK)["artifacts"]["Figure"]["path"] == (
        "artifacts/figure.png"
    )


def test_location_is_refreshed_on_reregistration(tmp_path, monkeypatch):
    first = {"type": "script", "file": "a.py", "line": 1}
    second = {"type": "script", "file": "b.py", "line": 2}
    locations = iter([first, second])
    monkeypatch.setattr(
        artifacts_module,
        "location",
        SimpleNamespace(detect_location=lambda root: (next(locations), [])),
    )

    artifact("Moving", SavefigPayload())
    lock = tmp_path / LOCK
    registry = load(lock)
    registry["artifacts"]["Moving"]["updated_at"] = "2000-01-01T00:00:00Z"
    save(lock, registry)

    artifact("Moving", SavefigPayload())

    record = load(lock)["artifacts"]["Moving"]
    assert record["location"] == second
    assert record["updated_at"] != "2000-01-01T00:00:00Z"


def _fixed_location(monkeypatch, location):
    monkeypatch.setattr(
        artifacts_module,
        "location",
        SimpleNamespace(detect_location=lambda root: (location, [])),
    )


def test_unchanged_reregistration_keeps_updated_at(tmp_path, monkeypatch):
    _fixed_location(monkeypatch, {"type": "script", "file": "a.py", "line": 1})
    artifact("Stable", SavefigPayload(b"same"))
    lock = tmp_path / LOCK
    registry = load(lock)
    registry["artifacts"]["Stable"]["updated_at"] = "2000-01-01T00:00:00Z"
    save(lock, registry)

    artifact("Stable", SavefigPayload(b"same"))

    assert load(lock)["artifacts"]["Stable"]["updated_at"] == "2000-01-01T00:00:00Z"

    artifact("Stable", SavefigPayload(b"different"))

    assert load(lock)["artifacts"]["Stable"]["updated_at"] != "2000-01-01T00:00:00Z"


def test_description_change_refreshes_updated_at(tmp_path, monkeypatch):
    _fixed_location(monkeypatch, {"type": "script", "file": "a.py", "line": 1})
    artifact("Stable", SavefigPayload(b"same"), description="first")
    lock = tmp_path / LOCK
    registry = load(lock)
    registry["artifacts"]["Stable"]["updated_at"] = "2000-01-01T00:00:00Z"
    save(lock, registry)

    artifact("Stable", SavefigPayload(b"same"), description="second")

    record = load(lock)["artifacts"]["Stable"]
    assert record["description"] == "second"
    assert record["updated_at"] != "2000-01-01T00:00:00Z"


@pytest.mark.parametrize(
    ("created_at", "updated_at"),
    [(None, 12345), ("1999-01-01T00:00:00Z", "")],
    ids=["missing-created", "empty-updated"],
)
def test_invalid_timestamps_are_healed(tmp_path, monkeypatch, created_at, updated_at):
    _fixed_location(monkeypatch, {"type": "script", "file": "a.py", "line": 1})
    artifact("Clock", SavefigPayload())
    lock = tmp_path / LOCK
    registry = load(lock)
    registry["artifacts"]["Clock"]["created_at"] = created_at
    registry["artifacts"]["Clock"]["updated_at"] = updated_at
    save(lock, registry)

    artifact("Clock", SavefigPayload())

    record = load(lock)["artifacts"]["Clock"]
    assert len(record["created_at"]) == 20
    assert len(record["updated_at"]) == 20
    assert record["created_at"] <= record["updated_at"]


def test_unavailable_location_is_quiet_by_default(tmp_path, monkeypatch):
    monkeypatch.setenv("CLAIMLINK_VERBOSE", "false")
    monkeypatch.setattr(
        artifacts_module,
        "location",
        SimpleNamespace(
            detect_location=lambda root: (
                {"type": "script", "file": None, "line": 1},
                ["source file is not available"],
            )
        ),
    )

    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        artifact("Lonely", SavefigPayload())

    assert caught == []


def test_claim_key_collision_is_rejected(tmp_path):
    claim("figure-one", 1)

    with pytest.raises(ArtifactError, match="claim"):
        artifact("Figure One", SavefigPayload())

    assert not (tmp_path / "artifacts").exists()


def test_claim_name_with_same_derived_key_is_rejected(tmp_path):
    claim("Figure One", 1)

    with pytest.raises(ArtifactError, match="claim"):
        artifact("figure-one", SavefigPayload())

    assert not (tmp_path / "artifacts").exists()


def test_different_artifact_name_with_same_key_is_rejected(tmp_path):
    artifact("Figure One", SavefigPayload())

    with pytest.raises(ArtifactError, match="artifact"):
        artifact("figure-one", SavefigPayload())

    assert len(load(tmp_path / LOCK)["artifacts"]) == 1


def test_existing_untracked_target_is_not_overwritten(tmp_path):
    directory = tmp_path / "artifacts"
    directory.mkdir()
    target = directory / "figure.pdf"
    target.write_bytes(b"keep")

    with pytest.raises(ArtifactError, match="untracked"):
        artifact("Figure", SavefigPayload())

    assert target.read_bytes() == b"keep"
    assert not (tmp_path / LOCK).exists()


@pytest.mark.skipif(sys.platform == "win32", reason="symlinks need privileges")
def test_dangling_symlink_target_is_refused(tmp_path):
    directory = tmp_path / "artifacts"
    directory.mkdir()
    (directory / "figure.pdf").symlink_to(tmp_path / "missing.pdf")

    with pytest.raises(ArtifactError, match="untracked"):
        artifact("Figure", SavefigPayload())

    assert not (tmp_path / LOCK).exists()


def test_name_without_usable_key_raises_artifact_error(tmp_path):
    with pytest.raises(ArtifactError, match="!!!"):
        artifact("!!!", SavefigPayload())

    assert not (tmp_path / LOCK).exists()
    assert not (tmp_path / "artifacts").exists()


@pytest.mark.parametrize(
    ("args", "kwargs", "exc", "fragment"),
    [
        ((123, "text"), {}, TypeError, "artifact name"),
        (("", "text"), {}, ValueError, "must not be empty"),
        (("   \t ", "text"), {}, ValueError, "must not be empty"),
        (("ok", "text"), {"description": []}, TypeError, "description"),
    ],
)
def test_invalid_arguments_leave_file_untouched(tmp_path, args, kwargs, exc, fragment):
    with pytest.raises(exc) as excinfo:
        artifact(*args, **kwargs)
    assert fragment in str(excinfo.value)
    assert not (tmp_path / LOCK).exists()


@pytest.mark.parametrize("field", ["name", "description"])
def test_unpaired_surrogate_raises_and_writes_nothing(tmp_path, field):
    args = ("bad\ud800" if field == "name" else "ok", "text")
    kwargs = {"description": "bad\ud800"} if field == "description" else {}

    with pytest.raises(ValueError) as excinfo:
        artifact(*args, **kwargs)

    assert f"artifact {field} is not valid UTF-8" in str(excinfo.value)
    assert not (tmp_path / LOCK).exists()


def test_unsupported_payload_raises_and_writes_nothing(tmp_path):
    with pytest.raises(TypeError, match="unsupported artifact payload"):
        artifact("Bad", UnsupportedPayload())
    with pytest.raises(TypeError, match="unsupported artifact payload"):
        artifact("Path", tmp_path / "figure.pdf")

    assert not (tmp_path / LOCK).exists()
    assert not (tmp_path / "artifacts").exists()


def test_saver_failure_removes_temp_file_and_writes_no_lock(tmp_path):
    with pytest.raises(RuntimeError, match="save failed"):
        artifact("Broken", FailingSavefigPayload())

    assert list((tmp_path / "artifacts").iterdir()) == []
    assert not (tmp_path / LOCK).exists()


def test_replace_failure_removes_temp_file(tmp_path, monkeypatch):
    def fail(src, dst):
        raise OSError("replace failed")

    monkeypatch.setattr(artifacts_module.os, "replace", fail)

    with pytest.raises(OSError, match="replace failed"):
        artifact("Broken", SavefigPayload())

    assert list((tmp_path / "artifacts").iterdir()) == []
    assert not (tmp_path / LOCK).exists()


def test_lock_save_failure_removes_new_target_and_allows_retry(tmp_path, monkeypatch):
    real_save = artifacts_module.storage.save

    def fail(*args, **kwargs):
        raise OSError("lock save failed")

    monkeypatch.setattr(artifacts_module.storage, "save", fail)

    with pytest.raises(OSError, match="lock save failed"):
        artifact("Figure", SavefigPayload(b"first"))

    assert not (tmp_path / "artifacts" / "figure.pdf").exists()
    assert list((tmp_path / "artifacts").iterdir()) == []

    monkeypatch.setattr(artifacts_module.storage, "save", real_save)
    path = artifact("Figure", SavefigPayload(b"retry")).path

    assert path.name == "figure.pdf"
    assert path.read_bytes() == b"retry"


def test_lock_save_failure_on_format_change_removes_new_target(tmp_path, monkeypatch):
    real_save = artifacts_module.storage.save
    pdf = artifact("Figure", SavefigPayload(b"pdf")).path

    def fail(*args, **kwargs):
        raise OSError("lock save failed")

    monkeypatch.setattr(artifacts_module.storage, "save", fail)

    with pytest.raises(OSError, match="lock save failed"):
        artifact("Figure", SavefigPayload(b"png"), format="png")

    assert not (tmp_path / "artifacts" / "figure.png").exists()
    assert pdf.read_bytes() == b"pdf"
    assert load(tmp_path / LOCK)["artifacts"]["Figure"]["path"] == (
        "artifacts/figure.pdf"
    )

    monkeypatch.setattr(artifacts_module.storage, "save", real_save)
    path = artifact("Figure", SavefigPayload(b"new"), format="png").path

    assert path.name == "figure.png"
    assert path.read_bytes() == b"new"
    assert load(tmp_path / LOCK)["artifacts"]["Figure"]["path"] == (
        "artifacts/figure.png"
    )


def test_unavailable_location_warns_with_artifact_name(tmp_path, monkeypatch):
    monkeypatch.setattr(
        artifacts_module,
        "location",
        SimpleNamespace(
            detect_location=lambda root: (
                {"type": "script", "file": None, "line": 1},
                ["source file is not available"],
            )
        ),
    )

    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        artifact("Lonely", SavefigPayload())

    messages = [
        str(w.message)
        for w in caught
        if issubclass(w.category, ClaimLocationUnavailableWarning)
    ]
    assert messages == ["Artifact 'Lonely': source file is not available."]
