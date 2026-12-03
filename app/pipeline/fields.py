"""Template-driven field extraction.

A template is a list of fields. Each field has one or more *anchors* (the
printed label, e.g. "ΑΦΜ" / "Α.Φ.Μ.") and a type. The value is whatever
follows the label on the same line, the cell to the right of a label cell,
or the line/cell right below it. Matching ignores accents, case, dots and
Greek/Latin look-alikes, and tolerates small OCR errors.

Types: text, number, date, afm, amka, iban, phone, email.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from rapidfuzz import fuzz

from . import greek

FIELD_TYPES = ["text", "number", "date", "afm", "amka", "iban", "phone", "email"]


@dataclass
class Unit:
    """A piece of text we can search: a line of words or a table cell."""
    text: str
    words: list[dict]          # [{t, c, b}]
    page: int
    kind: str                  # line | cell
    bbox: list[int]
    table: int | None = None
    row: int | None = None
    col: int | None = None
    colspan: int = 1


def _units(doc: dict) -> list[Unit]:
    units = []
    for p in doc["pages"]:
        for ln in p["lines"]:
            units.append(Unit(ln["t"], ln["words"], p["index"], "line", ln["b"]))
        for ti, t in enumerate(p["tables"]):
            for c in t["cells"]:
                units.append(Unit(c["t"], c["words"], p["index"], "cell", c["b"], ti, c["r"], c["c"], c["cs"]))
    return units


def _anchor_score(text: str, anchor: str) -> float:
    a, t = greek.fold_compact(anchor), greek.fold_compact(text)
    if not a or not t:
        return 0.0
    if len(a) <= 4:  # short labels (ΑΦΜ, ΔΟΥ) must match exactly
        return 100.0 if a == t else 0.0
    return fuzz.ratio(a, t)


def _find_anchor_in_words(words: list[dict], anchor: str) -> tuple[int, int, float] | None:
    """Return (start, end, score) of the word span matching the anchor (end exclusive)."""
    n_anchor = max(1, len(anchor.split()))
    best = None
    for k in sorted({n_anchor, n_anchor + 1, max(1, n_anchor - 1)}):
        for i in range(0, len(words) - k + 1):
            text = " ".join(w["t"] for w in words[i:i + k]).rstrip(":")
            s = _anchor_score(text, anchor)
            if s >= 85 and (best is None or s > best[0]):
                best = (s, i, i + k)
    return (best[1], best[2], best[0]) if best else None


def _value_after(words: list[dict], end: int, line_h: float) -> list[dict]:
    """Words after the label on the same line, stopping at a big gap (next
    column) or at the next 'Label:' on the same line."""
    out = []
    prev_x2 = words[end - 1]["b"][0] + words[end - 1]["b"][2] if end > 0 else None
    for w in words[end:]:
        x = w["b"][0]
        if prev_x2 is not None and out and x - prev_x2 > 4 * line_h:
            break
        if out and len(w["t"]) > 1 and w["t"].endswith(":") and not any(c.isdigit() for c in w["t"]):
            # 'ΔΟΥ:' starts the next label; drop the words of that label we already took
            while len(out) > 1 and out[-1]["t"][:1].isupper() and not any(c.isdigit() for c in out[-1]["t"]) \
                    and out[-1]["b"][0] - (out[-2]["b"][0] + out[-2]["b"][2]) > 0.8 * line_h:
                out.pop()
            break
        out.append(w)
        prev_x2 = x + w["b"][2]
    # drop a leading ':' / '-' token
    while out and out[0]["t"] in (":", "-", "–", "|"):
        out = out[1:]
    if out:
        out[0] = dict(out[0], t=out[0]["t"].lstrip(":|-– "))
        if not out[0]["t"]:
            out = out[1:]
    return out


def _bbox(words: list[dict]) -> list[int] | None:
    if not words:
        return None
    x = min(w["b"][0] for w in words)
    y = min(w["b"][1] for w in words)
    return [x, y, max(w["b"][0] + w["b"][2] for w in words) - x, max(w["b"][1] + w["b"][3] for w in words) - y]


def _line_below(units: list[Unit], u: Unit, anchor_box: list[int]) -> Unit | None:
    ax, ay, aw, ah = anchor_box
    best = None
    for v in units:
        if v.kind != "line" or v.page != u.page or v is u:
            continue
        x, y, w, h = v.bbox
        dy = y - (ay + ah)
        if 0 <= dy <= 2.5 * ah and x < ax + aw + 3 * ah and x + w > ax - ah:
            if best is None or dy < best[0]:
                best = (dy, v)
    return best[1] if best else None


def _candidates(units: list[Unit], anchor: str):
    """Yield (value_text, conf, page, bbox, match_score, layout_rank) for each
    place the anchor appears. layout_rank: 0 = same line / next cell, 1 = below."""
    cells = {(u.page, u.table, u.row, u.col): u for u in units if u.kind == "cell"}
    for u in units:
        if not u.text:
            continue
        if u.kind == "cell":
            whole = _anchor_score(u.text.rstrip(": "), anchor)
            if whole >= 85:
                right = None
                for dc in range(u.colspan, u.colspan + 3):
                    right = cells.get((u.page, u.table, u.row, u.col + dc))
                    if right and right.text:
                        break
                if right and right.text:
                    yield right.text, _conf(right.words), u.page, right.bbox, whole, 0
                    continue
                below = cells.get((u.page, u.table, (u.row or 0) + 1, u.col))
                if below and below.text:
                    yield below.text, _conf(below.words), u.page, below.bbox, whole, 1
                continue
        span = _find_anchor_in_words(u.words, anchor)
        if not span:
            continue
        s, e, score = span
        line_h = max((w["b"][3] for w in u.words), default=20)
        vw = _value_after(u.words, e, line_h)
        if vw:
            yield " ".join(w["t"] for w in vw), _conf(vw), u.page, _bbox(vw), score, 0
        elif u.kind == "line":
            below = _line_below(units, u, _bbox(u.words[s:e]))
            if below:
                yield below.text, _conf(below.words), u.page, below.bbox, score, 1


def _conf(words: list[dict]) -> float:
    return min((w["c"] for w in words), default=0.0)


_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(\.[\w-]+)+")
_PHONE = re.compile(r"(\+?30[\s-]?)?(\d[\s-]?){10}")
_IBAN = re.compile(r"GR\s?\d{2}(\s?[\dA-Z]{4}){5}\s?[\dA-Z]{3}", re.I)


def normalize(value: str, ftype: str) -> tuple[object, bool | None]:
    """Return (normalized value, valid?) for a raw OCR string."""
    v = value.strip()
    if ftype == "number":
        m = re.search(r"[-−]?\s?\d[\d.,\s]*", v)
        n = greek.parse_number(m.group(0).strip()) if m else None
        return (n if n is not None else v), n is not None
    if ftype == "date":
        d = greek.parse_date(v)
        return (d.isoformat() if d else v), d is not None
    if ftype in ("afm", "amka"):
        want = 9 if ftype == "afm" else 11
        m = re.search(r"(?<!\d)[\dOoΟοIlΙ](?:[\s.]?[\dOoΟοIlΙ]){%d}(?!\d)" % (want - 1), v)
        digits = greek.digits_only(m.group(0)) if m else greek.digits_only(v)
        ok = greek.valid_afm(digits) if ftype == "afm" else greek.valid_amka(digits)
        return digits, ok
    if ftype == "iban":
        m = _IBAN.search(v.replace("Ο", "0"))
        s = re.sub(r"\s", "", m.group(0)).upper() if m else v
        return s, greek.valid_iban_gr(s)
    if ftype == "email":
        m = _EMAIL.search(v)
        return (m.group(0) if m else v), m is not None
    if ftype == "phone":
        m = _PHONE.search(v)
        return (re.sub(r"[\s-]", "", m.group(0)) if m else v), m is not None
    return v, None


def extract_fields(doc: dict, template: dict | None) -> dict:
    if not template:
        return {}
    units = _units(doc)
    full_text = "\n".join(u.text for u in units)
    result = {}
    for f in template.get("fields", []):
        name, ftype = f["name"], f.get("type", "text")
        anchors = sorted([a for a in f.get("anchors", []) if a.strip()] or [name], key=len, reverse=True)
        regex = f.get("regex") or None
        cands = []
        for ai, anchor in enumerate(anchors):
            for order, (text, conf, page, bbox, score, rank) in enumerate(_candidates(units, anchor)):
                if regex:
                    m = re.search(regex, text)
                    if not m:
                        continue
                    text = m.group(1) if m.groups() else m.group(0)
                value, valid = normalize(text, ftype)
                cand = {"value": value, "text": text, "valid": valid, "page": page, "b": bbox, "conf": conf}
                # best: passes validation > exact label > same line/next cell > longer anchor > earlier
                key = (valid is not False, valid is True, score, -rank, -ai, -order)
                cands.append((key, cand))
        chosen = max(cands, key=lambda kc: kc[0])[1] if cands else None
        if chosen is None and regex:
            m = re.search(regex, full_text)
            if m:
                text = m.group(1) if m.groups() else m.group(0)
                value, valid = normalize(text, ftype)
                chosen = {"value": value, "text": text, "valid": valid, "page": None, "b": None, "conf": 0}
        result[name] = chosen or {"value": "", "text": "", "valid": None, "page": None, "b": None, "conf": 0}
    return result


def suggest_fields(doc: dict, limit: int = 40) -> list[dict]:
    """Guess 'label: value' pairs in a document, to bootstrap a template."""
    out, seen = [], set()

    def add(label, value):
        label = label.strip(" :|-")
        key = greek.fold_compact(label)
        if not key or key in seen or len(label) > 40 or not any(c.isalpha() for c in label):
            return
        seen.add(key)
        out.append({"name": label, "anchors": [label], "type": guess_type(value), "example": value.strip()})

    for p in doc["pages"]:
        for t in p["tables"]:
            if t["cols"] == 2 or t["cols"] == 3:
                rows: dict = {}
                for c in t["cells"]:
                    rows.setdefault(c["r"], []).append(c)
                for cells in rows.values():
                    cells.sort(key=lambda c: c["c"])
                    if len(cells) >= 2 and cells[0]["t"] and cells[1]["t"] and not any(ch.isdigit() for ch in cells[0]["t"]):
                        add(cells[0]["t"], cells[1]["t"])
        for ln in p["lines"]:
            for m in re.finditer(r"([^\d:|]{2,40}?):\s*([^:]+?)(?=\s{2,}|\s+[^\s:]{2,30}:|$)", ln["t"]):
                add(m.group(1), m.group(2))
    return out[:limit]


def guess_type(value: str) -> str:
    v = value.strip()
    if _EMAIL.search(v):
        return "email"
    d = greek.digits_only(v) if re.fullmatch(r"[\d\s.]+", v) else ""
    if len(d) == 9 and greek.valid_afm(d):
        return "afm"
    if len(d) == 11 and greek.valid_amka(d):
        return "amka"
    if greek.parse_date(v) and re.fullmatch(r"[\d/.\-\s]+", v):
        return "date"
    if re.fullmatch(r"[-−]?[\d.]+(,\d+)?\s*(€|%)?", v) and greek.parse_number(v) is not None:
        return "number"
    if re.fullmatch(r"(\+?30)?[\s\d-]{10,14}", v) and len(re.sub(r"\D", "", v)) in (10, 12):
        return "phone"
    if _IBAN.search(v):
        return "iban"
    return "text"
