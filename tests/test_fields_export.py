import io

from openpyxl import load_workbook

from app.export import build_workbook, cell_value
from app.pipeline.fields import extract_fields, normalize, suggest_fields


def W(t, x, y, w=None, h=30, c=95):
    return {"t": t, "c": c, "b": [x, y, w or 18 * len(t), h]}


def line(*words):
    ws = list(words)
    x0 = min(w["b"][0] for w in ws)
    y0 = min(w["b"][1] for w in ws)
    return {"t": " ".join(w["t"] for w in ws), "c": 95, "words": ws,
            "b": [x0, y0, max(w["b"][0] + w["b"][2] for w in ws) - x0, 30]}


def cell(r, c, t, conf=95, rs=1, cs=1):
    return {"r": r, "c": c, "rs": rs, "cs": cs, "b": [100 * c, 50 * r, 100, 50], "t": t, "conf": conf,
            "words": [W(t, 100 * c, 50 * r, c=conf)] if t else []}


DOC = {
    "id": "x", "name": "test", "created": "2026-12-03T10:00:00", "template": "inv", "reviewed": False,
    "pages": [{
        "index": 0, "width": 2000, "height": 3000,
        "lines": [
            line(W("ΑΦΜ:", 100, 100), W("094019245", 200, 100)),
            # two columns on one line: value must stop at the next "Label:"
            line(W("Αριθμός", 1000, 150), W("Τιμολογίου:", 1150, 150), W("ΤΠΥ-0472", 1380, 150),
                 W("ΔΟΥ:", 1700, 150), W("ΚΑΛΑΜΑΡΙΑΣ", 1790, 150)),
            line(W("Στοιχεία", 100, 300), W("Πελάτη", 260, 300)),
            line(W("Πελάτης:", 100, 340), W("Γεωργίου", 260, 340), W("Ελένη", 430, 340)),
            line(W("Γενικό", 100, 900), W("Σύνολο:", 230, 900), W("1.587,10", 380, 900)),
        ],
        "tables": [{"b": [0, 0, 600, 200], "rows": 3, "cols": 2, "cells": [
            cell(0, 0, "Ημερομηνία"), cell(0, 1, "14/11/2026"),
            cell(1, 0, "ΑΜΚΑ"), cell(1, 1, "03078512344"),
            cell(2, 0, "Ποσό"), cell(2, 1, "1.234,50", conf=40),
        ]}],
    }],
}
TEMPLATE = {"id": "inv", "name": "Τιμολόγιο", "fields": [
    {"name": "ΑΦΜ", "anchors": ["Α.Φ.Μ."], "type": "afm"},
    {"name": "Αριθμός", "anchors": ["Αριθμός Τιμολογίου"], "type": "text"},
    {"name": "Πελάτης", "anchors": ["Πελάτης"], "type": "text"},
    {"name": "Σύνολο", "anchors": ["Γενικό Σύνολο"], "type": "number"},
    {"name": "Ημερομηνία", "anchors": ["Ημερομηνία"], "type": "date"},
    {"name": "ΑΜΚΑ", "anchors": ["ΑΜΚΑ"], "type": "amka"},
    {"name": "Ποσό", "anchors": ["Ποσό"], "type": "number"},
    {"name": "Λείπει", "anchors": ["Δεν υπάρχει"], "type": "text"},
]}


def test_extract_fields():
    f = extract_fields(DOC, TEMPLATE)
    assert f["ΑΦΜ"]["value"] == "094019245" and f["ΑΦΜ"]["valid"]
    assert f["Αριθμός"]["value"] == "ΤΠΥ-0472"
    assert f["Πελάτης"]["value"] == "Γεωργίου Ελένη"  # exact label beats "Πελάτη" heading
    assert f["Σύνολο"]["value"] == 1587.10
    assert f["Ημερομηνία"]["value"] == "2026-11-14"
    assert f["ΑΜΚΑ"]["valid"] is True
    assert f["Ποσό"]["value"] == 1234.5 and f["Ποσό"]["conf"] == 40
    assert f["Λείπει"]["value"] == ""


def test_normalize_invalid():
    assert normalize("123456789", "afm") == ("123456789", False)
    assert normalize("όχι ημερομηνία", "date")[1] is False


def test_suggest_fields():
    names = {s["name"]: s["type"] for s in suggest_fields(DOC)}
    assert names.get("Ημερομηνία") == "date" and names.get("ΑΜΚΑ") == "amka"
    assert names.get("ΑΦΜ") == "afm"


def test_cell_values():
    assert cell_value("1.234,50")[0] == 1234.5
    assert cell_value("0472")[0] == "0472"            # codes keep leading zeros
    assert cell_value("123456789")[0] == "123456789"  # long IDs stay text
    assert cell_value("24")[0] == 24


def test_workbook():
    doc = dict(DOC, status="done", fields=extract_fields(DOC, TEMPLATE))
    data = build_workbook([doc], {"inv": TEMPLATE}, conf_threshold=85)
    wb = load_workbook(io.BytesIO(data))
    assert wb.sheetnames[0] == "Έγγραφα" and "Πίνακες" in wb.sheetnames and "Κείμενο" in wb.sheetnames
    ws = wb["Έγγραφα"]
    header = [c.value for c in ws[1]]
    row = dict(zip(header, [c.value for c in ws[2]]))
    assert row["ΑΦΜ"] == "094019245" and row["Σύνολο"] == 1587.10
    assert row["Ημερομηνία"].year == 2026
    low = ws.cell(2, header.index("Ποσό") + 1)
    assert low.fill.fgColor.rgb.endswith("FFF3CD")  # low confidence is highlighted
