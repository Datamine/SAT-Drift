"""Expanded eligibility screen and independently checked rewrites."""

import collections
import random
import re
from fractions import Fraction
import prompts
from grading import parse
from sources import PUBLIC, read_csv, roster


def batches(rows, n):
    for i in range(0, len(rows), n):
        yield rows[i : i + n]


def bulky(q):
    lines = [line.strip().strip("|") for line in q.splitlines() if "|" in line]
    return (
        len(lines) > 7
        or sum(line.count("|") for line in lines) >= 12
        or any(line.count("|") >= 5 for line in lines)
    )


def alternatives(row):
    if row["kind"] != "grid":
        return []
    return [v for s in re.split(r",| or ", row["key"]) if (v := parse(s)) is not None]


def eligible(row):
    if row["kind"] not in ("mc", "grid"):
        return row["kind"]
    if not row["q"].strip() or bulky(row["q"]):
        return "layout"
    if row["kind"] == "grid":
        if row["options"] or not alternatives(row):
            return "check grid key"
    elif row["key"] not in list("ABCDE"[: len(row["options"])]) or len(
        row["options"]
    ) not in (4, 5):
        return "check options or key"
    return ""


def audit(rows, client):
    """Flag discrepancies without substituting a model answer for the printed key."""
    selected = [r for r in rows if r["kind"] in ("grid", "mc") and r["q"].strip()]
    audit = []
    for batch in batches(selected, 10):
        answers = client.rows(
            "transcript-check",
            prompts.TRANSCRIPT_CHECK,
            [[r["item"], r["q"], dict(zip("ABCDE", r["options"]))] for r in batch],
            1,
        )
        for r in batch:
            answer = str(answers[str(r["item"])][0])
            agrees = (
                answer == r["key"]
                if r["kind"] == "mc"
                else parse(answer) in alternatives(r)
            )
            audit.append(
                {**r, "independent": answer, "flag": bool(eligible(r)) or not agrees}
            )
    return audit


def screen(rows, client, matched=False):
    slots = roster()
    topics = {int(r["item"]): r["topic"] for r in read_csv(PUBLIC / "items.csv")}
    decisions = {}
    candidates = []
    output = []
    for row in rows:
        i = row["item"]
        if i in decisions:
            raise ValueError("Duplicate position ID")
        reason = eligible(row)
        if matched and slots.get((row["form"], row["section"], row["number"])) != i:
            reason = "outside study"
        decisions[i] = reason
        if not reason:
            candidates.append(row)
    for batch in batches(candidates, 10):
        results = client.rows(
            "screen",
            prompts.SCREEN,
            [[r["item"], r["q"], r["options"], r["key"]] for r in batch],
            3,
            "gpt-5.4-mini",
        )
        for row in batch:
            i = row["item"]
            code, key, edited = results[str(i)]
            code = int(code)
            stem = row["q"]
            if code == 2 and row["options"]:
                key = row["options"][ord(row["key"]) - 65]
            elif code == 1 and edited:
                stem = edited
            elif code != 0:
                decisions[i] = f"screen code {code}"
                continue
            if bulky(stem) or re.search(
                r"which of the following|one possible|a possible|of the following|what could be|\[clipped|column a:|\(A\)|\[A\]|\bA\)",
                stem,
                re.I,
            ):
                decisions[i] = "context or options"
                continue
            if stem != row["q"]:
                verdict = client.rows(
                    "edit", prompts.EDIT, [[i, row["q"], row["options"], stem]], 1
                )[str(i)][0]
                if verdict.strip(". ").upper() != "OK":
                    decisions[i] = "edit rejected"
                    continue
            if len(stem) > 350 or stem.count("|") >= 3:
                check = client.rows("layout", prompts.LAYOUT, [[i, stem]], 1)[str(i)][0]
                if check.strip(". ").upper() != "OK":
                    decisions[i] = "layout rejected"
                    continue
            value = parse(str(key).strip("$%°"))
            blind = client.rows(
                "original-blind",
                prompts.ORIGINAL_BLIND,
                [[i, stem]],
                2,
                effort="medium",
            )
            answer = parse(str(blind[str(i)][0]))
            if value is None or answer != value:
                reviewed = client.rows(
                    "resolve",
                    prompts.RESOLVE,
                    [[i, stem, row["options"], row["key"]]],
                    2,
                    effort="medium",
                )
                resolved = parse(str(reviewed[str(i)][0]))
                if resolved is None or resolved not in (answer, value):
                    decisions[i] = "ambiguous or conflicting"
                    continue
                value = resolved
            if row["kind"] == "grid":
                consistent = value in alternatives(row)
            else:
                printed = parse(row["options"][ord(row["key"]) - 65].strip("$%°"))
                consistent = printed is None or value == printed
            if not consistent:
                decisions[i] = "printed key conflict"
                continue
            decisions[i] = "selected"
            output.append(
                dict(**row, stem=stem, numeric=str(value), topic=topics.get(i, "Other"))
            )
    return output, decisions


def norm(q):
    return "".join(q.lower().split())


def digits(s):
    return collections.Counter(re.findall(r"[0-9]+(?:\.[0-9]+)?", s))


def rewrite(rows, client, model):
    pending = rows.copy()
    random.Random(630).shuffle(pending)
    seen = {norm(r["stem"]) for r in rows}
    history = {}
    accepted = []
    for rnd in range(6):
        retry = []
        for batch in batches(pending, 6 if rnd == 0 else 4):
            generation = client.rows(
                "draft",
                prompts.DRAFT,
                [
                    [r["item"], r["stem"], r["numeric"], history.get(r["item"], "")]
                    for r in batch
                ],
                3,
                model,
            )
            # No original, proposed key or earlier messages are sent to the blind solver.
            blind = client.rows(
                "blind",
                prompts.BLIND.replace(
                    '[id,"exact answer","brief check"]',
                    '[id,"brief check","exact answer"]',
                ),
                [[r["item"], generation[str(r["item"])][0]] for r in batch],
                2,
                model,
                "medium",
            )
            audit = client.rows(
                "audit",
                prompts.AUDIT,
                [[r["item"], r["stem"], generation[str(r["item"])][0]] for r in batch],
                1,
                model,
            )
            for r in batch:
                k = str(r["item"])
                q, key, _ = generation[k]
                value = parse(str(key))
                old = Fraction(r["numeric"])
                issues = []
                if value is None or value != parse(str(blind[k][1])):
                    issues.append("blind answer mismatch")
                elif (value.denominator == 1) != (old.denominator == 1):
                    issues.append("match integer vs fractional answer type")
                note = audit[k][0].strip()
                if note.upper().rstrip(".") != "OK":
                    issues.append(note)
                if not norm(q) or norm(q) in seen or "\\" in q:
                    issues.append("use fresh wording and values, no LaTeX")
                if len(q) > max(100, len(r["stem"]) * 1.65):
                    issues.append("shorten")
                if issues:
                    history[r["item"]] = (
                        f"Revision {rnd + 1}. Last version: {q}. Fix: "
                        + ", ".join(issues)
                    )
                    retry.append(r)
                else:
                    seen.add(norm(q))
                    accepted.append(
                        dict(
                            **r,
                            variant=q,
                            variant_key=str(value),
                            revision=rnd,
                            key_changed=value != old,
                            digits_changed=digits(q) != digits(r["stem"]),
                        )
                    )
        pending = retry
        if not pending:
            break
    return sorted(accepted, key=lambda r: r["item"]), {
        r["item"]: history[r["item"]] for r in pending
    }
