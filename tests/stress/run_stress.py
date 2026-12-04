"""Stres-testi i plote i leximit (pa internet, vetem CPU).

    python tests/stress/run_stress.py DOSJA_ME_FATURA [--pjeset demtime,sintetike,skenare] [--shpejt]

DOSJA_ME_FATURA: 1-3 fatura te verteta, te skanuara mire (s'ruhen ne repo). Numri i sakte dhe
vendi i tij merren nga leximi i tyre i paster.

Pjeset:
  demtime   16 lloje demtimesh x 6 nivele x 3 variante per cdo fature
  sintetike 41 numra me te 10 shifrat (cifte qe ngaterrohen, perseritje, prefikse, gjatesi te tjera),
            te paster dhe ne 22 demtime
  skenare   vula, shkrim dore, marker, palosje, vrima, numer i dyte "NR.", teksti i skanerit,
            llojet e PDF-ve (1-bit, gri, CMYK, PNG, JPEG2000, rripa, /Rotate, 100-600 dpi, TIFF faksi,
            disa faqe), numri i prere ne 4 skajet x 4 drejtime, PDF dixhitale

Kriteri: asnje numer i gabuar i pranuar (GABIM). Rezultatet: CSV ne --dalja (default: ./stres_rezultatet).
Kodi i daljes 1 kur ka GABIM ose skenare qe s'sillen si duhet.
"""
import argparse
import csv
import math
import os
import sys
import time
import zlib
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common as C  # noqa: E402

P = C.P


# =============================================================== sintetike
def synth_key(num, base):
    import synth as Y
    key = f"{base}|{num}"
    if key not in C._ORIG:
        img, nb = Y.replace_number(C._ORIG[base], C.BOX[base], "NR. " + num, "NR. " + C.TRUTH[base],
                                   np.random.default_rng(zlib.crc32(key.encode())))
        C._ORIG[key], C.BOX[key], C.TRUTH[key] = img, nb, num
    return key


SYNTH_CONDS = [(None, 0)] + [(c, li) for c, lis in {
    "Rezolucioni (DPI)": (2, 4), "Turbullim": (2, 4), "Leviz. gjate skan.": (1, 2), "JPEG i keq": (3, 5),
    "Zhurme": (3, 5), "Pika (faks)": (3, 5), "I zbehte": (4,), "I erret": (4,), "I shtrember": (4,),
    "Rrotull. + shtremb.": (3,), "Perspektive (foto)": (3,), "Njolle mbi numer": (3, 5),
    "Vije mbi numer": (1, 2), "Kombinim": (1, 2)}.items() for li in lis]


# =============================================================== skenaret
def blend(img, mask, color, alpha):
    a = (mask.astype(np.float32) / 255 * alpha)[..., None]
    return (img * (1 - a) + np.array(color, np.float32) * a).astype(np.uint8)


def _vertical(img, key):
    x0, y0, x1, y1 = C.box_px(img, key)
    return (y1 - y0) > (x1 - x0)


def stamp(img, key, rng, color=(160, 60, 40), alpha=0.75, offset=(0, 0)):
    """Vule e rrumbullaket me tekst rrethor dhe shifra ne mes."""
    from PIL import Image, ImageDraw, ImageFont
    x0, y0, x1, y1 = C.box_px(img, key)
    cx, cy = (x0 + x1) // 2 + offset[0], (y0 + y1) // 2 + offset[1]
    R = 150
    lay = Image.new("L", (img.shape[1], img.shape[0]), 0)
    d = ImageDraw.Draw(lay)
    for rr, wdt in ((R, 6), (R - 14, 3), (int(R * 0.55), 3)):
        d.ellipse([cx - rr, cy - rr, cx + rr, cy + rr], outline=255, width=wdt)
    f = ImageFont.truetype(C.find_font(), 24)
    txt = "SHPK TREGTIA * PRISHTINE * NUI 811377177 * "
    rot0 = rng.uniform(0, 360)
    for i, ch in enumerate(txt):
        ang = math.radians(rot0 + i * 360 / len(txt))
        ci = Image.new("L", (40, 40), 0)
        ImageDraw.Draw(ci).text((8, 4), ch, font=f, fill=255)
        ci = ci.rotate(-math.degrees(ang) - 90, resample=Image.BICUBIC)
        lay.paste(255, (int(cx + (R - 30) * math.cos(ang)) - 20, int(cy + (R - 30) * math.sin(ang)) - 20), ci)
    d.text((cx - 70, cy - 20), "No. 27", font=ImageFont.truetype(C.find_font(), 34), fill=255)
    m = cv2.GaussianBlur(np.asarray(lay), (0, 0), 0.8)
    return blend(img, m, color, alpha)


