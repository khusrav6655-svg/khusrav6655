@echo off
setlocal
cd /d "%~dp0"
title MironShop - avtozapusk
echo.
echo === Avtozapusk MironShop ===
echo 1) Magazin budet zapuskatsya sam pri vklyuchenii kompyutera.
echo 2) Kompyuter ne budet zasypat, poka on v rozetke.
echo.
set "STARTUP=%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup"
powershell -NoProfile -Command "$s=(New-Object -ComObject WScript.Shell).CreateShortcut('%STARTUP%\MironShop.lnk'); $s.TargetPath='%~dp0start.bat'; $s.WorkingDirectory='%~dp0'; $s.WindowStyle=7; $s.Save()"
if errorlevel 1 (echo OSHIBKA: ne udalos sozdat yarlyk. Sdelayte snimok ekrana. & goto :end)
powercfg /change standby-timeout-ac 0
powercfg /change hibernate-timeout-ac 0
echo.
echo Gotovo. Perezagruzite kompyuter - magazin zapustitsya sam (okno budet svernuto).
echo.
echo VAZHNO: pri pervom zapuske Windows sprosit pro dostup dlya Python.
echo Nazhmite "Razreshit dostup" dlya chastnyh setey. Inache drugie lyudi ne smogut zayti.
:end
echo.
pause
