"""Pjesa e perbashket e stres-testeve: faturat e testit, demtimet, PDF-te e testit.

Faturat e testit jane fatura te verteta te perdoruesit (s'ruhen ne repo). Per secilen, numri i
sakte dhe vendi i tij merren nga leximi i faturës se paster (duhet te dale OK).
"""
import io
import os
import sys
import tempfile
import zlib
from pathlib import Path

import cv2
import numpy as np
import pymupdf

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import pdf_rename as P  # noqa: E402

KEYS: list = []      # emrat e faturave te testit
TRUTH: dict = {}     # celesi -> numri i sakte
BOX: dict = {}       # celesi -> kutia e numrit (x0, y0, x1, y1), 0..1
_ORIG: dict = {}     # celesi -> imazhi i faqes
_EX_ENGINE = None
_SECOND = None
WHITE = (255, 255, 255)
I3 = np.eye(3)


def find_font(bold=True):
    names = (["LiberationSans-Bold.ttf", "DejaVuSans-Bold.ttf", "arialbd.ttf"] if bold else
             ["LiberationSans-Regular.ttf", "DejaVuSans.ttf", "arial.ttf"])
    dirs = ["/usr/share/fonts/truetype/liberation", "/usr/share/fonts/truetype/dejavu",
            os.path.join(os.environ.get("WINDIR", "C:/Windows"), "Fonts"), "/Library/Fonts"]
    for n in names:
        for d in dirs:
            if os.path.isfile(os.path.join(d, n)):
                return os.path.join(d, n)
    raise FileNotFoundError("s'u gjet asnje font (Liberation/DejaVu/Arial)")


def survey(folder: Path, limit=3):
    """Lexon faturat e pastra: [(emri, numri, kutia)]. Hedh poshte ato qe s'dalin OK."""
    eng = P.make_engine(os.cpu_count() or 2)
    out = []
    for f in sorted(p for p in Path(folder).iterdir() if p.suffix.lower() == ".pdf"):
        r = P.Extractor(eng).extract(f)
        if r.number and r.verified and r.box and r.method != "text":
            out.append((f.stem, r.number, r.box, str(f)))
        else:
            print(f"  (s'perdoret per test: {f.name}: {r.error or r.method})")
        if len(out) >= limit:
            break
    return out


def init(threads, samples):
    """Initializer i procesit: motoret + faqet e faturave te testit."""
    global _EX_ENGINE, _SECOND
    cv2.setNumThreads(1)
    _EX_ENGINE = P.make_engine(threads)
    _SECOND = P.make_second_engine(threads)
    for key, num, box, path in samples:
        _ORIG[key] = P.load_page(Path(path))[1]
        TRUTH[key], BOX[key] = num, tuple(box)
        if key not in KEYS:
            KEYS.append(key)


def read_pdf(data: bytes, key=None):
    """Lexon nje PDF testi. Menyra "programi" (STRES_MENYRA=programi): si ne program pas fatures se
    pare, d.m.th. vendi i numrit dihet (zona e fatures se paster); kerkimi ne gjithe faqen behet vetem
    kur numri s'gjendet aty. Ndryshe: si fatura e pare, pa histori (rruga e plote)."""
    fd, path = tempfile.mkstemp(suffix=".pdf")
    os.close(fd)
    Path(path).write_bytes(data)
    rois = []
    if os.environ.get("STRES_MENYRA") == "programi" and key in BOX:
        rois = [BOX[key.split("|")[0]]]
    try:
        return P.Extractor(_EX_ENGINE, rois=rois, second_opinion=lambda: _SECOND).extract(Path(path))
    finally:
        os.remove(path)


def status(r, truth):
    return ("OK" if r.number == truth else "GABIM") if r.number and r.verified else "KONTROLL"


