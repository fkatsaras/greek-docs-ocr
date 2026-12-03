"""Full document pipeline: page images -> structured, cleaned OCR result."""
from __future__ import annotations

import re
import time

import cv2
import numpy as np

from .ocr import group_lines, ocr_words
from .preprocess import prepare_page, text_height
from .tables import detect_tables, read_tables


def _junk(text: str, conf: float) -> bool:
    t = text.strip()
    if not re.search(r"\w", t):
        return True
    return len(t) <= 2 and conf < 60 and not t.isdigit()


def process_page(img: np.ndarray, index: int) -> tuple[dict, np.ndarray]:
    """Returns (page result dict, colour image the coordinates refer to)."""
    t0 = time.time()
    prep = prepare_page(img)
    gray = prep.image
    th = text_height(gray) or 24.0
    tables, grid = detect_tables(gray, th)
    read_tables(gray, tables, grid, th)
    t1 = time.time()

    # Text outside tables: blank out the tables and any stray ruling lines.
    masked = gray.copy()
    for t in tables:
        masked[t.y:t.y + t.h, t.x:t.x + t.w] = 255
    masked[cv2.dilate(grid, np.ones((3, 3), np.uint8)) > 0] = 255
    words = [w for w in ocr_words(masked, psm=3) if not (w.conf < 10 and not re.search(r"\w", w.text))]
    lines = []
    for ln in group_lines(words):
        if _junk(ln.text, ln.conf):
            continue
        lines.append({"t": ln.text, "b": ln.bbox, "c": round(ln.conf, 1), "words": [w.to_dict() for w in ln.words]})
    page = {
        "index": index,
        "width": int(gray.shape[1]),
        "height": int(gray.shape[0]),
        "steps": prep.steps,
        "lines": lines,
        "tables": [t.to_dict() for t in tables],
        "timing": {"tables": round(t1 - t0, 2), "text": round(time.time() - t1, 2)},
    }
    return page, prep.color


def full_text(doc: dict) -> str:
    """Plain text of the document, tables rendered as tab-separated rows in place."""
    parts = []
    for p in doc["pages"]:
        tables = []
        for t in p["tables"]:
            rows: dict = {}
            for c in t["cells"]:
                rows.setdefault(c["r"], {})[c["c"]] = c["t"]
            text = "\n".join("\t".join(rows.get(r, {}).get(k, "") for k in range(t["cols"])) for r in range(t["rows"]))
            tables.append((t["b"][1], text))
        tables.sort()
        out = []
        # keep Tesseract's reading order for text; put each table before the first line below it
        for ln in p["lines"]:
            while tables and tables[0][0] < ln["b"][1]:
                out.append(tables.pop(0)[1])
            out.append(ln["t"])
        out.extend(t for _, t in tables)
        parts.append("\n".join(out))
    return "\n\n".join(parts)
