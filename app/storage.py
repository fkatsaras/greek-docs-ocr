"""File-based storage: one folder per document, templates in one JSON file."""
from __future__ import annotations

import json
import os
import shutil
import threading
import uuid
from datetime import datetime
from pathlib import Path

DATA_DIR = Path(os.environ.get("DATA_DIR", Path(__file__).resolve().parents[1] / "data"))
DOCS = DATA_DIR / "docs"
TEMPLATES = DATA_DIR / "templates.json"
_lock = threading.RLock()

DEFAULT_TEMPLATES = [
    {
        "id": "general",
        "name": "Γενικό (χωρίς πεδία)",
        "fields": [],
    },
    {
        "id": "invoice-example",
        "name": "Τιμολόγιο (παράδειγμα)",
        "fields": [
            {"name": "Αριθμός", "anchors": ["Αριθμός Τιμολογίου", "Αρ. Τιμολογίου", "Αριθμός"], "type": "text"},
            {"name": "Ημερομηνία", "anchors": ["Ημερομηνία Έκδοσης", "Ημερομηνία", "Ημ/νία"], "type": "date"},
            {"name": "ΑΦΜ", "anchors": ["ΑΦΜ", "Α.Φ.Μ."], "type": "afm"},
            {"name": "ΔΟΥ", "anchors": ["ΔΟΥ", "Δ.Ο.Υ."], "type": "text"},
            {"name": "Πελάτης", "anchors": ["Πελάτης", "Επωνυμία Πελάτη"], "type": "text"},
            {"name": "Καθαρή Αξία", "anchors": ["Καθαρή Αξία", "Σύνολο Καθαρής Αξίας"], "type": "number"},
            {"name": "Γενικό Σύνολο", "anchors": ["Γενικό Σύνολο", "Πληρωτέο", "Σύνολο"], "type": "number"},
        ],
    },
    {
        "id": "form-example",
        "name": "Αίτηση / Φόρμα (παράδειγμα)",
        "fields": [
            {"name": "Ονοματεπώνυμο", "anchors": ["Ονοματεπώνυμο"], "type": "text"},
            {"name": "Πατρώνυμο", "anchors": ["Πατρώνυμο"], "type": "text"},
            {"name": "Ημ. Γέννησης", "anchors": ["Ημερομηνία Γέννησης"], "type": "date"},
            {"name": "ΑΜΚΑ", "anchors": ["ΑΜΚΑ", "Α.Μ.Κ.Α."], "type": "amka"},
            {"name": "ΑΦΜ", "anchors": ["ΑΦΜ", "Α.Φ.Μ."], "type": "afm"},
            {"name": "Τηλέφωνο", "anchors": ["Τηλέφωνο", "Κινητό", "Τηλ."], "type": "phone"},
            {"name": "Email", "anchors": ["Email", "E-mail", "Ηλ. Ταχυδρομείο"], "type": "email"},
        ],
    },
]


def init() -> None:
    DOCS.mkdir(parents=True, exist_ok=True)
    if not TEMPLATES.exists():
        save_templates(DEFAULT_TEMPLATES)


def now() -> str:
    return datetime.now().isoformat(timespec="seconds")


# --------------------------------------------------------------------------
# Documents
# --------------------------------------------------------------------------

def doc_dir(doc_id: str) -> Path:
    if not doc_id.replace("-", "").isalnum():
        raise ValueError("bad id")
    return DOCS / doc_id


def new_doc(name: str, files: list[tuple[str, bytes]], template: str | None) -> dict:
    doc_id = uuid.uuid4().hex[:12]
    d = doc_dir(doc_id)
    (d / "original").mkdir(parents=True)
    originals = []
    for i, (fname, data) in enumerate(files):
        safe = f"{i:03d}_" + "".join(c for c in Path(fname).name if c.isalnum() or c in "._- ")[:80]
        (d / "original" / safe).write_bytes(data)
        originals.append(safe)
    doc = {
        "id": doc_id, "name": name, "created": now(), "updated": now(), "status": "queued",
        "template": template, "originals": originals, "pages": [], "fields": {}, "error": None,
        "reviewed": False, "exported": None,
    }
    save_doc(doc)
    return doc


def save_doc(doc: dict) -> None:
    with _lock:
        d = doc_dir(doc["id"])
        d.mkdir(parents=True, exist_ok=True)
        doc["updated"] = now()
        tmp = d / "doc.json.tmp"
        tmp.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, d / "doc.json")


def load_doc(doc_id: str) -> dict | None:
    p = doc_dir(doc_id) / "doc.json"
    if not p.exists():
        return None
    with _lock:
        return json.loads(p.read_text(encoding="utf-8"))


def list_docs() -> list[dict]:
    out = []
    if not DOCS.exists():
        return out
    for d in DOCS.iterdir():
        doc = load_doc(d.name) if (d / "doc.json").exists() else None
        if doc:
            out.append(doc)
    out.sort(key=lambda x: x["created"], reverse=True)
    return out


def delete_doc(doc_id: str) -> None:
    shutil.rmtree(doc_dir(doc_id), ignore_errors=True)


# --------------------------------------------------------------------------
# Templates
# --------------------------------------------------------------------------

def load_templates() -> list[dict]:
    if not TEMPLATES.exists():
        return DEFAULT_TEMPLATES
    return json.loads(TEMPLATES.read_text(encoding="utf-8"))


def save_templates(templates: list[dict]) -> None:
    with _lock:
        TEMPLATES.parent.mkdir(parents=True, exist_ok=True)
        tmp = TEMPLATES.with_suffix(".tmp")
        tmp.write_text(json.dumps(templates, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, TEMPLATES)


def get_template(tid: str | None) -> dict | None:
    if not tid:
        return None
    return next((t for t in load_templates() if t["id"] == tid), None)
