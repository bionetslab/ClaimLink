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

When export overwrites an existing `claims.tex`, it lists what the paper will show differently:

```
    artifacts
      changed  training-loss.pdf
    claims
      removed  old-claim
      added    new-claim                          7
      changed  number-of-analyzed-papers          41 → 42
      changed  unit of number-of-analyzed-papers  (none) → papers

    wrote claimlink/claims.tex
```

Additions are green and removals red in a terminal. Set `NO_COLOR` to turn colors off. The icons need a [Nerd Font](https://www.nerdfonts.com/). A figure or table counts as changed when its bytes differ, so set `SOURCE_DATE_EPOCH` to keep plot libraries from embedding the current date.

Use the claims in the paper:

```latex
\input{claimlink/claims.tex}

The analysis includes \clv{number-of-analyzed-papers} papers.
```

## Flattened submission

Some publishers require a single `.tex` file with no custom macros and no `\input`. Export writes `claimlink/latexmkrc.pl`, a latexmk hook that builds the paper from such a copy. Load it from the `latexmkrc` in your project root:

```perl
our $claimlink_main = 'paper.tex';
do './claimlink/latexmkrc.pl' or die($@ || "latexmkrc: claimlink/latexmkrc.pl: $!\n");
```

Every `latexmk` build of `paper.tex` then recreates `build/` with the following contents:

- `paper.tex` with every claim command replaced by its value, every `\clfig` replaced by `\includegraphics` and every `\cltab` replaced by the table source
- the figures, the class, the `.sty`, `.bst` and `.bib` files and the PDF

The hook copies `build/paper.pdf` to `paper.pdf` in the project root. Overleaf runs the hook too, if you commit the `claimlink/` folder. Submit the contents of `build/`. An unknown key or a usage table command in the main file stops the build.

Export refreshes the hook, so it always matches the LaTeX commands of the installed ClaimLink version. Set `CLAIMLINK_SOURCE_BUILD=1` to build from the source with the full runtime, for example to write the `.clmdata` file for `claimlink usage`:

```bash
CLAIMLINK_SOURCE_BUILD=1 latexmk -pdf -jobname=main -outdir=build/usage paper.tex
```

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
- With `--export`, another ClaimLink version wrote that `claimlink/claims.tex`.
- A given usage record was built from another lock.

When every given usage record is current, it warns about each claim and artifact that no record uses. Warnings keep the exit code at 0. `\clv*`, `\clunit*`, `\cldesc*` and a bare `\clvalue` write no usage row, so a claim cited only through them counts as unused. Pair such a claim with `\clcite`.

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
