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

Each `claim(...)` call writes the value to `claim-lock.json`. The entry also holds the unit and description if you pass them, the source location of the call and a timestamp.

The entry always records where the latest call ran. `updated_at` changes only when the value, unit or description changes. ClaimLink stays quiet by default when a value changes or the source location is unknown. Set `CLAIMLINK_VERBOSE` to `true` to print these warnings.

## Install

```bash
pip install claimlink
```

## Export to LaTeX

```bash
claimlink export
claimlink export --input claim-lock.json --output ../Paper
```

Export writes `claimlink/claims.tex`, `claimlink/figures/` and `claimlink/tables/` into the output directory. Every export overwrites `claims.tex`. The file defines one `\csname` block per claim and the LaTeX commands listed below.

Commit `claim-lock.json` and treat `claimlink/` as generated. Export deletes files in `claimlink/figures/` and `claimlink/tables/` that no artifact in the lock maps to.

Use the claims in the paper:

```latex
\input{claimlink/claims.tex}

The analysis includes \clv{number-of-analyzed-papers} papers.
```

Some publishers require a flattened submission with no macros and no `\input`. For that case, [`docs/submission-buildstep/`](https://github.com/bionetslab/ClaimLink/blob/main/docs/submission-buildstep/README.md) has a `latexmkrc` that builds the PDF from a generated single-file copy. The source keeps the claim commands.

## Usage records

Each compile writes `<jobname>.clmdata`. `claimlink usage` turns that file into a JSON usage record, which lists every place the manuscript uses a claim:

```bash
claimlink usage --input main.clmdata
claimlink usage --input main.clmdata --lock paper/claim-lock.json --output usage.json
```

`--lock` defaults to `claim-lock.json` in `CLAIMLINK_ROOT` if set, else in the current directory. `--output` defaults to the input path with a `.json` suffix.

## Check

```bash
claimlink check
claimlink check --export ../Paper usage/main.json usage/supplement.json
```

`claimlink check` compares the lock with everything built from it and writes no files. It reports an error and exits with 1 in these cases:

- An artifact file is missing or does not match the hash in the lock.
- With `--export`, the `claimlink/claims.tex` in that directory was exported from another lock.
- A given usage record was built from another lock.

When every given usage record is current, `check` also warns about each claim and artifact that no record uses. Warnings keep the exit code at 0. `\clv*`, `\clunit*`, `\cldesc*` and a bare `\clvalue` write no usage row, so a claim cited only through them counts as unused. Pair such a claim with `\clcite`.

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

`artifact()` accepts raw LaTeX strings and objects with `savefig`, `write_image`, `to_latex` or `save`. ClaimLink stores `description` in the lock. `format` selects the file suffix. All other keywords go to the save method. Use the artifacts in LaTeX:

```latex
\clfig[width=\linewidth]{training-loss}  % in a figure float
\cltab{main-results}                     % in a table float
```

## Keys and commands

ClaimLink derives each key from the claim name. Two names that map to the same key abort the export.

| Command                                        | Effect                                                                |
| ---------------------------------------------- | --------------------------------------------------------------------- |
| `\clv{key}`, `\clunit{key}`, `\cldesc{key}`    | Print the value, unit, or description and record the use.             |
| `\clv*{key}`, `\clunit*{key}`, `\cldesc*{key}` | Print only: no record, anchor, or usage row. For titles and captions. |
| `\clcite{key}`                                 | Print nothing and record a `cite` use.                                |
| `\clvalue{key}`                                | Expand to the value, for integers and plain decimals. Record nothing. |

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
