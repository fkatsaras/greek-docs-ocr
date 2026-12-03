"""Loading files into page images and cleaning them up before OCR."""
from __future__ import annotations

import io
import logging
from dataclasses import dataclass, field
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageOps, ImageSequence

log = logging.getLogger(__name__)

try:  # iPhone photos
    from pillow_heif import register_heif_opener

    register_heif_opener()
except Exception:  # pragma: no cover - optional
    pass

PDF_DPI = 300
TARGET_TEXT_HEIGHT = 24.0  # median connected-component height (px) we rescale towards


# --------------------------------------------------------------------------
# Loading
# --------------------------------------------------------------------------

def _pil_to_bgr(im: Image.Image) -> np.ndarray:
    im = ImageOps.exif_transpose(im)
    if im.mode not in ("RGB", "L"):
        im = im.convert("RGB")
    arr = np.array(im)
    if arr.ndim == 2:
        return cv2.cvtColor(arr, cv2.COLOR_GRAY2BGR)
    return cv2.cvtColor(arr, cv2.COLOR_RGB2BGR)


def load_pages(path: str | Path) -> list[np.ndarray]:
    """Return BGR page images for an image, multi-page TIFF or PDF."""
    path = Path(path)
    data = path.read_bytes()
    if data[:5] == b"%PDF-" or path.suffix.lower() == ".pdf":
        import pypdfium2 as pdfium

        pdf = pdfium.PdfDocument(data)
        pages = []
        for i in range(len(pdf)):
            bitmap = pdf[i].render(scale=PDF_DPI / 72, grayscale=False)
            pages.append(cv2.cvtColor(np.array(bitmap.to_pil().convert("RGB")), cv2.COLOR_RGB2BGR))
        pdf.close()
        return pages
    im = Image.open(io.BytesIO(data))
    frames = [f.copy() for f in ImageSequence.Iterator(im)] if getattr(im, "n_frames", 1) > 1 else [im]
    return [_pil_to_bgr(f) for f in frames]


# --------------------------------------------------------------------------
# Page detection (phone photos)
# --------------------------------------------------------------------------

def _order_quad(pts: np.ndarray) -> np.ndarray:
    pts = pts.reshape(4, 2).astype(np.float32)
    s = pts.sum(axis=1)
    d = np.diff(pts, axis=1).ravel()
    return np.array([pts[np.argmin(s)], pts[np.argmin(d)], pts[np.argmax(s)], pts[np.argmax(d)]], np.float32)


def find_page_quad(img: np.ndarray) -> np.ndarray | None:
    """Find the four corners of a sheet of paper in a photo (None for scans)."""
    h, w = img.shape[:2]
    scale = 1000 / max(h, w)
    small = cv2.resize(img, (int(w * scale), int(h * scale)), interpolation=cv2.INTER_AREA)
    sh, sw = small.shape[:2]
    area_img = sh * sw
    gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
    gray = cv2.GaussianBlur(gray, (5, 5), 0)

    candidates = []
    # 1) bright paper against a darker background
    _, th = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    th = cv2.morphologyEx(th, cv2.MORPH_CLOSE, np.ones((15, 15), np.uint8))
    # 2) edges
    edges = cv2.Canny(gray, 40, 120)
    edges = cv2.dilate(edges, np.ones((5, 5), np.uint8))
    for mask in (th, edges):
        cnts, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        for c in sorted(cnts, key=cv2.contourArea, reverse=True)[:5]:
            hull = cv2.convexHull(c)
            peri = cv2.arcLength(hull, True)
            for eps in (0.02, 0.03, 0.05):
                approx = cv2.approxPolyDP(hull, eps * peri, True)
                if len(approx) == 4:
                    a = cv2.contourArea(approx)
                    if 0.2 * area_img < a < 0.97 * area_img:
                        candidates.append((a, approx))
                    break
    # The page must be brighter than what surrounds it. This rejects big
    # tables/boxes on a scanned page (white paper on both sides of the edge).
    def is_paper(approx) -> bool:
        inside = np.zeros_like(gray)
        cv2.fillPoly(inside, [approx.reshape(-1, 2)], 255)
        ring = cv2.dilate(inside, np.ones((31, 31), np.uint8)) & ~inside
        if ring.sum() == 0:
            return False
        inner = cv2.erode(inside, np.ones((31, 31), np.uint8))
        return float(gray[inner > 0].mean()) - float(gray[ring > 0].mean()) > 25

    candidates = [c for c in candidates if is_paper(c[1])]
    if not candidates:
        return None
    _, best = max(candidates, key=lambda t: t[0])
    quad = _order_quad(best) / scale
    # a quad that hugs the image border is a scan, not a photo
    margin = 0.015 * max(h, w)
    if all(min(x, w - x) < margin or min(y, h - y) < margin for x, y in quad):
        return None
    return quad


def warp_quad(img: np.ndarray, quad: np.ndarray) -> np.ndarray:
    tl, tr, br, bl = quad
    width = int(max(np.linalg.norm(tr - tl), np.linalg.norm(br - bl)))
    height = int(max(np.linalg.norm(bl - tl), np.linalg.norm(br - tr)))
    dst = np.array([[0, 0], [width - 1, 0], [width - 1, height - 1], [0, height - 1]], np.float32)
    m = cv2.getPerspectiveTransform(quad.astype(np.float32), dst)
    out = cv2.warpPerspective(img, m, (width, height), flags=cv2.INTER_CUBIC, borderValue=(255, 255, 255))
    # trim a thin margin so no strip of desk/background survives along the edges
    mx, my = max(4, int(width * 0.008)), max(4, int(height * 0.008))
    return out[my:height - my, mx:width - mx]


