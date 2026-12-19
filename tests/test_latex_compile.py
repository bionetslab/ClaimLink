import math
import re
import shutil
import subprocess
import zlib
from dataclasses import dataclass
from pathlib import Path

import pytest

from claimlink import storage
from claimlink.cli import main
from claimlink.latex import claim_key, generate

PDFLATEX, PDFTOTEXT, PDFINFO = (
    shutil.which(tool) for tool in ("pdflatex", "pdftotext", "pdfinfo")
)
pytestmark = pytest.mark.skipif(
    not (PDFLATEX and PDFTOTEXT and PDFINFO), reason="needs pdflatex and poppler"
)
HEADER = "#claimlink-lock:" + "0" * 64
LONGTABLE = "\\usepackage{longtable}"
TINY_PAGE = "\\pagestyle{empty}\\pdfpagewidth=3cm\\pdfpageheight=2cm"
LINKED = LONGTABLE + "\n\\usepackage[hidelinks]{hyperref}"


def claim(
    name: str,
    value: object = 1,
    unit: str | None = None,
    description: str | None = None,
    file: str = "paper/analysis.py",
    **at: object,
) -> dict:
    location = {
        "type": "notebook" if "cell_id" in at else "script",
        "file": file,
        "line": 1,
        **at,
    }
    return {
        "name": name,
        "value": value,
        "unit": unit,
        "description": description,
        "location": location,
    }


def lock(*claims: dict, artifacts: dict | None = None) -> dict:
    return {
        "schema_version": 1,
        "claims": {c["name"]: c for c in claims},
        "artifacts": artifacts or {},
    }


def paper_like(count: int) -> dict:
    units = ["articles", "findings", None, "percent"]
    return lock(
        *[
            claim(
                f"{units[i % 4] or 'tests'} in a typical claim name {i:02d}",
                [295, 0.062, "13 of 46", 9999][i % 4],
                units[i % 4],
                "Number of findings per article that reviewers judged valid."
                if i % 3 == 0
                else None,
                f"0{i % 5 + 1}_analysis.ipynb",
                cell_id=str(i % 9 + 1),
                line=i + 1,
            )
            for i in range(count)
        ]
    )


@dataclass
class Build:
    code: int
    raw: str
    log: str
    rows: list[str]
    pdf: Path

    @property
    def text(self) -> str:
        return re.sub(r"\s+", " ", self.raw)

    @property
    def bare(self) -> str:
        return re.sub(r"\s+", "", self.raw)

    @property
    def usage(self) -> str:
        return self.text.split("Used as", 1)[-1]

    def page_lines(self, page: int) -> list[str]:
        out = run(
            [PDFTOTEXT, "-layout", "-f", str(page), "-l", str(page), self.pdf, "-"]
        )
        return [line.strip() for line in out.splitlines() if line.strip()]

    def pages(self) -> int:
        return int(re.search(r"Pages:\s+(\d+)", run([PDFINFO, self.pdf]))[1])

    def destinations(self) -> str:
        return run([PDFINFO, "-dests", self.pdf])

    def links(self) -> int:
        data = self.pdf.read_bytes()
        streams = re.findall(rb"stream\r?\n(.*?)\r?\nendstream", data, re.DOTALL)
        blobs = [data, *(zlib.decompress(s) for s in streams if s.startswith(b"x"))]
        return sum(blob.count(b"/Subtype /Link") for blob in blobs)


def run(command: list) -> str:
    return subprocess.run(command, capture_output=True, text=True, check=True).stdout


