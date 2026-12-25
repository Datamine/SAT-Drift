"""Run from any directory. Inputs, caches and derived outputs stay under .runs/."""

import argparse
import hashlib
import re
import shutil
from client import Client, load, write
from pairs import screen, rewrite, audit
from reports import sheets, export, report, rebuild_public
from scoring import compare
from solve import experiment, MODELS
from sources import HERE, inventory, fetch, transcribe

STAGES = (
    "init",
    "fetch",
    "check",
    "transcribe",
    "audit",
    "filter",
    "rewrite",
    "solve",
    "scores",
    "report",
    "notebooks",
)
GENERATORS = {"astra": "openai/gpt-6.3-astra", "gpt54": "gpt-5.4"}


def arguments(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("stage", choices=STAGES)
    p.add_argument("--run", default="local", help="private run name")
    p.add_argument(
        "--live",
        action="store_true",
        help="allow external requests, including paid calls",
    )
    p.add_argument(
        "--matched",
        action="store_true",
        help="filter only the 1,222 recorded positions",
    )
    p.add_argument("--generator", choices=GENERATORS, default="astra")
    p.add_argument("--solver", choices=MODELS, default="14b")
    p.add_argument("--choice", action="store_true")
    p.add_argument(
        "--sample",
        choices=["all", "calibration", "frontier"],
        default="all",
        help="Restrict solver jobs to published calibration or pilot IDs",
    )
    p.add_argument("--budgets", nargs="+", type=int)
    p.add_argument("--trials", type=int)
    p.add_argument("--workers", type=int, default=4)
    args = p.parse_args(argv)
    if not re.fullmatch("[a-zA-Z0-9_-]+", args.run):
        p.error("Invalid run name")
    probe = args.solver in ("astra", "fable", "direct")
    if args.budgets is None:
        args.budgets = (
            ([0] if args.solver == "direct" else [10])
            if probe
            else ([0] if args.solver == "27b" else []) + [128, 256, 512]
        )
    if args.trials is None:
        args.trials = 3 if args.solver == "14b" else 1
    if (
        args.trials < 1
        or args.workers < 1
        or min(args.budgets) < 0
        or len(set(args.budgets)) != len(args.budgets)
    ):
        p.error("Use distinct nonnegative budgets and positive trial and worker counts")
    if probe and (
        args.choice or args.budgets != ([0] if args.solver == "direct" else [10])
    ):
        p.error("The one-call probes use their own fixed budgets and numeric responses")
    return args


def run(args, root):
    client = Client(root, args.live)
    stage = args.stage
    if stage == "init":
        (root / "inputs").mkdir(parents=True, exist_ok=True)
        if not (root / "forms.csv").exists():
            shutil.copyfile(HERE / "forms.csv", root / "forms.csv")
        return
    if stage == "notebooks":
        rebuild_public(root)
        return
    if stage == "fetch":
        if not args.live:
            raise ValueError("Specify --live to fetch private direct URLs")
        fetch(root)
        return
    if stage == "check":
        print(
            "Verified file presence and page bounds for", len(inventory(root)), "forms"
        )
        return
    if stage == "transcribe":
        rows = transcribe(root, client)
        write(root / "transcripts.json", rows)
        sheets(root, "Transcripts", rows)
        print(len(rows), "positions including excluded and missing")
        return
    if stage in ("filter", "audit"):
        rows = load(root / "transcripts.json")
        overrides = root / "corrections.json"
        corrections = load(overrides) if overrides.exists() else {}
        for row in rows:
            patch = corrections.pop(str(row["item"]), {})
            if set(patch) - {"kind", "q", "key", "options"}:
                raise ValueError("Unexpected correction fields")
            row.update(patch)
        if corrections:
            raise ValueError("Unknown correction IDs")
        if stage == "audit":
            findings = audit(rows, client)
            write(root / "audit.json", findings)
            sheets(root, "Audit", findings)
            print(sum(r["flag"] for r in findings), "flags for review")
            return
        selected, ledger = screen(rows, client, args.matched)
        write(root / "decisions.json", ledger)
        write(root / "filtered.json", selected)
        sheets(root, "Filtered", selected)
        print(len(selected), "eligible originals")
        return
    folder = root / args.generator
    if stage == "rewrite":
        selected = load(root / "filtered.json")
        if not selected:
            raise ValueError("No selected items")
        pairs, failed = rewrite(selected, client, GENERATORS[args.generator])
        write(folder / "failures.json", failed)
        write(folder / "pairs.json", pairs)
        sheets(folder, "Rewrites", pairs)
        print(len(pairs), "accepted pairs,", len(failed), "held after verification")
        return
    pairs = load(folder / "pairs.json")
    if not pairs:
        raise ValueError("No accepted pairs")
    if args.sample != "all":
        from solve import sample

        pairs = sample(pairs, args.sample)
    pair_digest = hashlib.sha256((folder / "pairs.json").read_bytes()).hexdigest()
    options = dict(
        sample=args.sample,
        solver=args.solver,
        generator=args.generator,
        budgets=args.budgets,
        trials=args.trials,
        choice=args.choice,
        pairs=pair_digest,
    )
    label = (
        args.solver
        + ("-choice" if args.choice else "-numeric")
        + "-"
        + "-".join(map(str, args.budgets))
        + f"-x{args.trials}"
    )
    results = folder / label if args.sample == "all" else folder / args.sample / label
    if stage == "solve":
        if (results / "settings.json").exists() and load(
            results / "settings.json"
        ) != options:
            raise ValueError(
                "Pairs changed. Start a separate run to preserve the previous experiment."
            )
        write(results / "settings.json", options)
        export(results, pairs, experiment(client, pairs, args))
    else:
        if load(results / "settings.json") != options:
            raise ValueError("Run settings or pairs changed")
        if stage == "scores":
            compare(root, client, results)
        elif stage == "report":
            report(results)
    print(results)


if __name__ == "__main__":
    args = arguments()
    run(args, HERE.parent / ".runs" / args.run)
