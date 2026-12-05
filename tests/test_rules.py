"""Rregullat e process_folder (B) pa OCR: leximet zevendesohen me rezultate te sajuara.

    python tests/test_rules.py
"""
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import pdf_rename as P  # noqa: E402


def _job(numbers, zones=None, files=None):
    """numbers: liste numrash (ose None = i palexueshem). Kthen {skedari: Row}."""
    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp) / "in"
        d.mkdir()
        names = files or [f"f{i:03d}.pdf" for i in range(len(numbers))]
        for i, n in enumerate(names):
            (d / n).write_bytes(b"%PDF-1.4 fature " + str(i).encode())
        by_file = dict(zip(names, numbers))

        def fake(files, *a, **k):
            for f in files:
                num = by_file[Path(f).name]
                yield P.Result(src=str(f), number=num, verified=bool(num), score=0.99, method="roi",
                               box=(0.7, 0.3, 0.75, 0.5), error="" if num else "numri nuk u gjet")
        real = P.run_files
        P.run_files = fake
        rows = {}
        try:
            zf = Path(tmp) / "zonat.json"
            if zones:
                P.save_zones([], {}, zf, zones)
            P.process_folder(d, zones_file=zf, on_result=lambda r, i, n: rows.__setitem__(r.file, r))
            return rows, P.load_zones(zf)[2], sorted(p.name for p in (d / "renamed").glob("*.pdf"))
        finally:
            P.run_files = real


def test_digit_count_first_run():
    nums = [f"1-2/02748{i:02d}" for i in range(10)] + ["1-2/027480"]  # i fundit: 6 shifra (i prere)
    rows, ndig, _ = _job(nums)
    bad = rows["f010.pdf"]
    assert bad.status == "REVIEW" and "6 shifra, zakonisht 7" in bad.error, bad
    assert all(r.status == "OK" for k, r in rows.items() if k != "f010.pdf")
    assert ndig == 7


def test_digit_count_remembered():
    # Pune e re me vetem 1 fature, por pune e meparshme mesoi 7 shifra -> 6 shifra per kontroll.
    rows, _, _ = _job(["1-2/027480"], zones=7)
    assert rows["f000.pdf"].status == "REVIEW", rows


def test_digit_count_series_change():
    # Seria e re ka 8 shifra: pas disa faturave rregulli pershtatet (s'i con te gjitha per kontroll).
    nums = [f"1-2/1{i:07d}" for i in range(20)]
    rows, ndig, _ = _job(nums, zones=7)
    ok = sum(r.status == "OK" for r in rows.values())
    assert ok >= 16, ok
    assert ndig == 8


def test_digit_count_mixed():
    # Dosje me dy seri (7 dhe 6 shifra, gati gjysme per gjysme): s'ka "zakonisht" -> asnje kontroll nga ky rregull.
    nums = [f"1-2/02748{i:02d}" if i % 2 else f"4-2/0274{i:02d}" for i in range(20)]
    saved = P.DEFAULT_DIGITS, P.DEFAULT_SERIES
    P.DEFAULT_DIGITS = P.DEFAULT_SERIES = None  # pa formatin fillestar
    try:
        rows, _, _ = _job(nums)
    finally:
        P.DEFAULT_DIGITS, P.DEFAULT_SERIES = saved
    assert all("shifra" not in r.error for r in rows.values()), [r.error for r in rows.values()]


def test_series_misread():
    # "/" e lexuar si shifer: "1-2/7171717" -> "1-27/1717171" (7 shifra, por seria ndryshon) -> kontroll
    nums = [f"1-2/02748{i:02d}" for i in range(10)] + ["1-27/1717171"]
    rows, _, _ = _job(nums)
    bad = rows["f010.pdf"]
    assert bad.status == "REVIEW" and "seria 1-27/" in bad.error, bad
    assert all(r.status == "OK" for k, r in rows.items() if k != "f010.pdf")


