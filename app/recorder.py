"""内置轻量录屏：mss 抓屏 + 精简 ffmpeg 子进程编码。

特点：
- 不注入游戏进程、不读写游戏内存、不加载驱动，采集走系统桌面像素，降低与反作弊冲突的概率。
- 支持框选区域、指定窗口、选择游戏（按进程/窗口识别，跟随窗口移动）、指定显示器。
- 清晰度与编码器预设；编码器不可用或硬件不支持时自动回退（NVENC / MF → libx264 → mpeg4）。
- 只在真正开始录屏时按需加载 mss 并拉起 ffmpeg 子进程。
"""
import ctypes
import ctypes.wintypes as wt
import os
import shutil
import subprocess
import sys
import threading
import time

from PySide6.QtCore import QObject, QPoint, QRect, QTimer, Signal

STATE_OFF, STATE_CONNECTING, STATE_CONNECTED, STATE_RECORDING = "off", "connecting", "connected", "recording"

REC_REGION, REC_WINDOW, REC_GAME, REC_MONITOR = "region", "window", "game", "monitor"
SOURCE_LABELS = {
    REC_REGION: "框选区域",
    REC_WINDOW: "选择窗口",
    REC_GAME: "选择游戏（反作弊友好参考）",
    REC_MONITOR: "显示器",
}

QUALITY_PRESETS = {
    "original": {"label": "原画（原始尺寸）", "max_edge": None, "crf": 20},
    "2k": {"label": "2K 超清（最长边 2560）", "max_edge": 2560, "crf": 21},
    "1080p": {"label": "1080P 高清（最长边 1920，推荐）", "max_edge": 1920, "crf": 23},
    "720p": {"label": "720P 标清（最长边 1280，省体积）", "max_edge": 1280, "crf": 25},
    "540p": {"label": "540P 流畅（最长边 960，最小体积）", "max_edge": 960, "crf": 28},
}

ENCODER_PRESETS = {
    "libx264": {"label": "H.264 软编（libx264，兼容性最好）", "codec": "libx264"},
    "h264_mf": {"label": "H.264 系统编码（Media Foundation，低占用）", "codec": "h264_mf"},
    "h264_nvenc": {"label": "H.264 硬编（NVIDIA NVENC，需 N 卡）", "codec": "h264_nvenc"},
    "mpeg4": {"label": "MPEG-4 极速编码（兜底兼容）", "codec": "mpeg4"},
}

ANTI_CHEAT_TIPS = (
    "反作弊兼容参考（非官方承诺）：\n"
    "1. 本录屏只抓系统屏幕像素并交给独立 ffmpeg 进程编码，不注入游戏 DLL、不改游戏文件、不读写游戏内存。\n"
    "2. 独占全屏可能黑屏或挡住采集：优先把游戏设为「无边框窗口化 / 窗口化全屏」。\n"
    "3. 部分竞技游戏（如 Vanguard / 部分 EAC、BattlEye、ACE 环境）或游戏自带保护可能拦截桌面采集导致黑屏。"
    "遇到黑屏先换「显示器」或「框选」模式；仍黑屏说明被游戏/反作弊层拦截，请改用游戏官方回放或系统 Xbox Game Bar，"
    "不要尝试绕过反作弊。\n"
    "4. 首次在带反作弊的游戏里使用，建议先打一局人机/自定义确认画面与合规性。"
)

# 通用窗口/游戏候选里过滤掉的桌面与工具进程（用户仍可在「选择窗口」的全部列表里手动选）
NON_GAME_PROCESSES = {
    "explorer.exe", "shellexperiencehost.exe", "searchhost.exe", "startmenuexperiencehost.exe",
    "textinputhost.exe", "applicationframehost.exe", "systemsettings.exe", "taskmgr.exe",
    "chrome.exe", "msedge.exe", "firefox.exe", "brave.exe", "opera.exe", "360chrome.exe", "qqbrowser.exe",
    "code.exe", "devenv.exe", "windowsterminal.exe", "powershell.exe", "pwsh.exe", "cmd.exe",
    "python.exe", "pythonw.exe", "wechat.exe", "weixin.exe", "wechatappex.exe", "qq.exe", "tim.exe",
    "discord.exe", "cloudmusic.exe", "livehime.exe", "douyin.exe", "steam.exe",
    "epicgameslauncher.exe", "battlenet.exe", "wegame.exe", "obs64.exe", "obs32.exe", "ffmpeg.exe",
}


