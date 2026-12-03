# PDF Rename

Programi lexon numrin e faturës (p.sh. `NR. 1-2/0274807`) nga PDF-të e skanuara dhe krijon një
**kopje** të secilës me atë emër. Origjinalet nuk preken kurrë.

```
C:\Faturat\0274807.pdf  ->  C:\Faturat\renamed\NR. 1-2_0274807.pdf
```

Punon vetëm në CPU (OpenVINO + PP-OCRv6 small), pa internet.

## Ndërtimi i programit (një herë)

Duhet Python 3.10+. Dopio-klik te **`build_exe.bat`**. Rezultati është `dist\PdfRename\PdfRename.exe`.
Dosjen `dist\PdfRename` mund ta kopjosh në çdo PC me Windows, pa Python.

## Përdorimi

1. Hap `PdfRename.exe`, **Zgjidh...** dosjen me fatura dhe shtyp **Fillo**.
2. Në dosjen e kopjeve (`...\renamed`) del:

| | |
|---|---|
| `NR. 1-2_0274807.pdf` | fatura e lexuar dhe e verifikuar |
| `0274807_Per_Kontroll.pdf` | fatura që s'u lexua me siguri: emri i vjetër + `_Per_Kontroll`, për kontroll me sy |
| `raporti.csv` | për çdo faturë: numri, emri i ri, statusi, arsyeja |

* **Përfshi edhe nëndosjet**: lexon edhe PDF-të në dosjet brenda dosjes së zgjedhur.
* Nëse dy fatura kanë të njëjtin numër, e dyta merr ` (2)`. Kopjet që ekzistojnë nuk kopjohen sërish.

## Skedarët

| Skedari | Çfarë është |
|---|---|
| `app.py` | dritarja e programit |
| `pdf_rename.py` | leximi i numrit dhe kopjimi (mund të përdoret edhe nga rreshti i komandës) |
| `build_exe.bat` | ndërton `PdfRename.exe` |
| `requirements.txt` | paketat Python |
| `tests\test_find_number.py` | test i shpejtë i leximit të numrit: `python tests\test_find_number.py` -> `OK` |

Pa `.exe`, nga rreshti i komandës:

```bash
python pdf_rename.py C:\Faturat
```
