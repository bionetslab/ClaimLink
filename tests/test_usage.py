import json
from pathlib import Path

import pytest

from claimlink.cli import main
from claimlink.errors import ClaimUsageError
from claimlink.storage import fingerprint, load
from claimlink.usage import collect, parse

HASH = "a" * 64


def clmdata(path: Path, *lines: str) -> Path:
    path.write_text("".join(f"{line}\n" for line in lines), encoding="utf-8")
    return path


def use(claim: str, key: str, kind: str = "value", occurrence: int = 1) -> dict:
    return {
        "claim": claim,
        "key": key,
        "kind": kind,
        "occurrence": occurrence,
        "section": "2",
        "page": "3",
    }


def test_parse_reads_header_and_rows(tmp_path):
    data = tmp_path / "main.clmdata"
    data.write_bytes(
        f"#claimlink-lock:{HASH}\r\npapers,value,1,2,3\r\n\r\nfig,figure,2,2,3\r\n".encode()
    )

    lock_hash, rows = parse(data)

    assert lock_hash == HASH
    assert [(row["key"], row["occurrence"], row["line"]) for row in rows] == [
        ("papers", 1, 2),
        ("fig", 2, 4),
    ]


@pytest.mark.parametrize(
    ("lines", "where", "fragment"),
    [
        ((), 1, "64 lowercase hex"),
        (("papers,value,1,0,1",), 1, "64 lowercase hex"),
        (("#claimlink-lock:" + "a" * 63,), 1, "64 lowercase hex"),
        (("#claimlink-lock:" + "a" * 65,), 1, "64 lowercase hex"),
        (("#claimlink-lock:" + "A" * 64,), 1, "64 lowercase hex"),
        ((f"#claimlink-lock:{HASH}", "papers,value,1,0"), 2, "5 comma-separated"),
        ((f"#claimlink-lock:{HASH}", "papers,value,x,0,1"), 2, "positive integer"),
        ((f"#claimlink-lock:{HASH}", "papers,value,0,0,1"), 2, "positive integer"),
    ],
)
def test_parse_rejects(tmp_path, lines, where, fragment):
    data = clmdata(tmp_path / "main.clmdata", *lines)

    with pytest.raises(ClaimUsageError, match=fragment) as error:
        parse(data)

    assert str(error.value).startswith(f"{data}:{where}:")


def test_parse_rejects_undecodable_file(tmp_path):
    data = tmp_path / "main.clmdata"
    data.write_bytes(b"\xff")

    with pytest.raises(ClaimUsageError, match=f"{data}:1: cannot read"):
        parse(data)


def test_collect_resolves_claim_and_artifact_names(project, write_lock):
    lock_hash = write_lock({"model accuracy": 0.9}, {"result figure": "fig.pdf"})
    data = clmdata(
        project / "main.clmdata",
        f"#claimlink-lock:{lock_hash}",
        "model-accuracy,value,1,2,3",
        "result-figure,figure,2,2,3",
    )

    assert collect(data, project / "claim-lock.json") == {
        "schema_version": 1,
        "lock_hash": lock_hash,
        "document": "main",
        "uses": [
            use("model accuracy", "model-accuracy"),
            use("result figure", "result-figure", "figure", 2),
        ],
    }


@pytest.mark.parametrize(
    ("row", "lock_hash", "fragment"),
    [
        ("papers,value,1,0,1", "b" * 64, "build used lock bbbbbbbbbbbb"),
        ("gone,value,1,0,1", None, "main.clmdata:2: unknown claim key 'gone'"),
    ],
)
def test_collect_rejects(project, write_lock, row, lock_hash, fragment):
    current = write_lock({"papers": 1})
    data = clmdata(
        project / "main.clmdata", f"#claimlink-lock:{lock_hash or current}", row
    )

    with pytest.raises(ClaimUsageError, match=fragment):
        collect(data, project / "claim-lock.json")


def test_collect_rejects_missing_lock(project):
    data = clmdata(project / "main.clmdata", f"#claimlink-lock:{HASH}")

    with pytest.raises(ClaimUsageError, match="lock file not found"):
        collect(data, project / "claim-lock.json")


def test_usage_command_reports_a_nameless_claim(project, capsys):
    lock = project / "claim-lock.json"
    lock.write_text('{"claims": {"n": {"value": 1}}}', encoding="utf-8")
    clmdata(project / "main.clmdata", f"#claimlink-lock:{fingerprint(load(lock))}")

    assert main(["usage", "--input", "main.clmdata"]) == 1
    assert "claim 'n' has no valid name" in capsys.readouterr().err


def test_usage_command_writes_json_next_to_input(project, write_lock, capsys):
    lock_hash = write_lock({"papers": 42})
    clmdata(
        project / "main.clmdata", f"#claimlink-lock:{lock_hash}", "papers,value,1,2,3"
    )

    assert main(["usage", "--input", "main.clmdata"]) == 0

    assert capsys.readouterr().out == "Wrote main.json\n"
    record = json.loads((project / "main.json").read_text(encoding="utf-8"))
    assert record["uses"] == [use("papers", "papers")]
