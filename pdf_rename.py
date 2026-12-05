#!/usr/bin/env python3
"""
pdf_rename.py - Lexon numrin e fatures (p.sh. "NR. 1-2/0274807") nga PDF-te e
skanuara dhe krijon nje kopje te PDF-se me emrin e pjeses se fundit te numrit:
"NR. 1-2/0274807" -> "0274807.pdf".

Si punon (nga me e shpejta te me e ngadalta, ndalet sapo gjen numrin):
  1. Nese PDF-ja ka shtrese teksti -> regex direkt (pa OCR, ~1 ms).
  2. Nxjerr imazhin JPEG te skanuar direkt nga PDF-ja (pa rasterizim).
  3. OCR vetem ne zonen ku u gjet numri ne faturen e meparshme ("ROI cache")
     -> ~0.1-0.3 s per fature.
  4. Nese s'gjendet: OCR ne 4 shiritat anesore te faqes (koka e fatures eshte
     gjithmone ne njeren ane, pavaresisht rrotullimit te skanerit).
  5. Nese s'gjendet: OCR ne gjithe faqen.
  6. Zonat ruhen ne ~/.pdf_rename_zonat.json, keshtu edhe fatura e pare e
     ekzekutimit te ardhshem lexohet shpejt (nese zona s'punon: hapat 4-5).
  7. Verifikim: zona e numrit lexohet perseri e zmadhuar 2x; nese dy leximet
     nuk perputhen, fatura kopjohet me emrin e vjeter + "_Per_Kontroll"
     (p.sh. "0274807_Per_Kontroll.pdf") per kontroll manual.

Origjinalet nuk preken kurre: cdo fature KOPJOHET me emrin e ri.

OCR: PP-OCRv6 small me OpenVINO ne CPU (pa internet; modelet vijne me paketen rapidocr).

Perdorimi:
  python pdf_rename.py FATURAT/                 # kopjet ne FATURAT/renamed
  python pdf_rename.py FATURAT/ -o DALJA/
  python app.py                                 # programi me dritare
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import logging
import os
import re
import shutil
import sys
import threading
import time
from collections import Counter
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

# OpenVINO dergon statistika anonime (Google Analytics) sa here importohet: programi s'del ne internet.
os.environ["OPENVINO_TELEMETRY_OPTOUT"] = "1"

import cv2
import numpy as np
import pymupdf

# --------------------------------------------------------------------------- #
# Njohja e numrit
# --------------------------------------------------------------------------- #
# Shkronja qe OCR-ja i ngaterron me shifra, brenda pjeses numerike.
_DIGITISH = "0-9OoQDIl|!iSsBZzGg"
_FIX = str.maketrans({
    "O": "0", "o": "0", "Q": "0", "D": "0",
    "I": "1", "l": "1", "|": "1", "!": "1", "i": "1",
    "S": "5", "s": "5", "B": "8", "Z": "2", "z": "2", "G": "6", "g": "9",
})
# "NR" + opsionalisht "." ose ":" + A-B/CCCCCCC.  Ankora "NR" eshte e
# detyrueshme qe te mos ngaterrohet me p.sh. "201-85/201241" ne te njejten faqe.
NUMBER_RE = re.compile(
    rf"N\s*[RrK]\s*[.,:;]?\s*"
    rf"(?P<a>[{_DIGITISH}]{{1,3}})\s*[-\u2013\u2014_~]\s*"
    rf"(?P<b>[{_DIGITISH}]{{1,3}})\s*[/\\|lI1]\s*"
    rf"(?P<c>[{_DIGITISH}]{{4,10}})(?![0-9])"
)
# Numri pa ankoren "NR" (perdoret vetem kur "NR." eshte ne kuti te veçante ngjitur).
BARE_RE = re.compile(
    rf"^\s*(?P<a>[{_DIGITISH}]{{1,3}})\s*[-\u2013\u2014_~]\s*"
    rf"(?P<b>[{_DIGITISH}]{{1,3}})\s*[/\\|]\s*(?P<c>[{_DIGITISH}]{{4,10}})\s*$"
)
ANCHOR_RE = re.compile(r"^\s*N\s*[RrK]\s*[.,:;]?\s*$")


def _clean(m: re.Match) -> str | None:
    a, b, c = (m.group(k).translate(_FIX) for k in "abc")
    if not (a.isdigit() and b.isdigit() and c.isdigit()):
        return None
    return f"{a}-{b}/{c}"


def _digit_conf(m: re.Match, conf):
    """Besueshmeria e cdo shifre te numrit (lista, ne rend), ose None kur s'dihet.

    Mesatarja e rreshtit mund te jete 0.99 edhe kur nje shifer e vetme eshte e paqarte
    (p.sh. "4" e mbuluar nga nje vije lexohet "1"): kjo e kap ate shifer.
    """
    if conf is None or len(conf) != len(m.string):
        return None
    pos = [i for g in "abc" for i in range(m.start(g), m.end(g)) if not m.string[i].isspace()]
    return [float(conf[i]) for i in pos] or None


def digits_unclear(first, second) -> float:
    """Besueshmeria e shifres me te paqarte, duke marre per cdo shifer leximin me te qarte nga
    te dy leximet (shifra quhet e paqarte vetem kur te dy leximet jane te pasigurt per te)."""
    if not first:
        return 1.0
    if second and len(second) == len(first):
        return min(max(a, b) for a, b in zip(first, second))
    return min(first)


def other_numbers(texts, skip=(), boxes=None, near=None) -> set:
    """Numrat "NR. ..." te tjere ne tekstet (pa ato te indekseve `skip` dhe pa ato qe bien
    brenda zones `near` = (x0, y0, x1, y1) ne piksel, d.m.th. i njejti numer i lexuar perseri)."""
    found = set()
    for j, t in enumerate(texts):
        if j in skip:
            continue
        if near is not None and boxes is not None:
            c = np.asarray(boxes[j], float).mean(0)
            if near[0] <= c[0] <= near[2] and near[1] <= c[1] <= near[3]:
                continue
        for m in NUMBER_RE.finditer(t):
            num = _clean(m)
            if num:
                found.add(num)
    return found


def _tail(number: str) -> str:
    return number.rsplit("/", 1)[-1]


def _anchor_before(anchor, box) -> bool:
    """A eshte "NR." ne te njejtin rresht, menjehere para/pas numrit? (cdo orientim i faqes)"""
    a, b = np.asarray(anchor, float), np.asarray(box, float)
    e1, e2 = b[1] - b[0], b[2] - b[1]
    d = e1 if np.linalg.norm(e1) >= np.linalg.norm(e2) else e2  # drejtimi i leximit te numrit
    d = d / max(1e-6, np.linalg.norm(d))
    h = _line_h(b)
    v = a.mean(0) - b.mean(0)
    along = float(v @ d)
    across = abs(float(d[0] * v[1] - d[1] * v[0]))
    half = float(np.ptp(b @ d)) / 2
    return across <= 0.8 * h and half - h <= abs(along) <= half + 3 * h


def find_number(texts, boxes=None, scores=None, confs=None):
    """Kthen (numri, score, indeksi_i_kutise, besueshmeria_e_shifrave) ose None."""
    best = None
    for i, t in enumerate(texts):
        for m in NUMBER_RE.finditer(t):
            num = _clean(m)
            if num:
                s = float(scores[i]) if scores is not None else 1.0
                if best is None or s > best[1]:
                    best = (num, s, i, _digit_conf(m, confs[i] if confs else None))
    if best or boxes is None:
        return best
    # "NR." dhe numri ne dy kuti te ndara: pranohet vetem kur "NR." eshte ngjitur me numrin
    # ne te njejtin rresht. (Nje numer tjeter i faqes, p.sh. "201-85/201241", s'pranohet.)
    anchors = [i for i, t in enumerate(texts) if ANCHOR_RE.match(t)]
    for i, t in enumerate(texts):
        m = BARE_RE.match(t)
        if not m or not anchors:
            continue
        num = _clean(m)
        if not num:
            continue
        if any(_anchor_before(boxes[j], boxes[i]) for j in anchors):
            s = float(scores[i]) if scores is not None else 1.0
            return (num, s, i, _digit_conf(m, confs[i] if confs else None))
    return None


def _line_h(box: np.ndarray) -> float:
    """Lartesia e rreshtit te tekstit (ana me e shkurter e kutise)."""
    e1 = np.linalg.norm(box[1] - box[0])
    e2 = np.linalg.norm(box[2] - box[1])
    return max(1.0, min(e1, e2))


def to_filename(number: str) -> str:
    """Emri i kopjes: vetem pjesa pas "/" (pas "NR. 1-2/"): "1-2/0274807" -> "0274807.pdf"."""
    return number.rsplit("/", 1)[-1] + ".pdf"


# --------------------------------------------------------------------------- #
# OCR
# --------------------------------------------------------------------------- #
DEVICE_LABEL = "CPU (OpenVINO)"


def make_engine(threads: int = 1):
    """Motori OCR: PP-OCRv6 small me OpenVINO ne CPU."""
    from rapidocr import RapidOCR
    from rapidocr.utils.typings import EngineType, ModelType
    params = {
        "Global.log_level": "critical",
        "EngineConfig.openvino.inference_num_threads": threads,
        # Default-i i RapidOCR ("min", 736) e ZMADHON cdo crop te vogel deri ne
        # 736 px ne anen e shkurter -> 3x me ngadale. "max" e kufizon vetem lart.
        "Det.limit_type": "max",
        "Det.limit_side_len": 1600,
        "Det.model_type": ModelType.SMALL,
        "Rec.model_type": ModelType.SMALL,
    }
    for k in ("Det", "Cls", "Rec"):
        params[f"{k}.engine_type"] = EngineType.OPENVINO
    logging.getLogger("RapidOCR").setLevel(logging.CRITICAL)
    _hook_char_conf()
    return RapidOCR(params=params)


_CONF = threading.local()


def _hook_char_conf():
    """RapidOCR jep vetem mesataren e rreshtit: ruaj edhe besueshmerine e cdo karakteri."""
    try:
        from rapidocr.ch_ppocr_rec.utils import CTCLabelDecode
    except Exception:  # noqa: BLE001
        return
    orig = CTCLabelDecode.__call__
    if getattr(orig, "_char_conf", False):
        return

    def call(self, preds, *a, **k):
        out = orig(self, preds, *a, **k)
        store = getattr(_CONF, "d", None)
        if store is not None:
            try:
                idx, prob = preds.argmax(axis=2), preds.max(axis=2)
                ignored = self.get_ignored_tokens()
                for bi, (txt, _s) in enumerate(out[0]):
                    ti = idx[bi]
                    sel = np.ones(len(ti), bool)
                    sel[1:] = ti[1:] != ti[:-1]
                    for t in ignored:
                        sel &= ti != t
                    c = prob[bi][sel]
                    if len(c) == len(txt):
                        store[txt] = c
            except Exception:  # noqa: BLE001
                pass
        return out

    call._char_conf = True
    CTCLabelDecode.__call__ = call


# Mendimi i dyte: PP-OCRv6 medium (77 MB), nje model tjeter me gabime te ndryshme. Perdoret vetem
# kur ndonje shifer s'eshte plotesisht e qarte. Shkarkohet nje here gjate ndertimit (build_exe.bat);
# kur mungon, programi punon pa te. Gjate punes s'shkarkohet kurre gje.
SECOND_MODEL = "PP-OCRv6_rec_medium.onnx"
SECOND_BELOW = 0.99  # mendimi i dyte kerkohet kur shifra me e paqarte ka besueshmeri nen kete
SECOND_MIN_DIGIT = 0.85  # modeli i dyte duhet te jete i sigurt per cdo shifer (ne te dyja madhesite)


def second_model_path():
    try:
        import rapidocr
        p = Path(rapidocr.__file__).resolve().parent / "models" / SECOND_MODEL
        return p if p.is_file() else None
    except Exception:  # noqa: BLE001
        return None


def make_second_engine(threads: int = 1):
    """Motori i mendimit te dyte, ose None kur modeli s'eshte ne PC."""
    path = second_model_path()
    if path is None:
        return None
    from rapidocr import RapidOCR
    from rapidocr.utils.typings import EngineType, ModelType, OCRVersion
    params = {
        "Global.log_level": "critical",
        "EngineConfig.openvino.inference_num_threads": threads,
        "Det.limit_type": "max",
        "Det.limit_side_len": 1600,
        "Det.model_type": ModelType.SMALL,
        "Rec.ocr_version": OCRVersion.PPOCRV6,
        "Rec.model_type": ModelType.MEDIUM,
        "Rec.model_path": str(path),
    }
    for k in ("Det", "Cls", "Rec"):
        params[f"{k}.engine_type"] = EngineType.OPENVINO
    return RapidOCR(params=params)


