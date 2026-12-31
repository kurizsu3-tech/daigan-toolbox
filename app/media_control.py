"""网页视频全局热键后端：通过 Windows GSMTC 控制浏览器媒体会话，方向键兜底。"""
import base64
import ctypes
import ctypes.wintypes as wt
import json
import os
import queue
import re
import subprocess
import threading
import time

from PySide6.QtCore import QObject, Signal

CREATE_NO_WINDOW = 0x08000000

_PS_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
try { [Console]::InputEncoding = New-Object System.Text.UTF8Encoding($false) } catch {}
try { [Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false) } catch {}

Add-Type -AssemblyName System.Runtime.WindowsRuntime | Out-Null
[Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager, Windows.Media.Control, ContentType=WindowsRuntime] | Out-Null
$asTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object { $_.Name -eq 'AsTask' -and $_.IsGenericMethod -and $_.GetParameters().Count -eq 1 })[0]

function Await($op, $type) {
    $t = $asTaskGeneric.MakeGenericMethod($type).Invoke($null, @($op))
    if (-not $t.Wait(3000) -or $t.Status -ne [System.Threading.Tasks.TaskStatus]::RanToCompletion) {
        throw "媒体会话请求超时"
    }
    return $t.Result
}

function Get-StateText($s) {
    try {
        $st = "$($s.PlaybackInfo.PlaybackStatus)"
        if ($st -eq 'Playing') { return 'playing' }
        if ($st -eq 'Paused') { return 'paused' }
    } catch {}
    return 'other'
}

function Get-AppId($s) {
    try { return [string]$s.SourceAppUserModelId } catch { return '' }
}

function Get-Position($s) {
    try { return [double]$s.TimelineProperties.Position.TotalSeconds } catch { return 0.0 }
}

function Select-Session($mgr, $appFilter) {
    if ($appFilter) {
        foreach ($s in $mgr.GetSessions()) {
            try {
                $id = Get-AppId $s
                if ($id -and $id.IndexOf($appFilter, [System.StringComparison]::OrdinalIgnoreCase) -ge 0) {
                    return $s
                }
            } catch {}
        }
        return $null
    }
    try {
        $cur = $mgr.GetCurrentSession()
        if ($null -ne $cur) {
            $null = Get-AppId $cur
            return $cur
        }
    } catch {}
    $first = $null
    foreach ($s in $mgr.GetSessions()) {
        if ($null -eq $first) { $first = $s }
        try {
            $st = "$($s.PlaybackInfo.PlaybackStatus)"
            if ($st -eq 'Playing' -or $st -eq 'Paused') { return $s }
        } catch {}
    }
    return $first
}

function Send-Resp($obj) {
    [Console]::Out.WriteLine((ConvertTo-Json -InputObject $obj -Compress -Depth 5))
    [Console]::Out.Flush()
}

$mgrType = [Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager]
$mgr = Await ($mgrType::RequestAsync()) $mgrType

