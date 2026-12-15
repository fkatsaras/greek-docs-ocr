# Ψηφιοποίηση εγγράφων — Greek document OCR → Excel

A small web app that runs on **your own PC** and turns printed Greek paperwork
(invoices, forms, reports) into Excel. Photograph a page with a phone or upload
scans/PDFs. The app reads the text, finds the fields you care about (ΑΦΜ, dates,
totals…) and rebuilds ruled tables. You then check the result side by side with
the original and export everything to one `.xlsx`.

Nothing leaves the machine: OCR is done locally with Tesseract.

- **Greek-tuned OCR**: two Tesseract passes (Greek-only and Greek+English), merged word by
  word. Greek and English dictionaries fix the usual Greek OCR problems: Latin
  look-alike letters (ΚAΛAMAPIAΣ), `µ` vs `μ`, stray polytonic accents, 7 read as Υ,
  and Greek words read as Latin (“OTL” → “ότι”).
- **Phone photos**: finds the page edges, corrects perspective, rotation and skew,
  and evens out shadows.
- **Tables**: finds tables drawn with lines, including merged header cells, and reads
  every cell.
- **Fields (templates)**: you list the labels printed on the paper (e.g. «Α.Φ.Μ.»). The app
  finds the value next to or below each one. ΑΦΜ and ΑΜΚΑ are checked with their check
  digit, amounts become numbers and dates become dates. A template can be created from
  a sample document in two clicks.
- **Review screen**: uncertain words/cells are highlighted. Tapping any field, cell or line
  shows a zoomed crop of the original, so you can compare at a glance. It works on a phone.
- **Excel**: one sheet with one row per document (per template), a sheet that stacks every
  table row (for filters and pivots), one sheet per table with merged cells kept, and
  the full text. Numbers are real numbers; ΑΦΜ, ΑΜΚΑ and codes stay text (leading zeros kept).

## Accuracy

Measured with `scripts/benchmark.py` on 9 synthetic test pages: 3 documents ×
(clean 300 dpi / noisy tilted 200 dpi scan / phone photo with perspective, shadow, blur):

| | result |
|---|---|
| table cells exactly right | **98.9 %** (279/282) |
| template fields exactly right | **100 %** (45/45) |
| running-text words exactly right | **100 %** (261/261) |
| character error rate (cells + fields) | **0.10 %** |
| time per page (2-core VM) | 2–4 s |

Real paperwork will be harder than synthetic pages (faded print, stamps, folds).
**Measure on your own documents**: put a few images next to JSON files holding the
correct values (format at the top of `scripts/benchmark.py`), then run:

```bash
python scripts/benchmark.py path/to/folder
```

Errors that slip through are usually a confusion between similar shapes (3/9, Β/Ρ).
Most are highlighted for review; dictionary words and confidently read numbers are not.
Always have someone review before you rely on the data.

## Run it

### Option A: Docker (simplest)

```bash
docker compose up -d --build
```

Open http://localhost:8000. Data is kept in `./data`. For phones, set
`PUBLIC_URL` in `docker-compose.yml` to `http://<your-PC-LAN-IP>:8000` so the QR
code points to the right address.

> I couldn't build the image in my environment because Docker Hub was blocked there. Every step
> in it (Debian Tesseract packages + `pip install -r requirements.txt`) was run and
> tested separately. Report any build problem and I'll fix it.

### Option B: Windows, no Docker (two steps)

