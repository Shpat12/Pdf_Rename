# pdf_rename: riemërtimi i faturave sipas numrit

Skripti lexon numrin e faturës (p.sh. `NR. 1-2/0274807`) nga PDF-të e skanuara
dhe krijon një kopje të secilës PDF me emrin e numrit të saj:

```
0274807.pdf  ->  renamed/NR. 1-2_0274807.pdf
```

> Shenja `/` **nuk lejohet** në emrat e skedarëve (as në Windows, as në Linux/Mac),
> prandaj zëvendësohet me `_`. Mund ta ndryshoni me `--sep -`.

## Hapat (Windows)

Duhet Python 3.10-3.12 (python.org, gjatë instalimit zgjidh "Add Python to PATH").

**1. Shkarko projektin**: në GitHub hap `Shpat12/Pdf_Rename`, zgjidh degën
`claude/nifty-darwin-9p0z71`, pastaj **Code -> Download ZIP** dhe hape ZIP-in. Ose me git:

```bash
git clone -b claude/nifty-darwin-9p0z71 https://github.com/Shpat12/Pdf_Rename.git
```

**2. Instalo** (në CMD/PowerShell, brenda dosjes `Pdf_Rename`):

```bash
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```

Herën e parë RapidOCR shkarkon modelet OCR (~31 MB, duhet internet). Pas kësaj punon pa internet.

**3. Testi**: duhet të shkruajë `OK`:

```bash
python tests\test_find_number.py
```

**4. Ekzekuto me CPU:**

```bash
python pdf_rename.py C:\Faturat --device cpu
```

**5. GPU NVIDIA**: zëvendëso onnxruntime me versionin GPU (sjell vetë CUDA + cuDNN):

```bash
pip uninstall -y onnxruntime
pip install "onnxruntime-gpu[cuda,cudnn]"
python -c "import onnxruntime as ort; print(ort.get_available_providers())"
```

Rreshti i fundit duhet të tregojë `CUDAExecutionProvider`. Pastaj:

```bash
python pdf_rename.py C:\Faturat --device gpu
```

Rreshti i parë i daljes tregon ku po punon: `pajisja: CUDA` (GPU) ose `pajisja: CPU`.
Nëse GPU-ja gjendet por CUDA/cuDNN s'punon, skripti e shkruan këtë dhe vazhdon me CPU.
Pas instalimit të `onnxruntime-gpu`, `--device cpu` vazhdon të punojë, kështu mund t'i krahasoni
të dyja në të njëjtën dosje (shih rreshtin `Koha:` në fund).

**GPU AMD/Intel (vetëm Windows):** `pip uninstall -y onnxruntime` + `pip install onnxruntime-directml`
pastaj `--device gpu` (do shfaqë `pajisja: DML`).

> Në Linux/Mac: `source .venv/bin/activate` në vend të `.venv\Scripts\activate`, dhe `/` në vend të `\`.

## Përdorimi

```bash
python pdf_rename.py C:\Faturat                      # kopjon te C:\Faturat\renamed
python pdf_rename.py C:\Faturat -o D:\Dalja           # dosje tjetër daljeje
python pdf_rename.py C:\Faturat --device gpu          # detyro GPU
python pdf_rename.py C:\Faturat --device cpu --workers 4
python pdf_rename.py C:\Faturat --move                # riemërto origjinalet në vend (pa kopje)
python pdf_rename.py C:\Faturat --dry-run             # vetëm shfaq, mos krijo asgjë
```

Në dalje:
* `NR. 1-2_0274807.pdf` …: faturat e lexuara dhe të verifikuara.
* `_REVIEW/`: faturat ku numri s'u gjet ose leximi s'u verifikua (kopje e origjinalit) për kontroll manual.
  Kur skripti s'është i sigurt, nuk e riemërton faturën, por e lë për kontroll.
* `raporti.csv`: për çdo faturë: numri, emri i ri, besueshmëria, metoda, koha.
* Nëse dy fatura kanë të njëjtin numër, e dyta merr ` (2)`. Nëse kopja ekziston tashmë (identike), anashkalohet.

## Si funksionon (saktësia + shpejtësia)

1. **Shtresa e tekstit**: nëse PDF-ja ka tekst (jo skanim), numri merret direkt me regex (~1 ms).
2. **Pa rasterizim**: JPEG-u i skanerit nxirret direkt nga PDF-ja.
3. **OCR vetëm aty ku duhet**: pasi gjendet numri në faturën e parë, skripti mban mend zonën
   dhe te faturat e tjera bën OCR vetëm në atë copë të vogël (~0.25 s/faturë). Nëse s'e gjen aty,
   provon 4 shiritat anësorë (koka e faturës), pastaj gjithë faqen. Kështu punon edhe me faqe
   të rrotulluara 90°/180°/270°, të anuara ose të zhvendosura.
4. **Ankora "NR."**: pranohet vetëm numri pas `NR.`, kështu nuk ngatërrohet me `201-85/201241`
   ose me datat. Gabimet tipike të OCR-së brenda shifrave (`O→0`, `l→1`, `S→5`, `B→8`) korrigjohen.
5. **Verifikim i dyfishtë**: zona e numrit lexohet sërish e zmadhuar 2x. Nëse dy leximet nuk
   përputhen, ose besueshmëria është < 0.80, fatura shkon te `_REVIEW`.
6. **Paralelizëm**: në CPU punojnë disa procese njëkohësisht. Në GPU punon një proces, dhe
   leximi i PDF-ve bëhet paralelisht në thread.

## Testet

Me 3 faturat origjinale + 26 variante (rrotullime 0/90/180/270°, anime ±3°, zhvendosje,
zhurmë, JPEG cilësi 40, 150 DPI) + PDF me tekst + PDF pa numër: **0 gabime**. 28/28 u lexuan
saktë dhe PDF-ja pa numër shkoi te `_REVIEW`.

Shpejtësia (CPU me 4 bërthama, pa GPU): **60 fatura në ~20 s (~0.33 s/faturë)**, duke përfshirë
ngarkimin e modelit. Me më shumë bërthama ose me GPU shkon edhe më shpejt.

```bash
python tests/test_find_number.py
```
