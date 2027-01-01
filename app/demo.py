"""演示数据：生成一整套假客户、今日 / 未来 / 历史计划、历史任务、示例截图和假录像。
只用于测试与演示，不联网。install_demo 会先备份现有数据文件，restore_demo_backup 可以还原。
"""
import copy
import datetime as dt
import json
import os
import shutil
import struct
import tempfile

from PySide6.QtCore import QPointF, QRect, QRectF, Qt
from PySide6.QtGui import (QColor, QFont, QFontDatabase, QImage, QLinearGradient, QPainter, QPen, QPolygonF)

from . import capture, naming, scheduler as S
from .constants import DATA_FILE, KIND_FIRST, KIND_LAST, KIND_MID
from .models import new_customer, new_plan_item, new_schedule, new_task, now_iso

BACKUP_DIRNAME = "backups"
BACKUP_NAME = "before-demo.json"
MARKER_SUFFIX = ".demo_state.json"
_FONT_FAMILY = None


def _demo_font_family():
    """显式注册 Windows 自带微软雅黑，用于演示截图与合并图的正常中文排版。"""
    global _FONT_FAMILY
    if _FONT_FAMILY:
        return _FONT_FAMILY
    windir = os.environ.get("WINDIR") or r"C:\Windows"
    for name in ("msyh.ttc", "msyh.ttf", "Deng.ttf", "simhei.ttf"):
        path = os.path.join(windir, "Fonts", name)
        if not os.path.isfile(path):
            continue
        fid = QFontDatabase.addApplicationFont(path)
        fams = QFontDatabase.applicationFontFamilies(fid) if fid >= 0 else []
        for preferred in ("Microsoft YaHei UI", "Microsoft YaHei", "DengXian", "SimHei"):
            if preferred in fams:
                _FONT_FAMILY = preferred
                break
        if not _FONT_FAMILY and fams:
            _FONT_FAMILY = fams[0]
        if _FONT_FAMILY:
            return _FONT_FAMILY
    _FONT_FAMILY = "Microsoft YaHei UI"
    return _FONT_FAMILY


# ---------------------------------------------------------------- 安装 / 备份 / 恢复
def default_root_for(data_file):
    """演示截图文件夹：跟数据文件放在一起，不碰用户真实的截图目录。"""
    return os.path.join(os.path.dirname(os.path.abspath(data_file)), "demo", "代肝截图")


def _marker_path(data_file):
    return os.path.abspath(data_file) + MARKER_SUFFIX


def _read_json(path):
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except Exception:
        return None
    return data if isinstance(data, dict) else None


def _write_json(path, data):
    folder = os.path.dirname(os.path.abspath(path))
    os.makedirs(folder, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix="data-", suffix=".json", dir=folder)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=1)
        os.replace(tmp, path)
    except Exception:
        if os.path.exists(tmp):
            os.remove(tmp)
        raise


def demo_backup_info(data_file=None):
    """载入演示数据时留下的备份信息；没有（当前不是演示状态）返回 None。"""
    return _read_json(_marker_path(data_file or DATA_FILE))


def is_demo_data(data):
    return bool(((data or {}).get("settings") or {}).get("demo_mode"))


