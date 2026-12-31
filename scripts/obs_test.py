"""和真实 OBS 联调：后台启动 OBS（最小化到托盘），连 WebSocket，录 3 秒，停止，核对文件，然后关闭 OBS。
连接信息直接用工具箱「设置 → 录屏」里保存的（密码只用于握手，不会打印）。
用法：python scripts/obs_test.py [obs64.exe 路径]
"""
import ctypes
import ctypes.wintypes as wt
import os
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from PySide6.QtCore import QCoreApplication  # noqa: E402

from app.obs import ObsClient  # noqa: E402
from app.store import Store  # noqa: E402

OBS_DEFAULT = r"D:\Software\OBS-Studio\bin\64bit\obs64.exe"
WM_CLOSE = 0x0010
user32 = ctypes.WinDLL("user32", use_last_error=True)


def wait_until(pred, timeout, tick=0.2):
    t0 = time.time()
    while time.time() - t0 < timeout:
        app.processEvents()
        if pred():
            return True
        time.sleep(tick)
    return False


def windows_of(pid):
    found = []
    proto = ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)

    def cb(hwnd, _):
        p = wt.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(p))
        if p.value == pid and user32.IsWindow(hwnd):
            found.append(hwnd)
        return True

    user32.EnumWindows(proto(cb), 0)
    return found


def close_obs(proc):
    """先礼后兵：给 OBS 的窗口发 WM_CLOSE 走正常退出流程；托盘模式不肯退的话再强杀。"""
    for hwnd in windows_of(proc.pid):
        user32.PostMessageW(hwnd, WM_CLOSE, 0, 0)
    if wait_until(lambda: proc.poll() is not None, 8, 0.3):
        return "wm_close (clean exit)"
    proc.terminate()
    try:
        proc.wait(timeout=8)
    except subprocess.TimeoutExpired:
        proc.kill()
    return "terminate (forced)"


app = QCoreApplication(sys.argv)
obs_exe = sys.argv[1] if len(sys.argv) > 1 else OBS_DEFAULT
settings = Store().settings
events = []
obs = ObsClient()
obs.stateChanged.connect(lambda s: events.append(f"state -> {s}"))
obs.recordStopped.connect(lambda p: events.append(f"recordStopped path={p!r}"))
obs.currentFileChanged.connect(lambda p: events.append(f"currentFile -> {p!r}"))
obs.message.connect(lambda m: events.append(f"message: {m}"))

if not settings["obs_password"]:
    print("提示：工具箱设置里没有保存 OBS 密码，而 OBS 开了鉴权，握手会被拒。", flush=True)

proc = subprocess.Popen([obs_exe, "--minimize-to-tray"], cwd=os.path.dirname(obs_exe))
print("OBS started pid", proc.pid, flush=True)
try:
    obs.configure(True, settings["obs_host"], settings["obs_port"], settings["obs_password"])
    ok = wait_until(lambda: obs.state == "connected", 60)
    print("connected:", ok, "state:", obs.state, flush=True)
    if ok:
        done = {}
        obs._call("GetVersion", cb=lambda r: done.update(r))
        wait_until(lambda: done, 5)
        print("GetVersion:", {k: v for k, v in (done.get("responseData") or {}).items()
                             if k in ("obsVersion", "rpcVersion")}, flush=True)
        obs.start_record()
        rec = wait_until(lambda: obs.state == "recording", 15)
        print("recording:", rec, "file:", obs.current_file, flush=True)
        wait_until(lambda: False, 3)
        print("record_seconds:", obs.record_seconds, flush=True)
        obs.stop_record()
        stopped = wait_until(lambda: any(e.startswith("recordStopped") for e in events), 20)
        path = next((e.split("path=", 1)[1].strip("'") for e in events if e.startswith("recordStopped")), "")
        print("stopped:", stopped, "final path:", path, flush=True)
        size = os.path.getsize(path) if path and os.path.exists(path) else None
        print("file exists:", os.path.exists(path) if path else None, "size:", size, flush=True)
        time.sleep(1.5)
        app.processEvents()
        if path and os.path.exists(path):
            os.remove(path)
            print("test recording deleted", flush=True)
finally:
    for e in events:
        print("  ", e, flush=True)
    obs.disconnect()
    print("OBS closed via", close_obs(proc), flush=True)
