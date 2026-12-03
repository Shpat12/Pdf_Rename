#!/usr/bin/env python3
"""
benchmark.py - Krahason te gjitha pajisjet (CPU / OpenVINO / GPU) dhe modelet
(PP-OCRv6 small / tiny) ne faturat tuaja. Nuk kopjon e nuk riemerton asgje.

    python benchmark.py C:\\Faturat
    python benchmark.py C:\\Faturat --full-page      # shto edhe OCR ne gjithe faqen
    python benchmark.py C:\\Faturat --limit 100

Rezultati: tabele ne ekran + benchmark_rezultatet.csv
"""
from __future__ import annotations

import argparse
import csv
import sys
import time
from pathlib import Path

import pdf_rename as P


def run_config(files, device, model, full_page, workers):
    w, th = P.plan_workers(device, len(files), workers)
    t0 = time.perf_counter()
    first = None
    res = []
    for r in P.run_files(files, device, model, w, th, full_page=full_page):
        if first is None:
            first = time.perf_counter()
        res.append(r)
    end = time.perf_counter()
    total = end - t0
    # Koha pa ngarkimin e modelit dhe faturen e pare (kur ka mjaft fatura).
    steady = (end - first) / (len(files) - 1) if len(files) > 1 else total
    return res, total, steady, f"{w}x{th}"


def main():
    ap = argparse.ArgumentParser(description="Krahaso CPU / OpenVINO / GPU ne faturat tuaja.")
    ap.add_argument("input", type=Path, help="Dosja me PDF")
    ap.add_argument("--limit", type=int, default=0, help="Sa fatura te perdoren (default: te gjitha)")
    ap.add_argument("--full-page", action="store_true",
                    help="Shto edhe matjen me OCR ne gjithe faqen (ketu GPU-ja ka me shume perparesi)")
    ap.add_argument("--full-limit", type=int, default=20, help="Sa fatura per matjen me gjithe faqen")
    ap.add_argument("--models", default="small,tiny", help="p.sh. small ose small,tiny")
    ap.add_argument("--devices", default="", help="p.sh. cuda,openvino (default: te gjitha qe punojne)")
    ap.add_argument("--workers", type=int, default=0, help="Procese paralele (default: auto)")
    args = ap.parse_args()

    files, _ = P.list_pdfs(args.input)
    files = [f for f in files if "renamed" not in f.parts and "_REVIEW" not in f.parts]
    if args.limit:
        files = files[:args.limit]
    if not files:
        sys.exit("S'ka PDF.")

    # Vetem pajisjet qe punojne VERTET (p.sh. CUDA i instaluar por pa driver -> hiqet).
    wanted = [d.strip() for d in args.devices.split(",") if d.strip()] or list(P.available_devices())
    devices = [d for d in wanted if P.resolve_device(d, quiet=True) == d]
    skipped = [d for d in wanted if d not in devices]
    models = [m.strip() for m in args.models.split(",") if m.strip()]

    print(f"{len(files)} fatura | pajisjet: {', '.join(P.DEVICE_LABEL[d] for d in devices)}"
          + (f" | nuk punojne: {', '.join(skipped)}" if skipped else ""))
    print("Rrotullimi i pare i cdo konfigurimi perfshin ngarkimin e modelit.")
    if len(files) < 20:
        print(f"KUJDES: vetem {len(files)} fatura. Kohet do te dominohen nga ngarkimi i modelit dhe "
              "kolona 's/fature pa ngarkim' nuk eshte e besueshme. Perdor te pakten 50 fatura "
              "(mund te jene kopje te te njejtave).")
    print()

    configs = [(d, m, False, files) for d in devices for m in models]
    if args.full_page:
        configs += [(d, m, True, files[:args.full_limit]) for d in devices for m in models]

    rows, baseline = [], {}
    for device, model, full, fs in configs:
        mode = "faqe e plote" if full else "normal (crop)"
        print(f"... {P.DEVICE_LABEL[device]:22} {model:5} {mode:14} ({len(fs)} fatura)", flush=True)
        try:
            res, total, steady, wk = run_config(fs, device, model, full, args.workers)
        except Exception as e:  # noqa: BLE001
            print(f"    GABIM: {type(e).__name__}: {e}")
            continue
        nums = {r.src: r.number for r in res}
        if not baseline:
            baseline = nums  # konfigurimi i pare eshte reference per krahasim
        diff = sum(1 for k, v in nums.items() if k in baseline and baseline[k] != v)
        ok = sum(1 for r in res if r.number and r.verified)
        rows.append([P.DEVICE_LABEL[device], model, mode, wk, len(fs), ok, len(fs) - ok, diff,
                     round(total, 1), round(total / len(fs), 3), round(steady, 3)])

    head = ["pajisja", "modeli", "menyra", "procese", "fatura", "OK", "REVIEW",
            "ndryshe nga i pari", "koha totale (s)", "s/fature", "s/fature pa ngarkim"]
    print("\n| " + " | ".join(head) + " |")
    print("|" + "---|" * len(head))
    for r in rows:
        print("| " + " | ".join(map(str, r)) + " |")
    with open("benchmark_rezultatet.csv", "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(head)
        w.writerows(rows)
    print("\nRuajtur: benchmark_rezultatet.csv")
    print("'ndryshe nga i pari' duhet te jete 0: te gjitha pajisjet duhet te lexojne te njejtat numra.")


if __name__ == "__main__":
    main()
