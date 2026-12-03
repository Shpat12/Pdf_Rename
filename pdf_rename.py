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
     nuk perputhen, fatura shkon ne dosjen _REVIEW per kontroll manual.

CPU: shume procese paralele (nje motor OCR per proces).
GPU: onnxruntime-gpu (NVIDIA/CUDA) ose onnxruntime-directml (Windows, cdo GPU).

Perdorimi:
  python pdf_rename.py FATURAT/ -o DALJA/
  python pdf_rename.py FATURAT/ -o DALJA/ --device gpu
  python pdf_rename.py FATURAT/ --move            # riemerton ne vend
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
def detect_gpu_backend() -> str | None:
    try:
        import onnxruntime as ort
        prov = ort.get_available_providers()
    except Exception:
        return None
    if "CUDAExecutionProvider" in prov:
        return "cuda"
    if "DmlExecutionProvider" in prov:
        return "dml"
    return None


DET_SIDE = int(os.environ.get("PDF_RENAME_DET_SIDE", 1600))


def make_engine(device: str, threads: int):
    from rapidocr import RapidOCR
    params = {
        "Global.log_level": "critical",
        "EngineConfig.onnxruntime.intra_op_num_threads": threads,
        "EngineConfig.onnxruntime.inter_op_num_threads": 1,
        # Default-i i RapidOCR ("min", 736) e ZMADHON cdo crop te vogel deri ne
        # 736 px ne anen e shkurter -> 3x me ngadale. "max" e kufizon vetem lart.
        "Det.limit_type": "max",
        "Det.limit_side_len": DET_SIDE,
    }
    if device == "cuda":
        params["EngineConfig.onnxruntime.use_cuda"] = True
    elif device == "dml":
        params["EngineConfig.onnxruntime.use_dml"] = True
    if device == "cuda":
        try:  # onnxruntime-gpu>=1.21: ngarko CUDA/cuDNN te instaluara me pip
            import onnxruntime as ort
            if hasattr(ort, "preload_dlls"):
                ort.preload_dlls()
        except Exception:
            pass
    logging.getLogger("RapidOCR").setLevel(logging.CRITICAL)
    return RapidOCR(params=params)


def active_provider(engine) -> str:
    """Ku po punon realisht OCR-ja (CUDA/DML/CPU). Nese mungon CUDA/cuDNN,
    onnxruntime kalon ne heshtje te CPU -> kjo e zbulon."""
    img = np.full((64, 256, 3), 255, np.uint8)
    cv2.putText(img, "NR. 1-2/0001", (5, 45), cv2.FONT_HERSHEY_SIMPLEX, 1, (0, 0, 0), 2)
    try:
        engine(img)  # ngroh modelet (krijohen me vonese)
        provs = engine.text_det.session.session.get_providers()
        return provs[0].replace("ExecutionProvider", "")
    except Exception:
        return "?"


def run_ocr(engine, img):
    res = engine(img)
    if res is None or res.txts is None or len(res.txts) == 0:
        return [], [], []
    return list(res.txts), list(res.boxes), list(res.scores)


# --------------------------------------------------------------------------- #
# Leximi i PDF-se
# --------------------------------------------------------------------------- #
def load_page(path: Path, render_dpi: int = 200):
    """Kthen (teksti_i_shtreses, imazhi_BGR)."""
    with pymupdf.open(path) as doc:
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
            text, img = page if page is not None else load_page(path)
            hit = find_number(text.splitlines()) if text.strip() else None
            if hit:
                r.number, r.score, r.method, r.verified = hit[0], 1.0, "text", True
                return r

            m = self.roi_margin
            regions = [("roi", (x0 - m, y0 - m, x1 + m, y1 + m))
                       for x0, y0, x1, y1 in self.rois]
            # Shiritat anesore: provo fillimisht ate qe ka funksionuar me shpesh.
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
            if score < self.min_score:
                r.verified = False
        except Exception as e:  # noqa: BLE001
            r.error = f"{type(e).__name__}: {e}"
        finally:
            r.seconds = time.perf_counter() - t0
        return r


# Worker globals (nje motor OCR per proces)
_EX: Extractor | None = None


def _init_worker(device, threads, verify, min_score):
    global _EX
    try:
        import cv2 as _cv
        _cv.setNumThreads(1)
    except Exception:
        pass
    _EX = Extractor(make_engine(device, threads), verify=verify, min_score=min_score)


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


def place(src: Path, dst_dir: Path, name: str, move: bool, dry: bool) -> str:
    dst_dir.mkdir(parents=True, exist_ok=True) if not dry else None
    target = unique_target(dst_dir / name, src)
    if target is None:
        return "(ekziston)"
    if not dry:
        (shutil.move if move else shutil.copy2)(src, target)
    return target.name