def build(
    directory: Path,
    body: str,
    claims: dict | None = None,
    preamble: str = "",
    options: str = "",
    document: str = "article",
    passes: int = 2,
    name: str = "main",
    outdir: str = ".",
) -> Build:
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "claims.tex").write_text(
        generate(claims or lock(claim("known"))), encoding="utf-8"
    )
    source = "\n".join(
        [
            f"\\documentclass[{options}]{{{document}}}",
            preamble,
            "\\input{claims.tex}",
            "\\begin{document}",
            body,
            "\\end{document}\n",
        ]
    )
    (directory / f"{name}.tex").write_text(source, encoding="utf-8")
    (directory / outdir).mkdir(exist_ok=True)
    for _ in range(passes):
        result = subprocess.run(
            [
                PDFLATEX,
                "-interaction=nonstopmode",
                f"-output-directory={outdir}",
                f"{name}.tex",
            ],
            cwd=directory,
            capture_output=True,
            text=True,
            check=False,
        )
        if result.returncode:
            break
    output = directory / outdir
    pdf = output / f"{name}.pdf"
    data = output / f"{name}.clmdata"
    return Build(
        code=result.returncode,
        raw=run([PDFTOTEXT, "-layout", pdf, "-"]) if result.returncode == 0 else "",
        log=(output / f"{name}.log").read_text(encoding="utf-8", errors="replace"),
        rows=data.read_text(encoding="utf-8").splitlines()[1:] if data.exists() else [],
        pdf=pdf,
    )


MAIN = lock(
    claim("number of analyzed papers", 124, "papers", "Total papers."),
    claim("model accuracy", 0.917),
    claim("tiny effect", 0.00001),
    claim("silent claim", "HIDDEN"),
    claim("table only claim", "TBLONLY", "widgets", "Table only row."),
)
BODY = r"""
BEFORE\clcite{silent-claim}AFTER
\section{Intro}
Value \clv{number-of-analyzed-papers} and unit \clunit{number-of-analyzed-papers}.
Description: \cldesc{number-of-analyzed-papers}. Tiny: \clv{tiny-effect}. $x = \clv{tiny-effect}$.
\newpage
\section{Results}
Accuracy \clv{model-accuracy}.

\cltable

\clusage
"""
ROWS = [
    "silent-claim,cite,1,0,1",
    "number-of-analyzed-papers,value,2,1,1",
    "number-of-analyzed-papers,unit,3,1,1",
    "number-of-analyzed-papers,description,4,1,1",
    "tiny-effect,value,5,1,1",
    "tiny-effect,value,6,1,1",
    "model-accuracy,value,7,2,2",
]


def test_document_prints_claims_and_records_every_use(tmp_path):
    preamble = "\\usepackage{hyperref}\n\\input{claims.tex}"
    first = build(tmp_path, BODY, MAIN, preamble, passes=1)
    (tmp_path / "main.clmdata").write_text(
        f"{HEADER}\nstale,row,9,9,9\n", encoding="utf-8"
    )

    second = build(tmp_path, BODY, MAIN, preamble, passes=2)

    for text in (
        "BEFOREAFTER",
        "124 and unit papers",
        "Total papers.",
        "1 × 10",
        "TBLONLY",
        "Table only row.",
    ):
        assert text in second.text
    assert "value" not in first.usage
    for row in (
        "silent claim cite 0 1",
        "number of analyzed papers unit 1 1",
        "model accuracy value 2 2",
    ):
        assert row in second.usage
    assert (tmp_path / "main.clmdata").read_text().splitlines()[
        0
    ] == f"#claimlink-lock:{storage.fingerprint(MAIN)}"
    assert second.rows == ROWS
    assert second.links() > 0
    assert '"cl:1"' in second.destinations() and '"cl:7"' in second.destinations()
    assert "does not exist" not in second.log and "warning (dest)" not in second.log


