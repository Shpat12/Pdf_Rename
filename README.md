# pdf_rename: riemërtimi i faturave sipas numrit

Skripti lexon numrin e faturës (p.sh. `NR. 1-2/0274807`) nga PDF-të e skanuara
dhe krijon një kopje të secilës PDF me emrin e numrit të saj:

```
0274807.pdf  ->  renamed/NR. 1-2_0274807.pdf
```

> Shenja `/` **nuk lejohet** në emrat e skedarëve (as në Windows, as në Linux/Mac),
> prandaj zëvendësohet me `_`. Mund ta ndryshoni me `--sep -`.

## Instalimi

```bash
pip install -r requirements.txt
```

Herën e parë RapidOCR shkarkon modelet OCR (~15 MB). Pas kësaj punon pa internet.

### GPU (opsionale)

| Karta | Instalimi |
|---|---|
| NVIDIA (Linux/Windows) | `pip uninstall onnxruntime` + `pip install onnxruntime-gpu` (duhet CUDA 12 + cuDNN 9) |
| Çdo GPU në Windows (NVIDIA/AMD/Intel) | `pip uninstall onnxruntime` + `pip install onnxruntime-directml` |

Me `--device auto` (default) skripti e gjen vetë GPU-në. Nëse s'gjen GPU, vazhdon me CPU.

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
