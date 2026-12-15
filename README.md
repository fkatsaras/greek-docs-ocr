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

### Option A: Windows PC without internet (offline bundle, recommended)

The bundle holds everything the app needs: Python, the libraries, the Tesseract installer
and the Greek/English models. The offline PC needs no internet and nothing else installed.

**Build it** on a trusted Windows PC that has internet (nothing needs to be installed there):

1. Double-click `build-offline-bundle.bat`. It downloads each part, checks it against
   the SHA-256 hash pinned in `offline/build.ps1` (Python libraries: `requirements-lock.txt`)
   and stops if any file doesn't match. It uses only prebuilt packages; nothing is compiled.
2. The result is `dist\greek-docs-ocr-offline.zip` (about 150 MB) and its SHA-256 in
   `dist\greek-docs-ocr-offline.zip.sha256.txt`. `BUILD-INFO.txt` inside the zip lists
   every version and hash.

**Install it** on the offline PC:

1. Copy the zip over. Check that it arrived intact: `certutil -hashfile greek-docs-ocr-offline.zip SHA256`
   must print the same hash. Unzip it anywhere.
2. Run the Tesseract installer in the `setup` folder once, with its default options. You
   don't need to tick Greek, because the models come with the bundle.
3. Double-click `START.bat`. The browser opens http://localhost:8000. Closing the black
   window stops the app. Documents are stored in the `data` folder next to `START.bat`.

The pinned parts are official CPython 3.13 (Python Software Foundation, from nuget.org),
Tesseract 5.4.0 for Windows (built by UB Mannheim, the build the Tesseract project points
to) and Tesseract's own `tessdata_fast` 4.1.0 models. These models are byte-identical to
the ones the accuracy numbers above were measured with. To update a part, change its URL
and hash together. Regenerate `requirements-lock.txt` from `uv.lock` with
`uv export --no-dev --no-emit-project --format requirements-txt -o requirements-lock.txt`.

### Option B: Docker

```bash
docker compose up -d --build
```

Open http://localhost:8000. Data is kept in `./data`.

> I couldn't build the image in my environment because Docker Hub was blocked there. Every step
> in it (Debian Tesseract packages + `pip install -r requirements.txt`) was run and
> tested separately. Report any build problem and I'll fix it.

### Option C: from source (developers)

```bash
sudo apt install tesseract-ocr tesseract-ocr-ell     # macOS: brew install tesseract tesseract-lang
uv run run.py                                         # Windows: start-windows.bat (needs uv + Tesseract)
```

The page header turns red if the Greek language data (`ell`) is missing.

## Network access (off by default)

The app listens only on `127.0.0.1`, so **only the PC it runs on can open it**. Other
devices can't connect and the 📱 Κινητό (phone/QR) button is hidden.

Phone access is a deliberate choice: start the app with `HOST=0.0.0.0` (Docker: map the
port as `"8000:8000"` and set `PUBLIC_URL`). The console then warns that network access is
on. Traffic is plain HTTP, so anyone on the same network can read it. Only do this on a
network you trust, and set `APP_PASSWORD`. With it on:

- The phone must be on the **same Wi-Fi** as the PC. Click **📱 Κινητό** and scan the QR code.
- **Windows firewall**: allow Python when Windows asks, or run this once as administrator:
  `netsh advfirewall firewall add rule name="OCR app" dir=in action=allow protocol=TCP localport=8000`
- **WSL2**: phones can't reach WSL by default. Enable `networkingMode=mirrored` in
  `%UserProfile%\.wslconfig`.
- **Camera button**: it uses the phone's normal camera app, so it works over plain `http://`.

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
| `PORT` / `HOST` | `8000` / `127.0.0.1` | where the server listens; `0.0.0.0` lets other devices connect (see *Network access*) |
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

1. Ανοίξτε την εφαρμογή με διπλό κλικ στο START.bat (ανοίγει μόνη της στον browser).
2. Διαλέξτε **Πρότυπο** και πατήστε **📷 Φωτογραφία** ή **📁 Αρχεία / PDF**.
   Για έγγραφο πολλών σελίδων, τσεκάρετε «σελίδες ενός εγγράφου» πριν τραβήξετε.
3. Όταν η κατάσταση γίνει «Προς έλεγχο», πατήστε **Έλεγχος**. Πατήστε σε κάθε κίτρινο ή κόκκινο
   στοιχείο: πάνω εμφανίζεται το πρωτότυπο σε μεγέθυνση. Διορθώστε και πατήστε
   **✓ Ελέγχθηκε & επόμενο**.
4. Στη λίστα, πατήστε **Εξαγωγή σε Excel**.

Συμβουλές φωτογράφισης: όλη η σελίδα μέσα στο κάδρο, κινητό παράλληλο στο χαρτί,
καλός φωτισμός χωρίς έντονες σκιές.
