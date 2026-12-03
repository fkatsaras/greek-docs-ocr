"""End-to-end OCR on the bundled samples (needs Tesseract with the `ell` language)."""
import json
import shutil
from pathlib import Path

import pytest

from app.pipeline.preprocess import load_pages
from app.pipeline.process import process_page

SAMPLES = Path(__file__).resolve().parents[1] / "samples"
pytestmark = pytest.mark.skipif(shutil.which("tesseract") is None, reason="tesseract not installed")


def grid(t):
    g = [["" for _ in range(t["cols"])] for _ in range(t["rows"])]
    for c in t["cells"]:
        for r in range(c["r"], c["r"] + c["rs"]):
            for k in range(c["c"], c["c"] + c["cs"]):
                g[r][k] = c["t"]
    return g


@pytest.mark.parametrize("name", ["invoice_scan.jpg", "form_photo.jpg", "report_clean.png"])
def test_sample_tables(name):
    gt = json.loads((SAMPLES / name).with_suffix(".json").read_text(encoding="utf-8"))
    page, _ = process_page(load_pages(SAMPLES / name)[0], 0)
    assert len(page["tables"]) == 1
    got, want = grid(page["tables"][0]), gt["tables"][0]
    assert len(got) == len(want) and len(got[0]) == len(want[0])
    cells = [(g, w) for gr, wr in zip(got, want) for g, w in zip(gr, wr)]
    exact = sum(g == w for g, w in cells) / len(cells)
    assert exact >= 0.95, [(g, w) for g, w in cells if g != w]
