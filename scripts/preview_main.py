"""离屏渲染主窗口四个页面到 preview/。用法：python scripts/preview_main.py"""
import atexit
import datetime as dt
import os
import shutil
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from app.controller import Controller  # noqa: E402
from app.hotkeys import HotkeyManager  # noqa: E402
from app.models import new_schedule  # noqa: E402
from app.obs import ObsClient  # noqa: E402
from app.store import Store  # noqa: E402
from ui.main_window import MainWindow  # noqa: E402
from ui import assets  # noqa: E402
from ui import style as st  # noqa: E402

OUT = os.path.join(ROOT, "preview")


def main():
    app = QApplication(sys.argv)
    assets.load_fonts()
    app.setStyleSheet(st.qss())
    tmpdir = tempfile.mkdtemp(prefix="daigan-preview-")
    atexit.register(shutil.rmtree, tmpdir, True)
    path = os.path.join(tmpdir, "data.json")
    store = Store(path)
    store.set_settings({"root_path": os.path.join(tmpdir, "shots")})
    obs = ObsClient()
    ctrl = Controller(store, obs)
    ctrl.boot()
    base = {"price": "", "contact": "", "account_note": "", "note": ""}
    ctrl.save_customer({"name": "小A", "game": "原神", "content": "日常+体力+委托", "est_minutes": 40,
                        "schedule": new_schedule("daily", expire_date=(ctrl.today() + dt.timedelta(days=2)).isoformat()),
                        "price": "120/月", **base})
    ctrl.save_customer({"name": "老王", "game": "鸣潮", "content": "日常 + 周本", "est_minutes": 35,
                        "schedule": new_schedule("weekly", weekdays=[1, 4]), **base})
    ctrl.save_customer({"name": "柠檬", "game": "绝区零", "content": "日常+录像店", "est_minutes": 25,
                        "schedule": new_schedule("interval", interval_days=2, start_date=ctrl.today().isoformat()),
                        **base})
    ctrl.save_customer({"name": "阿萱", "game": "崩坏：星穹铁道", "content": "日常+体力+模拟宇宙", "est_minutes": 50,
                        "schedule": new_schedule("daily"), "note": "周四要多做周本", **base})
    ctrl.save_customer({"name": "小纯", "game": "原神", "content": "深渊满星", "est_minutes":90,
                        "schedule": new_schedule("dates", dates=[(ctrl.today() + dt.timedelta(days=3)).isoformat()]),
                        **base})
    ctrl.add_temp(ctrl.today(), "桃子", "原神", "活动代打", 60)
    items = ctrl.plan()["items"]
    ctrl.set_status(ctrl.today(), items[1]["id"], "done")
    ctrl.set_status(ctrl.today(), items[3]["id"], "skip")

    # 假的历史任务：过去 3 天
    for back in range(1, 4):
        d = ctrl.today() - dt.timedelta(days=back)
        ctrl._ensure_plan(d)
        for it in ctrl.plan(d)["items"][:2]:
            t = ctrl.start_task(d, it["id"])
            start = dt.datetime.combine(d, dt.time(14, 2 + back * 5)).replace(microsecond=0)
            t["segments"] = [[start.isoformat(), (start + dt.timedelta(minutes=28 + back * 7)).isoformat()],
                             [(start + dt.timedelta(minutes=40)).isoformat(), (start + dt.timedelta(minutes=55)).isoformat()]]
            t["status"] = "done"
            it["status"] = "done"
            t["folder"] = os.path.join(OUT, "sample_task")
            t["note"] = "老板说下次早点"
        store.save()


    os.makedirs(OUT, exist_ok=True)
    hotkeys = HotkeyManager()
    win = MainWindow(ctrl, hotkeys, obs)
    # "显示"但不上屏：拿到真实的 show / resize 事件（表格列宽、侧栏高度才对），屏幕上不会闪窗
    win.setAttribute(Qt.WA_DontShowOnScreen, True)
    win.show()
    for key in ("plan", "tasks", "calendar", "settings"):
        win.show_page(key)
        app.processEvents()
        win.grab().save(os.path.join(OUT, f"main_{key}.png"))
    win.close()
    print("ok")


if __name__ == "__main__":
    main()