@pytest.mark.parametrize(
    ("body", "preamble", "document", "printed", "rows"),
    [
        (
            "\\sbox0{\\clv{known}}Real \\clv{known}.\\newpage Last \\clv{known}.",
            "",
            "article",
            ["Real1.", "Last1."],
            ["known,value,2,0,1", "known,value,3,0,2"],
        ),
        (
            "\\section{Results \\clv{known}}",
            "",
            "article",
            ["Results1"],
            ["known,value,1,1,1"],
        ),
        (
            "\\begin{figure}\\caption{Cap \\clv{known}}\\end{figure}",
            "",
            "article",
            ["Cap1"],
            ["known,value,1,0,1"],
        ),
        (
            "\\tableofcontents\\section{Results \\clv{known}}",
            "",
            "article",
            ["Results1"],
            ["known,value,1,0,1", "known,value,2,1,1"],
        ),
        (
            "\\tableofcontents\\section{R \\clv*{known} \\clunit*{known}}\\begin{figure}\\caption{C \\cldesc*{known}}\\end{figure}",
            "",
            "article",
            ["R1u", "Cd"],
            [],
        ),
        (
            "Text \\num{\\clvalue{known}} $\\num{\\clvalue{known}}$",
            "\\usepackage{siunitx}",
            "article",
            ["Text11"],
            [],
        ),
        (
            "\\clv{known}\\clcite{known}",
            "",
            "letter",
            ["1"],
            ["known,value,1,0,1", "known,cite,2,0,1"],
        ),
    ],
    ids=["sbox", "title", "caption", "toc", "starred", "clvalue", "letter"],
)
def test_where_a_use_is_recorded(tmp_path, body, preamble, document, printed, rows):
    result = build(
        tmp_path, body, lock(claim("known", 1, "u", "d")), preamble, document=document
    )

    assert result.code == 0, result.log[-2000:]
    assert all(text in result.bare for text in printed)
    assert result.rows == rows


def test_special_characters_render(tmp_path):
    value = '% $ & # _ { } ~ ^ \\ < > | "'
    claims = lock(
        claim("weird", value, description="line one\nline two"), claim("tilde", "a~b^c")
    )

    result = build(
        tmp_path, "\\clv{weird} \\cldesc{weird} \\clv{tilde} $\\clv{tilde}$", claims
    )

    text = result.bare.replace("\u02dc", "~").replace("\u02c6", "^")
    assert "%$&#" in text and "{}~^\\<>|" in text and "lineonelinetwo" in text
    assert text.count("a~b^c") == 2


def test_cross_document_usage_tables(tmp_path):
    claims = lock(
        claim("main value", 7),
        claim("main cite", 8),
        claim("main desc", 9),
        claim("self value", 10),
    )
    build(
        tmp_path,
        "Value \\clv{main-value} \\clunit{main-value} \\clcite{main-cite}.\\newpage\\section{R}\\cldesc{main-desc}",
        claims,
    )
    supplement = "\\section{S}Self \\clv{self-value}.\\claimlinkusagefile{main}\\claimlinkusageself"

    first = build(tmp_path, supplement, claims, LINKED, name="supplement", passes=1)
    second = build(tmp_path, supplement, claims, LINKED, name="supplement", passes=1)

    assert "main desc description 1 2" in first.text and "self value" not in first.text
    for row in (
        "main value value 0 1",
        "main value unit 0 1",
        "main cite cite 0 1",
        "main desc description 1 2",
        "self value value 1 1",
    ):
        assert row in second.text
    assert second.text.count("Used as") == 2
    assert second.links() == 1
    assert '"cl:1"' in second.destinations()
    assert "Overfull" not in second.log and "does not exist" not in second.log


def test_self_table_survives_a_second_input_and_no_hyperref(tmp_path):
    body = "\\input{claims.tex}Value \\clv{known}.\\claimlinkusageself"

    result = build(tmp_path, body, preamble=LONGTABLE)

    assert result.text.count("known value 0 1") == 1
    assert result.rows == ["known,value,1,0,1"]
    assert result.links() == 0


def test_malformed_self_line_warns_once_and_is_replaced(tmp_path):
    (tmp_path / "main.clmdata").write_text(
        f"{HEADER}\nbroken,line,only,three\n", encoding="utf-8"
    )

    first = build(
        tmp_path, "Value \\clv{known}.\\claimlinkusageself", preamble=LINKED, passes=1
    )
    second = build(
        tmp_path, "Value \\clv{known}.\\claimlinkusageself", preamble=LINKED, passes=1
    )

    assert "malformed usage line in main.clmdata" in first.log
    assert "malformed usage line" not in second.log
    assert "known value 0 1" in second.text


