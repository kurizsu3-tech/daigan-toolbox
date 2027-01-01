"""新增功能测试：合并拆分与缺失提示、备份恢复、金额统计、超时与磁盘预警、计划复用、
删除与回收站清理、备注防抖与任务索引、标注绘制与框选层交互、设置页未保存提示、OBS 重连细节。"""
import csv
import datetime as dt
import os
import shutil
import tempfile
import unittest
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPoint, QRect  # noqa: E402
from PySide6.QtGui import QColor, QImage  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from app import capture, win32util  # noqa: E402
from app.controller import Controller  # noqa: E402
from app.models import new_schedule, parse_price_number  # noqa: E402
from app.obs import ObsClient, STATE_CONNECTED, STATE_RECORDING  # noqa: E402
from app.store import Store  # noqa: E402
from ui.region_select import RegionSelector  # noqa: E402
from ui.settings_view import SettingsView  # noqa: E402
from ui.views import TasksView  # noqa: E402

app = QApplication.instance() or QApplication([])


def temp_store():
    fd, path = tempfile.mkstemp(suffix=".json")
    os.close(fd)
    os.remove(path)
    return Store(path)


def make_img(w, h, color="#447799"):
    img = QImage(w, h, QImage.Format.Format_RGB32)
    img.fill(QColor(color))
    return img


class FakeOverlay:
    def __init__(self):
        self.visible = True

    def isVisible(self):
        return self.visible

    def hide(self):
        self.visible = False

    def show(self):
        self.visible = True

    def set_capture_hidden(self, hidden):
        pass


class BaseCase(unittest.TestCase):
    def setUp(self):
        self.store = temp_store()
        self.ctrl = Controller(self.store)
        self.ctrl.boot()
        self.root = tempfile.mkdtemp()
        self.store.set_settings({"root_path": self.root, "auto_copy_merged": False, "region_capture": False})
        self.ctrl.overlay = FakeOverlay()
        self.toasts = []
        self.ctrl.toast.connect(lambda lvl, text: self.toasts.append((lvl, text)))

    def _task_with_shots(self, count=2):
        it = self.ctrl.add_temp(self.ctrl.today(), "小A", "原神", "日常", 30)
        task = self.ctrl.start_task(self.ctrl.today(), it["id"])
        folder = self.ctrl._ensure_task_folder(task)
        for i in range(count):
            p = capture.save_shot(folder, "首图", f"L{i}", make_img(400, 300))
            task["shots"].append({"kind": "首图", "label": f"L{i}", "time": dt.datetime.now().isoformat(), "path": p})
        self.store.save()
        return task


class TestMergeFriendly(BaseCase):
    def test_width_scaling_and_auto_split_cleanup(self):
        d = tempfile.mkdtemp()
        paths = []
        for i in range(4):
            p = os.path.join(d, f"s{i}.png")
            make_img(400, 600, "#336699").save(p)
            paths.append(p)
        out = os.path.join(d, "合并_首图.png")
        parts = capture.merge_images_multi(paths, ["a", "b", "c", "d"], out, max_width=200,
                                           auto_split=True, max_height=380)
        self.assertGreater(len(parts), 1)
        self.assertTrue(all(os.path.exists(p) for p in parts))
        self.assertEqual(QImage(parts[0]).width(), 200)
        self.assertTrue(os.path.basename(parts[0]).endswith("_1.png"))
        # 再次合并成单张时，旧的 _2 分片要被清理
        parts2 = capture.merge_images_multi(paths[:1], ["a"], out, max_width=200, auto_split=True, max_height=380)
        self.assertEqual(parts2, [out])
        self.assertTrue(os.path.exists(out))
        self.assertFalse(os.path.exists(os.path.join(d, "合并_首图_2.png")))

    def test_merge_missing_files_and_copy_files(self):
        task = self._task_with_shots(3)
        os.remove(task["shots"][1]["path"])
        merged = self.ctrl.merge(task, "首图")
        self.assertTrue(merged and os.path.exists(merged))
        self.assertTrue(any("1 张原图缺失" in t for _l, t in self.toasts))
        # 剪贴板多文件复制：mimeData urls 数量一致
        self.assertTrue(capture.copy_images_or_files([merged, task["shots"][0]["path"]]))
        self.assertEqual(len(QApplication.clipboard().mimeData().urls()), 2)
        QApplication.clipboard().clear()      # offscreen 剪贴板插件退出时处理非图片 MIME 会崩，清掉即可
        # 0 张图给提示
        empty_task = {"shots": [], "folder": None}
        self.assertIsNone(self.ctrl.merge(empty_task, "尾图"))
        self.assertEqual(self.toasts[-1][0], "warn")


class TestBackupRestore(BaseCase):
    def test_auto_backup_and_restore_validation(self):
        it = self.ctrl.add_temp(self.ctrl.today(), "原客户", "原神", "日常", 20)
        self.store.save()
        b = self.store.auto_backup()
        self.assertTrue(b and os.path.exists(b) and "backups" in b)
        # 再改数据后恢复备份
        self.ctrl.delete_customer(it["source_id"] if it.get("source_id") else "") or None
        self.data_before = self.store.data
        ok, msg = self.ctrl.restore_data_from(b)
        self.assertTrue(ok, msg)
        self.assertIsNone(self.ctrl.data["current"])
        # 不合法备份文件不覆盖当前数据
        bad = os.path.join(self.root, "bad.json")
        with open(bad, "w", encoding="utf-8") as f:
            f.write('{"foo": 1}')
        ok2, _ = self.ctrl.restore_data_from(bad)
        self.assertFalse(ok2)
        with self.assertRaises(ValueError):
            self.store.restore_from_file(bad)
        # before-restore 备份文件已生成
        self.assertTrue(any(n.startswith("before-restore-") for n in os.listdir(self.store.backups_dir)))

    def test_settings_reloaded_signal_and_runtime(self):
        sigs = []
        self.ctrl.settingsReloaded.connect(lambda: sigs.append(1))
        self.store.save()
        b = self.store.auto_backup()
        self.ctrl.restore_data_from(b)
        self.assertEqual(sigs, [1])