def install_demo(data_file=None, root_dir=None, today=None, keep_settings=True):
    """把演示数据装到 data_file（默认程序真实数据文件）。
    - 当前不是演示状态：先把原数据备份到 <数据目录>/backups/before-demo.json，并写标记
    - 已经处于演示状态：不覆盖最初那份备份
    - 保留原来的设置 / 热键，只把截图保存路径临时改到演示文件夹
    返回 {"data_file","root_dir","backup","had_data","installed_at"}。"""
    data_file = os.path.abspath(data_file or DATA_FILE)
    root_dir = os.path.abspath(root_dir) if root_dir else default_root_for(data_file)
    os.makedirs(os.path.dirname(data_file), exist_ok=True)
    marker = _marker_path(data_file)
    existing = _read_json(data_file) if os.path.isfile(data_file) else None
    already_demo = bool(is_demo_data(existing)) and os.path.isfile(marker)
    if is_demo_data(existing) and not os.path.isfile(marker):
        # 标记被误删了：不要拿演示数据去覆盖最初那份真实数据的备份
        backup = os.path.join(os.path.dirname(data_file), BACKUP_DIRNAME, BACKUP_NAME)
        info = {"had_data": os.path.isfile(backup), "backup": backup if os.path.isfile(backup) else None,
                "installed_at": now_iso()}
        _write_json(marker, info)
        already_demo = True
    if not already_demo:
        info = demo_backup_info(data_file) if is_demo_data(existing) else None
        if info is None:
            backup = os.path.join(os.path.dirname(data_file), BACKUP_DIRNAME, BACKUP_NAME)
            had_file = os.path.isfile(data_file)
            if had_file:
                os.makedirs(os.path.dirname(backup), exist_ok=True)
                shutil.copyfile(data_file, backup)
            info = {"had_data": had_file, "backup": backup if had_file else None,
                    "installed_at": now_iso()}
            _write_json(marker, info)
    else:
        info = demo_backup_info(data_file)
    data = build_demo(root_dir, today)
    if keep_settings and existing and isinstance(existing.get("settings"), dict):
        settings = copy.deepcopy(existing["settings"])
        settings["root_path"] = root_dir
        settings["demo_mode"] = True
        data["settings"] = settings
    else:
        data["settings"]["root_path"] = root_dir
        data["settings"]["demo_mode"] = True
    _write_json(data_file, data)
    return {"data_file": data_file, "root_dir": root_dir, "backup": info.get("backup"),
            "had_data": bool(info.get("had_data")), "installed_at": info.get("installed_at") or now_iso()}


def restore_demo_backup(data_file=None):
    """还原载入演示数据前的数据文件。成功返回 True。"""
    data_file = os.path.abspath(data_file or DATA_FILE)
    info = demo_backup_info(data_file)
    if not info:
        return False
    backup = info.get("backup")
    if backup and os.path.isfile(backup):
        os.makedirs(os.path.dirname(data_file), exist_ok=True)
        shutil.copyfile(backup, data_file)
    elif not info.get("had_data"):
        if os.path.isfile(data_file):
            os.remove(data_file)
    else:
        return False                               # 备份文件丢了：保留标记，不误删演示数据之外的东西
    marker = _marker_path(data_file)
    if os.path.isfile(marker):
        os.remove(marker)
    return True


# ---------------------------------------------------------------- 假数据
def _customer(data, order, name, game, content, schedule, est, price="", contact="", note="",
              icon="", enabled=True, account=""):
    c = new_customer(name, game, content, schedule, est, price, contact, account, note, icon)
    c["order"] = order
    c["enabled"] = enabled
    base = dt.datetime.now().replace(hour=9, minute=0, second=0, microsecond=0)
    c["created_at"] = (base - dt.timedelta(days=45 - order)).isoformat()
    data["customers"].append(c)
    return c


