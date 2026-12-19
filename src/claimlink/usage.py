"""Turn a compiled ``.clmdata`` file into a JSON usage record."""

from __future__ import annotations

import re
from pathlib import Path

from claimlink import storage
from claimlink.errors import ClaimUsageError
from claimlink.keys import claim_key

HEADER_PREFIX = "#claimlink-lock:"
SCHEMA_VERSION = 1

_HEADER_LINE = re.compile(re.escape(HEADER_PREFIX) + r"[0-9a-f]{64}")


def parse(path: Path) -> tuple[str, list[dict]]:
    """Return the lock hash and the recorded uses of a ``.clmdata`` file."""
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise ClaimUsageError(f"{path}:1: cannot read: {exc}") from exc

    lines = text.splitlines()
    header = lines[0] if lines else ""
    if _HEADER_LINE.fullmatch(header) is None:
        raise ClaimUsageError(
            f"{path}:1: expected a first line of {HEADER_PREFIX}<64 lowercase hex>, "
            "rebuild the document with a current claims.tex"
        )

    rows = []
    for number, line in enumerate(lines[1:], start=2):
        if not line.strip():
            continue
        fields = line.split(",")
        if len(fields) != 5:
            raise ClaimUsageError(
                f"{path}:{number}: expected 5 comma-separated fields, got {len(fields)}"
            )
        key, kind, occurrence, section, page = fields
        if not occurrence.isdecimal() or int(occurrence) < 1:
            raise ClaimUsageError(
                f"{path}:{number}: occurrence must be a positive integer, "
                f"got {occurrence!r}"
            )
        rows.append(
            {
                "key": key,
                "kind": kind,
                "occurrence": int(occurrence),
                "section": section,
                "page": page,
                "line": number,
            }
        )
    return header[len(HEADER_PREFIX) :], rows


def collect(clmdata: Path, lock: Path) -> dict:
    """Return the usage record for a document built from ``lock``."""
    lock_hash, rows = parse(clmdata)
    if not lock.is_file():
        raise ClaimUsageError(f"{lock}: lock file not found")
    registry = storage.load(lock)
    current = storage.fingerprint(registry)
    if lock_hash != current:
        raise ClaimUsageError(
            f"{clmdata}: build used lock {lock_hash[:12]}, {lock} is "
            f"{current[:12]}; re-run `claimlink export` and rebuild the paper"
        )

    names = {}
    for kind, records in (
        ("claim", registry["claims"]),
        ("artifact", registry.get("artifacts", {})),
    ):
        for key, record in records.items():
            name = record.get("name")
            if not isinstance(name, str):
                raise ClaimUsageError(
                    f"{lock}: {kind} {key!r} has no valid name, got {name!r}"
                )
            names[claim_key(name)] = name
    uses = []
    for row in rows:
        line = row.pop("line")
        name = names.get(row["key"])
        if name is None:
            raise ClaimUsageError(f"{clmdata}:{line}: unknown claim key {row['key']!r}")
        uses.append({"claim": name, **row})
    return {
        "schema_version": SCHEMA_VERSION,
        "lock_hash": lock_hash,
        "document": clmdata.stem,
        "uses": uses,
    }
