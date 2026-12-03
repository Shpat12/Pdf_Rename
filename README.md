# PDF Rename: faturat sipas numrit

Programi lexon numrin e faturës (p.sh. `NR. 1-2/0274807`) nga PDF-të e skanuara dhe
krijon një **kopje** të secilës me emrin e numrit:

```
C:\Faturat\0274807.pdf  ->  C:\Faturat\renamed\NR. 1-2_0274807.pdf
```

* **Origjinalet nuk preken kurrë**: krijohen vetëm kopje në një dosje tjetër.
* Shenja `/` nuk lejohet në emra skedarësh, prandaj bëhet `_`.
* OCR: **PP-OCRv6 small** me **OpenVINO** në CPU, zgjedhur pas krahasimit me 10+ motorë.

## 1. Programi (PdfRename.exe)

### Ndërtimi (një herë, në PC me Python 3.10+)

Dopio-klik te **`build_exe.bat`**. Krijon `.venv`, instalon paketat dhe ndërton:

```
dist\PdfRename\PdfRename.exe
```

Dosjen `dist\PdfRename` mund ta kopjosh (ose ta bësh ZIP) në çdo PC me Windows, pa Python.
Modelet OCR janë brenda, kështu që programi punon pa internet.

> Windows Defender ndonjëherë paralajmëron për programe të reja të ndërtuara me PyInstaller.
> Zgjidh "More info -> Run anyway" ose shtoje dosjen te përjashtimet.

### Përdorimi

1. Hap `PdfRename.exe`.
2. **Zgjidh...** dosjen me fatura. Dosja e kopjeve plotësohet vetë (`...\renamed`).
3. **Fillo**. Kartat lart tregojnë sa fatura, sa OK, sa për kontroll dhe sekonda/faturë
   (me kohën që mbetet deri në fund, p.sh. `mbeten ≈ 1:05 min`).
   Tabela tregon çdo faturë: numrin, emrin e ri dhe statusin (✔ OK / ⚠ Për kontroll).
4. Filtri **Të gjitha / OK / Për kontroll** mbi tabelë; **kliko dy herë** mbi një rresht hap PDF-në.
   **Përfshi edhe nëndosjet**: lexon edhe PDF-të në dosjet brenda dosjes së zgjedhur.
5. Në fund: **Hap dosjen e kopjeve** ose **Hap raportin (CSV)**.

Çelësi **Tema e errët** lart djathtas ndërron pamjen; programi mban mend temën dhe dosjet e fundit.
Dizajni është me [CustomTkinter](https://github.com/TomSchimansky/CustomTkinter): program i
zakonshëm në PC, pa shfletues, pa server dhe pa cloud.

Pa e ndërtuar `.exe`: dopio-klik te **`Hap_programin.bat`** (duhet `.venv` me `requirements.txt`).
Nëse `.venv` e ke krijuar para dizajnit të ri, instalo një herë paketën e re:

```bash
.venv\Scripts\pip install -r requirements.txt
```

### Çfarë del në dosjen e kopjeve

| | |
|---|---|
| `NR. 1-2_0274807.pdf` … | faturat e lexuara dhe të verifikuara |
| `0274807_Per_Kontroll.pdf` … | faturat që s'u lexuan me siguri: kopje me emrin e vjetër + `_Per_Kontroll`, për kontroll me sy |
| `raporti.csv` | për çdo faturë: numri, emri i ri, statusi, besueshmëria, koha |

Nëse dy fatura kanë të njëjtin numër, e dyta merr ` (2)`. Nëse kopja identike ekziston tashmë,
anashkalohet, kështu që programi mund të ekzekutohet sa herë të duash mbi të njëjtën dosje.

## 2. Rreshti i komandës

```bash
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt

python pdf_rename.py C:\Faturat                 # kopjet te C:\Faturat\renamed
python pdf_rename.py C:\Faturat -o D:\Kopjet     # dosje tjetër
python pdf_rename.py C:\Faturat --dry-run        # vetëm shfaq, mos krijo asgjë
python pdf_rename.py --check                     # trego CPU/GPU dhe a punojnë
python tests\test_find_number.py                 # testi i regex-it -> OK
```

## 3. Si funksionon

1. **PDF me tekst**: numri merret direkt (~1 ms). **PDF e skanuar**: JPEG-u nxirret pa rasterizim.
2. **OCR vetëm aty ku duhet**: pas faturës së parë, programi mban mend zonën e numrit dhe lexon
   vetëm atë copë (~0.1 s/faturë). Nëse s'e gjen aty, kërkon në 4 anët e faqes, pastaj në gjithë
   faqen. Kështu punon edhe me faqe të rrotulluara 90°/180°/270°, të anuara ose të zhvendosura.
3. **Ankora "NR."**: pranohet vetëm numri pas `NR.`, kështu nuk ngatërrohet me `201-85/201241`
   ose me datat. Gabimet tipike të OCR-së (`O→0`, `l→1`, `S→5`, `B→8`) korrigjohen.
4. **Verifikim i dyfishtë**: zona e numrit lexohet sërish e zmadhuar 2x. Nëse dy leximet s'përputhen,
   ose besueshmëria është < 0.80, fatura kopjohet si `emri_Per_Kontroll.pdf` dhe nuk merr emër të gabuar.
   Arsyeja shfaqet në tabelë dhe te `raporti.csv` (p.sh. `numri nuk u gjet`, `PDF me fjalëkalim: nuk hapet`).

## 4. Testet dhe matjet

| Testi | Rezultati |
|---|---|
| 3 faturat origjinale + 26 variante (rrotullime, anime, zhurmë, JPEG 40, 150 DPI) | 0 gabime |
| Stres-test me 90 PDF të dëmtuara (72 DPI, JPEG 5, turbullim, zhurmë, 12% kontrast, kombinime) | small: 82 OK, 8 për kontroll, **0 numra të gabuar** |
| 60 fatura, i7-9700 (8 bërthama), OpenVINO + small | **7.5 s gjithsej** (~0.08 s/faturë pas ngarkimit) |

Krahasimi i motorëve OCR (Tesseract, EasyOCR, PaddleOCR, Florence-2, GOT-OCR, PP-OCR v4/v5/v6) dhe
pajisjeve (CPU, OpenVINO, GPU NVIDIA): PP-OCRv6 + OpenVINO doli më i miri për këto fatura. GPU-ja
(RTX 2060) s'jep përfitim të madh, sepse programi lexon vetëm një copë të vogël të faqes.

## 5. Opsionale: GPU dhe krahasimi

GPU-ja nuk përdoret si parazgjedhje. Për ta provuar, në një `.venv` të veçantë:

```bash
pip install -r requirements-nvidia.txt          # NVIDIA (CUDA + cuDNN nga pip)
pip install -r requirements-directml.txt        # ose: çdo GPU në Windows
python pdf_rename.py C:\Faturat --device gpu
python benchmark.py C:\Faturat --full-page      # krahason të gjitha pajisjet dhe modelet
```

Opsione të tjera: `--model tiny` (~40% më i shpejtë, pak më pak i qëndrueshëm te skanimet shumë
të dobëta), `--device cpu` (onnxruntime pa OpenVINO), `--workers N`, `--recursive`.
