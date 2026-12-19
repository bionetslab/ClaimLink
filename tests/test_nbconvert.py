"""Integration tests for the nbconvert preprocessor."""

import hashlib
import json
import sys

import pytest

nbformat = pytest.importorskip("nbformat")
pytest.importorskip("nbconvert")
pytest.importorskip("ipykernel")

from claimlink.nbconvert import ClaimLinkPreprocessor
from claimlink.storage import load


@pytest.fixture(autouse=True)
def _isolated_project(tmp_path, monkeypatch):
    monkeypatch.delenv("CLAIMLINK_ROOT", raising=False)
    monkeypatch.chdir(tmp_path)


@pytest.fixture
def kernel_name(tmp_path, monkeypatch):
    spec = tmp_path / "data" / "kernels" / "claimlink-test"
    spec.mkdir(parents=True)
    (spec / "kernel.json").write_text(
        json.dumps(
            {
                "argv": [
                    sys.executable,
                    "-m",
                    "ipykernel_launcher",
                    "-f",
                    "{connection_file}",
                ],
                "display_name": "claimlink test",
                "language": "python",
                "env": {"CLAIMLINK_VERBOSE": "true"},
            }
        )
    )
    monkeypatch.setenv("JUPYTER_PATH", str(tmp_path / "data"))
    return "claimlink-test"


def _execute(cells, path, kernel_name, resources=None, **options):
    nb = nbformat.v4.new_notebook(cells=cells)
    nbformat.write(nb, path / "experiment.ipynb")
    ClaimLinkPreprocessor(kernel_name=kernel_name, timeout=60, **options).preprocess(
        nb, resources
    )
    return nb, load(path / "claim-lock.json")["claims"]


def _code(source):
    return nbformat.v4.new_code_cell(source)


def test_records_full_notebook_location(tmp_path, kernel_name):
    first = "from claimlink import claim\nclaim('papers', 3, unit='papers')\n"
    second = "claim('accuracy', 0.9)\n"

    nb, claims = _execute(
        [
            _code(first),
            nbformat.v4.new_markdown_cell("notes"),
            nbformat.v4.new_code_cell(""),
            _code(second),
        ],
        tmp_path,
        kernel_name,
        {"metadata": {"path": str(tmp_path), "name": "experiment"}},
    )

    assert claims["papers"]["location"] == {
        "type": "notebook",
        "file": "experiment.ipynb",
        "cell_id": nb.cells[0]["id"],
        "execution_count": 1,
        "line": 2,
        "cell_source_hash": hashlib.sha256(first.encode()).hexdigest(),
    }
    assert claims["accuracy"]["location"] == {
        "type": "notebook",
        "file": "experiment.ipynb",
        "cell_id": nb.cells[3]["id"],
        "execution_count": 2,
        "line": 1,
        "cell_source_hash": hashlib.sha256(second.encode()).hexdigest(),
    }
    for cell in nb.cells:
        for output in cell.get("outputs", []):
            assert "ClaimLocationUnavailableWarning" not in "".join(
                output.get("text", [])
            )


def test_claim_in_another_cell_is_not_attributed_to_the_caller(tmp_path, kernel_name):
    cells = [
        _code(
            "from claimlink import claim\n\ndef helper():\n    claim('helper claim', 1)\n"
        ),
        _code("helper()\n"),
    ]

    nb, claims = _execute(
        cells,
        tmp_path,
        kernel_name,
        {"metadata": {"path": str(tmp_path), "name": "experiment"}},
    )

    location = claims["helper claim"]["location"]
    assert location["file"] == "experiment.ipynb"
    assert location["line"] == 4
    assert location["cell_id"] is None
    assert location["execution_count"] is None
    assert location["cell_source_hash"] is None
    warnings = "".join(
        "".join(output.get("text", [])) for output in nb.cells[1].get("outputs", [])
    )
    assert "different notebook cell" in warnings


def test_resources_are_optional(tmp_path, kernel_name):
    nb, claims = _execute(
        [_code("from claimlink import claim\nclaim('papers', 1)\n")],
        tmp_path,
        kernel_name,
        resources=None,
    )

    location = claims["papers"]["location"]
    assert location["file"] is None
    assert location["cell_id"] == nb.cells[0]["id"]
    warnings = "".join(
        "".join(output.get("text", [])) for output in nb.cells[0].get("outputs", [])
    )
    assert "filename is not available" in warnings


def _resources(path):
    return {"metadata": {"path": str(path), "name": "experiment"}}


FIRST_RUN = (
    "from claimlink import artifact, claim\n"
    "claim('kept', 1)\n"
    "claim('dropped', 2)\n"
    "artifact('old table', 'TABLE')\n"
)


def test_rerun_removes_entries_it_no_longer_writes(tmp_path, kernel_name, capsys):
    _execute([_code(FIRST_RUN)], tmp_path, kernel_name, _resources(tmp_path))
    assert (tmp_path / "artifacts" / "old-table.tex").is_file()

    _, claims = _execute(
        [_code("from claimlink import claim\nclaim('kept', 1)\n")],
        tmp_path,
        kernel_name,
        _resources(tmp_path),
    )

    assert list(claims) == ["kept"]
    assert load(tmp_path / "claim-lock.json")["artifacts"] == {}
    assert not (tmp_path / "artifacts" / "old-table.tex").exists()
    err = capsys.readouterr().err
    assert "claimlink: removed stale claim 'dropped'" in err
    assert "claimlink: removed stale artifact 'old table'" in err


def test_failed_run_removes_nothing(tmp_path, kernel_name, capsys):
    _execute([_code(FIRST_RUN)], tmp_path, kernel_name, _resources(tmp_path))

    _, claims = _execute(
        [_code("raise ValueError('boom')\n")],
        tmp_path,
        kernel_name,
        _resources(tmp_path),
        allow_errors=True,
    )

    assert sorted(claims) == ["dropped", "kept"]
    assert (tmp_path / "artifacts" / "old-table.tex").is_file()
    assert "removed stale" not in capsys.readouterr().err


def test_entries_from_other_sources_are_kept(tmp_path, kernel_name):
    claim_from = "from claimlink import claim\nclaim('{}', 1)\n".format
    _execute([_code(claim_from("unlocated"))], tmp_path, kernel_name)
    (tmp_path / "other.ipynb").write_text("{}", encoding="utf-8")
    _execute(
        [_code(claim_from("other"))],
        tmp_path,
        kernel_name,
        {"metadata": {"path": str(tmp_path), "name": "other"}},
    )

    _, claims = _execute(
        [_code(claim_from("mine"))], tmp_path, kernel_name, _resources(tmp_path)
    )

    assert sorted(claims) == ["mine", "other", "unlocated"]
