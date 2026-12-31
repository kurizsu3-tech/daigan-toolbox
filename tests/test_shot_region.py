"""手动框选截图、随时截图（选择任务文件夹）、保存目标对话框的测试。"""
import os
import tempfile
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEvent, QPoint, QPointF, QRect, Qt  # noqa: E402
from PySide6.QtGui import QColor, QImage, QMouseEvent  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from app import capture  # noqa: E402
from app.controller import Controller  # noqa: E402
from app.store import Store  # noqa: E402
from ui.dialogs import ShotTargetDialog  # noqa: E402
from ui.region_select import RegionSelector  # noqa: E402
import main as entry  # noqa: E402

app = QApplication.instance() or QApplication([])


class FakeOverlay:
    def __init__(self, visible=True):
        self.visible = visible
        self.hidden = []

    def isVisible(self):
        return self.visible

    def hide(self):
        self.visible = False

    def show(self):
        self.visible = True

    def set_capture_hidden(self, hidden):
        self.hidden.append(hidden)


class FakeMainWindow:
    def __init__(self, visible=True):
        self.visible = visible

    def isVisible(self):
        return self.visible

    def hide(self):
        self.visible = False

    def show(self):
        self.visible = True


def make_image(w=400, h=300):
    img = QImage(w, h, QImage.Format.Format_RGB32)
    img.fill(QColor("#305070"))
    return img


def send_mouse(widget, etype, pos, button=Qt.MouseButton.LeftButton, buttons=Qt.MouseButton.NoButton):
    ev = QMouseEvent(etype, QPointF(pos), QPointF(widget.mapToGlobal(pos)) if widget.isVisible() else QPointF(pos),
                     button, buttons, Qt.KeyboardModifier.NoModifier)
    QApplication.sendEvent(widget, ev)


def drag(widget, p1, p2):
    send_mouse(widget, QEvent.Type.MouseButtonPress, p1, Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton)
    send_mouse(widget, QEvent.Type.MouseMove, p2, Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton)
    send_mouse(widget, QEvent.Type.MouseButtonRelease, p2, Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton)


class TestCaptureHelpers(unittest.TestCase):
    def test_crop_and_unique_save(self):
        img = make_image(200, 120)
        self.assertIsNone(capture.crop_image(img, QRect(0, 0, 1, 1)))
        self.assertIsNone(capture.crop_image(img, None))
        crop = capture.crop_image(img, QRect(-10, -10, 60, 40))
        self.assertEqual((crop.width(), crop.height()), (50, 30))

        folder = tempfile.mkdtemp()
        p1 = capture.save_shot(folder, "截图", "", img)
        p2 = capture.save_shot(folder, "截图", "", img)
        self.assertNotEqual(p1, p2)
        self.assertTrue(os.path.exists(p1) and os.path.exists(p2))


class TestRegionSelectorWidget(unittest.TestCase):
    def setUp(self):
        self.img = make_image(400, 300)
        self.origin = QPoint(100, 200)
        self.picker = RegionSelector(self.img, self.origin)
        self.results = []
        self.cancels = []
        self.picker.confirmed.connect(lambda r: self.results.append(r))
        self.picker.cancelled.connect(lambda: self.cancels.append(True))
        self.picker.show()
        app.processEvents()

    def tearDown(self):
        self.picker.close()

    def test_drag_confirm_emits_global_rect(self):
        drag(self.picker, QPoint(30, 40), QPoint(209, 159))
        self.assertEqual(self.picker._rect.getRect(), (30, 40, 180, 120))
        QTest.keyClick(self.picker, Qt.Key.Key_Return)
        app.processEvents()
        self.assertEqual(len(self.results), 1)
        self.assertEqual(self.results[0].getRect(), (130, 240, 180, 120))
        self.assertEqual(self.cancels, [])

    def test_esc_cancel_and_right_click_clear(self):
        drag(self.picker, QPoint(20, 20), QPoint(120, 100))
        send_mouse(self.picker, QEvent.Type.MouseButtonPress, QPoint(50, 50), Qt.MouseButton.RightButton)
        self.assertTrue(self.picker._rect.isNull())
        send_mouse(self.picker, QEvent.Type.MouseButtonPress, QPoint(10, 10), Qt.MouseButton.LeftButton)
        send_mouse(self.picker, QEvent.Type.MouseMove, QPoint(60, 60), Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton)
        send_mouse(self.picker, QEvent.Type.MouseButtonRelease, QPoint(60, 60))
        QTest.keyClick(self.picker, Qt.Key.Key_Escape)
        app.processEvents()
        self.assertEqual(self.cancels, [True])
        self.assertEqual(self.results, [])


