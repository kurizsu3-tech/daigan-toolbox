"""错误日志：打包成无控制台程序后看不到 stderr，出错的堆栈写到这里。"""
import os
import time
import traceback

from .constants import DATA_DIR

LOG_FILE = os.path.join(DATA_DIR, "app.log")
MAX_BYTES = 512 * 1024


def log_error(text):
    try:
        os.makedirs(DATA_DIR, exist_ok=True)
        if os.path.exists(LOG_FILE) and os.path.getsize(LOG_FILE) > MAX_BYTES:
            os.replace(LOG_FILE, LOG_FILE + ".1")
        with open(LOG_FILE, "a", encoding="utf-8") as f:
            f.write(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] {text}\n")
    except Exception:
        pass


def install_excepthook():
    def hook(exc_type, exc, tb):
        if exc is None:  # PySide6 在非 Qt 线程发的信号落到主线程时会用 None 调一次，不是真错误
            return
        log_error("".join(traceback.format_exception(exc_type, exc, tb)))
    import sys
    sys.excepthook = hook
