"""Read and write the claim lock file."""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import stat
import tempfile
from pathlib import Path

from .errors import ClaimLockError
from .serialization import canonical

LOCK_FILENAME = "claim-lock.json"
SCHEMA_VERSION = 1


def project_root() -> Path:
    """Return CLAIMLINK_ROOT if set, otherwise the current directory."""
    root = os.environ.get("CLAIMLINK_ROOT", "").strip()
    if root:
        return Path(root).expanduser().resolve()
    return Path.cwd()


def lock_path(project_root: Path) -> Path:
    """Return the lock file path for a project root."""
    return project_root / LOCK_FILENAME


def fingerprint(registry: dict) -> str:
    """Return the SHA-256 hex digest of a registry's canonical serialization."""
    return hashlib.sha256(canonical(registry).encode("utf-8")).hexdigest()


_FIELDS = {
    "claims": {},
    "artifacts": {
        "name": str,
        "path": str,
        "description": (str, type(None)),
        "file": dict,
    },
}


def _unique_keys(pairs: list[tuple[str, object]]) -> dict:
    keys = [key for key, _ in pairs]
    duplicate = next((key for key in keys if keys.count(key) > 1), None)
    if duplicate is not None:
        raise ValueError(f"duplicate key {duplicate!r}")
    return dict(pairs)


def load(path: Path) -> dict:
    """Return the registry stored at path, or an empty one if it is missing."""
    try:
        text = path.read_text(encoding="utf-8-sig")
        registry = json.loads(text, object_pairs_hook=_unique_keys)
    except FileNotFoundError:
        return {"schema_version": SCHEMA_VERSION, "claims": {}}
    except (OSError, ValueError, RecursionError) as exc:
        raise ClaimLockError(f"cannot read {path}: {exc}") from exc
    if not isinstance(registry, dict):
        raise ClaimLockError(f"{path}: top level must be a JSON object")
    for section, fields in _FIELDS.items():
        records = registry.get(section, {})
        if not isinstance(records, dict):
            raise ClaimLockError(f"{path}: {section!r} must be a JSON object")
        for name, record in records.items():
            if not isinstance(record, dict):
                raise ClaimLockError(
                    f"{path}: {section[:-1]} {name!r} must be an object"
                )
            for field, kind in fields.items():
                if not isinstance(record.get(field), kind):
                    raise ClaimLockError(
                        f"{path}: {section[:-1]} {name!r} has an invalid {field!r}"
                    )
    registry.setdefault("schema_version", SCHEMA_VERSION)
    registry.setdefault("claims", {})
    return registry


def save(path: Path, registry: dict) -> None:
    """Write the registry atomically, with claim and artifact names sorted."""
    claims = registry.get("claims", {})
    payload = {**registry, "claims": dict(sorted(claims.items()))}
    if "artifacts" in registry:
        payload["artifacts"] = dict(sorted(registry["artifacts"].items()))
    text = json.dumps(payload, indent=2, ensure_ascii=False) + "\n"

    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=path.name + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(tmp, stat.S_IMODE(path.stat().st_mode) if path.exists() else 0o644)
        os.replace(tmp, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise
