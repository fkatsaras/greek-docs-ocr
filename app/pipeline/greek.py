"""Greek-specific text cleanup, comparison and value parsing.

Everything here is pure string logic (no OCR), so it is cheap and testable.
"""
from __future__ import annotations

import datetime as dt
import re
import unicodedata

# --------------------------------------------------------------------------
# Character classes
# --------------------------------------------------------------------------

def is_greek_letter(ch: str) -> bool:
    o = ord(ch)
    return (0x0370 <= o <= 0x03FF or 0x1F00 <= o <= 0x1FFF) and ch.isalpha()


def is_latin_letter(ch: str) -> bool:
    return ch.isascii() and ch.isalpha()


def greek_ratio(s: str) -> float:
    letters = [c for c in s if c.isalpha()]
    if not letters:
        return 0.0
    return sum(is_greek_letter(c) for c in letters) / len(letters)


def has_latin(s: str) -> bool:
    return any(is_latin_letter(c) for c in s)


def has_greek(s: str) -> bool:
    return any(is_greek_letter(c) for c in s)


# --------------------------------------------------------------------------
# Character repairs
# --------------------------------------------------------------------------

# Look-alike characters Tesseract mixes up between scripts.
LATIN_TO_GREEK_UPPER = dict(zip("ABEHIKMNOPTXYZ", "ΑΒΕΗΙΚΜΝΟΡΤΧΥΖ"))
GREEK_TO_LATIN_UPPER = {v: k for k, v in LATIN_TO_GREEK_UPPER.items()}
LATIN_TO_GREEK_LOWER = dict(zip("aeiknoptuvwxy", "αεικηορτυνωχγ"))
GREEK_TO_LATIN_LOWER = {"ο": "o", "ν": "v", "ι": "i", "κ": "k", "ρ": "p", "χ": "x", "α": "a", "ε": "e", "υ": "u"}

# Single-character fixes that are always right in modern Greek documents.
CHAR_FIXES = {
    "µ": "μ",  # MICRO SIGN -> GREEK SMALL MU (very common Tesseract output)
    "ϕ": "φ",  # phi symbol
    "ϐ": "β",  # curled beta
    "ϱ": "ρ",  # rho symbol
    "ϲ": "ς",
    "·": "·",  # ano teleia
    ";": ";",  # Greek question mark -> plain semicolon (they look identical)
    "᾿": "'", "᾽": "'", "΄": "'", "’": "'", "‘": "'",
    "“": '"', "”": '"', "«": "«", "»": "»",
    "—": "-", "–": "-",
}

_ACCENT_MARKS = {"̀", "́", "͂", "̓", "̔", "̓", "̈́"}
_GREEK_VOWELS = set("αεηιουωΑΕΗΙΟΥΩ")


_STRESS = {"̀", "́", "͂", "̈́"}  # varia, oxia/tonos, perispomeni, dialytika-tonos
_BREATH = {"̓", "̔", "̓"}


def to_monotonic(word: str) -> str:
    """Per letter-run wrapper: 'Αιτὠν/ούσα' is two words for accent purposes."""
    if not any(0x1F00 <= ord(c) <= 0x1FFF for c in word):
        return word
    parts = re.split(r"(\W+)", word)
    return "".join(_to_monotonic_run(p) if p and p[0].isalpha() else p for p in parts)


