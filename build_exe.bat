@echo off
setlocal
REM ==================================================================
REM  Ndertimi i PdfRename.exe  (dopio-klik, ose "build_exe" nga CMD/PowerShell)
REM
REM  Programi krijohet NE DOSJEN PRINDER te projektit, p.sh.:
REM     ...\work\Pdf_Rename-...\build_exe.bat  ->  ...\work\PdfRename\PdfRename.exe
REM  Python-i, paketat dhe skedaret e ndertimit krijohen ne %TEMP% dhe
REM  fshihen ne fund. Ne fund pyet nese do te fshihet edhe dosja e projektit.
REM ==================================================================
set "SRC=%~dp0"
set "SRC=%SRC:~0,-1%"
for %%I in ("%SRC%\..") do set "PARENT=%%~fI"
set "OUT=%PARENT%\PdfRename"
set "TMPB=%TEMP%\PdfRename_ndertimi"
cd /d "%SRC%"

if /i "%OUT%"=="%SRC%" (
    echo GABIM: dosja e projektit quhet "PdfRename", aty do te krijohej programi.
    echo Riemertoje dosjen e projektit ^(p.sh. "PdfRename_kodi"^) dhe provo perseri.
    goto :err
)
if exist "%OUT%\" if not exist "%OUT%\PdfRename.exe" (
    echo GABIM: dosja "%OUT%" ekziston dhe nuk eshte programi PdfRename.
    echo Nuk e prek. Zhvendose ose riemertoje dhe provo perseri.
    goto :err
)
where python >nul 2>nul || (
    echo GABIM: Python nuk u gjet. Instaloje nga python.org ^(shenjo "Add python.exe to PATH"^).
    goto :err
)

if exist "%TMPB%" rmdir /s /q "%TMPB%"
echo [1/4] Krijoj mjedisin e perkohshem ne %TMPB% ...
python -m venv "%TMPB%\venv" || goto :err
call "%TMPB%\venv\Scripts\activate.bat" || goto :err

echo [2/4] Instaloj paketat dhe PyInstaller (disa minuta) ...
python -m pip install --upgrade pip >nul
python -m pip install -r requirements.txt pyinstaller || goto :err

echo [3/4] Ndertoj PdfRename.exe ...
pyinstaller --noconfirm --clean --log-level WARN --windowed --name PdfRename ^
    --distpath "%PARENT%" --workpath "%TMPB%\build" --specpath "%TMPB%" ^
    --collect-all rapidocr --collect-all openvino --collect-data customtkinter ^
    --collect-all tkinterdnd2 ^
    --exclude-module onnxruntime ^
    --hidden-import pdf_rename app.py || goto :err
call deactivate

echo [4/4] Fshij skedaret e perkohshem ...
rmdir /s /q "%TMPB%"
if exist "%SRC%\__pycache__" rmdir /s /q "%SRC%\__pycache__"

echo.
echo GATI:  "%OUT%\PdfRename.exe"
echo        Te duhet vetem dosja "%OUT%".
echo.
explorer "%OUT%"
if not exist "%SRC%\app.py" goto :done
if not exist "%SRC%\pdf_rename.py" goto :done
choice /c PJ /n /m "Ta fshij dosjen e projektit %SRC% ? [P = po / J = jo] "
if errorlevel 2 goto :done
cd /d "%PARENT%"
echo Po fshij "%SRC%" ...
REM (goto) mbyll skriptin para fshirjes, qe Windows ta lejoje.
(goto) 2>nul & rmdir /s /q "%SRC%" & (if exist "%SRC%" (echo Disa skedare s'u fshine: mbyll dritaret e hapura ne ate dosje dhe fshije me dore.) else (echo Dosja e projektit u fshi.)) & pause

:done
pause
exit /b 0

:err
if exist "%TMPB%" (call deactivate 2>nul & rmdir /s /q "%TMPB%")
echo.
echo GABIM gjate ndertimit. Dergo tekstin me lart per ndihme.
pause
exit /b 1
