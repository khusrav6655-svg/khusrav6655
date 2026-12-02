@echo off
setlocal
cd /d "%~dp0"
title MironShop
echo.
echo === MironShop: zapusk ===
echo Papka: %cd%
echo %cd% | findstr /i "\\Temp\\" >nul && (echo.& echo OSHIBKA: vy otkryli fayl iz arkhiva. Snachala raspakuyte arkhiv: pravaya knopka - Izvlech vse.& goto :end)

set PY=
where py >nul 2>nul && set PY=py -3
if "%PY%"=="" (where python >nul 2>nul && set PY=python)
if "%PY%"=="" (
  echo.
  echo OSHIBKA: Python ne naiden. Ustanovite Python s python.org/downloads
  echo i postavte galochku "Add Python to PATH". Potom zapustite eto okno snova.
  goto :end
)
%PY% --version
if errorlevel 1 (
  echo.
  echo OSHIBKA: Python ne rabotaet. Ustanovite ego s python.org/downloads (ne iz Microsoft Store^).
  goto :end
)

if not exist .venv\Scripts\python.exe (
  echo Sozdayu okruzhenie, podozhdite...
  %PY% -m venv .venv
  if errorlevel 1 goto :fail
)
echo Ustanovka komponentov (pervyy raz - 1-2 minuty, nuzhen internet^)...
.venv\Scripts\python.exe -m pip install -q -r requirements.txt
if errorlevel 1 goto :fail

if not exist data\mironshop.db (
  echo.
  echo Pervyy zapusk: sozdanie vladeltsa magazina.
  .venv\Scripts\python.exe backend\manage.py init
  if errorlevel 1 goto :fail
)
echo.
echo Zapusk magazina. NE ZAKRYVAYTE eto okno, poka magazin rabotaet.
.venv\Scripts\python.exe backend\run.py
echo.
echo Magazin ostanovlen.
goto :end

:fail
echo.
echo OSHIBKA vyshe. Sdelayte snimok ekrana i prishlite ego.
:end
echo.
pause