def _standard_shots(item, minutes):
    mid = max(4, minutes // 2)
    return [
        (KIND_FIRST, "", 1, "#1d4ed8", f"{item['name']} · {item['game']} 上号"),
        (KIND_FIRST, "活动页面", 3, "#2563eb", f"{item['content']} · 开始"),
        (KIND_MID, "进度", mid, "#0f766e", "过程中间进度"),
        (KIND_LAST, "探索度", max(5, minutes - 2), "#b45309", "完成后的探索度"),
        (KIND_LAST, "", max(6, minutes - 1), "#7c2d12", "收尾截图"),
    ]


def _make_task(data, day, item, start, end, root_dir, status="done", note="",
               shots=None, video=False, video_title=""):
    task = new_task(day.isoformat(), item)
    task["status"] = status
    task["created_at"] = start.isoformat()
    task["segments"] = [[start.isoformat(), end.isoformat() if end else None]]
    task["note"] = note
    task["folder"] = naming.task_folder(root_dir, task)
    os.makedirs(task["folder"], exist_ok=True)
    item["task_id"] = task["id"]
    item["status"] = status
    for kind, label, offset, accent, detail in shots or []:
        when = start + dt.timedelta(minutes=offset)
        path = os.path.join(task["folder"], naming.shot_filename(kind, label, when))
        _draw_demo_image(path, kind, detail, when, accent)
        task["shots"].append({"kind": kind, "label": label, "time": when.isoformat(), "path": path})
    for kind, key in ((KIND_FIRST, "merged_first"), (KIND_LAST, "merged_last")):
        group = [s for s in task["shots"] if s["kind"] == kind]
        if not group:
            continue
        labels = [s["label"] or naming.default_label(kind, dt.datetime.fromisoformat(s["time"])) for s in group]
        out = os.path.join(task["folder"], f"合并_{kind}.png")
        path = capture.merge_images([s["path"] for s in group], labels, out, font_family=_demo_font_family())
        if path:
            task[key] = path
    if video:
        when = start + dt.timedelta(seconds=75)
        rec = os.path.join(task["folder"], naming.record_filename("demo.avi", when))
        _write_demo_avi(rec, video_title or f"{item['name']} · {item['content']}")
        task["record_path"] = rec
        task["record_started_by_tool"] = True
    data["tasks"].append(task)
    return task


def build_demo(root_dir, today=None):
    """生成演示数据集，并在 root_dir 下写好假截图 / 合并图 / 假录像。返回可直接写入 data.json 的 dict。"""
    today = today or dt.date.today()
    root_dir = os.path.abspath(root_dir)
    os.makedirs(root_dir, exist_ok=True)
    _demo_font_family()
    data = {"version": 1, "customers": [], "plans": {}, "tasks": [],
            "settings": {"root_path": root_dir, "demo_mode": True}, "current": None}

    weekly = sorted({today.isoweekday(), (today + dt.timedelta(days=3)).isoweekday()})
    c1 = _customer(data, 0, "小A", "终末地", "日常+体力+委托",
                   new_schedule("daily", expire_date=(today + dt.timedelta(days=2)).isoformat()),
                   40, "120/月", "微信 xiaoA", "老客户，晚上 10 点前完成", "calendar", account="官服 · 扫码登录")
    c2 = _customer(data, 1, "老王", "鸣潮", "日常 + 周本",
                   new_schedule("weekly", weekdays=weekly), 35, "80/月", "QQ 123456",
                   "周本记得打满", "trident_emblem")
    c3 = _customer(data, 2, "柠檬", "绝区零", "日常+录像店",
                   new_schedule("interval", interval_days=2, start_date=today.isoformat()),
                   25, "60/月", "微信 lemon", "隔天一次，记得录商店", "video_camera")
    c4 = _customer(data, 3, "阿萱", "崩坏：星穹铁道", "日常+体力+模拟宇宙",
                   new_schedule("daily"), 50, "150/月", "QQ 223344",
                   "周四要多做周本", "crystal_ball", account="官服 · 验证码登录")
    _customer(data, 4, "小纯", "原神", "深渊满星",
              new_schedule("dates", dates=[(today + dt.timedelta(days=3)).isoformat(),
                                           (today + dt.timedelta(days=10)).isoformat()]),
              90, "单次 50", "微信 xiaochun", "只打深渊，不用日常", "crescent_moon")
    _customer(data, 5, "老陈", "原神", "周年代肝",
              new_schedule("daily"), 20, "100/月", "电话 138xxxx", "示例：已停用客户不会进计划",
              "crown", enabled=False)

    # ---- 今天：4 个日常 + 2 个临时，覆盖 已完成 / 跳过 / 进行中（暂停） / 待办 四种状态 ----
    plan = S.generate_day(data, today)
    plan["initialized"] = True
    S.sync_daily_items(data, today)
    for name, game, content, est, icon in (("桃子", "终末地", "活动代打", 60, "party_popper"),
                                           ("飞鱼", "原神", "深渊满星", 90, "crescent_moon")):
        it = new_plan_item("temp", name, game, content, est, icon=icon)
        it["root_id"] = it["id"]
        plan["items"].append(it)
    daily = {it.get("source_id"): it for it in plan["items"] if it["type"] == "daily"}

    def at(hour, minute):
        return dt.datetime.combine(today, dt.time(hour, minute))

    _make_task(data, today, daily[c1["id"]], at(9, 10), at(9, 52), root_dir, note="老板说今天不刷周本",
               shots=[(KIND_FIRST, "", 1, "#1d4ed8", "上号后的任务列表"),
                      (KIND_FIRST, "活动页面", 3, "#2563eb", "活动页面 / 每日委托"),
                      (KIND_MID, "周本", 20, "#0f766e", "周本进行中"),
                      (KIND_MID, "探索度", 30, "#0e7490", "探索进度"),
                      (KIND_LAST, "探索度", 40, "#b45309", "完成后的探索度"),
                      (KIND_LAST, "", 41, "#7c2d12", "收尾截图")],
               video=True, video_title="小A 今日代肝")
    _make_task(data, today, daily[c2["id"]], at(10, 0), at(10, 36), root_dir, note="周本已打满",
               shots=[(KIND_FIRST, "", 1, "#1d4ed8", "上号后的任务列表"),
                      (KIND_LAST, "贵重道具", 34, "#b45309", "贵重道具截图"),
                      (KIND_LAST, "", 35, "#7c2d12", "收尾截图")])
    daily[c3["id"]]["status"] = "skip"
    _make_task(data, today, daily[c4["id"]], at(10, 45), at(11, 12), root_dir, status="inprogress",
               note="老板说中午要检查进度",
               shots=[(KIND_FIRST, "", 1, "#1d4ed8", "上号后的任务列表"),
                      (KIND_MID, "模拟宇宙", 14, "#0f766e", "模拟宇宙进度")])

    # ---- 未来：只放一个临时任务，日常项由日历按总表实时推算 ----
    future = today + dt.timedelta(days=2)
    fp = S.generate_day(data, future)
    fp["initialized"] = True
    fit = new_plan_item("temp", "小鹿", "原神", "周末活动代打", 45, icon="party_popper")
    fit["root_id"] = fit["id"]
    fp["items"].append(fit)

    # ---- 历史：前 3 天，每天都有完成的任务（带动手截图 / 合并图 / 录像） ----
    for back in (1, 2, 3):
        day = today - dt.timedelta(days=back)
        hp = S.generate_day(data, day)
        hp["initialized"] = True
        S.sync_daily_items(data, day)
        for idx, it in enumerate(hp["items"]):
            start = dt.datetime.combine(day, dt.time(9, 0)) + dt.timedelta(minutes=idx * 55)
            minutes = 28 + idx * 3
            end = start + dt.timedelta(minutes=minutes)
            if back == 1:
                _make_task(data, day, it, start, end, root_dir, note="演示：前一天的历史记录",
                           shots=_standard_shots(it, minutes) if idx < 2 else [], video=(idx == 0),
                           video_title=f"{it['name']} 历史录像")
            elif back == 2:
                if idx == 0:
                    _make_task(data, day, it, start, end, root_dir, note="演示：两天前的历史记录",
                               shots=_standard_shots(it, minutes))
                elif idx == 1:
                    it["status"] = "todo"
                else:
                    it["status"] = "skip"
            else:
                if idx < 2:
                    _make_task(data, day, it, start, end, root_dir, note="演示：三天前的历史记录",
                               shots=_standard_shots(it, minutes) if idx == 0 else [])
                else:
                    it["status"] = "skip"
    data["current"] = None
    return data


# ---------------------------------------------------------------- 假截图 / 假录像
def _draw_demo_image(path, kind, detail, when, accent="#1d4ed8"):
    """画一张 720x405 的“游戏截图”占位图（带标题 / 时间 / 标签），供合并长图和预览演示。"""
    width, height = 720, 405
    family = _demo_font_family()
    img = QImage(width, height, QImage.Format.Format_RGB32)
    base = QColor(accent)
    grad = QLinearGradient(0, 0, width, height)
    grad.setColorAt(0, base.lighter(125))
    grad.setColorAt(0.55, base.darker(160))
    grad.setColorAt(1, QColor("#0f1418"))
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.fillRect(img.rect(), grad)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(255, 255, 255, 22))
    p.drawEllipse(QRectF(455, -85, 380, 380))
    p.drawEllipse(QRectF(-90, 255, 280, 280))
    p.setBrush(QColor(255, 222, 0, 200))
    p.drawPolygon(QPolygonF([QPointF(560, 330), QPointF(700, 300), QPointF(700, 370), QPointF(590, 385)]))
    p.setPen(Qt.PenStyle.NoPen)
    for gy in range(70, 390, 22):
        for gx in range(30, 700, 22):
            p.setBrush(QColor(255, 255, 255, 18))
            p.drawEllipse(QPointF(gx, gy), 1.2, 1.2)

    # 顶部 HUD 条
    p.fillRect(0, 0, width, 46, QColor(20, 20, 20, 220))
    p.fillRect(0, 0, 180, 46, QColor("#FFDE00"))
    f = QFont(family)
    f.setPixelSize(17)
    f.setBold(True)
    p.setFont(f)
    p.setPen(QColor("#191919"))
    p.drawText(QRect(14, 0, 160, 46), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, "DEMO 演示")
    p.setPen(QColor("#FFFFFF"))
    p.drawText(QRect(200, 0, width - 220, 46), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight,
               when.strftime("%Y-%m-%d  %H:%M:%S"))

    # 中间假 UI 面板
    p.setPen(QPen(QColor(255, 255, 255, 70), 1.5))
    p.setBrush(QColor(15, 23, 42, 150))
    p.drawRect(QRectF(50, 92, width - 100, 232))
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor("#FFDE00"))
    p.drawRect(QRectF(50, 92, 8, 232))
    p.setPen(QColor("#FFFFFF"))
    f.setPixelSize(42)
    p.setFont(f)
    p.drawText(QRect(82, 120, width - 160, 80), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
               f"演示截图 · {kind}")
    p.setPen(QColor("#E5E7EB"))
    f.setPixelSize(19)
    f.setBold(False)
    p.setFont(f)
    p.drawText(QRect(84, 208, width - 168, 44), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
               (detail or "")[:36])
    p.setPen(QColor("#FFDE00"))
    f.setPixelSize(14)
    f.setBold(True)
    p.setFont(f)
    p.drawText(QRect(84, 268, width - 168, 26), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
               "[ FAKE SCREENSHOT · 仅供测试演示 ]")

    p.setPen(QColor(255, 255, 255, 150))
    f.setPixelSize(14)
    f.setBold(False)
    p.setFont(f)
    p.drawText(QRect(50, height - 54, width - 100, 30), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
               "代肝工具箱 · 演示用假数据（不是真实游戏截图）")
    p.end()
    img.save(path, "PNG")