def _project_root():
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def bundled_ffmpeg_candidates():
    out = []
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        out.append(os.path.join(meipass, "ffmpeg", "ffmpeg.exe"))
    exe_dir = os.path.dirname(sys.executable) if getattr(sys, "frozen", False) else None
    if exe_dir:
        out.append(os.path.join(exe_dir, "_internal", "ffmpeg", "ffmpeg.exe"))
        out.append(os.path.join(exe_dir, "ffmpeg", "ffmpeg.exe"))
    out.append(os.path.join(_project_root(), "vendor", "ffmpeg", "ffmpeg.exe"))
    return out


def find_ffmpeg(settings=None):
    """查找可用的 ffmpeg.exe：优先用户指定路径，其次打包内置 / vendor 精简版，最后系统 PATH 或 imageio-ffmpeg。"""
    custom = ((settings or {}).get("recorder_ffmpeg_path") or "").strip()
    if custom and os.path.isfile(custom):
        return custom
    for p in bundled_ffmpeg_candidates():
        if os.path.isfile(p):
            return p
    sys_ff = shutil.which("ffmpeg")
    if sys_ff:
        return sys_ff
    return None


def builtin_recorder_available(settings=None):
    return find_ffmpeg(settings) is not None


# ---------------- 纯函数：尺寸与命令 ----------------

def compute_output_size(src_w, src_h, quality="1080p"):
    preset = QUALITY_PRESETS.get(quality) or QUALITY_PRESETS["1080p"]
    max_edge = preset["max_edge"]
    w, h = int(src_w), int(src_h)
    scale = 1.0 if not max_edge else min(1.0, float(max_edge) / max(1, max(w, h)))
    ow = max(2, int(round(w * scale / 2.0)) * 2)
    oh = max(2, int(round(h * scale / 2.0)) * 2)
    return ow, oh


def estimate_bitrate(w, h, fps):
    """按输出分辨率与帧率估算 H.264 码率（约 0.11 bit/像素·帧，限制在 1~20Mbps）。"""
    bps = int(w * h * fps * 0.11)
    bps = max(1_000_000, min(20_000_000, bps))
    return f"{max(1, bps // 1000)}k"


def encoder_attempts(encoder_key):
    order = {
        "libx264": ["libx264", "mpeg4"],
        "h264_mf": ["h264_mf", "libx264", "mpeg4"],
        "h264_nvenc": ["h264_nvenc", "libx264", "mpeg4"],
        "mpeg4": ["mpeg4", "libx264"],
    }
    return order.get(encoder_key, order["libx264"])