while ($true) {
    $line = [Console]::In.ReadLine()
    if ($null -eq $line) { break }
    if ([string]::IsNullOrWhiteSpace($line)) { continue }
    try {
        $req = $line | ConvertFrom-Json
        $cmd = [string]$req.cmd
        $appFilter = [string]$req.app
        if ($cmd -eq 'list') {
            $items = @()
            foreach ($s in $mgr.GetSessions()) {
                try {
                    $items += @{ app = (Get-AppId $s); status = (Get-StateText $s) }
                } catch {}
            }
            Send-Resp @{ ok = $true; action = 'list'; state = 'other'; app = ''; position = 0.0; text = ''; sessions = $items }
            continue
        }

        $s = Select-Session $mgr $appFilter
        if ($null -eq $s) {
            Send-Resp @{ ok = $false; code = 'NO_SESSION'; error = '没有找到可用的媒体会话' }
            continue
        }

        try {
            $appId = Get-AppId $s
            if ($cmd -eq 'toggle') {
                $before = Get-StateText $s
                $okT = Await ($s.TryTogglePlayPauseAsync()) ([bool])
                $after = Get-StateText $s
                if (-not $okT) {
                    if ($before -eq 'playing') {
                        $null = Await ($s.TryPauseAsync()) ([bool])
                        $after = 'paused'
                    } else {
                        $null = Await ($s.TryPlayAsync()) ([bool])
                        $after = 'playing'
                    }
                } elseif ($after -eq $before -and ($before -eq 'playing' -or $before -eq 'paused')) {
                    $after = $(if ($before -eq 'playing') { 'paused' } else { 'playing' })
                }
                $text = $(if ($after -eq 'playing') { '视频：播放' } elseif ($after -eq 'paused') { '视频：暂停' } else { '已切换播放/暂停' })
                Send-Resp @{ ok = $true; action = 'toggle'; state = $after; app = $appId; position = (Get-Position $s); text = $text }
            }
            elseif ($cmd -eq 'play') {
                if ((Get-StateText $s) -ne 'playing') { $null = Await ($s.TryPlayAsync()) ([bool]) }
                Send-Resp @{ ok = $true; action = 'play'; state = 'playing'; app = $appId; position = (Get-Position $s); text = '视频：播放' }
            }
            elseif ($cmd -eq 'pause') {
                if ((Get-StateText $s) -ne 'paused') { $null = Await ($s.TryPauseAsync()) ([bool]) }
                Send-Resp @{ ok = $true; action = 'pause'; state = 'paused'; app = $appId; position = (Get-Position $s); text = '视频：暂停' }
            }
            elseif ($cmd -eq 'seek') {
                $seconds = [double]$req.seconds
                $tl = $s.TimelineProperties
                $startSec = 0.0
                $endSec = 0.0
                try { $startSec = [double]$tl.StartTime.TotalSeconds } catch {}
                try { $endSec = [double]$tl.EndTime.TotalSeconds } catch {}
                if ($startSec -lt 0) { $startSec = 0.0 }
                $pos = (Get-Position $s) + $seconds
                if ($pos -lt $startSec) { $pos = $startSec }
                if ($endSec -gt 0 -and $pos -gt $endSec) { $pos = $endSec }
                $ticks = [long]($pos * 10000000)
                $okSeek = Await ($s.TryChangePlaybackPositionAsync($ticks)) ([bool])
                if (-not $okSeek) {
                    Send-Resp @{ ok = $false; code = 'SEEK_UNSUPPORTED'; app = $appId; error = '当前网页不支持直接跳转进度' }
                } else {
                    Send-Resp @{ ok = $true; action = 'seek'; state = (Get-StateText $s); app = $appId; position = $pos; text = '' }
                }
            }
            else {
                Send-Resp @{ ok = $false; code = 'ERR'; error = "未知命令: $cmd" }
            }
        } catch {
            Send-Resp @{ ok = $false; code = 'ERR'; app = (Get-AppId $s); error = "网页视频控制失败：$($_.Exception.Message)" }
        }
    } catch {
        Send-Resp @{ ok = $false; code = 'ERR'; error = "请求处理失败：$($_.Exception.Message)" }
    }
}
"""


def _encode_script(script: str) -> str:
    return base64.b64encode(script.encode("utf-16-le")).decode("ascii")


class PowerShellMediaWorker:
    """常驻后台 PowerShell 进程，stdin/stdout 按行收发 JSON。"""

    def __init__(self):
        self._proc = None
        self._queue = None
        self._reader = None
        self._lock = threading.Lock()

    def _start(self):
        cmd = [
            "powershell.exe", "-NoLogo", "-NoProfile", "-NonInteractive",
            "-ExecutionPolicy", "Bypass", "-EncodedCommand", _encode_script(_PS_SCRIPT),
        ]
        proc = subprocess.Popen(
            cmd,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
            creationflags=CREATE_NO_WINDOW,
        )
        q = queue.Queue()
        proc_ref = proc

        def _read_loop():
            try:
                for raw in proc_ref.stdout:
                    q.put(raw.rstrip("\r\n").lstrip("\ufeff"))
            except Exception:
                pass
            finally:
                q.put(None)

        reader = threading.Thread(target=_read_loop, daemon=True)
        reader.start()
        self._proc = proc
        self._queue = q
        self._reader = reader

    def _close_locked(self):
        proc, self._proc = self._proc, None
        self._queue = None
        self._reader = None
        if proc is None:
            return
        try:
            if proc.stdin:
                proc.stdin.close()
        except Exception:
            pass
        try:
            proc.wait(timeout=2.0)
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass
            try:
                proc.wait(timeout=2.0)
            except Exception:
                pass
        try:
            if proc.stdout:
                proc.stdout.close()
        except Exception:
            pass

    def request(self, payload: dict, timeout: float = 3.5) -> dict:
        with self._lock:
            last_error = "媒体控制服务无响应"
            for _ in range(2):
                if self._proc is None or self._proc.poll() is not None:
                    self._close_locked()
                    try:
                        self._start()
                    except Exception as exc:
                        last_error = f"启动媒体服务失败：{exc}"
                        self._close_locked()
                        continue
                deadline = time.monotonic() + timeout
                try:
                    self._proc.stdin.write(json.dumps(payload, ensure_ascii=False) + "\n")
                    self._proc.stdin.flush()
                    while True:
                        remaining = deadline - time.monotonic()
                        if remaining <= 0:
                            raise queue.Empty
                        line = self._queue.get(timeout=remaining)
                        if line is None:
                            raise ConnectionError("PowerShell 进程已退出")
                        if not line.strip():
                            continue
                        data = json.loads(line)
                        if isinstance(data, dict):
                            return data
                        raise ValueError("响应不是 JSON 对象")
                except Exception as exc:
                    last_error = f"媒体服务通信异常：{exc}"
                    self._close_locked()
            return {"ok": False, "code": "ERR", "error": last_error}

    def close(self):
        with self._lock:
            self._close_locked()


def _fmt_seconds(seconds: float) -> str:
    value = float(seconds)
    return str(int(value)) if value.is_integer() else f"{value:.1f}"


def _fmt_mmss(seconds: float) -> str:
    total = max(0, int(seconds))
    m, s = divmod(total, 60)
    h, m = divmod(m, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"


class MediaController(QObject):
    feedback = Signal(str, str)

    def __init__(self, parent=None, worker_factory=None):
        super().__init__(parent)
        self._worker_factory = worker_factory or PowerShellMediaWorker
        self._worker = None
        self._queue = queue.Queue()
        self._thread = None
        self._state_lock = threading.Lock()
        self._shutdown = False

    def _ensure_thread(self):
        with self._state_lock:
            if self._shutdown:
                self._shutdown = False
            if self._worker is None:
                self._worker = self._worker_factory()
            if self._thread is None or not self._thread.is_alive():
                self._thread = threading.Thread(target=self._run_loop, daemon=True)
                self._thread.start()

    def control(self, action: str, seek_seconds: float = 10.0, target_app: str = "",
                toast_enabled: bool = True, keyboard_fallback: bool = True):
        if action in ("back", "forward"):
            seconds = -abs(float(seek_seconds)) if action == "back" else abs(float(seek_seconds))
            item = {
                "kind": "seek",
                "action": action,
                "seconds": seconds,
                "target_app": target_app,
                "toast_enabled": toast_enabled,
                "keyboard_fallback": keyboard_fallback,
            }
            self._ensure_thread()
            with self._queue.mutex:
                if self._queue.queue and self._queue.queue[-1].get("kind") == "seek":
                    prev = self._queue.queue[-1]
                    prev["seconds"] += seconds
                    prev["action"] = "back" if prev["seconds"] < 0 else "forward"
                    return
                self._queue.queue.append(item)
                self._queue.unfinished_tasks += 1
                self._queue.not_empty.notify()
                self._queue.not_full.notify()
            return
        if action not in ("toggle", "play", "pause"):
            raise ValueError(f"不支持的动作: {action}")
        self._ensure_thread()
        self._queue.put({
            "kind": action,
            "action": action,
            "target_app": target_app,
            "toast_enabled": toast_enabled,
            "keyboard_fallback": keyboard_fallback,
        })

    def _run_loop(self):
        while True:
            item = self._queue.get()
            if item is None:
                self._queue.task_done()
                break
            try:
                self._handle_item(item)
            except Exception as exc:
                self.feedback.emit("error", f"网页视频控制异常：{exc}")
            finally:
                self._queue.task_done()

    def _handle_item(self, item):
        action = item["action"]
        target_app = item["target_app"]
        if item["kind"] == "seek":
            payload = {"cmd": "seek", "seconds": float(item["seconds"]), "app": target_app}
        else:
            payload = {"cmd": action, "seconds": 0.0, "app": target_app}

        worker = self._worker
        resp = worker.request(payload) if worker is not None else {"ok": False, "code": "ERR", "error": "媒体服务未启动"}
        if not isinstance(resp, dict):
            resp = {"ok": False, "code": "ERR", "error": "媒体服务响应无效"}

        if resp.get("ok"):
            if not item["toast_enabled"]:
                return
            if item["kind"] == "seek":
                secs = item["seconds"]
                label = f"视频倒退 {_fmt_seconds(abs(secs))} 秒" if secs < 0 else f"视频前进 {_fmt_seconds(abs(secs))} 秒"
                pos = resp.get("position")
                if isinstance(pos, (int, float)):
                    label += f" → {_fmt_mmss(pos)}"
            else:
                state = resp.get("state")
                if state == "playing":
                    label = "视频：播放"
                elif state == "paused":
                    label = "视频：暂停"
                else:
                    label = resp.get("text") or ("视频：已切换播放/暂停" if action == "toggle" else
                                                 ("视频：播放" if action == "play" else "视频：暂停"))
            self.feedback.emit("info", label)
            return

        code = resp.get("code")
        error = resp.get("error") or "网页视频控制失败"
        if code == "NO_SESSION":
            self.feedback.emit("warn", "没找到网页视频会话，请先让浏览器里的视频播放一下")
        elif code == "SEEK_UNSUPPORTED":
            seconds = item["seconds"] if item["kind"] == "seek" else 0.0
            app_str = resp.get("app") or target_app or ""
            if item["keyboard_fallback"] and self._keyboard_seek(app_str, seconds):
                self.feedback.emit("info", "已用方向键微调网页视频进度")
            else:
                self.feedback.emit("warn", error)
        else:
            self.feedback.emit("warn", error)

    def _keyboard_seek(self, app_str, seconds):
        if os.name != "nt":
            return False
        m = re.search(r"([\w.\-]+\.exe)", str(app_str or ""), re.IGNORECASE)
        if not m:
            return False
        exe_name = m.group(1).lower()

        user32 = ctypes.WinDLL("user32", use_last_error=True)
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

        hwnds = []
        WNDENUMPROC = ctypes.WINFUNCTYPE(ctypes.c_bool, wt.HWND, wt.LPARAM)

        @WNDENUMPROC
        def _enum_cb(hwnd, lparam):
            if not user32.IsWindowVisible(hwnd):
                return True
            pid = wt.DWORD(0)
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            if not pid.value:
                return True
            h_proc = kernel32.OpenProcess(0x1000, False, pid.value)
            if not h_proc:
                return True
            try:
                buf = ctypes.create_unicode_buffer(512)
                size = wt.DWORD(512)
                if kernel32.QueryFullProcessImageNameW(h_proc, 0, buf, ctypes.byref(size)):
                    if os.path.basename(buf.value).lower() == exe_name:
                        hwnds.append(hwnd)
            finally:
                kernel32.CloseHandle(h_proc)
            return True

        user32.EnumWindows(_enum_cb, 0)
        if not hwnds:
            return False

        hwnd = hwnds[0]
        prev_fg = user32.GetForegroundWindow()
        count = max(1, min(60, round(abs(float(seconds)) / 5)))
        vk = 0x25 if seconds < 0 else 0x27
        try:
            if prev_fg != hwnd:
                user32.keybd_event(0x12, 0, 0, 0)
                user32.keybd_event(0x12, 0, 2, 0)
                user32.SetForegroundWindow(hwnd)
                time.sleep(0.06)
            for _ in range(count):
                user32.keybd_event(vk, 0, 0, 0)
                user32.keybd_event(vk, 0, 2, 0)
                time.sleep(0.025)
            return True
        finally:
            if prev_fg and prev_fg != hwnd and user32.IsWindow(prev_fg):
                user32.SetForegroundWindow(prev_fg)

    def shutdown(self):
        with self._state_lock:
            self._shutdown = True
            thread = self._thread
            worker = self._worker
            self._thread = None
            self._worker = None
        if thread is not None and thread.is_alive():
            self._queue.put(None)
            thread.join(timeout=1.5)
        if worker is not None:
            try:
                worker.close()
            except Exception:
                pass

    def close(self):
        self.shutdown()

    def __del__(self):
        try:
            self.shutdown()
        except Exception:
            pass
