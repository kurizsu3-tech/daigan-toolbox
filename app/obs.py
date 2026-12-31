"""OBS WebSocket（obs-websocket v5）客户端：后台线程收发，状态用 Qt 信号抛回主线程。"""
import base64
import hashlib
import json
import threading
import time
import uuid

import websocket  # websocket-client
from PySide6.QtCore import QObject, QTimer, Signal

STATE_OFF, STATE_CONNECTING, STATE_CONNECTED, STATE_RECORDING = "off", "connecting", "connected", "recording"
STATE_TEXT = {STATE_OFF: "OBS 未连接", STATE_CONNECTING: "OBS 连接中…", STATE_CONNECTED: "OBS 就绪", STATE_RECORDING: "录制中"}

MSG_NOT_RUNNING = ("连不上 OBS。请确认：① OBS 已经打开；② OBS 菜单「工具 → WebSocket 服务器设置」里"
                   "勾选了「启用 WebSocket 服务器」；③ 端口和工具箱设置里的一致（默认 {port}）。")
MSG_AUTH_FAILED = "OBS 认证失败：密码不对。到「设置 → 截图与录屏」里填 OBS 的 WebSocket 密码（OBS 没设密码就留空）。"
MSG_HANDSHAKE = "OBS 拒绝了连接（代码 {code}），请确认 OBS 版本不低于 28。"


def auth_string(password, salt, challenge):
    a = base64.b64encode(hashlib.sha256((password + salt).encode("utf-8")).digest()).decode()
    return base64.b64encode(hashlib.sha256((a + challenge).encode("utf-8")).digest()).decode()


