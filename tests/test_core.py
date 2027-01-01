import datetime as dt
import os
import tempfile
import unittest
from datetime import date

from app import naming, scheduler as S, timefmt as T
from app.constants import DEFAULT_HOTKEYS, LEGACY_HOTKEYS
from app.hotkeys import parse_combo
from app.models import item_from_customer, new_customer, new_plan_item, new_schedule, new_task
from app.obs import auth_string
from app.store import Store
from ui.assets import TEMP_ICON, icon_for_item


def blank():
    return {"customers": [], "plans": {}, "tasks": [], "settings": {}, "current": None}


class TestRules(unittest.TestCase):
    def test_weekly(self):
        s = new_schedule("weekly", weekdays=[1, 4])          # 2026-12-28 是周一
        self.assertTrue(S.is_due(s, date(2026, 12, 28)))
        self.assertTrue(S.is_due(s, date(2026, 12, 31)))
        self.assertFalse(S.is_due(s, date(2026, 12, 29)))
        self.assertEqual(S.schedule_text(s), "每周一、四")

    def test_interval(self):
        s = new_schedule("interval", interval_days=3, start_date="2026-12-28")
        self.assertTrue(S.is_due(s, date(2026, 12, 28)))
        self.assertFalse(S.is_due(s, date(2026, 12, 29)))
        self.assertTrue(S.is_due(s, date(2026, 12, 31)))

    def test_expire_and_dates(self):
        s = new_schedule("daily", expire_date="2026-12-30")
        self.assertFalse(S.is_due(s, date(2026, 12, 31)))
        s = new_schedule("dates", dates=["2027-01-05"])
        self.assertTrue(S.is_due(s, date(2027, 1, 5)))
        self.assertFalse(S.is_due(s, date(2027, 1, 6)))

    def test_next_dates(self):
        s = new_schedule("weekly", weekdays=[1])
        self.assertEqual(S.next_dates(s, date(2026, 12, 29), 3), ["2027-01-04", "2027-01-11", "2027-01-18"])


