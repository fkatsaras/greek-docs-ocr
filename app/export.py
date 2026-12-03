"""Excel export.

Sheets:
  Έγγραφα       one row per document with the template fields (typed: numbers,
                dates; IDs kept as text). Values that failed validation are red,
                unreviewed low-confidence values yellow. One sheet per template
                when the export mixes templates.
  Πίνακες       every table row of every document stacked, with the file name,
                ready for filtering / pivot tables (e.g. all invoice lines).
  Π1, Π2 ...    each table recreated on its own sheet (merged cells included).
  Κείμενο       the text of every page, line by line.
"""
from __future__ import annotations

import datetime as dt
import io
import re

from openpyxl import Workbook
from openpyxl.comments import Comment
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from .pipeline import greek

HEADER_FILL = PatternFill("solid", fgColor="DDE7F0")
BAD_FILL = PatternFill("solid", fgColor="F8D7DA")
LOW_FILL = PatternFill("solid", fgColor="FFF3CD")
BOLD = Font(bold=True)
THIN = Side(style="thin", color="999999")
BOX = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)
NUM_FMT = "#,##0.00"
INT_FMT = "#,##0"
DATE_FMT = "DD/MM/YYYY"

_GREEK_NUM = re.compile(r"^[-−]?(?:\d{1,3}(?:\.\d{3})+|\d{1,6})(?:,\d+)?$")
_ILLEGAL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")


def cell_value(text: str):
    """Typed Excel value for a table cell: numbers become numbers, IDs stay text."""
    t = (text or "").strip()
    t = _ILLEGAL.sub("", t)
    if not t:
        return None, None
    s = t.replace("€", "").strip()
    if _GREEK_NUM.match(s) and not (len(s) > 1 and s[0] == "0" and s[1].isdigit()):
        v = greek.parse_number(s)
        if v is not None:
            return v, (NUM_FMT if "," in s else INT_FMT)
    if re.fullmatch(r"\d{1,2}[/.-]\d{1,2}[/.-]\d{2,4}", s):
        d = greek.parse_date(s)
        if d:
            return d, DATE_FMT
    return t, "@"


def _sheet_title(base: str, used: set[str]) -> str:
    base = re.sub(r"[\[\]:*?/\\]", "_", base)[:31]
    title, k = base, 2
    while title in used:
        suffix = f" ({k})"
        title = base[:31 - len(suffix)] + suffix
        k += 1
    used.add(title)
    return title


def _autofit(ws, min_w=8, max_w=60):
    widths: dict[int, int] = {}
    for row in ws.iter_rows():
        for c in row:
            if c.value is None:
                continue
            v = c.value.strftime("%d/%m/%Y") if isinstance(c.value, (dt.date, dt.datetime)) else str(c.value)
            widths[c.column] = max(widths.get(c.column, 0), max(len(x) for x in v.split("\n")))
    for col, w in widths.items():
        ws.column_dimensions[get_column_letter(col)].width = max(min_w, min(max_w, w + 2))


def table_grid(table: dict) -> list[list[str]]:
    g = [["" for _ in range(table["cols"])] for _ in range(table["rows"])]
    for c in table["cells"]:
        for r in range(c["r"], c["r"] + c["rs"]):
            for k in range(c["c"], c["c"] + c["cs"]):
                g[r][k] = c["t"]
    return g


