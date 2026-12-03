#!/usr/bin/env python3
"""
pdf_rename.py - Lexon numrin e fatures (p.sh. "NR. 1-2/0274807") nga PDF-te e
skanuara dhe krijon nje kopje te PDF-se me ate emer.

Si punon (nga me e shpejta te me e ngadalta, ndalet sapo gjen numrin):
  1. Nese PDF-ja ka shtrese teksti -> regex direkt (pa OCR, ~1 ms).
  2. Nxjerr imazhin JPEG te skanuar direkt nga PDF-ja (pa rasterizim).
  3. OCR vetem ne zonen ku u gjet numri ne faturen e meparshme ("ROI cache")
     -> ~0.1-0.3 s per fature.
  4. Nese s'gjendet: OCR ne 4 shiritat anesore te faqes (koka e fatures eshte
     gjithmone ne njeren ane, pavaresisht rrotullimit te skanerit).
  5. Nese s'gjendet: OCR ne gjithe faqen.
  6. Verifikim: zona e numrit lexohet perseri e zmadhuar 2x; nese dy leximet
     nuk perputhen, fatura kopjohet me emrin e vjeter + "_Per_Kontroll"
     (p.sh. "0274807_Per_Kontroll.pdf") per kontroll manual.

Origjinalet nuk preken kurre: cdo fature KOPJOHET me emrin e ri.

Pajisja (default): CPU me OpenVINO + modeli PP-OCRv6 small (pa OpenVINO: onnxruntime).
GPU vetem me kerkese: --device gpu | cuda | dml.

Perdorimi:
  python pdf_rename.py FATURAT/                 # kopjet ne FATURAT/renamed
  python pdf_rename.py FATURAT/ -o DALJA/
  python app.py                                 # programi me dritare
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import logging
import os
import re
import shutil
import sys
import time
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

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


def find_number(texts, boxes=None, scores=None):
    """Kthen (numri, score, indeksi_i_kutise) ose None."""
    best = None
    for i, t in enumerate(texts):
        for m in NUMBER_RE.finditer(t):
            num = _clean(m)
            if num:
                s = float(scores[i]) if scores is not None else 1.0
                if best is None or s > best[1]:
                    best = (num, s, i)
    if best or boxes is None:
        return best
    # "NR." dhe numri ne dy kuti te ndara -> kerko kutite fqinje.
    anchors = [i for i, t in enumerate(texts) if ANCHOR_RE.match(t)]
    for i, t in enumerate(texts):
        m = BARE_RE.match(t)
        if not m or not anchors:
            continue
        num = _clean(m)
        if not num:
            continue
        bi = np.asarray(boxes[i])
        hi = _line_h(bi)
        ci = bi.mean(0)
        for j in anchors:
            cj = np.asarray(boxes[j]).mean(0)
            if np.linalg.norm(ci - cj) < 12 * hi:
                s = float(scores[i]) if scores is not None else 1.0
                return (num, s, i)
    return None


def _line_h(box: np.ndarray) -> float:
    """Lartesia e rreshtit te tekstit (ana me e shkurter e kutise)."""
    e1 = np.linalg.norm(box[1] - box[0])
    e2 = np.linalg.norm(box[2] - box[1])
    return max(1.0, min(e1, e2))


def to_filename(number: str, prefix: str, sep: str) -> str:
    # "/" nuk lejohet ne emra skedaresh (as ne Windows, as ne Linux/Mac).
    name = f"{prefix}{number}".replace("/", sep)
    name = re.sub(r'[<>:"\\|?*\x00-\x1f]', "_", name).strip(" .")
    return name + ".pdf"


# --------------------------------------------------------------------------- #
# OCR
# --------------------------------------------------------------------------- #
DEVICES = ("cpu", "openvino", "cuda", "dml")
DEVICE_LABEL = {"cpu": "CPU (onnxruntime)", "openvino": "CPU (OpenVINO)",
                "cuda": "GPU NVIDIA (CUDA)", "dml": "GPU (DirectML)"}


def ort_providers() -> list:
    try:
        import onnxruntime as ort
        return ort.get_available_providers()
    except Exception:
        return []


def has_openvino() -> bool:
    import importlib.util
    return importlib.util.find_spec("openvino") is not None


def available_devices() -> list:
    """Pajisjet qe paketat e instaluara i mbeshtesin (pa garanci qe driver-i punon)."""
    prov = ort_providers()
    devs = []
    if "CUDAExecutionProvider" in prov:
        devs.append("cuda")
    if "DmlExecutionProvider" in prov:
        devs.append("dml")
    if has_openvino():
        devs.append("openvino")
    if "CPUExecutionProvider" in prov:
        devs.append("cpu")
    return devs


DET_SIDE = int(os.environ.get("PDF_RENAME_DET_SIDE", 1600))


def make_engine(device: str, threads: int = 1, model: str = "small"):
    """device: cpu | openvino | cuda | dml;  model: small | tiny (PP-OCRv6)."""
    from rapidocr import RapidOCR
    from rapidocr.utils.typings import EngineType, ModelType
    try:  # fshih paralajmerimet e onnxruntime (p.sh. "No registered plugin EP device ...");
        import onnxruntime as ort  # pajisjen reale e verifikon active_provider()
        ort.set_default_logger_severity(3)
    except Exception:
        pass
    params = {
        "Global.log_level": "critical",
        "EngineConfig.onnxruntime.intra_op_num_threads": threads,
        "EngineConfig.onnxruntime.inter_op_num_threads": 1,
        # Default-i i RapidOCR ("min", 736) e ZMADHON cdo crop te vogel deri ne
        # 736 px ne anen e shkurter -> 3x me ngadale. "max" e kufizon vetem lart.
        "Det.limit_type": "max",
        "Det.limit_side_len": DET_SIDE,
        "Det.model_type": ModelType(model),
        "Rec.model_type": ModelType(model),
    }
    if device == "openvino":
        for k in ("Det", "Cls", "Rec"):
            params[f"{k}.engine_type"] = EngineType.OPENVINO
        params["EngineConfig.openvino.inference_num_threads"] = threads
    elif device == "cuda":
        params["EngineConfig.onnxruntime.use_cuda"] = True
        # Crop-et kane madhesi te ndryshme: "EXHAUSTIVE" (default) do te riprovonte
        # te gjithe algoritmet cuDNN per cdo madhesi te re -> shume ngadale.
        params["EngineConfig.onnxruntime.cuda_ep_cfg.cudnn_conv_algo_search"] = "HEURISTIC"
        try:  # onnxruntime-gpu>=1.21: ngarko CUDA/cuDNN te instaluara me pip
            import onnxruntime as ort
            if hasattr(ort, "preload_dlls"):
                ort.preload_dlls()
        except Exception:
            pass
    elif device == "dml":
        params["EngineConfig.onnxruntime.use_dml"] = True
    logging.getLogger("RapidOCR").setLevel(logging.CRITICAL)
    return RapidOCR(params=params)


def active_provider(engine) -> str:
    """Ku po punon realisht OCR-ja. Nese mungon CUDA/cuDNN ose driver-i,
    onnxruntime kalon ne heshtje te CPU -> kjo e zbulon. Kthen cuda/dml/openvino/cpu."""
    img = np.full((64, 256, 3), 255, np.uint8)
    cv2.putText(img, "NR. 1-2/0001", (5, 45), cv2.FONT_HERSHEY_SIMPLEX, 1, (0, 0, 0), 2)
    try:
        engine(img)  # ngroh modelet (krijohen me vonese)
        sess = engine.text_det.session
        if "openvino" in type(sess).__module__.lower():
            return "openvino"
        p = sess.session.get_providers()[0]
        return {"CUDAExecutionProvider": "cuda", "DmlExecutionProvider": "dml"}.get(p, "cpu")
    except Exception:
        return "?"


def resolve_device(requested: str, model: str = "small", quiet: bool = False) -> str:
    """Zgjedh pajisjen reale. auto: OpenVINO > CPU (onnxruntime).
    Per GPU e verifikon qe OCR-ja punon vertet aty (perndryshe kalon te CPU)."""
    avail = available_devices()
    say = (lambda *a: None) if quiet else print
    if requested == "auto":
        order = ["openvino", "cpu"]  # zgjedhja e testuar: OpenVINO; GPU vetem me kerkese
    elif requested == "gpu":
        order = ["cuda", "dml"]
    else:
        order = [requested]
    for dev in order:
        if dev not in avail:
            continue
        if dev in ("cuda", "dml"):
            real = active_provider(make_engine(dev, 1, model))
            if real != dev:
                say(f"KUJDES: {DEVICE_LABEL[dev]} eshte i instaluar, por OCR punoi ne {real.upper()} "
                    "(driver/CUDA/cuDNN?). Provo: python pdf_rename.py --check")
                continue
        return dev
    fallback = "openvino" if "openvino" in avail else "cpu"
    if requested not in ("auto", fallback):
        hint = {"cuda": "pip install \"onnxruntime-gpu[cuda,cudnn]\" (pasi te hiqet 'onnxruntime')",
                "dml": "pip install onnxruntime-directml (pasi te hiqet 'onnxruntime')",
                "gpu": "shiko README, seksioni GPU",
                "openvino": "pip install openvino"}.get(requested, "")
        say(f"KUJDES: '{requested}' nuk eshte i disponueshem. {hint}. Po vazhdoj me {DEVICE_LABEL[fallback]}.")
    return fallback


def run_ocr(engine, img):
    res = engine(img)
    if res is None or res.txts is None or len(res.txts) == 0:
        return [], [], []
    return list(res.txts), list(res.boxes), list(res.scores)


# --------------------------------------------------------------------------- #
# Leximi i PDF-se
# --------------------------------------------------------------------------- #
class PdfOpenError(Exception):
    """PDF-ja nuk hapet; mesazhi eshte gati per perdoruesin."""


def load_page(path: Path, render_dpi: int = 200):
    """Kthen (teksti_i_shtreses, imazhi_BGR). PdfOpenError nese PDF-ja s'hapet."""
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
    return text, img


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