class TestPlan(unittest.TestCase):
    def test_sync_once_and_respect_removed(self):
        d = blank()
        c = new_customer("小A", "原神", "日常", new_schedule("daily"))
        d["customers"].append(c)
        self.assertEqual(len(S.sync_daily_items(d, date(2026, 12, 31))), 1)
        self.assertEqual(len(S.sync_daily_items(d, date(2026, 12, 31))), 0)
        plan = d["plans"]["2026-12-31"]
        plan["items"].clear()
        plan["removed_sources"].append(c["id"])
        self.assertEqual(S.sync_daily_items(d, date(2026, 12, 31)), [])

    def test_rollover_next_day(self):
        d = blank()
        p = S.generate_day(d, date(2026, 12, 30))
        t = new_plan_item("temp", "老王", "鸣潮", "周本", 60)
        p["items"].append(t)
        moved = S.rollover(d, date(2026, 12, 31))
        self.assertEqual([(m[0], m[1]) for m in moved], [("2026-12-30", "2026-12-31")])
        self.assertEqual(t["carried_to"], "2026-12-31")
        new = d["plans"]["2026-12-31"]["items"][0]
        self.assertEqual((new["carried_from"], new["status"], new["root_id"]), ("2026-12-30", "todo", t["id"]))
        self.assertEqual(S.rollover(d, date(2026, 12, 31)), [])

    def test_rollover_skips_days(self):
        d = blank()
        p = S.generate_day(d, date(2026, 12, 29))
        p["items"].append(new_plan_item("temp", "老王", "鸣潮", "周本"))
        moved = S.rollover(d, date(2027, 1, 2))
        self.assertEqual([m[1] for m in moved], ["2026-12-30", "2026-12-31", "2027-01-01", "2027-01-02"])
        today_items = d["plans"]["2027-01-02"]["items"]
        self.assertEqual(len(today_items), 1)
        self.assertEqual(today_items[0]["carried_from"], "2027-01-01")

    def test_rollover_aborts_inprogress(self):
        d = blank()
        p = S.generate_day(d, date(2026, 12, 30))
        it = new_plan_item("temp", "老王", "鸣潮", "周本")
        p["items"].append(it)
        it["status"] = "inprogress"
        task = new_task("2026-12-30", it)
        task["segments"].append(["2026-12-30T23:50:00", None])
        it["task_id"] = task["id"]
        d["tasks"].append(task)
        S.rollover(d, date(2026, 12, 31))
        self.assertEqual(it["status"], "aborted")
        self.assertEqual(task["status"], "aborted")
        self.assertIsNotNone(task["segments"][-1][1])
        self.assertEqual(len(d["plans"]["2026-12-31"]["items"]), 1)

    def test_rollover_leaves_resolved(self):
        d = blank()
        p = S.generate_day(d, date(2026, 12, 30))
        for st in ("done", "skip", "aborted"):
            it = new_plan_item("temp", "x", "y", "z")
            it["status"] = st
            p["items"].append(it)
        self.assertEqual(S.rollover(d, date(2026, 12, 31)), [])

    def test_day_state(self):
        plan = {"date": "2026-12-31", "items": []}
        self.assertIsNone(S.day_state(plan))
        a, b = new_plan_item("daily", "a", "g", "c"), new_plan_item("daily", "b", "g", "c")
        t = new_plan_item("temp", "t", "g", "c")
        plan["items"] = [a, b, t]
        a["status"] = "done"; b["status"] = "skip"; t["status"] = "todo"
        st = S.day_state(plan)
        self.assertEqual((st["total"], st["done"], st["skip"], st["complete"]), (2, 1, 1, True))
        b["status"] = "todo"
        self.assertFalse(S.day_state(plan)["complete"])

    def test_eta_finish(self):
        now = dt.datetime(2026, 12, 31, 14, 0, 0)
        a = new_plan_item("daily", "a", "g", "c", 30)
        b = new_plan_item("daily", "b", "g", "c", 60)
        c = new_plan_item("daily", "c", "g", "c", 10)
        d = new_plan_item("temp", "d", "g", "c", None)
        c["status"] = "done"
        d["status"] = "skip"
        eta = S.eta_finish([a, c, b, d], now, elapsed={b["id"]: 15 * 60})
        self.assertEqual(eta[a["id"]], now + dt.timedelta(minutes=30))
        self.assertEqual(eta[b["id"]], now + dt.timedelta(minutes=30 + 45))   # 进行中的只算剩余
        self.assertNotIn(c["id"], eta)
        self.assertNotIn(d["id"], eta)
        self.assertEqual(S.eta_text(eta, a, now), "预计 14:30 完成")
        self.assertEqual(S.eta_text(eta, b, now), "预计 15:15 完成")
        e = new_plan_item("temp", "e", "g", "c", None)
        self.assertEqual(S.eta_text({e["id"]: now}, e, now), "")                       # 前面没累计：不显示
        self.assertEqual(S.eta_text({e["id"]: now + dt.timedelta(minutes=20)}, e, now), "预计 14:20 完成")
        late = dt.datetime(2026, 12, 31, 23, 50, 0)
        x = new_plan_item("temp", "x", "g", "c", 20)
        self.assertEqual(S.eta_text(S.eta_finish([x], late), x, late), "预计明天 00:10 完成")

    def test_icon_defaults(self):
        temp = new_plan_item("temp", "a", "g", "日常")
        self.assertEqual(icon_for_item(temp), TEMP_ICON)                      # 临时任务固定图标
        daily = new_plan_item("daily", "a", "g", "周本")
        self.assertEqual(icon_for_item(daily), "trident_emblem")              # 日常按内容选
        daily["icon"] = "star"
        self.assertEqual(icon_for_item(daily), "star")                        # 自定义优先
        c = new_customer("a", "g", "日常", new_schedule(), icon="crown")
        self.assertEqual(item_from_customer(c)["icon"], "crown")              # 总表的图标带到每日计划


class TestTimeFmt(unittest.TestCase):
    now = dt.datetime(2026, 12, 31, 16, 0, 0)

    def test_single(self):
        segs = [["2026-12-31T14:02:00", "2026-12-31T15:10:00"]]
        self.assertEqual(T.format_segments(segs, self.now), ("14:02–15:10", ""))
        self.assertEqual(T.seg_seconds(segs, self.now), 4080)

    def test_small_gap_merged(self):
        segs = [["2026-12-31T14:02:00", "2026-12-31T14:30:00"], ["2026-12-31T14:35:00", "2026-12-31T15:10:00"]]
        main, sub = T.format_segments(segs, self.now)
        self.assertEqual(main, "14:02–15:10")
        self.assertEqual(sub, "有效 1 小时 3 分")

    def test_big_gap_split(self):
        segs = [["2026-12-31T14:02:00", "2026-12-31T14:30:00"], ["2026-12-31T15:00:00", "2026-12-31T15:10:00"]]
        main, sub = T.format_segments(segs, self.now)
        self.assertEqual(main, "14:02–14:30 · 15:00–15:10")
        self.assertEqual(sub, "有效 38 分")

    def test_open_ended(self):
        segs = [["2026-12-31T15:50:00", None]]
        self.assertEqual(T.format_segments(segs, self.now), ("15:50–至今", ""))

    def test_cross_midnight(self):
        segs = [["2026-12-31T23:40:00", "2027-01-01T00:20:00"]]
        self.assertEqual(T.format_segments(segs, self.now), ("12-31 23:40–01-01 00:20", ""))

    def test_clock(self):
        self.assertEqual(T.fmt_clock(1421), "23:41")
        self.assertEqual(T.fmt_clock(3723), "1:02:03")
        self.assertEqual(T.fmt_minutes(53), "53 分")
        self.assertEqual(T.fmt_minutes(72), "1 小时 12 分")


