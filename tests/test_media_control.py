import os
import threading
import time
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QCoreApplication
from PySide6.QtWidgets import QApplication

from app.media_control import MediaController, PowerShellMediaWorker

app = QApplication.instance() or QApplication([])


class FakeWorker:
    def __init__(self, responder=None, gate_first=False):
        self.responder = responder or (lambda p: {"ok": True, "state": "playing", "position": 65.0})
        self.payloads = []
        self.gate_first = threading.Event()
        if not gate_first:
            self.gate_first.set()
        self.started_first = threading.Event()
        self.closed = False

    def request(self, payload, timeout=3.5):
        self.payloads.append(dict(payload))
        if len(self.payloads) == 1:
            self.started_first.set()
            self.gate_first.wait(timeout=3.0)
        return self.responder(payload)

    def close(self):
        self.closed = True


class MediaControllerTests(unittest.TestCase):
    def setUp(self):
        self.feedbacks = []
        self.controllers = []

    def tearDown(self):
        for ctrl in self.controllers:
            ctrl.shutdown()
        self._pump(0.05)

    def _make_ctrl(self, worker):
        ctrl = MediaController(worker_factory=lambda: worker)
        ctrl.feedback.connect(lambda level, text: self.feedbacks.append((level, text)))
        self.controllers.append(ctrl)
        return ctrl

    def _pump(self, seconds=0.1):
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            QCoreApplication.processEvents()
            time.sleep(0.01)
        QCoreApplication.processEvents()

    def _wait_until(self, predicate, timeout=2.0):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            QCoreApplication.processEvents()
            if predicate():
                return True
            time.sleep(0.01)
        return predicate()

    def test_actions_payloads_and_info_toasts(self):
        worker = FakeWorker(lambda p: {
            "ok": True,
            "action": p["cmd"],
            "state": "paused" if p["cmd"] == "pause" else "playing",
            "position": 85.0,
        })
        ctrl = self._make_ctrl(worker)
        ctrl.control("toggle", target_app="chrome")
        ctrl.control("play")
        ctrl.control("pause")
        ctrl.control("back", seek_seconds=10)
        self.assertTrue(self._wait_until(lambda: len(worker.payloads) == 4))
        ctrl.control("forward", seek_seconds=12.5)
        self.assertTrue(self._wait_until(lambda: len(worker.payloads) == 5))
        self.assertTrue(self._wait_until(lambda: len(self.feedbacks) == 5))

        self.assertEqual(worker.payloads[0], {"cmd": "toggle", "seconds": 0.0, "app": "chrome"})
        self.assertEqual(worker.payloads[1]["cmd"], "play")
        self.assertEqual(worker.payloads[2]["cmd"], "pause")
        self.assertEqual(worker.payloads[3], {"cmd": "seek", "seconds": -10.0, "app": ""})
        self.assertEqual(worker.payloads[4], {"cmd": "seek", "seconds": 12.5, "app": ""})
        texts = [t for _, t in self.feedbacks]
        self.assertIn("视频：暂停", texts)
        self.assertTrue(any("倒退 10 秒" in t and "01:25" in t for t in texts))
        self.assertTrue(any("前进 12.5 秒" in t for t in texts))

    def test_seek_coalescing_pending_items(self):
        worker = FakeWorker(lambda p: {"ok": True, "position": 30.0}, gate_first=True)
        ctrl = self._make_ctrl(worker)
        ctrl.control("back", 10)
        self.assertTrue(worker.started_first.wait(timeout=1.0))
        ctrl.control("back", 10)
        ctrl.control("back", 10)
        ctrl.control("forward", 5)
        worker.gate_first.set()
        self.assertTrue(self._wait_until(lambda: len(worker.payloads) >= 2 and ctrl._queue.empty()))
        self._pump(0.05)
        seek_seconds = [p["seconds"] for p in worker.payloads if p["cmd"] == "seek"]
        self.assertEqual(len(seek_seconds), 2)
        self.assertEqual(seek_seconds, [-10.0, -15.0])
        self.assertAlmostEqual(sum(seek_seconds), -25.0)

    def test_toast_disabled_silent_on_success_but_not_failure(self):
        worker = FakeWorker(lambda p: {"ok": True, "state": "playing"})
        ctrl = self._make_ctrl(worker)
        ctrl.control("toggle", toast_enabled=False)
        self.assertTrue(self._wait_until(lambda: len(worker.payloads) == 1))
        self._pump(0.1)
        self.assertEqual(self.feedbacks, [])

        worker.responder = lambda p: {"ok": False, "code": "NO_SESSION", "error": "没有会话"}
        ctrl.control("toggle", toast_enabled=False)
        self.assertTrue(self._wait_until(lambda: len(self.feedbacks) == 1))
        self.assertEqual(self.feedbacks[0][0], "warn")
        self.assertIn("网页视频", self.feedbacks[0][1])

    def test_seek_unsupported_keyboard_fallback(self):
        worker = FakeWorker(lambda p: {
            "ok": False, "code": "SEEK_UNSUPPORTED", "app": "chrome.exe", "error": "不支持跳转",
        })
        ctrl = self._make_ctrl(worker)
        calls = []
        ctrl._keyboard_seek = lambda app_str, seconds: calls.append((app_str, seconds)) or True

        ctrl.control("back", seek_seconds=10)
        self.assertTrue(self._wait_until(lambda: len(self.feedbacks) == 1))
        self.assertEqual(calls, [("chrome.exe", -10.0)])
        self.assertEqual(self.feedbacks[0][0], "info")
        self.assertIn("方向键", self.feedbacks[0][1])

        ctrl._keyboard_seek = lambda app_str, seconds: False
        ctrl.control("forward", seek_seconds=15, keyboard_fallback=False)
        self.assertTrue(self._wait_until(lambda: len(self.feedbacks) == 2))
        ctrl.control("forward", seek_seconds=15, keyboard_fallback=True)
        self.assertTrue(self._wait_until(lambda: len(self.feedbacks) == 3))
        self.assertEqual(self.feedbacks[1], ("warn", "不支持跳转"))
        self.assertEqual(self.feedbacks[2], ("warn", "不支持跳转"))

    def test_shutdown_idempotent(self):
        worker = FakeWorker()
        ctrl = self._make_ctrl(worker)
        ctrl.control("play")
        self.assertTrue(self._wait_until(lambda: len(worker.payloads) == 1))
        ctrl.shutdown()
        ctrl.shutdown()
        ctrl.close()
        self.assertTrue(worker.closed)


class PowerShellWorkerSmokeTests(unittest.TestCase):
    def test_list_and_close_idempotent(self):
        worker = PowerShellMediaWorker()
        try:
            resp = worker.request({"cmd": "list", "seconds": 0, "app": ""}, timeout=10.0)
            self.assertIsInstance(resp, dict)
            self.assertIn("ok", resp)
            self.assertTrue(resp["ok"], resp)
            self.assertIsInstance(resp.get("sessions"), list)
            proc = worker._proc
            self.assertIsNotNone(proc)
            self.assertIsNone(proc.poll())

            worker.close()
            self.assertIsNotNone(proc.poll())
            worker.close()
        finally:
            worker.close()


if __name__ == "__main__":
    unittest.main()