class TestAmountAndStats(BaseCase):
    def test_parse_and_sync_amount(self):
        self.assertEqual(parse_price_number("30"), 30)
        self.assertEqual(parse_price_number("12.5元"), 12.5)
        self.assertIsNone(parse_price_number("120/月"))
        c = self.ctrl.save_customer({"name": "老板", "game": "原神", "content": "日常",
                                     "schedule": new_schedule("daily"), "price": "15", "est_minutes": 20})
        self.store.save()
        it = next(i for i in self.ctrl.plan()["items"] if i["source_id"] == c["id"])
        self.assertEqual(it["amount"], 15)
        task = self.ctrl.start_task(self.ctrl.today(), it["id"])
        self.assertEqual(task["amount"], 15)
        self.ctrl.update_item(self.ctrl.today(), it["id"], amount=20)
        self.assertEqual(task["amount"], 20)
        self.assertNotIn("amount", c)
        self.ctrl.update_task(task["id"], amount=25.5)
        self.assertEqual(it["amount"], 25.5)

    def test_tasks_view_summary_inline_and_csv(self):
        t1 = self._task_with_shots(1)
        t1["amount"] = 20
        t1["status"] = "done"
        t2 = self.ctrl.add_temp(self.ctrl.today(), "小B", "原神", "周本", 20)
        task2 = self.ctrl.start_task(self.ctrl.today(), t2["id"])
        task2["amount"] = 30
        task2["status"] = "inprogress"
        self.store.save()
        view = TasksView(self.ctrl)
        view.refresh()
        self.assertIn("¥50", view.summary.text())
        self.assertIn("完成 ¥20", view.summary.text())
        # 内联编辑金额
        row = next(i for i, t in enumerate(view._rows) if t["id"] == t1["id"])
        item = view.table.item(row, view.C_AMOUNT)
        item.setText("66")
        self.assertEqual(t1["amount"], 66)
        # 非法金额恢复原值并提示
        item.setText("abc")
        self.assertEqual(t1["amount"], 66)
        # CSV 导出中文状态和金额列
        csv_path = os.path.join(self.root, "out.csv")
        with mock.patch("ui.views.pick_save_path", return_value=csv_path):
            view.export_csv()
        with open(csv_path, "r", encoding="utf-8-sig", newline="") as f:
            rows = list(csv.reader(f))
        self.assertIn("本单金额(元)", rows[0])
        body = " ".join(" ".join(r) for r in rows[1:])
        self.assertIn("完成", body)
        self.assertIn("66", body)
        view.close()


class TestOvertimeDiskAndPerf(BaseCase):
    def test_overtime_remind_once_and_toggle(self):
        it = self.ctrl.add_temp(self.ctrl.today(), "慢单", "原神", "探索", 1)
        task = self.ctrl.start_task(self.ctrl.today(), it["id"])
        self.ctrl.next_step()
        self.ctrl.next_step()   # 代练中开始计时
        self.assertTrue(self.ctrl.is_running())
        task["segments"][0][0] = (dt.datetime.now() - dt.timedelta(seconds=120)).isoformat()
        before = len([1 for lvl, _ in self.toasts if lvl == "warn"])
        self.ctrl._check_overtime(task)
        self.ctrl._check_overtime(task)
        after = len([1 for lvl, _ in self.toasts if lvl == "warn"])
        self.assertEqual(after - before, 1)
        # 关闭开关后其它任务不提醒
        self.store.set_settings({"overtime_remind": False})
        self.ctrl._overtime_warned.clear()
        before2 = len(self.toasts)
        self.ctrl._check_overtime(task)
        self.assertEqual(len(self.toasts), before2)

    def test_disk_space_warning_throttled_and_disabled(self):
        self.store.set_settings({"min_free_disk_gb": 5})
        with mock.patch.object(capture, "disk_free_gb", return_value=2.3):
            self.assertFalse(self.ctrl._check_disk_space(self.root))
            self.assertFalse(self.ctrl._check_disk_space(self.root))
            warns = [t for l, t in self.toasts if l == "warn" and "剩余空间" in t]
            self.assertEqual(len(warns), 1)
        self.store.set_settings({"min_free_disk_gb": 0})
        self.assertTrue(self.ctrl._check_disk_space(self.root))

    def test_note_debounce_and_task_index(self):
        it = self.ctrl.add_temp(self.ctrl.today(), "备注", "原神", "日常", 10)
        task = self.ctrl.start_task(self.ctrl.today(), it["id"])
        self.store.save()
        with open(self.store.path, "r", encoding="utf-8") as f:
            old_disk = f.read()
        self.ctrl.set_note("新备注内容")
        self.assertEqual(task["note"], "新备注内容")
        with open(self.store.path, "r", encoding="utf-8") as f:
            self.assertEqual(f.read(), old_disk)     # 还没落盘
        self.ctrl.flush_note()
        self.assertEqual(Store(self.store.path).task(task["id"])["note"], "新备注内容")
        # 任务索引缓存增删正确
        self.store.task("nonexistent")
        self.store.invalidate_tasks()
        self.assertEqual(self.store.task(task["id"]), task)


class TestConsistencyAndRecycle(BaseCase):
    def _fake_recycle(self, path):
        if os.path.isdir(path):
            shutil.rmtree(path)
        elif os.path.exists(path):
            os.remove(path)
        return True

    def test_remove_shot_and_delete_task_recycle_and_guard(self):
        task = self._task_with_shots(2)
        p0 = task["shots"][0]["path"]
        with mock.patch.object(win32util, "move_to_recycle_bin", side_effect=self._fake_recycle):
            self.ctrl.remove_shot(task["id"], 0, delete_file=True)
            self.assertFalse(os.path.exists(p0))
            self.assertEqual(len(task["shots"]), 1)
            # 任务文件夹删；外部目录保护不删
            outside = tempfile.mkdtemp()
            self.assertFalse(self.ctrl._inside_roots(outside, [self.root]))
        # delete_task 回收站处理
        folder = task["folder"]
        with mock.patch.object(win32util, "move_to_recycle_bin", side_effect=self._fake_recycle) as m:
            self.ctrl.close_current()
            ok = self.ctrl.delete_task(task["id"], delete_files=True)
            self.assertTrue(ok)
            self.assertIsNone(self.store.task(task["id"]))
            self.assertFalse(os.path.exists(folder))
            m.assert_called_with(folder)

    def test_cleanup_modes(self):
        today_s = self.ctrl.today().isoformat()
        old_dir = os.path.join(self.root, "2020-01-01", "old_task")
        new_dir = os.path.join(self.root, today_s, "new_task")
        orphan_dir = os.path.join(self.root, "2020-01-01", "orphan")
        for d in (old_dir, new_dir, orphan_dir):
            os.makedirs(d)
            make_img(20, 20).save(os.path.join(d, "首图_a.png"))
        make_img(20, 20).save(os.path.join(old_dir, "合并_首图.png"))
        # 任务关联 old_dir
        task = self._task_with_shots(0)
        task["folder"] = old_dir
        task["shots"] = [{"kind": "首图", "label": "", "time": dt.datetime.now().isoformat(),
                          "path": os.path.join(old_dir, "首图_a.png")}]

        p0 = self.ctrl.scan_cleanup(0, days=30)
        self.assertIn(os.path.join(old_dir, "首图_a.png"), p0["files"])
        self.assertNotIn(os.path.join(old_dir, "合并_首图.png"), p0["files"])
        self.assertNotIn(os.path.join(new_dir, "首图_a.png"), p0["files"])

        p1 = self.ctrl.scan_cleanup(1, days=30)
        self.assertIn(old_dir, p1["folders"])
        self.assertNotIn(orphan_dir if False else new_dir, p1["folders"])

        p2 = self.ctrl.scan_cleanup(2, days=30)
        self.assertIn(orphan_dir, p2["folders"])
        self.assertNotIn(old_dir, p2["folders"])

        with mock.patch.object(win32util, "move_to_recycle_bin", side_effect=self._fake_recycle):
            self.ctrl.execute_cleanup(p0)
        self.assertTrue(os.path.exists(os.path.join(old_dir, "合并_首图.png")))
        self.assertFalse(os.path.exists(os.path.join(old_dir, "首图_a.png")))
        self.assertEqual(task["shots"], [])


