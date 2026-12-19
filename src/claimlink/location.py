"""Detect the source location where a claim was declared."""

import builtins
import hashlib
import os
import sys
from pathlib import Path

_PACKAGE = Path(__file__).parent


def format_path(path: Path, project_root: Path) -> str:
    """Return path relative to project_root if inside it, else absolute POSIX."""
    resolved = path.resolve()
    if resolved.is_relative_to(project_root.resolve()):
        return resolved.relative_to(project_root.resolve()).as_posix()
    return resolved.as_posix()


def detect_location(project_root: Path) -> tuple[dict, list[str]]:
    """Return the caller's location and messages for fields that are unavailable."""
    frame = sys._getframe()
    while (
        frame.f_back is not None and Path(frame.f_code.co_filename).parent == _PACKAGE
    ):
        frame = frame.f_back
    filename, line = frame.f_code.co_filename, frame.f_lineno
    if Path(filename).is_file():
        return {
            "type": "script",
            "file": format_path(Path(filename), project_root),
            "line": line,
        }, []
    get_ipython = getattr(builtins, "get_ipython", None)
    shell = get_ipython() if callable(get_ipython) else None
    if shell is None:
        return {"type": "script", "file": None, "line": line}, [
            "source file is not available"
        ]
    return _notebook_location(shell, filename, line, project_root)


def _notebook_location(
    shell: object, filename: str, line: int, project_root: Path
) -> tuple[dict, list[str]]:
    namespace = getattr(shell, "user_ns", {})
    marker = namespace.get("__claimlink_cell__") or {}
    header = getattr(shell, "parent_header", {})
    content = header.get("content") or {}
    code = content.get("code")
    source = (
        marker.get("file")
        or namespace.get("__session__")
        or namespace.get("__vsc_ipynb_file__")
        or os.environ.get("JPY_SESSION_NAME")
    )
    file = format_path(Path(source).expanduser(), project_root) if source else None
    cell_id = (header.get("metadata") or {}).get("cellId") or marker.get("cell_id")
    count = getattr(getattr(shell, "displayhook", None), "prompt_count", None)
    digest = hashlib.sha256(code.encode("utf-8")).hexdigest() if code else None
    location = {
        "type": "notebook",
        "file": file,
        "cell_id": cell_id,
        "execution_count": count,
        "line": line,
        "cell_source_hash": digest,
    }
    if content.get("store_history") is False or content.get("silent") is True:
        location["execution_count"] = None
    unavailable = []
    if location["file"] is None:
        unavailable.append("notebook filename is not available from this frontend")
    if location["cell_id"] is None:
        unavailable.append("notebook cell id is not available from this frontend")
    names = getattr(getattr(shell, "compile", None), "_filename_map", {})
    if filename in names and not _is_executing_cell(
        names, filename, location["execution_count"]
    ):
        location.update(cell_id=None, execution_count=None, cell_source_hash=None)
        unavailable.append(
            "claim is declared in a different notebook cell than the executing cell"
        )
    return location, unavailable


def _is_executing_cell(names: dict[str, int], filename: str, count: int | None) -> bool:
    last = next(reversed(names))
    return filename == last or (names[filename] == count and names[last] != count)