# --------------------------------------------------------------------------
# Cleanup
# --------------------------------------------------------------------------

def normalize_illumination(gray: np.ndarray) -> np.ndarray:
    """Flatten shadows / uneven light: divide by an estimate of the paper colour."""
    k = max(15, (min(gray.shape) // 60) | 1)
    bg = cv2.morphologyEx(gray, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_RECT, (k, k)))
    bg = cv2.medianBlur(bg, 21)
    norm = cv2.divide(gray, bg, scale=255)
    # stretch contrast so ink is dark and paper is white
    lo, hi = np.percentile(norm, (1, 99.5))
    if hi - lo > 10:
        norm = np.clip((norm.astype(np.float32) - lo) * 255.0 / (hi - lo), 0, 255).astype(np.uint8)
    return norm


def binarize(gray: np.ndarray) -> np.ndarray:
    """Ink = 255, paper = 0."""
    _, th = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    return th


def _rotate(img: np.ndarray, angle: float, border=255) -> np.ndarray:
    h, w = img.shape[:2]
    m = cv2.getRotationMatrix2D((w / 2, h / 2), angle, 1.0)
    cos, sin = abs(m[0, 0]), abs(m[0, 1])
    nw, nh = int(h * sin + w * cos), int(h * cos + w * sin)
    m[0, 2] += nw / 2 - w / 2
    m[1, 2] += nh / 2 - h / 2
    return cv2.warpAffine(img, m, (nw, nh), flags=cv2.INTER_CUBIC, borderValue=border)


def estimate_skew(gray: np.ndarray, max_angle: float = 8.0) -> float:
    """Small-angle skew via projection profiles (text lines give sharp row sums)."""
    h, w = gray.shape
    s = 1200 / max(h, w)
    small = cv2.resize(gray, (int(w * s), int(h * s)), interpolation=cv2.INTER_AREA)
    th = binarize(small)

    def score(a: float) -> float:
        r = _rotate(th, a, border=0)
        prof = r.sum(axis=1, dtype=np.float64)
        return float(np.sum(np.diff(prof) ** 2))

    coarse = np.arange(-max_angle, max_angle + 0.01, 0.5)
    best = max(coarse, key=score)
    fine = np.arange(best - 0.5, best + 0.51, 0.05)
    return float(max(fine, key=score))


def detect_orientation(gray: np.ndarray) -> int:
    """0/90/180/270 page rotation from Tesseract OSD (0 if unsure)."""
    import pytesseract

    try:
        h, w = gray.shape
        s = min(1.0, 2000 / max(h, w))
        small = cv2.resize(gray, (int(w * s), int(h * s)), interpolation=cv2.INTER_AREA)
        osd = pytesseract.image_to_osd(small, config="--psm 0 -c min_characters_to_try=10",
                                       output_type=pytesseract.Output.DICT)
        if float(osd.get("orientation_conf", 0)) >= 2.0:
            return int(osd.get("rotate", 0)) % 360
    except Exception as e:  # too little text, OSD data missing, ...
        log.debug("OSD failed: %s", e)
    return 0


def text_height(gray: np.ndarray) -> float | None:
    th = binarize(gray)
    n, _, stats, _ = cv2.connectedComponentsWithStats(th, connectivity=8)
    hs = stats[1:, cv2.CC_STAT_HEIGHT]
    ws = stats[1:, cv2.CC_STAT_WIDTH]
    keep = (hs >= 6) & (hs <= 150) & (ws <= 3 * hs) & (ws >= 2)
    if keep.sum() < 30:
        return None
    return float(np.median(hs[keep]))


@dataclass
class PreparedPage:
    image: np.ndarray            # cleaned grayscale image used for OCR
    color: np.ndarray            # same geometry, colour, for display
    steps: list[str] = field(default_factory=list)


def prepare_page(bgr: np.ndarray) -> PreparedPage:
    steps = []
    quad = find_page_quad(bgr)
    if quad is not None:
        bgr = warp_quad(bgr, quad)
        steps.append("perspective")
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    gray = normalize_illumination(gray)

    rot = detect_orientation(gray)
    if rot:
        code = {90: cv2.ROTATE_90_CLOCKWISE, 180: cv2.ROTATE_180, 270: cv2.ROTATE_90_COUNTERCLOCKWISE}[rot]
        gray, bgr = cv2.rotate(gray, code), cv2.rotate(bgr, code)
        steps.append(f"rotate{rot}")

    angle = estimate_skew(gray)
    if abs(angle) >= 0.1:
        gray = _rotate(gray, angle)
        bgr = _rotate(bgr, angle, border=(255, 255, 255))
        steps.append(f"deskew{angle:+.2f}")

    th = text_height(gray)
    if th:
        f = float(np.clip(TARGET_TEXT_HEIGHT / th, 0.6, 3.0))
        if abs(f - 1) > 0.15:
            interp = cv2.INTER_CUBIC if f > 1 else cv2.INTER_AREA
            gray = cv2.resize(gray, None, fx=f, fy=f, interpolation=interp)
            bgr = cv2.resize(bgr, None, fx=f, fy=f, interpolation=interp)
            steps.append(f"scale{f:.2f}")
    return PreparedPage(image=gray, color=bgr, steps=steps)