def build_ffmpeg_args(ffmpeg, out_path, src_w, src_h, fps, quality="1080p", encoder="libx264"):
    w, h = compute_output_size(src_w, src_h, quality)
    fps = max(1, min(120, int(fps or 30)))
    preset = QUALITY_PRESETS.get(quality) or QUALITY_PRESETS["1080p"]
    codec = ENCODER_PRESETS.get(encoder, ENCODER_PRESETS["libx264"])["codec"]
    args = [
        ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
        "-f", "rawvideo", "-pix_fmt", "bgra", "-s", f"{src_w}x{src_h}", "-r", str(fps), "-i", "pipe:0",
        "-an", "-vf", f"scale={w}:{h}:flags=bicubic,format=yuv420p",
    ]
    if codec == "libx264":
        threads = max(2, min(4, (os.cpu_count() or 4) // 4))
        args += ["-c:v", "libx264", "-preset", "veryfast", "-crf", str(preset["crf"]), "-threads", str(threads)]
    elif codec == "h264_mf":
        args += ["-c:v", "h264_mf", "-b:v", estimate_bitrate(w, h, fps)]
    elif codec == "h264_nvenc":
        args += ["-c:v", "h264_nvenc", "-preset", "p4", "-b:v", estimate_bitrate(w, h, fps)]
    else:
        args += ["-c:v", "mpeg4", "-q:v", "5"]
    args += ["-g", str(max(1, fps * 2)), out_path]
    return args


# ---------------- Win32 窗口枚举 ----------------

user32 = ctypes.WinDLL("user32", use_last_error=True) if sys.platform == "win32" else None
if user32 is not None:
    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _dwmapi = ctypes.WinDLL("dwmapi", use_last_error=True)
    _EnumProc = ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
    user32.EnumWindows.argtypes = [_EnumProc, wt.LPARAM]
    user32.EnumWindows.restype = wt.BOOL
    user32.IsWindowVisible.argtypes = [wt.HWND]
    user32.IsWindowVisible.restype = wt.BOOL
    user32.IsIconic.argtypes = [wt.HWND]
    user32.IsIconic.restype = wt.BOOL
    user32.GetWindowTextLengthW.argtypes = [wt.HWND]
    user32.GetWindowTextLengthW.restype = ctypes.c_int
    user32.GetWindowTextW.argtypes = [wt.HWND, wt.LPWSTR, ctypes.c_int]
    user32.GetWindowTextW.restype = ctypes.c_int
    user32.GetWindowThreadProcessId.argtypes = [wt.HWND, ctypes.POINTER(wt.DWORD)]
    user32.GetWindowThreadProcessId.restype = wt.DWORD
    user32.GetWindowRect.argtypes = [wt.HWND, ctypes.POINTER(wt.RECT)]
    user32.GetWindowRect.restype = wt.BOOL
    user32.GetWindowLongW.argtypes = [wt.HWND, ctypes.c_int]
    user32.GetWindowLongW.restype = ctypes.c_long
    user32.IsWindow.argtypes = [wt.HWND]
    user32.IsWindow.restype = wt.BOOL
    _kernel32.OpenProcess.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
    _kernel32.OpenProcess.restype = wt.HANDLE
    _kernel32.QueryFullProcessImageNameW.argtypes = [wt.HANDLE, wt.DWORD, wt.LPWSTR, ctypes.POINTER(wt.DWORD)]
    _kernel32.QueryFullProcessImageNameW.restype = wt.BOOL
    _kernel32.CloseHandle.argtypes = [wt.HANDLE]
    _dwmapi.DwmGetWindowAttribute.argtypes = [wt.HWND, wt.DWORD, ctypes.c_void_p, wt.DWORD]
    _dwmapi.DwmGetWindowAttribute.restype = ctypes.c_long


def window_rect(hwnd):
    """窗口可见边框矩形 (x, y, w, h)；窗口不存在/最小化返回 None。"""
    if not user32 or not hwnd or not user32.IsWindow(wt.HWND(hwnd)):
        return None
    if user32.IsIconic(wt.HWND(hwnd)):
        return None
    r = wt.RECT()
    ok = False
    try:
        hr = _dwmapi.DwmGetWindowAttribute(wt.HWND(hwnd), 9, ctypes.byref(r), ctypes.sizeof(r))  # DWMWA_EXTENDED_FRAME_BOUNDS
        ok = (hr == 0)
    except Exception:
        ok = False
    if not ok:
        ok = bool(user32.GetWindowRect(wt.HWND(hwnd), ctypes.byref(r)))
    w, h = r.right - r.left, r.bottom - r.top
    if not ok or w < 2 or h < 2:
        return None
    return (int(r.left), int(r.top), int(w), int(h))


def _exe_name_for_pid(pid, cache):
    if pid in cache:
        return cache[pid]
    name = ""
    h = _kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if h:
        buf = ctypes.create_unicode_buffer(512)
        size = wt.DWORD(512)
        try:
            if _kernel32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)):
                name = os.path.basename(buf.value)
        finally:
            _kernel32.CloseHandle(h)
    cache[pid] = name
    return name


