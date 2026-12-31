"""用模拟的 obs-websocket v5 服务端测试 ObsClient 的完整协议流程。"""
import asyncio
import base64
import hashlib
import json
import os
import tempfile
import threading
import time
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QCoreApplication  # noqa: E402

from app.obs import ObsClient  # noqa: E402

try:
    from websockets.asyncio.server import serve
except ImportError:  # 老版本
    from websockets import serve  # type: ignore

app = QCoreApplication.instance() or QCoreApplication([])


def expected_auth(password, salt, challenge):
    a = base64.b64encode(hashlib.sha256((password + salt).encode()).digest()).decode()
    return base64.b64encode(hashlib.sha256((a + challenge).encode()).digest()).decode()


class MockObs:
    """按 obs-websocket v5 协议应答的假 OBS。"""

    def __init__(self, password=None):
        self.password = password
        self.salt, self.challenge = "salt12", "chal34"
        self.recording = False
        self.paused = False
        self.identifies = 0
        self.out_path = os.path.join(tempfile.gettempdir(), "代肝工具箱_mock_录像.mkv")
        self.loop = None
        self.server = None
        self.port = None
        self.thread = None
        self._ready = threading.Event()
        self._stop_event = None

    def _run(self):
        loop = asyncio.new_event_loop()
        self.loop = loop
        asyncio.set_event_loop(loop)
        try:
            loop.run_until_complete(self._serve())
        except Exception:
            pass
        finally:
            try:
                pending = [t for t in asyncio.all_tasks(loop) if not t.done()]
                for t in pending:
                    t.cancel()
                if pending:
                    loop.run_until_complete(asyncio.gather(*pending, return_exceptions=True))
            except Exception:
                pass
            loop.close()
            if self.loop is loop:
                self.loop = None

    async def _serve(self):
        self._stop_event = asyncio.Event()
        try:
            # port=0 让系统分配空闲端口，彻底避免固定 4456 端口占用冲突
            async with serve(self._handler, "127.0.0.1", 0) as srv:
                self.server = srv
                self.port = srv.sockets[0].getsockname()[1]
                self._ready.set()                 # 监听 socket 已就绪后才放行客户端连接
                await self._stop_event.wait()
        except Exception:
            self._ready.set()
            raise

    def start(self):
        self.thread = threading.Thread(target=self._run, name="mock-obs", daemon=True)
        self.thread.start()
        self._ready.wait(timeout=10)
        if not self.port:
            self.thread.join(timeout=2)
            raise RuntimeError("MockObs 服务启动失败：监听端口未就绪")

    def stop(self):
        loop, ev = self.loop, self._stop_event
        if loop and ev is not None and loop.is_running():
            try:
                loop.call_soon_threadsafe(ev.set)
            except Exception:
                pass
        if self.thread is not None:
            self.thread.join(timeout=6)

    async def _send(self, ws, op, d):
        await ws.send(json.dumps({"op": op, "d": d}))

    async def _event(self, ws, et, ed):
        await self._send(ws, 5, {"eventType": et, "eventIntent": 64, "eventData": ed})

    async def _handler(self, ws):
        hello = {"obsWebSocketVersion": "5.7.6", "rpcVersion": 1}
        if self.password:
            hello["authentication"] = {"salt": self.salt, "challenge": self.challenge}
        await self._send(ws, 0, hello)
        try:
            async for raw in ws:
                m = json.loads(raw)
                op, d = m["op"], m["d"]
                if op == 1:                                   # Identify
                    self.identifies += 1
                    if self.password and d.get("authentication") != expected_auth(self.password, self.salt, self.challenge):
                        await ws.close(code=4004, reason="Authentication failed")
                        return
                    await self._send(ws, 2, {"negotiatedRpcVersion": 1})
                elif op == 6:                                 # Request
                    rt, rid = d["requestType"], d["requestId"]
                    if rt == "GetVersion":
                        data, ok = {"obsVersion": "33.0.1", "rpcVersion": 1}, True
                    elif rt == "GetRecordStatus":
                        data, ok = {"outputActive": self.recording, "outputPaused": self.paused}, True
                    elif rt == "StartRecord":
                        ok = not self.recording
                        data = {}
                        await self._send(ws, 7, {"requestType": rt, "requestId": rid,
                                                 "requestStatus": {"result": ok, "code": "" if ok else 506},
                                                 "responseData": data})
                        if ok:
                            self.recording = True
                            self.paused = False
                            await self._event(ws, "RecordStateChanged", {"outputActive": True, "outputState": "STARTING"})
                            await self._event(ws, "RecordStateChanged", {"outputActive": True, "outputState": "STARTED"})
                            await self._event(ws, "RecordFileChanged", {"newOutputPath": self.out_path})
                        continue
                    elif rt == "PauseRecord":
                        ok = self.recording and not self.paused
                        if ok:
                            self.paused = True      # 先改 mock 状态再回响应，避免客户端收到响应时读到旧状态
                        data = {}
                        await self._send(ws, 7, {"requestType": rt, "requestId": rid,
                                                 "requestStatus": {"result": ok, "code": "" if ok else 520},
                                                 "responseData": data})
                        if ok:
                            await self._event(ws, "RecordStateChanged",
                                              {"outputActive": True, "outputState": "OBS_WEBSOCKET_OUTPUT_PAUSED"})
                        continue
                    elif rt == "ResumeRecord":
                        ok = self.recording and self.paused
                        if ok:
                            self.paused = False
                        data = {}
                        await self._send(ws, 7, {"requestType": rt, "requestId": rid,
                                                 "requestStatus": {"result": ok, "code": "" if ok else 521},
                                                 "responseData": data})
                        if ok:
                            await self._event(ws, "RecordStateChanged",
                                              {"outputActive": True, "outputState": "OBS_WEBSOCKET_OUTPUT_RESUMED"})
                        continue
                    elif rt == "StopRecord":
                        ok = self.recording
                        data = {}
                        await self._send(ws, 7, {"requestType": rt, "requestId": rid,
                                                 "requestStatus": {"result": ok}, "responseData": data})
                        if ok:
                            self.paused = False
                            await self._event(ws, "RecordStateChanged", {"outputActive": False, "outputState": "STOPPING"})
                            await asyncio.sleep(0.05)
                            self.recording = False
                            await self._event(ws, "RecordStateChanged",
                                              {"outputActive": False, "outputState": "STOPPED", "outputPath": self.out_path})
                        continue
                    else:
                        data, ok = {}, False
                    await self._send(ws, 7, {"requestType": rt, "requestId": rid,
                                             "requestStatus": {"result": ok, "code": "" if ok else 100},
                                             "responseData": data})
        except Exception:
            pass


