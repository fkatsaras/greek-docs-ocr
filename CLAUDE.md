# greek-docs-ocr

Local web app that OCRs printed Greek documents (phone photos, scans, PDFs) and exports
text, template fields and ruled tables to Excel. Everything runs locally with Tesseract.
See README.md for the user-facing description, setup and accuracy numbers.

## Commands

- Run: `uv run run.py` (serves http://localhost:8000 on 127.0.0.1 only; `HOST=0.0.0.0` for phones; data in `./data`)
- Offline Windows bundle: `build-offline-bundle.bat` → `offline/build.ps1` (pinned + SHA-256-checked downloads; libraries from `requirements-lock.txt`, regenerate with `uv export` after changing `uv.lock`)
- Tests: `uv run --group dev pytest` (`tests/test_pipeline.py` needs Tesseract with `ell`)
- Accuracy benchmark: `uv run scripts/benchmark.py samples` (or any folder of image + `.json` ground truth)
- Regenerate synthetic samples: `python dev/make_samples.py out_dir` (needs playwright + chromium)
- System deps: `tesseract-ocr tesseract-ocr-ell` (+ `eng`, `osd`)

## Layout

- `app/pipeline/preprocess.py` — loading (image/TIFF/PDF/HEIC), page detection + perspective, illumination, OSD rotation, deskew, rescale
- `app/pipeline/ocr.py` — two Tesseract passes (`ell` and `ell+eng`) merged per word/char (`choose_text`, `align_merge`), confidence calibration
- `app/pipeline/greek.py` — Greek cleanup (homoglyphs, µ→μ, polytonic→monotonic, final sigma), number/date parsing, ΑΦΜ/ΑΜΚΑ/IBAN validation
- `app/pipeline/lexicon.py` — Greek/English word lists (extracted from Tesseract models) + letter-trigram LMs
- `app/pipeline/tables.py` — ruled-table detection, row/col spans, batched cell OCR
- `app/pipeline/fields.py` — template field extraction (fuzzy label anchors in lines and table cells), field suggestions
- `app/pipeline/process.py` — per-page orchestration; `app/main.py` — FastAPI API + background job queue
- `app/export.py` — Excel workbook; `app/storage.py` — one folder per document under `DATA_DIR`
- `app/static/` — UI (Greek labels, plain JS, no build step)

## Conventions

- UI text is Greek; code, comments and docs are English.
- Any OCR change: run `scripts/benchmark.py samples` before and after and compare. Don't trade accuracy for speed silently.
- Keep the pipeline CPU-only and offline (documents must not leave the machine).