class ObsClient(QObject):
    stateChanged = Signal(str)
    pausedChanged = Signal(bool)       # 录制暂停状态变了
    recordStopped = Signal(str)        # 停止录制，参数是文件路径（可能为空）
    currentFileChanged = Signal(str)   # 正在写入的录制文件
    message = Signal(str)
    tick = Signal(int)                 # 录制中每秒一次，已录秒数

    def __init__(self):
        super().__init__()
        self._ws = None
        self._thread = None
        self._want = threading.Event()
        self._send_lock = threading.Lock()
        self._host, self._port, self._password = "127.0.0.1", 4455, ""
        self._state = STATE_OFF
        self._current_file = ""
        self._record_started_at = None
        self._record_paused = False
        self._paused_at = None
        self._paused_total = 0.0
        self._lost_recording_file = ""
        self._pending = {}
        self._timer = QTimer(self)
        self._timer.setInterval(1000)
        self._timer.timeout.connect(self._on_tick)
        self.stateChanged.connect(self._on_state_main)
        self._attempt_failed = False
        self._refused = 0

    # ---------- 对外 ----------
    @property
    def state(self):
        return self._state

    @property
    def state_text(self):
        if self._state == STATE_RECORDING and self._record_paused:
            return "录制已暂停"
        return STATE_TEXT.get(self._state, self._state)

    @property
    def record_paused(self):
        return self._record_paused

    @property
    def current_file(self):
        return self._current_file

    @property
    def record_seconds(self):
        if not self._record_started_at:
            return 0
        now = time.time()
        paused_now = (now - self._paused_at) if self._paused_at else 0.0
        return max(0, int(now - self._record_started_at - self._paused_total - paused_now))

    def configure(self, enabled, host, port, password):
        self._host, self._port, self._password = host or "127.0.0.1", int(port or 4455), password or ""
        if enabled:
            self.connect(restart=True)
        else:
            self.disconnect()

    def connect(self, restart=False):
        if self._thread and self._thread.is_alive():
            if not restart:
                return
            self.disconnect()
            self._thread.join(timeout=2)
        self._want.set()
        self._attempt_failed = False
        self._refused = 0
        self._set_state(STATE_CONNECTING)
        self._thread = threading.Thread(target=self._run, name="obs-ws", daemon=True)
        self._thread.start()

    def disconnect(self):
        self._want.clear()
        ws, self._ws = self._ws, None
        if ws:
            try:
                ws.close()
            except Exception:
                pass
        self._record_started_at = None
        self._reset_paused()
        self._set_state(STATE_OFF)

    def start_record(self):
        if self._state in (STATE_CONNECTED, STATE_RECORDING):
            self._call("StartRecord", cb=self._report("开始录制"))

    def stop_record(self):
        if self._state == STATE_RECORDING:
            self._call("StopRecord", cb=self._report("停止录制"))

    def pause_record(self):
        """暂停 OBS 录制（和工具箱的『暂停』按钮联动）。"""
        if self._state == STATE_RECORDING and not self._record_paused:
            self._call("PauseRecord", cb=self._pause_response(True))

    def resume_record(self):
        if self._state == STATE_RECORDING and self._record_paused:
            self._call("ResumeRecord", cb=self._pause_response(False))

    def toggle_record(self):
        if self._state == STATE_RECORDING:
            self.stop_record()
        else:
            self.start_record()

    # ---------- 线程 ----------
    def _run(self):
        url = f"ws://{self._host}:{self._port}"
        while self._want.is_set():
            ws = websocket.WebSocketApp(url, on_open=self._on_open, on_message=self._on_message,
                                        on_error=self._on_error, on_close=self._on_close)
            self._ws = ws
            try:
                ws.run_forever(ping_interval=15, ping_timeout=5)
            except Exception as e:
                self._emit_error(f"OBS 连接异常：{e}")
            if not self._want.is_set():
                break
            self._set_state(STATE_CONNECTING)
            for _ in range(10):           # 2 秒后重连
                if not self._want.is_set():
                    break
                time.sleep(0.2)
        self._ws = None

    def _send(self, obj):
        ws = self._ws
        if not ws:
            return False
        try:
            with self._send_lock:
                ws.send(json.dumps(obj))
            return True
        except Exception as e:
            self._emit_error(f"OBS 发送失败：{e}")
            return False

    def _call(self, request_type, cb=None, data=None):
        rid = uuid.uuid4().hex
        if cb:
            self._pending[rid] = cb
        self._send({"op": 6, "d": {"requestType": request_type, "requestId": rid, "requestData": data or {}}})

    def _report(self, what):
        def cb(d):
            st = d.get("requestStatus") or {}
            if not st.get("result"):
                self.message.emit(f"OBS {what}失败：{st.get('code', '')} {st.get('comment') or ''}".strip())
        return cb

    def _pause_response(self, paused):
        def cb(d):
            st = d.get("requestStatus") or {}
            if st.get("result"):
                self._set_paused(paused)
            else:
                self.message.emit(f"OBS {'暂停' if paused else '继续'}录制失败："
                                  f"{st.get('code', '')} {st.get('comment') or ''}".strip())
        return cb

    def _emit_error(self, text):
        if self._attempt_failed:              # 一轮连接尝试只报一次，连上后重置
            return
        self._attempt_failed = True
        self.message.emit(text)

    # ---------- websocket 回调（后台线程） ----------
    def _on_open(self, ws):
        pass                                  # 等服务端发 Hello 再 Identify

    def _on_error(self, ws, error):
        text = str(error)
        if "code 400" in text:
            return                             # 握手被拒：由 _on_close 按关闭码给出明确提示
        if "10061" in text or "refused" in text.lower() or "拒绝" in text:
            self._refused += 1
            if self._refused < 3:              # OBS 可能只是还没启动完：先静默重试两轮再提示
                return
            self._emit_error(MSG_NOT_RUNNING.format(port=self._port))
        else:
            self._emit_error(f"OBS 连接失败：{error}")

    def _on_close(self, ws, code, msg):
        if self._state == STATE_RECORDING and self._current_file:
            self._lost_recording_file = self._current_file
        self._record_started_at = None
        self._reset_paused()
        if code in (4002, 4003, 4004, 4005):      # obs-websocket 握手被拒：重试也没用，停下来让人处理
            self._want.clear()
            self._set_state(STATE_OFF)
            text = MSG_AUTH_FAILED if code == 4004 else MSG_HANDSHAKE.format(code=code)
            self.message.emit(text)
            return
        if self._want.is_set():
            self._set_state(STATE_CONNECTING)
        else:
            self._set_state(STATE_OFF)

    def _on_message(self, ws, raw):
        try:
            m = json.loads(raw)
        except Exception:
            return
        op = m.get("op")
        d = m.get("d") or {}
        if op == 0:                           # Hello
            payload = {"rpcVersion": 1}
            auth = d.get("authentication")
            if auth:
                payload["authentication"] = auth_string(self._password, auth["salt"], auth["challenge"])
            self._send({"op": 1, "d": payload})
        elif op == 2:                         # Identified
            self._attempt_failed = False
            self._refused = 0
            self._set_state(STATE_CONNECTED)
            self._call("GetRecordStatus", cb=self._got_record_status)
        elif op == 5:                         # Event
            et = d.get("eventType")
            ed = d.get("eventData") or {}
            if et == "RecordStateChanged":
                self._on_record_state(ed)
            elif et == "RecordFileChanged":
                self._set_file(ed.get("newOutputPath") or "")
        elif op == 7:                         # RequestResponse
            rid = d.get("requestId")
            cb = self._pending.pop(rid, None)
            if cb:
                try:
                    cb(d)
                except Exception as e:
                    self._emit_error(f"OBS 响应处理出错：{e}")
        elif op == 3:                         # Identified 失败
            self.message.emit(f"OBS 认证失败：{d.get('error')}")
            self.disconnect()

    def _got_record_status(self, d):
        if not (d.get("requestStatus") or {}).get("result"):
            return
        data = d.get("responseData") or {}
        dur_ms = data.get("outputDuration") or 0
        active = bool(data.get("outputActive"))
        if active and self._record_started_at is None and dur_ms > 0:
            self._record_started_at = time.time() - dur_ms / 1000.0
        self._on_record_state(data)
        lost, self._lost_recording_file = self._lost_recording_file, ""
        if lost and (not active or (self._current_file and self._current_file != lost)):
            self.recordStopped.emit(lost)

    def _on_record_state(self, ed):
        active = bool(ed.get("outputActive"))
        st = (ed.get("outputState") or "").lower()
        path = ed.get("outputPath") or ""
        paused_flag = ed.get("outputPaused")
        if active or st in ("starting", "started") or st.endswith(("paused", "resumed")):
            if self._record_started_at is None:
                self._record_started_at = time.time()
                self._paused_at = None
                self._paused_total = 0.0
            if paused_flag is not None:
                self._set_paused(bool(paused_flag))
            elif st.endswith("paused"):
                self._set_paused(True)
            elif st.endswith("resumed") or st in ("starting", "started"):
                self._set_paused(False)
            if path:
                self._set_file(path)
            self._set_state(STATE_RECORDING)
        else:
            if self._state == STATE_RECORDING:
                self.recordStopped.emit(path or self._current_file)
            self._record_started_at = None
            self._reset_paused()
            self._set_state(STATE_CONNECTED if self._want.is_set() else STATE_OFF)

    def _set_paused(self, paused):
        paused = bool(paused)
        if paused == self._record_paused:
            return
        now = time.time()
        if paused:
            self._paused_at = now
        else:
            if self._paused_at:
                self._paused_total += now - self._paused_at
            self._paused_at = None
        self._record_paused = paused
        self.pausedChanged.emit(paused)

    def _reset_paused(self):
        self._paused_at = None
        self._paused_total = 0.0
        self._set_paused(False)

    # ---------- 状态 ----------
    def _set_state(self, s):
        if s != self._state:
            self._state = s
            self.stateChanged.emit(s)          # 跨线程：接收方在主线程，槽函数排队执行

    def _on_state_main(self, s):
        """主线程里执行：启停录制计时器（QTimer 不能在别的线程启动）。"""
        if s == STATE_RECORDING:
            self._timer.start()
        else:
            self._timer.stop()

    def _set_file(self, p):
        if p != self._current_file:
            self._current_file = p
            self.currentFileChanged.emit(p)

    def _on_tick(self):
        self.tick.emit(self.record_seconds)