def fetch_second_model() -> bool:
    """Per build_exe.bat: shkarkon modelin e mendimit te dyte (me kontroll SHA256) ne paketen rapidocr."""
    if second_model_path():
        print("Modeli i mendimit te dyte eshte gati.")
        return True
    try:
        from rapidocr import RapidOCR
        from rapidocr.utils.typings import EngineType, ModelType, OCRVersion
        params = {"Global.log_level": "critical", "Rec.ocr_version": OCRVersion.PPOCRV6,
                  "Rec.model_type": ModelType.MEDIUM}
        for k in ("Det", "Cls", "Rec"):
            params[f"{k}.engine_type"] = EngineType.OPENVINO
        eng = RapidOCR(params=params)
        # RapidOCR e ngarkon (dhe e shkarkon) modelin vetem ne leximin e pare.
        eng(np.full((48, 320, 3), 255, np.uint8), use_det=False, use_cls=False, use_rec=True)
    except Exception as e:  # noqa: BLE001
        print(f"KUJDES: modeli i mendimit te dyte s'u shkarkua ({e}). Programi punon edhe pa te.")
    ok = second_model_path() is not None
    print("Modeli i mendimit te dyte u shkarkua." if ok else "KUJDES: programi do te punoje pa mendimin e dyte.")
    return ok


