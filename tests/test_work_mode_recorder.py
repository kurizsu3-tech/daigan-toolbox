"""代练双模式与内置录屏单元测试（不弹窗、不连真实 OBS、可用假编码进程验证流程）。"""
import io
import os
import tempfile
import time
import unittest
from types import SimpleNamespace
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEventLoop, QTimer  # noqa: E402
from PySide6.QtGui import QImage  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from app import capture, recorder as R  # noqa: E402
from app.constants import (KIND_MID, STEP_DONE, STEP_FIRST, STEP_LOGIN, STEP_WORK, WORK_MODE_CAPTURE,
                           WORK_MODE_PURE)  # noqa: E402
from app.controller import Controller  # noqa: E402
from app.models import new_schedule  # noqa: E402
from app.obs import ObsClient  # noqa: E402
from app.recorder import BuiltinRecorder  # noqa: E402
from app.store import Store  # noqa: E402
from ui.overlay import Overlay  # noqa: E402

app = QApplication.instance() or QApplication([])


def temp_store():
    fd, path = tempfile.mkstemp(suffix=".json")
    os.close(fd)
    os.remove(path)
    return Store(path)


def pump(ms):
    """运行 Qt 事件循环等待 ms（QEventLoop.exec 会释放 GIL，不像 QTest.qWait 会饿死 Python 后台线程）。"""
    loop = QEventLoop()
    QTimer.singleShot(int(ms), loop.quit)
    loop.exec()


def wait_until(pred, timeout_ms=5000):
    end = time.monotonic() + timeout_ms / 1000.0
    while time.monotonic() < end:
        if pred():
            return True
        pump(50)
    return bool(pred())


class TestPureMode(unittest.TestCase):
    def setUp(self):
        self.store = temp_store()
        self.obs = ObsClient()
        self.obs._state = "connected"
        self.obs_started = []
        self.obs.start_record = lambda: self.obs_started.append(1)
        self.ctrl = Controller(self.store, self.obs)
        self.root = tempfile.mkdtemp(prefix="pure_rec_")
        self.store.set_settings({"root_path": self.root, "obs_auto_record": True, "work_mode": WORK_MODE_PURE})
        self.ctrl.save_customer({"name": "小纯", "game": "测试游戏", "content": "日常", "est_minutes": 30,
                                 "schedule": new_schedule("daily"), "price": "", "contact": "",
                                 "account_note": "", "note": ""})
        self.item = next(it for it in self.ctrl.plan()["items"] if it["name"] == "小纯")

    def test_pure_mode_flow_and_anytime_shot(self):
        ctrl = self.ctrl
        task = ctrl.start_task(ctrl.today(), self.item["id"])
        self.assertEqual(ctrl.step, STEP_LOGIN)
        self.assertFalse(ctrl.take_shot(KIND_MID))          # 上号步本来不可截，纯模式也一样拦截

        ctrl.next_step()                                    # 上号 → 直接代练中，不走首图
        self.assertEqual(ctrl.step, STEP_WORK)
        self.assertTrue(ctrl.is_running())
        self.assertEqual(self.obs_started, [])              # 即使开了自动录制也不录

        self.assertIsNone(ctrl.take_shot(KIND_MID))         # 步骤截图被拦截
        self.assertIsNone(ctrl.take_shot("首图"))
        ctrl.toggle_record()
        self.assertEqual(self.obs_started, [])
        self.assertEqual(task["shots"], [])

        # 随时截图始终可用
        img = QImage(64, 48, QImage.Format.Format_RGB32)
        with mock.patch.object(ctrl, "_begin_region_pick",
                               side_effect=lambda hide_main=False, on_confirmed=None: on_confirmed(img)), \
                mock.patch.object(ctrl, "_prompt_shot_target",
                                  side_effect=lambda im, w: ctrl.save_shot_to_folder(im, task["folder"], task=task)):
            ctrl.shot_anywhere()
        self.assertEqual(len(task["shots"]), 1)
        self.assertEqual(task["shots"][0]["kind"], "截图")
        self.assertEqual(ctrl.step, STEP_WORK)               # 随时截图不改变步骤

        ctrl.next_step()                                    # 代练中 → 直接完成，不走尾图
        self.assertEqual(ctrl.step, STEP_DONE)
        self.assertEqual(task["status"], "done")
        self.assertEqual(self.obs_started, [])

    def test_switch_mode_mid_task_normalizes_step(self):
        ctrl = self.ctrl
        task = ctrl.start_task(ctrl.today(), self.item["id"])
        ctrl.set_work_mode(WORK_MODE_CAPTURE)
        ctrl.next_step()
        self.assertEqual(ctrl.step, STEP_FIRST)
        ctrl.set_work_mode(WORK_MODE_PURE)
        self.assertEqual(ctrl.step, STEP_LOGIN)              # 未计时从首图步切到纯模式 → 回到上号
        ctrl.set_work_mode(WORK_MODE_CAPTURE)
        ctrl.next_step()
        ctrl.next_step()
        self.assertEqual(ctrl.step, STEP_WORK)
        ctrl.set_work_mode(WORK_MODE_PURE)
        self.assertEqual(ctrl.step, STEP_WORK)               # 已有计时 → 留在代练中

    def test_overlay_hides_shots_and_recording_in_pure_mode(self):
        self.store.set_settings({"work_mode": WORK_MODE_CAPTURE})
        ctrl = self.ctrl
        ov = Overlay(ctrl)
        ctrl.overlay = ov
        self.addCleanup(ov.close)
        self.addCleanup(ov.deleteLater)
        task = ctrl.start_task(ctrl.today(), self.item["id"])
        ov.show()
        ov.refresh()
        tp = ov.task_page
        self.assertTrue(ov.rec_bar.isVisible())
        self.assertFalse(tp.steps[1].isHidden())
        self.assertFalse(tp.steps[3].isHidden())

        ctrl.set_work_mode(WORK_MODE_PURE)
        ov.refresh()
        self.assertEqual(tp.steps[0].badge.text(), "1")
        self.assertEqual(tp.steps[2].badge.text(), "2")

        ctrl.next_step()
        ov.refresh()
        self.assertTrue(ov.rec_bar.isHidden())
        self.assertTrue(tp.steps[1].isHidden())
        self.assertTrue(tp.steps[3].isHidden())
        self.assertTrue(tp.mid_btn.isHidden())
        self.assertTrue(tp.mid_tag.isHidden())
        self.assertFalse(tp.shots_label.isVisible())         # 没有随时截图时不显示截图列表
        self.assertEqual(tp.steps[0].badge.text(), "√")
        self.assertEqual(tp.steps[2].badge.text(), "2")

        ctrl.set_work_mode(WORK_MODE_CAPTURE)
        ov.refresh()
        self.assertTrue(ov.rec_bar.isVisible())
        self.assertFalse(tp.steps[1].isHidden())
        self.assertEqual(task["status"], "inprogress")


