"""Save figures and tables as files tracked in the claim lock."""

from __future__ import annotations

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
    artifacts = registry.get("artifacts", {})
    for claim_name in registry.get("claims", {}):
        try:
            claim_key = keys.claim_key(claim_name)
        except ClaimExportError:
            continue
        if claim_key == key:
            raise ArtifactError(
                f"artifact {name!r} collides with claim {claim_name!r} "
                f"on the key {key!r}"
            )
    for other_name in artifacts:
        if other_name == name:
            continue
        try:
            other_key = keys.claim_key(other_name)
        except ClaimExportError:
            continue
        if other_key == key:
            raise ArtifactError(
                f"artifact {name!r} collides with artifact {other_name!r} "
                f"on the key {key!r}"
            )

    directory = lock.parent / "artifacts"
    target = directory / f"{key}.{suffix}"
    existing = artifacts.get(name)
    previous_target = None
    if isinstance(existing, dict) and isinstance(existing.get("path"), str):
        previous_target = (lock.parent / existing["path"]).resolve()
    if (target.exists() or target.is_symlink()) and (
        target.resolve() != previous_target
    ):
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
    temp = Path(temp_name)
    try:
        os.close(fd)
        if kind == "text":
            temp.write_bytes(payload.encode("utf-8"))
        else:
            saver(temp, **options)
        # Hash before the replace so a post-replace failure never re-reads target.
        data = temp.read_bytes()
        os.replace(temp, target)
    except BaseException:
        try:
            os.unlink(temp)
        except OSError:
            pass
        raise

    now = _now()
    path_record = f"artifacts/{target.name}"
    file_record = {"sha256": hashlib.sha256(data).hexdigest(), "size": len(data)}
    created_at = existing.get("created_at") if existing else None
    previous_updated_at = existing.get("updated_at") if existing else None
    valid_created_at = isinstance(created_at, str) and bool(created_at)
    valid_updated_at = isinstance(previous_updated_at, str) and bool(
        previous_updated_at
    )
    changed = (
        existing is None
        or not valid_created_at
        or not valid_updated_at
        or existing.get("path") != path_record
        or existing.get("description") != description
        or existing.get("location") != current
        or existing.get("file") != file_record
    )
    artifacts = dict(artifacts)
    artifacts[name] = {
        "name": name,
        "path": path_record,
        "description": description,
        "location": current,
        "file": file_record,
        "created_at": created_at if valid_created_at else now,
        "updated_at": now if changed else previous_updated_at,
    }
    registry["artifacts"] = artifacts
    try:
        storage.save(lock, registry)
    except BaseException:
        # Remove a new target, including a re-registration with a different
        # format (pdf -> png), so it does not linger untracked and block retries.
        if previous_target is None or target.resolve() != previous_target:
            try:
                os.unlink(target)
            except OSError:
                pass
        raise
    prune.record("artifacts", name)
    return ArtifactRecord(
        name=name,
        key=key,
        path=target,
        sha256=file_record["sha256"],
        size=file_record["size"],
    )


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
    for label, text in (("name", name), ("description", description)):
        if text is not None:
            try:
                text.encode("utf-8")
            except UnicodeEncodeError:
                raise ValueError(
                    f"artifact {label} is not valid UTF-8 (unpaired surrogate)"
                ) from None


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