1. Install **Tesseract** with the UB Mannheim installer
   (https://github.com/UB-Mannheim/tesseract/wiki). On the *Choose Components* page,
   expand **Additional language data** and tick **Greek**. Keep the default install path
   (the app finds it there; otherwise set `TESSERACT_CMD`).
2. Double-click `start-windows.bat`. On the first run it installs
   [uv](https://docs.astral.sh/uv/), which downloads Python and the libraries into the
   project (a few minutes, needs internet once). The browser then opens
   http://localhost:8000 by itself. Closing the black window stops the app.

You don't need to install Python, Docker or anything else.

### Option C: Linux / WSL / macOS

```bash
sudo apt install tesseract-ocr tesseract-ocr-ell     # macOS: brew install tesseract tesseract-lang
uv run run.py                                         # or: pip install -r requirements.txt && python run.py
```

The page header turns red if the Greek language data (`ell`) is missing.

## Using it from phones

The phone must be on the **same Wi-Fi** as the PC. Click **📱 Κινητό** in the app and
scan the QR code. If the page doesn't open:

- **Windows firewall**: allow Python (or Docker) when Windows asks, or run this once as
  administrator:
  `netsh advfirewall firewall add rule name="OCR app" dir=in action=allow protocol=TCP localport=8000`
- **WSL2**: phones can't reach WSL by default. Use Docker Desktop, run natively on
  Windows, or enable `networkingMode=mirrored` in `%UserProfile%\.wslconfig`.
- **Camera button**: it uses the phone's normal camera app, so it works over plain
  `http://` with no certificate setup.

Set `APP_PASSWORD` if the network is shared with people who shouldn't see the documents.

## Workflow

1. **Πρότυπα → Νέο πρότυπο**: one template per kind of document. List the
   columns you want and the label printed on the paper for each. Or open a processed
   document and click *Νέο πρότυπο από αυτό το έγγραφο* to get suggestions.
2. **Upload**: choose the template, then tap 📷 to photograph (tick *σελίδες ενός εγγράφου*
   for multi-page documents; photos collect in a tray until you send them) or 📁 for
   files and PDFs. Processing runs in the background.
3. **Έλεγχος**: fix anything highlighted (yellow = uncertain, red = failed the
   ΑΦΜ/ΑΜΚΑ/date check), then press **✓ Ελέγχθηκε & επόμενο** (Ctrl+Enter). Edits save
   with Ctrl+S.
4. **Εξαγωγή σε Excel**: exports the selected documents, or all of them in the current filter.

## Configuration (environment variables)

| variable | default | |
|---|---|---|
| `PORT` / `HOST` | `8000` / `0.0.0.0` | where the server listens |
| `DATA_DIR` | `./data` | documents, page images, `templates.json` |
| `APP_PASSWORD` | empty | if set, browsers ask for it (any username) |
| `CONF_THRESHOLD` | `85` | default highlight threshold (also adjustable in the UI) |
| `PUBLIC_URL` | auto | address encoded in the phone QR code |
| `WORKERS` | cores/2 (max 4) | documents processed in parallel |
| `TESSERACT_CMD` | auto | path to `tesseract` if it isn't on PATH |
| `TESSDATA_DIR` | Tesseract default | e.g. a folder with `tessdata_best` models |
| `OCR_GREEK_LANG` / `OCR_MIXED_LANG` | `ell` / `ell+eng` | the two OCR passes |

## How it works

```
upload ─► load pages (JPG/PNG/HEIC/TIFF/PDF@300dpi)
       ─► page edges + perspective (photos) ─► shadow removal ─► orientation (OSD) ─► deskew ─► rescale text
       ─► ruled-table detection (morphology) ─► cell grid with row/col spans ─► cells OCR'd in one batch
       ─► text outside tables OCR'd
          every OCR call = Greek pass + Greek/English pass ─► merged per word/character
          ─► Greek cleanup (look-alikes, µ→μ, polytonic→monotonic, final ς) ─► confidence calibration
       ─► template fields (fuzzy label match in lines + table cells, typed + validated)
       ─► review UI ─► Excel
```

Code map: `app/pipeline/` (OCR) · `app/main.py` (API + job queue) · `app/export.py` ·
`app/static/` (UI, plain JS, no build step) · `tests/` (`uv run --group dev pytest`) ·
`dev/make_samples.py` (makes the synthetic test pages).

The word lists in `app/pipeline/data/` were extracted from Tesseract's own `ell`/`eng`
models (Apache-2.0).

## Limitations

- **Printed text only.** Handwriting is not supported.
- **Tables need ruling lines.** Tables without lines come out as text lines (in the
  *Κείμενο* sheet), not as grids.
- Very blurry or dark photos lose accuracy. Fill the frame with the page, hold the phone
  parallel to the paper and use good light.
- A different engine could be added behind `ocr.tesseract_words` (for example PaddleOCR's
  `el_PP-OCRv5` Greek model), if your documents need it.

---

## Σύντομες οδηγίες (για τους χρήστες)

1. Ανοίξτε τη διεύθυνση της εφαρμογής (στο κινητό: σκανάρετε το QR από το κουμπί «Κινητό»).
2. Διαλέξτε **Πρότυπο** και πατήστε **📷 Φωτογραφία** ή **📁 Αρχεία / PDF**.
   Για έγγραφο πολλών σελίδων, τσεκάρετε «σελίδες ενός εγγράφου» πριν τραβήξετε.
3. Όταν η κατάσταση γίνει «Προς έλεγχο», πατήστε **Έλεγχος**. Πατήστε σε κάθε κίτρινο ή κόκκινο
   στοιχείο: πάνω εμφανίζεται το πρωτότυπο σε μεγέθυνση. Διορθώστε και πατήστε
   **✓ Ελέγχθηκε & επόμενο**.
4. Στη λίστα, πατήστε **Εξαγωγή σε Excel**.

Συμβουλές φωτογράφισης: όλη η σελίδα μέσα στο κάδρο, κινητό παράλληλο στο χαρτί,
καλός φωτισμός χωρίς έντονες σκιές.
