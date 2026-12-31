"""本次修 bug / 优化对应的回归测试：日历实时同步、提示位置、录屏归档、折叠、外侧录制按钮、右键改属性。"""
import datetime as dt
import os
import tempfile
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QWidget  # noqa: E402

from app import scheduler as S  # noqa: E402
from app.controller import Controller  # noqa: E402
from app.models import new_schedule  # noqa: E402
from app.obs import ObsClient  # noqa: E402
from app.store import Store  # noqa: E402
from ui.overlay import Overlay  # noqa: E402
from ui.plan_list import PlanList  # noqa: E402
from ui.views import CalendarView, TasksView  # noqa: E402
from ui.widgets import Toast  # noqa: E402

app = QApplication.instance() or QApplication([])


def temp_store():
    fd, path = tempfile.mkstemp(suffix=".json")
    os.close(fd)
    os.remove(path)
    return Store(path)


def form(name="小A", schedule=None, **kw):
    values = {"name": name, "game": "终末地", "content": "日常", "est_minutes": 30,
              "schedule": schedule or new_schedule("daily"), "price": "", "contact": "",
              "account_note": "", "note": ""}
    values.update(kw)
    return values


class FakeObs:
    """够控制器用的假 OBS：只需要 state / state_text / start_record / stop_record。"""

    def __init__(self):
        self.state = "connected"
        self.state_text = "OBS 就绪"
        self.current_file = ""
        self.record_paused = False
        self.started = 0
        self.stopped = 0
        self.paused = 0
        self.resumed = 0

    def start_record(self):
        self.started += 1
        self.state = "recording"

    def stop_record(self):
        self.stopped += 1
        self.state = "connected"

    def pause_record(self):
        self.paused += 1
        self.record_paused = True

    def resume_record(self):
        self.resumed += 1
        self.record_paused = False


