"""Offline integration tests using an original, synthetic exam and mocked HTTP."""

import json
import os
from solve import sample
from pairs import rewrite, screen
from scoring import checked_curve
from client import Client
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from fractions import Fraction
import pandas as pd
import pymupdf
from client import load
from grading import parse, grade
from sources import roster, read_csv, HERE, PUBLIC, layout
from study import run, arguments


def mock_api(url, key, payload):
    body = json.loads(payload)
    if "input" in body:
        parts = body["input"][0]["content"]
        prompt = parts[0]["text"]
        if prompt.startswith("Transcribe"):
            assert parts[1]["image_url"].startswith("data:image/jpeg;base64,")
            result = {
                "rows": [
                    [
                        1,
                        "mc",
                        "How many fins do 7 toy rockets with 6 fins each have?",
                        ["17", "42", "10", "1"],
                    ],
                    [2, "visual", "", []],
                ]
            }
        elif prompt.startswith("Read the printed"):
            result = {"a": ["B"] + ["?"] * 19, "b": ["?"] * 38}
        elif prompt.startswith("Read only the Math"):
            result = {"rows": [[i, round(200 + 600 * i / 58)] for i in range(59)]}
        elif prompt.startswith("Solve the independent"):
            result = {"rows": [[100000, "B"]]}
        elif prompt.startswith("Review SAT"):
            result = {"rows": [[100000, 0, "42", ""]]}
        else:
            assert (
                prompt.startswith("Solve each independent")
                and "toy rockets" in prompt
                and "42" not in prompt
            )
            result = {"rows": [[100000, "42", "multiplication"]]}
        return dict(
            status="completed",
            output=[
                dict(
                    type="message",
                    content=[dict(type="output_text", text=json.dumps(result))],
                )
            ],
        )
    prompt = body["messages"][0]["content"]
    if prompt.startswith("Create one"):
        answer = {
            "rows": [
                [
                    100000,
                    "A display has 8 trays of 9 magnets each. How many magnets are on display?",
                    "72",
                    "8 times 9",
                ]
            ]
        }
    elif prompt.startswith("Solve each independent"):
        assert "toy rockets" not in prompt and "72" not in prompt
        answer = {"rows": [[100000, "product", "72"]]}
    elif prompt.startswith("Audit matched"):
        answer = {"rows": [[100000, "OK"]]}
    else:
        assert "SAT" not in prompt and "2019" not in prompt
        answer = {
            "answer": "B"
            if "Give only the letter" in prompt
            else "72"
            if "magnet" in prompt
            else "42"
        }
    message = dict(content=json.dumps(answer), reasoning="private work")
    return dict(
        choices=[dict(message=message, finish_reason="stop")],
        provider="NextBit",
        usage=dict(
            completion_tokens=13,
            prompt_tokens=55,
            completion_tokens_details={"reasoning_tokens": 8},
        ),
    )


class TestStudy(unittest.TestCase):
    def test_grade(self):
        self.assertEqual(
            grade(parse("1.6666666666666667"), Fraction(5, 3)), "Tolerance"
        )
        self.assertEqual(grade(parse("0.5"), Fraction(1, 2)), "Exact")
        self.assertEqual(grade(parse("7"), Fraction(8), [7]), "Alternate")
        self.assertEqual(grade(parse("7"), Fraction(8)), "Miss")
        self.assertEqual(grade(parse("1/0"), Fraction(8)), "Invalid")

    def test_roster(self):
        forms = read_csv(HERE / "forms.csv")
        slots = roster()
        self.assertEqual(len(forms), 59)
        self.assertEqual(len(slots), 1222)
        self.assertEqual(
            sum(n for f in forms for n, c in layout(int(f["form"][:4]))), 3346
        )
        items = {int(r["item"]): r for r in read_csv(PUBLIC / "items.csv")}
        self.assertEqual(set(items), set(slots.values()))
        pairs = [{"item": k} for k in items]
        self.assertEqual(len(sample(pairs, "calibration")), 150)
        self.assertEqual(len(sample(pairs, "frontier")), 9)
        for (name, section, i), k in slots.items():
            count, mc = layout(int(name[:4]))["abc".index(section)]
            self.assertTrue(1 <= i <= count)
            self.assertEqual(items[k]["kind"], "Choice" if i <= mc else "Grid-in")

    def test_rewrite_must_pass_both_checks(self):
        row = dict(item=12, stem="Synthetic arithmetic task", numeric="30")
        for answer, verdict in [("35", "OK"), ("36", "different structure")]:
            with TemporaryDirectory() as tmp:
                client = Client(Path(tmp))

                def fake(tag, *args):
                    return {
                        "12": {
                            "draft": ["Different synthetic task", "36", ""],
                            "blind": ["", answer],
                            "audit": [verdict],
                        }[tag]
                    }

                with patch.object(client, "rows", side_effect=fake):
                    pairs, failures = rewrite([row], client, "test")
                self.assertFalse(pairs)
                self.assertIn(12, failures)

    def test_unresolved_and_visual_held_offline(self):
        rows = [
            dict(item=i, kind=kind, options=[], q="local", key="?")
            for i, kind in enumerate(["visual", "missing", "review", "grid"])
        ]
        selected, ledger = screen(rows, None)
        self.assertFalse(selected)
        self.assertEqual(len(ledger), 4)
        self.assertTrue(all(ledger.values()))

    def test_bad_score_tables(self):
        for curve in (
            {0: 200, 2: 800},
            {0: 300, 1: 290, 2: 800},
            {0: 200, 1: 700, 2: 790},
        ):
            with self.assertRaises(ValueError):
                checked_curve(curve, 2)

    def test_end_to_end(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)

            def stage(cmd):
                run(arguments(cmd.split()), root)

            stage("init")
            (root / "forms.csv").write_text(
                "form,test,sections,keys,scoring,positions,five_choice,four_choice\n2019-demo,demo.pdf,1|,2,3,58,0,45\n"
            )
            with pymupdf.open() as pdf:
                for s in ("Toy rockets", "Answer key", "Synthetic scores"):
                    pdf.new_page().insert_text((40, 50), s)
                pdf.save(root / "inputs/demo.pdf")
            stage("check")
            with self.assertRaises(RuntimeError):
                stage("transcribe")
            with patch("client.post", side_effect=mock_api) as api:
                for cmd in (
                    "transcribe",
                    "audit",
                    "filter",
                    "rewrite",
                    "solve",
                    "scores",
                ):
                    stage(cmd + " --live")
                self.assertEqual(len(load(root / "transcripts.json")), 58)
                self.assertEqual(len(load(root / "filtered.json")), 1)
                count = api.call_count
                self.assertEqual(count, 4 + 2 + 3 + 36 + 2)
                stage("solve")
                self.assertEqual(count, api.call_count)
                stage("solve --live --choice --budgets 0 --trials 1")
                stage("solve --live --solver fable")
            out = root / "astra/14b-numeric-128-256-512-x3"
            runs = pd.read_csv(out / "attempts.csv")
            self.assertEqual(len(runs), 18)
            self.assertEqual(runs.correct.sum(), 18)
            self.assertNotIn("response", runs)
            self.assertEqual(len(pd.read_csv(out / "era_estimates.csv")), 7)
            self.assertEqual(len(list(root.rglob("*.xlsx"))), 7)
            if os.environ.get("TEST_NOTEBOOK"):
                stage("report")
                self.assertTrue((out / "results.ipynb").is_file())


if __name__ == "__main__":
    unittest.main()