class FakeStdin:
    def __init__(self, proc):
        self.proc = proc
        self.closed = False
        self.writes = 0

    def write(self, data):
        if self.closed:
            raise BrokenPipeError()
        self.writes += 1
        if self.proc.fail_encoder:
            self.proc.exit_code = 1
            self.proc.exited = True
            raise BrokenPipeError()
        self.proc.received += len(data)
        return len(data)

    def close(self):
        self.closed = True
        self.proc.exited = True
        if not self.proc.fail_encoder and not self.proc.finished_file:
            self.proc.finished_file = True
            with open(self.proc.out_path, "wb") as f:
                f.write(b"\x00" * 4096)


class FakeProc:
    def __init__(self, args, fail_encoder=False):
        self.args = args
        self.out_path = args[-1]
        self.fail_encoder = fail_encoder
        self.stdin = FakeStdin(self)
        self.stderr = io.BytesIO(b"Unknown encoder or preset\n" if fail_encoder else b"")
        self.stdout = None
        self.exited = False
        self.exit_code = None
        self.finished_file = False
        self.received = 0

    def poll(self):
        if self.exited:
            return self.exit_code if self.exit_code is not None else (0 if self.finished_file else 1)
        return None

    def wait(self, timeout=None):
        self.exited = True
        if self.exit_code is None:
            self.exit_code = 0 if self.finished_file else 0
        return self.exit_code

    def terminate(self):
        self.exited = True
        self.exit_code = 1

    def kill(self):
        self.exited = True
        self.exit_code = 1


class FakeScreen:
    def __init__(self):
        self.monitors = [
            {"left": 0, "top": 0, "width": 96, "height": 64},
            {"left": 0, "top": 0, "width": 64, "height": 48},
        ]
        self.grabs = 0

    def grab(self, region):
        self.grabs += 1
        return SimpleNamespace(raw=bytes(region["width"] * region["height"] * 4))

    def close(self):
        pass


class FakeProcFactory:
    def __init__(self, fail_first=False):
        self.fail_first = fail_first
        self.procs = []

    def __call__(self, args, **kwargs):
        fail = self.fail_first and len(self.procs) == 0
        p = FakeProc(list(args), fail_encoder=fail)
        self.procs.append(p)
        return p


