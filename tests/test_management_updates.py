"""任务管理合并、快速任务、任务目录层级、每日日志与每周备份测试。"""
import datetime as dt
import json
import os
import shutil
import tempfile
import unittest
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from app.controller import Controller  # noqa: E402
from app.models import new_schedule  # noqa: E402
from app.store import Store  # noqa: E402
from PySide6.QtGui import QFontInfo  # noqa: E402

from ui import assets, style as st  # noqa: E402
from ui.dialogs import TempTaskDialog  # noqa: E402
from ui.main_window import NAV, MainWindow  # noqa: E402
from ui.plan_list import PlanDelegate  # noqa: E402
from ui.overlay import Overlay  # noqa: E402
from ui.views import TasksView  # noqa: E402

app = QApplication.instance() or QApplication([])


class ManagementUpdatesTest(unittest.TestCase):
    def setUp(self):
        self.base = tempfile.mkdtemp(prefix="daigan-mgmt-test-")
        self.addCleanup(shutil.rmtree, self.base, True)
        self.store = Store(os.path.join(self.base, "data.json"))
        self.root = os.path.join(self.base, "shots")
        self.store.set_settings({"root_path": self.root, "close_to_tray": False, "motion_enabled": False})
        self.ctrl = Controller(self.store)
        self.ctrl.boot()
        self.today = self.ctrl.today()

    def _save_customer(self, name="老客户", game="原神", content="日常体力", price="18"):
        return self.ctrl.save_customer({"name": name, "game": game, "content": content,
                                       "schedule": new_schedule("daily"), "price": price,
                                       "est_minutes": 35})

    def test_normal_font_is_used_without_smiley_substitution(self):
        fam = assets.load_fonts()
        self.assertNotIn("Smiley", fam)
        self.assertNotIn("Smiley", QFontInfo(st.font(13)).family())
        from app import demo
        self.assertNotIn("Smiley", demo._demo_font_family())

    def test_merged_navigation_and_tabs(self):
        keys = [k for k, _label, _icon in NAV]
        self.assertEqual(keys, ["plan", "tasks", "calendar", "settings"])
        self.assertEqual(dict((k, label) for k, label, _i in NAV)["tasks"], "任务管理")
        win = MainWindow(self.ctrl, None, None)
        win.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
        try:
            win.show_page("customers")
            self.assertIs(win.stack.currentWidget(), win.task_center_view)
            self.assertEqual(win.task_center_view.tabs.currentIndex(), 1)
            self.assertEqual(win.task_center_view.tabs.tabText(1), "客户表")
            win.show_page("tasks")
            self.assertEqual(win.task_center_view.tabs.currentIndex(), 0)
            self.assertEqual(win.task_center_view.tabs.tabText(0), "任务表")
            win.show_page("settings")
            self.assertIs(win.stack.currentWidget(), win.settings_view)
            with mock.patch("ui.settings_view.capture.open_path") as open_path:
                win.settings_view._open_today_log()
                self.assertEqual(open_path.call_args[0][0], self.store.log_path(self.today.isoformat()))
                win.settings_view._open_logs_dir()
                self.assertEqual(open_path.call_args[0][0], self.store.logs_dir)
        finally:
            win.settings_view.close_to_tray.setChecked(False)
            win.close()

    def test_quick_task_autofill_marker_and_folders(self):
        self._save_customer()
        normal = self.ctrl.add_temp(self.today, "最近老板", "星铁", "模拟宇宙", 50)
        self.assertFalse(normal.get("is_quick"))

        item = self.ctrl.add_quick(self.today)
        self.assertTrue(item["is_quick"])
        self.assertEqual(item["type"], "temp")
        self.assertEqual((item["name"], item["game"], item["content"]), ("最近老板", "星铁", "模拟宇宙"))
        task = self.store.task(item["task_id"])
        self.assertTrue(task["is_quick"])
        day_dir = os.path.join(self.root, self.today.isoformat())
        self.assertTrue(os.path.isdir(task["folder"]))
        self.assertEqual(os.path.dirname(task["folder"]), day_dir)
        self.assertEqual(os.path.dirname(os.path.dirname(task["folder"])), self.root)

        named = self.ctrl.add_quick(self.today, name="老客户")
        self.assertEqual((named["game"], named["content"]), ("原神", "日常体力"))
        self.assertEqual(named["amount"], 18)
        named_task = self.store.task(named["task_id"])
        self.assertNotEqual(named_task["folder"], task["folder"])
        self.assertTrue(os.path.isdir(named_task["folder"]))

        tags = PlanDelegate(self.ctrl)._tags(item)
        self.assertIn("快速任务", [text for text, _color in tags])

        view = TasksView(self.ctrl)
        view.refresh()
        view.type.setCurrentText("快速任务")
        self.assertTrue(view._rows)
        self.assertTrue(all(t.get("is_quick") for t in view._rows))
        self.assertIn("快速任务", [view.table.item(r, view.C_TYPE).text() for r in range(view.table.rowCount())])
        view.type.setCurrentText("临时")
        self.assertTrue(all(not t.get("is_quick") for t in view._rows))
        view.close()

    def test_dialog_quick_mode_and_customer_autofill(self):
        defaults = self.ctrl.quick_defaults()
        dlg = TempTaskDialog(None, ["原神"], quick=True, defaults=defaults)
        vals = dlg.values()
        self.assertTrue(vals[5])
        self.assertTrue(all(vals[:3]))
        dlg.quick.setChecked(False)
        self.assertFalse(dlg.values()[5])
        dlg.close()

        dlg2 = TempTaskDialog(None, ["原神"], customers=[{
            "name": "匹配客户", "game": "鸣潮", "content": "深渊"}])
        dlg2.name.setText("匹配客户")
        dlg2._fill_from_name()
        dlg2.quick.setChecked(True)
        self.assertEqual(dlg2.game.currentText(), "鸣潮")
        self.assertEqual(dlg2.content.text(), "深渊")
        dlg2.close()

    def test_daily_operation_logs_and_retention(self):
        c = self._save_customer()
        self.ctrl.save_customer({"price": "25"}, cid=c["id"])
        item = self.ctrl.add_quick(self.today, name=c["name"])
        task = self.store.task(item["task_id"])
        self.ctrl.update_task(task["id"], amount=30, note="已收款")
        self.ctrl.set_task_done(task["id"], True)
        self.ctrl.delete_task(task["id"])
        self.ctrl.delete_customer(c["id"])

        logs = self.store.daily_logs(self.today)
        actions = [r["action"] for r in logs]
        for expected in ("新增客户", "修改客户", "新增快速任务", "修改任务", "删除任务记录", "删除客户"):
            self.assertIn(expected, actions)
        edit_logs = [r for r in logs if r["action"] == "修改客户"]
        self.assertTrue(any("价格" in r["detail"] for r in edit_logs))

        old8 = self.today - dt.timedelta(days=8)
        old7 = self.today - dt.timedelta(days=7)
        self.store.append_log("旧操作8", when=dt.datetime.combine(old8, dt.time(12, 0)))
        self.store.append_log("旧操作7", when=dt.datetime.combine(old7, dt.time(12, 0)))
        self.store.cleanup_logs(today=self.today)
        self.assertFalse(any(r["action"] == "旧操作8" for r in self.store.daily_logs(old8)))
        self.assertTrue(any(r["action"] == "旧操作7" for r in self.store.daily_logs(old7)))
        self.assertFalse(os.path.exists(os.path.join(self.store.logs_dir, old8.isoformat() + ".json")))

        with open(self.store.log_path(self.today.isoformat()), "r", encoding="utf-8") as f:
            saved_logs = json.load(f)
        self.assertTrue(any(r.get("category") == "客户" for r in saved_logs))

    def test_redundant_controls_removed_and_unique_actions_kept(self):
        win = MainWindow(self.ctrl, None, None)
        win.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
        try:
            pv = win.plan_view
            self.assertFalse(hasattr(pv, "start_a"))
            self.assertFalse(hasattr(pv, "more_btn"))
            self.assertFalse(hasattr(pv, "batch_del_btn"))
            self.assertEqual(pv.add_btn.text(), "新增任务")
            item = self.ctrl.add_temp(self.today, "右键客户", "原神", "日常", 20)
            menu = pv.list.build_menu(item)
            labels = [a.text() for a in menu.actions()]
            self.assertIn("复用其它日期的未完成计划…", labels)
            self.assertIn("修改属性…", labels[0])

            tv = win.tasks_view
            self.assertFalse(hasattr(tv, "add_quick_btn"))
            self.assertFalse(hasattr(tv, "day_folder_btn"))
            self.assertEqual(tv.add_task_btn.text(), "新增任务")

            sv = win.settings_view
            self.assertIsNot(sv.reset_appearance_btn.parentWidget(), sv)
            self.assertTrue(sv.bg_dim.isEnabled())
            mist_idx = sv.bg_combo.findData("mist")
            sv.bg_combo.setCurrentIndex(mist_idx)
            self.assertFalse(sv.bg_dim.isEnabled())
            self.assertFalse(sv.bg_blur.isEnabled())
            with mock.patch("ui.settings_view.CleanupDialog.run") as run_cleanup:
                sv._open_cleanup()
                run_cleanup.assert_called_once_with(sv, self.ctrl)
        finally:
            win.settings_view._set_dirty(False)
            win.settings_view.close_to_tray.setChecked(False)
            win.close()

        ov = Overlay(self.ctrl)
        try:
            self.assertFalse(hasattr(ov.list_page, "add_btn"))
            self.assertFalse(hasattr(ov.list_page, "footer"))
            self.assertFalse(ov.add_btn.isHidden())
            task_item = self.ctrl.add_temp(self.today, "尾图客户", "原神", "尾图", 30)
            self.ctrl.start_task(self.today, task_item["id"])
            ov.refresh()
            self.assertTrue(ov.task_page.pause_btn.isHidden())
            self.ctrl.next_step()
            self.ctrl.next_step()
            ov.refresh()
            self.assertEqual(self.ctrl.step, 3)
            self.assertFalse(ov.task_page.pause_btn.isHidden())
            self.ctrl.next_step()
            ov.refresh()
            self.assertEqual(self.ctrl.step, 4)
            self.assertTrue(ov.task_page.pause_btn.isHidden())
        finally:
            ov.close()

    def test_weekly_backup_once_per_week_and_manual_extra(self):
        initial = self.store.weekly_backups()
        self.assertEqual(len(initial), 1)
        day1 = dt.datetime(2027, 1, 6, 9, 0, 0)
        day2 = dt.datetime(2027, 1, 8, 18, 0, 0)
        next_week = dt.datetime(2027, 1, 13, 9, 0, 0)
        wk_dir = self.store.weekly_backups_dir
        for name in os.listdir(wk_dir):
            os.remove(os.path.join(wk_dir, name))

        first = self.store.weekly_backup(now=day1)
        self.assertTrue(first and os.path.isfile(first))
        self.assertIsNone(self.store.weekly_backup(now=day2))
        extra = self.store.weekly_backup(now=day2, force=True)
        self.assertTrue(extra and extra != first)
        self.assertTrue(self.store.weekly_backup(now=next_week))
        with open(first, "r", encoding="utf-8") as f:
            snapshot = json.load(f)
        self.assertEqual(self.store.validate_backup_data(snapshot), (True, ""))
        self.store.weekly_backup(now=dt.datetime(2027, 1, 14, 9), force=True, max_keep=2)
        self.assertLessEqual(len(self.store.weekly_backups()), 2)


if __name__ == "__main__":
    unittest.main()
