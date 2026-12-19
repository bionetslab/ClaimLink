"""Command-line interface for ClaimLink."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
from importlib import resources
from pathlib import Path

from claimlink import check, latex, storage, usage
from claimlink.errors import ClaimExportError, ClaimLockError, ClaimUsageError


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="claimlink", description="Export ClaimLink claims to LaTeX."
    )
    commands = parser.add_subparsers(dest="command", required=True)
    export = commands.add_parser("export", help="write a claims.tex file")
    export.add_argument(
        "--input", type=Path, default=storage.project_root() / storage.LOCK_FILENAME
    )
    export.add_argument(
        "--output",
        type=Path,
        default=Path("."),
        help="destination directory for the claimlink/ export tree",
    )
    export.set_defaults(handler=_export)
    usage_cmd = commands.add_parser(
        "usage", help="write a JSON usage record from a .clmdata file"
    )
    usage_cmd.add_argument("--input", type=Path, required=True)
    usage_cmd.add_argument(
        "--lock", type=Path, default=storage.project_root() / storage.LOCK_FILENAME
    )
    usage_cmd.add_argument("--output", type=Path)
    usage_cmd.set_defaults(handler=_usage)
    check_cmd = commands.add_parser(
        "check", help="compare the lock with its artifacts, export and usage records"
    )
    check_cmd.add_argument(
        "--lock", type=Path, default=storage.project_root() / storage.LOCK_FILENAME
    )
    check_cmd.add_argument("--export", type=Path)
    check_cmd.add_argument("usage", type=Path, nargs="*")
    check_cmd.set_defaults(handler=_check)
    return parser


def _require_file(path: Path) -> None:
    if not path.is_file():
        reason = "is not a file" if path.exists() else "file not found"
        raise ClaimLockError(f"cannot read {path}: {reason}")


def _announce(message: str) -> None:
    if sys.stdout is None:
        return
    try:
        print(message)
        sys.stdout.flush()
    except OSError:
        devnull = os.open(os.devnull, os.O_WRONLY)
        try:
            os.dup2(devnull, sys.stdout.fileno())
        finally:
            os.close(devnull)
    except UnicodeEncodeError:
        pass


def _export(args: argparse.Namespace) -> int:
    _require_file(args.input)
    if args.output.exists() and not args.output.is_dir():
        raise ClaimExportError(f"output path is not a directory: {args.output}")
    registry = storage.load(args.input)
    artifacts = registry.get("artifacts", {})
    by_key = {latex.claim_key(record["name"]): record for record in artifacts.values()}

    def resolve(record: dict) -> Path:
        source = Path(record["path"])
        if not source.is_absolute():
            source = args.input.parent / source
        if not source.is_file():
            raise ClaimExportError(
                f"artifact {record['name']!r}: file not found: {source}"
            )
        return source

    sources = {key: resolve(by_key[key]) for key in sorted(by_key)}

    def kind_of(source: Path) -> str:
        return "tables" if source.suffix.lower() == ".tex" else "figures"

    destinations: dict[tuple[str, str], str] = {}
    emitted: dict[str, str] = {}
    for key in sorted(sources):
        source = sources[key]
        kind = kind_of(source)
        name = by_key[key]["name"]
        if (kind, source.name) in destinations:
            other = destinations[(kind, source.name)]
            raise ClaimExportError(
                f"artifacts {other!r} and {name!r} would both be written "
                f"to {kind}/{source.name}"
            )
        destinations[(kind, source.name)] = name
        emitted[key] = f"claimlink/{kind}/{source.name}"

    text = latex.generate(registry, paths=emitted)
    data = text.encode("utf-8")

    root = args.output / "claimlink"
    (root / "figures").mkdir(parents=True, exist_ok=True)
    (root / "tables").mkdir(parents=True, exist_ok=True)
    for key in sorted(sources):
        source = sources[key]
        shutil.copyfile(source, root / kind_of(source) / source.name)
    for kind in ("figures", "tables"):
        for stale in sorted((root / kind).iterdir()):
            if stale.is_file() and (kind, stale.name) not in destinations:
                stale.unlink()
                _announce(f"Removed {stale}")
    hook = resources.files("claimlink").joinpath("latexmkrc.pl").read_bytes()
    (root / "latexmkrc.pl").write_bytes(hook)
    claims_path = root / "claims.tex"
    claims_path.write_bytes(data)
    _announce(f"Wrote {claims_path}")
    return 0


def _usage(args: argparse.Namespace) -> int:
    _require_file(args.input)
    payload = usage.collect(args.input, args.lock)
    output = args.output or args.input.with_suffix(".json")
    output.write_text(
        json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    _announce(f"Wrote {output}")
    return 0


def _check(args: argparse.Namespace) -> int:
    _require_file(args.lock)
    errors, warnings = check.check(args.lock, args.export, args.usage)
    for kind, messages in (("error", errors), ("warning", warnings)):
        for message in messages:
            print(f"claimlink: {kind}: {message}", file=sys.stderr)
    return 1 if errors else 0


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    try:
        return args.handler(args)
    except (
        ClaimLockError,
        ClaimExportError,
        ClaimUsageError,
        OSError,
        UnicodeError,
    ) as exc:
        print(f"claimlink: error: {exc}", file=sys.stderr)
        return 1