class TestPlanAndCustomerReuse(BaseCase):
    def test_copy_and_clone_and_clone_customer(self):
        t = self.ctrl.today()
        y = t - dt.timedelta(days=1)
        temp = self.ctrl.add_temp(y, "临时1", "原神", "采集", 15)
        daily = self.ctrl.add_temp(t, "日常占位", "原神", "委托", 10)
        self.ctrl.copy_plan_items(y, t, temp_only=True)
        items = self.ctrl.plan(t)["items"]
        self.assertTrue(any(i["name"] == "临时1" and i["id"] != temp["id"] and i["status"] == "todo" for i in items))
        # 去重：再复制一次数量不变
        n = len(items)
        self.assertEqual(self.ctrl.copy_plan_items(y, t, temp_only=True), 0)
        self.assertEqual(len(self.ctrl.plan(t)["items"]), n)
        # 单项复制到明天
        cloned = self.ctrl.clone_item(y, temp["id"], t + dt.timedelta(days=1))
        self.assertIsNotNone(cloned)
        self.assertEqual(cloned["type"], "temp")
        self.assertTrue(any(i["id"] == cloned["id"] for i in self.ctrl.plan(t + dt.timedelta(days=1))["items"]))

        c = self.ctrl.save_customer({"name": "包月老板", "game": "星铁", "content": "日常",
                                     "schedule": new_schedule("daily"), "price": "90/月"})
        cc = self.ctrl.clone_customer(c["id"])
        self.assertIsNotNone(cc)
        self.assertNotEqual(cc["id"], c["id"])
        self.assertEqual(cc["name"], c["name"])
        self.assertNotEqual(c["id"], "")


class TestAnnotation(BaseCase):
    def test_draw_annotations_mosaic_and_shapes(self):
        img = QImage(100, 100, QImage.Format.Format_RGB32)
        img.fill(QColor("#FFFFFF"))
        # 左半黑右半白，马赛克后中间块变成灰色调
        for x in range(50, 100):
            for y in range(100):
                img.setPixelColor(x, y, QColor("#000000"))
        shapes = [{"type": "mosaic", "rect": (40, 10, 20, 80), "block": 20}]
        out = capture.draw_annotations(img, shapes)
        c = out.pixelColor(45, 20)
        self.assertTrue(100 < c.red() < 200)     # 黑白混合变灰
        self.assertEqual(out.pixelColor(10, 10), img.pixelColor(10, 10))   # 外部不变
        # 原图不被修改
        self.assertEqual(img.pixelColor(45, 20).red(), 255)

    def test_region_selector_tools_and_output_image(self):
        from PySide6.QtCore import QEvent, QPointF, Qt
        from PySide6.QtGui import QMouseEvent
        from PySide6.QtTest import QTest

        def mouse(p, etype, pos, button=Qt.MouseButton.LeftButton, buttons=Qt.MouseButton.NoButton):
            QApplication.sendEvent(p, QMouseEvent(etype, QPointF(pos), QPointF(pos), button, buttons,
                                                 Qt.KeyboardModifier.NoModifier))

        picker = RegionSelector(make_img(500, 400), QPoint(0, 0))
        picker._rect = QRect(40, 50, 200, 150)
        picker._set_tool("rect")
        self.assertEqual(picker._tool, "rect")
        mouse(picker, QEvent.Type.MouseButtonPress, QPoint(60, 70), Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton)
        mouse(picker, QEvent.Type.MouseMove, QPoint(130, 120), Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton)
        mouse(picker, QEvent.Type.MouseButtonRelease, QPoint(130, 120))
        self.assertEqual(len(picker._shapes), 1)
        picker.undo_shape()
        self.assertEqual(picker._shapes, [])
        # 工具模式 Esc 先退回框选，不直接取消
        QTest.keyClick(picker, Qt.Key.Key_Escape)
        self.assertEqual(picker._tool, "select")
        # 添加标注并确认，output_image 带标注
        picker._shapes.append({"type": "rect", "rect": (10, 10, 60, 40), "color": "#FF0000", "width": 6})
        confirmed = []
        picker.confirmed.connect(lambda r: confirmed.append(r))
        picker.show()
        QTest.qWait(50)
        picker._confirm()
        app.processEvents()
        self.assertEqual(len(confirmed), 1)
        self.assertIsNotNone(picker.output_image)
        self.assertEqual((picker.output_image.width(), picker.output_image.height()), (200, 150))
        self.assertNotEqual(picker.output_image.pixelColor(10, 30), QColor("#447799"))


class TestSettingsDirtyAndVideo(BaseCase):
    def test_settings_dirty_apply_and_leave(self):
        sv = SettingsView(self.ctrl, None, None)
        try:
            self.assertFalse(sv._dirty)
            sv.region_capture.setChecked(not sv.region_capture.isChecked())
            self.assertTrue(sv._dirty)
            self.assertFalse(sv.dirty_label.isHidden())
            sv.video_seek_seconds.setValue(25)
            sv.video_target_app.setCurrentIndex(1)
            sv.merge_width.setCurrentIndex(3)
            sv.apply()
            self.assertFalse(sv._dirty)
            s = self.ctrl.settings
            self.assertEqual(s["video_seek_seconds"], 25)
            self.assertEqual(s["video_target_app"], "chrome")
            self.assertEqual(s["merge_width"], 1280)
            self.assertTrue(sv.confirm_leave())
            # 恢复数据时重新 load
            self.assertIs(sv.ctrl, self.ctrl)
        finally:
            sv.close()

    def test_control_video_lazy_media(self):
        calls = []
        fake_media = type("M", (), {"feedback": None})()
        self.ctrl._media = type("Holder", (), {})()
        # 直接测 control_video 参数透传（mock _media_ctrl）
        with mock.patch.object(self.ctrl, "_media_ctrl") as mc:
            ctrl_obj = mc.return_value
            self.assertTrue(self.ctrl.control_video("back"))
            self.assertTrue(self.ctrl.control_video("toggle"))
            self.assertEqual(ctrl_obj.control.call_count, 2)
            args, kwargs = ctrl_obj.control.call_args_list[0]
            self.assertEqual(args, ("back",))
            self.assertIn("seek_seconds", kwargs)

    def test_dispatch_video_actions(self):
        import main as entry
        got = []
        fake = type("C", (), {"control_video": lambda self, a: got.append(a)})()
        for a in ("video_toggle", "video_back", "video_forward"):
            entry.dispatch(fake, None, a)
        self.assertEqual(got, ["toggle", "back", "forward"])


