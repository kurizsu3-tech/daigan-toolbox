@echo off
cd /d %~dp0
echo [1/2] icon
python scripts\make_icon.py || goto :fail
echo [2/2] pyinstaller (onedir, via spec, with running-process guard)
rem 默认精简包（不带内置录屏）；带内置录屏请运行：build.bat --with-recorder
python scripts\release.py --skip-tests --no-zip %* || goto :fail
echo.
echo DONE: dist\DaiganToolbox\DaiganToolbox.exe
echo 带内置录屏打包：build.bat --with-recorder
echo 如需一键跑测试、打 zip、生成 sha256，请运行：python scripts\release.py [--with-recorder]
exit /b 0
:fail
echo BUILD FAILED（如果提示有正在运行的工具箱进程，请先在系统托盘右键退出工具箱再运行）
exit /b 1