def run_ocr(engine, img):
    """(tekstet, kutite, score-t, besueshmeria e cdo karakteri per cdo tekst ose None)."""
    _CONF.d = {}
    try:
        # Menyrat jepen gjithmone: RapidOCR mban mend use_det/use_rec nga thirrja e meparshme.
        res = engine(img, use_det=True, use_cls=True, use_rec=True)
        if res is None or res.txts is None or len(res.txts) == 0:
            return [], [], [], []
        return (list(res.txts), list(res.boxes), list(res.scores),
                [_CONF.d.get(t) for t in res.txts])
    finally:
        _CONF.d = None


# --------------------------------------------------------------------------- #
# Leximi i PDF-se
# --------------------------------------------------------------------------- #
class PdfOpenError(Exception):
    """PDF-ja nuk hapet; mesazhi eshte gati per perdoruesin."""


def load_page(path: Path, render_dpi: int = 200):
    """Kthen (teksti_i_shtreses, imazhi_BGR, e_skanuar). PdfOpenError nese PDF-ja s'hapet.

    e_skanuar: faqja eshte kryesisht nje imazh (skaner). Teksti i nje faqeje te tille vjen nga
    OCR-ja e skanerit dhe mund te kete gabime, prandaj numri i tij krahasohet me imazhin."""
    try:
        doc = pymupdf.open(path)
    except Exception as e:
        raise PdfOpenError("PDF e dëmtuar: nuk hapet") from e
    if doc.needs_pass:
        doc.close()
        raise PdfOpenError("PDF me fjalëkalim: nuk hapet")
    if doc.page_count == 0:
        doc.close()
        raise PdfOpenError("PDF e dëmtuar: nuk ka faqe")
    with doc:
        page = doc[0]
        text = page.get_text("text") or ""
        area = max(1.0, page.rect.width * page.rect.height)
        cover = 0.0
        try:
            for info in page.get_image_info():
                b = pymupdf.Rect(info["bbox"]) & page.rect
                cover += max(0.0, b.width) * max(0.0, b.height)
        except Exception:  # noqa: BLE001
            cover = area
        scanned = cover >= 0.5 * area
        img = None
        imgs = page.get_images(full=True)
        if len(imgs) == 1:
            # Skaner: nje JPEG i vetem ne faqe -> merre bajt-per-bajt, pa rasterizim.
            try:
                raw = doc.extract_image(imgs[0][0])["image"]
                img = cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_COLOR)
                if img is not None and min(img.shape[:2]) < 1000:
                    img = None  # rezolucion i ulet -> me mire rasterizo
            except Exception:
                img = None
        if img is None:
            pix = page.get_pixmap(dpi=render_dpi, colorspace=pymupdf.csRGB)
            img = np.frombuffer(pix.samples, np.uint8).reshape(pix.h, pix.w, 3)
            img = cv2.cvtColor(img, cv2.COLOR_RGB2BGR)
    return text, img, scanned


# --------------------------------------------------------------------------- #
# Ekstraktimi (per proces)
# --------------------------------------------------------------------------- #
@dataclass
class Result:
    src: str
    number: str | None = None
    score: float = 0.0
    method: str = ""
    verified: bool = False
    seconds: float = 0.0
    error: str = ""
    box: tuple | None = None  # zona e numrit (x0,y0,x1,y1, 0..1) per kujtesen


