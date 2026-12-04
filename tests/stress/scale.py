"""Pune e madhe: N fatura me numra te ndryshem (sintetike nga faturat e testit), si ne program:
koha, memoria e te gjitha proceseve, "Ndalo" pas 100 faturave, rinisja, numra te gabuar.

    python tests/stress/scale.py DOSJA_ME_FATURA N DOSJA_PUNE
"""
import collections
import sys
import threading
import time
from pathlib import Path

import cv2
import numpy as np
import pymupdf

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common as C  # noqa: E402

P = C.P


def make_set(samples, d: Path, n: int):
    import synth as Y
    d.mkdir(parents=True, exist_ok=True)
    pages = {k: P.load_page(Path(path))[1] for k, _, _, path in samples}
    truth = {}
    for i in range(n):
        key, orig_num, box, _ = samples[i % len(samples)]
        num = f"1-2/{3000000 + i * 7919 % 999983:07d}"
        img, _ = Y.replace_number(pages[key], box, "NR. " + num, "NR. " + orig_num, np.random.default_rng(i))
        buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 80])[1].tobytes()
        doc = pymupdf.open()
        pg = doc.new_page(width=img.shape[1] * 72 / 200, height=img.shape[0] * 72 / 200)
        pg.insert_image(pg.rect, stream=buf)
        name = f"skan_{i:05d}.pdf"
        doc.save(d / name)
        truth[name] = num
    return truth


class Mem(threading.Thread):
    """Memoria maksimale e programit + proceseve te tij (RSS)."""

    def __init__(self):
        super().__init__(daemon=True)
        self.peak, self.go = 0, True

    def run(self):
        import psutil
        me = psutil.Process()
        while self.go:
            try:
                tot = me.memory_info().rss + sum(c.memory_info().rss for c in me.children(recursive=True))
                self.peak = max(self.peak, tot)
            except psutil.Error:
                pass
            time.sleep(0.5)


def main():
    src_dir, n, root = Path(sys.argv[1]), int(sys.argv[2]), Path(sys.argv[3])
    samples = C.survey(src_dir)
    src, out, zones = root / "fatura", root / "kopjet", root / "zonat.json"
    t0 = time.perf_counter()
    truth = make_set(samples, src, n)
    print(f"{n} fatura gati ({time.perf_counter() - t0:.0f}s)", flush=True)

    # 1) "Ndalo" pas 100 faturave
    cnt = [0]
    t1 = time.perf_counter()
    stop_t = {}

    def on_result(r, i, k):
        cnt[0] = i
        if i == 100:
            stop_t["t"] = time.perf_counter()
    s = P.process_folder(src, out, zones_file=zones, on_result=on_result, should_stop=lambda: cnt[0] >= 100)
    lag = time.perf_counter() - stop_t["t"]
    print(f"Ndalo: u ndal pas {cnt[0]} faturave ({time.perf_counter() - t1:.0f}s); "
          f"mbyllja pas shtypjes: {lag:.1f}s; stopped={s.stopped}", flush=True)
    made1 = len(list(out.glob("*.pdf")))

    # 2) Rinisja per gjithe dosjen, me matje memorie
    m = Mem()
    m.start()
    rows, info = [], {}
    t2 = time.perf_counter()
    s = P.process_folder(src, out, zones_file=zones, on_result=lambda r, i, k: rows.append(r),
                         on_start=lambda k, lab, w, th: info.update(procese=w, thread=th))
    el = time.perf_counter() - t2
    m.go = False
    st = collections.Counter(r.status for r in rows)
    wrong = [r for r in rows if r.status == "OK" and r.number != truth[r.file]]
    existed = sum(r.new_name == "(ekziston)" for r in rows)
    print(f"Rinisja: {len(rows)} fatura ne {el:.0f}s ({el / len(rows):.2f} s/fature, {info}); "
          f"OK {st['OK']}, kontroll {st['REVIEW']}, GABIM {len(wrong)}; "
          f"{existed} ishin kopjuar para ndalimit (nga {made1})", flush=True)
    print(f"Memoria maksimale (te gjitha proceset): {m.peak / 2**20:.0f} MB", flush=True)
    for r in rows:
        if r.status != "OK":
            print("  kontroll:", r.file, r.number, r.error)
    for r in wrong:
        print("  GABIM:", r.file, r.number, "duhej", truth[r.file])
    n_pdf = len(list(out.glob("*.pdf")))
    parts = len(list(out.glob("*" + P.PART)))
    print(f"Kopje ne dalje: {n_pdf} (pritet {n}); skedare .part: {parts}")
    ok = not wrong and n_pdf == n and not parts and s.total == n
    print("OK" if ok else "DESHTOI")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
