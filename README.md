# PDF Rename

Programi lexon numrin e faturës (p.sh. `NR. 1-2/0274807`) nga PDF-të e skanuara dhe krijon një
**kopje** të secilës me atë emër. Origjinalet nuk preken kurrë.

```
C:\Faturat\skanim_015.pdf  (NR. 1-2/0274807)  ->  C:\Faturat\renamed\0274807.pdf
```

Punon vetëm në CPU (OpenVINO + PP-OCRv6 small), pa internet.

## Ndërtimi i programit (një herë)

Duhet Python **3.10 – 3.14** (rekomandohet 3.13). Python 3.15 ende s'ka të gjitha paketat të gatshme dhe
do të kërkonte Visual Studio; `build_exe.bat` e kapërcen vetë dhe, nëse s'ka version të përshtatshëm,
ofron ta instalojë Python 3.13 (`py install 3.13`). Nuk nevojitet Visual Studio.

Dopio-klik te **`build_exe.bat`** (ose nga PowerShell: `.\build_exe.bat`).

Programi krijohet **në dosjen prind** të projektit:

```
...\work\Pdf_Rename-...\build_exe.bat   ->   ...\work\PdfRename\PdfRename.exe
```

Python-i, paketat dhe skedarët e ndërtimit krijohen në `%TEMP%` dhe fshihen në fund. Në fund pyet
nëse do të fshihet edhe dosja e projektit (kodi mbetet në GitHub). Të duhet vetëm dosja `PdfRename`
(`PdfRename.exe` + `_internal`): mund ta kopjosh në çdo PC me Windows, pa Python dhe pa internet.

## Përdorimi

1. Hap `PdfRename.exe`, **Zgjidh...** dosjen me fatura (ose **tërhiqe dosjen** nga Explorer mbi dritare)
   dhe shtyp **Fillo**. Një dosje e tërhequr mbi fushën **Kopjet** bëhet dosja e kopjeve.
2. Në dosjen e kopjeve (`...\renamed`) del:

| | |
|---|---|
| `0274807.pdf` | fatura e lexuar dhe e verifikuar: emri është pjesa e numrit pas `NR. 1-2/` |
| `0274807_Per_Kontroll.pdf` | fatura që s'u lexua me siguri: emri i vjetër + `_Per_Kontroll`, për kontroll me sy |
| `raporti.csv` | për çdo faturë: numri, emri i ri, statusi, arsyeja (kolona `arsyeja`) |

* **Përfshi edhe nëndosjet**: lexon edhe PDF-të në dosjet brenda dosjes së zgjedhur.
* **Numër i përsëritur**: nëse dy fatura kanë të njëjtin numër (ose numri ekziston tashmë te kopjet nga
  një faturë tjetër), e dyta shkon `_Per_Kontroll` me arsyen, p.sh. `numër i përsëritur: e njëjtë me 0274807.pdf`.
* Kopjet që ekzistojnë nuk kopjohen sërish, kështu programi mund të niset sa herë të duash mbi të njëjtën dosje.
* Programi mban mend ku ishte numri në faqe (`%USERPROFILE%\.pdf_rename_zonat.json`), kështu edhe
  fatura e parë e punës së ardhshme lexohet shpejt. Nëse aty s'e gjen, kërkon në anët dhe në gjithë faqen.
  Fshirja e këtij skedari s'prish asgjë: programi e mëson zonën sërish.