class TestObsReconnectDetails(unittest.TestCase):
    def test_lost_recording_archived_once_and_duration_calibrated(self):
        obs = ObsClient()
        stopped = []
        obs.recordStopped.connect(lambda p: stopped.append(p))
        obs._state = STATE_RECORDING
        obs._current_file = "D:/rec/a.mkv"
        obs._want.set()
        obs._on_close(None, 1006, "")
        self.assertEqual(obs._state, "connecting")
        obs._got_record_status({"requestStatus": {"result": True},
                                "responseData": {"outputActive": False, "outputPath": ""}})
        self.assertEqual(stopped, ["D:/rec/a.mkv"])
        # 已 emit 过一次后清空 _lost_recording_file，不重复
        self.assertEqual(obs._lost_recording_file, "")

        obs2 = ObsClient()
        obs2._on_record_state({"outputActive": True, "outputPath": "D:/rec/b.mkv", "outputState": "started"})
        obs2._record_started_at = None
        obs2._got_record_status({"requestStatus": {"result": True},
                                 "responseData": {"outputActive": True, "outputDuration": 65000,
                                                  "outputState": "started"}})
        self.assertGreaterEqual(obs2.record_seconds, 64)
        self.assertEqual(obs2.state, STATE_RECORDING)


class TestCollapsedOverlayBar(unittest.TestCase):
    def test_collapsed_bar_shows_task_time_and_record_status(self):
        import time
        from app import timefmt
        from app.obs import ObsClient
        from ui.overlay import Overlay

        store = temp_store()
        obs = ObsClient()
        ctrl = Controller(store, obs)
        ctrl.boot()
        store.set_settings({"root_path": tempfile.mkdtemp()})
        it = ctrl.add_temp(ctrl.today(), "折叠测试", "原神", "日常", 30)
        task = ctrl.start_task(ctrl.today(), it["id"])
        ctrl.next_step()
        ctrl.next_step()
        self.assertTrue(ctrl.is_running())
        task["segments"][0][0] = (dt.datetime.now() - dt.timedelta(seconds=95)).isoformat()

        ov = Overlay(ctrl)
        try:
            self.assertTrue(ov.collapsed_bar.isHidden())
            ov.set_collapsed(True)
            self.assertFalse(ov.collapsed_bar.isHidden())
            self.assertTrue(ov.content.isHidden())
            self.assertEqual(ov.coll_state_label.text(), "计时中")
            self.assertEqual(ov.coll_time_label.text(), timefmt.fmt_clock(ctrl.elapsed_seconds()))
            self.assertGreaterEqual(ov.height(), 70)

            obs._state = "recording"
            obs._record_started_at = time.time() - 65
            obs._record_paused = False
            ov.update_record()
            self.assertIn("录制中", ov.coll_rec_label.text())
            self.assertIn("01:0", ov.coll_rec_label.text())
            obs._record_paused = True
            ov.update_record()
            self.assertIn("录制暂停", ov.coll_rec_label.text())
            obs._state = "off"
            ov.update_record()
            self.assertEqual(ov.coll_rec_label.text(), "OBS 未连接")

            ov.set_collapsed(False)
            self.assertTrue(ov.collapsed_bar.isHidden())
            self.assertFalse(ov.content.isHidden())
        finally:
            ov.close()


