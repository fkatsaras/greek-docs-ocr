"""Detection and reading of ruled tables (tables drawn with lines).

1. Find long horizontal and vertical strokes with morphological opening.
2. Each connected grid of lines is a table candidate; the white areas
   enclosed by the lines are its cells.
3. Cell edges are clustered into column/row boundaries, which gives every
   cell its row, column, rowspan and colspan (merged header cells work).
4. Cell images are cleaned of line pixels, stacked into one image and read
   with a single two-pass OCR call (much faster than one call per cell).
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

import cv2
import numpy as np

from . import greek
from .ocr import Word, group_lines, ocr_words
from .preprocess import binarize


@dataclass
class Cell:
    row: int
    col: int
    rowspan: int
    colspan: int
    x: int
    y: int
    w: int
    h: int
    text: str = ""
    conf: float = 100.0
    words: list[Word] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "r": self.row, "c": self.col, "rs": self.rowspan, "cs": self.colspan,
            "b": [self.x, self.y, self.w, self.h], "t": self.text, "conf": round(self.conf, 1),
            "words": [w.to_dict() for w in self.words],
        }


@dataclass
class Table:
    x: int
    y: int
    w: int
    h: int
    n_rows: int
    n_cols: int
    cells: list[Cell]

    def grid(self) -> list[list[str]]:
        """Plain rows x cols text grid; merged cells repeat their text."""
        g = [["" for _ in range(self.n_cols)] for _ in range(self.n_rows)]
        for c in self.cells:
            for r in range(c.row, c.row + c.rowspan):
                for k in range(c.col, c.col + c.colspan):
                    g[r][k] = c.text
        return g

    def to_dict(self) -> dict:
        return {"b": [self.x, self.y, self.w, self.h], "rows": self.n_rows, "cols": self.n_cols,
                "cells": [c.to_dict() for c in self.cells]}


def _cluster(values: list[int], tol: float) -> list[float]:
    vals = sorted(values)
    groups: list[list[int]] = []
    for v in vals:
        if groups and v - groups[-1][-1] <= tol:
            groups[-1].append(v)
        else:
            groups.append([v])
    return [float(np.mean(g)) for g in groups]


def _nearest(bounds: list[float], v: float) -> int:
    return int(np.argmin([abs(b - v) for b in bounds]))


def line_masks(gray: np.ndarray, text_h: float) -> tuple[np.ndarray, np.ndarray]:
    bw = binarize(gray)
    h, w = bw.shape
    hk = int(max(text_h * 4, w / 45))
    vk = int(max(text_h * 1.6, 20))
    horiz = cv2.morphologyEx(bw, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (hk, 1)))
    vert = cv2.morphologyEx(bw, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (1, vk)))
    # bridge small breaks (photos, faint printing)
    gap = int(max(3, text_h * 0.3))
    horiz = cv2.morphologyEx(horiz, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_RECT, (gap * 2, 1)))
    vert = cv2.morphologyEx(vert, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_RECT, (1, gap * 2)))
    # vertical strokes that touch no horizontal line are letters, not table lines
    n, labels, stats, _ = cv2.connectedComponentsWithStats(vert, connectivity=8)
    hd = cv2.dilate(horiz, np.ones((7, 7), np.uint8))
    keep = np.zeros(n, bool)
    touching = np.unique(labels[(hd > 0) & (labels > 0)])
    keep[touching] = True
    vert = np.where(keep[labels], 255, 0).astype(np.uint8)
    return horiz, vert


def detect_tables(gray: np.ndarray, text_h: float) -> tuple[list[Table], np.ndarray]:
    horiz, vert = line_masks(gray, text_h)
    grid = cv2.bitwise_or(horiz, vert)
    tables: list[Table] = []
    n, labels, stats, _ = cv2.connectedComponentsWithStats(grid, connectivity=8)
    tol = max(10.0, text_h * 0.6)
    for i in range(1, n):
        x, y, w, h = stats[i, :4]
        if w < text_h * 6 or h < text_h * 2:
            continue
        # only this component's own lines (not other tables inside its box)
        roi = np.where(labels[y:y + h, x:x + w] == i, 255, 0).astype(np.uint8)
        cv2.rectangle(roi, (0, 0), (w - 1, h - 1), 255, 2)  # close tables without an outer frame
        inv = cv2.bitwise_not(roi)
        m, _, cst, _ = cv2.connectedComponentsWithStats(inv, connectivity=4)
        boxes = []
        for j in range(1, m):
            cx, cy, cw, ch, area = cst[j]
            if cw < text_h * 0.7 or ch < text_h * 0.7:
                continue
            if area < 0.5 * cw * ch:
                continue
            boxes.append((cx + x, cy + y, cw, ch))
        if len(boxes) < 2:
            continue
        xb = _cluster([b[0] for b in boxes] + [b[0] + b[2] for b in boxes], tol)
        yb = _cluster([b[1] for b in boxes] + [b[1] + b[3] for b in boxes], tol)
        n_cols, n_rows = len(xb) - 1, len(yb) - 1
        if n_cols < 1 or n_rows < 1 or n_cols * n_rows < 2:
            continue
        cells = []
        for bx, by, bw_, bh in boxes:
            c0, c1 = _nearest(xb, bx), _nearest(xb, bx + bw_)
            r0, r1 = _nearest(yb, by), _nearest(yb, by + bh)
            if c1 <= c0 or r1 <= r0:
                continue
            cells.append(Cell(r0, c0, r1 - r0, c1 - c0, int(bx), int(by), int(bw_), int(bh)))
        if len(cells) < 2:
            continue
        cells.sort(key=lambda c: (c.row, c.col))
        tables.append(Table(int(x), int(y), int(w), int(h), n_rows, n_cols, cells))
    tables.sort(key=lambda t: (t.y, t.x))
    return tables, grid


def read_tables(gray: np.ndarray, tables: list[Table], grid: np.ndarray, text_h: float) -> None:
    """OCR every non-empty cell, filling cell.text / conf / words in place."""
    if not tables:
        return
    lines = cv2.dilate(grid, np.ones((5, 5), np.uint8))
    pad = int(text_h * 1.2)
    crops = []
    for t in tables:
        for c in t.cells:
            s = 2
            x0, y0, x1, y1 = c.x + s, c.y + s, c.x + c.w - s, c.y + c.h - s
            if x1 <= x0 or y1 <= y0:
                continue
            crop = gray[y0:y1, x0:x1].copy()
            crop[lines[y0:y1, x0:x1] > 0] = 255
            ink = (crop < 128).mean()
            if ink < 0.002:
                c.text, c.conf = "", 100.0
                continue
            crops.append((c, x0, y0, crop))
    if not crops:
        return
    width = max(cr.shape[1] for *_, cr in crops) + 2 * pad
    height = sum(cr.shape[0] + pad for *_, cr in crops) + pad
    canvas = np.full((height, width), 255, np.uint8)
    placed = []
    yc = pad
    for c, x0, y0, cr in crops:
        canvas[yc:yc + cr.shape[0], pad:pad + cr.shape[1]] = cr
        placed.append((c, x0, y0, yc, cr.shape[0]))
        yc += cr.shape[0] + pad
    words = ocr_words(canvas, psm=6)
    by_cell: dict[int, list[Word]] = {}
    for w in words:
        for idx, (c, x0, y0, yo, hh) in enumerate(placed):
            if yo - pad / 2 <= w.cy <= yo + hh + pad / 2:
                # back to page coordinates
                w.x, w.y = w.x - pad + x0, w.y - yo + y0
                by_cell.setdefault(idx, []).append(w)
                break
    for idx, (c, *_rest) in enumerate(placed):
        ws = by_cell.get(idx, [])
        ws.sort(key=lambda w: (round(w.y / max(text_h, 1)), w.x))
        c.words = ws
        c.text = " ".join(ln.text for ln in group_lines(ws)) if ws else ""
        c.conf = min((w.conf for w in ws), default=0.0)
    for t in tables:
        _fix_header_cells(t)


_NUMERIC = re.compile(r"^[-−]?[\d.,]+\s*%?$")


def _fix_header_cells(t: Table) -> None:
    """Small repairs for header rows (rows without numeric cells).

    * '%' and '€' in bold headers are often read as '06'/'96' and '(6)'.
    * 'τιμή Μονάδας' -> 'Τιμή Μονάδας' (title case like the other words).
    """
    rows: dict[int, list[Cell]] = {}
    for c in t.cells:
        rows.setdefault(c.row, []).append(c)
    for cells in rows.values():
        if any(_NUMERIC.match(c.text.strip()) for c in cells if c.text):
            continue  # data row
        for c in cells:
            text = re.sub(r"(?<=\w) (06|96|0/0|9/0)$", " %", c.text)
            text = re.sub(r"\((6|ε|Ε|E|e)\)", "(€)", text)
            words = text.split()
            if len(words) >= 2 and words[0][:1].islower() and greek.is_greek_letter(words[0][0]) \
                    and all(w[:1].isupper() for w in words[1:] if w[:1].isalpha()):
                text = text[0].upper() + text[1:]
            if text != c.text:
                c.text = text
                for w, new in zip(c.words, text.split()):
                    w.text = new
