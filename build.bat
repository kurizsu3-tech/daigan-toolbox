@echo off
cd /d %~dp0
echo [1/2] icon
python scripts\make_icon.py || goto :fail
echo [2/2] pyinstaller (onedir)
pyinstaller --noconfirm --clean --windowed --name DaiganToolbox --icon assets\icon.ico --add-data "assets;assets" main.py || goto :fail
echo.
echo DONE: dist\DaiganToolbox\DaiganToolbox.exe
exit /b 0
:fail
echo BUILD FAILED
exit /b 1