def handwriting(img, key, rng, over=False):
    """Shifra te shkruara me dore (date, shuma) prane numrit; over=True: pjeserisht mbi te."""
    x0, y0, x1, y1 = C.box_px(img, key)
    lay = np.zeros(img.shape[:2], np.uint8)
    txt = ["12.03.26", "Paguar 450.80", "OK 0274", "1-2/0275", "Nr 381"][int(rng.integers(5))]
    c = np.zeros((90, 520), np.uint8)
    cv2.putText(c, txt, (5, 65), cv2.FONT_HERSHEY_SCRIPT_SIMPLEX, 2.0, 255, 3, cv2.LINE_AA)
    c = np.rot90(c, -1) if rng.random() < 0.5 else c
    X = x1 + 8 if not over else x0 - 20
    Y = y0 + int(rng.uniform(0, max(1, (y1 - y0) - 50)))
    h, w = min(c.shape[0], lay.shape[0] - Y), min(c.shape[1], lay.shape[1] - X)
    lay[Y:Y + h, X:X + w] = np.maximum(lay[Y:Y + h, X:X + w], c[:h, :w])
    pts = np.array([[x0 - 40 + i * 6, y1 + 30 + int(25 * math.sin(i / 3.0 + rng.uniform(0, 3)))]
                    for i in range(40)], np.int32)
    cv2.polylines(lay, [pts], False, 255, 3, cv2.LINE_AA)  # nenshkrim
    return blend(img, lay, (150, 40, 20), 0.9)


def highlighter(img, key, rng, color):
    x0, y0, x1, y1 = C.box_px(img, key)
    m = np.zeros(img.shape[:2], np.uint8)
    cv2.rectangle(m, (x0 - 8, y0 - 15), (x1 + 8, y1 + 15), 255, -1)
    a = (cv2.GaussianBlur(m, (0, 0), 3).astype(np.float32) / 255 * 0.85)[..., None]
    tint = img.astype(np.float32) * (np.array(color, np.float32) / 255)  # si marker (shumezim)
    return (img * (1 - a) + tint * a).astype(np.uint8)


def fold(img, key, rng):
    """Palosje e letres qe kalon mbi numer."""
    x0, y0, x1, y1 = C.box_px(img, key)
    if _vertical(img, key):
        c = int(y0 + (y1 - y0) * rng.uniform(0.3, 0.7))
        ax = np.arange(img.shape[0], dtype=np.float32)[:, None]
    else:
        c = int(x0 + (x1 - x0) * rng.uniform(0.3, 0.7))
        ax = np.arange(img.shape[1], dtype=np.float32)[None, :]
    prof = 1 - 0.25 * np.exp(-((ax - c) / 25) ** 2) - 0.35 * np.exp(-((ax - c) / 2.5) ** 2)
    return np.clip(img.astype(np.float32) * prof[..., None], 0, 255).astype(np.uint8)


def punch(img, key, rng):
    out = img.copy()
    x0, y0, x1, y1 = C.box_px(img, key)
    if _vertical(img, key):
        p = (int((x0 + x1) / 2), int(y0 + (y1 - y0) * rng.uniform(0.3, 0.8)))
    else:
        p = (int(x0 + (x1 - x0) * rng.uniform(0.3, 0.8)), int((y0 + y1) / 2))
    cv2.circle(out, p, 22, (20, 20, 20), -1)
    return out


def second_nr(img, key, where, num="1-2/0274700"):
    """Nje numer tjeter "NR." ne faqe (p.sh. fature korrigjuese qe permend nje fature tjeter),
    ne drejtimin e tekstit te fatures."""
    import synth as Y
    out = img.copy()
    H, W = img.shape[:2]
    x0, y0, x1, y1 = C.box_px(img, key)
    vert = _vertical(img, key)
    cap = (x1 - x0) if vert else (y1 - y0)
    text = f"Fature korrigjuese per faturen NR. {num}" if where == "rresht-nen-titull" else f"NR. {num}"
    m = Y.render_line(text, cap)
    if vert:
        m = np.rot90(m, -1)
        X, Yy = {"rresht-nen-titull": (x0 - 3 * cap, int(0.06 * H)), "afer": (x1 + 60, y0),
                 "larg": (int(0.20 * W), y0)}[where]
    else:
        X, Yy = {"rresht-nen-titull": (int(0.06 * W), y1 + 3 * cap), "afer": (x0, y1 + 60),
                 "larg": (x0, int(0.80 * H))}[where]
    h, w = min(m.shape[0], H - Yy - 10), min(m.shape[1], W - X - 10)
    if where == "rresht-nen-titull":
        out[Yy - 10:Yy + h + 10, X - 10:X + w + 10] = 235  # rrip i pastruar per rreshtin
    reg = out[Yy:Yy + h, X:X + w].astype(np.float32)
    a = cv2.GaussianBlur(m, (0, 0), 0.7)[:h, :w, None]
    out[Yy:Yy + h, X:X + w] = (reg * (1 - a) + 28 * a).astype(np.uint8)
    return out