def enum_windows(include_all=False):
    """返回可见、有标题、非工具窗口的列表：[{hwnd,title,pid,exe,rect}]，按面积从大到小。"""
    if not user32:
        return []
    out, cache = [], {}
    own_pid = os.getpid()
    GWL_EXSTYLE = -20
    WS_EX_TOOLWINDOW, WS_EX_NOACTIVATE = 0x80, 0x08000000

    def cb(hwnd, _lp):
        try:
            if not user32.IsWindowVisible(hwnd) or user32.IsIconic(hwnd):
                return True
            ex = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
            if ex & WS_EX_TOOLWINDOW or ex & WS_EX_NOACTIVATE:
                return True
            cloaked = wt.DWORD(0)
            _dwmapi.DwmGetWindowAttribute(hwnd, 14, ctypes.byref(cloaked), 4)
            if cloaked.value:
                return True
            length = user32.GetWindowTextLengthW(hwnd)
            if length <= 0:
                return True
            buf = ctypes.create_unicode_buffer(length + 2)
            user32.GetWindowTextW(hwnd, buf, length + 2)
            title = buf.value.strip()
            if not title or "代肝工具箱" in title:
                return True
            pid = wt.DWORD(0)
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            if pid.value == own_pid:
                return True
            exe = _exe_name_for_pid(pid.value, cache)
            if not include_all and exe.lower() in NON_GAME_PROCESSES:
                return True
            r = window_rect(hwnd)
            if not r or r[2] < 120 or r[3] < 90:
                return True
            out.append({"hwnd": int(hwnd), "title": title, "pid": int(pid.value), "exe": exe, "rect": r})
        except Exception:
            pass
        return True

    user32.EnumWindows(_EnumProc(cb), 0)
    out.sort(key=lambda w: w["rect"][2] * w["rect"][3], reverse=True)
    return out


def pick_game_window(hwnd=0, exe=""):
    """优先按句柄、其次按进程名（忽略大小写）找到游戏窗口；找不到返回 None。"""
    candidates = enum_windows(include_all=False)
    if hwnd:
        for w in candidates:
            if w["hwnd"] == int(hwnd):
                return w
    exe_l = (exe or "").lower()
    if exe_l:
        for w in candidates:
            if w["exe"].lower() == exe_l:
                return w
    for w in candidates:  # 回退在全部窗口里按句柄/进程找一次
        for all_w in enum_windows(include_all=True):
            if hwnd and all_w["hwnd"] == int(hwnd):
                return all_w
    if exe_l:
        for all_w in enum_windows(include_all=True):
            if all_w["exe"].lower() == exe_l:
                return all_w
    return None


def resolve_target_window(source, cfg):
    """按录制来源配置解析目标窗口 dict；找不到返回 None。"""
    hwnd = int(cfg.get("target_hwnd") or 0)
    title = cfg.get("target_title") or ""
    exe = cfg.get("target_exe") or ""
    if source in (REC_GAME,):
        w = pick_game_window(hwnd, exe)
        if w:
            return w
    for all_w in enum_windows(include_all=True):
        if hwnd and all_w["hwnd"] == hwnd:
            return all_w
        if title and all_w["title"] == title and (not exe or all_w["exe"].lower() == exe.lower()):
            return all_w
    return None


def _ensure_mss_imported():
    import mss  # noqa: F401
    if sys.platform == "win32":
        try:
            import mss.windows.gdi  # noqa: F401
        except Exception:
            pass


def _new_mss():
    import mss
    cls = getattr(mss, "MSS", None)
    return cls() if cls is not None else mss.mss()


def _clamp_region(rect, virtual_mon):
    x, y, w, h = [int(v) for v in rect]
    vx, vy = virtual_mon["left"], virtual_mon["top"]
    vw, vh = virtual_mon["width"], virtual_mon["height"]
    x = max(vx, min(x, vx + vw - 16))
    y = max(vy, min(y, vy + vh - 16))
    w = max(16, min(w, vx + vw - x))
    h = max(16, min(h, vy + vh - y))
    # ffmpeg 编码宽高需偶数
    w -= w % 2
    h -= h % 2
    return {"left": x, "top": y, "width": max(16, w), "height": max(16, h)}