# --------------------------------------------------------------------------- #
# Main
# --------------------------------------------------------------------------- #
def main(argv=None):
    ap = argparse.ArgumentParser(description="Riemerto faturat PDF sipas numrit 'NR. x-y/zzzzzzz'.")
    ap.add_argument("input", type=Path, help="Dosja me PDF (ose nje PDF e vetme)")
    ap.add_argument("-o", "--output", type=Path, help="Dosja e daljes (default: INPUT/renamed)")
    ap.add_argument("--device", choices=["auto", "cpu", "gpu"], default="auto")
    ap.add_argument("--workers", type=int, default=0, help="Procese paralele ne CPU (default: auto)")
    ap.add_argument("--move", action="store_true", help="Leviz/riemerto ne vend te kopjimit")
    ap.add_argument("--recursive", "-r", action="store_true", help="Kerko edhe ne nendosje")
    ap.add_argument("--sep", default="_", help="Zevendesuesi i '/' ne emer (default '_')")
    ap.add_argument("--prefix", default="NR. ", help="Parashtesa e emrit (default 'NR. ')")
    ap.add_argument("--min-score", type=float, default=0.80, help="Besueshmeria minimale e OCR")
    ap.add_argument("--no-verify", action="store_true", help="Pa leximin e dyte verifikues (pak me shpejt)")
    ap.add_argument("--dry-run", action="store_true", help="Vetem shfaq, mos krijo skedare")
    args = ap.parse_args(argv)

    src = args.input
    if src.is_file():
        files, base = [src], src.parent
    else:
        pat = "**/*" if args.recursive else "*"
        files = sorted(p for p in src.glob(pat) if p.suffix.lower() == ".pdf" and p.is_file())
        base = src
    # --move pa -o: riemerto ne vend. Perndryshe: kopjo te INPUT/renamed.
    out = args.output or (base if args.move else base / "renamed")
    if out.resolve() != base.resolve():  # mos e riperpuno dosjen e daljes
        files = [f for f in files if out.resolve() not in f.resolve().parents]
    files = [f for f in files if "_REVIEW" not in f.parts]
    if not files:
        print("S'ka PDF per te perpunuar.")
        return 1
    review = out / "_REVIEW"

    # Zgjedhja e pajisjes
    device = "cpu"
    if args.device in ("auto", "gpu"):
        gpu = detect_gpu_backend()
        if gpu:
            device = gpu
        elif args.device == "gpu":
            print("KUJDES: s'u gjet GPU per onnxruntime (instalo 'onnxruntime-gpu' per NVIDIA "
                  "ose 'onnxruntime-directml' ne Windows). Po vazhdoj me CPU.")
    ncpu = os.cpu_count() or 1
    if device == "cpu":
        # OCR ne crop te vegjel nuk shfrytezon mire shume thread -> me mire shume procese.
        workers = args.workers or max(1, min(len(files), ncpu))
        threads = max(1, ncpu // workers)
    else:
        workers, threads = 1, 2  # GPU: nje proces, GPU-ja ben punen e rende
    if device != "cpu":
        real = active_provider(make_engine(device, threads))
        if real.upper() not in ("CUDA", "DML"):
            print(f"KUJDES: GPU ({device.upper()}) u gjet, por OCR po punon ne {real}. "
                  "Kontrollo versionin e CUDA/cuDNN (shiko README). Po vazhdoj me CPU.")
            device = "cpu"
            workers = args.workers or max(1, min(len(files), ncpu))
            threads = max(1, ncpu // workers)
    print(f"{len(files)} PDF | pajisja: {device.upper()} | procese: {workers} x {threads} thread")

    t0 = time.perf_counter()
    rows = []
    initargs = (device, threads, not args.no_verify, args.min_score)

    def handle(res: Result):
        p = Path(res.src)
        if res.number and res.verified:
            name = to_filename(res.number, args.prefix, args.sep)
            new = place(p, out, name, args.move, args.dry_run)
            status = "OK"
        else:
            new = place(p, review, p.name, False, args.dry_run)  # origjinali mbetet
            status = "REVIEW"
        tag = f"NR. {res.number}" if res.number else res.error
        print(f"[{status:6}] {p.name:40} -> {new:30} {tag}  "
              f"({res.method or '-'}, {res.score:.3f}, {res.seconds:.2f}s)")
        rows.append([p.name, res.number or "", new, status, res.method, f"{res.score:.4f}",
                     res.verified, f"{res.seconds:.3f}", res.error])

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
                except Exception as e:  # noqa: BLE001
                    handle(Result(src=str(f), error=f"{type(e).__name__}: {e}"))
                    continue
                handle(_EX.extract(f, page))
    else:
        with ProcessPoolExecutor(workers, initializer=_init_worker, initargs=initargs) as ex:
            for res in ex.map(_work, map(str, files), chunksize=1):
                handle(res)

    dt = time.perf_counter() - t0
    ok = sum(r[3] == "OK" for r in rows)
    if not args.dry_run:
        out.mkdir(parents=True, exist_ok=True)
        with open(out / "raporti.csv", "w", newline="", encoding="utf-8-sig") as f:
            w = csv.writer(f)
            w.writerow(["skedari", "numri", "emri_i_ri", "statusi", "metoda", "score",
                        "verifikuar", "sekonda", "gabimi"])
            w.writerows(rows)
    print(f"\nPerfundoi: {ok}/{len(rows)} OK, {len(rows) - ok} per kontroll ne "
          f"'{review}'. Koha: {dt:.1f}s ({dt / len(rows):.2f}s/fature)")
    return 0 if ok == len(rows) else 2


if __name__ == "__main__":
    sys.exit(main())
