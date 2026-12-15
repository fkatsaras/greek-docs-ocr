"""Tesseract OCR with a two-pass Greek strategy.

Why two passes?  The stock Greek model (`ell`) has no Latin letters and no
`& % @ €`, and occasionally reads 7 as Υ/Τ.  Greek+English (`ell+eng`) gets
digits, symbols and e-mails right but sometimes reads Greek words as Latin
look-alikes ("OTL" for "ότι", "TNY" for "ΤΠΥ").  We run both and decide word
by word, merging character by character when both read the same number of
characters (e.g. "TNY-0472" + "ΤΠΥ-04Υ2" -> "ΤΠΥ-0472").
"""
from __future__ import annotations

import os
import re
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

import numpy as np
import pytesseract

from . import greek

# We run several Tesseract processes in parallel ourselves; stop each one from
# also spawning a thread per core (that makes everything slower).
os.environ.setdefault("OMP_THREAD_LIMIT", "1")

GREEK_LANG = os.environ.get("OCR_GREEK_LANG", "ell")
MIXED_LANG = os.environ.get("OCR_MIXED_LANG", "ell+eng")
TESSDATA_DIR = os.environ.get("TESSDATA_DIR")  # optional: e.g. a tessdata_best folder
if os.environ.get("TESSERACT_CMD"):
    pytesseract.pytesseract.tesseract_cmd = os.environ["TESSERACT_CMD"]
elif os.name == "nt":  # default location of the Windows installer
    for _p in (
        r"C:\Program Files\Tesseract-OCR\tesseract.exe",
        r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe",
        os.path.expandvars(r"%LOCALAPPDATA%\Programs\Tesseract-OCR\tesseract.exe"),  # "just for me" install
    ):
        if os.path.exists(_p):
            pytesseract.pytesseract.tesseract_cmd = _p
            break


@dataclass
class Word:
    text: str
    conf: float
    x: int
    y: int
    w: int
    h: int
    block: int = 0
    par: int = 0
    line: int = 0
    source: str = ""  # which pass produced the text: A (ell), B (ell+eng), M (merged)
    agree: bool = False  # both passes read the same characters

    @property
    def x2(self) -> int:
        return self.x + self.w

    @property
    def y2(self) -> int:
        return self.y + self.h

    @property
    def cx(self) -> float:
        return self.x + self.w / 2

    @property
    def cy(self) -> float:
        return self.y + self.h / 2

    def to_dict(self) -> dict:
        return {"t": self.text, "c": round(self.conf, 1), "b": [self.x, self.y, self.w, self.h]}


@dataclass
class Line:
    words: list[Word] = field(default_factory=list)

    @property
    def text(self) -> str:
        return " ".join(w.text for w in self.words)

    @property
    def bbox(self) -> list[int]:
        x = min(w.x for w in self.words)
        y = min(w.y for w in self.words)
        return [x, y, max(w.x2 for w in self.words) - x, max(w.y2 for w in self.words) - y]

    @property
    def conf(self) -> float:
        return min((w.conf for w in self.words), default=0.0)


def _config(psm: int) -> str:
    cfg = f"--oem 1 --psm {psm} --dpi 300 -c preserve_interword_spaces=1"
    if TESSDATA_DIR:
        cfg = f'--tessdata-dir "{TESSDATA_DIR}" ' + cfg
    return cfg


def tesseract_words(img: np.ndarray, lang: str, psm: int = 3) -> list[Word]:
    d = pytesseract.image_to_data(img, lang=lang, config=_config(psm), output_type=pytesseract.Output.DICT)
    words = []
    for i, text in enumerate(d["text"]):
        text = (text or "").strip()
        conf = float(d["conf"][i])
        if not text or conf < 0:
            continue
        words.append(Word(text, conf, d["left"][i], d["top"][i], d["width"][i], d["height"][i],
                          d["block_num"][i], d["par_num"][i], d["line_num"][i]))
    return words


# --------------------------------------------------------------------------
# Merging the two passes
# --------------------------------------------------------------------------

# e-mail / web address / dotted Latin identifier (part of an e-mail split in two: 'd.konst')
_LATIN_TOKEN = re.compile(r"@|https?:|www\.|\.(gr|com|eu|org|net|info|io)\b|[a-z]\.[a-z]{2,}", re.I)


def _overlap(a: Word, b: Word) -> float:
    ix = max(0, min(a.x2, b.x2) - max(a.x, b.x))
    iy = max(0, min(a.y2, b.y2) - max(a.y, b.y))
    inter = ix * iy
    small = min(a.w * a.h, b.w * b.h) or 1
    return inter / small


