"""Private spreadsheets and notebooks. Never write into the reviewed release."""

import os
from pathlib import Path
import shutil
import sys
import pandas as pd
import nbformat as nb
from nbclient import NotebookClient
from scoring import era
from sources import PUBLIC


def workbook(path, frames):
    with pd.ExcelWriter(
        path,
        engine="xlsxwriter",
        engine_kwargs={
            "options": {"strings_to_formulas": False, "strings_to_urls": False}
        },
    ) as writer:
        for name, df in frames.items():
            df.to_excel(writer, sheet_name=name, index=False)
            ws = writer.sheets[name]
            ws.freeze_panes(1, 1)
            ws.autofilter(0, 0, len(df), len(df.columns) - 1)
            ws.autofit(450)


def sheets(root, stage, rows):
    df = pd.DataFrame(rows)
    if df.empty:
        return
    for form, group in df.groupby("form"):
        name = "".join(c if c.isalnum() or c == "-" else "_" for c in form)
        path = root / "sheets" / name[:4] / name / (stage + ".xlsx")
        path.parent.mkdir(parents=True, exist_ok=True)
        workbook(path, {stage: group})


def execute(doc, path):
    os.environ["PATH"] = (
        str(Path(sys.executable).parent) + os.pathsep + os.environ["PATH"]
    )
    NotebookClient(
        doc, timeout=180, resources={"metadata": {"path": str(path.parent.resolve())}}
    ).execute()
    nb.validate(doc)
    nb.write(doc, path)


def rebuild_public(root):
    dest = root / "reproduced"
    dest.mkdir(parents=True, exist_ok=True)
    shutil.copytree(PUBLIC, dest / "data", dirs_exist_ok=True)
    for src in sorted(PUBLIC.parent.glob("0[1-5]_*.ipynb")):
        doc = nb.read(src, 4)
        for cell in doc.cells:
            if cell.cell_type == "code":
                cell.outputs = []
                cell.execution_count = None
        execute(doc, dest / src.name)
        print("Rebuilt", src.name, flush=True)


def export(folder, pairs, results):
    folder.mkdir(parents=True, exist_ok=True)
    raw = pd.DataFrame(results)
    if raw.duplicated(["item", "budget", "trial", "arm"]).any():
        raise ValueError("Duplicate attempts")
    selected = pd.DataFrame(pairs)
    selected = selected[selected.item.isin(raw.item)].copy()
    selected["year"] = selected.form.str[:4].astype(int)
    selected["era"] = selected.year.map(era)
    selected["kind"] = selected.kind.map({"mc": "Choice", "grid": "Grid-in"})
    selected[["item", "year", "era", "form", "kind", "topic"]].to_csv(
        folder / "items.csv", index=False
    )
    selected[["item", "key_changed", "digits_changed", "revision"]].to_csv(
        folder / "rewrite_checks.csv", index=False
    )
    raw.drop(columns="response").to_csv(folder / "attempts.csv", index=False)
    workbook(folder / "results.xlsx", {"Pairs": selected, "Trials": raw})


def report(folder):
    cells = [
        nb.v4.new_markdown_cell("""# Local experiment

This report uses the results in this run directory. Each item has the same number of trials within a budget and version. For era estimates we first average within each year and give each sampled year equal weight. Small samples and mock responses cannot establish changes in exam difficulty."""),
        nb.v4.new_code_cell("""import pandas as pd
import matplotlib.pyplot as plt
from IPython.display import display
from pathlib import Path
items=pd.read_csv('items.csv')
runs=pd.read_csv('attempts.csv')
assert not runs.duplicated(['item','budget','arm','trial']).any()
assert set(runs.item)==set(items.item)
assert runs.groupby(['item','budget','arm']).size().nunique()==1
data=runs.merge(items,on='item',validate='m:1')
display(data.groupby(['budget','arm']).agg(questions=('item','nunique'),attempts=('item','size'),accuracy=('correct','mean'),valid=('valid','mean')))
annual=data.groupby(['era','year','budget','arm']).correct.mean()
display(annual.unstack(['budget','arm']))
display(annual.groupby(level=['era','budget','arm']).mean().unstack(['budget','arm']))"""),
        nb.v4.new_code_cell("""budgets=sorted(runs.budget.unique())
fig,axes=plt.subplots(len(budgets),1,figsize=(10,2.7*len(budgets)),squeeze=False,layout='constrained')
for budget,ax in zip(budgets,axes[:,0]):
    for arm,group in data[data.budget==budget].groupby('arm'):
        y=group.groupby('year').correct.mean()
        ax.plot(y.index,100*y.values,'o-',label=arm)
    ax.set(ylim=(0,100),ylabel=f'{budget} tokens (%)',xticks=sorted(items.year.unique()))
    ax.tick_params(axis='x',labelrotation=45)
    ax.grid(axis='y',alpha=.25)
axes[0,0].legend()
plt.show()"""),
        nb.v4.new_code_cell("""if set(runs.arm)=={'Original','Variant'}:
    rows=[]
    for cap,g in [*runs.groupby('budget'),('All',runs)]:
        pair=g.groupby(['item','arm']).correct.mean().unstack()
        assert pair.notna().all().all()
        a,b=pair.Original,pair.Variant
        varying=a.nunique()>1 and b.nunique()>1
        rows.append([cap,len(pair),100*(b-a).mean(),a.corr(b) if varying else None,a.rank().corr(b.rank()) if varying else None])
    display(pd.DataFrame(rows,columns=['Budget','Pairs','Rewrite minus original (pp)','Pearson','Spearman']))
if Path('era_estimates.csv').is_file():
    display(pd.read_csv('era_estimates.csv'))
    display(pd.read_csv('matched_accuracy.csv'))"""),
    ]
    execute(
        nb.v4.new_notebook(
            cells=cells,
            metadata=dict(
                kernelspec=dict(
                    name="python3", display_name="Python 3", language="python"
                )
            ),
        ),
        folder / "results.ipynb",
    )
