"""Testet e skedareve dhe nderprerjeve (C).

    python tests/test_files.py DOSJA_ME_FATURA

DOSJA_ME_FATURA: disa fatura te verteta PDF (s'ruhen ne repo). Testet punojne ne kopje ne nje
dosje te perkohshme; origjinalet kontrollohen me hash ne fund.
"""
import hashlib
import multiprocessing as mp
import os
import shutil
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import pdf_rename as P  # noqa: E402

SAMPLES: list[Path] = []


def _h(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def _fresh(tmp: Path, name="in") -> Path:
    d = tmp / name
    d.mkdir()
    for s in SAMPLES:
        shutil.copy2(s, d / s.name)
    return d


def _run(d: Path, out=None, **kw):
    rows = []
    s = P.process_folder(d, out, zones_file=None, on_result=lambda r, i, n: rows.append(r), **kw)
    return s, rows


def _hashes(d: Path):
    return {p.name: _h(p) for p in d.iterdir() if p.is_file()}


# ------------------------------------------------------------------ testet
def test_basic_and_originals(tmp):
    d = _fresh(tmp)
    before = _hashes(d)
    s, rows = _run(d)
    assert s.total == len(SAMPLES) == len(rows), (s.total, len(rows))
    assert _hashes(d) == before, "origjinalet ndryshuan!"
    out = d / "renamed"
    for r in rows:
        assert (out / r.new_name).exists(), r
        assert _h(out / r.new_name) == _h(d / r.file), "kopja s'eshte identike"
    # cdo fature ne raport
    rep = (out / "raporti.csv").read_text(encoding="utf-8-sig")
    for s_ in SAMPLES:
        assert s_.name in rep
    # ekzekutimi i dyte: asgje e re, asgje e prishur
    n_before = sorted(p.name for p in out.iterdir())
    s2, rows2 = _run(d)
    assert all(r.new_name == "(ekziston)" for r in rows2 if r.status == "OK"), rows2
    assert sorted(p.name for p in out.iterdir()) == n_before
    return f"{s.ok} OK, {s.review} kontroll; ekzekutimi i dyte s'krijoi kopje te reja"


def test_interrupted_copy(tmp):
    """Nderprerje gjate kopjimit: s'mbetet PDF e cungetuar me emrin e sakte; .part fshihet me vone."""
    d = _fresh(tmp)
    real = shutil.copy2
    calls = {"n": 0}

    def broken(src, dst, *a, **k):
        calls["n"] += 1
        if calls["n"] == 2:
            with open(src, "rb") as f, open(dst, "wb") as g:
                g.write(f.read(1000))  # gjysme kopje, pastaj "ikën korrenti"
            raise KeyboardInterrupt
        return real(src, dst, *a, **k)

    P.shutil.copy2 = broken
    try:
        try:
            _run(d)
            raise AssertionError("nderprerja s'u perhap")
        except KeyboardInterrupt:
            pass
    finally:
        P.shutil.copy2 = real
    out = d / "renamed"
    for p in out.glob("*.pdf"):
        assert p.stat().st_size > 1000, f"PDF e cungetuar me emer final: {p.name}"
    # nje .part i mbetur (si pas nje mbylljeje te forte) fshihet ne fillim te punes tjeter
    (out / f"0000000.pdf.123{P.PART}").write_bytes(b"x" * 10)
    s, rows = _run(d)
    assert not list(out.glob("*" + P.PART)), "mbeti .part"
    assert len(list(out.glob("*.pdf"))) == len(SAMPLES), sorted(p.name for p in out.iterdir())
    return "pas nderprerjes: 0 PDF te cungetuara, .part u fshi, ekzekutimi i dyte i plotesoi"


def test_copy_error_continues(tmp):
    """Disk plot / pa leje per nje fature: ajo shkon per kontroll, te tjerat kopjohen."""
    d = _fresh(tmp)
    real = shutil.copy2
    bad = SAMPLES[0].name

    def full(src, dst, *a, **k):
        if Path(src).name == bad:
            raise OSError(28, "No space left on device")
        return real(src, dst, *a, **k)

    P.shutil.copy2 = full
    try:
        s, rows = _run(d)
    finally:
        P.shutil.copy2 = real
    r = next(r for r in rows if r.file == bad)
    assert r.status == "REVIEW" and "kopja s'u krijua" in r.error and r.new_name == "", r
    assert len(rows) == len(SAMPLES)
    assert all((d / "renamed" / r.new_name).exists() for r in rows if r.new_name)
    return f"'{r.error}' per 1 fature, {len(rows) - 1} te tjerat u kopjuan"


def test_locked_report(tmp):
    """raporti.csv i hapur ne Excel (i kycur): shkruhet raporti (2).csv."""
    d = _fresh(tmp)
    import builtins
    real_open = builtins.open

    def locked(file, mode="r", *a, **k):
        if str(file).endswith("raporti.csv") and "w" in mode:
            raise PermissionError(13, "Permission denied")
        return real_open(file, mode, *a, **k)

    builtins.open = locked
    try:
        s, rows = _run(d)
    finally:
        builtins.open = real_open
    assert s.report and s.report.name == "raporti (2).csv", s.report
    return "raporti u shkrua si 'raporti (2).csv'"


def test_odd_files(tmp):
    d = _fresh(tmp)
    src = SAMPLES[0]
    shutil.copy2(src, d / "FATURA_E_MADHE.PDF")
    shutil.copy2(src, d / "faturë çështje ëë 日本.pdf")
    (d / "bosh.pdf").write_bytes(b"")
    (d / "s_eshte_pdf.pdf").write_bytes(b"PK\x03\x04 kjo eshte nje zip" * 50)
    (d / "e_prere.pdf").write_bytes(src.read_bytes()[:5000])
    (d / "shenim.txt").write_text("jo pdf")
    s, rows = _run(d)
    by = {r.file: r for r in rows}
    assert "shenim.txt" not in by
    for n in ("bosh.pdf", "s_eshte_pdf.pdf", "e_prere.pdf"):
        assert by[n].status == "REVIEW" and by[n].error, by[n]
        assert (d / "renamed" / by[n].new_name).exists()
    # kopje identike te nje fature -> numri i perseritur -> per kontroll
    for n in ("FATURA_E_MADHE.PDF", "faturë çështje ëë 日本.pdf"):
        assert n in by and by[n].number, by.get(n)
        assert by[n].status == "REVIEW" and by[n].duplicate, by[n]
    return ("bosh / jo-PDF / e prere -> kontroll me arsye; .PDF dhe emer unicode u lexuan; "
            "kopjet e se njejtes fature -> 'numer i perseritur'")


def _crash_on_marked(path):
    if "RRUZO" in Path(path).name:
        os._exit(3)  # si nje rrezim i librarise (p.sh. nga nje PDF e keqe)
    return P._work(path)


def test_worker_crash(tmp):
    d = _fresh(tmp)
    files = sorted(d.glob("*.pdf"))
    crash = d / "RRUZO.pdf"
    shutil.copy2(files[0], crash)
    order = files[:1] + [crash] + files[1:] + files  # shume ne radhe ne momentin e rrezimit
    res = list(P.run_files(order, workers=2, threads=1, work=_crash_on_marked))
    assert [Path(r.src).name for r in res] == [p.name for p in order], "rendi/numri ndryshoi"
    bad = [r for r in res if "rrëzua" in r.error]
    assert [Path(r.src).name for r in bad] == ["RRUZO.pdf"], [(r.src, r.error) for r in bad]
    good = [r for r in res if Path(r.src).name != "RRUZO.pdf"]
    assert all(r.number for r in good), [(r.src, r.error) for r in good if not r.number]
    return f"vetem fatura qe rrezon procesin u shenua; {len(good)} te tjerat u lexuan, ne rend"


def _parallel_run(d, out):
    P.process_folder(d, out, zones_file=None)


def test_two_windows(tmp):
    """Dy dritare te programit ne te njejten dosje njekohesisht."""
    d = _fresh(tmp)
    out = d / "renamed"
    ctx = mp.get_context("spawn")
    ps = [ctx.Process(target=_parallel_run, args=(d, out)) for _ in range(2)]
    for p in ps:
        p.start()
    for p in ps:
        p.join(600)
        assert p.exitcode == 0, p.exitcode
    pdfs = sorted(out.glob("*.pdf"))
    assert not list(out.glob("*" + P.PART))
    src_h = {_h(s) for s in SAMPLES}
    assert {_h(p) for p in pdfs} == src_h, "kopje te prishura"
    assert len(pdfs) == len(SAMPLES), [p.name for p in pdfs]
    return f"{len(pdfs)} kopje, asnje e dyfishte apo e prishur"


def test_dry_run(tmp):
    d = _fresh(tmp)
    s, rows = _run(d, dry_run=True)
    assert not (d / "renamed").exists() and len(rows) == len(SAMPLES)
    return "provë pa kopje: s'u krijua asgje"


def test_same_output_rejected(tmp):
    d = _fresh(tmp)
    try:
        P.process_folder(d, d, zones_file=None)
    except ValueError:
        return "dosja e daljes = dosja e faturave -> refuzohet"
    raise AssertionError("u pranua")


TESTS = [test_basic_and_originals, test_interrupted_copy, test_copy_error_continues, test_locked_report,
         test_odd_files, test_worker_crash, test_two_windows, test_dry_run, test_same_output_rejected]


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    src = Path(sys.argv[1])
    SAMPLES[:] = sorted(p for p in src.iterdir() if p.suffix.lower() == ".pdf")[:4]
    assert SAMPLES, "s'ka PDF ne " + str(src)
    before = {p: _h(p) for p in SAMPLES}
    failed = 0
    for t in TESTS:
        with tempfile.TemporaryDirectory() as tmp:
            try:
                print(f"OK    {t.__name__}: {t(Path(tmp))}", flush=True)
            except Exception as e:  # noqa: BLE001
                import traceback
                traceback.print_exc()
                print(f"DESH. {t.__name__}: {e!r}", flush=True)
                failed += 1
    assert {p: _h(p) for p in SAMPLES} == before, "faturat burim ndryshuan!"
    print("TE GJITHA OK" if not failed else f"{failed} DESHTUAN")
    sys.exit(1 if failed else 0)
