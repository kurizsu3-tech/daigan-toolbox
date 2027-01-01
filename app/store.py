"""JSON 存储：所有数据放在一个文件里，原子写入；支持自动备份与校验恢复。"""
import datetime as dt
import json
import os
import re
import shutil
import tempfile
import uuid

from .constants import DATA_FILE, LEGACY_HOTKEYS, default_settings


def _empty():
    return {"version": 1, "customers": [], "plans": {}, "tasks": [],
            "settings": {}, "current": None}


class Store:
    def __init__(self, path=None):
        self.path = path or DATA_FILE
        self.data = self._load()
        self._tkey = None
        self._tmap = {}

    def _load(self):
        if not os.path.exists(self.path):
            return _empty()
        with open(self.path, "r", encoding="utf-8") as f:
            data = json.load(f)
        base = _empty()
        for k in base:
            if k in data:
                base[k] = data[k]
        return base

    def reload(self):
        """丢弃内存里的数据，重新从磁盘读（演示数据载入 / 恢复后调用）。"""
        self.data = self._load()
        self._tkey = None
        self._tmap = {}
        return self.data

    def _atomic_write(self, data, path=None):
        target = os.path.abspath(path or self.path)
        folder = os.path.dirname(target)
        os.makedirs(folder, exist_ok=True)
        fd, tmp = tempfile.mkstemp(prefix="data-", suffix=".json", dir=folder)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=1)
            os.replace(tmp, target)
        except Exception:
            if os.path.exists(tmp):
                os.remove(tmp)
            raise

    def save(self):
        self._atomic_write(self.data)

    # ---------- 备份与恢复 ----------
    @property
    def backups_dir(self):
        return os.path.join(os.path.dirname(os.path.abspath(self.path)), "backups")

    def _rotate_backups(self, max_keep=24):
        folder = self.backups_dir
        if not os.path.isdir(folder):
            return
        files = [os.path.join(folder, n) for n in os.listdir(folder)
                 if n.endswith(".json") and os.path.isfile(os.path.join(folder, n))]
        files.sort(key=lambda p: os.path.getmtime(p), reverse=True)
        for old in files[max_keep:]:
            try:
                os.remove(old)
            except OSError:
                pass

    def auto_backup(self, max_keep=24):
        """启动时留一份当日快照（文件名带日期和时分秒），超出 max_keep 份删最旧的。返回备份路径或 None。"""
        if not os.path.exists(self.path):
            return None
        os.makedirs(self.backups_dir, exist_ok=True)
        stamp = dt.datetime.now().strftime("%Y-%m-%d_%H%M%S")
        dest = os.path.join(self.backups_dir, f"auto-{stamp}.json")
        if os.path.exists(dest):
            return dest
        try:
            with open(self.path, "r", encoding="utf-8") as f:
                json.load(f)
        except (OSError, ValueError):
            return None                    # 现有文件已损坏时不拿它污染备份
        shutil.copy2(self.path, dest)
        self._rotate_backups(max_keep)
        return dest

    @staticmethod
    def validate_backup_data(data):
        """校验备份 JSON 结构是否像本工具的数据文件。返回 (ok, 错误原因)。"""
        if not isinstance(data, dict):
            return False, "备份内容不是 JSON 对象"
        checks = (("customers", list), ("plans", dict), ("tasks", list), ("settings", dict))
        for key, typ in checks:
            if key not in data or not isinstance(data[key], typ):
                return False, f"缺少或类型错误的字段：{key}"
        for t in data["tasks"]:
            if not isinstance(t, dict) or "id" not in t or "date" not in t:
                return False, "tasks 中存在格式不正确的任务记录"
        return True, ""

    def restore_from_file(self, backup_path):
        """从指定 JSON 备份恢复：先备份当前文件到 backups/before-restore-*.json，再原子覆盖并重新读入。
        成功返回恢复前的自动备份路径（可能没有）；备份文件不合法时抛 ValueError / OSError，当前数据不动。"""
        with open(backup_path, "r", encoding="utf-8-sig") as f:
            incoming = json.load(f)
        ok, msg = self.validate_backup_data(incoming)
        if not ok:
            raise ValueError(msg)
        pre_backup = None
        if os.path.exists(self.path):
            os.makedirs(self.backups_dir, exist_ok=True)
            stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
            pre_backup = os.path.join(self.backups_dir, f"before-restore-{stamp}.json")
            n = 2
            stem, ext = os.path.splitext(pre_backup)
            while os.path.exists(pre_backup):
                pre_backup = f"{stem}-{n}{ext}"
                n += 1
            shutil.copy2(self.path, pre_backup)
            self._rotate_backups()
        self._atomic_write(incoming)
        self.data = self._load()
        return pre_backup

    @property
    def weekly_backups_dir(self):
        return os.path.join(self.backups_dir, "weekly")

    @staticmethod
    def week_key(day):
        iso = day.isocalendar()
        return f"{iso[0]}-W{iso[1]:02d}"

    def weekly_backups(self):
        folder = self.weekly_backups_dir
        if not os.path.isdir(folder):
            return []
        files = [os.path.join(folder, n) for n in os.listdir(folder)
                 if n.startswith("weekly-") and n.endswith(".json")
                 and os.path.isfile(os.path.join(folder, n))]
        return sorted(files, key=lambda p: (os.path.getmtime(p), p), reverse=True)

    def weekly_backup(self, now=None, force=False, max_keep=16):
        """每个 ISO 周自动保留一份完整数据备份；force=True 立即另存一份。新建时返回路径，已有本周自动备份时返回 None。"""
        now = now or dt.datetime.now()
        wk = self.week_key(now.date())
        os.makedirs(self.weekly_backups_dir, exist_ok=True)
        existing = [p for p in self.weekly_backups()
                    if os.path.basename(p).startswith(f"weekly-{wk}_")]
        if existing and not force:
            return None
        stamp = now.strftime("%Y-%m-%d_%H%M%S")
        dest = os.path.join(self.weekly_backups_dir, f"weekly-{wk}_{stamp}.json")
        n = 2
        while os.path.exists(dest):
            dest = os.path.join(self.weekly_backups_dir, f"weekly-{wk}_{stamp}_{n}.json")
            n += 1
        self._atomic_write(self.data, dest)
        files = self.weekly_backups()
        for old in files[max(1, int(max_keep)):]:
            try:
                os.remove(old)
            except OSError:
                pass
        return dest

    # ---------- 每日操作日志 ----------
    LOG_FILE_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})\.json$")

    @property
    def logs_dir(self):
        stem = os.path.splitext(os.path.basename(self.path))[0] or "data"
        return os.path.join(os.path.dirname(os.path.abspath(self.path)), "logs", stem)

    def log_path(self, day_str):
        return os.path.join(self.logs_dir, f"{day_str}.json")

    def append_log(self, action, detail="", category="任务", target_id=None, when=None):
        now = when or dt.datetime.now()
        if isinstance(now, dt.date) and not isinstance(now, dt.datetime):
            now = dt.datetime.combine(now, dt.time())
        day_str = now.date().isoformat()
        entry = {
            "id": uuid.uuid4().hex[:12],
            "time": now.strftime("%H:%M:%S"),
            "timestamp": now.replace(microsecond=0).isoformat(),
            "category": category or "其他",
            "action": action or "操作",
            "detail": str(detail or ""),
            "target_id": target_id or "",
        }
        path = self.log_path(day_str)
        rows = self.daily_logs(day_str)
        rows.append(entry)
        self._atomic_write(rows[-5000:], path)
        self.cleanup_logs(today=now.date())
        return entry

    def daily_logs(self, day):
        day_str = day.isoformat() if isinstance(day, dt.date) else str(day)
        path = self.log_path(day_str)
        if not os.path.isfile(path):
            return []
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, ValueError):
            return []
        return [r for r in data if isinstance(r, dict)] if isinstance(data, list) else []

    def cleanup_logs(self, keep_days=7, today=None):
        """删除超过 keep_days 天的按日操作日志，返回删除文件数。"""
        today_d = today or dt.date.today()
        if isinstance(today_d, dt.datetime):
            today_d = today_d.date()
        cutoff = today_d - dt.timedelta(days=int(keep_days))
        removed = 0
        if not os.path.isdir(self.logs_dir):
            return 0
        for name in os.listdir(self.logs_dir):
            m = self.LOG_FILE_RE.match(name)
            if not m:
                continue
            try:
                log_day = dt.date.fromisoformat(m.group(1))
            except ValueError:
                continue
            if log_day < cutoff:
                try:
                    os.remove(os.path.join(self.logs_dir, name))
                    removed += 1
                except OSError:
                    pass
        return removed

    # ---------- 设置 ----------
    @property
    def settings(self):
        stored = self.data.get("settings") or {}
        merged = default_settings()
        merged.update({k: v for k, v in stored.items() if k != "hotkeys"})
        hk = dict(merged["hotkeys"])
        stored_hk = dict(stored.get("hotkeys") or {})
        for name, olds in LEGACY_HOTKEYS.items():
            if stored_hk.get(name) in olds:  # 还是旧默认 → 换成新默认
                stored_hk[name] = hk[name]
        hk.update(stored_hk)
        merged["hotkeys"] = hk
        return merged

    def set_settings(self, values):
        cur = self.data.setdefault("settings", {})
        for k, v in values.items():
            if k == "hotkeys":
                cur.setdefault("hotkeys", {}).update(v)
            else:
                cur[k] = v
        self.save()

    # ---------- 查询 ----------
    def plan(self, date_str):
        return self.data["plans"].get(date_str)

    def plan_item(self, date_str, item_id):
        plan = self.plan(date_str)
        if not plan:
            return None, None
        for it in plan["items"]:
            if it["id"] == item_id:
                return plan, it
        return plan, None

    def task(self, task_id):
        tasks = self.data["tasks"]
        key = (id(tasks), len(tasks))
        if self._tkey != key:
            self._tmap = {t["id"]: t for t in tasks if isinstance(t, dict) and "id" in t}
            self._tkey = key
        return self._tmap.get(task_id)

    def invalidate_tasks(self):
        self._tkey = None
        self._tmap = {}

    def customer(self, cid):
        for c in self.data["customers"]:
            if c["id"] == cid:
                return c
        return None

    def games(self):
        names = {c["game"] for c in self.data["customers"] if c.get("game")}
        for p in self.data["plans"].values():
            names.update(it["game"] for it in p["items"] if it.get("game"))
        names.update(t["game"] for t in self.data["tasks"] if t.get("game"))
        return sorted(n for n in names if n)