@dataclass
class Extractor:
    engine: object
    rois: list = field(default_factory=list)  # zonat (x0,y0,x1,y1) ku u gjet numri me pare
    roi_margin: float = 0.06
    min_score: float = 0.80
    verify: bool = True
    full_page: bool = False  # vetem per krahasim: OCR gjithmone ne gjithe faqen
    _hits: dict = field(default_factory=dict)

    def _try(self, img, rect, _retry: bool = True):
        """OCR ne nje drejtkendesh te normalizuar te faqes."""
        H, W = img.shape[:2]
        x0, y0, x1, y1 = rect
        X0, Y0 = int(max(0, x0) * W), int(max(0, y0) * H)
        X1, Y1 = int(min(1, x1) * W), int(min(1, y1) * H)
        crop = img[Y0:Y1, X0:X1]
        if crop.size == 0:
            return None
        texts, boxes, scores = run_ocr(self.engine, crop)
        hit = find_number(texts, boxes, scores)
        if not hit:
            return None
        num, score, i = hit
        b = np.asarray(boxes[i], dtype=float)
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
        return num, score, (bx0, by0, bx1, by1)

    def _verify(self, img, box, expected):
        """Lexim i dyte, i pavarur: zona e numrit e zmadhuar 2x."""
        H, W = img.shape[:2]
        bx0, by0, bx1, by1 = box
        pw, ph = (bx1 - bx0) * 0.25, (by1 - by0) * 0.6
        X0, Y0 = int(max(0, bx0 - pw) * W), int(max(0, by0 - ph) * H)
        X1, Y1 = int(min(1, bx1 + pw) * W), int(min(1, by1 + ph) * H)
        crop = cv2.resize(img[Y0:Y1, X0:X1], None, fx=2, fy=2,
                          interpolation=cv2.INTER_CUBIC)
        texts, boxes, scores = run_ocr(self.engine, crop)
        hit = find_number(texts, boxes, scores)
        if hit is None:
            # Kutia e ngushte mund te kete prere "NR." -> pranoje numrin pa ankore.
            for t in texts:
                m = BARE_RE.match(t) or BARE_RE.search(t.replace(" ", ""))
                if m and _clean(m) == expected:
                    return True
            return False
        return hit[0] == expected

    def _remember(self, box, keep: int = 4):
        """Ruan zonen e numrit (me e reja ne fillim; nje per cdo orientim/shabllon)."""
        cx, cy = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
        self.rois = [b for b in self.rois
                     if not (b[0] - .05 <= cx <= b[2] + .05 and b[1] - .05 <= cy <= b[3] + .05)]
        self.rois.insert(0, box)
        del self.rois[keep:]

    def extract(self, path: Path, page=None) -> Result:
        t0 = time.perf_counter()
        r = Result(src=str(path))
        try:
            try:
                text, img = page if page is not None else load_page(path)
            except PdfOpenError as e:
                r.error = str(e)
                return r
            except Exception:  # noqa: BLE001
                r.error = "PDF e dëmtuar: nuk hapet"
                return r
            hit = find_number(text.splitlines()) if text.strip() else None
            if hit:
                r.number, r.score, r.method, r.verified = hit[0], 1.0, "text", True
                return r

            m = self.roi_margin
            regions = [] if self.full_page else [("roi", (x0 - m, y0 - m, x1 + m, y1 + m))
                                                 for x0, y0, x1, y1 in self.rois]
            # Shiritat anesore: provo fillimisht ate qe ka funksionuar me shpesh.
            if not self.full_page:
                regions += sorted([
                    ("top", (0, 0, 1, 0.40)), ("right", (0.60, 0, 1, 1)),
                    ("left", (0, 0, 0.40, 1)), ("bottom", (0, 0.60, 1, 1)),
                ], key=lambda kv: -self._hits.get(kv[0], 0))
            regions.append(("page", (0, 0, 1, 1)))

            found = None
            for name, rect in regions:
                found = self._try(img, rect)
                if found:
                    r.method = name
                    break
            if not found:
                r.error = "numri nuk u gjet"
                return r

            num, score, box = found
            r.number, r.score = num, score
            self._remember(box)
            self._hits[r.method] = self._hits.get(r.method, 0) + 1
            r.verified = self._verify(img, box, num) if self.verify else True
            if not r.verified:
                r.error = "leximi i dytë nuk përputhet"
            if score < self.min_score:
                r.verified = False
                r.error = f"besueshmëri e ulët ({score:.2f})"
        except Exception as e:  # noqa: BLE001
            r.error = f"{type(e).__name__}: {e}"
        finally:
            r.seconds = time.perf_counter() - t0
        return r