class TestV121Features(unittest.TestCase):
    def _make_ctrl_with_task(self):
        store = temp_store()
        ctrl = Controller(store)
        ctrl.boot()
        store.set_settings({"root_path": tempfile.mkdtemp(), "onboarded": False})
        it = ctrl.add_temp(ctrl.today(), "测试单", "原神", "日常", 30)
        task = ctrl.start_task(ctrl.today(), it["id"])
        ctrl.next_step()
        ctrl.next_step()
        return ctrl, task

    def test_selective_click_through_hit_test_win32(self):
        import ctypes
        import ctypes.wintypes as wt
        from ui.overlay import Overlay

        ctrl, _task = self._make_ctrl_with_task()
        ov = Overlay(ctrl)
        ov.show()
        app.processEvents()
        try:
            hwnd = int(ov.winId())

            def hit(widget):
                pt = widget.mapToGlobal(widget.rect().center())
                lp = ((pt.y() & 0xFFFF) << 16) | (pt.x() & 0xFFFF)
                msg = wt.MSG()
                msg.hwnd = hwnd
                msg.message = 0x0084
                msg.lParam = lp
                msg.pt = wt.POINT(pt.x(), pt.y())
                handled, res = ov.nativeEvent(b"windows_generic_MSG", ctypes.addressof(msg))
                return int(res) if handled else -999

            ov.set_click_through(True, persist=False, quiet=True)
            self.assertTrue(ov.click_through)
            self.assertFalse(bool(win32util.ex_style(hwnd) & 0x20))
            self.assertEqual(hit(ov.through_btn), 1)           # HTCLIENT：穿透按钮可点

            ov.set_collapsed(True)
            self.assertEqual(hit(ov.through_btn), 1)
            self.assertEqual(hit(ov.coll_timer_box), -1)       # HTTRANSPARENT：收起计时区穿透
            self.assertEqual(hit(ov.coll_rec_box), -1)         # HTTRANSPARENT：收起录制区穿透
            self.assertEqual(hit(ov.header), -1)               # 顶栏其它位置也穿透

            ov.set_collapsed(False)
            self.assertEqual(hit(ov.list_page.list), -1)
            ov.set_click_through(False, persist=False, quiet=True)
            self.assertNotEqual(hit(ov.list_page.list), -1)    # 关闭穿透后恢复正常点击
        finally:
            ov.set_click_through(False, persist=False, quiet=True)
            ov.close()

    def test_collapsed_click_pause_and_clickthrough_guard(self):
        from PySide6.QtTest import QTest
        from PySide6.QtCore import Qt
        from app.obs import ObsClient
        from ui.overlay import Overlay

        store = temp_store()
        obs = ObsClient()
        ctrl = Controller(store, obs)
        ctrl.boot()
        store.set_settings({"root_path": tempfile.mkdtemp()})
        it = ctrl.add_temp(ctrl.today(), "折叠点击", "原神", "日常", 20)
        ctrl.start_task(ctrl.today(), it["id"])
        ctrl.next_step()
        ctrl.next_step()
        self.assertTrue(ctrl.is_running())

        ov = Overlay(ctrl)
        ov.show()
        try:
            ov.set_collapsed(True)
            self.assertFalse(ov.coll_timer_box.isHidden())
            QTest.mouseClick(ov.coll_timer_box, Qt.MouseButton.LeftButton)
            self.assertFalse(ctrl.is_running())               # 点计时 -> 暂停
            QTest.mouseClick(ov.coll_time_label, Qt.MouseButton.LeftButton)
            self.assertTrue(ctrl.is_running())                # 再点计时 -> 继续

            obs._state = "recording"
            obs._record_paused = False
            with mock.patch.object(obs, "pause_record") as mp, mock.patch.object(obs, "resume_record") as mr:
                ov.update_record()
                QTest.mouseClick(ov.coll_rec_box, Qt.MouseButton.LeftButton)
                mp.assert_called_once()
                obs._record_paused = True
                ov.update_record()
                QTest.mouseClick(ov.coll_rec_box, Qt.MouseButton.LeftButton)
                mr.assert_called_once()

            ov.set_click_through(True, persist=False, quiet=True)
            with mock.patch.object(ctrl, "toggle_pause") as tp:
                ov.coll_timer_box.clicked.emit()
                tp.assert_not_called()                        # 穿透模式兜底守卫：不触发计时暂停
            ov.set_click_through(False, persist=False, quiet=True)
        finally:
            ov.close()

    def test_tray_menu_minimal_items(self):
        from PySide6.QtGui import QIcon
        from PySide6.QtWidgets import QWidget
        from app.tray import Tray

        ctrl, _ = self._make_ctrl_with_task()
        win = QWidget()
        win.show_normal = lambda: None
        ov = type("OV", (), {"isVisible": lambda self: True})()
        tr = Tray(ctrl, win, ov, QIcon(), lambda: None)
        tr._rebuild()
        texts = [a.text() for a in tr._menu.actions() if not a.isSeparator()]
        self.assertEqual(texts, ["显示主界面", "隐藏悬浮窗", "退出"])
        self.assertFalse(any("视频" in t for t in texts))
        self.assertIsInstance(win, QWidget)

    def test_first_run_welcome_dialog_and_once(self):
        from PySide6.QtWidgets import QLabel
        from ui.welcome import WelcomeDialog, maybe_show_first_welcome

        ctrl, _ = self._make_ctrl_with_task()
        self.assertFalse(ctrl.settings["onboarded"])
        dlg = WelcomeDialog(None, ctrl)
        all_text = "\n".join(l.text() for l in dlg.findChildren(QLabel))
        self.assertIn("网页视频", all_text)
        from app.constants import DEFAULT_HOTKEYS
        self.assertIn(DEFAULT_HOTKEYS["video_toggle"], all_text)
        self.assertIn("穿透", all_text)
        dlg.close()

        opened = []
        self.assertTrue(maybe_show_first_welcome(ctrl, None, exec_fn=lambda d: opened.append(d)))
        self.assertTrue(ctrl.settings["onboarded"])
        self.assertEqual(len(opened), 1)
        self.assertFalse(maybe_show_first_welcome(ctrl, None, exec_fn=lambda d: opened.append(d)))
        self.assertEqual(len(opened), 1)


