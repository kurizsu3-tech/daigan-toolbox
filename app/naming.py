"""文件与文件夹命名（纯函数，不依赖 Qt）。"""
import datetime as dt
import os
import re

INVALID = re.compile(r'[\\/:*?"<>|\x00-\x1f]')


def sanitize(name, maxlen=40):
    name = INVALID.sub("_", name or "").strip(" .")
    return name[:maxlen].strip(" ._") or "未命名"


def task_start(task):
    if task.get("segments"):
        return dt.datetime.fromisoformat(task["segments"][0][0])
    return dt.datetime.fromisoformat(task["created_at"])


def day_folder(root, day_str):
    """每天的根目录：<截图根目录>/<YYYY-MM-DD>。"""
    return os.path.join(root, day_str)


def task_folder(root, task):
    """<根目录>/<日期>/<开始HHMM>_<客户>_<游戏>-<内容>/"""
    t = task_start(task)
    name = f"{t:%H%M}_{sanitize(task['name'], 16)}_{sanitize(task['game'], 16)}-{sanitize(task['content'], 24)}"
    return os.path.join(day_folder(root, task["date"]), name)


def shot_filename(kind, label, when=None):
    """'首图_14-32-05.png'；有自定义标签时 '尾图_探索度_15-08-41.png'"""
    when = when or dt.datetime.now()
    parts = [kind] + ([sanitize(label, 20)] if label else []) + [f"{when:%H-%M-%S}"]
    return "_".join(parts) + ".png"


def record_filename(path, when=None):
    """录像归档名：'录屏_14-32-05.mkv'，保留原扩展名。"""
    when = when or dt.datetime.now()
    ext = os.path.splitext(path or "")[1] or ".mkv"
    return f"录屏_{when:%H-%M-%S}{ext}"


def default_label(kind, when=None):
    """合并长图上的默认标签：'首图 14:32'"""
    when = when or dt.datetime.now()
    return f"{kind} {when:%H:%M}"