def pdf_from_img(img, q=85, rotate=0, text=None, page_size=None, extra_pages=(), first_blank=False,
                 fmt="jpg", strips=1, margin=0.0):
    """PDF si nga skaneri: nje faqe me imazhin (ne formate te ndryshme)."""
    from PIL import Image
    doc = pymupdf.open()
    if first_blank:
        doc.new_page(width=842, height=595)
    h, w = img.shape[:2]
    pw, ph = page_size or (w * 72 / 200, h * 72 / 200)
    pg = doc.new_page(width=pw, height=ph)
    rect = pg.rect
    if margin:
        rect = pymupdf.Rect(pw * margin, ph * margin, pw * (1 - margin), ph * (1 - margin))
    for idx in np.array_split(np.arange(h), strips):
        sub = img[idx[0]:idx[-1] + 1]
        if fmt == "jpg":
            buf = cv2.imencode(".jpg", sub, [cv2.IMWRITE_JPEG_QUALITY, q])[1].tobytes()
        elif fmt == "png1":
            g = cv2.cvtColor(sub, cv2.COLOR_BGR2GRAY)
            b = Image.fromarray(g).point(lambda v: 255 if v > 150 else 0).convert("1")
            bio = io.BytesIO(); b.save(bio, "PNG"); buf = bio.getvalue()
        elif fmt == "gray":
            buf = cv2.imencode(".jpg", cv2.cvtColor(sub, cv2.COLOR_BGR2GRAY), [cv2.IMWRITE_JPEG_QUALITY, q])[1].tobytes()
        elif fmt == "cmyk":
            bio = io.BytesIO()
            Image.fromarray(cv2.cvtColor(sub, cv2.COLOR_BGR2RGB)).convert("CMYK").save(bio, "JPEG", quality=q)
            buf = bio.getvalue()
        elif fmt == "png":
            buf = cv2.imencode(".png", sub)[1].tobytes()
        elif fmt == "jp2":
            bio = io.BytesIO()
            Image.fromarray(cv2.cvtColor(sub, cv2.COLOR_BGR2RGB)).save(bio, "JPEG2000", quality_mode="rates",
                                                                     quality_layers=[20])
            buf = bio.getvalue()
        y0 = rect.y0 + rect.height * idx[0] / h
        y1 = rect.y0 + rect.height * (idx[-1] + 1) / h
        pg.insert_image(pymupdf.Rect(rect.x0, y0, rect.x1, y1), stream=buf)
    if text:
        # shtrese teksti e padukshme si ajo e OCR-se se skanerit
        pg.insert_text((pw * 0.5, ph * 0.40), text, fontsize=9, render_mode=3)
    if rotate:
        pg.set_rotation(rotate)
    for e in extra_pages:
        e(doc)
    return doc.tobytes()


# ---------------------------------------------------------------- demtimet
# Secili kthen (imazhi, M 3x3 qe con piksel origjinal -> piksel i ri).
def warp_affine(img, M2, size):
    out = cv2.warpAffine(img, M2, size, flags=cv2.INTER_LINEAR, borderValue=WHITE)
    return out, np.vstack([M2, [0, 0, 1]])


def rotate(img, deg):
    h, w = img.shape[:2]
    M = cv2.getRotationMatrix2D((w / 2, h / 2), deg, 1.0)
    c, s = abs(M[0, 0]), abs(M[0, 1])
    nw, nh = int(h * s + w * c), int(h * c + w * s)
    M[0, 2] += nw / 2 - w / 2
    M[1, 2] += nh / 2 - h / 2
    return warp_affine(img, M, (nw, nh))


def box_px(img, key):
    h, w = img.shape[:2]
    x0, y0, x1, y1 = BOX[key]
    return int(x0 * w), int(y0 * h), int(x1 * w), int(y1 * h)


def d_dpi(img, f, rng, key):
    return cv2.resize(img, None, fx=f, fy=f, interpolation=cv2.INTER_AREA), np.diag([f, f, 1])


def d_blur(img, s, rng, key):
    return cv2.GaussianBlur(img, (0, 0), s), I3


