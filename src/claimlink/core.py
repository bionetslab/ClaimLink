"""Register scientific claims in the project's claim-lock.json file."""

from __future__ import annotations

import json
from datetime import datetime, timezone

from . import location, prune, serialization, storage
from .errors import (
    ClaimLocationUnavailableWarning,
    ClaimValueChangedWarning,
    warn_if_verbose,
)


def claim(
    name: str,
    value: object,
    *,
    unit: str | None = None,
    description: str | None = None,
) -> None:
    """Record a claim, warning about changed values or locations."""
    if not isinstance(name, str):
        raise TypeError(f"claim name must be a string, got {type(name).__name__}")
    if not name.strip():
        raise ValueError("claim name must not be empty")
    for label, argument in (("unit", unit), ("description", description)):
        if argument is not None and not isinstance(argument, str):
            raise TypeError(
                f"claim {label} must be a string or None, got {type(argument).__name__}"
            )

    normalized = serialization.normalize(value)
    vtype = serialization.value_type(normalized)

    root = storage.project_root()
    path = storage.lock_path(root)
    registry = storage.load(path)
    current, unavailable = location.detect_location(root)
    for message in unavailable:
        warn_if_verbose(
            f"Claim {name!r}: {message}.",
            ClaimLocationUnavailableWarning,
            stacklevel=2,
        )

    existing = registry["claims"].get(name, {})
    same_value = "value" in existing and serialization.canonical(
        existing["value"]
    ) == serialization.canonical(normalized)
    if existing and not same_value:
        warn_if_verbose(
            f"Claim {name!r} changed:\n"
            f"  Previous value: {json.dumps(existing.get('value'), ensure_ascii=False)}\n"
            f"  New value:      {json.dumps(normalized, ensure_ascii=False)}\n\n"
            "The claim-lock.json file has been updated.",
            ClaimValueChangedWarning,
            stacklevel=2,
        )
    content = {"value_type": vtype, "unit": unit, "description": description}
    created_at, updated_at = existing.get("created_at"), existing.get("updated_at")
    valid_created = isinstance(created_at, str) and bool(created_at)
    valid_updated = isinstance(updated_at, str) and bool(updated_at)
    changed = (
        not (valid_created and valid_updated)
        or not same_value
        or any(existing.get(field) != new for field, new in content.items())
    )
    now = _now()
    record = {
        "name": name,
        "value": existing["value"] if same_value else normalized,
        **content,
        "location": current,
        "created_at": created_at if valid_created else now,
        "updated_at": now if changed else updated_at,
    }
    registry["claims"][name] = {**existing, **record}
    storage.save(path, registry)
    prune.record("claims", name)


def _now() -> str:
    """Return the current UTC timestamp in the lock file format."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