@dataclass
class Extractor:
    engine: object
    rois: list = field(default_factory=list)  # zonat (x0,y0,x1,y1) ku u gjet numri me pare
    roi_margin: float = 0.06
    min_score: float = 0.80
    verify: bool = True
    min_digit: float = 0.75  # besueshmeria minimale e cdo shifre te numrit
    _hits: dict = field(default_factory=dict)
    second_opinion: object = None  # funksion qe krijon motorin e mendimit te dyte (ose None)
    _edge: bool = False
    _vdig: list | None = None
    _second: object = False  # False = ende pa u krijuar
    _others: set = field(default_factory=set)

    def _try(self, img, rect, _retry: bool = True):
        """OCR ne nje drejtkendesh te normalizuar te faqes."""
        H, W = img.shape[:2]
        x0, y0, x1, y1 = rect
        X0, Y0 = int(max(0, x0) * W), int(max(0, y0) * H)
        X1, Y1 = int(min(1, x1) * W), int(min(1, y1) * H)
        crop = img[Y0:Y1, X0:X1]
        if crop.size == 0:
            return None
        texts, boxes, scores, confs = run_ocr(self.engine, crop)
        hit = find_number(texts, boxes, scores, confs)
        if not hit:
            return None
        num, score, i, dconf = hit
        b = np.asarray(boxes[i], dtype=float)
        self._others = other_numbers(texts, skip={i}) - {num}
        # Numri ngjitur me skajin e FAQES: skaneri mund ta kete prere ("1-2/0274" ne vend te
        # "1-2/0274807") dhe zgjerimi s'ndihmon -> s'pranohet.
        e = max(4.0, 0.3 * _line_h(b))
        pb = b + (X0, Y0)
        if pb[:, 0].min() <= e or pb[:, 1].min() <= e or pb[:, 0].max() >= W - 1 - e or pb[:, 1].max() >= H - 1 - e:
            self._edge = True
            return None
        bx0, by0 = (b.min(0) + (X0, Y0)) / (W, H)
        bx1, by1 = (b.max(0) + (X0, Y0)) / (W, H)
        # Nese kutia e tekstit prek skajin e crop-it (jo skajin e faqes), numri
        # mund te jete i prere ("1-2/0274" ne vend te "1-2/0274807") -> zgjero.
        e = 4  # piksel
        cut = ((X0 > 0 and b[:, 0].min() + X0 <= X0 + e) or
               (Y0 > 0 and b[:, 1].min() + Y0 <= Y0 + e) or
               (X1 < W and b[:, 0].max() + X0 >= X1 - e) or
               (Y1 < H and b[:, 1].max() + Y0 >= Y1 - e))
        if cut:
            if not _retry:
                return None
            g = 0.15
            return self._try(img, (bx0 - g, by0 - g, bx1 + g, by1 + g), _retry=False)
        return num, score, (bx0, by0, bx1, by1), dconf

    @staticmethod
    def _zoom(img, box, f=2):
        """Zona e numrit me pak hapesire perreth, e zmadhuar f here."""
        H, W = img.shape[:2]
        bx0, by0, bx1, by1 = box
        pw, ph = (bx1 - bx0) * 0.25, (by1 - by0) * 0.6
        X0, Y0 = int(max(0, bx0 - pw) * W), int(max(0, by0 - ph) * H)
        X1, Y1 = int(min(1, bx1 + pw) * W), int(min(1, by1 + ph) * H)
        crop = img[Y0:Y1, X0:X1]
        return crop if f == 1 else cv2.resize(crop, None, fx=f, fy=f, interpolation=cv2.INTER_CUBIC)

    def _second_read(self, img, box, expected):
        """Mendimi i dyte (model tjeter): (pajtohet?, numri qe lexoi, shifra me e pasigurt), ose None
        kur s'ka model.
        Lexon zonen ne dy madhesi (1x dhe 2x): ne skanime te keqija nje shifer mund te duket ndryshe
        ne njeren madhesi, dhe atehere leximet s'pajtohen -> per kontroll."""
        if self._second is False:
            self._second = self.second_opinion() if self.second_opinion else None
        if self._second is None:
            return None
        least = 1.0
        for f in (2, 1):
            texts, boxes, scores, confs = run_ocr(self._second, self._zoom(img, box, f))
            hit = find_number(texts, boxes, scores, confs)
            if hit is None:
                if not any((m := BARE_RE.match(t) or BARE_RE.search(t.replace(" ", ""))) and _clean(m) == expected
                           for t in texts):
                    return False, None, 0.0
            elif hit[0] != expected:
                return False, hit[0], 0.0
            elif hit[3]:
                least = min(least, min(hit[3]))
        return True, expected, least

    def _verify(self, img, box, expected):
        """Lexim i dyte, i pavarur: zona e numrit e zmadhuar 2x."""
        crop = self._zoom(img, box)
        texts, boxes, scores, confs = run_ocr(self.engine, crop)
        hit = find_number(texts, boxes, scores, confs)
        self._vdig = hit[3] if hit is not None and hit[0] == expected else None
        if hit is None:
            # Kutia e ngushte mund te kete prere "NR." -> pranoje numrin pa ankore.
            for t in texts:
                m = BARE_RE.match(t) or BARE_RE.search(t.replace(" ", ""))
                if m and _clean(m) == expected:
                    return True
            return False
        return hit[0] == expected

    def _remember(self, box):
        remember(self.rois, box)

    def extract(self, path: Path, page=None) -> Result:
        t0 = time.perf_counter()
        r = Result(src=str(path))
        try:
            try:
                text, img, *rest = page if page is not None else load_page(path)
                scanned = bool(rest and rest[0])
            except PdfOpenError as e:
                r.error = str(e)
                return r
            except Exception:  # noqa: BLE001
                r.error = "PDF e dëmtuar: nuk hapet"
                return r
            lines = text.splitlines() if text.strip() else []
            text_nums = other_numbers(lines)
            if len(text_nums) > 1:
                r.number = sorted(text_nums)[0]
                r.method = "text"
                r.error = "disa numra të ndryshëm në faqe: " + ", ".join(_tail(n) for n in sorted(text_nums))
                return r
            hit = find_number(lines) if lines else None
            if hit and not scanned:
                # PDF dixhitale (jo skanim): teksti eshte vete fatura.
                r.number, r.score, r.method, r.verified = hit[0], 1.0, "text", True
                return r
            self._read_image(img, r)
            if hit:
                # Skanim me tekst nga OCR-ja e skanerit: pranohet vetem kur imazhi thote te njejten gje.
                t = hit[0]
                if r.number == t:
                    r.method = f"{r.method}+text"
                elif r.number:
                    r.verified = False
                    r.error = f"teksti i PDF-së thotë {_tail(t)}, imazhi {_tail(r.number)}"
                else:
                    r.number, r.verified = t, False
                    r.error = f"numri nga teksti i PDF-së ({_tail(t)}) s'u konfirmua nga imazhi"
        except Exception as e:  # noqa: BLE001
            r.error = f"{type(e).__name__}: {e}"
        finally:
            r.seconds = time.perf_counter() - t0
        return r

    def _read_image(self, img, r: Result) -> None:
        m = self.roi_margin
        regions = [("roi", (x0 - m, y0 - m, x1 + m, y1 + m)) for x0, y0, x1, y1 in self.rois]
        # Shiritat anesore: provo fillimisht ate qe ka funksionuar me shpesh.
        regions += sorted([
            ("top", (0, 0, 1, 0.40)), ("right", (0.60, 0, 1, 1)),
            ("left", (0, 0, 0.40, 1)), ("bottom", (0, 0.60, 1, 1)),
        ], key=lambda kv: -self._hits.get(kv[0], 0))
        regions.append(("page", (0, 0, 1, 1)))

        found = None
        self._edge = False
        self._others = set()
        for name, rect in regions:
            found = self._try(img, rect)
            if found:
                r.method = name
                break
        if not found:
            r.error = ("numri prek skajin e faqes (mund të jetë i prerë)" if self._edge
                       else "numri nuk u gjet")
            return

        num, score, box, dconf = found
        r.number, r.score, r.box = num, score, tuple(float(v) for v in box)
        others = set(self._others)
        if r.method in _SIDES:
            # U gjet ne nje shirit anesor (jo ne zonen e njohur): sigurohu qe faqja s'ka edhe nje
            # numer tjeter "NR." (p.sh. fature korrigjuese "per faturen NR. ..."), qe mund te ishte
            # numri i vertete ne nje shirit tjeter.
            H, W = img.shape[:2]
            texts, boxes, _, _ = run_ocr(self.engine, img)
            g = 0.5
            bw, bh = (box[2] - box[0]) * W, (box[3] - box[1]) * H
            near = (box[0] * W - g * bw - 20, box[1] * H - g * bh - 20,
                    box[2] * W + g * bw + 20, box[3] * H + g * bh + 20)
            others |= other_numbers(texts, boxes=boxes, near=near) - {num}
        if others:
            r.error = "disa numra të ndryshëm në faqe: " + ", ".join(
                _tail(n) for n in sorted(others | {num}))
            return
        self._remember(box)
        self._hits[r.method] = self._hits.get(r.method, 0) + 1
        self._vdig = None
        r.verified = self._verify(img, box, num) if self.verify else True
        dconf = digits_unclear(dconf, self._vdig)
        if not r.verified:
            r.error = "leximi i dytë nuk përputhet"
        if dconf < self.min_digit:
            r.verified = False
            r.error = f"një shifër e paqartë ({dconf:.2f})"
        elif r.verified and dconf < SECOND_BELOW:
            # Nje shifer jo plotesisht e qarte: pyet modelin e dyte (gabon ndryshe nga i pari).
            second = self._second_read(img, box, num)
            if second is not None and not second[0]:
                r.verified = False
                r.error = ("modeli i dytë e lexon ndryshe: " + _tail(second[1])
                           if second[1] else "modeli i dytë s'e lexon dot numrin")
            elif second is not None and second[2] < SECOND_MIN_DIGIT:
                # Te dy modelet thone te njejtin numer, por i dyti s'eshte i sigurt per nje shifer:
                # ne skanime shume te keqija te dy mund te gabojne njesoj.
                r.verified = False
                r.error = f"një shifër e paqartë edhe për modelin e dytë ({second[2]:.2f})"
        if score < self.min_score:
            r.verified = False
            r.error = f"besueshmëri e ulët ({score:.2f})"