class TestRecorderCore(unittest.TestCase):
    def test_output_sizes_are_even_and_never_upscaled(self):
        self.assertEqual(R.compute_output_size(2560, 1440, "original"), (2560, 1440))
        self.assertEqual(R.compute_output_size(2560, 1440, "1080p"), (1920, 1080))
        self.assertEqual(R.compute_output_size(1280, 720, "1080p"), (1280, 720))
        w, h = R.compute_output_size(1367, 769, "720p")
        self.assertEqual(max(w, h), 1280)
        self.assertEqual(w % 2, 0)
        self.assertEqual(h % 2, 0)

    def test_build_ffmpeg_args_and_fallbacks(self):
        for enc, codec in (("libx264", "libx264"), ("h264_mf", "h264_mf"),
                           ("h264_nvenc", "h264_nvenc"), ("mpeg4", "mpeg4")):
            args = R.build_ffmpeg_args("ff.exe", "out.mp4", 2560, 1440, 30, "1080p", enc)
            self.assertIn("-i", args)
            self.assertIn("-s", args)
            self.assertIn("2560x1440", args)
            self.assertIn("-vf", args)
            self.assertIn("scale=1920:1080:flags=bicubic,format=yuv420p", args)
            cidx = args.index("-c:v")
            self.assertEqual(args[cidx + 1], codec)
            self.assertEqual(args[-1], "out.mp4")
        self.assertEqual(R.encoder_attempts("h264_nvenc")[0], "h264_nvenc")
        self.assertEqual(R.encoder_attempts("h264_nvenc")[1], "libx264")
        self.assertEqual(R.encoder_attempts("unknown")[0], "libx264")

    def test_find_ffmpeg_prefers_custom_and_bundled(self):
        tmp = tempfile.mkdtemp()
        custom = os.path.join(tmp, "my-ffmpeg.exe")
        with open(custom, "wb") as f:
            f.write(b"MZ")
        self.assertEqual(R.find_ffmpeg({"recorder_ffmpeg_path": custom}), custom)
        bundled = os.path.join(tmp, "ffmpeg.exe")
        with open(bundled, "wb") as f:
            f.write(b"MZ")
        with mock.patch.object(R, "bundled_ffmpeg_candidates", return_value=[bundled]):
            self.assertEqual(R.find_ffmpeg({}), bundled)

    def test_builtin_recorder_fallback_pause_resume_stop(self):
        screen = FakeScreen()
        factory = FakeProcFactory(fail_first=True)       # 第一次 h264_nvenc 失败 → 自动回退 libx264
        rec = BuiltinRecorder(grabber_factory=lambda: screen, popen_factory=factory)
        self.addCleanup(rec.shutdown)
        stopped = []
        rec.recordStopped.connect(stopped.append)
        out_path = os.path.join(tempfile.mkdtemp(), "rec.mp4")

        with mock.patch.object(R, "find_ffmpeg", return_value="fake-ffmpeg.exe"):
            ok = rec.start_record(out_path, source=R.REC_MONITOR, quality="720p", encoder="h264_nvenc", fps=30)
            self.assertTrue(ok)
            self.assertTrue(wait_until(lambda: rec.state == "recording"), "应回退编码器并进入录制态")

        self.assertEqual(len(factory.procs), 2)
        self.assertIn("h264_nvenc", factory.procs[0].args)
        self.assertIn("libx264", factory.procs[1].args)
        proc2 = factory.procs[1]

        rec.pause_record()
        self.assertTrue(rec.record_paused)
        pump(80)
        w0 = proc2.stdin.writes
        pump(250)
        self.assertEqual(proc2.stdin.writes, w0)         # 暂停期间不写新帧
        rec.resume_record()
        self.assertFalse(rec.record_paused)
        self.assertTrue(wait_until(lambda: proc2.stdin.writes > w0, 2000))

        rec.stop_record()
        self.assertTrue(wait_until(lambda: stopped and stopped[0] == out_path))
        self.assertTrue(os.path.isfile(out_path) and os.path.getsize(out_path) > 0)
        self.assertEqual(rec.state, "connected")
        self.assertTrue(proc2.stdin.closed)

    def test_resolve_initial_region_window_returns_dict_region(self):
        rec = BuiltinRecorder(grabber_factory=lambda: FakeScreen(), popen_factory=FakeProcFactory())
        fake_win = {"hwnd": 123, "rect": (10, 20, 64, 48), "title": "T", "exe": "t.exe"}
        with mock.patch.object(R, "resolve_target_window", return_value=fake_win):
            region, win = rec._resolve_initial_region(FakeScreen(), {"source": R.REC_WINDOW})
        self.assertIsInstance(region, dict)
        self.assertEqual(region["width"], 64)
        self.assertEqual(region["left"], 10)
        self.assertEqual(win["hwnd"], 123)

    def test_missing_ffmpeg_reports_message(self):
        rec = BuiltinRecorder()
        msgs, failed = [], []
        rec.message.connect(msgs.append)
        rec.startFailed.connect(failed.append)
        with mock.patch.object(R, "find_ffmpeg", return_value=None):
            self.assertFalse(rec.start_record(os.path.join(tempfile.mkdtemp(), "x.mp4")))
        self.assertEqual(rec.state, "connected")
        self.assertTrue(msgs and failed)