class TestV121Polish(BaseCase):
    def test_remove_inprogress_item_syncs_task_table(self):
        ctrl, today = self.ctrl, self.ctrl.today()
        it = ctrl.add_temp(today, "进行中甲", "原神", "日常", 30)
        task = ctrl.start_task(today, it["id"])
        ctrl.next_step()
        ctrl.next_step()
        self.assertTrue(ctrl.is_running())
        folder = ctrl._ensure_task_folder(task)
        p = capture.save_shot(folder, "首图", "", make_img(20, 20))
        task["shots"].append({"kind": "首图", "label": "", "time": dt.datetime.now().isoformat(), "path": p})
        self.store.save()

        self.assertTrue(ctrl.remove_item(today, it["id"]))
        self.assertNotIn(it["id"], [x["id"] for x in ctrl.plan()["items"]])
        self.assertIsNone(ctrl.current_task())
        self.assertIsNone(ctrl.store.task(task["id"]))         # 同步从任务表移除
        self.assertIsNone(self.store.task(task["id"]))
        self.assertTrue(os.path.exists(p))                     # 截图文件仍保留在磁盘

    def test_delete_sync_both_directions(self):
        ctrl, today = self.ctrl, self.ctrl.today()
        # 方向 1：当日计划批量删除 -> 任务表同步删除（进行中和已完成都有任务记录）
        it_todo = ctrl.add_temp(today, "未开始", "原神", "日常", 10)
        it_run = ctrl.add_temp(today, "进行中", "原神", "日常", 10)
        it_done = ctrl.add_temp(today, "已完成", "原神", "日常", 10)
        t_run = ctrl.start_task(today, it_run["id"])
        ctrl.close_current()
        t_done = ctrl.start_task(today, it_done["id"])
        ctrl.close_current()
        ctrl.toggle_done(today, it_done["id"])

        self.assertEqual(ctrl.remove_items(today, [it_todo["id"], it_run["id"], it_done["id"]]), 3)
        for tid in (t_run["id"], t_done["id"]):
            self.assertIsNone(ctrl.store.task(tid))
        self.assertIsNone(ctrl.current_task())
        self.assertEqual(ctrl.plan(today)["items"], [])
        self.assertEqual(ctrl.data["tasks"], [])

        # 方向 2：任务表删除（单条 + 批量） -> 当日计划同步移除且日常不自动加回
        cust = ctrl.save_customer({"name": "日常老板", "game": "鸣潮", "content": "日常", "est_minutes": 20,
                                   "schedule": new_schedule("daily")})
        ctrl.plan(today)
        daily_it = next(i for i in ctrl.plan(today)["items"] if i.get("source_id") == cust["id"])
        t_daily = ctrl.start_task(today, daily_it["id"])
        it_extra = ctrl.add_temp(today, "临时X", "原神", "探索", 10)
        t_extra = ctrl.start_task(today, it_extra["id"])
        ctrl.close_current()

        self.assertTrue(ctrl.delete_task(t_daily["id"]))
        self.assertIsNone(ctrl.store.task(t_daily["id"]))
        self.assertNotIn(daily_it["id"], [i["id"] for i in ctrl.plan(today)["items"]])
        self.assertIn(cust["id"], ctrl.store.plan(today.isoformat())["removed_sources"])
        self.assertTrue(all(i.get("source_id") != cust["id"] for i in ctrl.plan(today)["items"]))

        self.assertEqual(ctrl.delete_tasks([t_extra["id"]]), 1)
        self.assertIsNone(ctrl.store.task(t_extra["id"]))
        self.assertNotIn(it_extra["id"], [i["id"] for i in ctrl.plan(today)["items"]])

    def test_deleted_recording_task_video_archived_to_original_folder(self):
        ctrl, today = self.ctrl, self.ctrl.today()
        it = ctrl.add_temp(today, "录制单", "原神", "日常", 20)
        task = ctrl.start_task(today, it["id"])
        folder = ctrl._ensure_task_folder(task)
        self.store.save()
        # 模拟 OBS 正在录制、删除任务时请求停止（stop_record 打桩不真发请求，稍后手动回调停止）
        src_dir = tempfile.mkdtemp()
        vid = os.path.join(src_dir, "obs_out.mp4")
        with open(vid, "wb") as f:
            f.write(b"fake-video")
        ctrl._recording_task_id = task["id"]
        task["record_started_by_tool"] = True
        self.store.set_settings({"obs_auto_stop": True})
        fake_obs = type("FakeObs", (), {"state": "recording", "stop_record": lambda self: None})()
        ctrl.obs = fake_obs
        ctrl.delete_task(task["id"])
        self.assertIn(task["id"], ctrl._pending_deleted_tasks)
        ctrl._on_record_stopped(vid)
        archived = os.listdir(folder)
        self.assertTrue(any(n.startswith("录屏_") and n.endswith(".mp4") for n in archived))
        self.assertNotIn(task["id"], ctrl._pending_deleted_tasks)

    def test_daily_skipped_in_plan_remove_but_temp_removed(self):
        ctrl, today = self.ctrl, self.ctrl.today()
        c = ctrl.save_customer({"name": "包月", "game": "鸣潮", "content": "日常", "est_minutes": 20,
                                "schedule": new_schedule("daily")})
        plan = ctrl.plan()
        daily = next(x for x in plan["items"] if x.get("source_id") == c["id"])
        t1 = ctrl.start_task(today, daily["id"])
        a = ctrl.add_temp(today, "临时A", "原神", "A", 10)
        b = ctrl.add_temp(today, "临时B", "原神", "B", 15)
        # 混合选中：临时项删掉，日常项跳过保留
        n = ctrl.remove_items(today, [daily["id"], a["id"]])
        self.assertEqual(n, 1)
        ids = [x["id"] for x in ctrl.plan(today)["items"]]
        self.assertIn(daily["id"], ids)
        self.assertNotIn(a["id"], ids)
        self.assertIn(b["id"], ids)
        self.assertNotIn(c["id"], plan["removed_sources"])
        self.assertIsNone(self.store.task(a["task_id"]))       # 临时项任务记录同步删
        self.assertIsNotNone(self.store.task(t1["id"]))        # 日常项任务记录未被动
        # 菜单里日常项没有可用的删除动作（只有禁用的提示项）
        from ui.plan_list import PlanList
        lst = PlanList(ctrl)
        lst.reload(ctrl.plan(today))
        m = lst.build_menu(next(x for x in ctrl.plan(today)["items"] if x["id"] == daily["id"]))
        del_actions = [act for act in m.actions() if "删除" in act.text()]
        self.assertTrue(del_actions and all(not act.isEnabled() for act in del_actions))
        self.assertTrue(any("总表" in act.text() for act in del_actions))
        lst.close()

    def test_delete_customer_keeps_past_and_started_task_records(self):
        import datetime as dt2
        ctrl, today = self.ctrl, self.ctrl.today()
        c = ctrl.save_customer({"name": "老客户", "game": "原神", "content": "日常", "est_minutes": 20,
                                "schedule": new_schedule("daily")})
        c2 = ctrl.save_customer({"name": "未开始客户", "game": "星铁", "content": "日常", "est_minutes": 20,
                                 "schedule": new_schedule("daily")})
        ctrl.plan(today)
        daily_today = next(i for i in ctrl.plan(today)["items"] if i.get("source_id") == c["id"])
        t_today = ctrl.start_task(today, daily_today["id"])
        t_today["segments"] = [[dt2.datetime.now().isoformat(), dt2.datetime.now().isoformat()]]
        ctrl.close_current()
        # 昨天的一条已完成历史任务记录
        from app.models import new_task
        past_item = {"id": "past_item_1", "type": "daily", "source_id": c["id"], "name": "老客户",
                     "game": "原神", "content": "日常", "est_minutes": 20}
        past_task = new_task((today - dt2.timedelta(days=1)).isoformat(), past_item)
        past_task["status"] = "done"
        past_task["segments"] = [["2026-12-30T10:00:00", "2026-12-30T10:30:00"]]
        self.store.data["tasks"].append(past_task)
        self.store.save()

        c2_daily = next(i for i in ctrl.plan(today)["items"] if i.get("source_id") == c2["id"])
        c2_empty_tid = c2_daily["task_id"]
        ctrl.delete_customer(c["id"])
        self.assertIsNone(self.store.customer(c["id"]))
        # 过往记录与今天已计时的记录全部保留，不随客户删除而删
        self.assertIsNotNone(self.store.task(past_task["id"]))
        self.assertIsNotNone(self.store.task(t_today["id"]))
        self.assertIn(daily_today["id"], [i["id"] for i in ctrl.plan(today)["items"]])
        # 删除未开始客户 c2：今天已排好的未开始项与关联任务记录同样不受影响
        ctrl.delete_customer(c2["id"])
        self.assertTrue(any(i.get("source_id") == c2["id"] for i in ctrl.plan(today)["items"]))
        self.assertIsNotNone(self.store.task(c2_empty_tid))

    def test_daily_tasks_created_in_table_only_on_due_today(self):
        ctrl, today = self.ctrl, self.ctrl.today()
        tomorrow = today + dt.timedelta(days=1)
        c = ctrl.save_customer({"name": "明日客户", "game": "原神", "content": "日常", "est_minutes": 20,
                                "schedule": new_schedule("daily")})
        # 未来日期的计划里有日常项，但不提前在任务表建记录
        plan_t = ctrl.plan(tomorrow)
        future_daily = next(i for i in plan_t["items"] if i.get("source_id") == c["id"])
        self.assertIsNone(future_daily.get("task_id"))
        self.assertFalse(any(t.get("source_id") == c["id"] and t["date"] == tomorrow.isoformat()
                             for t in ctrl.data["tasks"]))
        # 过去日期的计划查看时也不补建日常任务记录
        y = today - dt.timedelta(days=1)
        plan_y = ctrl.plan(y)
        y_daily = next(i for i in plan_y["items"] if i.get("source_id") == c["id"])
        self.assertIsNone(y_daily.get("task_id"))
        # 今天的计划项当天自动进任务表
        today_daily = next(i for i in ctrl.plan(today)["items"] if i.get("source_id") == c["id"])
        self.assertIsNotNone(self.store.task(today_daily["task_id"]))

    def test_planlist_menu_has_delete_on_inprogress_and_sort(self):
        from ui.plan_list import PlanList
        ctrl, today = self.ctrl, self.ctrl.today()
        it = ctrl.add_temp(today, "进行中乙", "星铁", "周本", 30)
        ctrl.start_task(today, it["id"])
        ctrl.next_step()
        ctrl.next_step()
        it = next(x for x in ctrl.plan()["items"] if x["id"] == it["id"])
        self.assertEqual(it["status"], "inprogress")

        lst = PlanList(ctrl)
        lst.reload(ctrl.plan())
        menu = lst.build_menu(it)
        texts = [a.text() for a in menu.actions()]
        self.assertIn("从今天的计划中删除", texts)       # 开始后右键依然有删除功能
        self.assertIn("排序任务列表", texts)
        # 多选状态菜单里出现批量删除项
        lst.item(0).setSelected(True)
        # 再造一项多选
        it2 = ctrl.add_temp(today, "丙", "原神", "日常", 10)
        lst.reload(ctrl.plan())
        row_of_2 = next(i for i in range(lst.count()) if lst.data_at(i)["id"] == it2["id"])
        row_of_1 = next(i for i in range(lst.count()) if lst.data_at(i)["id"] == it["id"])
        lst.item(row_of_2).setSelected(True)
        lst.item(row_of_1).setSelected(True)
        self.assertEqual(len(lst.selected_item_ids()), 2)
        m2 = lst.build_menu(lst.data_at(row_of_1))
        self.assertTrue(any("删除选中的 2 项" in a.text() for a in m2.actions()))
        lst.close()

    def test_sort_plan_modes(self):
        ctrl, today = self.ctrl, self.ctrl.today()
        a = ctrl.add_temp(today, "小B", "原神", "a", 40)
        b = ctrl.add_temp(today, "小A", "原神", "b", 10)
        c = ctrl.add_temp(today, "小C", "原神", "c", 25)
        ctrl.set_status(today, b["id"], "done")
        self.assertTrue(ctrl.sort_plan(today, "est_asc"))
        self.assertEqual([i["name"] for i in ctrl.plan()["items"][:2]], ["小A", "小C"])   # 纯预计用时排序：10分在前、25分次之
        ctrl.sort_plan(today, "name")
        self.assertEqual([i["name"] for i in ctrl.plan()["items"]], ["小A", "小B", "小C"])
        ctrl.sort_plan(today, "status")
        self.assertEqual(ctrl.plan()["items"][0]["name"], "小B")
        # status 模式：todo 在 done 前
        statuses = [i["status"] for i in ctrl.plan()["items"]]
        self.assertLess(max(i for i, s in enumerate(statuses) if s == "todo"),
                        min(i for i, s in enumerate(statuses) if s == "done"))

    def test_tasks_view_game_capsule_zebra_sort_and_batch(self):
        ctrl, today = self.ctrl, self.ctrl.today()
        tasks = []
        for i, (g, amt) in enumerate((("原神", 30), ("鸣潮", 10), ("星铁", 20))):
            it = ctrl.add_temp(today, f"老板{i}", g, f"内容{i}", 20)
            t = ctrl.start_task(today, it["id"])
            t["amount"] = amt
            ctrl.close_current()
            tasks.append(t)
        self.store.save()

        from PySide6.QtWidgets import QLabel
        from ui.views import TasksView, game_tag_colors
        self.assertEqual(game_tag_colors("原神"), game_tag_colors("原神"))
        view = TasksView(ctrl)
        view.refresh()
        try:
            # 游戏列胶囊 cellWidget 存在
            w0 = view.table.cellWidget(0, view.C_GC)
            self.assertIsNotNone(w0)
            labels = w0.findChildren(QLabel)
            self.assertTrue(any("border-radius" in l.styleSheet() for l in labels))
            # 斑马纹相邻行背景不同
            c0 = view.table.item(0, view.C_NAME).background().color().name()
            c1 = view.table.item(1, view.C_NAME).background().color().name()
            self.assertNotEqual(c0, c1)
            # 金额列表头排序：第一次升序、第二次降序
            view._on_header_sort(view.C_AMOUNT)
            self.assertEqual([t["amount"] for t in view._rows[:3]], [10, 20, 30])
            view._on_header_sort(view.C_AMOUNT)
            self.assertEqual([t["amount"] for t in view._rows[:3]], [30, 20, 10])
            # 批量选中删除任务记录
            view.table.selectRow(0)
            view.table.item(1, view.C_NAME).setSelected(True)
            ids = view._selected_task_ids()
            self.assertEqual(len(ids), 2)
            with mock.patch("ui.views.ask_yes", return_value=True):
                view.delete_selected_batch(ids, False)
            for tid in ids:
                self.assertIsNone(self.store.task(tid))
        finally:
            view.close()

    def test_welcome_sections_under_20_chars_and_no_highlight(self):
        from ui.welcome import SECTIONS
        self.assertLessEqual(len(SECTIONS), 6)
        for _ic, title, body, _tag in SECTIONS:
            self.assertLessEqual(len(body), 20, f"介绍超20字：{body}")
        joined = " ".join(x for row in SECTIONS for x in row if isinstance(x, str))
        self.assertNotIn("重点", joined)