def _to_monotonic_run(word: str) -> str:
    """Map polytonic characters in a word to modern (monotonic) Greek.

    The stock `ell` model sometimes outputs polytonic letters (ἰ, εἶ, ὠ, Ἰ)
    for ordinary text. In modern documents a stress mark (grave, circumflex)
    is a tonos. A breathing alone is usually a misread tonos on a lowercase
    letter ('αἰτηση' -> 'αίτηση') but is dropped on capitals ('Ἰωάννινα') and
    when the word already has a stress mark elsewhere ('ἐξόφληση').
    """
    if not any(0x1F00 <= ord(c) <= 0x1FFF for c in word):
        return word
    # 'κλιματιστικώὠν', 'ἠή': a polytonic copy of a neighbouring vowel is a ghost
    chars = list(word)
    i = 0
    while i < len(chars) - 1:
        a, b = chars[i], chars[i + 1]
        poly_a, poly_b = 0x1F00 <= ord(a) <= 0x1FFF, 0x1F00 <= ord(b) <= 0x1FFF
        if (poly_a or poly_b) and _strip(a).lower() == _strip(b).lower() and _strip(a) in _GREEK_VOWELS:
            chars.pop(i if poly_a else i + 1)
            continue
        i += 1
    word = "".join(chars)
    decomposed = [unicodedata.normalize("NFD", ch) for ch in word]
    has_stress = any(set(d[1:]) & _STRESS for d in decomposed)
    out = []
    breath_at = None
    for ch, d in zip(word, decomposed):
        if not (0x1F00 <= ord(ch) <= 0x1FFF):
            out.append(ch)
            continue
        base, marks = d[0], set(d[1:])
        new = base
        if base in _GREEK_VOWELS:
            if "̈" in marks:
                new += "̈"
            if marks & _STRESS:
                new += "́"
            elif marks & _BREATH and base.islower() and not has_stress:
                breath_at = len(out)
        out.append(unicodedata.normalize("NFC", new))
    if _syllables("".join(out)) <= 1 and "".join(_strip(c) for c in out).lower() not in ("η", "που", "πως"):
        return "".join(_strip(c) if c.lower() != "ϊ" else c for c in out)  # 'τὰ' -> 'τα'
    if breath_at is not None:
        # a lone breathing is usually a misread tonos ('αἰτηση' -> 'αίτηση'), but not on
        # words that take no accent ('οἱ' -> 'οι'); let the dictionary decide.
        with_tonos = out.copy()
        with_tonos[breath_at] = unicodedata.normalize("NFC", out[breath_at] + "́")
        a, b = "".join(with_tonos), "".join(out)
        from .lexicon import is_exact_greek_word

        if _syllables(b) <= 1 and b.lower() not in ("η", "που", "πως"):
            return b  # monosyllables take no accent ('οι', 'τα')
        if is_exact_greek_word(b) and not is_exact_greek_word(a):
            return b
        return a
    return "".join(out)


def _syllables(word: str) -> int:
    w = "".join(_strip(c).lower() for c in word if c.isalpha())
    w = re.sub(r"(αι|ει|οι|ου|υι|αυ|ευ)", "α", w)
    return len(re.findall(r"[αεηιουω]", w))


def _strip(ch: str) -> str:
    return unicodedata.normalize("NFD", ch)[0]


# Whole-word fixes for frequent Greek abbreviations that OCR mangles.
WORD_FIXES = {"ΑΙΑ": "Α/Α", "Α|Α": "Α/Α", "Α1Α": "Α/Α", "Α/Α.": "Α/Α", "ΟΙΗ": "Ο/Η", "Ο|Η": "Ο/Η"}


def fix_final_sigma(word: str) -> str:
    """σ at the end of a Greek word -> ς, and ς inside a word -> σ."""
    if "σ" not in word and "ς" not in word:
        return word
    chars = list(word)
    for i, ch in enumerate(chars):
        if ch not in "σς":
            continue
        nxt = chars[i + 1] if i + 1 < len(chars) else ""
        prev = chars[i - 1] if i > 0 else ""
        at_end = not (nxt.isalpha())
        if ch == "σ" and at_end and prev.islower() and is_greek_letter(prev):
            chars[i] = "ς"
        elif ch == "ς" and not at_end:
            chars[i] = "σ"
    return "".join(chars)


_AMBIG_LATIN = set(LATIN_TO_GREEK_UPPER) | set(LATIN_TO_GREEK_LOWER)
_AMBIG_GREEK = set(GREEK_TO_LATIN_UPPER) | set(GREEK_TO_LATIN_LOWER)


def _to_greek(word: str) -> str:
    return "".join(LATIN_TO_GREEK_UPPER.get(c) or LATIN_TO_GREEK_LOWER.get(c) or c for c in word)


def _to_latin(word: str) -> str:
    return "".join(GREEK_TO_LATIN_UPPER.get(c) or GREEK_TO_LATIN_LOWER.get(c) or c for c in word)


def line_script_ratio(line: str) -> float | None:
    """Share of Greek among letters that exist in only one script (Λ, Σ, Δ / D, F, S...).

    None when the line has no such letters (it could be either script)."""
    g = sum(1 for c in line if is_greek_letter(c) and c not in _AMBIG_GREEK)
    lat = sum(1 for c in line if is_latin_letter(c) and c not in _AMBIG_LATIN)
    if g + lat == 0:
        return None
    return g / (g + lat)


