"""nbconvert integration: give the kernel the notebook path and cell id."""

import ast
import sys
from pathlib import Path

from nbconvert.preprocessors import ExecutePreprocessor

from .errors import ClaimLockError

MARKER = "__claimlink_cell__"


class ClaimLinkPreprocessor(ExecutePreprocessor):
    """Execute a notebook with the notebook path and cell id available to claims.

    After a run without errors, lock entries that the notebook no longer
    writes are removed. Use it instead of ``--execute``::

        jupyter nbconvert --to notebook \\
            --Exporter.preprocessors=claimlink.nbconvert.ClaimLinkPreprocessor paper.ipynb
    """

    def preprocess_cell(self, cell, resources, index):
        self._check_assign_resources(resources)
        if self._is_python() and cell.get("cell_type") == "code":
            source = str(cell.get("source") or "")
            if source.strip():
                self._mark_cell(cell)
        result = super().preprocess_cell(cell, resources, index)
        if index == len(self.nb.cells) - 1:
            self._prune()
        return result

    def _is_python(self):
        language = self.nb.metadata.get("language_info", {}).get("name")
        return language is None or language == "python"

    def _notebook_file(self):
        metadata = self.resources.get("metadata") or {}
        name = metadata.get("name")
        path = metadata.get("path") or ""
        notebook = Path(path, f"{name}.ipynb").resolve() if name else None
        return str(notebook) if notebook and notebook.is_file() else None

    def _mark_cell(self, cell):
        marker = {"file": self._notebook_file(), "cell_id": cell.get("id")}
        msg_id = self.kc.execute(
            f"{MARKER} = {marker!r}", silent=True, store_history=False
        )
        self.wait_for_reply(msg_id)

    def _prune(self):
        notebook = self._notebook_file()
        outputs = (
            output for cell in self.nb.cells for output in cell.get("outputs", [])
        )
        if not notebook or not self._is_python():
            return
        if any(output.get("output_type") == "error" for output in outputs):
            return
        expression = f"__import__('claimlink.prune', fromlist=['']).prune({notebook!r})"
        reply = self.wait_for_reply(
            self.kc.execute(
                "",
                silent=True,
                store_history=False,
                user_expressions={"removed": expression},
            )
        )
        result = reply["content"]["user_expressions"]["removed"]
        if result["status"] != "ok":
            raise ClaimLockError(
                f"cannot prune {notebook}: {result['ename']}: {result['evalue']}"
            )
        for kind, name in ast.literal_eval(result["data"]["text/plain"]):
            print(f"claimlink: removed stale {kind} {name!r}", file=sys.stderr)
