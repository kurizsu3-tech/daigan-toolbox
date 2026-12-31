"""真实环境冒烟测试：真的启动窗口（会闪现几秒）、注册全局热键、截一次真实屏幕、试连 OBS，然后自动退出。
用法：python scripts/smoke_run.py
"""
import os
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from PySide6.QtCore import Qt, QTimer  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402

from app import capture  # noqa: E402
from app.store import Store  # noqa: E402
import main as entry  # noqa: E402
from ui.widgets import Toast  # noqa: E402

OUT = os.path.join(ROOT, "preview")


def run():
    fd, path = tempfile.mkstemp(suffix=".json")
    os.close(fd)
    os.remove(path)
    store = Store(path)
    store.set_settings({"obs_enabled": True, "onboarded": True})
    app, ctx = entry.create_app([], instance_name="daigan-toolbox-smoke", store=store)
    result = {}
    log = open(os.path.join(OUT, "smoke_result.txt"), "w", encoding="utf-8")

    def report():
        for k, v in result.items():
            line = f"{k}: {v}"
            print(line, flush=True)
            log.write(line + "\n")
        log.close()

    def check():
        try:
            ctrl, overlay = ctx["ctrl"], ctx["overlay"]
            result["hotkey_errors"] = ctx["errors"]
            result["obs_state"] = ctx["obs"].state
            screen = capture.pick_screen("cursor")
            img = capture.grab_screen(screen)
            result["screen"] = f"{screen.name()} {screen.geometry().width()}x{screen.geometry().height()} @x{screen.devicePixelRatio()}"
            result["capture"] = f"{img.width()}x{img.height()}" if not img.isNull() else "NULL"
            # 只看尺寸和暗像素比例，不保存内容（隐私）
            pts = [(x, y) for x in range(0, img.width(), 97) for y in range(0, img.height(), 89)]
            result["capture_dark_ratio"] = round(sum(1 for x, y in pts if img.pixelColor(x, y).lightness() < 8) / max(1, len(pts)), 2)
            result["overlay_geometry"] = overlay.geometry().getRect()
            result["overlay_on_top"] = bool(overlay.windowFlags() & Qt.WindowType.WindowStaysOnTopHint)
            result["overlay_visible"] = overlay.isVisible()
            result["record_bar_visible"] = overlay.rec_bar.isVisible()
            result["record_bar_embedded"] = overlay.content.isAncestorOf(overlay.rec_bar) and not overlay.rec_bar.isWindow()
            result["record_bar_geometry"] = overlay.rec_bar.geometry().getRect()
            pm = overlay.grab()                      # 只截悬浮窗自身，不含桌面
            os.makedirs(OUT, exist_ok=True)
            target = os.path.join(OUT, f"smoke_overlay_{time.strftime('%H%M%S')}.png")
            pm.save(target)
            result["overlay_png"] = target
            result["tasks_in_plan"] = len(ctrl.plan()["items"])
            # 鼠标穿透 / 让位：检查真实的 Win32 扩展样式
            from app import win32util
            from ui import assets
            hwnd = int(overlay.winId())
            result["display_font"] = assets.DISPLAY_FAMILY
            result["topmost_initial"] = bool(win32util.ex_style(hwnd) & 0x8)
            import ctypes
            import ctypes.wintypes as wt
            user32 = ctypes.WinDLL("user32", use_last_error=True)
            user32.SendMessageW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
            user32.SendMessageW.restype = wt.LPARAM

            def hit_at(widget):
                pt = widget.mapToGlobal(widget.rect().center())
                lp = ((pt.y() & 0xFFFF) << 16) | (pt.x() & 0xFFFF)
                return int(user32.SendMessageW(hwnd, 0x0084, 0, lp))

            overlay.set_click_through(True, persist=False, quiet=True)
            result["click_through_on"] = overlay.click_through
            result["through_btn_client_hit"] = hit_at(overlay.through_btn) == 1
            result["body_passthrough_hit"] = hit_at(overlay.list_page.list) == -1
            overlay.set_click_through(False, persist=False, quiet=True)
            result["click_through_off"] = not overlay.click_through
            with overlay.below_others():
                result["below_others_topmost_cleared"] = not (win32util.ex_style(hwnd) & 0x8)
            result["topmost_restored"] = bool(win32util.ex_style(hwnd) & 0x8)
            win32util.set_topmost(hwnd, False)                      # 模拟被别的程序顶掉置顶
            QTest.qWait(1800)                                       # 等悬浮窗的定时重申 topmost
            result["topmost_reasserted"] = bool(win32util.ex_style(hwnd) & 0x8)
            ctrl.toast.emit("done", "测试吐司提示")
            app.processEvents()
            result["toast_visible"] = bool(Toast._inst and Toast._inst.isVisible())
        except Exception:
            import traceback
            result["exception"] = traceback.format_exc()
        finally:
            report()
            app.exit(0)

    QTimer.singleShot(3000, check)
    QTimer.singleShot(15000, lambda: app.exit(0))    # 硬超时，绝不让窗口一直挂着
    app.exec()
    if "exception" in result or not result:
        report()


if __name__ == "__main__":
    run()
