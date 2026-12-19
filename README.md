# ClaimLink

Ensure scientific claims in Python and LaTeX stay in sync, without copying numbers by hand.

```python
from claimlink import claim

papers = load_papers()

claim(
    "number of analyzed papers",
    len(papers),
    unit="papers",
    description="Total number of papers included in the analysis.",
)
```

Calling `claim(...)` records the value, optionally the unit and description, the caller's source location and a timestamp in `claim-lock.json`.

Warnings for changed value, moved declaration location or unavailable source location are quiet by default. Set `CLAIMLINK_VERBOSE` to `true` to print them.

## Install

```bash
pip install claimlink
```

## Export to LaTeX

```bash
claimlink export
claimlink export --input claim-lock.json --output ../Paper
```

ClaimLink writes `claimlink/claims.tex`, `claimlink/figures/` and `claimlink/tables/` into the `--output`-Directory. `claims.tex` is overwritten on every export and defines one `\csname` block per claim plus a small runtime:

Commit `claim-lock.json` and treat `claimlink/` as generated. Export deletes files in `claimlink/figures/` and `claimlink/tables/` that no artifact in the lock maps to.

In your paper you can then use the claims like this:

```latex
\input{claimlink/claims.tex}

The analysis includes \clv{number-of-analyzed-papers} papers.
```

If your publisher requires a flattened submission with no macros or `\input` in the paper, [`docs/submission-buildstep/`](https://github.com/bionetslab/ClaimLink/blob/main/docs/submission-buildstep/README.md) shows a `latexmkrc` that builds the PDF from a generated single-file copy while the source keeps the claim commands.

## Usage records

Each compile writes `<jobname>.clmdata`. Turn such a file into a JSON usage record that links numbers from a manuscript to the claims table with:

```bash
claimlink usage --input main.clmdata
claimlink usage --input main.clmdata --lock paper/claim-lock.json --output usage.json
```

`--lock` defaults to `claim-lock.json` in the current directory (or `CLAIMLINK_ROOT`), `--output` to the input path with a `.json` suffix.

## Figures and tables

Pass figure or table objects to `artifact()`. ClaimLink saves them next to the lock and records their path, description, source location, hash and size.

```python
from claimlink import artifact

fig, ax = plt.subplots()
ax.plot(epochs, loss)
artifact("training loss", fig, bbox_inches="tight")
# artifacts/training-loss.pdf

artifact("main results", df, index=False, float_format="%.2f")
# artifacts/main-results.tex
```

Supported payloads are objects with `savefig`, `write_image`, `to_latex` or `save`, plus raw LaTeX strings. `description` is ClaimLink metadata, all other keywords are forwarded to the saver, except `format`, which selects the filename suffix. Use them in LaTeX:

```latex
\clfig[width=\linewidth]{training-loss}  % in a figure float
\cltab{main-results}                     % in a table float
```

## Keys and commands

Keys are derived from claim names; names that map to the same key abort the export.

| Command                                        | Effect                                                                |
| ---------------------------------------------- | --------------------------------------------------------------------- |
| `\clv{key}`, `\clunit{key}`, `\cldesc{key}`    | Print the value, unit, or description and record the use.             |
| `\clv*{key}`, `\clunit*{key}`, `\cldesc*{key}` | Print only: no record, anchor, or usage row. For titles and captions. |
| `\clcite{key}`                                 | Print nothing and record a `cite` use.                                |
| `\clvalue{key}`                                | Expandable integer/plain-decimal accessor that records nothing.       |

`\clvalue` handles only integers and plain decimals and records no usage, so pair it with `\clcite` when the occurrence should be recorded:

```latex
\clcite{retained-findings}\num{\clvalue{retained-findings}}
```

## Claims and usage tables

```latex
\cltable   % tabular, inside a float
\cltable*  % longtable, spans pages, outside floats
\clusage   % usage table built from the previous pass
\clusage*  % longtable usage table
```

Each compile writes `<jobname>.clmdata` in the LaTeX build directory. Print usage tables from any of those files with no extra CLI step (e.g. for both the main paper and the supplement):

```latex
\usepackage{longtable}  % required by both commands

\claimlinkusagefile{main}  % rows written by main.tex
\claimlinkusageself        % rows written by this document
```

## Notebooks with nbconvert

JupyterLab works with no extra setup. A plain `jupyter nbconvert --execute` however does not tell the kernel which notebook or cell it runs, so use our bundled preprocessor instead:

```bash
pip install "claimlink[nbconvert]"

jupyter nbconvert --to notebook \
  --Exporter.preprocessors=claimlink.nbconvert.ClaimLinkPreprocessor \
  paper.ipynb
```

After a run without errors, the preprocessor removes every claim and artifact that lives in this notebook and that the run did not write. It also deletes the files of removed artifacts and prints one line per removed name to stderr. To drop a claim, delete or rename its `claim()` call and re-run the notebook. A run with a failing cell removes nothing. Interactive sessions and plain scripts never remove entries.

## License

[MIT](https://github.com/bionetslab/ClaimLink/blob/main/LICENSE). Cite it with [CITATION.cff](https://github.com/bionetslab/ClaimLink/blob/main/CITATION.cff).