@pytest.mark.parametrize(
    ("content", "printed", "absent", "warning"),
    [
        (None, ["Name Used as Section Page"], [], "no usage data in extra.clmdata"),
        ("", ["Name Used as Section Page"], [], "no usage data in extra.clmdata"),
        (
            "main-value,value,1,,iv\n   \nmain-desc,description,2,3,7\n2x-faster,unit,3,2.1,12\nunknown-key,unit,4,2,4\ntoo,many,fields,one,two,three\nmain-desc,value,2\n",
            [
                "main value value iv",
                "main desc description 3 7",
                "2x faster unit 2.1 12",
                "unknown-key unit 2 4",
            ],
            ["too many", "main desc value"],
            "malformed usage line in extra.clmdata",
        ),
    ],
    ids=["missing", "empty", "mixed"],
)
def test_usage_file_reading(tmp_path, content, printed, absent, warning):
    if content is not None:
        (tmp_path / "extra.clmdata").write_text(
            f"{HEADER}\n{content}", encoding="utf-8"
        )
    claims = lock(claim("main value"), claim("main desc"), claim("2x faster"))

    result = build(tmp_path, "\\claimlinkusagefile{extra}", claims, LINKED, passes=1)

    assert all(text in result.text for text in printed)
    assert not any(text in result.text for text in absent)
    assert warning in result.log
    assert "! LaTeX Error" not in result.log and "Overfull" not in result.log


@pytest.mark.parametrize(
    ("body", "preamble", "messages"),
    [
        *[
            (f"\\{command}{{nope}}", "", ["unknown key"])
            for command in (
                "clv",
                "clv*",
                "clunit",
                "clunit*",
                "cldesc",
                "cldesc*",
                "clcite",
                "clvalue",
            )
        ],
        (
            "\\clv{fig}",
            "\\usepackage{graphicx}",
            ["unknown key", "has no exported value"],
        ),
        (
            "\\clfig{known}",
            "\\usepackage{graphicx}",
            ["unknown key", "is not an artifact"],
        ),
        ("\\clfig{nope}", "\\usepackage{graphicx}", ["unknown key"]),
        *[
            (command, "", ["longtable"])
            for command in (
                "\\cltable*",
                "\\clusage*",
                "\\claimlinkusagefile{main}",
                "\\claimlinkusageself",
            )
        ],
    ],
)
def test_misuse_is_a_latex_error(tmp_path, body, preamble, messages):
    claims = lock(claim("known"), artifacts={"fig": {"name": "fig", "path": "fig.pdf"}})

    result = build(tmp_path, body, claims, preamble, passes=1)

    assert result.code != 0
    assert all(message in result.log for message in messages)
    assert "Missing \\endcsname" not in result.log and "Use of ???" not in result.log


def test_output_directory_still_finds_its_records(tmp_path):
    result = build(tmp_path, "\\section{R}Value \\clv{known}.\\clusage", outdir="out")

    assert (tmp_path / "out" / "main.clm").exists()
    assert "known value 1 1" in result.usage


def test_common_packages_load_around_the_runtime(tmp_path):
    claims = lock(
        *[claim(f"claim {i}", i, "units", f"Desc {i}.") for i in range(1, 13)]
    )
    preamble = f"\\usepackage{{array}}\n{LINKED}\n\\input{{claims.tex}}\n\\usepackage{{cleveref}}"
    body = (
        "\\section{Results}\\label{sec:one}Value \\clv{claim-1}; cited \\clcite{claim-2}.\n"
        "\\begin{figure}[h]\\caption{A figure.}\\label{fig:one}\\end{figure}\n"
        "See \\cref{sec:one} and \\cref{fig:one}.\n"
        "\\typeout{STRETCH=\\arraystretch}\\cltable\\typeout{STRETCH=\\arraystretch}"
        "\\cltable*\\typeout{STRETCH=\\arraystretch}\\newpage\\clusage*"
    )

    result = build(tmp_path, body, claims, preamble)

    assert result.code == 0, result.log[-2000:]
    assert "! LaTeX Error" not in result.log and "@cref@stack@top" not in result.log
    assert len(set(re.findall(r"STRETCH=([\d.]+)", result.log))) == 1
    assert "claim 12" in result.text


