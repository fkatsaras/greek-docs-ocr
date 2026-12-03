import datetime as dt

import pytest

from app.pipeline import greek
from app.pipeline.ocr import align_merge, choose_text


@pytest.mark.parametrize("raw,clean", [
    ("Αριθµός", "Αριθμός"),                 # micro sign -> mu
    ("αἰτηση", "αίτηση"),                   # breathing misread for tonos
    ("εἶναι", "είναι"),
    ("οἱ πωλήσεις", "οι πωλήσεις"),         # monosyllable: no accent
    ("Ἰωάννινα", "Ιωάννινα"),
    ("κλιματιστικώὠν", "κλιματιστικών"),    # ghost polytonic duplicate
    ("Αιτὠν/ούσα", "Αιτών/ούσα"),
    ("ΔΟΥ: ΚAΛAMAPIAΣ", "ΔΟΥ: ΚΑΛΑΜΑΡΙΑΣ"),  # Latin look-alikes inside Greek word
    ("Ελένn", "Ελένη"),
    ("πολυσ μας", "πολυς μας"),             # final sigma
    ("]ωάννινα", "Ιωάννινα"),
    ("ΑΙΑ", "Α/Α"),
    ("Email: d.konst@example.gr", "Email: d.konst@example.gr"),  # real Latin untouched
])
def test_clean_text(raw, clean):
    assert greek.clean_text(raw) == clean


def test_no_latin_left_in_greek_words():
    out = greek.clean_text("ΤΙΜΟΛΟΓΙΟ ΠAPOXHΣ")
    assert not greek.has_latin(out)


@pytest.mark.parametrize("s,v", [
    ("1.587,10", 1587.10), ("34,125", 34.125), ("1.279", 1279), ("-2,01", -2.01),
    ("24%", 24), ("€ 35,00", 35), ("3.5", 3.5), ("12.450,00", 12450), ("O,50", 0.5), ("abc", None),
])
def test_parse_number(s, v):
    assert greek.parse_number(s) == v


def test_parse_date():
    assert greek.parse_date("Ημερομηνία: 14/11/2026") == dt.date(2026, 11, 14)
    assert greek.parse_date("14 Νοεμβρίου 2026") == dt.date(2026, 11, 14)
    assert greek.parse_date("3.7.85") == dt.date(1985, 7, 3)
    assert greek.parse_date("31/02/2026") is None


def test_ids():
    assert greek.valid_afm("094019245") and greek.valid_afm("123456783")
    assert not greek.valid_afm("123456789")
    assert greek.valid_amka("03078512344") and not greek.valid_amka("03078512345")


def test_fold_matching():
    assert greek.fold_compact("Α.Φ.Μ.") == greek.fold_compact("AΦM") == "ΑΦΜ"
    assert greek.fold("Ημερομηνία") == "ΗΜΕΡΟΜΗΝΙΑ"


def test_two_pass_merge():
    # letters from the Greek pass, digits from the Greek+English pass
    assert align_merge("ΤΠΥ-Ο04Υ2", "TNY-0472") == "ΤΠΥ-0472"
    assert choose_text("ότι", 16, "OTL", 95)[0] == "ότι"
    assert choose_text("Πατρώνυμο", 34, "Natpwvupo", 64)[0] == "Πατρώνυμο"
    assert choose_text("Επιαϊ{", 3, "Email", 91)[0] == "Email"
    assert choose_text("ἱπίο(ιραρβ8αοροιος", 0, "info@papadopoulos.gr", 88)[0] == "info@papadopoulos.gr"
    assert choose_text("αι", 0, "&", 88)[0] == "&"
    assert choose_text("213,00", 91, "273,00", 96)[0] == "273,00"
