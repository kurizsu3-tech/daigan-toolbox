"""JSON 存储：所有数据放在一个文件里，原子写入。"""
import json
import os
import tempfile

from .constants import DATA_FILE, LEGACY_HOTKEYS, default_settings


def _empty():
    return {"version": 1, "customers": [], "plans": {}, "tasks": [],
            "settings": {}, "current": None}


class Store:
    def __init__(self, path=None):
        self.path = path or DATA_FILE
        self.data = self._load()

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
        return self.data

    def save(self):
        folder = os.path.dirname(self.path)
        os.makedirs(folder, exist_ok=True)
        fd, tmp = tempfile.mkstemp(prefix="data-", suffix=".json", dir=folder)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(self.data, f, ensure_ascii=False, indent=1)
            os.replace(tmp, self.path)
        except Exception:
            if os.path.exists(tmp):
                os.remove(tmp)
            raise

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
        for t in self.data["tasks"]:
            if t["id"] == task_id:
                return t
        return None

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