class TestCalendarSync(unittest.TestCase):
    def test_preview_day_uses_master_schedule_without_writing(self):
        ctrl = Controller(temp_store())
        ctrl.boot()
        c = ctrl.save_customer(form("小A"))
        future = ctrl.today() + dt.timedelta(days=2)
        plan = ctrl.preview_plan(future)
        self.assertIn("小A", [it["name"] for it in plan["items"]])
        self.assertNotIn(future.isoformat(), ctrl.data["plans"])          # 预览不写盘

        other_day = future.isoweekday() % 7 + 1
        ctrl.save_customer(form("小A", new_schedule("weekly", weekdays=[other_day]), content="日常+活动"), c["id"])
        self.assertNotIn("小A", [it["name"] for it in ctrl.preview_plan(future)["items"]])
        ctrl.save_customer(form("小A", new_schedule("daily"), content="日常+活动"), c["id"])
        names = [(it["name"], it["content"]) for it in ctrl.preview_plan(future)["items"]]
        self.assertIn(("小A", "日常+活动"), names)                        # 总表改了内容，未来日期跟着变
        ctrl.set_customer_enabled(c["id"], False)
        self.assertNotIn("小A", [it["name"] for it in ctrl.preview_plan(future)["items"]])

    def test_today_keeps_items_when_customer_disabled_or_deleted_but_future_updates(self):
        ctrl = Controller(temp_store())
        ctrl.boot()
        c = ctrl.save_customer(form("小A"))
        self.assertEqual([it["name"] for it in ctrl.plan()["items"]], ["小A"])
        tomorrow = ctrl.today() + dt.timedelta(days=1)
        # 停用：今天已排好的不受影响，明天预览不再自动排入；重新启用明天恢复
        ctrl.set_customer_enabled(c["id"], False)
        self.assertEqual([it["name"] for it in ctrl.plan()["items"]], ["小A"])
        self.assertNotIn("小A", [it["name"] for it in ctrl.preview_plan(tomorrow)["items"]])
        ctrl.set_customer_enabled(c["id"], True)
        self.assertIn("小A", [it["name"] for it in ctrl.preview_plan(tomorrow)["items"]])
        # 改规则不再命中明天，但今天已排好的仍保留
        other_day = tomorrow.isoweekday() % 7 + 1
        ctrl.save_customer(form("小A", new_schedule("weekly", weekdays=[other_day])), c["id"])
        self.assertEqual([it["name"] for it in ctrl.plan()["items"]], ["小A"])
        self.assertNotIn("小A", [it["name"] for it in ctrl.preview_plan(tomorrow)["items"]])
        # 删除客户：今天的计划项和任务表记录同样保留
        ctrl.save_customer(form("小A", new_schedule("daily")), c["id"])
        tid = ctrl.plan()["items"][0]["task_id"]
        ctrl.delete_customer(c["id"])
        self.assertEqual([it["name"] for it in ctrl.plan()["items"]], ["小A"])
        self.assertIsNotNone(ctrl.store.task(tid))
        self.assertNotIn("小A", [it["name"] for it in ctrl.preview_plan(tomorrow)["items"]])

    def test_master_edit_refreshes_pending_items_but_keeps_per_day_override(self):
        ctrl = Controller(temp_store())
        ctrl.boot()
        c = ctrl.save_customer(form("小A", content="日常"))
        item = ctrl.plan()["items"][0]
        ctrl.save_customer(form("小A", new_schedule("daily"), content="日常+活动"), c["id"])
        self.assertEqual(item["content"], "日常+活动")                   # 今天未开始的项也跟着总表刷新
        ctrl.update_item(ctrl.today(), item["id"], content="今天只做日常")   # 单独的某天改动
        self.assertTrue(item["custom"])
        ctrl.save_customer(form("小A", new_schedule("daily"), content="日常+活动+周本"), c["id"])
        self.assertEqual(item["content"], "今天只做日常")                 # 单独改过的不被覆盖

        # 未来日期已经存过计划（例如加过临时任务）：预览刷新，真正生成那天也刷新
        future = ctrl.today() + dt.timedelta(days=2)
        ctrl.add_temp(future, "临时", "原神", "活动", 30)
        stored = next(it for it in ctrl.data["plans"][future.isoformat()]["items"] if it["type"] == "daily")
        self.assertEqual(stored["content"], "日常+活动+周本")
        ctrl.save_customer(form("小A", new_schedule("daily"), content="日常+活动+周本+体力"), c["id"])
        preview = ctrl.preview_plan(future)
        self.assertEqual(next(it for it in preview["items"] if it["type"] == "daily")["content"],
                         "日常+活动+周本+体力")
        ctrl._ensure_plan(future)
        self.assertEqual(stored["content"], "日常+活动+周本+体力")

    def test_preview_keeps_temp_and_existing_status(self):
        data = {"customers": [], "plans": {}, "tasks": [], "settings": {}, "current": None}
        from app.models import new_customer, new_plan_item
        c = new_customer("小A", "终末地", "日常", new_schedule("daily"))
        data["customers"].append(c)
        d = dt.date(2026, 12, 31)
        stored = S.generate_day(data, d)
        temp = new_plan_item("temp", "临时", "原神", "活动", 20)
        stored["items"].append(temp)
        old = S.preview_day(data, d)
        self.assertEqual([it["name"] for it in old["items"]], ["临时", "小A"])
        self.assertEqual(data["plans"][d.isoformat()]["items"], [temp])   # 预览不改原数据

    def test_calendar_future_cells_show_master_items(self):
        ctrl = Controller(temp_store())
        ctrl.boot()
        self.store_root = tempfile.mkdtemp()
        ctrl.store.set_settings({"root_path": self.store_root})
        c = ctrl.save_customer(form("小A"))
        view = CalendarView(ctrl)
        view.resize(900, 650)
        view.show()
        app.processEvents()
        future = ctrl.today() + dt.timedelta(days=1)
        if future.month != view.month.month:
            view.shift(1)
            app.processEvents()
        cell = next(c for c in view.cells if view._date_of(c) == future)
        self.assertIn("小A", cell.lines.text())                           # 没加临时任务也显示
        self.assertEqual(cell.badge.text(), "0/1")
        self.assertNotIn(future.isoformat(), ctrl.data["plans"])

        ctrl.set_customer_enabled(c["id"], False)
        view.refresh()                                                    # 主窗口里由 ctrl.changed 触发
        app.processEvents()
        self.assertNotIn("小A", cell.lines.text())
        ctrl.set_customer_enabled(c["id"], True)
        ctrl.add_temp(future, "临时", "原神", "活动", 30)
        view.refresh()
        app.processEvents()
        self.assertIn("小A", cell.lines.text())
        self.assertIn("临时", cell.lines.text())
        view.close()


