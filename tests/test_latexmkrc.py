import os
import shutil
import subprocess
from pathlib import Path

import pytest

from claimlink import artifact, claim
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

PIXEL = bytes.fromhex(
    "89504e470d0a1a0a0000000d49484452000000010000000108000000003a7e9b55"
    "0000000a49444154789c636000000002000148afa4710000000049454e44ae426082"
)


class Png:
    def save(self, path: Path, format: str) -> None:
        Path(path).write_bytes(PIXEL)


@pytest.fixture
def paper(project: Path) -> Path:
    claim("papers", 42, unit="papers")
    artifact("logo", Png(), format="png")
    artifact("results", "\\begin{tabular}{l}table body\\end{tabular}")
    assert main(["export"]) == 0
    (project / "latexmkrc").write_text(LATEXMKRC, encoding="utf-8")
    (project / "paper.tex").write_text(PAPER, encoding="utf-8")
    return project


def latexmk(*args: str, env: dict | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["latexmk", "-pdf", "-interaction=nonstopmode", *args],
        check=False,
        capture_output=True,
        text=True,
        env={**os.environ, **(env or {})},
    )


def test_build_compiles_a_flat_copy(paper):
    assert latexmk("paper.tex").returncode == 0

    flat = (paper / "build" / "paper.tex").read_text(encoding="utf-8")
    assert "We analyzed 42 papers." in flat
    assert r"\includegraphics[width=1cm]{logo.png}" in flat
    assert r"\begin{tabular}{l}table body\end{tabular}" in flat
    assert r"\cl" not in flat and "claimlink/claims.tex" not in flat
    assert (paper / "build" / "logo.png").is_file()
    assert (paper / "paper.pdf").is_file()


def test_unknown_key_stops_the_build(paper):
    source = paper / "paper.tex"
    source.write_text(PAPER.replace(r"\clv{papers}", r"\clv{missing}"), "utf-8")

    result = latexmk("paper.tex")

    assert result.returncode != 0
    assert "flatten: unknown claim key 'missing' in paper.tex" in result.stderr


def test_missing_main_setting_stops_the_build(paper):
    (paper / "latexmkrc").write_text(LATEXMKRC.splitlines()[1] + "\n", "utf-8")

    result = latexmk("paper.tex")

    assert result.returncode != 0
    assert "set $claimlink_main" in result.stderr


def test_source_build_keeps_the_runtime(paper):
    result = latexmk(
        "-jobname=main",
        "-outdir=usage",
        "paper.tex",
        env={"CLAIMLINK_SOURCE_BUILD": "1"},
    )

    assert result.returncode == 0
    assert not (paper / "build").exists()
    assert (
        (paper / "usage" / "main.clmdata")
        .read_text(encoding="utf-8")
        .startswith("#claimlink-lock:")
    )