* Siguria e leximit: numri lexohet dy herë dhe kontrollohet çdo shifër veç e veç. Kur ndonjë shifër
  s'është plotësisht e qartë, e lexon edhe një model i dytë (PP-OCRv6 medium); nëse s'pajtohen, fatura
  shkon `_Per_Kontroll`. Po ashtu shkon për kontroll numri që prek skajin e faqes (mund të jetë i prerë)
  ose që ka më pak/më shumë shifra, ose seri tjetër (p.sh. `1-27/` në vend të `1-2/`) se zakonisht.
  Për kontroll shkon edhe faqja me dy numra të ndryshëm "NR." pranë njëri-tjetrit (p.sh. faturë
  korrigjuese që përmend një faturë tjetër) dhe teksti i skanerit që s'përputhet me imazhin. Kur vendi i
  numrit dihet, programi lexon vetëm atë zonë, kështu që një "NR." tjetër larg saj s'shihet (emri del
  sipas numrit në zonën e zakonshme).
  Stres-testi si në program (vendi i numrit i njohur, 2170 lexime: 864 fatura të dëmtuara qëllimisht,
  1066 numra sintetikë me të 10 shifrat, 240 skenarë si vula, shkrim dore, numër i prerë, lloje PDF-sh)
  dha **0 numra të gabuar**: 1577 u lexuan saktë, 593 shkuan `_Per_Kontroll` (shumica dëmtime të rënda
  ose numra me format tjetër nga i zakonshmi). Në ~285 fatura reale/variante: 0 numra të gabuar.
* Kopjimi është i sigurt: kopja shkruhet si skedar i përkohshëm dhe merr emrin vetëm kur është e plotë;
  nëse ikën korrenti s'mbetet kurrë një PDF gjysmë e kopjuar. Disku plot ose `raporti.csv` i hapur në
  Excel s'e ndalin punën (raporti shkruhet si `raporti (2).csv`).
* Modeli i dytë (77 MB) shkarkohet një herë gjatë ndërtimit; pa të programi punon njësoj, pa këtë kontroll
  (`build_exe.bat` e thotë qartë nëse modeli s'u fut dhe pyet para se të vazhdojë).
* Programi s'lidhet fare me internetin (edhe statistikat anonime të OpenVINO janë të çaktivizuara).
* Shpejtësia: ~0.08 s/faturë në i7-9700 (8 bërthama): 400 fatura ≈ 35 s, 600 fatura ≈ 50 s.
  Nga 40 fatura e lart programi punon me 2 procese OCR njëkohësisht, që ta shfrytëzojë më mirë CPU-në
  (sidomos në laptopë si i5-1235U); në PC me më pak se 6 GB RAM punon me 1 proces (~1 GB RAM).
  Në laptop: lidhe me korrent dhe zgjidh modin e energjisë
  **Best performance** (Settings → System → Power).

## Skedarët

| Skedari | Çfarë është |
|---|---|
| `app.py` | dritarja e programit |
| `pdf_rename.py` | leximi i numrit dhe kopjimi (mund të përdoret edhe nga rreshti i komandës) |
| `build_exe.bat` | ndërton `PdfRename.exe` |
| `requirements.txt` | paketat Python |
| `version_info.txt` | emri, versioni dhe autori te vetitë e `PdfRename.exe` (Properties → Details) |
| `tests\test_find_number.py` | test i shpejtë i leximit të numrit: `python tests\test_find_number.py` -> `OK` |
| `tests\test_rules.py` | rregullat (shifrat, dyfishat): `python tests\test_rules.py` |
| `tests\test_files.py` | skedarët dhe ndërprerjet: `python tests\test_files.py C:\FaturaTest` |
| `tests\stress\run_stress.py` | stres-testi i leximit: `python tests\stress\run_stress.py C:\FaturaTest` (`--si-programi` ~25 min, si në punën e përditshme; pa të, si fatura e parë: ~1-2 orë) |
| `tests\stress\scale.py` | 1000 fatura: koha, memoria, Ndalo: `python tests\stress\scale.py C:\FaturaTest 1000 C:\Prova` |

`C:\FaturaTest`: 1-3 fatura të vërteta, të skanuara mirë (s'ruhen në repo). Testet punojnë mbi kopje.

Pa `.exe`, nga rreshti i komandës:

```bash
python pdf_rename.py C:\Faturat
```

---

Krijuar nga Shpat Abazi · v1.0