class TestControllerBuiltinRecord(unittest.TestCase):
    def test_builtin_record_into_task_folder_and_auto_stop(self):
        store = temp_store()
        root = tempfile.mkdtemp(prefix="ctrl_rec_")
        store.set_settings({"root_path": root, "record_backend": "builtin", "recorder_source": "monitor",
                            "recorder_quality": "720p", "recorder_encoder": "libx264", "recorder_fps": 30,
                            "obs_auto_stop": True})
        screen = FakeScreen()
        factory = FakeProcFactory()
        b = BuiltinRecorder(grabber_factory=lambda: screen, popen_factory=factory)
        ctrl = Controller(store, ObsClient(), builtin=b)
        self.addCleanup(b.shutdown)
        msgs = []
        b.message.connect(msgs.append)
        ctrl.save_customer({"name": "内置老板", "game": "G", "content": "C", "est_minutes": 20,
                            "schedule": new_schedule("daily"), "price": "", "contact": "",
                            "account_note": "", "note": ""})
        item = next(it for it in ctrl.plan()["items"] if it["name"] == "内置老板")
        task = ctrl.start_task(ctrl.today(), item["id"])
        ctrl.next_step()        # 上号 → 首图
        ctrl.next_step()        # 首图 → 代练中

        with mock.patch.object(R, "find_ffmpeg", return_value="fake-ffmpeg.exe"):
            ctrl.toggle_record()
            self.assertTrue(wait_until(lambda: b.state == "recording"),
                            f"内置录制未启动：state={b.state} msgs={msgs}")
            expected_dir = task["folder"]
            self.assertTrue(task["record_path"].startswith(expected_dir))
            self.assertEqual(task["record_path"], b.current_file)

            ctrl.toggle_pause()     # 计时暂停联动内置录制暂停
            self.assertTrue(b.record_paused)
            ctrl.toggle_pause()
            self.assertFalse(b.record_paused)

            ctrl.finish()           # 完成自动停录并留在任务文件夹
            self.assertTrue(wait_until(lambda: b.state == "connected" and os.path.isfile(task["record_path"] or "")),
                            f"内置录制未收尾：state={b.state} msgs={msgs}")
        self.assertTrue(os.path.isfile(task["record_path"]))
        self.assertTrue(task["record_path"].startswith(expected_dir))
        self.assertFalse(task.get("record_started_by_builtin"))


class TestRecorderSettingsWidget(unittest.TestCase):
    def test_load_and_values_roundtrip(self):
        from ui.recorder_dialog import RecorderOptionsWidget
        ctrl = SimpleNamespace(settings={"record_backend": "builtin", "recorder_source": "monitor",
                                         "recorder_quality": "540p", "recorder_encoder": "h264_mf",
                                         "recorder_fps": 15, "recorder_monitor_index": 0},)
        with mock.patch("ui.recorder_dialog.enum_windows", return_value=[]), \
                mock.patch("ui.recorder_dialog.capture.screen_names", return_value=["屏幕 1（1920×1080）"]):
            w = RecorderOptionsWidget(ctrl)
            w.load({"record_backend": "builtin", "recorder_source": "monitor", "recorder_quality": "540p",
                    "recorder_encoder": "h264_mf", "recorder_fps": 15, "recorder_monitor_index": 0})
            vals = w.values()
            self.assertEqual(vals["record_backend"], "builtin")
            self.assertEqual(vals["recorder_quality"], "540p")
            self.assertEqual(vals["recorder_encoder"], "h264_mf")
            self.assertEqual(vals["recorder_fps"], 15)
            w.source.setCurrentIndex(w.source.findData(R.REC_GAME))
            self.assertEqual(w.pages.currentIndex(), w.source.findData(R.REC_GAME))
            self.assertFalse(w.builtin_group.isEnabled() is False)   # 仍是 builtin


if __name__ == "__main__":
    unittest.main()
