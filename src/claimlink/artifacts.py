"""Save figures and tables as files tracked in the claim lock."""

from __future__ import annotations

import copy
import hashlib
import os
import tempfile
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from . import keys, location, prune, storage
from .errors import (
    ArtifactError,
    ClaimExportError,
    ClaimLocationUnavailableWarning,
    warn_if_verbose,
)


@dataclass(frozen=True, slots=True)
class ArtifactRecord:
    """What artifact() saved. Shows nothing when it ends a notebook cell."""

    name: str
    key: str
    path: Path
    sha256: str
    size: int

    def __fspath__(self) -> str:
        return os.fspath(self.path)

    def __repr__(self) -> str:
        return f"ArtifactRecord({self.name!r}, artifacts/{self.path.name})"

    def _ipython_display_(self) -> None:
        """Display nothing, so notebooks keep no machine-specific output."""


def artifact(
    name: str,
    payload: object,
    *,
    description: str | None = None,
    **save_options: object,
) -> ArtifactRecord:
    """Save payload as a tracked artifact and return what was saved."""
    _validate(name, description)
    try:
        key = keys.claim_key(name)
    except ClaimExportError:
        raise ArtifactError(
            f"artifact name {name!r} contains no characters usable for a key"
        ) from None
    saver, kind, suffix, options = _saver(payload, save_options)

    root = storage.project_root()
    lock = storage.lock_path(root)
    registry = storage.load(lock)
    original = copy.deepcopy(registry)
    artifacts = registry.setdefault("artifacts", {})
    others = [("claim", other) for other in registry["claims"]]
    others += [("artifact", other) for other in artifacts if other != name]
    for other_kind, other in others:
        if _key(other) == key:
            raise ArtifactError(
                f"artifact {name!r} collides with {other_kind} {other!r} on the key {key!r}"
            )

    directory = lock.parent / "artifacts"
    target = directory / f"{key}.{suffix}"
    existing = artifacts.get(name, {})
    previous = lock.parent / existing["path"] if existing else None
    if (target.exists() or target.is_symlink()) and target != previous:
        raise ArtifactError(f"refusing to overwrite untracked artifact file {target}")

    current, unavailable = location.detect_location(root)
    for message in unavailable:
        warn_if_verbose(
            f"Artifact {name!r}: {message}.",
            ClaimLocationUnavailableWarning,
            stacklevel=2,
        )

    directory.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(
        dir=directory, prefix=f".{key}.", suffix=f".{suffix}"
    )
    os.close(fd)
    temp = Path(temp_name)
    try:
        if kind == "text":
            temp.write_bytes(payload.encode("utf-8"))
        else:
            saver(temp, **options)
        data = temp.read_bytes()
        content = {
            "path": f"artifacts/{target.name}",
            "description": description,
            "file": {"sha256": hashlib.sha256(data).hexdigest(), "size": len(data)},
        }
        created_at, updated_at = existing.get("created_at"), existing.get("updated_at")
        valid_created = isinstance(created_at, str) and bool(created_at)
        valid_updated = isinstance(updated_at, str) and bool(updated_at)
        changed = not (valid_created and valid_updated) or any(
            existing.get(field) != new for field, new in content.items()
        )
        now = _now()
        artifacts[name] = {
            "name": name,
            **content,
            "location": current,
            "created_at": created_at if valid_created else now,
            "updated_at": now if changed else updated_at,
        }
        storage.save(lock, registry)
        try:
            os.replace(temp, target)
        except BaseException:
            storage.save(lock, original)
            raise
    finally:
        temp.unlink(missing_ok=True)
    if previous is not None and previous != target:
        previous.unlink(missing_ok=True)

    prune.record("artifacts", name)
    return ArtifactRecord(
        name=name,
        key=key,
        path=target,
        sha256=content["file"]["sha256"],
        size=content["file"]["size"],
    )


def _key(name: str) -> str | None:
    try:
        return keys.claim_key(name)
    except ClaimExportError:
        return None


def _validate(name: object, description: object) -> None:
    """Validate name and description like claim() does."""
    if not isinstance(name, str):
        raise TypeError(f"artifact name must be a string, got {type(name).__name__}")
    if not name.strip():
        raise ValueError("artifact name must not be empty")
    if description is not None and not isinstance(description, str):
        raise TypeError(
            "artifact description must be a string or None, "
            f"got {type(description).__name__}"
        )


def _saver(payload: object, save_options: dict) -> tuple:
    """Return (saver, kind, suffix, options) for a payload in detection order."""
    options = dict(save_options)
    value = options.pop("format", None)
    suffix = None
    if value is not None:
        suffix = str(value).lower().lstrip(".")
        if not (suffix.isascii() and suffix.isalnum()):
            raise ArtifactError(f"invalid artifact format {value!r}")
        options["format"] = suffix
    if isinstance(payload, str):
        if options:
            raise ArtifactError("a string artifact does not accept save options")
        return None, "text", "tex", options
    if hasattr(payload, "savefig"):
        saver, kind, default = payload.savefig, "savefig", "pdf"
    elif hasattr(payload, "write_image"):
        saver, kind, default = payload.write_image, "write_image", "pdf"
    elif hasattr(payload, "to_latex"):
        saver, kind, default = payload.to_latex, "to_latex", "tex"
    elif hasattr(payload, "save"):
        saver, kind, default = payload.save, "save", "pdf"
    else:
        raise TypeError(
            f"unsupported artifact payload type: {type(payload).__name__}; "
            "expected a string or an object with savefig(), write_image(), "
            "to_latex() or save()"
        )

    suffix = suffix or default
    if kind == "to_latex":
        if suffix != "tex":
            raise ArtifactError("a to_latex artifact must use the 'tex' format")
        options.pop("format", None)
    return saver, kind, suffix, options


def _now() -> str:
    """Return the current UTC timestamp in the lock file format."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