def remember(rois: list, box, keep: int = 4):
    """Ruan zonen e numrit (me e reja ne fillim; nje per cdo orientim/shabllon)."""
    cx, cy = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
    rois[:] = [b for b in rois
               if not (b[0] - .05 <= cx <= b[2] + .05 and b[1] - .05 <= cy <= b[3] + .05)]
    rois.insert(0, tuple(box))
    del rois[keep:]


# Kujtesa e zonave ndermjet ekzekutimeve: fatura e pare e punes se ardhshme lexohet
# menjehere ne zonen e njohur; nese s'e gjen aty, vazhdon si zakonisht (anet, faqja).
ZONES_FILE = Path.home() / ".pdf_rename_zonat.json"
# Formati i faturave ("NR. 1-2/0274807") para se programi te mesoje nga puna e pare: pa te, nje numer
# si "1-27/71717" ("/" e fshehur nga nje vije stilolapsi) s'dallohet nga nje seri e vertete. Nese
# faturat kane format tjeter, programi pershtatet pas 2-3 faturave (e para shkon per kontroll).
DEFAULT_DIGITS = 7
DEFAULT_SERIES = "1-2"
_SIDES = ("top", "right", "left", "bottom")


def load_zones(path: Path = ZONES_FILE):
    """(zonat, numerimi_i_aneve, shifrat_e_zakonshme, seria_e_zakonshme); bosh nese skedari mungon ose
    eshte i demtuar."""
    try:
        d = json.loads(path.read_text(encoding="utf-8"))
        rois = [tuple(float(v) for v in b) for b in d.get("zonat", [])][:4]
        if not all(len(b) == 4 and all(-0.5 <= v <= 1.5 for v in b) for b in rois):
            return [], {}, None, None
        hits = {k: int(v) for k, v in d.get("anet", {}).items() if k in _SIDES}
        ndig = d.get("shifrat")
        ser = d.get("seria")
        return (rois, hits, (int(ndig) if isinstance(ndig, int) and 3 <= ndig <= 12 else None),
                ser if isinstance(ser, str) and re.fullmatch(r"\d{1,3}-\d{1,3}", ser) else None)
    except Exception:
        return [], {}, None, None


