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
REM Python 3.10 - 3.14: per keto ka paketa te gatshme (pa Visual Studio / kompilim).
REM Python 3.15 ende jo (p.sh. pyclipper) -> pip do te kerkonte Visual C++.
call :find_python
if not defined PY (
    echo.
    echo Nuk u gjet Python 3.10 - 3.14 ^(versionet me te reja si 3.15 ende s'kane paketat e gatshme^).
    where py >nul 2>nul && (
        choice /c PJ /n /m "Ta instaloj Python 3.13 tani (py install 3.13)? [P = po / J = jo] "
        if not errorlevel 2 (
            py install 3.13
            call :find_python
        )
    )
)
if not defined PY (
    echo GABIM: instalo Python 3.13 nga https://www.python.org/downloads/ ^(versioni 3.13.x^)
    echo        ose me komanden:  py install 3.13
    echo        Pastaj nise perseri build_exe.bat. Python 3.15 mund te mbetet i instaluar.
    goto :err
)
echo Perdor: %PY%  ^(%PYVER%^)

if exist "%TMPB%" rmdir /s /q "%TMPB%"
echo [1/4] Krijoj mjedisin e perkohshem ne %TMPB% ...
%PY% -m venv "%TMPB%\venv" || goto :err
call "%TMPB%\venv\Scripts\activate.bat" || goto :err

echo [2/4] Instaloj paketat dhe PyInstaller (disa minuta) ...
python -m pip install --upgrade pip >nul
REM --only-binary: vetem paketa te gatshme, kurre kompilim (pa Visual Studio).
python -m pip install --only-binary=:all: -r requirements.txt pyinstaller || goto :err

REM Runtime-i i Visual C++ (MSVCP140.dll etj.) futet brenda programit nga paketa msvc-runtime:
REM pymupdf e kerkon, dhe Python-i nga python.org (ndryshe nga conda) nuk e ka.
if not exist "%VIRTUAL_ENV%\Scripts\msvcp140.dll" (
    echo GABIM: paketa msvc-runtime nuk solli MSVCP140.dll.
    goto :err
)

REM Python-i i venv-it nis nga python.exe i instalimit baze, jo nga Scripts\: DLL-te e msvc-runtime nuk gjenden
REM nga pymupdf/openvino as ne kete skript, as ne nenprocesin e PyInstaller-it (qe i importon per t'i mbledhur).
REM Skedari .pth e shton Scripts\ ne kerkimin e DLL-ve ne cdo nisje te Python-it te ketij mjedisi te perkohshem.
>"%VIRTUAL_ENV%\Lib\site-packages\msvc_dlls.pth" echo import os,sys; os.add_dll_directory(os.path.join(sys.prefix,"Scripts"))

REM Modeli i "mendimit te dyte" (PP-OCRv6 medium, 77 MB) shkarkohet nje here dhe futet ne program.
REM Pa te programi punon njesoj, vetem pa kete kontroll shtese. Gjate punes s'shkarkohet asgje.
echo Shkarkoj modelin e mendimit te dyte (77 MB, vetem tani gjate ndertimit) ...
REM os.add_dll_directory: Python 3.8+ nuk i kerkon DLL-te e varura te pymupdf ne PATH, vetem aty ku i thuhet.
python -c "import os,sys; os.add_dll_directory(os.path.join(sys.prefix,'Scripts')); import pdf_rename as P; sys.exit(0 if P.fetch_second_model() else 1)"
if errorlevel 1 (
    echo.
    echo KUJDES: modeli i dyte NUK u fut. Programi do te punonte pa kete kontroll sigurie.
    echo Kontrollo internetin dhe nise perseri, ose vazhdo pa te vetem nese e di c po bej.
    choice /c PJ /n /m "Vazhdoj pa modelin e dyte? [P = po / J = jo, ndalo] "
    if errorlevel 2 goto :err
)

echo [3/4] Ndertoj PdfRename.exe ...
pyinstaller --noconfirm --clean --log-level WARN --windowed --name PdfRename ^
    --version-file "%SRC%\version_info.txt" ^
    --distpath "%PARENT%" --workpath "%TMPB%\build" --specpath "%TMPB%" ^
    --collect-all rapidocr --collect-all openvino --collect-data customtkinter ^
    --collect-all tkinterdnd2 ^
    --add-binary "%VIRTUAL_ENV%\Scripts\msvcp140.dll;." ^
    --add-binary "%VIRTUAL_ENV%\Scripts\msvcp140_1.dll;." ^
    --add-binary "%VIRTUAL_ENV%\Scripts\msvcp140_2.dll;." ^
    --add-binary "%VIRTUAL_ENV%\Scripts\vcruntime140.dll;." ^
    --add-binary "%VIRTUAL_ENV%\Scripts\vcruntime140_1.dll;." ^
    --exclude-module onnxruntime --exclude-module openvino_telemetry ^
    --hidden-import pdf_rename app.py || goto :err
call deactivate
if not exist "%OUT%\_internal\msvcp140.dll" (
    echo GABIM: MSVCP140.dll nuk u fut ne program.
    goto :err
)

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

:find_python
REM Gjen Python-in: 3.13 (i testuar), 3.12, 3.14, 3.11, 3.10; pastaj "python" nese eshte 3.10 - 3.14.
set "PY="
set "PYVER="
for %%V in (3.13 3.12 3.14 3.11 3.10) do (
    if not defined PY (
        py -%%V -c "import sys" <nul >nul 2>nul && set "PY=py -%%V"
    )
)
if not defined PY (
    python -c "import sys; sys.exit(0 if (3, 10) <= sys.version_info[:2] <= (3, 14) else 1)" <nul >nul 2>nul && set "PY=python"
)
if defined PY for /f "delims=" %%A in ('%PY% -c "import sys; print(sys.version.split()[0])"') do set "PYVER=Python %%A"
exit /b 0

:err
if exist "%TMPB%" (call deactivate 2>nul & rmdir /s /q "%TMPB%")
echo.
echo GABIM gjate ndertimit. Dergo tekstin me lart per ndihme.
pause
exit /b 1
