import hashlib
import json
import sys

import pytest

nbformat = pytest.importorskip("nbformat")
pytest.importorskip("nbconvert")
pytest.importorskip("ipykernel")

from claimlink.errors import ClaimLockError
from claimlink.nbconvert import ClaimLinkPreprocessor
from claimlink.storage import load

NOTEBOOK = {"metadata": {"path": ".", "name": "experiment"}}


@pytest.fixture
def run(project, monkeypatch):
    spec = project / "kernels" / "kernels" / "claimlink-test"
    spec.mkdir(parents=True)
    argv = [sys.executable, "-m", "ipykernel_launcher", "-f", "{connection_file}"]
    kernel = {"argv": argv, "language": "python", "env": {"CLAIMLINK_VERBOSE": "true"}}
    (spec / "kernel.json").write_text(json.dumps({"display_name": "test", **kernel}))
    monkeypatch.setenv("JUPYTER_PATH", str(project / "kernels"))

    def execute(*sources: str, resources: dict | None = NOTEBOOK, **options: object):
        cells = [nbformat.v4.new_code_cell(source) for source in sources]
        notebook = nbformat.v4.new_notebook(cells=cells)
        nbformat.write(notebook, project / "experiment.ipynb")
        preprocessor = ClaimLinkPreprocessor(
            kernel_name="claimlink-test", timeout=60, **options
        )
        preprocessor.preprocess(notebook, resources)
        output = "".join(
            "".join(o.get("text", []))
            for cell in notebook.cells
            for o in cell.get("outputs", [])
        )
        return notebook.cells, load(project / "claim-lock.json"), output

    return execute


def test_claims_record_their_notebook_cell(run):
    first = "from claimlink import claim\nclaim('papers', 3)\n"

    cells, lock, output = run(first, "", "claim('accuracy', 0.9)\n")

    assert lock["claims"]["papers"]["location"] == {
        "type": "notebook",
        "file": "experiment.ipynb",
        "cell_id": cells[0]["id"],
        "execution_count": 1,
        "line": 2,
        "cell_source_hash": hashlib.sha256(first.encode()).hexdigest(),
    }
    assert lock["claims"]["accuracy"]["location"]["execution_count"] == 2
    assert "Warning" not in output


def test_claim_from_a_helper_is_not_attributed_to_the_calling_cell(run):
    helper = "from claimlink import claim\n\ndef helper():\n    claim('x', 1)\n"

    _, lock, output = run(helper, "helper()\n")

    location = lock["claims"]["x"]["location"]
    assert location["line"] == 4
    assert location["cell_id"] is location["cell_source_hash"] is None
    assert "different notebook cell" in output


def test_notebook_without_resources_has_no_file(run):
    cells, lock, output = run(
        "from claimlink import claim\nclaim('x', 1)\n", resources=None
    )

    assert lock["claims"]["x"]["location"]["file"] is None
    assert lock["claims"]["x"]["location"]["cell_id"] == cells[0]["id"]
    assert "filename is not available" in output


FIRST = """from claimlink import artifact, claim
claim('kept', 1)
claim('dropped', 2)
artifact('old', 'T')
"""


def test_rerun_prunes_what_it_no_longer_writes(run, project, capsys):
    run(FIRST)

    _, lock, _ = run("from claimlink import claim\nclaim('kept', 1)\n")

    assert (list(lock["claims"]), lock["artifacts"]) == (["kept"], {})
    assert not (project / "artifacts" / "old.tex").exists()
    assert capsys.readouterr().err.splitlines() == [
        "claimlink: removed stale claim 'dropped'",
        "claimlink: removed stale artifact 'old'",
    ]


def test_failed_run_prunes_nothing(run, capsys):
    run(FIRST)

    _, lock, _ = run("raise ValueError('boom')\n", allow_errors=True)

    assert sorted(lock["claims"]) == ["dropped", "kept"]
    assert "removed stale" not in capsys.readouterr().err


def test_unreadable_lock_stops_the_prune(run):
    with pytest.raises(ClaimLockError, match="cannot prune"):
        run("open('claim-lock.json', 'w').write('{bad')\n")