def _write_demo_avi(path, title="演示录像", frames=8, width=160, height=90):
    """写一个很小的未压缩 AVI（BGR24），系统播放器可以直接打开，用来演示录像归档。"""
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    family = _demo_font_family()
    row = width * 3
    pad = (-row) % 4
    frame_bytes = []
    for i in range(frames):
        img = QImage(width, height, QImage.Format.Format_RGB32)
        grad = QLinearGradient(0, 0, width, height)
        grad.setColorAt(0, QColor.fromHsv((200 + i * 18) % 360, 205, 175))
        grad.setColorAt(1, QColor("#101418"))
        p = QPainter(img)
        p.fillRect(img.rect(), grad)
        f = QFont(family)
        f.setPixelSize(10)
        f.setBold(True)
        p.setFont(f)
        p.setPen(QColor("#FFDE00"))
        p.drawText(QRect(6, 5, width - 12, 14), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                   "● DEMO REC")
        p.setPen(QColor("#FFFFFF"))
        f.setPixelSize(15)
        p.setFont(f)
        p.drawText(QRect(6, 30, width - 12, 26), Qt.AlignmentFlag.AlignCenter, "演示录像")
        p.setPen(QColor("#E5E7EB"))
        f.setPixelSize(9)
        p.setFont(f)
        p.drawText(QRect(6, height - 22, width - 12, 16), Qt.AlignmentFlag.AlignCenter,
                   f"00:0{i}  {title[:10]}")
        p.end()
        img = img.convertToFormat(QImage.Format.Format_BGR888)
        raw = bytes(img.constBits())
        stride = img.bytesPerLine()
        rows = [raw[y * stride:y * stride + row] + b"\x00" * pad for y in range(height - 1, -1, -1)]
        frame_bytes.append(b"".join(rows))

    frame_size = (row + pad) * height
    fps = 2

    def chunk(tag, payload):
        out = tag + struct.pack("<I", len(payload)) + payload
        return out + (b"\x00" if len(payload) & 1 else b"")

    def lst(tag, payload):
        return chunk(b"LIST", tag + payload)

    avih = struct.pack("<14I", 1000000 // fps, frame_size * fps, 0, 0x10, frames, 0, 1, frame_size,
                       width, height, 0, 0, 0, 0)
    strh = struct.pack("<4s4sIHHIIIIIIII4h", b"vids", b"DIB ", 0, 0, 0, 0, 1, fps, 0, frames,
                       frame_size, 0xFFFFFFFF, frame_size, 0, 0, width, height)
    strf = struct.pack("<IiiHHIIiiII", 40, width, height, 1, 24, 0, frame_size, 0, 0, 0, 0)
    hdrl = lst(b"hdrl", chunk(b"avih", avih) + lst(b"strl", chunk(b"strh", strh) + chunk(b"strf", strf)))
    movi_chunks, index, offset = b"", b"", 4
    for fb in frame_bytes:
        movi_chunks += chunk(b"00db", fb)
        index += struct.pack("<4sIII", b"00db", 0x10, offset, len(fb))
        offset += 8 + len(fb) + (len(fb) & 1)
    body = b"AVI " + hdrl + lst(b"movi", movi_chunks) + chunk(b"idx1", index)
    with open(path, "wb") as f:
        f.write(b"RIFF" + struct.pack("<I", len(body)) + body)