def fix_homoglyphs(word: str, line_greek_ratio: float | None = None) -> str:
    """Make a word single-script when it mixes look-alike Greek/Latin letters.

    The decision uses letters that exist in only one script: 'ΚAΛAMAPIAΣ'
    contains Λ and Σ (only Greek) and no Latin-only letter, so it is Greek.
    A word made only of look-alikes ('KAI') follows the line's script.
    """
    g = sum(is_greek_letter(c) for c in word)
    lat = sum(is_latin_letter(c) for c in word)
    if not lat:
        return word
    g_only = sum(1 for c in word if is_greek_letter(c) and c not in _AMBIG_GREEK)
    l_only = sum(1 for c in word if is_latin_letter(c) and c not in _AMBIG_LATIN)
    if g and lat:
        if g_only and not l_only:
            return _to_greek(word)
        if l_only and not g_only:
            return _to_latin(word)
        if g_only and l_only:
            return _to_greek(word) if g_only >= l_only else _to_latin(word)
        # only look-alikes on both sides: follow the line, else the majority
        if line_greek_ratio is not None:
            return _to_greek(word) if line_greek_ratio >= 0.5 else _to_latin(word)
        return _to_greek(word) if g >= lat else _to_latin(word)
    if line_greek_ratio is not None and line_greek_ratio >= 0.6:
        letters = [c for c in word if c.isalpha()]
        if letters and all(c in LATIN_TO_GREEK_UPPER for c in letters) and len(letters) >= 2:
            return "".join(LATIN_TO_GREEK_UPPER.get(c, c) for c in word)
    return word


def clean_word(word: str, line_greek_ratio: float | None = None) -> str:
    w = "".join(CHAR_FIXES.get(c, c) for c in word)
    w = to_monotonic(w)
    w = fix_homoglyphs(w, line_greek_ratio)
    if has_greek(w):
        w = fix_final_sigma(w)
        # ']ωάννινα' / '|διος': a bracket or bar before lowercase Greek is a capital Ι
        w = re.sub(r"^[\]\[|](?=[α-ωάέήίόύώϊϋΐΰ]{2,})", "Ι", w)
    return WORD_FIXES.get(w, w)


def clean_text(text: str) -> str:
    """Clean a whole line/paragraph of OCR text word by word."""
    lines = []
    for line in text.split("\n"):
        ratio = line_script_ratio(line)
        lines.append(" ".join(clean_word(w, ratio) for w in line.split(" ")))
    return "\n".join(lines)


# --------------------------------------------------------------------------
# Matching helpers (accent/case-insensitive, script-insensitive)
# --------------------------------------------------------------------------

def fold(s: str) -> str:
    """Uppercase, strip accents, map Latin look-alikes to Greek, squeeze spaces."""
    s = "".join(CHAR_FIXES.get(c, c) for c in s)
    s = unicodedata.normalize("NFD", s)
    s = "".join(c for c in s if unicodedata.category(c) != "Mn")
    s = s.upper()
    s = "".join(LATIN_TO_GREEK_UPPER.get(c, c) for c in s)
    return re.sub(r"\s+", " ", s).strip()


def fold_compact(s: str) -> str:
    """fold() without spaces and punctuation: 'Α.Φ.Μ.' == 'ΑΦΜ'."""
    return re.sub(r"[\W_]+", "", fold(s))


# --------------------------------------------------------------------------
# Values
# --------------------------------------------------------------------------

_NUM_RE = re.compile(r"[-−+]?\s?(?:\d{1,3}(?:[.\s]\d{3})+|\d+)(?:,\d+)?|[-−+]?\d+(?:\.\d+)?")


