"""Integration tests for the latexmk hook that export ships."""

import os
import shutil
import struct
import subprocess
import zlib
from pathlib import Path

import pytest

from claimlink import claim
from claimlink.artifacts import artifact
from claimlink.cli import main

pytestmark = pytest.mark.skipif(
    not all(shutil.which(tool) for tool in ("perl", "latexmk", "pdflatex")),
    reason="needs perl, latexmk and pdflatex",
)

LATEXMKRC = """our $claimlink_main = 'paper.tex';
do './claimlink/latexmkrc.pl' or die($@ || "latexmkrc: claimlink/latexmkrc.pl: $!\\n");
"""

PAPER = r"""\documentclass{article}
\usepackage{graphicx}
\input{claimlink/claims.tex}
\begin{document}
We analyzed \clv{papers} \clunit{papers}.\clcite{papers}
\clfig[width=1cm]{logo}
\cltab{results}
\end{document}
"""


class Png:
    def __init__(self, data: bytes) -> None:
        self.data = data

    def save(self, path: Path, format: str) -> None:
        Path(path).write_bytes(self.data)


def png() -> bytes:
    def chunk(kind: bytes, body: bytes) -> bytes:
        crc = zlib.crc32(kind + body)
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", crc)

    header = struct.pack(">IIBBBBB", 1, 1, 8, 0, 0, 0, 0)
    pixels = zlib.compress(b"\x00\x00")
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", pixels)
        + chunk(b"IEND", b"")
    )


@pytest.fixture
def project(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("CLAIMLINK_ROOT", raising=False)
    claim("papers", 42, unit="papers")
    artifact("logo", Png(png()), format="png")
    artifact("results", "\\begin{tabular}{l}table body\\end{tabular}")
    assert main(["export"]) == 0
    (tmp_path / "latexmkrc").write_text(LATEXMKRC, encoding="utf-8")
    (tmp_path / "paper.tex").write_text(PAPER, encoding="utf-8")
    return tmp_path


def latexmk(*args: str, env: dict | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["latexmk", "-pdf", "-interaction=nonstopmode", *args],
        check=False,
        capture_output=True,
        text=True,
        env={**os.environ, **(env or {})},
    )


def test_build_compiles_a_flat_copy(project):
    assert latexmk("paper.tex").returncode == 0

    flat = (project / "build" / "paper.tex").read_text(encoding="utf-8")
    assert "We analyzed 42 papers." in flat
    assert r"\includegraphics[width=1cm]{logo.png}" in flat
    assert r"\begin{tabular}{l}table body\end{tabular}" in flat
    assert r"\cl" not in flat and "claimlink/claims.tex" not in flat
    assert (project / "build" / "logo.png").is_file()
    assert (project / "paper.pdf").is_file()


def test_unknown_key_stops_the_build(project):
    paper = project / "paper.tex"
    paper.write_text(PAPER.replace(r"\clv{papers}", r"\clv{missing}"), "utf-8")

    result = latexmk("paper.tex")

    assert result.returncode != 0
    assert "flatten: unknown claim key 'missing' in paper.tex" in result.stderr


def test_missing_main_setting_stops_the_build(project):
    (project / "latexmkrc").write_text(LATEXMKRC.splitlines()[1] + "\n", "utf-8")

    result = latexmk("paper.tex")

    assert result.returncode != 0
    assert "set $claimlink_main" in result.stderr


def test_source_build_keeps_the_runtime(project):
    result = latexmk(
        "-jobname=main",
        "-outdir=usage",
        "paper.tex",
        env={"CLAIMLINK_SOURCE_BUILD": "1"},
    )

    assert result.returncode == 0
    assert not (project / "build").exists()
    assert (
        (project / "usage" / "main.clmdata")
        .read_text(encoding="utf-8")
        .startswith("#claimlink-lock:")
    )