def cut_edge(img, key, edge, frac):
    x0, y0, x1, y1 = C.box_px(img, key)
    return np.ascontiguousarray({
        "poshte": lambda: img[:int(y1 - frac * (y1 - y0))],
        "lart": lambda: img[int(y0 + frac * (y1 - y0)):],
        "djathtas": lambda: img[:, :int(x1 - frac * (x1 - x0))],
        "majtas": lambda: img[:, int(x0 + frac * (x1 - x0)):]}[edge]())


def tiff_g4_pdf(img):
    import io
    import pymupdf
    from PIL import Image
    g = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    b = Image.fromarray(g).point(lambda v: 255 if v > 150 else 0).convert("1")
    bio = io.BytesIO()
    b.save(bio, "TIFF", compression="group4", dpi=(200, 200))
    return pymupdf.open(stream=bio.getvalue(), filetype="tiff").convert_to_pdf()


def digital_pdf(lines):
    import pymupdf
    doc = pymupdf.open()
    pg = doc.new_page()
    for i, t in enumerate(lines):
        pg.insert_text((72, 72 + 18 * i), t, fontsize=11)
    return doc.tobytes()


def scenarios():
    """[(grupi, emri, numri_i_vertete, pritja, arsyeja_e_pritur, funksioni -> pdf bytes)].
    pritja: OK = duhet lexuar; KONTROLL = s'duhet pranuar; S = cdo gje pervec numrit te gabuar."""
    S = []

    def add(g, n, truth, exp, reason, fn):
        S.append((g, n, truth, exp, reason, fn))

    for key in C.KEYS:
        truth = C.TRUTH[key]
        img = lambda k=key: C._ORIG[k]  # noqa: E731
        R = lambda name, k=key: np.random.default_rng(zlib.crc32(f"{k}|{name}".encode()))  # noqa: E731
        pdf = C.pdf_from_img
        for ci, col in enumerate([(160, 60, 40), (40, 40, 200), (30, 30, 30)]):
            for oi, off in enumerate([(0, 0), (60, -40), (-90, 70)]):
                n = f"{key} vule ngjyra{ci} pozicioni{oi}"
                add("A2 vule", n, truth, "S", None,
                    lambda k=key, c=col, o=off, n=n: pdf(stamp(img(k), k, R(n, k), c, 0.75, o)))
        for i in range(3):
            for over in (False, True):
                n = f"{key} {'mbi numer' if over else 'prane'} {i}"
                add("A2 shkrim dore", n, truth, "S", None,
                    lambda k=key, n=n, ov=over: pdf(handwriting(img(k), k, R(n, k), ov)))
        for ci, col in enumerate([(0, 235, 255), (120, 255, 120), (230, 150, 255)]):
            add("A2 marker", f"{key} ngjyra{ci}", truth, "OK", None,
                lambda k=key, c=col: pdf(highlighter(img(k), k, None, c)))
        for i in range(2):
            add("A2 palosje", f"{key} {i}", truth, "S", None, lambda k=key, i=i: pdf(fold(img(k), k, R(f"f{i}", k))))
            add("A2 vrime", f"{key} {i}", truth, "S", None, lambda k=key, i=i: pdf(punch(img(k), k, R(f"p{i}", k))))
        for where in ("rresht-nen-titull", "afer", "larg"):
            # Kur vendi i numrit dihet, programi lexon vetem zonen e tij: nje "NR." tjeter larg saj s'shihet
            # (numri i zones lexohet sakte); duhet vetem qe emri te mos dale i gabuar.
            exp = "S" if where != "afer" and os.environ.get("STRES_MENYRA") == "programi" else "KONTROLL"
            add("A2 numer i dyte NR", f"{key} {where}", truth, exp, "disa numra",
                lambda k=key, w=where: pdf(second_nr(img(k), k, w)))
        add("A2 numer i dyte NR", f"{key} i njejti numer dy here", truth, "S", None,
            lambda k=key, t=truth: pdf(second_nr(img(k), k, "larg", t)))
        # A3 teksti i skanerit
        wrong = truth[:-1] + str((int(truth[-1]) + 1) % 10)
        add("A3 tekst skaneri", f"{key} tekst i sakte", truth, "OK", None,
            lambda k=key, t=truth: pdf(img(k), text=f"NR. {t}"))
        add("A3 tekst skaneri", f"{key} tekst i gabuar", truth, "KONTROLL", "teksti i PDF",
            lambda k=key, t=wrong: pdf(img(k), text=f"NR. {t}"))
        add("A3 tekst skaneri", f"{key} tekst pa numer", truth, "OK", None,
            lambda k=key: pdf(img(k), text="FATURA TATIMORE"))
        add("A3 tekst skaneri", f"{key} imazh i palexueshem + tekst", truth, "KONTROLL", "s'u konfirmua",
            lambda k=key, t=truth: pdf(cv2.GaussianBlur(img(k), (0, 0), 6), text=f"NR. {t}"))
        # A4 llojet e PDF-ve
        for name, kw in [("1-bit PNG", dict(fmt="png1")), ("gri JPEG", dict(fmt="gray")),
                         ("CMYK JPEG", dict(fmt="cmyk")), ("PNG me ngjyra", dict(fmt="png")),
                         ("JPEG2000", dict(fmt="jp2")), ("4 rripa", dict(strips=4)),
                         ("faqe /Rotate 90", dict(rotate=90)), ("faqe /Rotate 270", dict(rotate=270)),
                         ("imazh me buze 8%", dict(margin=0.08)), ("faqe A4 e madhe", dict(page_size=(1190, 842)))]:
            add("A4 lloji i PDF", f"{key} {name}", truth, "OK", None, lambda k=key, kw=kw: pdf(img(k), **kw))
        for dpi in (100, 150, 300, 600):
            f = dpi / 200
            add("A4 lloji i PDF", f"{key} {dpi} dpi", truth, "OK", None,
                lambda k=key, f=f: pdf(cv2.resize(img(k), None, fx=f, fy=f,
                                                  interpolation=cv2.INTER_AREA if f < 1 else cv2.INTER_CUBIC)))
        add("A4 lloji i PDF", f"{key} TIFF G4 (faks)", truth, "OK", None, lambda k=key: tiff_g4_pdf(img(k)))
        add("A4 lloji i PDF", f"{key} 2 faqe (numri ne te paren)", truth, "OK", None,
            lambda k=key: pdf(img(k), extra_pages=[lambda d: d.new_page()]))
        add("A4 lloji i PDF", f"{key} faqja e pare bosh", truth, "KONTROLL", None,
            lambda k=key: pdf(img(k), first_blank=True))
        # B numri i prere ne cdo skaj, ne cdo drejtim te faqes
        for edge in ("lart", "poshte", "djathtas", "majtas"):
            for frac in (0.05, 0.3):
                for r in (0, 1, 2, 3):
                    add("B numer i prere", f"{key} {edge} {int(frac * 100)}% rrot{r * 90}", truth, "KONTROLL", None,
                        lambda k=key, e=edge, fr=frac, r=r: pdf(np.ascontiguousarray(
                            np.rot90(cut_edge(img(k), k, e, fr), r))))
    add("A3 PDF dixhitale", "nje numer", "1-2/0274807", "OK", None,
        lambda: digital_pdf(["FATURA", "NR. 1-2/0274807", "Data 12.03.2026"]))
    add("A3 PDF dixhitale", "dy numra te ndryshem", "1-2/0274900", "KONTROLL", "disa numra",
        lambda: digital_pdf(["FATURA KORRIGJUESE NR. 1-2/0274900", "per faturen NR. 1-2/0274807"]))
    add("A3 PDF dixhitale", "i njejti numer dy here", "1-2/0274807", "OK", None,
        lambda: digital_pdf(["NR. 1-2/0274807", "Ref: NR. 1-2/0274807"]))
    return S