def d_motion(img, n, rng, key):
    k = np.zeros((n, n), np.float32)
    k[n // 2, :] = 1
    k = cv2.warpAffine(k, cv2.getRotationMatrix2D((n / 2 - .5, n / 2 - .5), rng.uniform(0, 180), 1), (n, n))
    return cv2.filter2D(img, -1, k / k.sum()), I3


def d_noise(img, sd, rng, key):
    return np.clip(img.astype(np.float32) + rng.normal(0, sd, img.shape), 0, 255).astype(np.uint8), I3


def d_saltpepper(img, p, rng, key):
    out = img.copy()
    m = rng.random(img.shape[:2])
    out[m < p / 2] = 0
    out[m > 1 - p / 2] = 255
    return out, I3


def d_fade(img, a, rng, key):
    return np.clip(255 - (255 - img.astype(np.float32)) * a, 0, 255).astype(np.uint8), I3


def d_dark(img, b, rng, key):
    return np.clip(img.astype(np.float32) * b, 0, 255).astype(np.uint8), I3


def d_shadow(img, a, rng, key):
    """Hije e gjere (si fleta e palosur) qe kalon mbi numer."""
    h, w = img.shape[:2]
    x0, y0, x1, y1 = box_px(img, key)
    cx = (x0 + x1) / 2 + rng.uniform(-40, 40)
    xs = np.arange(w, dtype=np.float32)
    prof = 1 - a * np.exp(-((xs - cx) / (w * 0.06)) ** 2)
    return (img.astype(np.float32) * prof[None, :, None]).astype(np.uint8), I3


def d_skew(img, deg, rng, key):
    return rotate(img, deg * rng.choice([-1, 1]))


def d_rot(img, deg, rng, key):
    return rotate(img, rng.choice([90, 180, 270]) + deg * rng.choice([-1, 1]))


def d_persp(img, j, rng, key):
    h, w = img.shape[:2]
    src = np.float32([[0, 0], [w, 0], [w, h], [0, h]])
    dst = (src + rng.uniform(-j, j, (4, 2)) * [w, h]).astype(np.float32)
    M = cv2.getPerspectiveTransform(src, dst)
    return cv2.warpPerspective(img, M, (w, h), borderValue=WHITE), M


def d_stain(img, a, rng, key):
    """Njolle kafeje/boje gjysme-transparente mbi numer."""
    x0, y0, x1, y1 = box_px(img, key)
    cx, cy = (x0 + x1) // 2, int(y0 + (y1 - y0) * rng.uniform(.3, .7))
    mask = np.zeros(img.shape[:2], np.float32)
    cv2.ellipse(mask, (cx, cy), (int((x1 - x0) * .9), int((y1 - y0) * .25)), rng.uniform(-20, 20), 0, 360, 1, -1)
    mask = cv2.GaussianBlur(mask, (0, 0), 6)[..., None] * a
    color = np.array(rng.choice([(40, 90, 140), (150, 60, 30), (60, 60, 60)]), np.float32)  # BGR
    return (img * (1 - mask) + color * mask).astype(np.uint8), I3


def d_pen(img, t, rng, key):
    """Vije stilolapsi qe pret numrin (e pjerret)."""
    out = img.copy()
    x0, y0, x1, y1 = box_px(img, key)
    yc = int(y0 + (y1 - y0) * rng.uniform(.3, .8))
    dy = int(rng.uniform(-60, 60))
    cv2.line(out, (x0 - 60, yc - dy), (x1 + 60, yc + dy), (140, 40, 20), t, cv2.LINE_AA)
    return out, I3


def d_cut(img, frac, rng, key):
    """Faqja e prere: skaneri s'e kapi fundin e numrit (frac = sa pjese e numrit mungon).
    Prehet ne anen ku perfundon numri (numri vertikal: poshte; horizontal: djathtas)."""
    x0, y0, x1, y1 = box_px(img, key)
    if (y1 - y0) >= (x1 - x0):
        return np.ascontiguousarray(img[:int(y1 - frac * (y1 - y0)) + (12 if frac == 0 else 0)]), I3
    return np.ascontiguousarray(img[:, :int(x1 - frac * (x1 - x0)) + (12 if frac == 0 else 0)]), I3


def d_combo(img, lvl, rng, key):
    f, s, sd, q = [(0.75, 0.8, 10, 40), (0.6, 1.0, 20, 30), (0.5, 1.2, 25, 22),
                   (0.45, 1.5, 30, 15), (0.4, 1.8, 40, 12), (0.33, 2.2, 50, 10)][lvl]
    im, M = d_skew(img, rng.uniform(0.5, 3), rng, key)
    im, M2 = d_dpi(im, f, rng, key)
    im, _ = d_blur(im, s, rng, key)
    im, _ = d_noise(im, sd, rng, key)
    im, _ = d_fade(im, rng.uniform(.6, .9), rng, key)
    return im, M2 @ M


CATS = {
    "Rezolucioni (DPI)":  (d_dpi, [0.75, 0.6, 0.5, 0.42, 0.36, 0.3], lambda v: f"{int(200 * v)} dpi"),
    "Turbullim":          (d_blur, [1, 1.5, 2, 2.5, 3, 4], lambda v: f"sigma {v}"),
    "Leviz. gjate skan.": (d_motion, [5, 9, 13, 17, 23, 31], lambda v: f"{v} px"),
    "JPEG i keq":         (None, [30, 20, 12, 8, 5, 3], lambda v: f"cilesi {v}"),
    "Zhurme":             (d_noise, [25, 40, 55, 70, 90, 120], lambda v: f"sd {v}"),
    "Pika (faks)":        (d_saltpepper, [.02, .05, .1, .15, .2, .3], lambda v: f"{int(v * 100)}% pika"),
    "I zbehte":           (d_fade, [.5, .35, .25, .18, .12, .08], lambda v: f"kontrast {int(v * 100)}%"),
    "I erret":            (d_dark, [.7, .5, .4, .3, .22, .15], lambda v: f"drita {int(v * 100)}%"),
    "Hije mbi numer":     (d_shadow, [.3, .45, .6, .7, .8, .88], lambda v: f"hije {int(v * 100)}%"),
    "I shtrember":        (d_skew, [1, 2, 3, 5, 8, 12], lambda v: f"{v} grade"),
    "Rrotull. + shtremb.": (d_rot, [0, 1, 2, 3, 5, 8], lambda v: f"90/180/270 +{v} gr"),
    "Perspektive (foto)": (d_persp, [.02, .04, .06, .08, .11, .15], lambda v: f"{int(v * 100)}%"),
    "Njolle mbi numer":   (d_stain, [.2, .35, .5, .6, .7, .85], lambda v: f"erresira {int(v * 100)}%"),
    "Vije mbi numer":     (d_pen, [2, 3, 5, 7, 10, 14], lambda v: f"{v} px"),
    "Numri i prere":      (d_cut, [0, .05, .1, .2, .35, .5], lambda v: f"mungon {int(v * 100)}%"),
    "Kombinim":           (d_combo, [0, 1, 2, 3, 4, 5], lambda v: f"niveli {v + 1}"),
}




def jpeg_q(cat, li):
    if cat == "JPEG i keq":
        return CATS[cat][1][li]
    if cat == "Kombinim":
        return [40, 30, 22, 15, 12, 10][li]
    return 80


def make(cat, li, key, seed):
    fn, vals, _ = CATS[cat]
    rng = np.random.default_rng(zlib.crc32(f'{cat}|{li}|{key}|{seed}'.encode()))
    img = _ORIG[key]
    im, M = (img, I3) if fn is None else fn(img, vals[li], rng, key)
    q = jpeg_q(cat, li)
    im = cv2.imdecode(cv2.imencode(".jpg", im, [cv2.IMWRITE_JPEG_QUALITY, q])[1], cv2.IMREAD_COLOR)
    return im, M, q