LATIN_ALLOW = {
    "email", "e-mail", "mail", "fax", "tel", "web", "url", "www", "iban", "bic", "swift", "vat",
    "ltd", "inc", "plc", "gmbh", "llc", "sa", "s.a", "no", "nr", "id", "pdf", "ok", "cc", "bcc",
    "ceo", "cfo", "gr", "eu", "usd", "eur", "kg", "km", "cm", "mm", "ml", "gb", "mb",
}
ENGLISH_PLAUSIBLE = -3.0  # letter-trigram score above which a Latin reading looks like real English


def _fold_char(c: str) -> str:
    import unicodedata

    base = unicodedata.normalize("NFD", c)[0].upper()
    return greek.LATIN_TO_GREEK_UPPER.get(base, base)


def align_merge(a: str, b: str) -> str:
    """Merge Greek-pass text `a` with mixed-pass text `b` character by character.

    Letters come from `a` (Greek model), digits and symbols from `b`.
    'ΤΠΥ-Ο04Υ2' + 'TNY-0472' -> 'ΤΠΥ-0472'
    """
    from difflib import SequenceMatcher

    fa = "".join(_fold_char(c) for c in a)
    fb = "".join(_fold_char(c) for c in b)
    out = []
    for tag, i1, i2, j1, j2 in SequenceMatcher(None, fa, fb, autojunk=False).get_opcodes():
        sa, sb = a[i1:i2], b[j1:j2]
        if tag == "equal":
            out.append("".join(cb if cb.isdigit() else ca for ca, cb in zip(sa, sb)))
        elif tag == "replace":
            if any(c.isdigit() for c in sb) and all(not c.isalpha() for c in sb):
                out.append(sb)
            elif any(greek.is_greek_letter(c) for c in sa):
                out.append(sa)
            elif all(not c.isalnum() for c in sb) and all(not c.isalnum() for c in sa):
                out.append(sb)
            else:
                out.append(sa)
        elif tag == "delete":  # only in a
            near_digit = (j1 > 0 and b[j1 - 1].isdigit()) or (j1 < len(b) and b[j1].isdigit())
            if near_digit and all(c in "ΟοOΙι0123456789" for c in sa):
                continue  # spurious letter inside a number
            out.append(sa)
        elif tag == "insert":  # only in b
            if all(not c.isalpha() for c in sb):
                out.append(sb)
    return "".join(out)


def choose_text(a: str, ca: float, b: str, cb: float) -> tuple[str, float, str]:
    """Pick between Greek-only reading `a` and Greek+English reading `b`.

    Returns (text, confidence, source) with source A, B or M (merged).
    """
    from . import lexicon

    if not greek.has_latin(b):
        return b, cb, "B"  # same script; the mixed pass reads digits/symbols better
    if _LATIN_TOKEN.search(b):
        return b, cb, "B"  # e-mail / web address
    if b.lower().strip(".,:;()") in LATIN_ALLOW:
        return b, cb, "B"
    if greek.greek_ratio(a) < 0.5:
        return b, cb, "B"
    a_known = all(lexicon.is_greek_word(w) for w in a.split() if any(c.isalpha() for c in w))
    if not a_known:
        eng = lexicon.english_lm().score(b)
        # a real Latin word ("Information") that the Greek model turned into garbage
        if eng >= ENGLISH_PLAUSIBLE and (cb - ca >= 25 or eng > lexicon.greek_lm().score(a)):
            return b, cb, "B"
    merged = align_merge(a, b)
    conf = max(ca, cb) if a_known else ca
    return merged, conf, "M" if merged != a else "A"