class TestToastPlacement(unittest.TestCase):
    def setUp(self):
        self.main = QWidget()
        self.main.setGeometry(50, 50, 900, 650)
        self.overlay = QWidget()
        self.overlay.setGeometry(100, 100, 360, 200)
        self.main.show()
        self.overlay.show()
        app.processEvents()
        Toast.set_context(self.main, self.overlay)

    def tearDown(self):
        Toast.set_context(None, None)
        if Toast._inst:
            Toast._inst.hide()
        self.main.close()
        self.overlay.close()
        app.processEvents()

    def test_main_visible_shows_inside_main_window(self):
        Toast.show_message("info", "主窗口可见")
        app.processEvents()
        t = Toast._inst
        self.assertTrue(t.isVisible())
        self.assertTrue(self.main.geometry().contains(t.geometry().center()))
        self.assertGreater(t.y(), self.main.geometry().center().y())

    def test_main_hidden_falls_back_below_overlay(self):
        self.main.hide()
        app.processEvents()
        Toast.show_message("info", "主窗口关掉")
        app.processEvents()
        t = Toast._inst
        self.assertGreaterEqual(t.y(), self.overlay.geometry().bottom() + 4)
        self.assertLess(t.y(), self.overlay.geometry().bottom() + 30)

    def test_both_hidden_shows_on_screen_bottom(self):
        self.main.hide()
        self.overlay.hide()
        app.processEvents()
        Toast.show_message("info", "都不在")
        app.processEvents()
        t = Toast._inst
        avail = QApplication.primaryScreen().availableGeometry()
        self.assertGreater(t.y(), avail.center().y())
        self.assertLessEqual(t.geometry().bottom(), avail.bottom())
        self.assertGreaterEqual(t.x(), avail.left())


class TestRecordArchive(unittest.TestCase):
    def setUp(self):
        self.store = temp_store()
        self.ctrl = Controller(self.store)
        self.ctrl.boot()
        self.root = tempfile.mkdtemp()
        self.store.set_settings({"root_path": self.root, "obs_folder": ""})
        self.today = self.ctrl.today()

    def _src(self, name, data=b"fake-video-data"):
        folder = tempfile.mkdtemp(prefix="obs_src_")
        path = os.path.join(folder, name)
        with open(path, "wb") as f:
            f.write(data)
        return path

    def test_stop_moves_video_into_task_folder(self):
        fake = FakeObs()
        self.ctrl.obs = fake
        it = self.ctrl.add_temp(self.today, "老王", "鸣潮", "周本", 60)
        task = self.ctrl.start_task(self.today, it["id"])
        self.ctrl.toggle_record()
        self.assertEqual(fake.started, 1)
        self.assertEqual(self.ctrl._recording_task_id, task["id"])
        self.assertTrue(os.path.isdir(task["folder"]))                    # 开录时就建好任务文件夹
        src = self._src("OBS 2026-12-31 21-00-00.mkv")
        self.ctrl._on_record_stopped(src)
        dest = task["record_path"]
        self.assertTrue(os.path.isfile(dest))
        self.assertFalse(os.path.exists(src))
        self.assertEqual(os.path.dirname(os.path.abspath(dest)), os.path.abspath(task["folder"]))
        self.assertIn("录屏_", os.path.basename(dest))
        self.assertTrue(dest.endswith(".mkv"))
        self.assertIsNone(self.ctrl._recording_task_id)

    def test_recording_follows_original_task_after_switching(self):
        fake = FakeObs()
        self.ctrl.obs = fake
        a = self.ctrl.add_temp(self.today, "a", "g", "c1", 30)
        b = self.ctrl.add_temp(self.today, "b", "g", "c2", 30)
        task_a = self.ctrl.start_task(self.today, a["id"])
        self.ctrl.toggle_record()
        fake.state = "connected"                                           # 模拟 OBS 侧已停但回调还没到
        task_b = self.ctrl.start_task(self.today, b["id"])
        self.ctrl._on_record_stopped(self._src("a.avi"))
        self.assertTrue(os.path.isfile(task_a["record_path"]))
        self.assertIsNone(task_b.get("record_path"))
        self.assertIn(task_a["folder"], task_a["record_path"])

    def test_no_task_falls_back_under_screenshot_root(self):
        fake = FakeObs()
        self.ctrl.obs = fake
        self.ctrl.toggle_record()
        self.assertIsNone(self.ctrl._recording_task_id)
        self.ctrl._on_record_stopped(self._src("空闲录像.mp4"))
        folder = os.path.join(self.root, "录屏", self.today.isoformat())
        files = os.listdir(folder)
        self.assertEqual(len(files), 1)
        self.assertTrue(files[0].startswith("录屏_") and files[0].endswith(".mp4"))

    def test_stale_obs_file_not_attached_to_new_task(self):
        fake = FakeObs()
        fake.current_file = "D:/old/stale.mkv"                             # 上次录制的残留路径
        self.ctrl.obs = fake
        it = self.ctrl.add_temp(self.today, "a", "g", "c", 30)
        task = self.ctrl.start_task(self.today, it["id"])
        self.ctrl._assign_record(task)
        self.assertIsNone(task.get("record_path"))