def build_workbook(docs: list[dict], templates: dict[str, dict], conf_threshold: float = 85) -> bytes:
    wb = Workbook()
    used: set[str] = set()

    # ---------------- Έγγραφα (one sheet per template) ----------------
    groups: dict[str, list[dict]] = {}
    for d in docs:
        groups.setdefault(d.get("template") or "", []).append(d)
    first = True
    for tid, group in groups.items():
        t = templates.get(tid)
        if len(groups) == 1:
            title = "Έγγραφα"
        else:
            title = (t or {}).get("name") or "Χωρίς πρότυπο"
        ws = wb.active if first else wb.create_sheet()
        ws.title = _sheet_title(title, used)
        first = False
        _documents_sheet(ws, group, t, conf_threshold)

    # ---------------- Πίνακες (stacked) ----------------
    all_tables = [(d, p["index"], ti, t) for d in docs for p in d.get("pages", []) for ti, t in enumerate(p["tables"])]
    if all_tables:
        ws2 = wb.create_sheet(_sheet_title("Πίνακες", used))
        max_cols = max(t["cols"] for *_, t in all_tables)
        head = ["Αρχείο", "Σελίδα", "Πίνακας", "Γραμμή"] + [f"Στήλη {i + 1}" for i in range(max_cols)]
        ws2.append(head)
        for d, page, ti, t in all_tables:
            for ri, row in enumerate(table_grid(t)):
                vals = [cell_value(x) for x in row]
                ws2.append([d["name"], page + 1, ti + 1, ri + 1] + [v for v, _ in vals])
                r = ws2.max_row
                for k, (_, fmt) in enumerate(vals):
                    if fmt:
                        ws2.cell(r, 5 + k).number_format = fmt
        _style_header(ws2, len(head))
        ws2.freeze_panes = "E2"
        ws2.auto_filter.ref = ws2.dimensions
        _autofit(ws2)

    # ---------------- one sheet per table ----------------
    n = 0
    for d, page, ti, t in all_tables:
        n += 1
        ws3 = wb.create_sheet(_sheet_title(f"Π{n} {d['name']}", used))
        ws3.append([f"Αρχείο: {d['name']}  ·  σελίδα {page + 1}  ·  πίνακας {ti + 1}"])
        ws3.cell(1, 1).font = Font(bold=True, color="555555")
        off = 2
        header_rows = _header_rows(t)
        for c in t["cells"]:
            r, k = off + c["r"] + 1, c["c"] + 1
            v, fmt = cell_value(c["t"])
            cell = ws3.cell(r, k, v)
            if fmt:
                cell.number_format = fmt
            if c["r"] in header_rows:
                cell.font = BOLD
                cell.fill = HEADER_FILL
            elif c["t"] and c.get("conf", 100) < conf_threshold and not c.get("edited"):
                cell.fill = LOW_FILL
            if c["rs"] > 1 or c["cs"] > 1:
                ws3.merge_cells(start_row=r, start_column=k, end_row=r + c["rs"] - 1, end_column=k + c["cs"] - 1)
            cell.alignment = Alignment(vertical="center", wrap_text=True,
                                       horizontal="center" if c["r"] in header_rows else None)
        for row in ws3.iter_rows(min_row=off + 1, max_row=off + t["rows"], max_col=t["cols"]):
            for cell in row:
                cell.border = BOX
        _autofit(ws3)

    # ---------------- Κείμενο ----------------
    ws4 = wb.create_sheet(_sheet_title("Κείμενο", used))
    ws4.append(["Αρχείο", "Σελίδα", "Γραμμή", "Κείμενο"])
    for d in docs:
        for p in d.get("pages", []):
            for i, ln in enumerate(p["lines"]):
                ws4.append([d["name"], p["index"] + 1, i + 1, _ILLEGAL.sub("", ln["t"])])
    _style_header(ws4, 4)
    ws4.freeze_panes = "A2"
    _autofit(ws4, max_w=120)

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _documents_sheet(ws, docs: list[dict], t: dict | None, conf_threshold: float) -> None:
    field_names: list[str] = []
    field_types: dict[str, str] = {}
    for f in (t or {}).get("fields", []):
        field_names.append(f["name"])
        field_types[f["name"]] = f.get("type", "text")
    for d in docs:
        for name in d.get("fields", {}):
            if name not in field_types:
                field_names.append(name)
                field_types[name] = "text"
    header = ["Αρχείο", "Ημ/νία σάρωσης"] + field_names + ["Σελίδες", "Πίνακες", "Ελέγχθηκε"]
    ws.append(header)
    for d in docs:
        created = dt.datetime.fromisoformat(d["created"]) if d.get("created") else None
        row = [d["name"], created]
        for name in field_names:
            f = d.get("fields", {}).get(name)
            row.append(_field_excel_value(f, field_types[name]) if f else None)
        row += [len(d.get("pages", [])), sum(len(p["tables"]) for p in d.get("pages", [])),
                "Ναι" if d.get("reviewed") else "Όχι"]
        ws.append(row)
        r = ws.max_row
        ws.cell(r, 2).number_format = "DD/MM/YYYY HH:MM"
        for k, name in enumerate(field_names):
            c = ws.cell(r, 3 + k)
            f = d.get("fields", {}).get(name) or {}
            ftype = field_types[name]
            c.number_format = {"number": NUM_FMT, "date": DATE_FMT}.get(ftype, "@")
            if f.get("valid") is False and f.get("value") not in ("", None):
                c.fill = BAD_FILL
                c.comment = Comment("Η τιμή δεν πέρασε τον έλεγχο εγκυρότητας — ελέγξτε την.", "OCR")
            elif f.get("value") not in ("", None) and not f.get("edited") and not d.get("reviewed") \
                    and f.get("conf", 100) < conf_threshold:
                c.fill = LOW_FILL
    _style_header(ws, len(header))
    ws.freeze_panes = "B2"
    ws.auto_filter.ref = ws.dimensions
    _autofit(ws)


def _field_excel_value(f: dict, ftype: str):
    v = f.get("value")
    if v in ("", None):
        return None
    if ftype == "number" and isinstance(v, (int, float)):
        return v
    if ftype == "number" and isinstance(v, str):
        n = greek.parse_number(v)
        return n if n is not None else v
    if ftype == "date":
        try:
            return dt.date.fromisoformat(str(v))
        except ValueError:
            d = greek.parse_date(str(v))
            return d or str(v)
    return _ILLEGAL.sub("", str(v))


def _header_rows(t: dict) -> set[int]:
    """Leading rows with no numeric cell are treated as the header."""
    rows: dict[int, list[str]] = {}
    for c in t["cells"]:
        rows.setdefault(c["r"], []).append(c["t"])
    for r in range(min(4, t["rows"])):
        if any(isinstance(cell_value(x)[0], (int, float)) for x in rows.get(r, [])):
            return set(range(r))  # rows above the first numeric row
    return set()  # no numbers (e.g. a label/value form table): no header styling


def _style_header(ws, ncols: int) -> None:
    for k in range(1, ncols + 1):
        c = ws.cell(1, k)
        c.font = BOLD
        c.fill = HEADER_FILL
        c.alignment = Alignment(vertical="center", wrap_text=True)
