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
        self.assertIn("Ctrl+Alt+Shift+K", all_text)
        self.assertIn("穿透", all_text)
        dlg.close()

        opened = []
        self.assertTrue(maybe_show_first_welcome(ctrl, None, exec_fn=lambda d: opened.append(d)))
        self.assertTrue(ctrl.settings["onboarded"])
        self.assertEqual(len(opened), 1)
        self.assertFalse(maybe_show_first_welcome(ctrl, None, exec_fn=lambda d: opened.append(d)))
        self.assertEqual(len(opened), 1)


if __name__ == "__main__":
    unittest.main()