class TestPauseRecording(unittest.TestCase):
    """暂停计时时必须同时暂停正在录的 OBS 录制，继续时恢复。"""

    def setUp(self):
        self.store = temp_store()
        self.store.set_settings({"root_path": tempfile.mkdtemp()})
        self.ctrl = Controller(self.store)
        self.ctrl.boot()
        self.fake = FakeObs()
        self.ctrl.obs = self.fake
        self.it = self.ctrl.add_temp(self.ctrl.today(), "暂停测试", "原神", "日常", 30)
        self.task = self.ctrl.start_task(self.ctrl.today(), self.it["id"])
        self.ctrl.next_step()
        self.ctrl.next_step()                                           # 进入代练中，计时开始

    def test_pause_and_resume_pause_recording(self):
        ctrl, fake = self.ctrl, self.fake
        ctrl.toggle_record()
        self.assertEqual((fake.started, fake.state), (1, "recording"))
        self.assertTrue(ctrl.is_running())
        ctrl.toggle_pause()
        self.assertFalse(ctrl.is_running())
        self.assertEqual(fake.paused, 1)
        self.assertTrue(fake.record_paused)
        self.assertTrue(ctrl.is_running() is False and ctrl.step == 3)
        ctrl.toggle_pause()
        self.assertTrue(ctrl.is_running())
        self.assertEqual(fake.resumed, 1)
        self.assertFalse(fake.record_paused)
        ctrl.finish()
        self.assertEqual(fake.stopped, 1)                               # 完成时照常停止录制

    def test_pause_without_recording_still_pauses_timer(self):
        self.ctrl.toggle_pause()
        self.assertFalse(self.ctrl.is_running())
        self.assertEqual(self.fake.paused, 0)
        self.ctrl.toggle_pause()
        self.assertTrue(self.ctrl.is_running())

    def test_pause_does_not_touch_another_tasks_recording(self):
        a = self.it
        b = self.ctrl.add_temp(self.ctrl.today(), "b", "原神", "日常", 20)
        self.ctrl.toggle_record()                                       # 正在给 a 录
        self.ctrl.start_task(self.ctrl.today(), b["id"])                # 切到 b
        self.ctrl.next_step(); self.ctrl.next_step()
        self.ctrl.toggle_pause()                                        # 暂停 b 的计时
        self.assertEqual(self.fake.paused, 0)                           # 不应暂停 a 的录制
        self.assertTrue(self.fake.record_paused is False)