class TestNaming(unittest.TestCase):
    def test_sanitize(self):
        self.assertEqual(naming.sanitize('老王/ boss: *?'), "老王_ boss")
        self.assertEqual(naming.sanitize("  "), "未命名")

    def test_folder_and_file(self):
        task = {"segments": [["2026-12-31T14:32:10", None]], "created_at": "2026-12-31T14:32:00",
                "date": "2026-12-31", "name": "小A", "game": "原神", "content": "日常+体力"}
        self.assertEqual(naming.task_folder("D:/shots", task), "D:/shots\\2026-12-31\\1432_小A_原神-日常+体力")
        when = dt.datetime(2026, 12, 31, 14, 32, 5)
        self.assertEqual(naming.shot_filename("首图", "", when), "首图_14-32-05.png")
        self.assertEqual(naming.shot_filename("尾图", "探索度", when), "尾图_探索度_14-32-05.png")
        self.assertEqual(naming.record_filename(r"C:\OBS\2026-12-31 21-00.mkv", when), "录屏_14-32-05.mkv")
        self.assertEqual(naming.record_filename("clip.MP4", when), "录屏_14-32-05.MP4")
        self.assertEqual(naming.default_label("尾图", when), "尾图 14:32")


class TestStore(unittest.TestCase):
    def test_roundtrip_and_settings(self):
        fd, path = tempfile.mkstemp(suffix=".json")
        os.close(fd)
        os.remove(path)
        s = Store(path)
        s.data["customers"].append(new_customer("a", "g", "c", new_schedule()))
        s.set_settings({"root_path": "X:/y", "hotkeys": {"shot_first": "Ctrl+Alt+F2"}})
        s2 = Store(path)
        self.assertEqual(len(s2.data["customers"]), 1)
        self.assertEqual(s2.settings["root_path"], "X:/y")
        self.assertEqual(s2.settings["hotkeys"]["shot_first"], "Ctrl+Alt+F2")
        self.assertEqual(s2.settings["hotkeys"]["shot_last"], DEFAULT_HOTKEYS["shot_last"])
        self.assertEqual(s2.games(), ["g"])

    def test_legacy_default_hotkeys_migrate(self):
        fd, path = tempfile.mkstemp(suffix=".json")
        os.close(fd)
        os.remove(path)
        old_defaults = {"toggle_overlay": "Ctrl+Alt+Shift+D", "next_step": "Ctrl+Alt+Enter",
                        "shot_first": "Ctrl+Alt+2", "shot_mid": "Ctrl+Alt+3", "shot_last": "Ctrl+Alt+4",
                        "shot_any": "Ctrl+Alt+1", "toggle_pause": "Ctrl+Alt+Space", "finish": "Ctrl+Alt+0",
                        "toggle_clickthrough": "Ctrl+Alt+Shift+M", "video_toggle": "Ctrl+Alt+Shift+K",
                        "video_back": "Ctrl+Alt+Shift+J", "video_forward": "Ctrl+Alt+Shift+L"}
        s = Store(path)
        s.set_settings({"hotkeys": {**old_defaults, "shot_first": "Ctrl+Alt+F9"}})
        hk = Store(path).settings["hotkeys"]
        for name in old_defaults:
            if name == "shot_first":
                continue
            self.assertEqual(hk[name], DEFAULT_HOTKEYS[name], name)
        self.assertEqual(hk["shot_first"], "Ctrl+Alt+F9")
        self.assertEqual(len(set(DEFAULT_HOTKEYS.values())), len(DEFAULT_HOTKEYS))

        # 更早期版本默认组合也会迁移到新默认
        s.set_settings({"hotkeys": {"toggle_overlay": "Ctrl+Alt+D", "toggle_clickthrough": "Ctrl+Alt+Shift+P"}})
        hk = Store(path).settings["hotkeys"]
        self.assertEqual(hk["toggle_overlay"], DEFAULT_HOTKEYS["toggle_overlay"])
        self.assertEqual(hk["toggle_clickthrough"], DEFAULT_HOTKEYS["toggle_clickthrough"])


class TestMisc(unittest.TestCase):
    def test_parse_combo(self):
        self.assertEqual(parse_combo("Ctrl+Alt+2"), (0x0002 | 0x0001, 0x32))
        self.assertEqual(parse_combo("F9"), (0, 0x78))
        with self.assertRaises(ValueError):
            parse_combo("Ctrl+Alt+")
        with self.assertRaises(ValueError):
            parse_combo("Ctrl+ banana")

    def test_obs_auth(self):
        v = auth_string("pw", "salt", "chal")
        self.assertEqual(len(v), 44)
        self.assertEqual(v, auth_string("pw", "salt", "chal"))
        self.assertNotEqual(v, auth_string("pw2", "salt", "chal"))


if __name__ == "__main__":
    unittest.main()
