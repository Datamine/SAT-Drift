# Running the experiment

This is a portable implementation of the study workflow. It reuses the original prompts for page transcription, eligibility, blind checks, rewriting and numeric responses, as well as the numeric parser and grading rule. The code consolidates the historical scripts so it can start with independently supplied materials. Private corrections, cached responses and earlier one-off editing scripts are excluded.

## Start offline

Use Python 3.11 from the repository root. The commands below make no model calls. Installing dependencies normally requires internet access.

```sh
python -m venv .venv
source .venv/bin/activate
python -m pip install -r Pipeline/requirements.txt
python Pipeline/test_study.py
python Pipeline/study.py notebooks
```

The tests create a temporary synthetic PDF and simulate provider responses, including a diagram exclusion, two independent key reads, an answer check, a rewrite, three budgets, grading, alternative modes, scoring and cache replay. Set `TEST_NOTEBOOK=1` to also execute the synthetic results notebook.

The `notebooks` command reruns all five public notebooks against the released CSVs. It writes copies under `.runs/local/reproduced/`. This is the path for reproducing the published numbers. A fresh experiment uses its own results notebook because the published reports include fixed sample checks and interpretations specific to the original runs.

## Supply private inputs

Use only materials you have permission to process and send to the selected providers. The repository contains no test downloads, answer keys, credentials or links to exam archives. See the [College Board permissions policy](https://privacy.collegeboard.org/copyright-trademark/request-form) before using any of its material. You can also run this workflow with your own questions.

```sh
python Pipeline/study.py init
```

This creates `.runs/local/inputs/` and a private copy of [forms.csv](forms.csv). Use `--run NAME` consistently on every command to keep another run separate. Edit the private copy. Delete rows for unavailable forms and adjust the input names and page numbers to your editions. Start with one form. Each row gives the following information.

| Field | Meaning |
| --- | --- |
| `form` | Archive label beginning with a four-digit year. Preserve the label for matching. |
| `test` | Local PDF filename inside the run's inputs folder. The supplied names are conventions. |
| `sections` | One-based PDF page ranges, inclusive. Separate sections with `|` in the order below. Use `;` within a section to combine ranges or insert a page from another file. Leave a section empty to record all its positions as missing. |
| `keys` | Key pages such as `manual.pdf:12-13` or `key.png:1`. Combine sources with `;`. Blank means that the keys must be provided locally. |
| `scoring` | Optional page or image for converting raw points to scaled Math scores. Leave blank if unavailable or supplying a private curve. |
| `positions`, `five_choice`, `four_choice` | Scored count and counts used to calculate historical wrong-answer penalties. Dropped items still have printed positions. |

[positions.csv](positions.csv) links the 1,222 published item IDs to section letters and printed numbers. Join with [items.csv](../Public/data/items.csv) on `item` for form and topic. Sections follow these conventions even if their physical order differs.

| Archive years | a | b | c |
| --- | --- | --- | --- |
| 1995–2004 | 25 multiple choice | 15 comparisons then 10 grid-ins | 10 multiple choice |
| 2005–2015 | 20 multiple choice | 8 multiple choice then 10 grid-ins | 16 multiple choice |
| 2017–2023 | No calculator, 20 | Calculator, 38 | Absent |

The study used one practice form labeled May 2004. The form labeled November 2015 has October 2013 on its cover. Some scans have missing pages or separate answer sheets. The template has 42 scoring page references. The other two scoring sources in the 44-form analysis were external transcriptions from 2012. Supply those separately to reconstruct the full sample.

If a source authorizes direct downloading, `python Pipeline/study.py fetch --live` accepts a private `.runs/local/downloads.csv` with columns `file,url,sha256`. It checks a lowercase SHA-256 digest for each direct HTTPS download. For local files, skip this step.

```sh
python Pipeline/study.py check
```

The check verifies that the specified question and key pages exist. Inspect the page assignments yourself. Page bounds alone cannot verify that two editions have the same contents.

## Transcribe and screen

**Live requests can incur substantial charges.** Provide `OPENAI_API_KEY` and `OPENROUTER_API_KEY` through the process environment. Only use `--live` when you intend to send the corresponding data. Without it, the model stages read local caches and stop on a cache miss. The study used historical model and provider identifiers. Availability and results can change.

```sh
python Pipeline/study.py transcribe --live
python Pipeline/study.py audit --live
```

OpenAI vision reads the math pages and two renderings of each answer sheet. It retains a row for every printed position. Conflicting reads leave an unknown key. The optional audit solves transcribed questions independently and flags disagreements. Review `transcripts.json`, `audit.json` and the year/form spreadsheets in `sheets/`. Correct discrepancies in a private `corrections.json`, an object mapping string item IDs to replacement fields. Accepted fields are `kind`, `q`, `options` and `key`. Use `mc` with a letter key or `grid` with numeric alternatives separated by “ or ”. Corrections apply during audit and filtering. Changes to spreadsheets alone have no effect.

```sh
python Pipeline/study.py filter --matched --live
python Pipeline/study.py rewrite --live
```

The matched filter restricts eligibility to the published positions. Omit `--matched` to assess every available item, including new forms. The screen excludes visual, missing, unresolved and comparison rows, tests layout and numeric answerability, checks edits that remove option references and asks an independent solver to verify the result. Review `decisions.json` and `filtered.json`. A source without a usable key needs local review. An unmatched position has an ID starting at 100000 and a default topic of Other.

GPT-6.3 Astra drafts each rewrite, solves it in a separate blind request and compares it to the original without answer keys. The pipeline retries flagged variants for up to six rounds. Inspect `astra/pairs.json` and `astra/failures.json`. An accepted pair must have an agreed rational answer and pass review. The screen can retain a different number of questions even with identical PDFs. The historical study reused 606 earlier pairs, included item-specific repairs and occasionally relied on calculated answers. This implementation screens the supplied material afresh and requires explicit local corrections for missing keys.

## Run the main experiment

```sh
python Pipeline/study.py solve --live
python Pipeline/study.py scores --live
python Pipeline/study.py report
```

The default solver is Qwen3-14B on NextBit with temperature 0.6 and top-p 0.95. It gets the question alone, then the question and partial work with explicit reasoning disabled. The second request allows 32 tokens. Three attempts per version at each of 128, 256 and 512 work tokens give 18 attempts per pair. At 1,222 pairs that is 43,992 solver calls before retries, separate from transcription and rewriting. Use `--workers` to control concurrency. Responses are cached by request and attempt in the private run folder. Rerun the same command to resume. Use another run name for independent draws.

The grader accepts rational equivalents, an absolute difference up to 10⁻⁹ from the numeric key and exact listed alternatives for original grid-ins. Invalid answers count as misses. Results go into `astra/14b-numeric-128-256-512-x3/`. The workbook contains private answers. The CSVs hold measured outcomes, metadata and rewrite checks. The generated `results.ipynb` presents yearly and era estimates, budget comparisons and paired correlations for the new run.

The `scores` stage is optional. It reads conversions twice and rejects conflicting values. Alternatively, supply a private `curves.json` mapping form labels to objects with decimal raw score strings from zero to the scored maximum and integer scaled values. Leave the corresponding scoring page blank. Use JSON null for an illegible value only where it does not affect a cutoff. The calculation uses the seven target correspondences in [the published estimates](../Public/data/era_estimates.csv), weights forms by retained items within each year and gives observed years equal weight. The [scoring notebook](../Public/05_SAT_Scoring.ipynb) explains the omission assumptions and sources. Without scoring inputs, skip directly to `report`.

## Alternative experiments

Use the same generator, solver, sample, choice flag, budgets and trials on the corresponding `report` or `scores` command. A zero Qwen work budget skips the work request. Provider-reported reasoning can differ from a requested budget.

```sh
python Pipeline/study.py solve --choice --live
python Pipeline/study.py rewrite --generator gpt54 --live
python Pipeline/study.py solve --generator gpt54 --live
python Pipeline/study.py solve --generator gpt54 --solver 27b --live
python Pipeline/study.py solve --generator gpt54 --sample calibration --solver 14b --budgets 0 32 64 128 256 512 --trials 3 --live
python Pipeline/study.py solve --generator gpt54 --sample calibration --solver 27b --budgets 0 32 64 128 256 512 --trials 3 --live
python Pipeline/study.py solve --generator gpt54 --sample frontier --solver astra --live
python Pipeline/study.py solve --generator gpt54 --sample frontier --solver fable --live
python Pipeline/study.py solve --generator gpt54 --sample frontier --solver direct --live
```

The calibration sample uses 50 published positions per era. The frontier sample uses nine recorded pairs. These modes require those positions to pass the local checks. The 27B run defaults to a single draw, a 128-token final allowance and the Reka provider. The frontier probes request 10 reasoning tokens for Astra and Fable and direct answers from GPT-5.5. The original pilots, ad hoc revisions and sampling decisions are documented in the [supplementary notebook](../Public/03_Supplementary_Experiments.ipynb). New stochastic runs cannot recover the exact historical draws.

## Keep local materials private

All working files, caches, workbooks and new reports stay under `.runs/`. These files may contain source material. Do not attach them to issues, copy them into tracked paths or force-add them. Review changes before sharing.

SAT® is a registered trademark of the College Board. This independent project has no affiliation with or endorsement from the College Board.