def wait_until(pred, timeout, tick=0.05):
    t0 = time.time()
    while time.time() - t0 < timeout:
        app.processEvents()
        if pred():
            return True
        time.sleep(tick)
    app.processEvents()
    return bool(pred())


class TestObsProtocol(unittest.TestCase):
    def setUp(self):
        self.mock = None
        self._clients = []

    def tearDown(self):
        for c in self._clients:
            try:
                c.disconnect()
            except Exception:
                pass
        if self.mock:
            self.mock.stop()

    def _client(self):
        c = ObsClient()
        self._clients.append(c)
        return c

    def test_record_roundtrip(self):
        self.mock = MockObs()
        self.mock.start()
        obs = self._client()
        states, msgs, stopped, files = [], [], [], []
        obs.stateChanged.connect(states.append)
        obs.message.connect(msgs.append)
        obs.recordStopped.connect(stopped.append)
        obs.currentFileChanged.connect(files.append)
        obs.configure(True, "127.0.0.1", self.mock.port, "")
        self.assertTrue(wait_until(lambda: obs.state == "connected", 5), states)
        self.assertEqual(self.mock.identifies, 1)
        obs.start_record()
        self.assertTrue(wait_until(lambda: obs.state == "recording", 5), states)
        self.assertTrue(wait_until(lambda: obs.current_file == self.mock.out_path, 5), files)
        self.assertTrue(wait_until(lambda: obs.record_seconds >= 1, 3))
        obs.stop_record()
        self.assertTrue(wait_until(lambda: bool(stopped), 5), states)
        self.assertEqual(stopped[0], self.mock.out_path)
        self.assertTrue(wait_until(lambda: obs.state == "connected", 3))
        self.assertEqual(msgs, [])
        obs.disconnect()
        self.assertEqual(obs.state, "off")

    def test_auth_ok_and_bad_password(self):
        self.mock = MockObs(password="pw")
        self.mock.start()
        obs = self._client()
        states, msgs = [], []
        obs.stateChanged.connect(states.append)
        obs.message.connect(msgs.append)
        obs.configure(True, "127.0.0.1", self.mock.port, "pw")
        self.assertTrue(wait_until(lambda: obs.state == "connected", 5), states)
        obs.disconnect()
        n = self.mock.identifies
        bad = self._client()
        bad_msgs = []
        bad.message.connect(bad_msgs.append)
        bad.configure(True, "127.0.0.1", self.mock.port, "wrong")
        self.assertTrue(wait_until(lambda: bad.state == "off" and bad_msgs, 5), bad_msgs)
        self.assertIn("认证失败", bad_msgs[0])
        time.sleep(2.5)                       # 密码错时不该反复重试
        app.processEvents()
        self.assertEqual(self.mock.identifies, n + 1)
        self.assertEqual(bad.state, "off")

    def test_pause_and_resume_record(self):
        self.mock = MockObs()
        self.mock.start()
        obs = self._client()
        states, msgs, pauses = [], [], []
        obs.stateChanged.connect(states.append)
        obs.message.connect(msgs.append)
        obs.pausedChanged.connect(pauses.append)
        obs.configure(True, "127.0.0.1", self.mock.port, "")
        self.assertTrue(wait_until(lambda: obs.state == "connected", 5), states)
        obs.start_record()
        self.assertTrue(wait_until(lambda: obs.state == "recording", 5), states)
        self.assertTrue(wait_until(lambda: obs.record_seconds >= 1, 4))
        obs.pause_record()
        self.assertTrue(wait_until(lambda: obs.record_paused, 5), pauses)
        self.assertTrue(self.mock.paused)
        self.assertIn("暂停", obs.state_text)
        frozen = obs.record_seconds
        time.sleep(1.2)
        app.processEvents()
        self.assertLessEqual(obs.record_seconds - frozen, 1)           # 暂停期间计时不走
        obs.resume_record()
        self.assertTrue(wait_until(lambda: not obs.record_paused, 5), pauses)
        self.assertFalse(self.mock.paused)
        self.assertTrue(wait_until(lambda: obs.record_seconds > frozen, 3))
        obs.stop_record()
        self.assertTrue(wait_until(lambda: obs.state == "connected", 5), states)
        self.assertFalse(obs.record_paused)
        self.assertEqual(msgs, [])
        obs.disconnect()


if __name__ == "__main__":
    unittest.main()