def test_claims_table_groups_rows_by_file(tmp_path):
    claims = lock(
        claim("analysis claim", 124, "papers", "Total papers.", line=5),
        claim(
            "notebook claim",
            7,
            "GB",
            "From a cell.",
            file="notebooks/result_50%.ipynb",
            cell_id="13",
            line=32,
        ),
        claim(
            "second claim", 3, file="notebooks/result_50%.ipynb", cell_id="2", line=4
        ),
        claim("special claim", 5, "50%_done", file="results_50%/part%20.ipynb", line=5),
        {"name": "lost claim", "value": 1, "location": {}},
        artifacts={
            "fig": {"name": "fig", "path": "fig.pdf"},
            "tab": {"name": "tab", "path": "t.tex"},
        },
    )

    result = build(
        tmp_path, "\\begin{table}[h]\\cltable\\caption{Claims.}\\end{table}", claims
    )

    text = result.text
    assert "Name Value / Kind Location Description" in text and "Unit" not in text
    assert text.count("paper/analysis.py") == 1
    assert text.index("50%.ipynb") < text.index("paper/analysis.py")
    for fragment in (
        "cell 13, line 32",
        "cell 2, line 4",
        "line 5",
        "Total papers.",
        "(no location)",
        "fig Figure",
        "tab Table",
    ):
        assert fragment in text
    assert re.search(r"124\s+papers", text) and re.search(r"5\s+50%", text)
    assert "Overfull" not in result.log
    assert "Name" in build(tmp_path / "empty", "\\cltable", lock()).text


LONG_PATHS = [
    "experiments/very/long/directory/structure/results/tables/some-directory-xxx/final-report-notebook.ipynb",
    "experiments/very/long/directory/structure/results/tables/some-directory-xxx/long-directory-name-for-notebook-data/appendice/supplement/materials/scripts/intermediate/cleane/final-report-notebook.ipynb",
    "/srv/claimlink/project/notebooks/absolute-report.ipynb",
]


@pytest.mark.parametrize("path", LONG_PATHS, ids=["103", "200", "absolute"])
@pytest.mark.parametrize(
    "command", ["\\cltable", "\\cltable*", "\\clusage", "\\clusage*"]
)
def test_long_names_and_paths_wrap(tmp_path, path, command):
    name = ("long claim name " * 9).strip()
    body = f"\\clv{{{claim_key(name)}}}\n\n{command}"

    result = build(tmp_path, body, lock(claim(name, file=path)), LINKED)

    assert result.code == 0, result.log[-2000:]
    assert "Overfull" not in result.log and "cmtt/bx" not in result.log


@pytest.mark.parametrize(
    ("options", "preamble", "pages"),
    [("a4paper", "\\usepackage[a4paper,margin=2.5cm]{geometry}", 1), ("12pt", "", 2)],
)
def test_paper_sized_table_fits_the_page(tmp_path, options, preamble, pages):
    result = build(
        tmp_path, "\\cltable*", paper_like(46), f"{LONGTABLE}\n{preamble}", options
    )

    assert result.pages() == pages
    first_row = next(
        line
        for line in result.raw.splitlines()
        if "articles in a typical claim name 00" in line
    )
    assert "295" in first_row and "cell 1, line 1" in first_row
    assert "Overfull" not in result.log and "needs at least" not in result.log


@pytest.mark.parametrize("size", [10, 11, 12])
def test_table_width_warning_matches_its_minimum(tmp_path, size):
    narrow = build(
        tmp_path / "narrow",
        "\\cltable",
        lock(claim("alpha", 1, "unit", "Description")),
        "\\usepackage[textwidth=150pt]{geometry}",
        f"{size}pt",
    )
    minimum = float(re.search(r"needs at least ([\d.]+)pt", narrow.log)[1])
    assert minimum < (240 if size == 10 else 280)

    for width, warns in ((math.floor(minimum) - 1, True), (math.ceil(minimum), False)):
        result = build(
            tmp_path / str(width),
            "\\cltable*",
            paper_like(46),
            f"{LONGTABLE}\n\\usepackage[textwidth={width}pt]{{geometry}}",
            f"{size}pt",
        )
        assert ("needs at least" in result.log) is warns
        assert warns or "Overfull \\hbox" not in result.log


