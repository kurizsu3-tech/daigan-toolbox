"""演示假数据：生成、文件齐全、备份 / 恢复、与控制器载入联动。"""
import datetime as dt
import json
import os
import tempfile
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

from app import demo, scheduler as S  # noqa: E402
from app.controller import Controller  # noqa: E402
from app.models import new_customer, new_schedule  # noqa: E402
from app.store import Store  # noqa: E402

app = QApplication.instance() or QApplication([])
TODAY = dt.date(2026, 12, 31)


def read(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


class TestDemoData(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="daigan_demo_")
        self.data_file = os.path.join(self.tmp, "data.json")
        self.original = {"version": 1, "customers": [{"id": "keep-me", "name": "真实客户"}],
                         "plans": {}, "tasks": [],
                         "settings": {"root_path": "Z:/real", "hotkeys": {"toggle_overlay": "Ctrl+Alt+Q"}},
                         "current": None}
        with open(self.data_file, "w", encoding="utf-8") as f:
            json.dump(self.original, f, ensure_ascii=False)

    def test_install_generates_complete_demo_and_backs_up(self):
        info = demo.install_demo(self.data_file, today=TODAY)
        self.assertTrue(os.path.isfile(info["backup"]))
        self.assertEqual(read(info["backup"]), self.original)
        data = read(self.data_file)
        self.assertTrue(data["settings"]["demo_mode"])
        self.assertEqual(data["settings"]["hotkeys"]["toggle_overlay"], "Ctrl+Alt+Q")   # 用户设置保留
        self.assertNotEqual(data["settings"]["root_path"], "Z:/real")                   # 截图路径改到演示目录
        self.assertTrue(os.path.isdir(data["settings"]["root_path"]))
        self.assertEqual(len(data["customers"]), 6)
        self.assertFalse(data["customers"][5]["enabled"])                               # 含一个已停用客户

        # 今天：4 个日常 + 2 个临时，状态齐全
        items = data["plans"][TODAY.isoformat()]["items"]
        self.assertEqual(len(items), 6)
        self.assertEqual({it["status"] for it in items}, {"done", "skip", "inprogress", "todo"})
        self.assertEqual(len([it for it in items if it["type"] == "temp"]), 2)
        self.assertIsNone(data["current"])

        # 明天没有保存计划，但按总表应有小A（每天）和阿萱（每天）
        tomorrow = TODAY + dt.timedelta(days=1)
        self.assertNotIn(tomorrow.isoformat(), data["plans"])
        preview = S.preview_day(data, tomorrow)
        self.assertEqual([it["name"] for it in preview["items"]], ["小A", "阿萱"])
        # 后天存了临时任务“小鹿”，预览要同时带出当天命中总表的日常
        stored_future = data["plans"][(TODAY + dt.timedelta(days=2)).isoformat()]["items"]
        self.assertEqual([it["name"] for it in stored_future], ["小鹿"])
        preview2 = S.preview_day(data, TODAY + dt.timedelta(days=2))
        self.assertIn("小鹿", [it["name"] for it in preview2["items"]])
        self.assertIn("小A", [it["name"] for it in preview2["items"]])
        # 指定日期客户只在指定的那天出现
        self.assertIn("小纯", [it["name"] for it in S.preview_day(data, TODAY + dt.timedelta(days=3))["items"]])
        self.assertNotIn("小纯", [it["name"] for it in S.preview_day(data, TODAY + dt.timedelta(days=4))["items"]])

        # 历史任务：截图 / 合并图 / 可播放的假录像都在演示文件夹里
        self.assertGreaterEqual(len(data["tasks"]), 8)
        self.assertTrue(any(t["status"] == "inprogress" for t in data["tasks"]))
        record = None
        for task in data["tasks"]:
            self.assertTrue(task["folder"].startswith(data["settings"]["root_path"]))
            for shot in task["shots"]:
                self.assertTrue(os.path.isfile(shot["path"]), shot["path"])
                self.assertIn(task["folder"], shot["path"])
            if task.get("merged_first"):
                self.assertTrue(os.path.isfile(task["merged_first"]))
            if task.get("record_path"):
                self.assertTrue(os.path.isfile(task["record_path"]))
                self.assertIn(task["folder"], task["record_path"])
                record = task["record_path"]
        self.assertIsNotNone(record)
        with open(record, "rb") as f:
            head = f.read(12)
        self.assertTrue(head.startswith(b"RIFF") and head[8:12] == b"AVI ")

    def test_reinstall_keeps_original_backup_and_restore_works(self):
        info = demo.install_demo(self.data_file, today=TODAY)
        demo.install_demo(self.data_file, today=TODAY)                  # 演示状态下再装一次
        self.assertEqual(read(info["backup"]), self.original)           # 最初的真实数据备份没被覆盖
        self.assertTrue(demo.restore_demo_backup(self.data_file))
        self.assertEqual(read(self.data_file), self.original)
        self.assertIsNone(demo.demo_backup_info(self.data_file))
        self.assertFalse(demo.restore_demo_backup(self.data_file))      # 没有标记时什么都不做

    def test_fresh_install_restore_removes_demo_file(self):
        path = os.path.join(self.tmp, "fresh.json")
        info = demo.install_demo(path, today=TODAY)
        self.assertFalse(info["had_data"])
        self.assertIsNone(info["backup"])
        self.assertTrue(demo.restore_demo_backup(path))
        self.assertFalse(os.path.exists(path))

    def test_controller_load_and_restore_demo(self):
        store = Store(self.data_file)
        store.data = {"version": 1, "customers": [], "plans": {}, "tasks": [],
                      "settings": {"root_path": "Z:/real"}, "current": None}
        store.save()
        ctrl = Controller(store)
        ctrl.boot()
        ctrl.save_customer({"name": "真实客户", "game": "原神", "content": "日常", "est_minutes": 20,
                            "schedule": new_schedule("daily"), "price": "", "contact": "",
                            "account_note": "", "note": ""})
        ctrl.load_demo()
        self.assertTrue(ctrl.settings["demo_mode"])
        self.assertTrue(ctrl.settings["root_path"].startswith(self.tmp))
        self.assertEqual(len(ctrl.plan()["items"]), 6)
        self.assertEqual(len(ctrl.data["customers"]), 6)
        self.assertTrue(ctrl.restore_demo())
        self.assertNotIn("demo_mode", ctrl.settings)                     # 回到默认未标记状态
        self.assertEqual([c["name"] for c in ctrl.data["customers"]], ["真实客户"])
        self.assertEqual([it["name"] for it in ctrl.plan()["items"]], ["真实客户"])

    def test_append_test_group_keeps_real_data_and_removes_only_flagged(self):
        data_file = os.path.join(self.tmp, "local.json")
        root = tempfile.mkdtemp(prefix="daigan_real_shots_")
        real = {"version": 1,
                "customers": [new_customer("真实客户", "原神", "日常", new_schedule("daily"))],
                "plans": {}, "tasks": [], "settings": {"root_path": root}, "current": None}
        with open(data_file, "w", encoding="utf-8") as f:
            json.dump(real, f, ensure_ascii=False)

        info = demo.append_local_demo(data_file, today=TODAY)
        self.assertTrue(os.path.isfile(info["backup"]))
        self.assertEqual(read(info["backup"]), real)                    # 原数据完整备份
        data = read(data_file)
        self.assertEqual(data["customers"][0]["name"], "真实客户")
        demo_customers = [c for c in data["customers"] if c.get("local_demo")]
        self.assertEqual(len(demo_customers), 5)
        self.assertTrue(all(c["name"].startswith("[演示]") for c in demo_customers))
        today_items = data["plans"][TODAY.isoformat()]["items"]
        demo_items = [it for it in today_items if it.get("local_demo")]
        self.assertEqual(len(demo_items), 2)                            # 今天的待办 + 已完成样例
        demo_tasks = [t for t in data["tasks"] if t.get("local_demo")]
        self.assertEqual(len(demo_tasks), 1)
        sample = demo_tasks[0]
        self.assertTrue(os.path.isfile(sample["record_path"]))          # 假录像
        self.assertTrue(os.path.isfile(sample["merged_first"]))        # 合并图
        self.assertIn(os.path.join(root, "演示数据"), sample["folder"])
        self.assertEqual((info["customers"], info["tasks"], info["items"]), (5, 1, 3))
        future = TODAY + dt.timedelta(days=1)
        names = [it["name"] for it in S.preview_day(data, future)["items"]]
        self.assertIn("[演示] 小A", names)                              # 未来日期按总表推算出现

        # 重复追加不会变成两份；最新一次也自动备份
        info2 = demo.append_local_demo(data_file, today=TODAY)
        self.assertTrue(os.path.isfile(info2["backup"]))
        data2 = read(data_file)
        self.assertEqual(sum(1 for c in data2["customers"] if c.get("local_demo")), 5)
        self.assertEqual(sum(1 for it in data2["plans"][TODAY.isoformat()]["items"]
                             if it.get("local_demo")), 2)

        counts = demo.remove_local_demo(data_file)
        self.assertTrue(counts["removed"])
        after = read(data_file)
        self.assertEqual([c["name"] for c in after["customers"]], ["真实客户"])
        self.assertEqual([t for t in after["tasks"] if t.get("local_demo")], [])
        self.assertFalse(os.path.exists(os.path.join(root, "演示数据")))
        self.assertIsNone(demo.local_demo_info(data_file))

    def test_controller_append_and_remove_test_data(self):
        data_file = os.path.join(self.tmp, "ctrl_local.json")
        root = tempfile.mkdtemp(prefix="daigan_real_shots2_")
        store = Store(data_file)
        store.set_settings({"root_path": root})
        ctrl = Controller(store)
        ctrl.boot()
        ctrl.save_customer({"name": "真实客户", "game": "原神", "content": "日常", "est_minutes": 20,
                            "schedule": new_schedule("daily"), "price": "", "contact": "",
                            "account_note": "", "note": ""})
        info = ctrl.append_test_data()
        self.assertEqual(info["customers"], 5)
        names = [it["name"] for it in ctrl.plan()["items"]]
        self.assertIn("真实客户", names)
        self.assertIn("[演示] 录屏暂停测试", names)
        self.assertIn("[演示] 已完成样例（可看文件夹）", names)
        counts = ctrl.remove_test_data()
        self.assertTrue(counts["removed"])
        self.assertEqual([c["name"] for c in ctrl.data["customers"]], ["真实客户"])
        self.assertEqual([it["name"] for it in ctrl.plan()["items"]], ["真实客户"])


if __name__ == "__main__":
    unittest.main()