class TestTaskAttributes(unittest.TestCase):
    def test_update_task_syncs_plan_item_and_customer(self):
        ctrl = Controller(temp_store())
        ctrl.boot()
        c = ctrl.save_customer(form("小A"))
        item = ctrl.plan()["items"][0]
        task = ctrl.start_task(ctrl.today(), item["id"])
        ctrl.update_task(task["id"], sync_customer=True, name="新名字", game="新游戏", content="新内容",
                         est_minutes=55, icon="star", note="新备注")
        self.assertEqual((task["name"], task["est_minutes"], task["icon"]), ("新名字", 55, "star"))
        self.assertEqual((item["name"], item["content"], item["est_minutes"], item["icon"], item["note"]),
                         ("新名字", "新内容", 55, "star", "新备注"))
        self.assertEqual((c["name"], c["game"], c["content"], c["est_minutes"], c["icon"]),
                         ("新名字", "新游戏", "新内容", 55, "star"))
        ctrl.update_task(task["id"], name="只改任务", est_minutes=70)      # 不勾同步：总表不变
        self.assertEqual((task["name"], c["name"], c["est_minutes"]), ("只改任务", "新名字", 55))

    def test_menus_offer_edit_attributes_first(self):
        store = temp_store()
        store.set_settings({"root_path": tempfile.mkdtemp()})
        ctrl = Controller(store)
        ctrl.boot()
        ctrl.save_customer(form("小A"))
        item = ctrl.plan()["items"][0]
        task = ctrl.start_task(ctrl.today(), item["id"])
        ctrl._ensure_task_folder(task)                                 # 有截图 / 录像后的任务文件夹
        self.assertTrue(os.path.isdir(task["folder"]))
        lst = PlanList(ctrl)
        lst.reload(ctrl.plan())
        menu = lst.build_menu(item)
        self.assertEqual(menu.actions()[0].text(), "修改属性…")
        self.assertIn("打开任务文件夹", [a.text() for a in menu.actions()])   # 主界面右键当日任务也能打开
        view = TasksView(ctrl)
        view.resize(900, 600)
        view.show()
        view.refresh()
        app.processEvents()
        menu2 = view.build_menu(task)
        self.assertEqual(menu2.actions()[0].text(), "修改属性…")
        view.close()

    def test_plan_list_real_right_click_path_does_not_crash(self):
        """回归：_menu 里曾调用 QMenu.setIconVisible（Qt6 不存在），右键直接抛异常、菜单弹不出来。"""
        import ui.plan_list as plan_list_mod
        ctrl = Controller(temp_store())
        ctrl.boot()
        ctrl.add_temp(ctrl.today(), "临时", "原神", "活动", 30)
        lst = PlanList(ctrl)
        lst.resize(340, 200)
        lst.reload(ctrl.plan())
        lst.show()
        app.processEvents()
        shown = []
        orig = plan_list_mod.exec_menu
        plan_list_mod.exec_menu = lambda menu, pos: shown.append([a.text() for a in menu.actions()])
        try:
            center = lst.visualRect(lst.model().index(0, 0)).center()
            lst._menu(center)
        finally:
            plan_list_mod.exec_menu = orig
            lst.close()
        self.assertTrue(shown)
        self.assertEqual(shown[0][0], "修改属性…")

    def test_overlay_single_task_menu_and_edit_entry_exist(self):
        ctrl = Controller(temp_store())
        ctrl.boot()
        ctrl.add_temp(ctrl.today(), "a", "g", "c", 30)
        item = ctrl.plan()["items"][0]
        ctrl.start_task(ctrl.today(), item["id"])
        ctrl.next_step()
        ctrl.next_step()
        ov = Overlay(ctrl)
        ctrl.overlay = ov
        try:
            menu = ov.task_page.build_task_menu()
            self.assertIsNotNone(menu)
            self.assertEqual(menu.actions()[0].text(), "修改属性…")
            self.assertTrue(hasattr(ov, "edit_item"))                    # 以前 task_page 调用的是不存在的方法
            self.assertTrue(hasattr(ov, "_edit_est"))
        finally:
            ov.close()


