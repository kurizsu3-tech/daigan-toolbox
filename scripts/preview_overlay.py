"""离屏渲染悬浮窗的几种状态 + 几个对话框到 preview/，不用真的弹窗就能看布局。
同时把 Qt 绘制回调里的异常（"Error calling Python override"）收集起来报错——这种异常不会让程序崩，
只会让某一行画一半（曾经因此出现过"任务名消失"的 bug）。
用法：python scripts/preview_overlay.py
"""
import atexit
import datetime as dt
import os
import shutil
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from PySide6.QtGui import QColor, QImage, QPainter  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from app.controller import Controller  # noqa: E402
from app.models import new_schedule  # noqa: E402
from app.obs import ObsClient  # noqa: E402
from app.store import Store  # noqa: E402
from ui.dialogs import IconPickerDialog, ItemDialog, SegmentsDialog  # noqa: E402
from ui.overlay import Overlay  # noqa: E402
from ui import assets  # noqa: E402
from ui import style as st  # noqa: E402

OUT = os.path.join(ROOT, "preview")
ERR_FILE = os.path.join(OUT, "_qt_errors.txt")


def dummy_image(path, color, text):
    img = QImage(640, 360, QImage.Format.Format_RGB32)
    img.fill(QColor(color))
    p = QPainter(img)
    p.setPen(QColor("#ffffff"))
    p.drawText(img.rect(), 0x84, text)
    p.end()
    img.save(path)
    return path


class CaptureQtErrors:
    """把 fd 2（Qt 的 C 层报错走这里）重定向到文件，结束后读出来。"""

    def __enter__(self):
        os.makedirs(OUT, exist_ok=True)
        self._saved = os.dup(2)
        self._fh = open(ERR_FILE, "w", encoding="utf-8")
        os.dup2(self._fh.fileno(), 2)
        return self

    def __exit__(self, *exc):
        os.dup2(self._saved, 2)
        os.close(self._saved)
        self._fh.close()
        return False

    def errors(self):
        with open(ERR_FILE, encoding="utf-8") as f:
            return [line for line in f.read().splitlines() if "Error calling Python override" in line or "Traceback" in line]


