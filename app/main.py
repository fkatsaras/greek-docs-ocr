"""Web app: upload -> background OCR -> review/correct -> Excel."""
from __future__ import annotations

import base64
import io
import logging
import os
import queue
import secrets
import socket
import threading
import traceback
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from urllib.parse import quote

import cv2
from fastapi import Body, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from . import storage
from .export import build_workbook
from .pipeline import fields as F
from .pipeline.preprocess import load_pages
from .pipeline.process import full_text, process_page

log = logging.getLogger("greek-ocr")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

STATIC = Path(__file__).parent / "static"
PASSWORD = os.environ.get("APP_PASSWORD", "")
CONF_THRESHOLD = float(os.environ.get("CONF_THRESHOLD", "85"))
# Only this PC can connect unless HOST is set to a network address on purpose
# (e.g. HOST=0.0.0.0 for phones on the same network). The phone/QR feature
# follows that choice.
HOST = os.environ.get("HOST", "127.0.0.1")
LAN_ENABLED = HOST not in ("127.0.0.1", "localhost", "::1")
WORKERS = int(os.environ.get("WORKERS", max(1, min(4, (os.cpu_count() or 2) // 2))))
DISPLAY_MAX_W = 1800

app = FastAPI(title="Ψηφιοποίηση εγγράφων")


# --------------------------------------------------------------------------
# Optional password (HTTP Basic, any username)
# --------------------------------------------------------------------------

@app.middleware("http")
async def basic_auth(request: Request, call_next):
    if PASSWORD and request.url.path != "/api/health":
        hdr = request.headers.get("authorization", "")
        ok = False
        if hdr.lower().startswith("basic "):
            try:
                _, _, pw = base64.b64decode(hdr[6:]).decode("utf-8").partition(":")
                ok = secrets.compare_digest(pw, PASSWORD)
            except Exception:
                ok = False
        if not ok:
            return Response(status_code=401, headers={"WWW-Authenticate": 'Basic realm="OCR"'})
    return await call_next(request)


# --------------------------------------------------------------------------
# Background processing
# --------------------------------------------------------------------------

jobs: "queue.Queue[str]" = queue.Queue()


def process_doc(doc_id: str) -> None:
    doc = storage.load_doc(doc_id)
    if not doc:
        return
    doc["status"], doc["error"] = "processing", None
    storage.save_doc(doc)
    d = storage.doc_dir(doc_id)
    try:
        images = []
        for name in doc["originals"]:
            images.extend(load_pages(d / "original" / name))
        pages = []
        for i, img in enumerate(images):
            doc["progress"] = f"{i + 1}/{len(images)}"
            storage.save_doc(doc)
            page, color = process_page(img, i)
            scale = min(1.0, DISPLAY_MAX_W / color.shape[1])
            if scale < 1:
                color = cv2.resize(color, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
            cv2.imwrite(str(d / f"page_{i}.jpg"), color, [cv2.IMWRITE_JPEG_QUALITY, 85])
            pages.append(page)
        doc = storage.load_doc(doc_id) or doc  # pick up a template change made meanwhile
        doc["pages"] = pages
        doc["fields"] = F.extract_fields(doc, storage.get_template(doc.get("template")))
        doc["status"] = "done"
        doc.pop("progress", None)
    except Exception as e:  # keep the app alive; show the error on the document
        log.error("processing %s failed: %s", doc_id, traceback.format_exc())
        doc["status"], doc["error"] = "error", f"{type(e).__name__}: {e}"
    storage.save_doc(doc)


def worker() -> None:
    while True:
        doc_id = jobs.get()
        try:
            process_doc(doc_id)
        finally:
            jobs.task_done()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    storage.init()
    from .pipeline import lexicon

    threading.Thread(target=lexicon.warm_up, daemon=True).start()
    for _ in range(WORKERS):
        threading.Thread(target=worker, daemon=True).start()
    for doc in storage.list_docs():  # resume work interrupted by a restart
        if doc["status"] in ("queued", "processing"):
            jobs.put(doc["id"])
    log.info("Data folder: %s", storage.DATA_DIR)
    log.info("Open on this computer:  http://localhost:%s", os.environ.get("PORT", "8000"))
    if LAN_ENABLED:
        log.warning("Network access is ON (HOST=%s): other devices can connect.", HOST)
        log.info("Open on phones (same Wi-Fi):  %s", lan_url())
    else:
        log.info("Network access is off: only this computer can connect.")
    yield


app.router.lifespan_context = lifespan


# --------------------------------------------------------------------------
# API
# --------------------------------------------------------------------------

def summary(doc: dict) -> dict:
    low = 0
    for p in doc.get("pages", []):
        for ln in p["lines"]:
            low += sum(1 for w in ln["words"] if w["c"] < CONF_THRESHOLD) if not ln.get("edited") else 0
        for t in p["tables"]:
            low += sum(1 for c in t["cells"] if c["t"] and c["conf"] < CONF_THRESHOLD and not c.get("edited"))
    bad = sum(1 for f in doc.get("fields", {}).values() if f.get("valid") is False and f.get("value") not in ("", None))
    return {k: doc.get(k) for k in ("id", "name", "created", "updated", "status", "template", "error",
                                     "reviewed", "exported", "progress")} | {
        "pages": len(doc.get("pages", [])) or len(doc.get("originals", [])),
        "tables": sum(len(p["tables"]) for p in doc.get("pages", [])),
        "low_conf": low, "invalid_fields": bad,
    }


@app.get("/api/health")
def health():
    import pytesseract

    try:
        langs = pytesseract.get_languages(config="")
        version = str(pytesseract.get_tesseract_version())
    except Exception as e:
        return {"ok": False, "error": f"Το Tesseract δεν βρέθηκε: {e}"}
    missing = [lang for lang in ("ell", "eng") if lang not in langs]
    return {"ok": not missing, "tesseract": version, "languages": langs, "missing": missing,
            "conf_threshold": CONF_THRESHOLD, "lan": LAN_ENABLED, "lan_url": lan_url(), "queue": jobs.qsize()}


@app.get("/api/docs")
def api_list():
    return [summary(d) for d in storage.list_docs()]


@app.post("/api/docs")
async def api_upload(files: list[UploadFile] = File(...), combine: bool = Form(False),
                     template: str = Form(""), name: str = Form("")):
    blobs = [(f.filename or "page.jpg", await f.read()) for f in files]
    blobs = [b for b in blobs if b[1]]
    if not blobs:
        raise HTTPException(400, "Δεν στάλθηκαν αρχεία")
    created = []
    if combine:
        groups = [(name.strip() or Path(blobs[0][0]).stem, blobs)]
    else:
        groups = [(Path(fn).stem if len(blobs) > 1 or not name.strip() else name.strip(), [(fn, data)])
                  for fn, data in blobs]
    for doc_name, files_ in groups:
        if doc_name in ("image", "photo", "page"):
            doc_name = "Φωτογραφία " + datetime.now().strftime("%d-%m %H.%M.%S")
        doc = storage.new_doc(doc_name, files_, template or None)
        jobs.put(doc["id"])
        created.append(summary(doc))
    return created


def _get(doc_id: str) -> dict:
    try:
        doc = storage.load_doc(doc_id)
    except ValueError:
        doc = None
    if not doc:
        raise HTTPException(404, "Δεν βρέθηκε")
    return doc


@app.get("/api/docs/{doc_id}")
def api_get(doc_id: str):
    doc = _get(doc_id)
    doc["summary"] = summary(doc)
    return doc


@app.get("/api/docs/{doc_id}/page/{n}.jpg")
def api_page(doc_id: str, n: int):
    p = storage.doc_dir(doc_id) / f"page_{int(n)}.jpg"
    if not p.exists():
        raise HTTPException(404)
    return FileResponse(p, media_type="image/jpeg", headers={"Cache-Control": "max-age=3600"})


@app.put("/api/docs/{doc_id}")
def api_update(doc_id: str, body: dict = Body(...)):
    """Apply edits: {"edits": [{"kind": "cell"|"line"|"field", ...}], "reviewed": bool,
    "template": id, "name": str}"""
    doc = _get(doc_id)
    template_changed = "template" in body and body["template"] != doc.get("template")
    if "name" in body and body["name"].strip():
        doc["name"] = body["name"].strip()
    if template_changed:
        doc["template"] = body["template"] or None
    tmpl = storage.get_template(doc.get("template"))
    types = {f["name"]: f.get("type", "text") for f in (tmpl or {}).get("fields", [])}
    for e in body.get("edits", []):
        kind = e.get("kind")
        try:
            if kind == "cell":
                c = doc["pages"][e["page"]]["tables"][e["table"]]["cells"][e["cell"]]
                c["t"], c["edited"] = e["text"].strip(), True
            elif kind == "line":
                ln = doc["pages"][e["page"]]["lines"][e["line"]]
                ln["t"], ln["edited"] = e["text"].strip(), True
            elif kind == "field":
                f = doc.setdefault("fields", {}).setdefault(e["name"], {"page": None, "b": None, "conf": 100})
                value, valid = F.normalize(str(e["value"]), types.get(e["name"], "text"))
                if str(e["value"]).strip() == "":
                    value, valid = "", None
                f.update({"value": value, "text": str(e["value"]), "valid": valid, "edited": True})
        except (IndexError, KeyError, TypeError):
            raise HTTPException(400, f"Λάθος διόρθωση: {e}")
    if template_changed or body.get("reextract"):
        old = doc.get("fields", {})
        doc["fields"] = F.extract_fields(doc, tmpl)
        if not template_changed:  # keep values the user typed by hand
            for k, v in old.items():
                if v.get("edited") and k in doc["fields"]:
                    doc["fields"][k] = v
    if "reviewed" in body:
        doc["reviewed"] = bool(body["reviewed"])
    storage.save_doc(doc)
    doc["summary"] = summary(doc)
    return doc


@app.post("/api/docs/{doc_id}/reprocess")
def api_reprocess(doc_id: str):
    doc = _get(doc_id)
    doc["status"], doc["reviewed"] = "queued", False
    storage.save_doc(doc)
    jobs.put(doc_id)
    return summary(doc)


@app.delete("/api/docs/{doc_id}")
def api_delete(doc_id: str):
    _get(doc_id)
    storage.delete_doc(doc_id)
    return {"ok": True}


@app.get("/api/docs/{doc_id}/suggest-fields")
def api_suggest(doc_id: str):
    return F.suggest_fields(_get(doc_id))


@app.get("/api/docs/{doc_id}/text")
def api_text(doc_id: str):
    return Response(full_text(_get(doc_id)), media_type="text/plain; charset=utf-8")


@app.get("/api/templates")
def api_templates():
    return {"templates": storage.load_templates(), "types": F.FIELD_TYPES}


@app.post("/api/templates")
def api_save_template(t: dict = Body(...)):
    name = (t.get("name") or "").strip()
    if not name:
        raise HTTPException(400, "Χρειάζεται όνομα")
    clean = {"id": t.get("id") or secrets.token_hex(4), "name": name, "fields": []}
    for f in t.get("fields", []):
        fname = (f.get("name") or "").strip()
        if not fname:
            continue
        anchors = f.get("anchors") or [fname]
        if isinstance(anchors, str):
            anchors = [a.strip() for a in anchors.split(",")]
        clean["fields"].append({"name": fname, "anchors": [a for a in anchors if a] or [fname],
                                "type": f.get("type") if f.get("type") in F.FIELD_TYPES else "text",
                                "regex": (f.get("regex") or "").strip() or None})
    import re

    for f in clean["fields"]:
        if f["regex"]:
            try:
                re.compile(f["regex"])
            except re.error as e:
                raise HTTPException(400, f"Λάθος regex στο πεδίο «{f['name']}»: {e}")
    templates = [x for x in storage.load_templates() if x["id"] != clean["id"]]
    templates.append(clean)
    storage.save_templates(templates)
    return clean


@app.delete("/api/templates/{tid}")
def api_delete_template(tid: str):
    storage.save_templates([t for t in storage.load_templates() if t["id"] != tid])
    return {"ok": True}


@app.get("/api/export")
def api_export(ids: str = ""):
    wanted = [i for i in ids.split(",") if i]
    docs = [d for d in storage.list_docs() if (not wanted or d["id"] in wanted) and d["status"] == "done"]
    if not docs:
        raise HTTPException(400, "Δεν υπάρχουν ολοκληρωμένα έγγραφα για εξαγωγή")
    docs.sort(key=lambda d: d["created"])
    templates = {t["id"]: t for t in storage.load_templates()}
    data = build_workbook(docs, templates, CONF_THRESHOLD)
    stamp = datetime.now().strftime("%Y-%m-%d_%H%M")
    for d in docs:
        d["exported"] = storage.now()
        storage.save_doc(d)
    fname = f"Ψηφιοποίηση_{stamp}.xlsx"
    return Response(data, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f"attachment; filename=\"export_{stamp}.xlsx\"; "
                                                    f"filename*=UTF-8''{quote(fname)}"})


# --------------------------------------------------------------------------
# Phone access helpers
# --------------------------------------------------------------------------

def lan_url() -> str:
    if not LAN_ENABLED:
        return ""
    port = os.environ.get("PORT", "8000")
    public = os.environ.get("PUBLIC_URL")
    if public:
        return public
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("10.255.255.255", 1))
        ip = s.getsockname()[0]
        s.close()
    except OSError:
        ip = "127.0.0.1"
    return f"http://{ip}:{port}"


@app.get("/api/qr.svg")
def api_qr():
    import qrcode
    import qrcode.image.svg

    if not LAN_ENABLED:
        raise HTTPException(404, "Network access is off")
    img = qrcode.make(lan_url(), image_factory=qrcode.image.svg.SvgPathImage, box_size=8, border=2)
    buf = io.BytesIO()
    img.save(buf)
    return Response(buf.getvalue(), media_type="image/svg+xml")


@app.exception_handler(ValueError)
def bad_value(_, exc):
    return JSONResponse({"detail": str(exc)}, status_code=400)


app.mount("/", StaticFiles(directory=STATIC, html=True), name="static")