def monitor_region(monitor_index=0, s=None):
    """monitor_index: 0 = 鼠标所在屏；1..N = 第 1..N 台显示器（按 Qt screens 顺序匹配）。"""
    from PySide6.QtGui import QCursor, QGuiApplication
    own_s = s or _new_mss()
    try:
        mons = own_s.monitors[1:]
    except Exception:
        return {"left": 0, "top": 0, "width": 1920, "height": 1080}
    if not mons:
        return {"left": 0, "top": 0, "width": 1920, "height": 1080}
    scr = None
    idx = int(monitor_index or 0)
    if idx <= 0:
        scr = QGuiApplication.screenAt(QCursor.pos())
    else:
        screens = QGuiApplication.screens()
        if 1 <= idx <= len(screens):
            scr = screens[idx - 1]
    if scr is not None:
        g = scr.geometry()
        best = max(mons, key=lambda m: max(0, min(g.right(), m["left"] + m["width"] - 1) - max(g.left(), m["left"]))
                   * max(0, min(g.bottom(), m["top"] + m["height"] - 1) - max(g.top(), m["top"])))
        return {"left": best["left"], "top": best["top"], "width": best["width"], "height": best["height"]}
    i = min(max(0, idx - 1), len(mons) - 1)
    m = mons[i]
    return {"left": m["left"], "top": m["top"], "width": m["width"], "height": m["height"]}


def qt_logical_to_physical_rect(qrect, s=None):
    """把 RegionSelector 返回的全局逻辑 QRect 转为 mss 使用的物理像素矩形。"""
    from PySide6.QtGui import QGuiApplication
    own_s = s or _new_mss()
    try:
        rect = QRect(qrect).normalized()
        scr = QGuiApplication.screenAt(rect.center()) or QGuiApplication.primaryScreen()
        if scr is None:
            return _clamp_region((rect.x(), rect.y(), rect.width(), rect.height()), own_s.monitors[0])
        g = scr.geometry()
        mons = own_s.monitors[1:]
        best = max(mons, key=lambda m: max(0, min(g.right(), m["left"] + m["width"] - 1) - max(g.left(), m["left"]))
                   * max(0, min(g.bottom(), m["top"] + m["height"] - 1) - max(g.top(), m["top"])))
        sx = best["width"] / max(1, g.width())
        sy = best["height"] / max(1, g.height())
        px = best["left"] + int(round((rect.x() - g.x()) * sx))
        py = best["top"] + int(round((rect.y() - g.y()) * sy))
        pw = int(round(rect.width() * sx))
        ph = int(round(rect.height() * sy))
        return _clamp_region((px, py, pw, ph), own_s.monitors[0])
    finally:
        if s is None:
            try:
                own_s.close()
            except Exception:
                pass


# ---------------- 录制器 ----------------

