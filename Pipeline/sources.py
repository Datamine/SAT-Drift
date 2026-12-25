"""Input inventory, optional direct HTTPS retrieval and OpenAI page transcription."""

import base64
import csv
import hashlib
import io
import re
import urllib.request
from pathlib import Path
import pymupdf
from PIL import Image
import prompts

HERE = Path(__file__).resolve().parent
PUBLIC = HERE.parent / "Public" / "data"


def read_csv(path):
    with path.open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def layout(year):
    # Printed count and number of choice items in each section. Excludes no dropped slots.
    if year < 2005:
        return [(25, 25), (25, 15), (10, 10)]
    if year < 2016:
        return [(20, 20), (18, 8), (16, 16)]
    return [(20, 15), (38, 30)]


def roster():
    items = {int(r["item"]): r for r in read_csv(PUBLIC / "items.csv")}
    return {
        (items[int(p["item"])]["form"], p["section"], int(p["number"])): int(p["item"])
        for p in read_csv(HERE / "positions.csv")
    }


def path_for(folder, name):
    path = (folder / name).resolve()
    if path.parent != folder.resolve() or path.suffix.lower() not in (
        ".pdf",
        ".png",
        ".jpg",
        ".jpeg",
    ):
        raise ValueError("Use a single PDF or image filename inside inputs/")
    return path


def fetch(root):
    # Private URL list, no bundled sites, credentials, crawling or uploads.
    for row in read_csv(root / "downloads.csv"):
        path = path_for(root / "inputs", row["file"])
        if not row["url"].startswith("https://") or not re.fullmatch(
            "[a-f0-9]{64}", row["sha256"]
        ):
            raise ValueError("Expected an HTTPS URL and lowercase SHA-256 digest")
        if path.exists():
            data = path.read_bytes()
        else:
            with urllib.request.urlopen(row["url"], timeout=120) as response:
                if not response.url.startswith("https://"):
                    raise ValueError("Unexpected redirect")
                data = response.read()
        if hashlib.sha256(data).hexdigest() != row["sha256"]:
            raise ValueError(f"Digest mismatch for {path.name}")
        if not path.exists():
            with path.open("xb") as f:
                f.write(data)


def pages(folder, default, spec):
    for part in spec.split(";"):
        if not part:
            continue
        name, span = part.split(":") if ":" in part else (default, part)
        path = path_for(folder, name)
        start, _, end = span.partition("-")
        lo, hi = int(start), int(end or start)
        if not 1 <= lo <= hi <= 10000:
            raise ValueError(f"Invalid page range {span}")
        for number in range(lo, hi + 1):
            yield path, number


def inventory(root, scoring=False):
    forms = read_csv(root / "forms.csv")
    if not forms or len(forms) != len({x["form"] for x in forms}):
        raise ValueError("Empty or duplicate forms")
    needs = {}
    for f in forms:
        sections = f["sections"].split("|")
        if len(sections) != len(layout(int(f["form"][:4]))):
            raise ValueError("Unexpected section count for " + f["form"])
        for spec in [f["scoring"]] if scoring else [*sections, f["keys"]]:
            for path, n in pages(root / "inputs", f["test"], spec):
                needs[path] = max(n, needs.get(path, 0))
    errors = []
    for path, n in needs.items():
        if not path.is_file():
            errors.append("Missing " + path.name)
        else:
            with pymupdf.open(path) as doc:
                if doc.needs_pass or len(doc) < n:
                    errors.append(f"Check {path.name} through page {n}")
    if errors:
        raise ValueError("\n".join(errors))
    return forms


def image(ref, height=1690):
    path, n = ref
    with pymupdf.open(path) as doc:
        page = doc[n - 1]
        s = height / page.rect.height
        pix = page.get_pixmap(matrix=pymupdf.Matrix(s, s), colorspace=pymupdf.csGRAY)
        im = Image.frombytes("L", (pix.width, pix.height), pix.samples)
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=91)
    return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()


def answer_keys(client, refs, year):
    if not refs:
        return {}
    description = {
        0: "a: 25 choice, b: 15 comparisons then 10 numeric, c: 10 choice",
        1: "a: 20 choice, b: 8 choice then 10 numeric, c: 16 choice",
        2: "a: no calculator 15 choice then 5 numeric, b: calculator 30 choice then 8 numeric",
    }
    prompt = (
        "Read the printed Math answer key, ignoring other subjects and student marks. "
        "Return JSON with each section letter mapped to an array of strings starting at item 1. "
        'Keep multiple accepted answers separated by " or ". Use ? for missing, * for dropped. '
        "Preserve numbering and identify sections by length, not order. "
        + description[int(year >= 2005) + int(year >= 2016)]
    )
    reads = [
        client.vision("keys", prompt, [image(ref, h) for ref in refs])
        for h in (1840, 1530)
    ]
    keys = {}
    for sec, (count, _) in zip("abc", layout(year)):
        a, b = (r.get(sec, []) for r in reads)
        if (
            not isinstance(a, list)
            or not isinstance(b, list)
            or len(a) != count
            or len(b) != count
        ):
            continue
        for n, (x, y) in enumerate(zip(a, b), 1):
            if str(x).strip() == str(y).strip():
                keys[sec, n] = str(x).strip()
    return keys


def transcribe(root, client):
    slots = roster()
    result = []
    for form in inventory(root):
        name = form["form"]
        year = int(name[:4])

        def refs(spec):
            return list(pages(root / "inputs", form["test"], spec))

        keys = answer_keys(client, refs(form["keys"]), year)
        for section, spec, (count, choices) in zip(
            "abc", form["sections"].split("|"), layout(year)
        ):
            found = {}
            for page in refs(spec):
                data = client.vision(
                    "page",
                    prompts.PAGE
                    + f" This section has {count} positions. Standard multiple choice has {5 if year < 2016 else 4} choices.",
                    [image(page)],
                )
                for num, kind, stem, options in data["rows"]:
                    n = int(num)
                    if not 1 <= n <= count:
                        continue
                    if (
                        n in found
                        or not isinstance(options, list)
                        or not isinstance(stem, str)
                    ):
                        kind, stem, options = "review", "", []
                    found[n] = (kind, stem, options)
            for n in range(1, count + 1):
                kind, q, opts = found.get(n, ("missing", "", []))
                if kind in ("mc", "grid"):
                    expected = (
                        "grid"
                        if n > choices
                        else "compare"
                        if year < 2005 and section == "b"
                        else "mc"
                    )
                    if kind != expected or len(opts) != (
                        0 if kind == "grid" else 5 if year < 2016 else 4
                    ):
                        kind = "review"
                item = slots.get((name, section, n), 100000 + len(result))
                result.append(
                    dict(
                        item=item,
                        form=name,
                        section=section,
                        number=n,
                        kind=kind,
                        q=q,
                        options=opts,
                        key=keys.get((section, n), "?"),
                    )
                )
    return result
