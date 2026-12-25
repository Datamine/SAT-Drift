"""Extract and compare private score conversions, including skip sensitivity."""

import pandas as pd
from client import load, write
from sources import PUBLIC, image, pages, inventory

SKIP = (20 * 0.115 + 16 * 0.135) / (20 * (1 - 0.64) + 16 * (1 - 0.59))


def era(year):
    return "1995–2004" if year < 2005 else "2005–2015" if year < 2016 else "2017–2023"


def read_curve(client, refs, n):
    scans = []
    for height, direction in [(2040, "ascending"), (2350, "descending")]:
        prompt = (
            "Read only the Math raw-to-scaled conversion across all blocks. "
            f"Include each integer raw score from 0 through {n} in {direction} order. "
            'Keep repeats. Return JSON {"rows":[[raw,scaled],...]} with integer scores. '
            "Ignore negative scores and other subjects. Use null for illegible cells."
        )
        result = client.vision("score", prompt, [image(x, height) for x in refs])
        rows = result["rows"]
        if len(rows) != n + 1:
            raise ValueError("Incomplete conversion. Check pages or supply curves.json")
        scans.append({int(k): v for k, v in rows})
    if scans[0] != scans[1]:
        raise ValueError(
            "Conflicting conversion reads. Check cache and supply curves.json"
        )
    return scans[0]


def checked_curve(raw, n):
    curve = {int(k): v for k, v in raw.items()}
    if set(curve) != set(range(n + 1)) or curve[n] != 800:
        raise ValueError("Check conversion length and maximum")
    scores = [curve[k] for k in range(n + 1) if curve[k] is not None]
    if scores != sorted(scores) or not all(
        isinstance(x, int) and 200 <= x <= 800 for x in scores
    ):
        raise ValueError(
            "Expected increasing or tied scaled scores in the 200–800 range"
        )
    return curve


def estimates(forms, curves, items):
    # Only the seven target correspondences already used in the public article.
    targets = pd.read_csv(PUBLIC / "era_estimates.csv")[
        ["redesigned", "previous"]
    ].drop_duplicates()
    rows = []
    for f in forms:
        name = f["form"]
        if name not in curves:
            continue
        n = int(f["positions"])
        year = int(name[:4])
        curve = checked_curve(curves[name], n)
        penalty = (
            0 if year >= 2016 else int(f["five_choice"]) / 4 + int(f["four_choice"]) / 3
        )
        for new, old in targets.itertuples(index=False, name=None):
            target = new if year >= 2016 else old
            cut = min(k for k, v in curve.items() if v is not None and v >= target)
            if cut and curve[cut - 1] is None:
                raise ValueError("Illegible score adjacent to cutoff")
            row = dict(
                form=name, year=year, era=era(year), redesigned=new, previous=old
            )
            for label, omit in [
                ("benchmark", SKIP),
                ("attempt", 0),
                ("omit", 1),
                ("half", 0.5),
            ]:
                w = penalty * (1 - omit)
                row[label] = (cut + w) / (n + w)
            rows.append(row)
    if not rows:
        raise ValueError("No scoring sources or local curves supplied")
    keys = ["redesigned", "previous", "era"]
    matched = items[["form"]].merge(pd.DataFrame(rows), on="form")
    if matched.empty:
        raise ValueError("No matched forms")
    return (
        matched.groupby(keys + ["year"])[["benchmark", "attempt", "omit", "half"]]
        .mean()
        .groupby(keys)
        .mean()
        .reset_index()
    )


def compare(root, client, folder):
    overrides = root / "curves.json"
    curves = load(overrides) if overrides.exists() else {}
    forms = inventory(root, scoring=True)
    for f in forms:
        if f["scoring"] and f["form"] not in curves:
            refs = list(pages(root / "inputs", f["test"], f["scoring"]))
            curves[f["form"]] = read_curve(client, refs, int(f["positions"]))
    items = pd.read_csv(folder / "items.csv")
    result = estimates(forms, curves, items)
    write(folder / "conversions.json", curves)
    result.to_csv(folder / "era_estimates.csv", index=False)
    runs = pd.read_csv(folder / "attempts.csv")
    data = runs.merge(items[items.form.isin(curves)], on="item", validate="m:1")
    annual = data.groupby(["era", "arm", "budget", "year"]).correct.mean()
    annual.groupby(level=[0, 1, 2]).mean().to_csv(folder / "matched_accuracy.csv")