class TestControllerRegionAndAnytime(unittest.TestCase):
    def setUp(self):
        fd, self.path = tempfile.mkstemp(suffix=".json")
        os.close(fd)
        os.remove(self.path)
        self.store = Store(self.path)
        self.ctrl = Controller(self.store)
        self.ctrl.boot()
        self.store.set_settings({"root_path": tempfile.mkdtemp(), "auto_copy_merged": False})
        self.ctrl.overlay = FakeOverlay(True)
        self.ctrl.main_window = FakeMainWindow(True)
        self._grab = capture.grab_desktop
        self._pick = capture.pick_screen
        capture.grab_desktop = lambda: (make_image(800, 600), QPoint(0, 0))

    def tearDown(self):
        if self.ctrl._picker is not None:
            self.ctrl._picker.close()
            self.ctrl._picker = None
        capture.grab_desktop = self._grab
        capture.pick_screen = self._pick

    def _start(self):
        it = self.ctrl.add_temp(self.ctrl.today(), "小A", "原神", "日常", 30)
        task = self.ctrl.start_task(self.ctrl.today(), it["id"])
        self.ctrl.next_step()   # 上号 -> 首图
        return task

    def test_take_shot_region_crops_and_restores_overlay(self):
        task = self._start()
        self.assertTrue(self.ctrl.take_shot("首图", "活动", region=True))
        self.assertFalse(self.ctrl.overlay.isVisible())
        QTest.qWait(250)
        picker = self.ctrl._picker
        self.assertIsNotNone(picker)
        # 模拟在框选层上拖一块 150x90 的区域并确认
        picker._rect = QRect(50, 60, 150, 90)
        picker._confirm()
        QTest.qWait(100)
        self.assertIsNone(self.ctrl._picker)
        self.assertTrue(self.ctrl.overlay.isVisible())
        self.assertEqual(len(task["shots"]), 1)
        shot = task["shots"][0]
        self.assertEqual(shot["label"], "活动")
        img = QImage(shot["path"])
        self.assertEqual((img.width(), img.height()), (150, 90))
        self.assertEqual(self.ctrl.step, 2)      # 首图不自动推进

    def test_take_shot_tail_region_advances_step(self):
        task = self._start()
        self.ctrl._set_step(3)
        self.ctrl.take_shot("尾图", region=True)
        QTest.qWait(250)
        self.ctrl._picker._rect = QRect(10, 10, 200, 100)
        self.ctrl._picker._confirm()
        QTest.qWait(100)
        self.assertEqual(self.ctrl.step, 4)
        self.assertEqual(len(task["shots"]), 1)

    def test_region_cancel_restores_overlay_without_saving(self):
        task = self._start()
        self.ctrl.take_shot("首图", region=True)
        QTest.qWait(250)
        self.ctrl._picker._cancel()
        QTest.qWait(100)
        self.assertIsNone(self.ctrl._picker)
        self.assertTrue(self.ctrl.overlay.isVisible())
        self.assertEqual(task["shots"], [])

    def test_shot_anywhere_without_current_task_saves_to_chosen_task_folder(self):
        task = self._start()
        self.ctrl.close_current()               # 随时截图不要求当前有任务
        self.assertIsNone(self.ctrl.current_task())
        captured = {}

        def prompt(image, when):
            captured["size"] = (image.width(), image.height())
            opts = self.ctrl.shot_target_options()
            opt = next(o for o in opts if o["task"]["id"] == task["id"])
            captured["path"] = self.ctrl.save_shot_to_folder(
                image, opt["folder"], label="临时截图", task=opt["task"], when=when)

        self.ctrl._prompt_shot_target = prompt
        self.assertTrue(self.ctrl.shot_anywhere())
        self.assertFalse(self.ctrl.overlay.isVisible())
        self.assertFalse(self.ctrl.main_window.isVisible())
        QTest.qWait(250)
        picker = self.ctrl._picker
        self.assertIsNotNone(picker)
        picker._rect = QRect(100, 80, 320, 200)
        picker._confirm()
        QTest.qWait(100)

        self.assertTrue(self.ctrl.overlay.isVisible())
        self.assertTrue(self.ctrl.main_window.isVisible())
        self.assertEqual(captured["size"], (320, 200))
        self.assertTrue(captured["path"].startswith(task["folder"]))
        self.assertTrue(os.path.exists(captured["path"]))
        self.assertEqual(task["shots"][-1]["kind"], "截图")
        self.assertEqual(task["shots"][-1]["label"], "临时截图")
        self.assertIsNone(self.ctrl.current_task())

    def test_shot_anywhere_custom_folder_without_task(self):
        image = make_image(120, 80)
        custom = os.path.join(self.store.settings["root_path"], "手动精选")
        path = self.ctrl.save_shot_to_folder(image, custom, label="素材", task=None)
        self.assertTrue(os.path.isdir(custom))
        self.assertTrue(os.path.exists(path))
        self.assertIn("素材", os.path.basename(path))

    def test_shot_target_dialog_selects_and_maps_task(self):
        t1 = self._start()
        self.ctrl.close_current()
        t2 = self.ctrl.add_temp(self.ctrl.today(), "小B", "鸣潮", "周本", 40)
        t2 = self.ctrl.start_task(self.ctrl.today(), t2["id"])
        self.ctrl.close_current()
        dlg = ShotTargetDialog(None, self.ctrl, make_image(80, 60))
        try:
            self.assertTrue(bool(dlg.folder()))
            self.assertGreater(dlg.combo.count(), 1)
            self.assertIsNotNone(dlg.selected_task())
            # 浏览到其他文件夹：selected_task 为 None；浏览到某任务文件夹时又能匹配回该任务
            opt_t1 = next(o for o in self.ctrl.shot_target_options() if o["task"]["id"] == t1["id"])
            dlg._folder = opt_t1["folder"]
            self.assertEqual(dlg.selected_task()["id"], t1["id"])
            dlg._folder = os.path.join(self.store.settings["root_path"], "别的地方")
            self.assertIsNone(dlg.selected_task())
            # 切换下拉框更新文件夹
            dlg.combo.setCurrentIndex(1)
            self.assertEqual(dlg.selected_task()["id"], dlg._options[1]["task"]["id"])
            self.assertEqual(dlg.folder(), dlg._options[1]["folder"])
        finally:
            dlg.close()

    def test_dispatch_any_hotkey(self):
        calls = []
        fake = type("C", (), {"shot_anywhere": lambda self: calls.append(1)})()
        entry.dispatch(fake, None, "shot_any")
        self.assertEqual(calls, [1])


if __name__ == "__main__":
    unittest.main()
