@echo off
cd /d %~dp0
echo [1/2] icon
python scripts\make_icon.py || goto :fail
echo [2/2] pyinstaller (onedir, via spec, with running-process guard)
python scripts\release.py --skip-tests --no-zip || goto :fail
echo.
echo DONE: dist\DaiganToolbox\DaiganToolbox.exe
echo 如需一键跑测试、打 zip、生成 sha256，请运行：python scripts\release.py
exit /b 0
:fail
echo BUILD FAILED（如果提示有正在运行的工具箱进程，请先在系统托盘右键退出工具箱再运行）
exit /b 1