class TestCollapseAndRecordBar(unittest.TestCase):
    def test_collapse_no_blank_area_and_embedded_record_bar(self):
        import ui.overlay as overlay_mod
        store = temp_store()
        store.set_settings({"root_path": tempfile.mkdtemp()})
        obs = ObsClient()
        ctrl = Controller(store, obs)
        ctrl.boot()
        ctrl.add_temp(ctrl.today(), "临时", "原神", "活动", 30)
        ov = Overlay(ctrl)
        ctrl.overlay = ov
        ov.show()
        app.processEvents()
        calls = []
        orig_topmost = overlay_mod.win32util.set_topmost
        overlay_mod.win32util.set_topmost = lambda hwnd, on: calls.append((hwnd, on))
        try:
            self.assertGreater(ov.height(), 42)
            self.assertTrue(ov.content.isVisible())
            self.assertFalse(ov.rec_bar.isWindow())                       # 内嵌，不再是独立置顶小窗
            self.assertTrue(ov.content.isAncestorOf(ov.rec_bar))
            self.assertTrue(ov.rec_bar.isVisible())
            self.assertEqual(ov.rec_bar.height(), 34)
            self.assertEqual(ov.collapse_btn.text(), "收起")
            self.assertEqual(ov._topmost_timer.interval(), 1200)

            # 置顶：显示时立即重申；定时器周期性重申；弹菜单让位期间不抢，嵌套退出后只恢复一次
            calls.clear()
            ov.ensure_topmost()
            self.assertEqual([on for _, on in calls], [True])
            calls.clear()
            with ov.below_others():
                with ov.below_others():
                    pass
                self.assertEqual([on for _, on in calls], [False])       # 内层结束不提前恢复置顶
            self.assertEqual([on for _, on in calls], [False, True])
            ov._topmost_timer.timeout.emit()
            self.assertEqual(calls[-1][1], True)

            # 折叠：顶栏 + 紧凑状态条（任务用时 + 录制状态），不留空白；内嵌录制条跟着内容隐藏
            ov.toggle_collapse()
            app.processEvents()
            self.assertEqual(ov.height(), 42 + 34)
            self.assertEqual(ov.height(), ov.header.height() + ov.collapsed_bar.height())
            self.assertFalse(ov.content.isVisible())
            self.assertTrue(ov.collapsed_bar.isVisible())
            self.assertFalse(ov.add_btn.isVisible())
            self.assertFalse(ov.rec_bar.isVisible())
            self.assertEqual(ov.collapse_btn.text(), "展开")

            ov.set_capture_hidden(True)
            self.assertTrue(ov._hidden)
            ov.set_capture_hidden(False)
            self.assertFalse(ov._hidden)

            ov.toggle_collapse()
            app.processEvents()
            self.assertGreater(ov.height(), 42)
            self.assertTrue(ov.content.isVisible())
            self.assertTrue(ov.rec_bar.isVisible())
            self.assertEqual(ov.collapse_btn.text(), "收起")

            # 录制 / 暂停状态同步到内嵌录制条
            ctrl.obs._state = "recording"
            ctrl.obs._set_paused(False)
            ov.update_record()
            self.assertEqual(ov.rec_bar._state, "recording")
            self.assertFalse(ov.rec_bar._paused)
            ctrl.obs._set_paused(True)                                   # pausedChanged → update_record
            self.assertTrue(ov.rec_bar._paused)
            self.assertEqual(ov.rec_bar._state, "recording")
            ctrl.obs._set_paused(False)
            for state, paused in (("connected", False), ("recording", False), ("recording", True),
                                  ("connecting", False), ("off", False)):
                ov.rec_bar.set_state(state, 65, paused, "测试")
                self.assertFalse(ov.rec_bar.grab().isNull())              # 各状态绘制都不报错
        finally:
            overlay_mod.win32util.set_topmost = orig_topmost
            ov.close()
            app.processEvents()