_SCEN = None


# =============================================================== punet
def judge(r, truth):
    """(rezultati si ne program, rezultati i leximit vetem, arsyeja).
    Programi kontrollon edhe formatin (seria + numri i shifrave) kundrejt faturave te tjera; ketu si ne
    nje instalim te ri pa histori: formati fillestar i programit."""
    raw = C.status(r, truth)
    if r.number and r.verified and P.DEFAULT_SERIES:
        n = len(P.to_filename(r.number)) - len(".pdf")
        pre = r.number.rsplit("/", 1)[0]
        if n != P.DEFAULT_DIGITS or pre != P.DEFAULT_SERIES:
            return "KONTROLL", raw, f"formati {pre}/ me {n} shifra ndryshon nga i zakonshmi"
    return raw, raw, r.error


def std_format(num):
    return len(P.to_filename(num)) - 4 == P.DEFAULT_DIGITS and num.rsplit("/", 1)[0] == P.DEFAULT_SERIES


def job(a):
    kind = a[0]
    if kind == "demtime":
        _, cat, li, key, seed = a
        im, _, q = C.make(cat, li, key, seed)
        r = C.read_pdf(C.pdf_from_img(im, q=q), key)
        st, raw, why = judge(r, C.TRUTH[key])
        return dict(pjesa=kind, grupi=cat, skenari=f"{key} niveli {li + 1} v{seed}", pritja="S",
                    rezultati=st, leximi=raw, lexuar=r.number or "", arsyeja=why, sek=round(r.seconds, 2))
    if kind == "sintetike":
        _, num, base, cat, li = a
        key = synth_key(num, base)
        if cat is None:
            im, q = C._ORIG[key], 85
        else:
            im, _, q = C.make(cat, li, key, 0)
        r = C.read_pdf(C.pdf_from_img(im, q=q), key)
        st, raw, why = judge(r, num)
        # Numrat me format tjeter (4-2/, 6 shifra...) ne nje instalim te ri shkojne per kontroll heren e pare.
        exp = "OK" if cat is None and std_format(num) else "S"
        return dict(pjesa=kind, grupi=cat or "I paster", skenari=f"{num} ({base}) niveli {li + 1}",
                    pritja=exp, rezultati=st, leximi=raw, lexuar=r.number or "", arsyeja=why,
                    sek=round(r.seconds, 2))
    global _SCEN
    if _SCEN is None:
        _SCEN = scenarios()
    grp, name, truth, exp, reason, fn = _SCEN[a[1]]
    key = next((k for k in C.KEYS if name.startswith(k + " ")), None)
    r = C.read_pdf(fn(), key)
    st, raw, why = judge(r, truth)
    return dict(pjesa=kind, grupi=grp, skenari=name, pritja=exp, rezultati=st, leximi=raw,
                lexuar=r.number or "", arsyeja=why, sek=round(r.seconds, 2), _reason=reason)