def parse_number(s: str) -> float | None:
    """Parse a number written the Greek way: 1.234,56  /  -2,01  /  24%  /  € 35,00."""
    if s is None:
        return None
    t = s.strip().replace("€", "").replace("%", "").replace("EUR", "").replace(" ", " ").strip()
    t = t.replace("−", "-")
    # common OCR digit confusions inside a numeric token
    if re.fullmatch(r"[-+]?[\dOoΟοIlΙ.,\s]+", t) and re.search(r"\d", t):
        t = t.translate(str.maketrans({"O": "0", "o": "0", "Ο": "0", "ο": "0", "I": "1", "l": "1", "Ι": "1"}))
    if not re.fullmatch(r"[-+]?\s?[\d.,\s]+", t) or not re.search(r"\d", t):
        return None
    neg = t.startswith("-")
    t = t.lstrip("+-").replace(" ", "")
    if "," in t and "." in t:
        if t.rfind(",") > t.rfind("."):
            t = t.replace(".", "").replace(",", ".")  # 1.234,56
        else:
            t = t.replace(",", "")  # 1,234.56 (English style)
    elif "," in t:
        if t.count(",") > 1:
            return None
        t = t.replace(",", ".")  # 34,125 -> decimal comma
    elif "." in t:
        parts = t.split(".")
        if len(parts) > 2 or (len(parts) == 2 and len(parts[1]) == 3 and len(parts[0]) <= 3 and parts[0] != "0"):
            if all(len(p) == 3 for p in parts[1:]):
                t = t.replace(".", "")  # 1.279 -> thousands separator
    try:
        v = float(t)
    except ValueError:
        return None
    return -v if neg else v


GREEK_MONTHS = {
    "ΙΑΝΟΥΑΡ": 1, "ΦΕΒΡΟΥΑΡ": 2, "ΜΑΡΤ": 3, "ΑΠΡΙΛ": 4, "ΜΑΙ": 5, "ΜΑΗ": 5, "ΙΟΥΝ": 6,
    "ΙΟΥΛ": 7, "ΑΥΓΟΥΣΤ": 8, "ΣΕΠΤΕΜΒΡ": 9, "ΟΚΤΩΒΡ": 10, "ΝΟΕΜΒΡ": 11, "ΔΕΚΕΜΒΡ": 12,
}
_DATE_RE = re.compile(r"(\d{1,2})\s*[/.\-]\s*(\d{1,2})\s*[/.\-]\s*(\d{2,4})")
_DATE_TEXT_RE = re.compile(r"(\d{1,2})\s+([^\d\s]+)\s+(\d{4})")


def parse_date(s: str) -> dt.date | None:
    """dd/mm/yyyy, d.m.yy, dd-mm-yyyy or '14 Νοεμβρίου 2026'. Day comes first (Greek order)."""
    if not s:
        return None
    m = _DATE_RE.search(s)
    if m:
        d, mo, y = (int(x) for x in m.groups())
        if y < 100:
            y += 2000 if y < 50 else 1900
        try:
            return dt.date(y, mo, d)
        except ValueError:
            return None
    m = _DATE_TEXT_RE.search(s)
    if m:
        name = fold(m.group(2))
        for stem, mo in GREEK_MONTHS.items():
            if name.startswith(stem):
                try:
                    return dt.date(int(m.group(3)), mo, int(m.group(1)))
                except ValueError:
                    return None
    return None


def digits_only(s: str) -> str:
    t = s.translate(str.maketrans({"O": "0", "o": "0", "Ο": "0", "ο": "0", "I": "1", "l": "1", "Ι": "1"}))
    return re.sub(r"\D", "", t)


def valid_afm(afm: str) -> bool:
    """Greek tax number (ΑΦΜ) check digit."""
    if not re.fullmatch(r"\d{9}", afm) or afm == "000000000":
        return False
    total = sum(int(afm[i]) * 2 ** (8 - i) for i in range(8))
    return total % 11 % 10 == int(afm[8])


def valid_amka(amka: str) -> bool:
    """Greek social security number (ΑΜΚΑ): 11 digits, Luhn check, starts with a ddmmyy date."""
    if not re.fullmatch(r"\d{11}", amka):
        return False
    total = 0
    for i, ch in enumerate(reversed(amka)):
        n = int(ch)
        if i % 2 == 1:
            n *= 2
            if n > 9:
                n -= 9
        total += n
    if total % 10:
        return False
    d, m = int(amka[0:2]), int(amka[2:4])
    return 1 <= d <= 31 and 1 <= m <= 12


def valid_iban_gr(iban: str) -> bool:
    s = re.sub(r"\s", "", iban).upper()
    if not re.fullmatch(r"GR\d{25}", s):
        return False
    r = s[4:] + s[:4]
    num = "".join(str(int(c, 36)) for c in r)
    return int(num) % 97 == 1