def test_long_tables_break_across_pages(tmp_path):
    claims = lock(
        *[
            claim(f"long claim {i:02d}", i, "units", file="paper/long-group.py", line=i)
            for i in range(1, 66)
        ],
        *[
            claim(f"short claim {i}", i, file="paper/short-group.py", line=i)
            for i in range(1, 4)
        ],
    )
    uses = "".join(f"\\clv{{long-claim-{i:02d}}}\n" for i in range(1, 66))

    result = build(tmp_path, f"\\cltable*\\newpage {uses}\\clusage*", claims, LINKED)

    assert result.pages() >= 4
    for page in range(1, result.pages() + 1):
        content = [line for line in result.page_lines(page) if not line.isdigit()]
        assert content[-1] not in {"paper/long-group.py", "paper/short-group.py"}
    assert result.raw.count("Name") >= 4
    assert result.links() == 65
    assert '"cl:65"' in result.destinations()
    assert "Overfull" not in result.log and "warning (dest)" not in result.log


def test_artifacts_print_and_record_their_uses(tmp_path):
    build(tmp_path / "figure", "TINY", preamble=TINY_PAGE, passes=1)
    shutil.copy(tmp_path / "figure" / "main.pdf", tmp_path / "figure.pdf")
    (tmp_path / "table.tex").write_text("TABLECONTENT\n", encoding="utf-8")
    artifacts = {
        "result figure": {
            "name": "result figure",
            "path": "figure.pdf",
            "description": "A figure.",
        },
        "result table": {"name": "result table", "path": "table.tex"},
    }
    body = "\\clfig[width=2cm]{result-figure}\\clfig{result-figure}\\cltab{result-table}\n\n\\cltable\n\n\\clusage"

    result = build(
        tmp_path,
        body,
        lock(claim("alpha"), artifacts=artifacts),
        "\\usepackage{graphicx}",
    )

    assert "TABLECONTENT" in result.text and "TINY" in result.text
    assert (
        result.usage.count("result figure figure") == 2
        and "result table table" in result.usage
    )
    assert [row.split(",")[:2] for row in result.rows] == [
        ["result-figure", "figure"]
    ] * 2 + [["result-table", "table"]]


def test_exported_paper_compiles(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    build(tmp_path / "figure", "TINY", preamble=TINY_PAGE, passes=1)
    shutil.copy(tmp_path / "figure" / "main.pdf", tmp_path / "figure.pdf")
    (tmp_path / "table.tex").write_text("TABLECONTENT\n", encoding="utf-8")
    artifact = {"description": None, "file": {"sha256": "", "size": 0}}
    storage.save(
        tmp_path / "claim-lock.json",
        lock(
            claim("alpha"),
            artifacts={
                "figure": {"name": "figure", "path": "figure.pdf", **artifact},
                "table": {"name": "table", "path": "table.tex", **artifact},
            },
        ),
    )
    assert main(["export", "--output", "paper"]) == 0
    (tmp_path / "paper" / "main.tex").write_text(
        "\\documentclass{article}\\usepackage{graphicx}\\input{claimlink/claims.tex}"
        "\\begin{document}\\clfig[width=2cm]{figure}\\cltab{table}\\end{document}\n",
        encoding="utf-8",
    )

    subprocess.run(
        [PDFLATEX, "-interaction=nonstopmode", "main.tex"],
        cwd=tmp_path / "paper",
        capture_output=True,
        check=True,
    )

    assert "TABLECONTENT" in run([PDFTOTEXT, tmp_path / "paper" / "main.pdf", "-"])