class BuiltinRecorder(QObject):
    stateChanged = Signal(str)
    pausedChanged = Signal(bool)
    recordStopped = Signal(str)          # 正常停止并完成写盘，参数为视频路径
    currentFileChanged = Signal(str)
    message = Signal(str)
    tick = Signal(int)
    startFailed = Signal(str)
    _sig_started = Signal(str)
    _sig_failed = Signal(str, str)       # msg, partial_path
    _sig_stopped = Signal(str, str)      # out_path, err_text

    def __init__(self, parent=None, grabber_factory=None, popen_factory=None):
        super().__init__(parent)
        self._state = STATE_CONNECTED       # 内置录屏无需外部连接，空闲即就绪
        self._record_paused = False
        self._record_started_at = None
        self._paused_at = None
        self._paused_total = 0.0
        self._current_file = ""
        self._thread = None
        self._stop_event = threading.Event()
        self._pause_event = threading.Event()
        self._stopping = False
        self._session_active = False
        self._overlay = None
        self._hide_overlay = False
        self._grabber_factory = grabber_factory   # 测试注入用：() -> object with grab(region) and monitors
        self._popen_factory = popen_factory       # 测试注入用：替代 subprocess.Popen
        self._timer = QTimer(self)
        self._timer.setInterval(1000)
        self._timer.timeout.connect(lambda: self.tick.emit(self.record_seconds))
        self._sig_started.connect(self._on_started)
        self._sig_failed.connect(self._on_failed)
        self._sig_stopped.connect(self._on_stopped)

    @property
    def state(self):
        return self._state

    @property
    def state_text(self):
        if self._state == STATE_RECORDING and self._record_paused:
            return "录制已暂停"
        return {STATE_CONNECTED: "内置录屏就绪", STATE_RECORDING: "内置录制中",
                STATE_CONNECTING: "内置录屏启动中…", STATE_OFF: "内置录屏不可用"}.get(self._state, self._state)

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

    def _set_state(self, s):
        if s != self._state:
            self._state = s
            self.stateChanged.emit(s)

    def configure(self, *args, **kwargs):
        """兼容 ObsClient 接口：内置录屏无需连接参数。"""

    def start_record(self, out_path, source=REC_MONITOR, quality="1080p", encoder="libx264", fps=30,
                     rect=None, monitor_index=0, target_hwnd=0, target_title="", target_exe="",
                     hide_overlay=False, overlay=None):
        if self._state in (STATE_RECORDING, STATE_CONNECTING) or self._stopping:
            return False
        ffmpeg = find_ffmpeg()
        if not ffmpeg:
            self.message.emit("找不到内置录屏编码器 ffmpeg。请确认安装包带内置录屏组件，或在开发环境运行 "
                              "python scripts/build_minimal_ffmpeg.py")
            self.startFailed.emit("no_ffmpeg")
            return False
        try:
            if self._grabber_factory is None:
                _ensure_mss_imported()
        except ImportError as e:
            self.message.emit(f"内置录屏缺少抓屏组件 mss：{e}")
            self.startFailed.emit("no_mss")
            return False
        if not out_path:
            return False
        try:
            os.makedirs(os.path.dirname(out_path), exist_ok=True)
        except OSError as e:
            self.message.emit(f"录像目录创建失败：{e}")
            return False

        self._current_file = out_path
        self._session_active = True
        self._stop_event.clear()
        self._pause_event.clear()
        self._reset_paused()
        self._stopping = False
        self._hide_overlay = bool(hide_overlay)
        self._overlay = overlay
        cfg = {"source": source, "quality": quality, "encoder": encoder, "fps": int(fps or 30),
               "rect": rect, "monitor_index": int(monitor_index or 0), "target_hwnd": target_hwnd,
               "target_title": target_title, "target_exe": target_exe}
        self._set_state(STATE_CONNECTING)
        self._thread = threading.Thread(target=self._run, args=(ffmpeg, out_path, cfg),
                                        name="builtin-recorder", daemon=True)
        self._thread.start()
        return True

    def stop_record(self):
        if self._state not in (STATE_RECORDING, STATE_CONNECTING):
            return
        self._stopping = True
        self._stop_event.set()
        self._pause_event.clear()

    def pause_record(self):
        if self._state == STATE_RECORDING and not self._record_paused:
            self._set_paused(True)
            self._pause_event.set()

    def resume_record(self):
        if self._state == STATE_RECORDING and self._record_paused:
            self._set_paused(False)
            self._pause_event.clear()

    def toggle_record(self):
        if self._state == STATE_RECORDING:
            self.stop_record()

    def shutdown(self, timeout=8):
        if self._session_active:
            self.stop_record()
            t = self._thread
            if t and t.is_alive():
                t.join(timeout=timeout)
            if self._session_active:
                self._on_stopped(self._current_file, "")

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

    def _resolve_initial_region(self, s, cfg):
        src = cfg["source"]
        if src == REC_REGION and cfg.get("rect"):
            return _clamp_region(cfg["rect"], s.monitors[0]), None
        if src == REC_MONITOR:
            return monitor_region(cfg["monitor_index"], s), None
        win = resolve_target_window(src, cfg)
        if win:
            return _clamp_region(win["rect"], s.monitors[0]), win
        return None, None

    def _run(self, ffmpeg, out_path, cfg):
        s = self._grabber_factory() if self._grabber_factory else _new_mss()
        popen = self._popen_factory or subprocess.Popen
        last_err = ""
        src = cfg["source"]

        try:
            for enc_key in encoder_attempts(cfg["encoder"]):
                if self._stop_event.is_set():
                    break
                region, win = self._resolve_initial_region(s, cfg)
                if region is None:
                    if src in (REC_WINDOW, REC_GAME):
                        last_err = "找不到要录制的窗口（窗口可能已关闭或最小化）"
                    elif src == REC_REGION:
                        last_err = "尚未框选录制区域"
                    else:
                        last_err = "未找到可用的显示器"
                    break
                w, h = region["width"], region["height"]
                args = build_ffmpeg_args(ffmpeg, out_path, w, h, cfg["fps"], cfg["quality"], enc_key)
                creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
                try:
                    proc = popen(args, stdin=subprocess.PIPE, stderr=subprocess.PIPE,
                                 stdout=subprocess.DEVNULL, creationflags=creationflags)
                except OSError as e:
                    last_err = f"ffmpeg 启动失败：{e}"
                    proc = None
                    break

                hwnd = win["hwnd"] if win else int(cfg.get("target_hwnd") or 0)
                exp_w, exp_h = region["width"], region["height"]
                ok, err, started = self._session_on_proc(proc, s, out_path, cfg, region, hwnd, exp_w, exp_h)
                last_err = err
                self._finish_proc(proc)
                if self._stop_event.is_set():
                    # 用户主动停止：不再尝试回退编码器
                    if started:
                        self._sig_stopped.emit(out_path, err)
                    else:
                        self._sig_failed.emit("已取消", out_path)
                    return
                if ok:
                    self._sig_stopped.emit(out_path, err)
                    return
                # 编码器打开失败（未进入录制态）才回退下一个编码器；已进入录制后又中断则直接收尾报错
                if started:
                    self._sig_failed.emit(err or "录制中途编码器退出", out_path)
                    return

            self._sig_failed.emit(last_err or "内置录屏启动失败", out_path)
        except Exception as e:
            self._sig_failed.emit(f"{last_err}\n{e}".strip() or "内置录屏异常退出", out_path)

    def _stderr_tail(self, proc):
        try:
            data = proc.stderr.read() if proc.stderr else b""
            lines = data.decode("utf-8", "ignore").strip().splitlines()
            return "\n".join(lines[-6:])
        except Exception:
            return ""

    def _finish_proc(self, proc):
        """关闭 stdin 触发 EOF，让 ffmpeg 正常写完 MP4 moov 后退出；超时再强杀。"""
        try:
            if proc.stdin and not proc.stdin.closed:
                proc.stdin.close()
        except Exception:
            pass
        try:
            proc.wait(timeout=15)
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass
            try:
                proc.wait(timeout=5)
            except Exception:
                pass

    @staticmethod
    def _fit_frame(raw, got_w, got_h, exp_w, exp_h):
        """窗口缩放/部分移出屏幕时，把抓取帧裁剪或黑边补齐到固定编码尺寸，保证 ffmpeg 帧边界不错位。"""
        if got_w == exp_w and got_h == exp_h:
            return raw
        row_got, row_exp = got_w * 4, exp_w * 4
        if row_got <= 0 or len(raw) < row_got * got_h:
            return None
        out = bytearray(row_exp * exp_h)
        copy_b = min(row_got, row_exp)
        for y in range(min(got_h, exp_h)):
            out[y * row_exp:(y * row_exp) + copy_b] = raw[y * row_got:(y * row_got) + copy_b]
        return bytes(out)

    def _session_on_proc(self, proc, s, out_path, cfg, region, hwnd, exp_w, exp_h):
        """返回 (ok, err_text, entered_recording)。entered_recording=True 表示曾正常开录。"""
        try:
            frame, region_got = self._grab_once(s, cfg, region, hwnd)
            if frame is not None:
                frame = self._fit_frame(frame, region_got["width"], region_got["height"], exp_w, exp_h)
            if frame is None:
                return False, "抓不到目标画面（窗口可能被最小化或桌面不可用）", False
            proc.stdin.write(frame)
        except Exception as e:
            return False, f"首帧写入失败：{e}", False

        deadline = time.monotonic() + 0.35
        while time.monotonic() < deadline:
            if proc.poll() is not None:
                return False, self._stderr_tail(proc), False
            if self._stop_event.is_set():
                return False, "已取消", False
            time.sleep(0.05)
        if proc.poll() is not None:
            return False, self._stderr_tail(proc), False

        self._sig_started.emit(out_path)
        self._capture_loop(proc, s, cfg, region, hwnd, exp_w, exp_h, frame)
        err = "" if self._stop_event.is_set() else self._stderr_tail(proc)
        return (err == ""), err, True

    def _grab_once(self, s, cfg, region, hwnd):
        src = cfg["source"]
        if src in (REC_WINDOW, REC_GAME):
            r = window_rect(hwnd) if hwnd else None
            if r:
                region = _clamp_region(r, s.monitors[0])
                return s.grab(region).raw, region
            if time.monotonic() - getattr(self, "_last_rewin", 0) > 2.0:
                self._last_rewin = time.monotonic()
                win = resolve_target_window(src, cfg)
                if win:
                    hwnd = win["hwnd"]
                    r = window_rect(hwnd)
                    if r:
                        region = _clamp_region(r, s.monitors[0])
                        return s.grab(region).raw, region
            return None, region
        return s.grab(region).raw, region

    def _capture_loop(self, proc, s, cfg, region, hwnd, exp_w, exp_h, first_frame):
        fps = max(1, min(120, int(cfg["fps"] or 30)))
        interval = 1.0 / fps
        next_t = time.monotonic()
        last_frame = first_frame
        last_region = dict(region)
        while not self._stop_event.is_set():
            loop_t = time.monotonic()
            if self._pause_event.is_set():
                next_t = loop_t + interval
                time.sleep(0.05)
                continue
            try:
                raw_frame, new_region = self._grab_once(s, cfg, last_region, hwnd)
                frame = (self._fit_frame(raw_frame, new_region["width"], new_region["height"], exp_w, exp_h)
                         if raw_frame is not None else None)
            except Exception:
                frame, new_region = None, last_region
            if frame is not None:
                last_frame = frame
                last_region = new_region
            elif last_frame is not None:
                frame = last_frame
            if frame is not None:
                try:
                    proc.stdin.write(frame)
                except (BrokenPipeError, OSError):
                    return
            if proc.poll() is not None:
                return
            next_t += interval
            now = time.monotonic()
            delay = next_t - now
            if delay > 0:
                time.sleep(delay)
            elif delay < -interval * 4:
                next_t = now

    def _on_started(self, path):
        if not self._session_active:
            return
        self._current_file = path
        self._record_started_at = time.time()
        self._reset_paused()
        self._set_state(STATE_RECORDING)
        self._timer.start()
        if self._hide_overlay and self._overlay is not None:
            try:
                self._overlay.set_capture_hidden(True)
            except Exception:
                pass
        self.currentFileChanged.emit(path)

    def _on_failed(self, msg, path):
        if not self._session_active:
            return
        self._session_active = False
        cancelled = msg == "已取消"
        self._timer.stop()
        self._reset_paused()
        self._record_started_at = None
        self._stopping = False
        self._set_state(STATE_CONNECTED)
        if self._hide_overlay and self._overlay is not None:
            try:
                self._overlay.set_capture_hidden(False)
            except Exception:
                pass
        if path and os.path.isfile(path) and (cancelled or os.path.getsize(path) < 1024):
            try:
                os.remove(path)
            except OSError:
                pass
        if cancelled:
            return
        if path and os.path.isfile(path):
            try:
                if os.path.getsize(path) < 1024:
                    os.remove(path)
            except OSError:
                pass
        self.startFailed.emit(msg)
        self.message.emit(f"内置录屏失败：{msg or '编码器未能启动（可尝试切换编码器预设）'}")

    def _on_stopped(self, path, err):
        if not self._session_active:
            return
        self._session_active = False
        self._timer.stop()
        self._reset_paused()
        self._record_started_at = None
        self._stopping = False
        if self._hide_overlay and self._overlay is not None:
            try:
                self._overlay.set_capture_hidden(False)
            except Exception:
                pass
        self._set_state(STATE_CONNECTED)
        valid = bool(path and os.path.isfile(path) and os.path.getsize(path) > 0)
        if valid:
            self.recordStopped.emit(path)
        else:
            self.startFailed.emit(err or "录制未生成有效文件")
            self.message.emit(f"录制结束但未生成有效视频。{err[:200] if err else ''}")
