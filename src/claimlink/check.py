"""Compare the lock with its artifacts, the export and the usage records."""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

from . import storage
from .errors import ClaimUsageError

_LOCK_HASH = re.compile(r"\\def\\claimlink@lockhash\{([0-9a-f]{64})\}")


def check(
    lock: Path, export: Path | None, usages: list[Path]
) -> tuple[list[str], list[str]]:
    """Return the errors and warnings for a lock and its outputs."""
    registry = storage.load(lock)
    current = storage.fingerprint(registry)
    errors = []
    for name, entry in registry.get("artifacts", {}).items():
        path = lock.parent / entry["path"]
        if not path.is_file():
            errors.append(f"artifact {name!r}: file not found: {path}")
            continue
        data = path.read_bytes()
        found = {"sha256": hashlib.sha256(data).hexdigest(), "size": len(data)}
        if entry.get("file") != found:
            errors.append(f"artifact {name!r}: {path} does not match the lock")
    if export is not None:
        tex = export / "claimlink" / "claims.tex"
        match = _LOCK_HASH.search(tex.read_text(encoding="utf-8"))
        if match is None or match[1] != current:
            errors.append(f"{tex} is stale, run claimlink export")
    records = {path: _read_usage(path) for path in usages}
    stale = [path for path, (lock_hash, _) in records.items() if lock_hash != current]
    errors += [
        f"{path} is stale, rebuild the paper and run claimlink usage" for path in stale
    ]
    if not records or stale:
        return errors, []
    used = set().union(*(names for _, names in records.values()))
    warnings = [
        f"unused {kind[:-1]} {name!r}"
        for kind in ("claims", "artifacts")
        for name in registry.get(kind, {})
        if name not in used
    ]
    return errors, warnings


def _read_usage(path: Path) -> tuple[str, set[str]]:
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
        return record["lock_hash"], {use["claim"] for use in record["uses"]}
    except (ValueError, KeyError, TypeError) as exc:
        raise ClaimUsageError(f"{path}: not a usage record: {exc}") from exc
