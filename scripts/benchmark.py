"""Measure OCR accuracy on documents with known correct text.

Put each image/PDF next to a JSON file with the same name:

    invoice_01.jpg
    invoice_01.json   {"fields": {"ΑΦΜ": "094019245", ...},
                       "tables": [[["Α/Α", "Περιγραφή", ...], ["1", "...", ...]]],
                       "paragraph": "Some running text that appears on the page"}

All keys are optional. Fields are looked up by their label, so the label must
be printed on the page. Run:

    python scripts/benchmark.py path/to/folder
"""
from __future__ import annotations

import json
import re
import sys
import time
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from rapidfuzz.distance import Levenshtein  # noqa: E402

from app.pipeline.fields import extract_fields, guess_type, normalize  # noqa: E402
from app.pipeline.preprocess import load_pages  # noqa: E402
from app.pipeline.process import full_text, process_page  # noqa: E402

EXTS = {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".pdf", ".webp", ".heic", ".bmp"}


def cer(gt: str, hyp: str) -> tuple[int, int]:
    return Levenshtein.distance(gt, hyp), max(len(gt), 1)


def grid_of(table: dict) -> list[list[str]]:
    g = [["" for _ in range(table["cols"])] for _ in range(table["rows"])]
    for c in table["cells"]:
        for r in range(c["r"], c["r"] + c["rs"]):
            for k in range(c["c"], c["c"] + c["cs"]):
                g[r][k] = c["t"]
    return g


def main(folder: str) -> None:
    files = sorted(p for p in Path(folder).iterdir() if p.suffix.lower() in EXTS and p.with_suffix(".json").exists())
    tot = Counter()
    print(f"{'file':24} {'cells':>11} {'fields':>9} {'words':>11} {'CER':>6} {'sec':>5}")
    for f in files:
        gt = json.loads(f.with_suffix(".json").read_text(encoding="utf-8"))
        t0 = time.time()
        pages = [process_page(img, i)[0] for i, img in enumerate(load_pages(f))]
        doc = {"pages": pages}
        secs = time.time() - t0
        s = Counter()
        errors = []
        # tables
        tables = [t for p in pages for t in p["tables"]]
        for k, gtab in enumerate(gt.get("tables", [])):
            got = grid_of(tables[k]) if k < len(tables) else []
            for r, row in enumerate(gtab):
                for c, val in enumerate(row):
                    hyp = got[r][c] if r < len(got) and c < len(got[r]) else ""
                    s["cells"] += 1
                    s["cells_ok"] += hyp == val
                    d, n = cer(val, hyp)
                    s["err"] += d
                    s["chars"] += n
                    if hyp != val:
                        errors.append(f"cell[{k}][{r}][{c}] {val!r} -> {hyp[:60]!r}")
        # fields
        if gt.get("fields"):
            tmpl = {"fields": [{"name": k, "anchors": [k], "type": guess_type(v)} for k, v in gt["fields"].items()]}
            got = extract_fields(doc, tmpl)
            for (k, val), fdef in zip(gt["fields"].items(), tmpl["fields"]):
                want, _ = normalize(val, fdef["type"])
                have = got[k]["value"]
                s["fields"] += 1
                ok = str(have) == str(want)
                s["fields_ok"] += ok
                d, n = cer(str(want), str(have))
                s["err"] += d
                s["chars"] += n
                if not ok:
                    errors.append(f"field {k} ({fdef['type']}) {want!r} -> {str(have)[:60]!r}")
        # running text
        if gt.get("paragraph"):
            text = full_text(doc)
            words = Counter(re.findall(r"[\w@.\-/]+", text))
            for w in re.findall(r"[\w@.\-/]+", gt["paragraph"]):
                s["words"] += 1
                if words[w] > 0:
                    s["words_ok"] += 1
                    words[w] -= 1
                else:
                    errors.append(f"word {w!r} missing")
        tot.update(s)
        rate = lambda a, b: f"{s[a]}/{s[b]}" if s[b] else "-"
        print(f"{f.name:24} {rate('cells_ok','cells'):>11} {rate('fields_ok','fields'):>9} "
              f"{rate('words_ok','words'):>11} {100*s['err']/max(s['chars'],1):5.2f}% {secs:5.1f}")
        for e in errors:
            print("      ", e)
    if files:
        print("-" * 72)
        pct = lambda a, b: f"{100*tot[a]/tot[b]:.1f}%" if tot[b] else "-"
        print(f"TOTAL  cells {pct('cells_ok','cells')}  fields {pct('fields_ok','fields')}  "
              f"words {pct('words_ok','words')}  character error rate {100*tot['err']/max(tot['chars'],1):.2f}%")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "samples")