# ---------------------------------------------------------------- 追加到现有数据的测试组
LOCAL_DEMO_FLAG = "local_demo"


def local_demo_info(data_file=None):
    """现有数据里追加的测试组概况；没有返回 None。"""
    data = _read_json(data_file or DATA_FILE) or {}
    customers = [c for c in data.get("customers", []) if c.get(LOCAL_DEMO_FLAG)]
    tasks = [t for t in data.get("tasks", []) if t.get(LOCAL_DEMO_FLAG)]
    items = [it for p in (data.get("plans") or {}).values() for it in p.get("items", []) if it.get(LOCAL_DEMO_FLAG)]
    if not (customers or tasks or items):
        return None
    return {"customers": len(customers), "tasks": len(tasks), "items": len(items)}


def _remove_local_demo_from_data(data, root_path):
    """只删带 local_demo 标记的客户 / 任务 / 计划项，真实数据原样保留。返回删除计数。"""
    cust_ids = {c["id"] for c in data.get("customers", []) if c.get(LOCAL_DEMO_FLAG)}
    task_ids = {t["id"] for t in data.get("tasks", [])
                if t.get(LOCAL_DEMO_FLAG) or t.get("source_id") in cust_ids}
    removed_items = 0
    removed_item_ids = set()
    for plan in (data.get("plans") or {}).values():
        kept = []
        for it in plan.get("items", []):
            if (it.get(LOCAL_DEMO_FLAG) or it.get("source_id") in cust_ids
                    or (it.get("task_id") and it.get("task_id") in task_ids)):
                removed_items += 1
                removed_item_ids.add(it["id"])
                continue
            kept.append(it)
        plan["items"] = kept
        if plan.get("removed_sources"):
            plan["removed_sources"] = [s for s in plan["removed_sources"] if s not in cust_ids]
    tasks_before = len(data.get("tasks", []))
    data["tasks"] = [t for t in data.get("tasks", []) if t["id"] not in task_ids]
    cust_before = len(data.get("customers", []))
    data["customers"] = [c for c in data.get("customers", []) if c["id"] not in cust_ids]
    cur = data.get("current")
    if cur and (cur.get("item_id") in removed_item_ids or cur.get("task_id") in task_ids):
        data["current"] = None
    return {"customers": cust_before - len(data["customers"]),
            "tasks": tasks_before - len(data["tasks"]), "items": removed_items}