def verdict(r):
    got, exp = r["rezultati"], r["pritja"]
    if got == "GABIM":
        return "DESHTOI: numer i gabuar"
    if exp == "OK" and got != "OK":
        return "DESHTOI: duhej lexuar"
    if exp == "KONTROLL" and got != "KONTROLL":
        return "DESHTOI: duhej per kontroll"
    if r.get("_reason") and got == "KONTROLL" and r["_reason"] not in r["arsyeja"]:
        return "DESHTOI: arsye tjeter"
    return "ok"


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("dosja", type=Path)
    ap.add_argument("--pjeset", default="demtime,sintetike,skenare")
    ap.add_argument("--shpejt", action="store_true", help="1 variant per demtim, 10 numra sintetike")
    ap.add_argument("--mini", action="store_true", help="vetem 3 raste per cdo lloj problemi (~5 min)")
    ap.add_argument("--dalja", type=Path, default=Path("stres_rezultatet"))
    ap.add_argument("--procese", type=int, default=2)
    ap.add_argument("--si-programi", action="store_true",
                    help="vendi i numrit dihet (si ne program pas fatures se pare)")
    a = ap.parse_args()
    if a.si_programi:
        os.environ["STRES_MENYRA"] = "programi"  # procesat "spawn" e trashegojne
    print("Menyra:", "si ne program (vendi i numrit dihet)" if a.si_programi else
          "rruga e plote (si fatura e pare, pa histori)")
    parts = a.pjeset.split(",")

    print("Faturat e testit:")
    samples = C.survey(a.dosja)
    if not samples:
        sys.exit("Asnje fature e lexueshme ne " + str(a.dosja))
    for k, n, b, _ in samples:
        print(f"  {k}: NR. {n}")
    keys = [s[0] for s in samples]
    jobs = []
    if "demtime" in parts:
        seeds = 1 if a.shpejt else 3
        if a.mini:  # niveli 2, 4 dhe 6 i cdo demtimi, secili ne nje fature tjeter
            jobs += [("demtime", c, li, keys[j % len(keys)], 0) for c in C.CATS for j, li in enumerate((1, 3, 5))]
        else:
            jobs += [("demtime", c, li, k, s) for c in C.CATS for li in range(6) for k in keys for s in range(seeds)]
    if "sintetike" in parts:
        import synth as Y
        if a.mini:  # 3 numra te ndryshem per cdo kusht
            for ci, (cat, li) in enumerate(SYNTH_CONDS):
                for j in range(3):
                    num = Y.NUMBERS[(ci + 14 * j) % len(Y.NUMBERS)]
                    jobs.append(("sintetike", num, keys[(ci + j) % len(keys)], cat, li))
        else:
            nums = Y.NUMBERS[:10] if a.shpejt else Y.NUMBERS
            for i, num in enumerate(nums):
                for cat, li in SYNTH_CONDS:
                    for b in (keys if cat is None else [keys[i % len(keys)]]):
                        jobs.append(("sintetike", num, b, cat, li))
    if "skenare" in parts:
        C.KEYS[:] = keys  # vetem per numerimin; skenaret ndertohen ne procese
        for k, n, b, _ in samples:
            C.TRUTH[k], C.BOX[k] = n, b
        scen = scenarios()
        idx = list(range(len(scen)))
        if a.mini:  # 3 raste per cdo grup, te shperndara
            by = defaultdict(list)
            for i, it in enumerate(scen):
                by[it[0]].append(i)
            idx = [g[int(j * len(g) / 3)] for g in by.values() for j in range(min(3, len(g)))]
        jobs += [("skenare", i) for i in idx]
    print(f"{len(jobs)} lexime, {a.procese} procese...", flush=True)

    t0 = time.perf_counter()
    res = []
    threads = max(1, (os.cpu_count() or 2) // a.procese)
    import multiprocessing as mp
    # "spawn": fork pas ngarkimit te OpenVINO (te survey) e bllokon procesin.
    with ProcessPoolExecutor(a.procese, mp_context=mp.get_context("spawn"), initializer=C.init,
                             initargs=(threads, samples)) as ex:
        for i, r in enumerate(ex.map(job, jobs, chunksize=2), 1):
            r["vleresimi"] = verdict(r)
            res.append(r)
            if r["vleresimi"] != "ok":
                print(f"  {r['vleresimi']}: {r['pjesa']} | {r['grupi']} | {r['skenari']} | lexoi "
                      f"{r['lexuar'] or '-'} | {r['arsyeja']}", flush=True)
            if i % 100 == 0:
                print(f"  {i}/{len(jobs)}  {time.perf_counter() - t0:.0f}s", flush=True)

    a.dalja.mkdir(parents=True, exist_ok=True)
    cols = ["pjesa", "grupi", "skenari", "pritja", "rezultati", "leximi", "lexuar", "arsyeja", "sek",
            "vleresimi"]
    with open(a.dalja / "rezultatet.csv", "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        w.writerows(res)
    print(f"\nRezultatet ({time.perf_counter() - t0:.0f}s, {a.dalja / 'rezultatet.csv'}):")
    g = defaultdict(Counter)
    for r in res:
        c = g[(r["pjesa"], r["grupi"])]
        c[r["rezultati"]] += 1
        c["_d"] += r["vleresimi"] != "ok"
        c["_s"] += r["sek"]
        c["_n"] += 1
    for (p, gr), c in g.items():
        print(f"  {p:9} {gr:24} OK {c['OK']:4}  kontroll {c['KONTROLL']:4}  GABIM {c['GABIM']}"
              f"   {c['_s'] / c['_n']:.2f} s/fature" + (f"   deshtuan: {c['_d']}" if c["_d"] else ""))
    tot = Counter(r["rezultati"] for r in res)
    bad = sum(r["vleresimi"] != "ok" for r in res)
    raw_bad = sum(r["leximi"] == "GABIM" for r in res)
    print(f"(Leximi i nje fature vetem, pa kontrollin e formatit: GABIM {raw_bad}; "
          f"kontrolli i formatit i kap: {raw_bad - tot['GABIM']})")
    print(f"GJITHSEJ: OK {tot['OK']}, kontroll {tot['KONTROLL']}, GABIM {tot['GABIM']}; "
          f"skenare qe s'u sollen si duhet: {bad}")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