def save_zones(rois, hits, path: Path = ZONES_FILE, ndig=None, series=None):
    try:
        d = {"zonat": [list(b) for b in rois], "anet": hits}
        if ndig:
            d["shifrat"] = ndig
        if series:
            d["seria"] = series
        path.write_text(json.dumps(d, indent=1), encoding="utf-8")
    except Exception:
        pass


# Worker globals (nje motor OCR per proces)
_EX: Extractor | None = None


def _init_worker(threads, verify, min_score, rois=(), hits=None):
    global _EX
    cv2.setNumThreads(1)
    _EX = Extractor(make_engine(threads), rois=list(rois), _hits=dict(hits or {}),
                    verify=verify, min_score=min_score,
                    second_opinion=lambda: make_second_engine(threads))


def _work(path: str) -> Result:
    return _EX.extract(Path(path))


# --------------------------------------------------------------------------- #
# Dalja
# --------------------------------------------------------------------------- #
def _sha1(p: Path) -> str:
    h = hashlib.sha1()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def unique_target(target: Path, src: Path) -> Path | None:
    """None = ekziston nje kopje identike (s'ka nevoje te kopjohet perseri)."""
    if not target.exists():
        return target
    if target.resolve() == src.resolve() or _sha1(target) == _sha1(src):
        return None
    k = 2
    while True:
        cand = target.with_name(f"{target.stem} ({k}){target.suffix}")
        if not cand.exists():
            return cand
        if _sha1(cand) == _sha1(src):
            return None
        k += 1


REVIEW_SUFFIX = "_Per_Kontroll"


def review_name(src: Path) -> str:
    """Fatura e palexuar mban emrin e vjeter + "_Per_Kontroll": 0274807.pdf -> 0274807_Per_Kontroll.pdf"""
    return f"{src.stem}{REVIEW_SUFFIX}{src.suffix}"


def place(src: Path, dst_dir: Path, name: str, dry: bool = False) -> str:
    """KOPJON src te dst_dir/name (origjinali nuk preket kurre)."""
    if not dry:
        dst_dir.mkdir(parents=True, exist_ok=True)
    target = unique_target(dst_dir / name, src)
    if target is None:
        return "(ekziston)"
    if not dry:
        # Kopjo ne nje skedar te perkohshem dhe riemertoje vetem kur kopja eshte e plote: nese programi
        # nderpritet (mbyllje, korrent), s'mbetet kurre nje PDF gjysme e kopjuar me emrin e sakte.
        part = target.with_name(f"{target.name}.{os.getpid()}{PART}")  # unik: dy dritare njekohesisht
        try:
            shutil.copy2(src, part)
            os.replace(part, target)
        except BaseException:
            try:
                part.unlink()
            except OSError:
                pass
            raise
    return target.name


PART = ".pdf_rename_part"


