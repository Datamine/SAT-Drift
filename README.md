# An independent study of model accuracy on SAT® Math questions

How often did Qwen3-14B solve selected questions from 1995–2023 under fixed generation limits? This release contains the statistical analysis and measured outcomes for 1,222 paired questions from 59 archived forms across 22 sampled years. It includes 21,996 graded attempts in the main study.

SAT® is a registered trademark of the College Board. This independent project has no affiliation with or endorsement from the College Board.

## Two ways to reproduce the study

- **Recalculate the published results** with the [five notebooks](#read-the-results) and recorded grades in [Public/](Public/). This works offline after setup.
- **Run a new experiment** with [the pipeline and instructions](Pipeline/README.md). The scripts cover input checks, PDF transcription, independent answer checks, filtering, rewrites, model calls, grading, scoring, spreadsheet export and notebook generation. Start with the offline synthetic test. Live runs require your own authorized materials and API access.

## What is distributed

| Material | Included in this repository | Kept private |
| --- | --- | --- |
| Exam coverage | Form labels, page ranges, question positions, counts and selection summaries | Exam PDFs, scans, page images and transcripts |
| Question pairs | Study IDs, topics, response formats and rewrite checks | Original and rewritten questions, answer options, keys and validation text |
| Model runs | Correctness, grading categories, token counts and experiment settings | Prompts containing actual questions, model answers, reasoning traces and raw API logs |
| Scoring | Aggregate estimates by era and assumptions about skipped questions | Form-level conversion tables and scoring sheets |
| Analysis | Five runnable notebooks, 20 results CSVs, pipeline scripts, prompt templates, metadata and tests | Private notebooks with embedded data, workbooks, source URLs, correction records and historical working files |

We omit test materials and close rewrites to avoid redistributing exam content. You can recompute accuracy, correlations, confidence intervals and trends from the recorded grades. The public implementation combines the original methods into a new workflow. Repeating transcription, rewriting, inference or grading requires the underlying material. Fresh model calls and local corrections can change the sample and results. The scoring analysis starts from aggregate estimates, so you cannot independently reconstruct the original conversion tables from this release.

Please keep exam material out of issues, pull requests and attachments.

## Read the results

| Notebook | What you can check |
| --- | --- |
| [01 · Main results](Public/01_SAT_Math.ipynb) | Coverage, accuracy over time, budget comparisons, changes between eras and uncertainty |
| [02 · Methodology](Public/02_Methodology.ipynb) | Rewrite checks, scoring summaries, correlations, the change in the rewrite penalty and sensitivity to question mix |
| [03 · Supplementary experiments](Public/03_Supplementary_Experiments.ipynb) | Alternative generators, model comparisons, multiple choice and pilot experiments |
| [04 · Era trends](Public/04_SAT_Era_Trends.ipynb) | Slopes within eras, estimated changes around redesigns and sensitivity to individual years |
| [05 · Scoring analysis](Public/05_SAT_Scoring.ipynb) | Model outcomes for the 44 forms with conversion data, aggregate scoring estimates and sensitivity to skipping assumptions |

The main comparison gives each sampled year equal weight within its era. Some tables instead weight each question equally. The notebooks identify the weighting used. These results concern model performance on selected items. Establishing a change in student preparation or score comparability requires additional evidence.

## Reproduce the statistics

Saved tables and figures can be viewed directly. To rerun, keep the notebooks and the data directory together. Starting at the repository root with a Python 3.11 environment, run the following commands.

```sh
cd Public
python -m pip install -r requirements.txt
python -m pip install jupyterlab
python -m jupyterlab
```

Open a notebook and run all cells from the `Public/` directory. All five analyses run offline after setup. No API key is needed.

## What is in the data

- [items.csv](Public/data/items.csv) maps a study item ID to an archive form, year, era, source format and broad topic. IDs link both versions across budgets.
- [attempts.csv](Public/data/attempts.csv) has three trials per version per budget. Original and Variant identify the original and GPT-6.3 Astra rewrite. The binary correct and exact_correct columns give current and earlier grades. The grade column distinguishes exact, tolerance and alternate matches from misses and invalid outputs. Input, scratch, reported and final are token counts.
- [rewrite_checks.csv](Public/data/rewrite_checks.csv) contains indicators for changes in the key or numerals and the revision number. [coverage.csv](Public/data/coverage.csv) summarizes selection by year.
- [forms.csv](Public/data/forms.csv) describes coverage and provenance categories. [era_estimates.csv](Public/data/era_estimates.csv) contains aggregate estimates grouped by target, previous score and era. The latest scoring sample spans 2017–2021. The scoring notebook explains the calculation and cites the reference sources.
- The remaining CSVs support calibration, earlier experiments and model comparisons. Earlier experiments may use different prompts, rewrites or attempt counts.

## Updating the release

Private experiment files go under `.runs/`. The root [`.gitignore`](.gitignore) allows only the files listed for publication. Keep the public notebooks in `Public/` separate from private working copies. Before committing, review the staged files and inspect notebook outputs and metadata. The ignore rules check filenames only and cannot detect private content written into an allowed file.
