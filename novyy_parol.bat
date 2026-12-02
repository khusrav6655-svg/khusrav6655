@echo off
setlocal
cd /d "%~dp0"
title MironShop - novyy parol
echo.
echo === Smena parolya vladeltsa MironShop ===
echo Parol budet viden na ekrane. Zapishite ego.
echo.
if not exist .venv\Scripts\python.exe (
  echo Snachala odin raz zapustite start.bat, potom povtorite.
  goto :end
)
.venv\Scripts\python.exe backend\manage.py admin
echo.
echo Gotovo. Teper zapustite start.bat i voydite v /admin s novym parolem.
:end
echo.
pause
