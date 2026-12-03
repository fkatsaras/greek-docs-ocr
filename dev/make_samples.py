"""Generate synthetic Greek test documents with known ground truth.

Renders realistic HTML documents (invoice, application form, report with a
merged-header table) to 300 DPI images with headless Chromium, then makes
degraded variants: a noisy/tilted scan and a phone photo (perspective, uneven
light, blur). Ground truth is written next to each image as JSON.

Usage:  python dev/make_samples.py out_dir
Requires: playwright (chromium), opencv-python, numpy, pillow
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import cv2
import numpy as np
from playwright.sync_api import sync_playwright

DPI = 300
A4_W_CSS = 794  # 210mm at 96 css px/inch

# --------------------------------------------------------------------------
# Documents (data -> HTML + ground truth)
# --------------------------------------------------------------------------

INVOICE = {
    "id": "invoice",
    "font": "Liberation Sans",
    "fields": {
        "Επωνυμία": "ΠΑΠΑΔΟΠΟΥΛΟΣ & ΣΙΑ Ο.Ε.",
        "ΑΦΜ": "094019245",
        "ΔΟΥ": "ΚΑΛΑΜΑΡΙΑΣ",
        "Διεύθυνση": "Εγνατίας 154, 54636 Θεσσαλονίκη",
        "Ημερομηνία": "14/11/2026",
        "Αριθμός Τιμολογίου": "ΤΠΥ-0472",
        "Πελάτης": "Γεωργίου Ελένη",
        "Γενικό Σύνολο": "1.587,10",
    },
    "table": [
        ["Α/Α", "Περιγραφή", "Ποσότητα", "Τιμή Μονάδας", "ΦΠΑ %", "Αξία"],
        ["1", "Συντήρηση κλιματιστικών μονάδων", "4", "85,00", "24", "340,00"],
        ["2", "Αντικατάσταση φίλτρων αέρα", "12", "18,50", "24", "222,00"],
        ["3", "Επισκευή ηλεκτρολογικού πίνακα", "1", "410,00", "24", "410,00"],
        ["4", "Μεταφορικά έξοδα", "1", "35,00", "24", "35,00"],
        ["5", "Ανταλλακτικά (σωλήνες χαλκού)", "8", "34,125", "24", "273,00"],
    ],
    "paragraph": (
        "Η εξόφληση του παρόντος τιμολογίου γίνεται με κατάθεση στον "
        "λογαριασμό της εταιρείας εντός τριάντα ημερών από την ημερομηνία "
        "έκδοσης. Για οποιαδήποτε απορία επικοινωνήστε στο τηλέφωνο "
        "2310 456 789 ή στο info@papadopoulos.gr."
    ),
}

FORM = {
    "id": "form",
    "font": "Carlito",
    "title": "ΑΙΤΗΣΗ ΕΓΓΡΑΦΗΣ ΜΕΛΟΥΣ",
    "kv": [
        ["Ονοματεπώνυμο", "Δημήτριος Κωνσταντινίδης"],
        ["Πατρώνυμο", "Αθανάσιος"],
        ["Ημερομηνία Γέννησης", "03/07/1985"],
        ["ΑΜΚΑ", "03078512344"],
        ["ΑΦΜ", "123456783"],
        ["Διεύθυνση", "Λεωφ. Βασιλίσσης Σοφίας 21, Αθήνα"],
        ["Τηλέφωνο", "6944 123 456"],
        ["Email", "d.konst@example.gr"],
        ["Επάγγελμα", "Πολιτικός Μηχανικός"],
    ],
    "paragraph": (
        "Με την παρούσα αίτηση δηλώνω υπεύθυνα ότι τα παραπάνω στοιχεία "
        "είναι αληθή και συναινώ στην επεξεργασία των προσωπικών μου "
        "δεδομένων σύμφωνα με τον Γενικό Κανονισμό Προστασίας Δεδομένων."
    ),
}

REPORT = {
    "id": "report",
    "font": "Liberation Serif",
    "title": "ΜΗΝΙΑΙΑ ΑΝΑΦΟΡΑ ΠΩΛΗΣΕΩΝ ΚΑΤΑΣΤΗΜΑΤΩΝ",
    "subtitle": "Περίοδος: Οκτώβριος 2026",
    # first two rows are a 2-level header; "Πωλήσεις (€)" spans 2 cols, "Κατάστημα" spans 2 rows
    "rows": [
        ["Χαλκίδα", "12.450,00", "11.980,50", "3,92", "Αύξηση"],
        ["Λάρισα", "18.720,30", "19.105,00", "-2,01", "Μείωση"],
        ["Ηράκλειο", "22.315,75", "20.004,25", "11,55", "Αύξηση"],
        ["Πάτρα", "9.880,00", "9.880,00", "0,00", "Σταθερά"],
        ["Ιωάννινα", "7.645,10", "6.990,40", "9,37", "Αύξηση"],
        ["Βόλος", "10.203,60", "10.512,80", "-2,94", "Μείωση"],
    ],
    "paragraph": (
        "Συνολικά, οι πωλήσεις του δικτύου παρουσίασαν μικρή άνοδο σε σχέση "
        "με τον προηγούμενο μήνα. Ιδιαίτερη αύξηση καταγράφηκε στο κατάστημα "
        "του Ηρακλείου, ενώ στη Λάρισα και στον Βόλο σημειώθηκε πτώση."
    ),
}

CSS = """
@page { size: A4; margin: 0; }
body { margin: 0; }
.page { width: 794px; min-height: 1123px; padding: 56px 60px; box-sizing: border-box;
        font-family: '%(font)s'; font-size: %(size)spx; color: #111; background: #fff; }
h1 { font-size: 20px; margin: 0 0 6px 0; }
h2 { font-size: 16px; margin: 18px 0 8px 0; }
table { border-collapse: collapse; width: 100%%; margin: 10px 0; }
td, th { border: 1px solid #222; padding: 5px 7px; text-align: left; vertical-align: middle; }
th { background: #e8e8e8; }
.num { text-align: right; }
.kv td:first-child { width: 38%%; font-weight: bold; background: #f3f3f3; }
.hdr { display: flex; justify-content: space-between; }
p { line-height: 1.45; text-align: justify; }
.line { margin: 3px 0; }
"""


def esc(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def invoice_html(d) -> str:
    f = d["fields"]
    rows = "".join(
        "<tr>" + "".join(
            f'<td class="{"num" if i in (0, 2, 3, 4, 5) else ""}">{esc(c)}</td>' for i, c in enumerate(r)
        ) + "</tr>"
        for r in d["table"][1:]
    )
    head = "<tr>" + "".join(f"<th>{esc(c)}</th>" for c in d["table"][0]) + "</tr>"
    return f"""
    <div class="page">
      <div class="hdr"><div>
        <h1>{esc(f['Επωνυμία'])}</h1>
        <div class="line">ΑΦΜ: {f['ΑΦΜ']}</div>
        <div class="line">ΔΟΥ: {esc(f['ΔΟΥ'])}</div>
        <div class="line">Διεύθυνση: {esc(f['Διεύθυνση'])}</div>
      </div><div style="text-align:right">
        <h1>ΤΙΜΟΛΟΓΙΟ ΠΑΡΟΧΗΣ ΥΠΗΡΕΣΙΩΝ</h1>
        <div class="line">Αριθμός Τιμολογίου: {esc(f['Αριθμός Τιμολογίου'])}</div>
        <div class="line">Ημερομηνία: {f['Ημερομηνία']}</div>
      </div></div>
      <h2>Στοιχεία Πελάτη</h2>
      <div class="line">Πελάτης: {esc(f['Πελάτης'])}</div>
      <div class="line">Διεύθυνση Πελάτη: Κολοκοτρώνη 8, 41222 Λάρισα</div>
      <table>{head}{rows}</table>
      <div style="width:45%; margin-left:auto">
        <div class="line">Καθαρή Αξία: 1.279,92</div>
        <div class="line">ΦΠΑ 24%: 307,18</div>
        <div class="line"><b>Γενικό Σύνολο: {f['Γενικό Σύνολο']}</b></div>
      </div>
      <p>{esc(d['paragraph'])}</p>
    </div>"""


def form_html(d) -> str:
    rows = "".join(f"<tr><td>{esc(k)}</td><td>{esc(v)}</td></tr>" for k, v in d["kv"])
    return f"""
    <div class="page">
      <h1 style="text-align:center">{esc(d['title'])}</h1>
      <div class="line" style="text-align:center">Αρ. Πρωτοκόλλου: 2026/1187</div>
      <h2>Προσωπικά Στοιχεία</h2>
      <table class="kv">{rows}</table>
      <h2>Υπεύθυνη Δήλωση</h2>
      <p>{esc(d['paragraph'])}</p>
      <div class="line" style="margin-top:40px">Ο/Η Αιτών/ούσα</div>
    </div>"""


def report_html(d) -> str:
    body = "".join(
        "<tr>" + "".join(f'<td class="{"num" if 0 < i < 4 else ""}">{esc(c)}</td>' for i, c in enumerate(r)) + "</tr>"
        for r in d["rows"]
    )
    return f"""
    <div class="page">
      <h1>{esc(d['title'])}</h1>
      <div class="line">{esc(d['subtitle'])}</div>
      <table>
        <tr><th rowspan="2">Κατάστημα</th><th colspan="2">Πωλήσεις (€)</th>
            <th rowspan="2">Μεταβολή %</th><th rowspan="2">Τάση</th></tr>
        <tr><th>Οκτώβριος</th><th>Σεπτέμβριος</th></tr>
        {body}
      </table>
      <h2>Σχόλια</h2>
      <p>{esc(d['paragraph'])}</p>
    </div>"""


def ground_truth(d) -> dict:
    if d["id"] == "invoice":
        f = d["fields"]
        return {
            "fields": {k: f[k] for k in ("ΑΦΜ", "ΔΟΥ", "Ημερομηνία", "Αριθμός Τιμολογίου", "Πελάτης", "Γενικό Σύνολο")},
            "tables": [d["table"]],
            "paragraph": d["paragraph"],
        }
    if d["id"] == "form":
        return {"fields": dict(d["kv"]), "tables": [d["kv"]], "paragraph": d["paragraph"]}
    hdr = [
        ["Κατάστημα", "Πωλήσεις (€)", "Πωλήσεις (€)", "Μεταβολή %", "Τάση"],
        ["Κατάστημα", "Οκτώβριος", "Σεπτέμβριος", "Μεταβολή %", "Τάση"],
    ]
    return {"fields": {}, "tables": [hdr + d["rows"]], "paragraph": d["paragraph"]}


# --------------------------------------------------------------------------
# Degradations
# --------------------------------------------------------------------------

def noisy_scan(img: np.ndarray, rng) -> np.ndarray:
    h, w = img.shape[:2]
    s = 200 / 300
    img = cv2.resize(img, (int(w * s), int(h * s)), interpolation=cv2.INTER_AREA)
    h, w = img.shape[:2]
    m = cv2.getRotationMatrix2D((w / 2, h / 2), 1.3, 1.0)
    img = cv2.warpAffine(img, m, (w, h), borderValue=(255, 255, 255))
    img = (img.astype(np.float32) * 0.93 + 8)  # slightly grey paper
    img += rng.normal(0, 9, img.shape)
    img = np.clip(img, 0, 255).astype(np.uint8)
    ok, enc = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 60])
    return cv2.imdecode(enc, cv2.IMREAD_COLOR)


def phone_photo(img: np.ndarray, rng) -> np.ndarray:
    h, w = img.shape[:2]
    W, H = 3000, 4000  # 12 MP portrait
    bg = np.full((H, W, 3), (70, 85, 95), np.uint8)  # wooden-ish desk
    bg = cv2.add(bg, rng.integers(0, 25, (H, W, 3), dtype=np.uint8))
    bg = cv2.GaussianBlur(bg, (0, 0), 3)
    src = np.float32([[0, 0], [w, 0], [w, h], [0, h]])
    dst = np.float32([[330, 360], [2700, 250], [2790, 3700], [190, 3560]])
    M = cv2.getPerspectiveTransform(src, dst)
    warped = cv2.warpPerspective(img, M, (W, H), flags=cv2.INTER_AREA)
    mask = cv2.warpPerspective(np.full((h, w), 255, np.uint8), M, (W, H))
    out = np.where(mask[..., None] > 0, warped, bg)
    # uneven lighting: gradient + soft shadow
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    light = 0.80 + 0.22 * (xx / W) - 0.08 * (yy / H)
    shadow = 1 - 0.25 * np.exp(-(((xx - 600) / 700) ** 2 + ((yy - 3200) / 900) ** 2))
    out = out.astype(np.float32) * (light * shadow)[..., None]
    out[..., 0] *= 0.92  # warm white balance
    out = cv2.GaussianBlur(out, (0, 0), 1.1)
    out += rng.normal(0, 4, out.shape)
    out = np.clip(out, 0, 255).astype(np.uint8)
    ok, enc = cv2.imencode(".jpg", out, [cv2.IMWRITE_JPEG_QUALITY, 85])
    return cv2.imdecode(enc, cv2.IMREAD_COLOR)


def main(out_dir: str) -> None:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(7)
    docs = [(INVOICE, invoice_html, 13), (FORM, form_html, 15), (REPORT, report_html, 14)]
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(
            viewport={"width": A4_W_CSS, "height": 1123}, device_scale_factor=DPI / 96
        )
        for d, fn, size in docs:
            html = f"<html><head><meta charset='utf-8'><style>{CSS % {'font': d['font'], 'size': size}}</style></head><body>{fn(d)}</body></html>"
            page.set_content(html)
            png = out / f"{d['id']}_clean.png"
            page.locator(".page").screenshot(path=str(png))
            img = cv2.imread(str(png))
            cv2.imwrite(str(out / f"{d['id']}_scan.jpg"), noisy_scan(img, rng))
            cv2.imwrite(str(out / f"{d['id']}_photo.jpg"), phone_photo(img, rng))
            gt = ground_truth(d)
            for v in ("clean", "scan", "photo"):
                (out / f"{d['id']}_{v}.json").write_text(json.dumps(gt, ensure_ascii=False, indent=1), encoding="utf-8")
        browser.close()
    print("wrote samples to", out)


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "samples")