class TestAutoSyncPlanTasks(BaseCase):
    def test_new_temp_shows_in_tasks_immediately_as_pending_and_reuses_task(self):
        from ui.views import TasksView
        ctrl, today = self.ctrl, self.ctrl.today()
        it = ctrl.add_temp(today, "刚加的临时", "原神", "采集", 20)
        self.assertIsNotNone(it["task_id"])
        task = self.store.task(it["task_id"])
        self.assertEqual(task["status"], "todo")
        self.assertEqual(task["segments"], [])

        view = TasksView(ctrl)
        view.refresh()
        try:
            row = next(i for i, t in enumerate(view._rows) if t["id"] == task["id"])
            self.assertEqual(view.table.item(row, view.C_STATUS).text(), "待开始")
        finally:
            view.close()

        n_before = len(ctrl.data["tasks"])
        started = ctrl.start_task(today, it["id"])
        self.assertEqual(started["id"], task["id"])       # 复用预建记录，不产生重复行
        self.assertEqual(len(ctrl.data["tasks"]), n_before)
        self.assertEqual(it["status"], "inprogress")
        self.assertEqual(task["status"], "inprogress")

    def test_customer_add_edit_disable_syncs_plan_and_tasks(self):
        ctrl, today = self.ctrl, self.ctrl.today()
        c = ctrl.save_customer({"name": "新老板", "game": "鸣潮", "content": "日常清体", "est_minutes": 25,
                                "schedule": new_schedule("daily"), "price": "20"})
        item = next(i for i in ctrl.plan(today)["items"] if i.get("source_id") == c["id"])
        self.assertIsNotNone(item["task_id"])
        task = self.store.task(item["task_id"])
        self.assertEqual(task["status"], "todo")
        self.assertEqual(task["content"], "日常清体")
        self.assertEqual(task["amount"], 20)          # 纯数字价格自动带出金额

        # 总表改内容 -> 同步到当日计划项和任务表关联记录
        form = {"name": "新老板", "game": "鸣潮", "content": "日常+周本", "est_minutes": 40,
                "schedule": new_schedule("daily"), "price": "30"}
        ctrl.save_customer(form, cid=c["id"])
        self.assertEqual(item["content"], "日常+周本")
        self.assertEqual(task["content"], "日常+周本")
        self.assertEqual(task["est_minutes"], 40)

        # 停用客户 -> 今天已排好的项和任务记录不受影响，只影响未来日期预览
        ctrl.set_customer_enabled(c["id"], False)
        self.assertTrue(any(i.get("source_id") == c["id"] for i in ctrl.plan(today)["items"]))
        self.assertIsNotNone(self.store.task(task["id"]))
        tomorrow = today + dt.timedelta(days=1)
        self.assertNotIn("新老板", [i["name"] for i in ctrl.preview_plan(tomorrow)["items"]])

        # 重新启用 -> 未来预览恢复自动排入
        ctrl.set_customer_enabled(c["id"], True)
        self.assertIn("新老板", [i["name"] for i in ctrl.preview_plan(tomorrow)["items"]])

    def test_skip_status_and_task_status_edits_sync(self):
        ctrl, today = self.ctrl, self.ctrl.today()
        it = ctrl.add_temp(today, "状态测试", "原神", "日常", 15)
        ctrl.toggle_skip(today, it["id"])
        self.assertEqual(it["status"], "skip")
        self.assertEqual(ctrl.store.task(it["task_id"])["status"], "skip")
        ctrl.toggle_skip(today, it["id"])
        self.assertEqual(ctrl.store.task(it["task_id"])["status"], "todo")
        # 任务表改状态 -> 计划项同步
        ctrl.update_task(it["task_id"], status="skip")
        self.assertEqual(it["status"], "skip")
        ctrl.update_task(it["task_id"], status="todo")
        self.assertEqual(it["status"], "todo")

    def test_future_preview_and_rollover_with_precreated_task_records(self):
        from app import scheduler as S
        ctrl, today = self.ctrl, self.ctrl.today()
        y = today - dt.timedelta(days=1)
        c = ctrl.save_customer({"name": "周常老板", "game": "原神", "content": "初版内容",
                                "schedule": new_schedule("daily")})
        # 昨天已生成日常项并预建了 task_id，同时加一个昨天没做完的临时任务
        plan_y = ctrl.plan(y)
        temp_y = ctrl.add_temp(y, "顺延临时", "原神", "活动", 30)
        old_temp_task_id = temp_y["task_id"]
        # 改总表内容后，未来预览应把预建了 task_id 但未计时的日常项当作未开始刷新
        form = {"name": "周常老板", "game": "原神", "content": "新版内容",
                "schedule": new_schedule("daily"), "est_minutes": None}
        ctrl.save_customer(form, cid=c["id"])
        prev = ctrl.preview_plan(today + dt.timedelta(days=1))
        daily_prev = next(i for i in prev["items"] if i.get("source_id") == c["id"])
        self.assertEqual(daily_prev["content"], "新版内容")

        # 顺延到今天后：今天的顺延项有任务记录，昨天的占位原项不重复保留空任务记录
        S.rollover(ctrl.data, today)
        ctrl._ensure_plan(today)
        ctrl._ensure_plan(y)
        carried = next(i for i in ctrl.plan(today)["items"] if i["name"] == "顺延临时" and i.get("carried_from"))
        self.assertIsNotNone(self.store.task(carried["task_id"]))
        old_y_item = next(i for i in plan_y["items"] if i["name"] == "顺延临时")
        self.assertIsNone(old_y_item.get("task_id"))
        named = [t for t in ctrl.data["tasks"] if t["name"] == "顺延临时"]
        self.assertEqual(len(named), 1)


