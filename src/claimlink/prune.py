"""Drop lock entries that a notebook run no longer writes."""

from __future__ import annotations

from pathlib import Path

from . import location, storage

_written: dict[str, set[str]] = {"claims": set(), "artifacts": set()}


def record(kind: str, name: str) -> None:
    """Remember that this process wrote the claim or artifact name."""
    _written[kind].add(name)


def prune(notebook: str) -> list[tuple[str, str]]:
    """Remove entries located in notebook that this process did not write."""
    root = storage.project_root()
    lock = storage.lock_path(root)
    registry = storage.load(lock)
    source = location.format_path(Path(notebook), root)
    removed = []
    for kind, written in _written.items():
        records = registry.get(kind, {})
        for name, entry in list(records.items()):
            located = entry.get("location")
            if name in written or not isinstance(located, dict):
                continue
            if located.get("file") != source:
                continue
            if kind == "artifacts":
                file = lock.parent / "artifacts" / Path(entry["path"]).name
                file.unlink(missing_ok=True)
            del records[name]
            removed.append((kind[:-1], name))
    if removed:
        storage.save(lock, registry)
    return removed
