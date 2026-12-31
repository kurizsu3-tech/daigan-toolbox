"""控制器流程测试：不弹窗，截图函数打桩。"""
import datetime as dt
import os
import tempfile
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtGui import QImage  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from app import capture  # noqa: E402
from app.controller import Controller  # noqa: E402
from app.models import new_schedule  # noqa: E402
from app.store import Store  # noqa: E402
from ui.dialogs import format_segments_lines, parse_segments  # noqa: E402

app = QApplication.instance() or QApplication([])


class FakeOverlay:
    def __init__(self):
        self.hidden = []

    def isVisible(self):
        return True

    def set_capture_hidden(self, hidden):
        self.hidden.append(hidden)


def temp_store():
    fd, path = tempfile.mkstemp(suffix=".json")
    os.close(fd)
    os.remove(path)
    return Store(path)


class TestFlow(unittest.TestCase):
    def setUp(self):
        self.store = temp_store()
        self.ctrl = Controller(self.store)
        self.ctrl.boot()
        self.ctrl.overlay = FakeOverlay()
        self.root = tempfile.mkdtemp()
        self.store.set_settings({"root_path": self.root, "auto_copy_merged": False, "region_capture": False})
        self._grab = capture.grab_screen
        self._pick = capture.pick_screen
        capture.grab_screen = lambda screen: QImage(320, 180, QImage.Format.Format_RGB32)
        capture.pick_screen = lambda setting: object()

    def tearDown(self):
        capture.grab_screen = self._grab
        capture.pick_screen = self._pick

    def test_full_flow(self):
        ctrl, today = self.ctrl, self.ctrl.today()
        ctrl.save_customer({"name": "小A", "game": "原神", "content": "日常", "est_minutes": 30,
                            "schedule": new_schedule("daily"), "price": "", "contact": "", "account_note": "", "note": ""})
        item = ctrl.plan()["items"][0]
        self.assertEqual(item["type"], "daily")

        task = ctrl.start_task(today, item["id"])
        self.assertEqual((ctrl.step, item["status"], item["task_id"]), (1, "inprogress", task["id"]))
        ctrl.next_step()                                            # 上号 -> 首图
        self.assertEqual(ctrl.step, 2)

        self.assertTrue(ctrl.take_shot("首图"))
        QTest.qWait(250)
        self.assertEqual(ctrl.overlay.hidden, [True, False])       # 截图时隐藏、截完恢复
        self.assertEqual(len(task["shots"]), 1)
        self.assertEqual(ctrl.step, 2)                              # 首图不自动推进，可以连着截
        self.assertFalse(ctrl.is_running())
        ctrl.take_shot("首图", "活动页面")
        QTest.qWait(250)
        self.assertEqual(len(task["shots"]), 2)
        ctrl.next_step()                                            # 手动进入代练中，开始计时
        self.assertEqual(ctrl.step, 3)
        self.assertTrue(ctrl.is_running())
        self.assertTrue(task["folder"].startswith(self.root))
        self.assertTrue(os.path.exists(task["shots"][0]["path"]))
        self.assertTrue(task["shots"][0]["path"].endswith(".png"))
        self.assertIn("首图_", os.path.basename(task["shots"][0]["path"]))

        QTest.qWait(1100)
        self.assertGreaterEqual(ctrl.elapsed_seconds(), 1)
        ctrl.toggle_pause()
        self.assertFalse(ctrl.is_running())
        ctrl.toggle_pause()
        self.assertTrue(ctrl.is_running())
        ctrl.set_note("老板说不刷周本")
        ctrl.take_shot("尾图", "探索度")
        QTest.qWait(250)
        self.assertEqual(ctrl.step, 4)                              # 代练中直接截尾图 -> 进入尾图步
        self.assertEqual([s["kind"] for s in task["shots"]], ["首图", "首图", "尾图"])
        self.assertIn("探索度", os.path.basename(task["shots"][2]["path"]))
        self.assertTrue(ctrl.is_running())                          # 计时持续到完成

        done = ctrl.finish()
        self.assertEqual((done["status"], ctrl.step, item["status"]), ("done", 5, "done"))
        self.assertFalse(ctrl.is_running())
        self.assertTrue(all(e for _, e in task["segments"]))
        self.assertTrue(ctrl.plan()["items"][0]["status"] == "done")

        merged = ctrl.merge(done, "首图")
        self.assertTrue(os.path.exists(merged))
        self.assertEqual(done["merged_first"], merged)

        reloaded = Store(self.store.path)
        self.assertEqual(len(reloaded.data["tasks"]), 1)
        self.assertEqual(reloaded.data["tasks"][0]["note"], "老板说不刷周本")
        self.assertEqual(reloaded.data["plans"][today.isoformat()]["items"][0]["status"], "done")

    def test_abort_records_time(self):
        ctrl, today = self.ctrl, self.ctrl.today()
        it = ctrl.add_temp(today, "老王", "鸣潮", "周本", 60)
        task = ctrl.start_task(today, it["id"])
        ctrl.next_step()
        ctrl.take_shot("首图")
        QTest.qWait(250)
        ctrl.next_step()
        self.assertTrue(ctrl.is_running())
        ctrl.abort()
        self.assertEqual(task["status"], "aborted")
        self.assertEqual(it["status"], "aborted")
        self.assertIsNone(ctrl.current_task())
        self.assertTrue(all(e for _, e in task["segments"]))

    def test_daily_cannot_remove_from_plan_and_disable_keeps_today(self):
        ctrl, today = self.ctrl, self.ctrl.today()
        c = ctrl.save_customer({"name": "小A", "game": "原神", "content": "日常", "est_minutes": None,
                                "schedule": new_schedule("daily"), "price": "", "contact": "", "account_note": "", "note": ""})
        item = ctrl.plan()["items"][0]
        # 日常任务不可在当日计划里直接删除
        self.assertFalse(ctrl.remove_item(today, item["id"]))
        self.assertEqual(len(ctrl.plan()["items"]), 1)
        # 总表停用客户不影响今天已排好的计划项和任务表记录，只影响明天预览
        ctrl.set_customer_enabled(c["id"], False)
        self.assertEqual([i["id"] for i in ctrl.plan()["items"]], [item["id"]])
        tomorrow = today + dt.timedelta(days=1)
        self.assertNotIn("小A", [i["name"] for i in ctrl.preview_plan(tomorrow)["items"]])

    def test_reorder_and_eta(self):
        ctrl, today = self.ctrl, self.ctrl.today()
        a = ctrl.add_temp(today, "a", "g", "c1", 30)
        b = ctrl.add_temp(today, "b", "g", "c2", 60)
        ctrl.move_item(today, 0, 2)
        self.assertEqual([x["id"] for x in ctrl.plan()["items"]], [b["id"], a["id"]])
        eta = ctrl.eta(today)
        now = dt.datetime.now()
        self.assertLess(abs((eta[b["id"]] - now).total_seconds() - 3600), 5)   # 从现在起按顺序累加
        self.assertLess(abs((eta[a["id"]] - now).total_seconds() - 5400), 5)

    def test_toggle_done_from_list(self):
        ctrl, today = self.ctrl, self.ctrl.today()
        a = ctrl.add_temp(today, "a", "g", "c1", 30)
        ctrl.toggle_done(today, a["id"])                 # 加计划时已自动建关联记录；勾选后变为完成
        self.assertEqual(a["status"], "done")
        task = ctrl.store.task(a["task_id"])
        self.assertEqual((task["status"], len(ctrl.data["tasks"])), ("done", 1))
        ctrl.toggle_done(today, a["id"])                 # 再点一下取消完成：未计时回到待开始，记录同步保留
        self.assertEqual((a["status"], task["status"], a["task_id"] == task["id"], len(ctrl.data["tasks"])),
                         ("todo", "todo", True, 1))
        b = ctrl.add_temp(today, "b", "g", "c2", 30)
        ctrl.start_task(today, b["id"])
        ctrl.next_step()
        ctrl.next_step()
        self.assertTrue(ctrl.is_running())
        ctrl.toggle_done(today, b["id"])                 # 进行中直接勾完成：计时收尾，步骤到完成
        self.assertFalse(ctrl.is_running())
        self.assertEqual((b["status"], ctrl.step), ("done", 5))
        self.assertTrue(all(e for _, e in ctrl.store.task(b["task_id"])["segments"]))

    def test_update_task_edits_row(self):
        ctrl, today = self.ctrl, self.ctrl.today()
        it = ctrl.add_temp(today, "a", "g", "c", 30)
        task = ctrl.start_task(today, it["id"])
        ctrl.update_task(task["id"], name="新名字", game="新游戏", content="新内容", note="备注", type="daily")
        self.assertEqual((task["name"], task["game"], task["content"], task["note"], task["type"]),
                         ("新名字", "新游戏", "新内容", "备注", "daily"))
        self.assertEqual((it["name"], it["content"]), ("新名字", "新内容"))    # 同步回计划里的那一项
        base = dt.date(2026, 12, 31)
        segs, bad = parse_segments("14:02-15:10\n\n16:00", base)
        self.assertEqual(segs, [["2026-12-31T14:02:00", "2026-12-31T15:10:00"], ["2026-12-31T16:00:00", None]])
        self.assertEqual(bad, 0)
        self.assertEqual(parse_segments("14:02 15:10", base), (None, 1))       # 看不懂的行
        self.assertEqual(parse_segments("14:02-25:99", base), (None, 1))
        cross = parse_segments("12-31 23:50-00:10", base)[0]                   # 跨天
        self.assertEqual(cross, [["2026-12-31T23:50:00", "2027-01-01T00:10:00"]])
        self.assertEqual(format_segments_lines(cross, base), "23:50-01-01 00:10")
        ctrl.update_task(task["id"], segments=segs, status="done")
        self.assertIsNotNone(task["segments"][1][1])                           # 完成时把开着的段收尾
        self.assertEqual(it["status"], "done")
        ctrl.set_task_done(task["id"], False)
        self.assertEqual((task["status"], it["status"]), ("inprogress", "inprogress"))

    def test_update_item_syncs_customer(self):
        ctrl, today = self.ctrl, self.ctrl.today()
        c = ctrl.save_customer({"name": "x", "game": "y", "content": "z", "est_minutes": 10,
                                "schedule": new_schedule("daily"), "price": "", "contact": "", "account_note": "", "note": ""})
        item = ctrl.plan()["items"][0]
        ctrl.update_item(today, item["id"], name="x2", icon="star")           # 不勾同步：总表不变
        self.assertEqual((item["name"], item["icon"], c["name"]), ("x2", "star", "x"))
        ctrl.update_item(today, item["id"], sync_customer=True, name="x3", content="z3", icon="crown")
        self.assertEqual((c["name"], c["content"], c["icon"]), ("x3", "z3", "crown"))

    def test_next_step_walks_whole_flow(self):
        ctrl, today = self.ctrl, self.ctrl.today()
        it = ctrl.add_temp(today, "a", "g", "c", 10)
        ctrl.start_task(today, it["id"])
        ctrl.next_step(); ctrl.next_step()                           # 上号 -> 首图 -> 代练中
        self.assertEqual(ctrl.step, 3)
        ctrl.next_step()
        self.assertEqual(ctrl.step, 4)
        ctrl.next_step()
        self.assertEqual(ctrl.step, 5)
        self.assertEqual(it["status"], "done")

    def test_auto_record_starts_after_login_and_stops_on_finish(self):
        class FakeObs:
            state = "connected"
            current_file = ""
            def __init__(self): self.started = self.stopped = 0
            def start_record(self): self.started += 1; self.state = "recording"
            def stop_record(self): self.stopped += 1; self.state = "connected"
        ctrl, today = self.ctrl, self.ctrl.today()
        obs = FakeObs()
        ctrl.obs = obs
        self.store.set_settings({"obs_auto_record": True, "obs_auto_stop": True})
        it = ctrl.add_temp(today, "a", "g", "c", 10)
        ctrl.start_task(today, it["id"])
        self.assertEqual(obs.started, 0)
        ctrl.next_step()                                             # 上号后开始录
        self.assertEqual(obs.started, 1)
        ctrl.next_step(); ctrl.next_step(); ctrl.next_step()         # 走到完成
        self.assertEqual(obs.stopped, 1)

    def test_edit_est_syncs_running_task(self):
        ctrl, today = self.ctrl, self.ctrl.today()
        it = ctrl.add_temp(today, "a", "g", "c", 30)
        task = ctrl.start_task(today, it["id"])
        ctrl.update_item(today, it["id"], est_minutes=75)
        self.assertEqual((it["est_minutes"], task["est_minutes"]), (75, 75))
        ctrl.update_item(today, it["id"], est_minutes=None)
        self.assertIsNone(task["est_minutes"])

    def test_new_customer_due_today_is_added(self):
        ctrl = self.ctrl
        self.assertEqual(ctrl.plan()["items"], [])
        ctrl.save_customer({"name": "x", "game": "y", "content": "z", "est_minutes": 10,
                            "schedule": new_schedule("weekly", weekdays=[ctrl.today().isoweekday()]),
                            "price": "", "contact": "", "account_note": "", "note": ""})
        self.assertEqual(len(ctrl.plan()["items"]), 1)


if __name__ == "__main__":
    unittest.main()