class TestAppearanceSettings(unittest.TestCase):
    def test_new_defaults_and_store_merge(self):
        from app.constants import default_settings
        s = default_settings()
        self.assertEqual(s["bg_preset"], "meadow")
        self.assertEqual(s["bg_image"], "")
        self.assertEqual(s["bg_dim"], 30)
        self.assertEqual(s["bg_blur"], 8)
        self.assertTrue(s["motion_enabled"])
        store = temp_store()
        store.set_settings({"bg_preset": "mist", "motion_enabled": False})
        merged = store.settings
        self.assertEqual(merged["bg_preset"], "mist")
        self.assertFalse(merged["motion_enabled"])
        self.assertEqual(merged["obs_port"], 4455)

    def test_background_widget_presets_and_custom_image(self):
        from PySide6.QtGui import QColor, QPixmap
        from ui.background import BackgroundWidget
        fd, path = tempfile.mkstemp(suffix=".png")
        os.close(fd)
        pm = QPixmap(120, 80)
        pm.fill(QColor("#88CCAA"))
        pm.save(path, "PNG")
        w = BackgroundWidget()
        w.resize(220, 160)
        try:
            for s in ({"bg_preset": "plain"}, {"bg_preset": "mist"}, {"bg_preset": "meadow"},
                      {"bg_image": path, "bg_blur": 3, "bg_dim": 20}, {"bg_image": path + ".missing"}):
                w.set_settings(s)
                self.assertFalse(w.grab().isNull())
        finally:
            w.close()
            os.remove(path)

    def test_main_window_appearance_preview_does_not_write_disk(self):
        from PySide6.QtCore import Qt
        from ui.main_window import MainWindow
        store = temp_store()
        ctrl = Controller(store, ObsClient())
        ctrl.boot()
        win = MainWindow(ctrl, None, None)
        win.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
        win.show()
        try:
            win.preview_appearance({"bg_preset": "plain", "motion_enabled": False,
                                    "character": "qingzhi", "show_art": False})
            self.assertTrue(win.side.isHidden())
            self.assertEqual(win.root._settings["bg_preset"], "plain")
            reloaded = Store(store.path).settings
            self.assertEqual(reloaded["bg_preset"], "meadow")
            self.assertTrue(reloaded["motion_enabled"])
            win.preview_appearance({"show_art": True})
            self.assertFalse(win.side.isHidden())
            win.settings_view.select_tab("general")
            self.assertEqual(win.settings_view.settings_tabs.currentIndex(), 3)
            win.settings_view.select_tab("appearance")
            self.assertEqual(win.settings_view.settings_tabs.currentIndex(), 0)
            win.clear_appearance_preview()
            self.assertEqual(win.root._settings["bg_preset"], "meadow")
        finally:
            win.close()
        self.assertEqual(store.reload().get("settings", {}), {})


class TestBuiltinCharacterAsset(unittest.TestCase):
    def test_only_qingzhi_builtin_and_removed_keys_fall_back(self):
        from PIL import Image
        from ui import assets
        self.assertEqual(assets.DEFAULT_CHARACTER, "qingzhi")
        self.assertEqual([k for k, *_ in assets.characters()], ["qingzhi"])
        key, _name, _file, face = assets.characters()[0]
        self.assertEqual(len(face), 4)
        im = Image.open(assets.character_path(key))
        x, y, w, h = face
        self.assertGreaterEqual(x, 0)
        self.assertGreaterEqual(y, 0)
        self.assertEqual(w, h)
        self.assertLessEqual(x + w, im.width)
        self.assertLessEqual(y + h, im.height)
        for old in ("momo", "codel", "kuudere", "hachi", "monstergirl", "perlica", ""):
            self.assertEqual(assets.current_character({"character": old}), assets.DEFAULT_CHARACTER)

    def test_custom_character_image_still_supported(self):
        from PIL import Image
        from ui import assets
        fd, path = tempfile.mkstemp(suffix=".png")
        os.close(fd)
        Image.new("RGBA", (200, 400), (90, 170, 125, 255)).save(path)
        try:
            self.assertEqual(assets.current_character({"character": path}), path)
            self.assertEqual(assets.character_path(path), path)
            self.assertFalse(assets.character_pixmap(path).isNull())
            self.assertFalse(assets.avatar(path, 32).isNull())
        finally:
            os.remove(path)
        self.assertEqual(assets.current_character({"character": path}), assets.DEFAULT_CHARACTER)


if __name__ == "__main__":
    unittest.main()