# Worker globals (nje motor OCR per proces)
_EX: Extractor | None = None


def _init_worker(device, model, threads, verify, min_score, full_page):
    global _EX
    cv2.setNumThreads(1)
    _EX = Extractor(make_engine(device, threads, model), verify=verify,
                    min_score=min_score, full_page=full_page)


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
        shutil.copy2(src, target)
    return target.name


# --------------------------------------------------------------------------- #
# Perpunimi
# --------------------------------------------------------------------------- #
def plan_workers(device: str, n_files: int, workers: int = 0):
    """(procese, thread per proces)."""
    ncpu = os.cpu_count() or 1
    if device == "openvino":
        # OpenVINO: me mire pak procese me shume thread (cdo proces kompilon modelin).
        w = max(1, min(n_files, workers or ncpu // 8))
        return w, max(1, ncpu // w)
    if device == "cpu":
        # onnxruntime: OCR ne crop te vegjel s'shfrytezon mire thread-et -> shume procese.
        w = workers or max(1, min(n_files, ncpu))
        return w, max(1, ncpu // w)
    # GPU: 2 procese -> nderkohe qe njeri pret GPU-ne, tjetri hap PDF-ne / pergatit crop-in.
    return max(1, min(n_files, workers or 2)), 2


def run_files(files, device="openvino", model="small", workers=1, threads=1,
              verify=True, min_score=0.80, full_page=False):
    """Gjeneron Result per cdo skedar (ne te njejtin rend)."""
    initargs = (device, model, threads, verify, min_score, full_page)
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
        # "spawn" (si ne Windows) edhe ne Linux: fork pasi CUDA/OpenVINO jane ngarkuar
        # ne procesin kryesor (p.sh. nga --check / resolve_device) e bllokon procesin.
        import multiprocessing as mp
        with ProcessPoolExecutor(workers, mp_context=mp.get_context("spawn"),
                                 initializer=_init_worker, initargs=initargs) as ex:
            yield from ex.map(_work, map(str, files), chunksize=1)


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
    error: str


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


def process_folder(input_path, output=None, recursive=False, device="auto", model="small",
                   workers=0, verify=True, min_score=0.80, dry_run=False, sep="_",
                   prefix="NR. ", on_start=None, on_result=None, should_stop=None) -> Summary:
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

    dev = resolve_device(device, model)
    w, th = plan_workers(dev, len(files), workers)
    summ.device = DEVICE_LABEL[dev]
    if on_start:
        on_start(len(files), summ.device, w, th)

    t0 = time.perf_counter()
    rows = []
    gen = run_files(files, dev, model, w, th, verify, min_score)
    try:
        for i, res in enumerate(gen, 1):
            p = Path(res.src)
            if res.number and res.verified:
                new = place(p, out, to_filename(res.number, prefix, sep), dry_run)
                status = "OK"
            else:
                new = place(p, out, review_name(p), dry_run)
                status = "REVIEW"
            row = Row(p.name, res.number or "", new, status, res.method, round(res.score, 4),
                      round(res.seconds, 3), res.error)
            rows.append(row)
            if on_result:
                on_result(row, i, len(files))
            if should_stop and should_stop():
                summ.stopped = True
                break
    finally:
        gen.close()

    summ.seconds = time.perf_counter() - t0
    summ.ok = sum(r.status == "OK" for r in rows)
    summ.review = len(rows) - summ.ok
    if not dry_run and rows:
        out.mkdir(parents=True, exist_ok=True)
        summ.report = out / "raporti.csv"
        with open(summ.report, "w", newline="", encoding="utf-8-sig") as f:
            wr = csv.writer(f)
            wr.writerow(["skedari", "numri", "emri_i_ri", "statusi", "metoda", "score",
                         "sekonda", "gabimi"])
            wr.writerows([[r.file, r.number, r.new_name, r.status, r.method, r.score,
                           r.seconds, r.error] for r in rows])
    return summ


def check():
    """Diagnostike: cfare pajisjesh sheh skripti dhe a punojne vertet."""
    import platform
    print(f"Python {platform.python_version()} | {platform.system()} {platform.release()} | "
          f"CPU: {os.cpu_count()} berthama")
    print(f"Python: {sys.executable}")
    try:
        import onnxruntime as ort
        print(f"onnxruntime {ort.__version__} ({ort.get_device()}): {ort.get_available_providers()}")
        print(f"   nga: {Path(ort.__file__).parent}")
    except Exception as e:
        print(f"onnxruntime: MUNGON ({e})")
    # Paketat onnxruntime / -gpu / -directml shkruajne ne te njejten dosje: fiton e fundit.
    from importlib import metadata
    pkgs = {}
    for name in ("onnxruntime", "onnxruntime-gpu", "onnxruntime-directml"):
        try:
            pkgs[name] = metadata.version(name)
        except metadata.PackageNotFoundError:
            pass
    print(f"paketat onnxruntime te instaluara: {pkgs or 'asnje'}")
    if len(pkgs) > 1:
        keep = "onnxruntime-gpu[cuda,cudnn]" if "onnxruntime-gpu" in pkgs else "onnxruntime-directml"
        print("KUJDES: jane instaluar disa variante te onnxruntime dhe perplasen. Rregullimi:\n"
              "   pip uninstall -y onnxruntime onnxruntime-gpu onnxruntime-directml\n"
              f"   pip install \"{keep}\"")
    elif "onnxruntime-gpu" in pkgs and "CUDAExecutionProvider" not in ort_providers():
        print("KUJDES: onnxruntime-gpu eshte instaluar, por CUDA nuk shfaqet. Riinstalo:\n"
              "   pip install --force-reinstall \"onnxruntime-gpu[cuda,cudnn]\"")
    try:
        import openvino as ov
        print(f"openvino {ov.__version__}: {ov.Core().available_devices}")
    except Exception:
        print("openvino: nuk eshte instaluar (opsionale: pip install openvino)")
    print()
    img = np.full((120, 900, 3), 255, np.uint8)
    cv2.putText(img, "Fatura   NR. 1-2/0274807", (10, 80), cv2.FONT_HERSHEY_SIMPLEX, 2, (0, 0, 0), 4)
    for dev in available_devices():
        try:
            eng = make_engine(dev, 2)
            real = active_provider(eng)
            for _ in range(3):  # ngrohje me te njejten madhesi (GPU: memorie + algoritmet cuDNN)
                run_ocr(eng, img)
            t = time.perf_counter()
            for _ in range(10):
                texts, _, _ = run_ocr(eng, img)
            dt = (time.perf_counter() - t) / 10
            hit = find_number(texts)
            ok = "OK " if real == dev and hit and hit[0] == "1-2/0274807" else "GABIM"
            print(f"[{ok}] {DEVICE_LABEL[dev]:22} -> punon ne: {real.upper():8} "
                  f"lexoi: {hit[0] if hit else texts!r:14}  {dt * 1000:.0f} ms/crop")
        except Exception as e:  # noqa: BLE001
            print(f"[GABIM] {DEVICE_LABEL[dev]:22} -> {type(e).__name__}: {e}")
    print(f"\n--device auto do te zgjedhe: {DEVICE_LABEL[resolve_device('auto')]}")


# --------------------------------------------------------------------------- #
# Main
# --------------------------------------------------------------------------- #
def main(argv=None):
    ap = argparse.ArgumentParser(
        description="Kopjon faturat PDF me emrin e numrit 'NR. x-y/zzzzzzz' (origjinalet nuk preken).")
    ap.add_argument("input", type=Path, nargs="?", help="Dosja me PDF (ose nje PDF e vetme)")
    ap.add_argument("-o", "--output", type=Path, help="Dosja e kopjeve (default: INPUT/renamed)")
    ap.add_argument("--device", choices=["auto", "cpu", "openvino", "gpu", "cuda", "dml"], default="auto",
                    help="auto (default): OpenVINO, pa te onnxruntime. GPU vetem me kerkese.")
    ap.add_argument("--model", choices=["small", "tiny"], default="small",
                    help="PP-OCRv6 small (default, me i sigurt) ose tiny (me i shpejte)")
    ap.add_argument("--workers", type=int, default=0, help="Procese paralele (default: auto)")
    ap.add_argument("--recursive", "-r", action="store_true", help="Kerko edhe ne nendosje")
    ap.add_argument("--sep", default="_", help="Zevendesuesi i '/' ne emer (default '_')")
    ap.add_argument("--prefix", default="NR. ", help="Parashtesa e emrit (default 'NR. ')")
    ap.add_argument("--min-score", type=float, default=0.80, help="Besueshmeria minimale e OCR")
    ap.add_argument("--no-verify", action="store_true", help="Pa leximin e dyte verifikues (pak me shpejt)")
    ap.add_argument("--dry-run", action="store_true", help="Vetem shfaq, mos krijo kopje")
    ap.add_argument("--check", action="store_true", help="Trego pajisjet (CPU/GPU) dhe a punojne")
    args = ap.parse_args(argv)

    if args.check:
        check()
        return 0
    if args.input is None:
        ap.error("jep dosjen me PDF (ose --check)")

    def on_start(n, label, w, th):
        print(f"{n} PDF | pajisja: {label} | modeli: PP-OCRv6 {args.model} | procese: {w} x {th} thread")

    def on_result(r: Row, i, n):
        tag = f"NR. {r.number}" if r.number else r.error
        if r.number and r.error:
            tag += f" ? ({r.error})"
        print(f"[{r.status:6}] {r.file:40} -> {r.new_name:30} {tag}  "
              f"({r.method or '-'}, {r.score:.3f}, {r.seconds:.2f}s)")

    try:
        s = process_folder(args.input, args.output, args.recursive, args.device, args.model,
                           args.workers, not args.no_verify, args.min_score, args.dry_run,
                           args.sep, args.prefix, on_start, on_result)
    except ValueError as e:
        print(f"GABIM: {e}")
        return 1
    if not s.total:
        print("S'ka PDF per te perpunuar.")
        return 1
    print(f"\nPerfundoi: {s.ok}/{s.total} OK, {s.review} per kontroll (*{REVIEW_SUFFIX}.pdf). "
          f"Koha: {s.seconds:.1f}s ({s.seconds / s.total:.2f}s/fature)")
    print(f"Kopjet: {s.output}")
    return 0 if s.ok == s.total else 2


if __name__ == "__main__":
    import multiprocessing
    multiprocessing.freeze_support()  # per PdfRename.exe (PyInstaller)
    sys.exit(main())
