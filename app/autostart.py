"""开机自启：写 HKCU 的 Run 注册表项。"""
import os
import sys
import winreg

from .constants import APP_SLUG

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"


def command():
    """自启命令：打包后用 exe 本身；开发时用 pythonw 跑 main.py（不弹黑框）。"""
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}"'
    exe = sys.executable
    pythonw = os.path.join(os.path.dirname(exe), "pythonw.exe")
    if os.path.exists(pythonw):
        exe = pythonw
    main = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "main.py")
    return f'"{exe}" "{main}"'


def set_autostart(enabled):
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
        if enabled:
            winreg.SetValueEx(key, APP_SLUG, 0, winreg.REG_SZ, command())
        else:
            try:
                winreg.DeleteValue(key, APP_SLUG)
            except FileNotFoundError:
                pass


def is_autostart():
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            winreg.QueryValueEx(key, APP_SLUG)
            return True
    except OSError:
        return False