def merge_passes(A: list[Word], B: list[Word]) -> list[Word]:
    """Combine the two readings of the same image; B provides layout."""
    parent = {}

    def find(k):
        while parent.setdefault(k, k) != k:
            parent[k] = parent[parent[k]]
            k = parent[k]
        return k

    for j, bw in enumerate(B):
        find(("B", j))
        for i, aw in enumerate(A):
            if _overlap(aw, bw) > 0.5:
                parent[find(("A", i))] = find(("B", j))

    groups: dict = {}
    for j in range(len(B)):
        groups.setdefault(find(("B", j)), {"A": [], "B": []})["B"].append(B[j])
    for i in range(len(A)):
        r = find(("A", i))
        if r in groups:
            groups[r]["A"].append(A[i])

    out: list[Word] = []
    for g in groups.values():
        bs = sorted(g["B"], key=lambda w: w.x)
        as_ = sorted(g["A"], key=lambda w: w.x)
        if not as_:
            for w in bs:
                w.source = "B"
            out.extend(bs)
            continue
        ta, tb = " ".join(w.text for w in as_), " ".join(w.text for w in bs)
        ca, cb = min(w.conf for w in as_), min(w.conf for w in bs)
        agree = "".join(_fold_char(c) for c in ta) == "".join(_fold_char(c) for c in tb)
        text, conf, src = choose_text(ta, ca, tb, cb)
        if src == "B":
            for w in bs:
                w.source, w.agree = "B", agree and len(bs) == len(as_)
            out.extend(bs)
            continue
        ref = bs[0]
        parts = text.split()
        if len(parts) == 1 and len(bs) > 1:
            from . import lexicon

            parts = lexicon.split_into_words(parts[0], len(bs)) or parts  # 'μετον' -> 'με', 'τον'
        if len(parts) == len(bs):
            boxes = bs
        elif len(parts) == len(as_):
            boxes = as_
        else:
            x, y = min(w.x for w in bs), min(w.y for w in bs)
            boxes = [Word("", 0, x, y, max(w.x2 for w in bs) - x, max(w.y2 for w in bs) - y)]
            parts = [text]
        for t, bw in zip(parts, boxes):
            out.append(Word(t, conf, bw.x, bw.y, bw.w, bw.h, ref.block, ref.par, ref.line, src, agree))
    out.sort(key=lambda w: (w.block, w.par, w.line, w.x))
    return out


_POOL = ThreadPoolExecutor(max_workers=max(2, (os.cpu_count() or 2)))


def ocr_words(img: np.ndarray, psm: int = 3) -> list[Word]:
    """Two-pass OCR + Greek cleanup. Returns words in reading order."""
    fa = _POOL.submit(tesseract_words, img, GREEK_LANG, psm)
    fb = _POOL.submit(tesseract_words, img, MIXED_LANG, psm)
    A, B = fa.result(), fb.result()
    words = merge_passes(A, B)
    clean_words(words)
    calibrate(words)
    return words


def calibrate(words: list[Word]) -> None:
    """Make confidences useful for review.

    Tesseract's scores for Greek are low even for perfectly read words, which
    would flag too much. A word is trusted when it is a real dictionary word
    (or e-mail / known Latin token), and numbers are flagged when the two
    passes read different digits."""
    from . import lexicon

    for w in words:
        core = w.text.strip(".,:;()[]«»\"'!?·")
        if not core:
            continue
        if any(c.isdigit() for c in core):
            digits_a = w.agree
            if not digits_a and w.source in ("M", "A"):
                w.conf = min(w.conf, 70.0)  # passes disagreed about this number
            continue
        known = (lexicon.is_exact_greek_word(core) or core.lower() in LATIN_ALLOW
                 or bool(_LATIN_TOKEN.search(core)))
        if known:
            w.conf = max(w.conf, 93.0 if w.agree else 88.0)
        elif all(lexicon.is_exact_greek_word(p) for p in re.split(r"[/\-]", core) if p):
            w.conf = max(w.conf, 88.0)  # 'Αιτών/ούσα'
    return None


def clean_words(words: list[Word]) -> None:
    for line in group_lines(words):
        ratio = greek.line_script_ratio(line.text)
        for w in line.words:
            w.text = greek.clean_word(w.text, ratio)
        _join_emails(line, words)


def _join_emails(line: Line, words: list[Word]) -> None:
    """E-mail addresses never contain spaces: 'd.konst @example.gr' -> one word."""
    ws = line.words
    i = 0
    while i < len(ws) - 1:
        a, b = ws[i], ws[i + 1]
        if (b.text.startswith("@") or a.text.endswith("@") or ("@" in a.text and b.text.startswith("."))) \
                and b.x - a.x2 < 2 * max(a.h, b.h):
            a.text += b.text
            a.conf = min(a.conf, b.conf)
            nx2, ny2 = max(a.x2, b.x2), max(a.y2, b.y2)
            a.x, a.y = min(a.x, b.x), min(a.y, b.y)
            a.w, a.h = nx2 - a.x, ny2 - a.y
            words.remove(b)
            ws.pop(i + 1)
        else:
            i += 1


def group_lines(words: list[Word]) -> list[Line]:
    lines: dict = {}
    for w in words:
        lines.setdefault((w.block, w.par, w.line), Line()).words.append(w)
    result = list(lines.values())
    for ln in result:
        ln.words.sort(key=lambda w: w.x)
    return result