def _demo_root_for_data(data, data_file):
    root_path = ((data.get("settings") or {}).get("root_path")
                 or os.path.join(os.path.dirname(os.path.abspath(data_file)), "demo_shots"))
    return os.path.join(root_path, "演示数据")


def append_local_demo(data_file=None, today=None):
    """在现有 data.json 里追加一组带 [演示] 前缀的测试客户 / 临时任务 / 已完成样例（不替换真实数据）。
    追加前自动备份原数据；重复调用会先清掉上一组测试数据再追加。返回信息含 backup 路径。"""
    data_file = os.path.abspath(data_file or DATA_FILE)
    existing = _read_json(data_file) if os.path.isfile(data_file) else None
    if existing is None:
        existing = {"version": 1, "customers": [], "plans": {}, "tasks": [], "settings": {}, "current": None}
    data = existing
    data.setdefault("customers", [])
    data.setdefault("plans", {})
    data.setdefault("tasks", [])
    data.setdefault("settings", {})
    data.setdefault("current", None)
    today = today or dt.date.today()
    _demo_font_family()
    root_path = data["settings"].get("root_path") or os.path.join(os.path.dirname(data_file), "demo_shots")
    demo_root = os.path.join(root_path, "演示数据")
    os.makedirs(demo_root, exist_ok=True)

    # 重复追加：先把上一组测试数据清掉（只删带标记的）
    if local_demo_info(data_file) is not None:
        _remove_local_demo_from_data(data, root_path)

    backup = None
    if os.path.isfile(data_file):
        bdir = os.path.join(os.path.dirname(data_file), BACKUP_DIRNAME)
        os.makedirs(bdir, exist_ok=True)
        stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
        backup = os.path.join(bdir, f"before-test-data-{stamp}.json")
        n = 2
        while os.path.exists(backup):
            backup = os.path.join(bdir, f"before-test-data-{stamp}-{n}.json")
            n += 1
        shutil.copyfile(data_file, backup)

    orders = [c.get("order", 0) for c in data["customers"]]
    next_order = max(orders + [-1]) + 1
    tomorrow = (today + dt.timedelta(days=1)).isoformat()
    weekly = sorted({(today + dt.timedelta(days=2)).isoweekday(),
                     (today + dt.timedelta(days=5)).isoweekday()})
    note = "本地追加的模拟数据，可在设置页「移除追加的测试数据」删除"

    def add_customer(order, name, game, content, schedule, est, icon, enabled=True):
        c = _customer(data, order, f"[演示] {name}", game, content, schedule, est,
                      contact="演示用", note=note, icon=icon, enabled=enabled)
        c[LOCAL_DEMO_FLAG] = True
        return c

    c1 = add_customer(next_order, "小A", "原神", "日常+体力",
                      new_schedule("daily", start_date=tomorrow,
                                   expire_date=(today + dt.timedelta(days=14)).isoformat()),
                      30, "calendar")
    c2 = add_customer(next_order + 1, "老王", "鸣潮", "日常 + 周本",
                      new_schedule("weekly", weekdays=weekly, start_date=tomorrow), 35, "trident_emblem")
    c3 = add_customer(next_order + 2, "小纯", "崩坏：星穹铁道", "模拟宇宙 / 深渊",
                      new_schedule("dates", dates=[(today + dt.timedelta(days=2)).isoformat(),
                                                   (today + dt.timedelta(days=6)).isoformat()],
                                   start_date=tomorrow), 90, "crescent_moon")
    add_customer(next_order + 3, "柠檬", "绝区零", "日常+录像店",
                 new_schedule("interval", interval_days=2, start_date=tomorrow,
                              expire_date=(today + dt.timedelta(days=12)).isoformat()), 25, "video_camera")
    add_customer(next_order + 4, "已停用客户", "原神", "周年代肝",
                 new_schedule("daily", start_date=tomorrow), 20, "crown", enabled=False)

    def add_temp(day, name, game, content, est, icon):
        p = S.generate_day(data, day)
        p["initialized"] = True
        it = new_plan_item("temp", f"[演示] {name}", game, content, est, icon=icon)
        it["root_id"] = it["id"]
        it[LOCAL_DEMO_FLAG] = True
        p["items"].append(it)
        return p, it

    # 今天：一个待办（测试暂停录屏）+ 一个已完成样例（带文件夹 / 截图 / 合并图 / 假录像，测试右键打开文件夹）
    _, todo = add_temp(today, "录屏暂停测试", "原神", "测试暂停计时与暂停录制", 20, "stopwatch")
    _, done_item = add_temp(today, "已完成样例（可看文件夹）", "原神", "测试右键打开任务文件夹", 15, "check_mark_button")
    start = dt.datetime.combine(today, dt.time(9, 0))
    end = start + dt.timedelta(minutes=15)
    sample = _make_task(data, today, done_item, start, end, demo_root, status="done",
                        note="模拟的已完成任务：可测试右键打开文件夹 / 合并图 / 录像",
                        shots=_standard_shots(done_item, 15), video=True, video_title="演示用假录像")
    sample[LOCAL_DEMO_FLAG] = True
    # 未来：一个临时任务，配合上面按总表推算的未来日常
    add_temp(today + dt.timedelta(days=2), "周末活动代打", "原神", "未来临时任务预览", 45, "party_popper")

    _write_json(data_file, data)
    info = local_demo_info(data_file) or {}
    return {"data_file": data_file, "root_dir": demo_root, "backup": backup, **info}


def remove_local_demo(data_file=None):
    """移除 append_local_demo 追加的测试组（只删带标记的 + 演示数据文件夹）。"""
    data_file = os.path.abspath(data_file or DATA_FILE)
    data = _read_json(data_file)
    if not data:
        return {"customers": 0, "tasks": 0, "items": 0, "removed": False}
    root_path = (data.get("settings") or {}).get("root_path")
    demo_root = _demo_root_for_data(data, data_file)
    counts = _remove_local_demo_from_data(data, root_path)
    counts["removed"] = bool(counts["customers"] or counts["tasks"] or counts["items"])
    counts["dir"] = demo_root
    if counts["removed"]:
        _write_json(data_file, data)
        if os.path.basename(demo_root) == "演示数据" and os.path.isdir(demo_root):
            shutil.rmtree(demo_root, ignore_errors=True)
    return counts