def main():
    app = QApplication(sys.argv)
    assets.load_fonts()
    app.setStyleSheet(st.qss())
    tmpdir = tempfile.mkdtemp(prefix="daigan-preview-overlay-")
    atexit.register(shutil.rmtree, tmpdir, True)
    path = os.path.join(tmpdir, "data.json")
    store = Store(path)
    store.set_settings({"root_path": os.path.join(tmpdir, "shots")})
    obs = ObsClient()
    obs._set_state("connected")          # 预览里当 OBS 已就绪，录制条显示白色“录制”
    ctrl = Controller(store, obs)
    ctrl.boot()
    base = {"price": "", "contact": "", "account_note": "", "note": ""}
    ctrl.save_customer({"name": "小A", "game": "终末地", "content": "日常+体力+委托", "est_minutes": 40,
                        "schedule": new_schedule("daily"), **base})
    ctrl.save_customer({"name": "老王", "game": "鸣潮", "content": "日常 + 周本", "est_minutes": 35,
                        "schedule": new_schedule("weekly", weekdays=[1, 4]), **base})
    ctrl.save_customer({"name": "柠檬", "game": "绝区零", "content": "日常+录像店", "est_minutes": 25,
                        "schedule": new_schedule("daily"), **base})
    ctrl.save_customer({"name": "阿萱", "game": "崩坏：星穹铁道", "content": "日常+体力+模拟宇宙", "est_minutes": 50,
                        "schedule": new_schedule("daily"), **base})
    ctrl.add_temp(ctrl.today(), "桃子", "终末地", "活动代打", 60)
    ctrl.add_temp(ctrl.today(), "飞鱼", "原神", "深渊满星", icon="crescent_moon")
    items = ctrl.plan()["items"]
    ctrl.set_status(ctrl.today(), items[1]["id"], "done")
    ctrl.set_status(ctrl.today(), items[3]["id"], "skip")
    # 两个进行中：一个当前（在代练中），一个暂停着
    ctrl.start_task(ctrl.today(), items[0]["id"])
    ctrl.next_step()
    ctrl.next_step()

    os.makedirs(OUT, exist_ok=True)
    ov = Overlay(ctrl)
    ctrl.overlay = ov
    with CaptureQtErrors() as cap:
        app.processEvents()
        ov.grab().save(os.path.join(OUT, "02_step_first.png"))

        task = ctrl.current_task()
        task["folder"] = os.path.join(OUT, "sample_task")
        os.makedirs(task["folder"], exist_ok=True)
        now = dt.datetime.now()
        task["segments"].append([(now - dt.timedelta(minutes=23, seconds=41)).replace(microsecond=0).isoformat(), None])
        for kind, label, mins in (("首图", "", 24), ("首图", "活动页面", 23), ("过程", "深渊", 10)):
            t = now - dt.timedelta(minutes=mins)
            p = dummy_image(os.path.join(task["folder"], f"{kind}_{mins}.png"), "#1e3a8a", f"{kind} {label}")
            task["shots"].append({"kind": kind, "label": label, "time": t.isoformat(), "path": p})
        ctrl._set_step(3)
        ctrl.set_note("老板说今天不刷周本")
        app.processEvents()
        ov.grab().save(os.path.join(OUT, "03_step_work.png"))

        # 回到列表：当前任务保持进行中（▶ 黄），另一个也开了头（▶ 黑），再加一个中断的
        ctrl.close_current()
        other = next(it for it in ctrl.plan()["items"] if it["status"] == "todo" and it["type"] == "temp")
        ctrl.start_task(ctrl.today(), other["id"])
        ctrl.close_current()
        aborted = next(it for it in ctrl.plan()["items"] if it["status"] == "todo")
        ctrl.start_task(ctrl.today(), aborted["id"])
        ctrl.abort()
        app.processEvents()
        ov.grab().save(os.path.join(OUT, "01_list_mixed.png"))

        for kind, label, mins in (("尾图", "探索度", 2), ("尾图", "贵重道具", 1), ("尾图", "", 0)):
            t = now - dt.timedelta(minutes=mins)
            p = dummy_image(os.path.join(task["folder"], f"last_{mins}.png"), "#7f1d1d", f"{kind} {label}")
            task["shots"].append({"kind": kind, "label": label, "time": t.isoformat(), "path": p})
        ctrl.start_task(ctrl.today(), items[0]["id"])
        ctrl._set_step(4)
        app.processEvents()
        ov.grab().save(os.path.join(OUT, "04_step_last.png"))

        ctrl.finish()
        ctrl.merge(ctrl.current_task(), "首图")
        ctrl.merge(ctrl.current_task(), "尾图")
        app.processEvents()
        ov.grab().save(os.path.join(OUT, "05_done.png"))
        ctrl.close_current()

        ov.toggle_collapse()
        app.processEvents()
        ov.grab().save(os.path.join(OUT, "06_collapsed.png"))
        ov.toggle_collapse()

        ov.rec_bar.set_state("connected", 0, False, "OBS 就绪 · 点击开始 / 停止录制")
        ov.rec_bar.grab().save(os.path.join(OUT, "07_record_bar_idle.png"))
        ov.rec_bar.set_state("recording", 125, False, "OBS 录制中 · 点击开始 / 停止录制")
        ov.rec_bar.grab().save(os.path.join(OUT, "08_record_bar_recording.png"))
        ov.rec_bar.set_state("recording", 125, True, "OBS 录制已暂停 · 点击停止")
        ov.rec_bar.grab().save(os.path.join(OUT, "09_record_bar_paused.png"))
        ov.rec_bar.set_state("connected", 0, False, "OBS 就绪 · 点击开始 / 停止录制")

        # 对话框
        item = ctrl.plan()["items"][4]
        dlg = ItemDialog(None, item, ctrl.store.games())
        dlg.ensurePolished()
        dlg.adjustSize()
        app.processEvents()
        dlg.grab().save(os.path.join(OUT, "dlg_item.png"))
        dlg.close()
        pick = IconPickerDialog(None, assets.TEMP_ICON, "临时")
        pick.ensurePolished()
        pick.adjustSize()
        app.processEvents()
        pick.grab().save(os.path.join(OUT, "dlg_icons.png"))
        pick.close()
        seg = SegmentsDialog(None, task)
        seg.ensurePolished()
        seg.adjustSize()
        app.processEvents()
        seg.grab().save(os.path.join(OUT, "dlg_segments.png"))
        seg.close()
    errors = cap.errors()
    if errors:
        print("\n".join(errors[:40]))
        raise SystemExit(f"Qt 绘制回调里有异常（见上），共 {len(errors)} 行")
    print("ok", ov.width(), ov.height(), "merged:", task["merged_first"], task["merged_last"])
    print("segments:", __import__("app.timefmt", fromlist=["format_segments"]).format_segments(task["segments"]))


if __name__ == "__main__":
    main()