def test_first_invoice_ever():
    # Instalim i ri, fatura e pare: "/" e fshehur -> "1-27/71717" -> kontroll (formati fillestar 1-2/ + 7)
    rows, _, _ = _job(["1-27/71717"])
    assert rows["f000.pdf"].status == "REVIEW", rows
    rows, _, _ = _job(["1-2/0274807"])
    assert rows["f000.pdf"].status == "OK", rows


def test_other_format_adapts():
    # Faturat e perdoruesit kane tjeter format (4-2/ + 6): vetem e para shkon per kontroll.
    rows, _, _ = _job([f"4-2/0274{i:02d}" for i in range(10)])
    assert sum(r.status == "REVIEW" for r in rows.values()) <= 1, [r.error for r in rows.values()]


def test_series_remembered_and_change():
    with tempfile.TemporaryDirectory() as tmp:
        zf = Path(tmp) / "z.json"
        P.save_zones([], {}, zf, 7, "1-2")
        assert P.load_zones(zf)[3] == "1-2"
    # seri e re e qendrueshme (4-2/) pas punes me 1-2/: pershtatet pas pak faturash
    nums = [f"4-2/02748{i:02d}" for i in range(20)]
    rows, _, _ = _job(nums, zones=7)
    assert sum(r.status == "OK" for r in rows.values()) >= 16


def test_duplicates():
    nums = ["1-2/0274807", "1-2/0274807", "4-2/0274807", "1-2/0274808"]
    saved = P.DEFAULT_DIGITS, P.DEFAULT_SERIES
    P.DEFAULT_DIGITS = P.DEFAULT_SERIES = None  # vetem rregulli i dyfishave
    try:
        rows, _, out = _job(nums)
    finally:
        P.DEFAULT_DIGITS, P.DEFAULT_SERIES = saved
    assert rows["f000.pdf"].status == "OK"
    assert rows["f001.pdf"].duplicate and "përsëritur" in rows["f001.pdf"].error
    assert rows["f002.pdf"].duplicate and "është marrë nga" in rows["f002.pdf"].error
    assert rows["f003.pdf"].status == "OK"
    assert out == ["0274807.pdf", "0274808.pdf", "f001_Per_Kontroll.pdf", "f002_Per_Kontroll.pdf"], out


def test_unread_keeps_old_name():
    rows, _, out = _job([None, "1-2/0274807"], files=["skan 12.pdf", "skan 13.pdf"])
    assert rows["skan 12.pdf"].new_name == "skan 12_Per_Kontroll.pdf"
    assert out == ["0274807.pdf", "skan 12_Per_Kontroll.pdf"]


def test_second_model_missing():
    # Pa modelin e dyte programi punon dhe s'provon ta shkarkoje.
    real = P.second_model_path
    P.second_model_path = lambda: None
    try:
        assert P.make_second_engine() is None
    finally:
        P.second_model_path = real
    ex = P.Extractor(engine=None, second_opinion=lambda: None)
    assert ex._second_read(None, (0, 0, 1, 1), "1-2/0274807") is None


def test_workers_follow_ram():
    # PC me 4 GB RAM: nje proces OCR (s'e fut ne swap); me 8+ GB: 2 procese.
    real_ram, real_cpu = P.total_ram_gb, P.os.cpu_count
    P.os.cpu_count = lambda: 16
    try:
        for ram, expect in [(4, 1), (8, 2), (16, 2), (None, 2)]:
            P.total_ram_gb = lambda r=ram: r
            assert P.plan_workers(500)[0] == expect, (ram, P.plan_workers(500))
        P.total_ram_gb = lambda: 4
        assert P.plan_workers(500)[1] >= 8  # me 1 proces perdoren thread-et e CPU-se
    finally:
        P.total_ram_gb, P.os.cpu_count = real_ram, real_cpu
    assert (P.total_ram_gb() or 1) > 0


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("OK", name)
    print("TE GJITHA OK")
