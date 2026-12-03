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

**2. Instalo**: zgjidh variantin sipas kompjuterit (në CMD/PowerShell, brenda dosjes `Pdf_Rename`):

| Kompjuteri | Skedari |
|---|---|
| Vetëm CPU (Intel/AMD) | `requirements.txt` |
| GPU **NVIDIA** | `requirements-nvidia.txt` (sjell vetë CUDA + cuDNN; duhet vetëm driver-i NVIDIA) |
| GPU **AMD/Intel** (ose NVIDIA) në Windows | `requirements-directml.txt` |

```bash
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements-nvidia.txt
```

> Mos i instalo dy variante në të njëjtin `.venv`: paketat `onnxruntime`, `onnxruntime-gpu` dhe
> `onnxruntime-directml` përplasen. Për variant tjetër krijo një `.venv` tjetër.
> Varianti GPU përmban edhe CPU-në, kështu mund t'i krahasosh të dyja në të njëjtin `.venv`.

Herën e parë RapidOCR shkarkon modelet OCR (duhet internet). Pas kësaj punon pa internet.

**3. Kontrollo pajisjet**: tregon çfarë sheh skripti dhe nëse OCR-ja punon vërtet në GPU:

```bash
python pdf_rename.py --check
```

Për NVIDIA duhet të shohësh `[OK ] GPU NVIDIA (CUDA) -> punon ne: CUDA`. Nëse shkruan `GABIM` ose
`punon ne: CPU`, zakonisht duhet përditësuar driver-i NVIDIA.

**4. Testi i regex-it**: duhet të shkruajë `OK`:

```bash
python tests\test_find_number.py
```

**5. Krahasimi CPU dhe GPU te faturat tuaja** (nuk kopjon e nuk riemërton asgjë):

```bash
python benchmark.py C:\Faturat --full-page
```

Mat çdo pajisje që punon (GPU, OpenVINO, CPU) me modelet `small` dhe `tiny`, dhe shkruan tabelën
dhe `benchmark_rezultatet.csv`. Kolona `ndryshe nga i pari` duhet të jetë **0**, pra të gjitha
pajisjet lexojnë të njëjtët numra. `--full-page` mat edhe OCR-në në gjithë faqen, ku GPU-ja ka
më shumë përparësi. Për rezultat të besueshëm përdor të paktën 50 fatura.

**6. Ekzekuto:**

```bash
python pdf_rename.py C:\Faturat
```

`--device auto` (default) zgjedh vetë: **CUDA > DirectML > OpenVINO > CPU**. Rreshti i parë i
daljes tregon pajisjen. Nëse GPU-ja është instaluar por s'punon, skripti e shkruan dhe vazhdon me CPU.

> Në Linux/Mac: `source .venv/bin/activate` në vend të `.venv\Scripts\activate`, dhe `/` në vend të `\`.

## Përdorimi

```bash
python pdf_rename.py C:\Faturat                      # kopjon te C:\Faturat\renamed
python pdf_rename.py C:\Faturat -o D:\Dalja           # dosje tjetër daljeje
python pdf_rename.py C:\Faturat --device gpu          # detyro GPU (CUDA ose DirectML)
python pdf_rename.py C:\Faturat --device cuda         # vetëm NVIDIA
python pdf_rename.py C:\Faturat --device openvino     # CPU me OpenVINO
python pdf_rename.py C:\Faturat --device cpu --workers 4
python pdf_rename.py C:\Faturat --model tiny          # model më i shpejtë (më i vogël)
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
6. **Paralelizëm**: me onnxruntime në CPU punojnë disa procese njëkohësisht. OpenVINO punon
   më mirë me 1 proces dhe shumë thread. Në GPU punojnë 2 procese, që ndërsa njëri pret GPU-në,
   tjetri hap PDF-në tjetër. Numrin e proceseve e ndryshon `--workers`.
7. **CUDA**: kërkimi i algoritmeve cuDNN është vendosur `HEURISTIC`. Me parazgjedhjen
   (`EXHAUSTIVE`) GPU-ja do riprovonte të gjithë algoritmet për çdo madhësi të re crop-i dhe do
   ishte shumë e ngadalshme.

## Testet

Me 3 faturat origjinale + 26 variante (rrotullime 0/90/180/270°, anime ±3°, zhvendosje,
zhurmë, JPEG cilësi 40, 150 DPI) + PDF me tekst + PDF pa numër: **0 gabime**. 28/28 u lexuan
saktë dhe PDF-ja pa numër shkoi te `_REVIEW`.

Shpejtësia (CPU me 4 bërthama, pa GPU): **60 fatura në ~20 s (~0.33 s/faturë)**, duke përfshirë
ngarkimin e modelit. Me më shumë bërthama ose me GPU shkon edhe më shpejt.

```bash
python tests/test_find_number.py
```
