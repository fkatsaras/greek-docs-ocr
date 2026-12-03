"""Word lists and tiny letter-trigram language models for Greek and English.

The word lists were extracted from Tesseract's own `ell` and `eng` models
(Apache-2.0, https://github.com/tesseract-ocr/tessdata) with dawg2wordlist.

They let us answer "is this reading a real Greek word?" and "does this look
more like Greek or like English?" when the two OCR passes disagree.
"""
from __future__ import annotations

import gzip
import math
import unicodedata
from collections import Counter
from functools import lru_cache
from pathlib import Path

DATA = Path(__file__).parent / "data"


def _strip_accents_lower(s: str) -> str:
    s = unicodedata.normalize("NFD", s.lower())
    return "".join(c for c in s if unicodedata.category(c) != "Mn").replace("ς", "σ")


def _letters(s: str) -> str:
    return "".join(c for c in _strip_accents_lower(s) if c.isalpha())


@lru_cache(maxsize=None)
def _words(name: str) -> tuple[str, ...]:
    with gzip.open(DATA / f"{name}_words.txt.gz", "rt", encoding="utf-8") as f:
        return tuple(w.strip() for w in f if w.strip())


@lru_cache(maxsize=None)
def greek_words() -> frozenset[str]:
    """Accent/case-folded Greek lexicon."""
    return frozenset(_letters(w) for w in _words("ell"))


@lru_cache(maxsize=None)
def greek_words_exact() -> frozenset[str]:
    """Lowercase Greek lexicon with accents kept."""
    return frozenset(unicodedata.normalize("NFC", w.lower()) for w in _words("ell"))


def is_exact_greek_word(word: str) -> bool:
    w = "".join(c for c in unicodedata.normalize("NFC", word.lower()) if c.isalpha())
    return len(w) > 0 and w in greek_words_exact()


def is_greek_word(word: str) -> bool:
    w = _letters(word)
    return len(w) > 0 and w in greek_words()


class TrigramLM:
    def __init__(self, words, alphabet: set[str]):
        self.tri: Counter = Counter()
        self.bi: Counter = Counter()
        for w in words:
            w = _letters(w)
            if not w or any(c not in alphabet for c in w):
                continue
            p = "^^" + w + "$"
            for i in range(len(p) - 2):
                self.tri[p[i:i + 3]] += 1
                self.bi[p[i:i + 2]] += 1
        self.v = len(alphabet) + 1

    def score(self, word: str) -> float:
        """Mean log-probability per letter (higher = more plausible)."""
        w = _letters(word)
        if not w:
            return -99.0
        p = "^^" + w + "$"
        total = 0.0
        for i in range(len(p) - 2):
            total += math.log((self.tri[p[i:i + 3]] + 0.1) / (self.bi[p[i:i + 2]] + 0.1 * self.v))
        return total / (len(p) - 2)


_GREEK_ALPHA = set("αβγδεζηθικλμνξοπρστυφχψω")
_LATIN_ALPHA = set("abcdefghijklmnopqrstuvwxyz")


@lru_cache(maxsize=None)
def greek_lm() -> TrigramLM:
    return TrigramLM(_words("ell"), _GREEK_ALPHA)


@lru_cache(maxsize=None)
def english_lm() -> TrigramLM:
    return TrigramLM(_words("eng"), _LATIN_ALPHA)


def warm_up() -> None:
    greek_words(), greek_words_exact(), greek_lm(), english_lm()


def split_into_words(text: str, parts: int) -> list[str] | None:
    """Split a run-together Greek word into `parts` lexicon words ('μετον' -> 'με', 'τον')."""
    if parts != 2 or len(text) < 3:
        return None
    best = None
    for i in range(1, len(text)):
        a, b = text[:i], text[i:]
        if is_greek_word(a) and is_greek_word(b):
            score = min(len(a), len(b))
            if best is None or score > best[0]:
                best = (score, [a, b])
    return best[1] if best else None