# --------------------------------------------------------------------------- #
# Perpunimi
# --------------------------------------------------------------------------- #
def plan_workers(n_files: int):
    """(procese, thread per proces).

    Nje proces OCR-je s'e mbush CPU-ne (pjeset e vogla te faqes paralelizohen dobet), prandaj per
    pune te medha perdoren 2+ procese (1 per cdo 8 berthama), secili me aq thread sa berthama ka PC-ja:
    i ngarkuar me te dyja, CPU s'mbetet bosh kur njeri pret. Per pak fatura 1 proces mjafton
    (ngarkimi i modelit ne procesin e dyte kushton ~2 s).
    """
    ncpu = os.cpu_count() or 1
    if ncpu < 4 or n_files < MULTI_MIN_FILES:
        return 1, ncpu
    w = min(n_files, max(2, ncpu // 8))
    # Cdo proces OCR mban ~1 GB (dy modelet + faqja): ne PC me pak RAM nje proces mjafton (s'e fut ne swap).
    ram = total_ram_gb()
    if ram:
        w = max(1, min(w, int(ram // RAM_PER_PROCESS_GB)))
    return w, max(1, min(ncpu, 2 * ncpu // w))


RAM_PER_PROCESS_GB = 3.0  # 4 GB -> 1 proces, 8 GB -> 2 procese


def total_ram_gb() -> float | None:
    """RAM-i total i PC-se ne GB, ose None kur s'dihet."""
    try:
        if os.name == "nt":
            import ctypes

            class _MS(ctypes.Structure):
                _fields_ = [("len", ctypes.c_ulong), ("load", ctypes.c_ulong), ("total", ctypes.c_ulonglong),
                            ("avail", ctypes.c_ulonglong), ("tpf", ctypes.c_ulonglong),
                            ("apf", ctypes.c_ulonglong), ("tv", ctypes.c_ulonglong), ("av", ctypes.c_ulonglong),
                            ("ext", ctypes.c_ulonglong)]
            st = _MS()
            st.len = ctypes.sizeof(st)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(st)):
                return st.total / 2**30
            return None
        return os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 2**30
    except Exception:  # noqa: BLE001
        return None


MULTI_MIN_FILES = 40


def run_files(files, workers=1, threads=1, verify=True, min_score=0.80, rois=(), hits=None, work=None):
    """Gjeneron Result per cdo skedar (ne te njejtin rend). rois/hits: zonat e njohura.
    work: funksioni i procesit (vetem per teste; parazgjedhja _work)."""
    work = work or _work
    initargs = (threads, verify, min_score, list(rois), dict(hits or {}))
    if workers == 1:
        _init_worker(*initargs)
        # Parangarko (lexim + dekodim JPEG) ne thread, qe OCR-ja te mos prese diskun.
        from collections import deque
        with ThreadPoolExecutor(2) as pre:
            q, it = deque(), iter(files)
            for f in it:
                q.append((f, pre.submit(load_page, f)))
                if len(q) >= 4:
                    break
            while q:
                f, fut = q.popleft()
                nxt = next(it, None)
                if nxt is not None:
                    q.append((nxt, pre.submit(load_page, nxt)))
                try:
                    page = fut.result()
                except PdfOpenError as e:
                    yield Result(src=str(f), error=str(e))
                    continue
                except Exception:  # noqa: BLE001
                    yield Result(src=str(f), error="PDF e dëmtuar: nuk hapet")
                    continue
                yield _EX.extract(f, page)
    else:
        # "spawn" (si ne Windows) edhe ne Linux: fork pas ngarkimit te OpenVINO e bllokon procesin.
        import multiprocessing as mp
        from collections import deque
        from concurrent.futures.process import BrokenProcessPool

        def pool():
            return ProcessPoolExecutor(workers, mp_context=mp.get_context("spawn"),
                                       initializer=_init_worker, initargs=initargs)
        ex = pool()
        it = iter([str(f) for f in files])
        q = deque()

        def topup():
            # Vetem pak fatura ne radhe: "Ndalo" ndal menjehere, pa pritur gjithe listen.
            while len(q) < workers * 3:
                f = next(it, None)
                if f is None:
                    return
                q.append((f, ex.submit(work, f)))
        try:
            topup()
            while q:
                f, fut = q.popleft()
                try:
                    res = fut.result()
                except BrokenProcessPool:
                    # Nje proces OCR u rrezua (p.sh. nga nje PDF e keqe) dhe s'dihet cila fature e
                    # shkaktoi: faturat qe ishin ne pune provohen nje nga nje ne procese te reja. Ajo qe
                    # e rrezon perseri shkon per kontroll; te tjerat dhe puna vazhdojne normalisht.
                    suspects = [f] + [g for g, _ in q]
                    q.clear()
                    ex.shutdown(wait=False, cancel_futures=True)
                    ex = pool()
                    for g in suspects:
                        try:
                            res = ex.submit(work, g).result()
                        except BrokenProcessPool:
                            ex.shutdown(wait=False, cancel_futures=True)
                            ex = pool()
                            res = Result(src=g, error="programi s'e përpunoi dot (procesi u rrëzua)")
                        yield res
                    topup()
                    continue
                yield res
                topup()
        finally:
            ex.shutdown(wait=False, cancel_futures=True)


def list_pdfs(src: Path, recursive: bool = False):
    if src.is_file():
        return [src], src.parent
    pat = "**/*" if recursive else "*"
    return sorted(p for p in src.glob(pat) if p.suffix.lower() == ".pdf" and p.is_file()), src


@dataclass
class Row:
    file: str
    number: str
    new_name: str
    status: str          # OK | REVIEW
    method: str
    score: float
    seconds: float
    error: str           # arsyeja kur statusi eshte REVIEW
    duplicate: bool = False  # numri u gjet sakte, por e ka edhe nje fature tjeter


@dataclass
class Summary:
    total: int = 0
    ok: int = 0
    review: int = 0
    seconds: float = 0.0
    device: str = ""
    output: Path | None = None
    report: Path | None = None
    stopped: bool = False
    duplicates: int = 0


def _is_output(f: Path, base: Path, out: Path) -> bool:
    """True per kopjet e krijuara nga programi (mos i lexo perseri me "nendosjet"):
    dosja e kopjeve aktuale, ose cdo nendosje me raporti.csv (kopje nga nje ekzekutim i meparshem)."""
    if out.resolve() in f.resolve().parents or "_REVIEW" in f.parts:
        return True
    d = f.parent
    while d != base and base in d.parents:
        if (d / "raporti.csv").exists():
            return True
        d = d.parent
    return False


def process_folder(input_path, output=None, recursive=False, verify=True, min_score=0.80,
                   dry_run=False,
                   on_start=None, on_result=None, should_stop=None,
                   zones_file: Path | None = ZONES_FILE) -> Summary:
    """Perpunon nje dosje (ose nje PDF). Perdoret nga rreshti i komandes dhe nga programi.
    on_start(n, device_label, workers, threads); on_result(row, i, n); should_stop() -> bool."""
    files, base = list_pdfs(Path(input_path), recursive)
    out = Path(output) if output else base / "renamed"
    if out.resolve() == base.resolve():
        raise ValueError("Dosja e daljes duhet te jete ndryshe nga dosja e faturave "
                         "(origjinalet nuk preken, krijohen kopje).")
    files = [f for f in files if not _is_output(f, base, out)]
    summ = Summary(total=len(files), output=out)
    if not files:
        return summ

    if out.is_dir() and not dry_run:
        for f in out.glob("*" + PART):  # kopje te paperfunduara nga nje nderprerje e meparshme
            try:
                f.unlink()
            except OSError:
                pass

    w, th = plan_workers(len(files))
    summ.device = DEVICE_LABEL
    if on_start:
        on_start(len(files), summ.device, w, th)

    t0 = time.perf_counter()
    rows = []
    rois, hits, ndig, ser = load_zones(zones_file) if zones_file else ([], {}, None, None)
    ndig, ser = ndig or DEFAULT_DIGITS, ser or DEFAULT_SERIES
    # Sa shifra ka zakonisht numri (pjesa pas "/"): nje numer me me pak/shume shifra eshte
    # zakonisht i prere ose i lexuar keq -> per kontroll. Puna e meparshme vlen si 3 fatura.
    ndigits = Counter({ndig: 3}) if ndig else Counter()
    # Po ashtu seria ("1-2" te "NR. 1-2/0274807"): "1-27/71717" eshte zakonisht "/" e lexuar keq.
    series = Counter({ser: 3}) if ser else Counter()
    run_hits = {}  # anet e kesaj pune (zevendesojne te vjetrat, qe te ndjekin shabllonin aktual)
    seen = {}  # numri -> fatura e pare me kete numer ne kete pune
    gen = run_files(files, w, th, verify, min_score, rois, hits)
    try:
        for i, res in enumerate(gen, 1):
            p = Path(res.src)
            if res.number and res.verified and res.box:
                remember(rois, res.box)  # vetem zonat e verifikuara ruhen per heren tjeter
                if res.method in _SIDES:
                    run_hits[res.method] = run_hits.get(res.method, 0) + 1
            error, dup, odd = res.error, False, False
            if res.number and res.verified:
                # Numer i perseritur -> per kontroll (zakonisht fature e dyfishte ose gabim).
                name = to_filename(res.number)
                n = len(name) - len(".pdf")
                common, cnt = ndigits.most_common(1)[0] if ndigits else (n, 0)
                odd = n != common and cnt >= 3 and cnt >= 0.8 * sum(ndigits.values())
                ndigits[n] += 1
                pre = res.number.rsplit("/", 1)[0]
                s_common, s_cnt = series.most_common(1)[0] if series else (pre, 0)
                odd_ser = pre != s_common and s_cnt >= 3 and s_cnt >= 0.8 * sum(series.values())
                series[pre] += 1
                # Krahasohet emri (pjesa e fundit e numrit): dy fatura me te njejtin emer
                # s'mund te kene te njejten kopje.
                first = seen.get(name)
                if odd:
                    error = f"numri ka {n} shifra, zakonisht {common}: mund të jetë i prerë"
                elif odd_ser:
                    odd = True
                    error = f"seria {pre}/ ndryshon nga e zakonshmja {s_common}/: mund të jetë lexuar keq"
                elif first is not None:
                    f_file, f_num = first
                    error = (f"numër i përsëritur: e njëjtë me {f_file}" if f_num == res.number else
                             f"emri {name} është marrë nga {f_file} (NR. {f_num})")
                    dup = True
                elif (out / name).exists() and _sha1(out / name) != _sha1(p):
                    # Kopje nga nje pune e meparshme, por nga nje fature tjeter.
                    error, dup = f"numri ekziston tashmë te kopjet: {name}", True
                else:
                    seen[name] = (str(p.relative_to(base)) if base in p.parents else p.name, res.number)
            ok = res.number and res.verified and not dup and not odd
            status = "OK" if ok else "REVIEW"
            try:
                new = place(p, out, name if ok else review_name(p), dry_run)
            except OSError as e:
                # P.sh. disk plot, pa leje shkrimi, shteg shume i gjate: kjo fature s'kopjohet,
                # puna vazhdon me te tjerat.
                new, status = "", "REVIEW"
                error = f"kopja s'u krijua: {e.strerror or e}"
            row = Row(p.name, res.number or "", new, status, res.method, round(res.score, 4),
                      round(res.seconds, 3), error, dup)
            rows.append(row)
            if on_result:
                on_result(row, i, len(files))
            if should_stop and should_stop():
                summ.stopped = True
                break
    finally:
        gen.close()

    summ.seconds = time.perf_counter() - t0
    if zones_file and not dry_run and (rois or ndigits):
        save_zones(rois, run_hits or hits, zones_file,
                   ndigits.most_common(1)[0][0] if ndigits else ndig,
                   series.most_common(1)[0][0] if series else ser)
    summ.ok = sum(r.status == "OK" for r in rows)
    summ.review = len(rows) - summ.ok
    summ.duplicates = sum(r.duplicate for r in rows)
    if not dry_run and rows:
        out.mkdir(parents=True, exist_ok=True)
        data = [["skedari", "numri", "emri_i_ri", "statusi", "metoda", "score", "sekonda", "arsyeja"]]
        data += [[r.file, r.number, r.new_name, r.status, r.method, r.score, r.seconds, r.error]
                 for r in rows]
        for k in range(1, 10):
            # raporti.csv i hapur ne Excel eshte i kycur ne Windows -> raporti (2).csv, ...
            rep_path = out / ("raporti.csv" if k == 1 else f"raporti ({k}).csv")
            try:
                with open(rep_path, "w", newline="", encoding="utf-8-sig") as f:
                    csv.writer(f).writerows(data)
                summ.report = rep_path
                break
            except OSError:
                continue
    return summ


# --------------------------------------------------------------------------- #
# Main
# --------------------------------------------------------------------------- #
def main(argv=None):
    ap = argparse.ArgumentParser(
        description="Kopjon faturat PDF me emrin e numrit 'NR. x-y/zzzzzzz' (origjinalet nuk preken).")
    ap.add_argument("input", type=Path, help="Dosja me PDF (ose nje PDF e vetme)")
    ap.add_argument("-o", "--output", type=Path, help="Dosja e kopjeve (default: INPUT/renamed)")
    ap.add_argument("--recursive", "-r", action="store_true", help="Kerko edhe ne nendosje")
    ap.add_argument("--min-score", type=float, default=0.80, help="Besueshmeria minimale e OCR")
    ap.add_argument("--no-verify", action="store_true", help="Pa leximin e dyte verifikues (pak me shpejt)")
    ap.add_argument("--dry-run", action="store_true", help="Vetem shfaq, mos krijo kopje")
    args = ap.parse_args(argv)

    def on_start(n, label, w, th):
        print(f"{n} PDF | {label} | PP-OCRv6 small | procese: {w} x {th} thread")

    def on_result(r: Row, i, n):
        tag = f"NR. {r.number}" if r.number else r.error
        if r.number and r.error:
            tag += f"  ({r.error})" if r.duplicate else f" ? ({r.error})"
        print(f"[{r.status:6}] {r.file:40} -> {r.new_name:30} {tag}  "
              f"({r.method or '-'}, {r.score:.3f}, {r.seconds:.2f}s)")

    try:
        s = process_folder(args.input, args.output, args.recursive, not args.no_verify,
                           args.min_score, args.dry_run, on_start, on_result)
    except ValueError as e:
        print(f"GABIM: {e}")
        return 1
    if not s.total:
        print("S'ka PDF per te perpunuar.")
        return 1
    dup = f", nga keto {s.duplicates} me numer te perseritur" if s.duplicates else ""
    print(f"\nPerfundoi: {s.ok}/{s.total} OK, {s.review} per kontroll (*{REVIEW_SUFFIX}.pdf){dup}. "
          f"Koha: {s.seconds:.1f}s ({s.seconds / s.total:.2f}s/fature)")
    print(f"Kopjet: {s.output}")
    return 0 if s.ok == s.total else 2


if __name__ == "__main__":
    import multiprocessing
    multiprocessing.freeze_support()  # per PdfRename.exe (PyInstaller)
    sys.exit(main())
