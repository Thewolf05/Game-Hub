@echo off
cd /d "%~dp0"
where python >nul 2>nul || (echo Install Python first from python.org, tick "Add to PATH", then run this again. & pause & exit /b 1)
echo Installing build tools...
python -m pip install --quiet --upgrade PySide6 pyinstaller pillow
set ICON=
if exist icon.ico set ICON=--icon icon.ico --add-data "icon.ico;."
set ASSETS=
if exist assets set ASSETS=--add-data "assets;assets"
echo Building GameHub...
python -m PyInstaller --noconfirm --clean --windowed --name GameHub %ICON% %ASSETS% gamehub.py
if errorlevel 1 (echo Build failed. & pause & exit /b 1)
powershell -NoProfile -Command "$s=(New-Object -ComObject WScript.Shell).CreateShortcut([Environment]::GetFolderPath('Desktop')+'\GameHub.lnk'); $s.TargetPath='%~dp0dist\GameHub\GameHub.exe'; $s.WorkingDirectory='%~dp0dist\GameHub'; $s.Save()"
echo.
echo Done. Program: dist\GameHub\GameHub.exe  (shortcut added to your Desktop)
pause
