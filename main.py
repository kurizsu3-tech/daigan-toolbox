"""代肝工具箱 入口。
开发运行：python main.py
"""
import os
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from PySide6.QtCore import QTimer  # noqa: E402
from PySide6.QtNetwork import QLocalServer, QLocalSocket  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from app.constants import (APP_NAME, HOTKEY_LABELS, KIND_FIRST, KIND_LAST, KIND_MID,  # noqa: E402
                           STEP_LAST, STEP_LOGIN, STEP_WORK)
from app.controller import Controller  # noqa: E402
from app.hotkeys import HotkeyManager  # noqa: E402
from app import log  # noqa: E402
from app.obs import ObsClient  # noqa: E402
from app.store import Store  # noqa: E402
from app.tray import Tray  # noqa: E402
from ui.main_window import MainWindow  # noqa: E402
from ui.overlay import Overlay  # noqa: E402
from ui.welcome import maybe_show_first_welcome  # noqa: E402
from ui import assets, style as st  # noqa: E402
from ui.widgets import Toast, logo_icon  # noqa: E402

SINGLE_INSTANCE = "daigan-toolbox-single-instance"


def create_app(argv=None, instance_name=SINGLE_INSTANCE, store=None):
    """创建全部对象并显示窗口。返回 (app, ctx)。已经在跑的实例会被叫到前台，此时返回 (None, None)。"""
    app = QApplication(argv or sys.argv)
    app.setApplicationName(APP_NAME)
    app.setApplicationDisplayName(APP_NAME)
    assets.load_fonts()
    app.setWindowIcon(logo_icon())
    app.setStyleSheet(st.qss())
    app.setQuitOnLastWindowClosed(False)

    sock = QLocalSocket()
    sock.connectToServer(instance_name)
    if sock.waitForConnected(300):
        sock.write(b"show")
        sock.waitForBytesWritten(300)
        sock.disconnectFromServer()
        return None, None
    server = QLocalServer()
    QLocalServer.removeServer(instance_name)
    server.listen(instance_name)

    store = store or Store()
    obs = ObsClient()
    log.install_excepthook()
    log.log_error("启动")  # noqa  — 留一行启动记录，方便定位"打不开"的问题
    ctrl = Controller(store, obs)
    notes = ctrl.boot()
    hotkeys = HotkeyManager()
    overlay = Overlay(ctrl)
    ctrl.overlay = overlay
    win = MainWindow(ctrl, hotkeys, obs)
    win.set_overlay(overlay)
    ctrl.main_window = win
    Toast.set_context(win, overlay)          # 提示优先显示在主窗口，主窗口隐藏才贴悬浮窗
    # 用 exit(0) 而不是 quit()：PySide6 在多个置顶小窗同时可见时 quit() 可能被吞掉，托盘「退出」会失效
    tray = Tray(ctrl, win, overlay, logo_icon(), quit_app=lambda: app.exit(0))
    tray.show()
    ctrl.overlay_changed.connect(overlay.apply_opacity)
    ctrl.open_plan.connect(lambda d: win.show_normal())

    s = ctrl.settings
    obs.configure(s["obs_enabled"], s["obs_host"], s["obs_port"], s["obs_password"])
    hotkeys_map = {k: v for k, v in s["hotkeys"].items() if k in HOTKEY_LABELS}   # 旧版本遗留的键不注册
    errors = hotkeys.register(hotkeys_map)
    ctrl.toast.connect(lambda lvl, text: Toast.show_message(lvl, text))
    if errors:
        log.log_error(f"热键注册失败：{errors}")
    hotkeys.triggered.connect(lambda action: dispatch(ctrl, overlay, action))

    def apply_runtime_settings():
        s = ctrl.settings
        hk_map = {k: v for k, v in s["hotkeys"].items() if k in HOTKEY_LABELS}
        errs = hotkeys.register(hk_map)
        obs.configure(s["obs_enabled"], s["obs_host"], s["obs_port"], s["obs_password"])
        if errs:
            log.log_error(f"热键注册失败：{errs}")
    ctrl.settingsReloaded.connect(apply_runtime_settings)
    app.aboutToQuit.connect(lambda: ctrl._media is not None and ctrl._media.shutdown())
    app.aboutToQuit.connect(lambda: ctrl.builtin is not None and ctrl.builtin.shutdown())

    overlay.show()
    win.show()
    QTimer.singleShot(600, lambda: maybe_show_first_welcome(ctrl, win))

    def activate():
        win.show_normal()
        overlay.show()
    server.newConnection.connect(activate)

    for text in notes + ([f"有热键没注册上（被别的程序占用）：{'、'.join(errors)}"] if errors else []):
        tray.notify("warn" if errors and text.startswith("有热键") else "info", text)
    return app, {"app": app, "ctrl": ctrl, "obs": obs, "overlay": overlay, "win": win, "tray": tray,
                 "hotkeys": hotkeys, "errors": errors, "notes": notes, "store": store}


def dispatch(ctrl, overlay, action):
    """全局热键 -> 动作。"""
    if action == "toggle_overlay":
        overlay.setVisible(not overlay.isVisible())
    elif action == "next_step":
        ctrl.next_step()
    elif action == "toggle_clickthrough":
        overlay.toggle_click_through()
    elif action == "shot_first":
        ctrl.take_shot(KIND_FIRST)
    elif action == "toggle_pause":
        ctrl.toggle_pause()
    elif action == "shot_mid":
        ctrl.take_shot(KIND_MID)
    elif action == "shot_last":
        ctrl.take_shot(KIND_LAST)
    elif action == "shot_any":
        ctrl.shot_anywhere()
    elif action == "toggle_record":
        ctrl.toggle_record()
    elif action == "video_toggle":
        ctrl.control_video("toggle")
    elif action == "video_back":
        ctrl.control_video("back")
    elif action == "video_forward":
        ctrl.control_video("forward")
    elif action == "finish":
        step = ctrl.step
        if step in (STEP_WORK, STEP_LAST):
            ctrl.finish()
        elif step == STEP_LOGIN:
            ctrl.toast.emit("warn", "还没上号确认，先按「下一步」")
        else:
            ctrl.toast.emit("warn", "先在列表里选一个任务点开始")


def main():
    app, _ = create_app()
    return 0 if app is None else app.exec()


if __name__ == "__main__":
    sys.exit(main())