class TestStartupSyncCheck(unittest.TestCase):
    def test_upgrade_legacy_removed_sources_cleared_on_boot(self):
        import datetime as dt2
        fd, path = tempfile.mkstemp(suffix=".json")
        os.close(fd)
        os.remove(path)
        store = Store(path)
        today = dt2.date.today()
        tomorrow = today + dt2.timedelta(days=1)
        # 构造老版本遗留数据：enabled 日常客户在 removed_sources 里，且计划里没有它；另有停用与隔天规则客户
        s_due = store.data["settings"]
        c_due = new_customer_for_test("老客户A", "原神", "daily", enabled=True)
        c_off = new_customer_for_test("已停用B", "原神", "daily", enabled=False)
        other_wd = tomorrow.isoweekday()
        c_wk = new_customer_for_test("明天才做C", "星铁", "daily", enabled=True)
        c_wk["schedule"]["type"] = "weekly"
        c_wk["schedule"]["weekdays"] = [other_wd]
        store.data["customers"] = [c_due, c_off, c_wk]
        store.data["plans"] = {
            today.isoformat(): {"date": today.isoformat(), "items": [], "removed_sources": [c_due["id"]], "initialized": True}
        }
        store.save()

        ctrl = Controller(store)
        notes = ctrl.boot()
        items = ctrl.plan(today)["items"]
        names = [i["name"] for i in items]
        self.assertIn("老客户A", names)          # 被 removed_sources 挡住的旧客户已补进来
        self.assertNotIn("已停用B", names)
        self.assertNotIn("明天才做C", names)
        self.assertNotIn(c_due["id"], ctrl.store.plan(today.isoformat())["removed_sources"])
        due_item = next(i for i in items if i.get("source_id") == c_due["id"])
        task = store.task(due_item["task_id"])
        self.assertIsNotNone(task)               # 同步创建任务表记录
        self.assertEqual(task["status"], "todo")
        self.assertTrue(any("启动同步检查" in n for n in notes))

        # 模拟第二次启动：幂等，不重复加计划项也不重复加任务记录
        store2 = Store(path)
        ctrl2 = Controller(store2)
        notes2 = ctrl2.boot()
        self.assertEqual(len(ctrl2.plan(today)["items"]), len(items))
        self.assertEqual(len(store2.data["tasks"]), len(ctrl.data["tasks"]))
        self.assertFalse(any("启动同步检查" in n for n in notes2))


def new_customer_for_test(name, game, sched_type, enabled=True):
    from app.models import new_customer
    c = new_customer(name, game, "日常", new_schedule(sched_type), 20)
    c["enabled"] = enabled
    return c


if __name__ == "__main__":
    unittest.main()
