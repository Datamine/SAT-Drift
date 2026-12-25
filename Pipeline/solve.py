"""Paired numeric experiments, multiple choice, direct responses and budget probes."""

import json
import random
from fractions import Fraction
from concurrent.futures import ThreadPoolExecutor
from grading import grade, parse
from sources import PUBLIC, read_csv
from pairs import alternatives
from prompts import STRICT, PATTERN

MODELS = {
    "14b": ("qwen/qwen3-14b", "NextBit", 32),
    "27b": ("qwen/qwen3.6-27b", "Reka", 128),
    "astra": ("openai/gpt-6.3-astra", None, 128),
    "fable": ("anthropic/claude-fable-5.2", None, 128),
    "direct": ("openai/gpt-5.5", None, 128),
}


def call(client, tag, model, prompt, budget, letters="", work=False):
    name, provider, limit = MODELS[model]
    body = dict(
        model=name,
        messages=[dict(role="user", content=prompt)],
        max_tokens=budget if work else limit,
        provider=dict(require_parameters=True),
    )
    if provider:
        body["provider"]["only"] = [provider]
        body.update(temperature=0.6, top_p=0.95, reasoning={"enabled": work})
    else:
        body["reasoning"] = (
            {"effort": "none"} if model == "direct" else {"max_tokens": budget}
        )
    if not work:
        prop = {"type": "string"}
        if letters:
            prop["enum"] = list(letters)
        elif provider:
            prop["pattern"] = PATTERN
        schema = dict(
            type="object",
            properties=dict(answer=prop),
            required=["answer"],
            additionalProperties=False,
        )
        body["response_format"] = dict(
            type="json_schema",
            json_schema=dict(name="result", strict=True, schema=schema),
        )

    def decode(m, response):
        u = response["usage"]
        if provider and response["provider"].lower() != provider.lower():
            raise ValueError("Unexpected inference provider")
        return dict(
            content=m.get("content"),
            reasoning=m.get("reasoning") or "",
            tokens=u["completion_tokens"],
            input=u["prompt_tokens"],
            reported=(u.get("completion_tokens_details") or {}).get("reasoning_tokens"),
        )

    return client.request(tag, body, router=True, decode=decode)


def solve(client, row, arm, budget, trial, model):
    letters = ""
    task = "Give a single exact number or fraction, without units. Express percentages in percentage points."
    strict = STRICT
    if arm == "Choice":
        letters = "ABCDE"[: len(row["options"])]
        q = (
            row["q"]
            + "\n"
            + "\n".join(f"{letter}) {v}" for letter, v in zip(letters, row["options"]))
        )
        task = "Give the letter of the correct choice."
        strict = 'Answer strictly with JSON of the form {"answer":"<letter>"}. Give only the letter of the correct choice. No explanations.'
    else:
        q = row["stem" if arm == "Original" else "variant"]
    tag = [row["item"], arm, budget, trial]
    work = dict(reasoning="", tokens=0, input=0, reported=0)
    if budget and MODELS[model][1]:
        work = call(
            client,
            tag + ["work"],
            model,
            "Solve this math problem. " + task + "\n" + q,
            budget,
            letters,
            True,
        )
    final = call(
        client,
        tag + ["answer"],
        model,
        q
        + "\nPartial scratch work (may be wrong):\n"
        + work["reasoning"]
        + "\n"
        + strict,
        budget,
        letters,
    )
    try:
        answer = str(json.loads(final["content"])["answer"])
    except (KeyError, ValueError, TypeError):
        answer = ""
    if letters:
        reason = (
            "Invalid"
            if answer not in list(letters)
            else "Exact"
            if answer == row["key"]
            else "Miss"
        )
    else:
        key = Fraction(row["numeric" if arm == "Original" else "variant_key"])
        reason = grade(
            parse(answer), key, alternatives(row) if arm == "Original" else ()
        )
    return dict(
        item=row["item"],
        budget=budget,
        trial=trial,
        arm=arm,
        valid=int(reason != "Invalid"),
        correct=int(reason in ("Exact", "Tolerance", "Alternate")),
        input=work["input"] or final["input"],
        scratch=work["tokens"],
        reported=work["reported"] if MODELS[model][1] else final["reported"],
        final=final["tokens"],
        grade=reason,
        exact_correct=int(reason == "Exact"),
        response=answer,
    )


def experiment(client, pairs, args):
    jobs = []
    for row in pairs:
        arms = ["Original", "Variant"]
        if args.choice:
            if row["kind"] != "mc":
                continue
            arms = ["Choice"]
        for arm in arms:
            for b in args.budgets:
                jobs.extend(
                    (row, arm, b, j, args.solver) for j in range(1, args.trials + 1)
                )
    if not jobs:
        raise ValueError("No matching pairs to solve.")
    random.Random(8712).shuffle(jobs)
    print(len(jobs), "attempts including previously cached calls", flush=True)
    with ThreadPoolExecutor(args.workers) as pool:
        results = list(pool.map(lambda job: solve(client, *job), jobs))
    return sorted(results, key=lambda r: (r["item"], r["arm"], r["budget"], r["trial"]))


def sample(pairs, which):
    if which == "frontier":
        ids = {int(x["uid"].split("-")[1]) for x in read_csv(PUBLIC / "ten.csv")}
    elif which == "calibration":
        items = read_csv(PUBLIC / "items.csv")
        rng = random.Random(3627)
        ids = set()
        for era in sorted({x["era"] for x in items}):
            ids.update(
                rng.sample(sorted(int(x["item"]) for x in items if x["era"] == era), 50)
            )
    else:
        raise ValueError(which)
    selected = [r for r in pairs if r["item"] in ids]
    if len(selected) != len(ids):
        raise ValueError(f"Only {len(selected)} of {len(ids)} sample items available")
    return selected
