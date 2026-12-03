@echo off
REM ==================================================================
REM  Ndertimi i PdfRename.exe  (dopio-klik, ose ekzekutoje nga CMD)
REM  Rezultati: dist\PdfRename\PdfRename.exe  (mund ta kopjosh e gjithe
REM  dosjen dist\PdfRename ne cdo PC me Windows; s'ka nevoje per Python)
REM ==================================================================
cd /d "%~dp0"

if not exist .venv\Scripts\python.exe (
    echo [1/3] Krijoj mjedisin .venv ...
    python -m venv .venv || goto :err
)
call .venv\Scripts\activate.bat || goto :err

echo [2/3] Instaloj paketat (CPU + OpenVINO) dhe PyInstaller ...
python -m pip install --upgrade pip >nul
python -m pip install -r requirements.txt pyinstaller || goto :err

echo [3/3] Ndertoj PdfRename.exe (disa minuta) ...
pyinstaller --noconfirm --clean --log-level WARN --windowed --name PdfRename ^
    --collect-all rapidocr --collect-all openvino --collect-binaries onnxruntime ^
    --collect-data customtkinter ^
    --hidden-import pdf_rename app.py || goto :err

echo.
echo GATI:  dist\PdfRename\PdfRename.exe
explorer dist\PdfRename
pause
exit /b 0

:err
echo.
echo GABIM gjate ndertimit. Dergo tekstin me lart per ndihme.
pause
exit /b 1
