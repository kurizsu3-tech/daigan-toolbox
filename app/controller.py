"""控制器：把存储、截图、OBS、任务流程串起来。界面只调用这里的方法、监听这里的信号。"""
import os
import shutil
from datetime import date

import datetime as dt
from PySide6.QtCore import QObject, QTimer, Signal

from . import capture, naming, scheduler as S, timefmt
from .constants import KIND_FIRST, KIND_LAST, KIND_MID, STEP_DONE, STEP_FIRST, STEP_LAST, STEP_LOGIN, STEP_WORK
from .models import new_customer, new_plan_item, new_task, now_iso
from .obs import STATE_CONNECTED, STATE_RECORDING


class Controller(QObject):
    changed = Signal()            # 计划 / 总表 / 任务数据有变化
    taskChanged = Signal()        # 当前任务的步骤、截图、备注有变化
    tick = Signal()               # 每秒一次，供计时器刷新
    toast = Signal(str, str)      # 级别 info | warn | error，文本
    open_plan = Signal(object)    # 请求主窗口切到某天的当日计划
    overlay_changed = Signal()    # 设置里的悬浮窗外观变了

    def __init__(self, store, obs=None):
        super().__init__()
        self.store = store
        self.obs = obs
        self.overlay = None       # 由 main 注入，截图时需要临时隐藏
        self._day = date.today()
        self._recording_task_id = None      # 这次录制属于哪个任务（停止时据此归档）
        self._timer = QTimer(self)
        self._timer.setInterval(1000)
        self._timer.timeout.connect(self._on_tick)
        self._day_timer = QTimer(self)
        self._day_timer.setInterval(20000)
        self._day_timer.timeout.connect(self._check_day)
        if obs:
            obs.recordStopped.connect(self._on_record_stopped)
            obs.currentFileChanged.connect(self._on_record_file)
            obs.message.connect(lambda t: self.toast.emit("warn", t))

    # ---------- 基础 ----------
    @property
    def data(self):
        return self.store.data

    @property
    def settings(self):
        return self.store.settings

    def today(self):
        return date.today()

    @staticmethod
    def _as_day(d):
        """接受 date 或 'YYYY-MM-DD'。"""
        if d is None:
            return date.today()
        return dt.date.fromisoformat(d) if isinstance(d, str) else d

    def boot(self):
        """启动：顺延临时任务、生成今天的计划、恢复没做完的任务。返回要提示用户的信息。"""
        today = date.today()
        moved = S.rollover(self.data, today)
        self._ensure_plan(today)
        self._day_timer.start()
        self._timer.start()
        notes = []
        if moved:
            names = {m[2]: m[0] for m in moved}
            notes.append(f"有 {len(names)} 个之前没做完的临时任务顺延到了今天")
        cur = self.data.get("current")
        if cur and cur.get("task_id"):
            task = self.store.task(cur["task_id"])
            if task and task["status"] == "inprogress":
                if task["segments"] and task["segments"][-1][1] is None:
                    task["segments"][-1][1] = now_iso()
                notes.append(f"上次「{task['name']} · {task['content']}」还没做完，已恢复为暂停状态")
            else:
                self.data["current"] = None
        self.store.save()
        return notes

    def _ensure_plan(self, d):
        plan = S.generate_day(self.data, d)
        plan["initialized"] = True
        S.sync_daily_items(self.data, d, prune=d >= self.today())
        return plan

    def _check_day(self):
        today = date.today()
        if today == self._day:
            return
        self._day = today
        S.rollover(self.data, today)
        self._ensure_plan(today)
        self.store.save()
        self.changed.emit()
        self.toast.emit("info", "新的一天，当日计划已更新")

    # ---------- 查询 ----------
    def plan(self, d=None):
        return self._ensure_plan(self._as_day(d))

    def preview_plan(self, d=None):
        """显示用的计划：未来日期按总表实时推算且不改数据；今天及过去用真实计划。"""
        d = self._as_day(d)
        if d > self.today():
            return S.preview_day(self.data, d)
        return self.plan(d)

    def current_day(self):
        cur = self.data.get("current")
        if cur and cur.get("date"):
            try:
                return date.fromisoformat(cur["date"])
            except ValueError:
                pass
        return self.today()

    def eta(self, d=None):
        """每一项的预计完成时间点 {item_id: datetime}：从现在起按顺序累加预计用时，进行中的只算剩余。"""
        items = self.plan(d)["items"]
        elapsed = {}
        for it in items:
            if it["status"] == "inprogress" and it.get("task_id"):
                task = self.store.task(it["task_id"])
                if task:
                    elapsed[it["id"]] = timefmt.seg_seconds(task["segments"])
        return S.eta_finish(items, elapsed=elapsed)

    def current_task(self):
        cur = self.data.get("current")
        return self.store.task(cur["task_id"]) if cur and cur.get("task_id") else None

    def current_item(self):
        cur = self.data.get("current")
        if not cur or not cur.get("item_id"):
            return None
        return self.store.plan_item(cur["date"], cur["item_id"])[1]

    @property
    def step(self):
        cur = self.data.get("current")
        return cur.get("step") if cur else None

    def _set_step(self, n):
        self.data["current"]["step"] = n
        self.store.save()
        self.taskChanged.emit()

    def elapsed_seconds(self):
        task = self.current_task()
        return timefmt.seg_seconds(task["segments"]) if task else 0

    def is_running(self):
        task = self.current_task()
        return bool(task and task["segments"] and task["segments"][-1][1] is None)

    # ---------- 当日计划 ----------
    def add_temp(self, d, name, game, content, est=None, icon=None):
        d = self._as_day(d)
        plan = self._ensure_plan(d)
        it = new_plan_item("temp", name or "临时任务", game or "", content or "", est, icon=icon)
        it["root_id"] = it["id"]
        plan["items"].append(it)
        self.store.save()
        self.changed.emit()
        return it

    def remove_item(self, d, item_id):
        d = self._as_day(d)
        plan, it = self.store.plan_item(d.isoformat(), item_id)
        if not it or it["status"] == "inprogress":
            return False
        if it["type"] == "daily" and it.get("source_id") and it["source_id"] not in plan["removed_sources"]:
            plan["removed_sources"].append(it["source_id"])
        plan["items"].remove(it)
        self.store.save()
        self.changed.emit()
        return True

    def move_item(self, d, src, dst):
        d = self._as_day(d)
        items = self.plan(d)["items"]
        if not 0 <= src < len(items):
            return
        it = items.pop(src)
        if dst > src:
            dst -= 1
        items.insert(max(0, min(dst, len(items))), it)
        self.store.save()
        self.changed.emit()

    def set_status(self, d, item_id, status):
        d = self._as_day(d)
        _, it = self.store.plan_item(d.isoformat(), item_id)
        if not it or it["status"] == "inprogress":
            return
        it["status"] = status
        self.store.save()
        self.changed.emit()

    def toggle_skip(self, d, item_id):
        d = self._as_day(d)
        _, it = self.store.plan_item(d.isoformat(), item_id)
        if not it or it["status"] == "inprogress":
            return
        self.set_status(d, item_id, "todo" if it["status"] == "skip" else "skip")

    ITEM_FIELDS = ("name", "game", "content", "est_minutes", "note", "icon")

    def update_item(self, d, item_id, sync_customer=False, **fields):
        """改计划里某一项的属性。已经开始的任务同步改它的任务记录；日常项可以选择连总表一起改。"""
        d = self._as_day(d)
        _, it = self.store.plan_item(d.isoformat(), item_id)
        if not it:
            return
        for k in self.ITEM_FIELDS:
            if k in fields:
                it[k] = fields[k]
        if not sync_customer and any(k in fields for k in ("name", "game", "content", "est_minutes", "icon")):
            it["custom"] = True
        elif sync_customer and it["type"] == "daily" and any(
                k in fields for k in ("name", "game", "content", "est_minutes", "icon")):
            it["custom"] = False
        task = self.store.task(it["task_id"]) if it.get("task_id") else None
        if task:
            for k in self.ITEM_FIELDS:
                if k in fields:
                    task[k] = fields[k]
        if sync_customer and it["type"] == "daily" and it.get("source_id"):
            c = self.store.customer(it["source_id"])
            if c:
                for k in self.ITEM_FIELDS:
                    if k in fields and k != "note":
                        c[k] = fields[k]
        self.store.save()
        self.changed.emit()
        if task:
            self.taskChanged.emit()

    def toggle_done(self, d, item_id):
        """在列表 / 任务表里直接勾选完成（不走逐步流程）；已完成的再点一下取消。"""
        d = self._as_day(d)
        _, it = self.store.plan_item(d.isoformat(), item_id)
        if not it:
            return
        is_current = bool(self.current_item() and self.current_item()["id"] == item_id)
        task = self.store.task(it["task_id"]) if it.get("task_id") else None
        if it["status"] == "done":
            if task and not task["segments"] and not task["shots"]:
                # 从没开始过、只是勾了一下：取消后把补出来的那条空记录收回
                self.data["tasks"].remove(task)
                it["task_id"], task = None, None
                it["status"] = "todo"
            else:
                it["status"] = "inprogress"
                if task:
                    task["status"] = "inprogress"
            if is_current:
                self.data["current"]["step"] = STEP_WORK
        else:
            if task is None:
                task = new_task(d.isoformat(), it)
                self.data["tasks"].append(task)
                it["task_id"] = task["id"]
            if task["segments"] and task["segments"][-1][1] is None:
                task["segments"][-1][1] = now_iso()
            task["status"] = "done"
            it["status"] = "done"
            if is_current:
                self._maybe_stop_record(task)
                self._assign_record(task)
                self.data["current"]["step"] = STEP_DONE
        self.store.save()
        self.changed.emit()
        self.taskChanged.emit()

    # ---------- 任务流 ----------
    def start_task(self, d, item_id):
        d = self._as_day(d)
        _, it = self.store.plan_item(d.isoformat(), item_id)
        if not it:
            return None
        if it["status"] == "done":
            return None
        if it["status"] == "inprogress" and it.get("task_id") and self.store.task(it["task_id"]):
            task = self.store.task(it["task_id"])
        else:
            task = new_task(d.isoformat(), it)
            self.data["tasks"].append(task)
            it["status"] = "inprogress"
            it["task_id"] = task["id"]
        self.data["current"] = {"date": d.isoformat(), "item_id": it["id"], "task_id": task["id"],
                                "step": STEP_LOGIN if not task["segments"] else STEP_WORK}
        self.store.save()
        self.changed.emit()
        self.taskChanged.emit()
        return task

    def next_step(self):
        """下一步：上号 → 首图（开始自动录制）→ 代练中（开始计时）→ 尾图 → 完成。"""
        step = self.step
        if step == STEP_LOGIN:
            self._maybe_auto_record(self.current_task())
            self._set_step(STEP_FIRST)
        elif step == STEP_FIRST:
            self._set_step(STEP_WORK)
            if not self.is_running():
                self._start_segment()
        elif step == STEP_WORK:
            self._set_step(STEP_LAST)
        elif step == STEP_LAST:
            self.finish()

    def step1_done(self):                 # 兼容旧名字
        if self.step == STEP_LOGIN:
            self.next_step()

    def take_shot(self, kind, label=""):
        task = self.current_task()
        if not task or self.step in (None, STEP_LOGIN, STEP_DONE):
            self.toast.emit("warn", "先在列表里选一个任务点开始")
            return None
        if not task["folder"]:
            task["folder"] = naming.task_folder(self.settings["root_path"], task)
        when = dt.datetime.now()
        hide = bool(self.settings["hide_overlay_on_capture"] and self.overlay is not None
                    and self.overlay.isVisible())
        if hide:
            self.overlay.set_capture_hidden(True)
        QTimer.singleShot(150 if hide else 0, lambda: self._do_shot(task, kind, label, when, hide))
        return True

    def _do_shot(self, task, kind, label, when, hide):
        try:
            screen = capture.pick_screen(self.settings["capture_screen"])
            image = capture.grab_screen(screen) if screen else None
            if not image or image.isNull():
                self.toast.emit("error", "截图失败：没有可用的屏幕")
                return
            path = capture.save_shot(task["folder"], kind, label, image, when)
        finally:
            if hide:
                self.overlay.set_capture_hidden(False)
        task["shots"].append({"kind": kind, "label": label, "time": when.isoformat(), "path": path})
        if kind == KIND_LAST and self.step in (STEP_FIRST, STEP_WORK):
            self._set_step(STEP_LAST)     # 首图不自动推进：可能要连着截好几张，由用户点"下一步"
        self._assign_record(task)
        self.store.save()
        self.taskChanged.emit()
        self.toast.emit("info", f"已保存 {os.path.basename(path)}")

    def _start_segment(self):
        task = self.current_task()
        if not task:
            return
        if not (task["segments"] and task["segments"][-1][1] is None):
            task["segments"].append([now_iso(), None])
        self._maybe_auto_record(task)

    def _close_segment(self):
        task = self.current_task()
        if task and task["segments"] and task["segments"][-1][1] is None:
            task["segments"][-1][1] = now_iso()

    def toggle_pause(self):
        if self.step != STEP_WORK:
            self.toast.emit("warn", "现在不在代练中")
            return
        task = self.current_task()
        if self.is_running():
            self._close_segment()
            self._pause_record_for(task)
        else:
            self._start_segment()
            self._resume_record_for(task)
        self.store.save()
        self.taskChanged.emit()

    def _recording_task(self, task):
        """当前录制是否算这个任务的（工具开的，或在任务里手动开录的）。"""
        return bool(self.obs and task and self._recording_task_id in (None, task["id"]))

    def _pause_record_for(self, task):
        if (self._recording_task(task) and self.obs.state == STATE_RECORDING
                and not self.obs.record_paused):
            self.obs.pause_record()

    def _resume_record_for(self, task):
        if (self._recording_task(task) and self.obs.state == STATE_RECORDING
                and self.obs.record_paused):
            self.obs.resume_record()

    def set_note(self, text):
        task = self.current_task()
        if task:
            task["note"] = text
        item = self.current_item()
        if item:
            item["note"] = text
        self.store.save()

    def set_shot_label(self, task_id, index, label):
        task = self.store.task(task_id)
        if task and 0 <= index < len(task["shots"]):
            task["shots"][index]["label"] = label
            self.store.save()
            self.taskChanged.emit()
            self.changed.emit()

    def set_shot_kind(self, task_id, index, kind):
        task = self.store.task(task_id)
        if task and 0 <= index < len(task["shots"]):
            task["shots"][index]["kind"] = kind
            self.store.save()
            self.taskChanged.emit()
            self.changed.emit()

    def remove_shot(self, task_id, index):
        task = self.store.task(task_id)
        if task and 0 <= index < len(task["shots"]):
            task["shots"].pop(index)
            self.store.save()
            self.taskChanged.emit()
            self.changed.emit()

    def finish(self):
        task = self.current_task()
        if not task:
            return None
        self._close_segment()
        task["status"] = "done"
        _, it = self.store.plan_item(task["date"], task["plan_item_id"])
        if it:
            it["status"] = "done"
        self._maybe_stop_record(task)
        self._assign_record(task)
        self._set_step(STEP_DONE)
        self.changed.emit()
        return task

    def abort(self):
        task = self.current_task()
        if not task:
            return
        self._close_segment()
        task["status"] = "aborted"
        _, it = self.store.plan_item(task["date"], task["plan_item_id"])
        if it:
            it["status"] = "aborted"
        self._maybe_stop_record(task)
        self.store.save()
        self.close_current()
        self.toast.emit("info", f"「{task['content']}」已标记为中断，用时已记入任务表")

    def close_current(self):
        self.data["current"] = None
        self.store.save()
        self.taskChanged.emit()
        self.changed.emit()

    # ---------- 任务表 ----------
    TASK_FIELDS = ("name", "game", "content", "type", "note", "date", "est_minutes", "icon")

    def update_task(self, task_id, sync_customer=False, **fields):
        """改任务表里的一行：name / game / content / type / status / note / date / segments / est_minutes / icon。
        客户、内容、备注、用时、图标会同步回当天计划里的那一项（还在的话）；
        sync_customer=True 时日常客户还会把属性同步回总表。"""
        task = self.store.task(task_id)
        if not task:
            return
        _, item = self.store.plan_item(task["date"], task["plan_item_id"])
        for k in self.TASK_FIELDS:
            if k in fields:
                task[k] = fields[k]
        if "status" in fields:
            task["status"] = fields["status"]
            if task["status"] == "done" and task["segments"] and task["segments"][-1][1] is None:
                task["segments"][-1][1] = now_iso()
        if "segments" in fields:
            task["segments"] = [list(s) for s in fields["segments"]]
            if task["segments"] and task["segments"][-1][1] is None and task["status"] == "done":
                task["segments"][-1][1] = now_iso()
        if item is not None and item.get("task_id") == task_id:
            for k in ("name", "game", "content", "note", "est_minutes", "icon"):
                if k in fields:
                    item[k] = fields[k]
            if any(k in fields for k in ("name", "game", "content", "est_minutes", "icon")):
                item["custom"] = not sync_customer
            if "status" in fields:
                item["status"] = {"done": "done", "inprogress": "inprogress"}.get(task["status"], "aborted")
        if sync_customer and task.get("type") == "daily" and task.get("source_id"):
            c = self.store.customer(task["source_id"])
            if c:
                for k in ("name", "game", "content", "est_minutes", "icon"):
                    if k in fields:
                        c[k] = fields[k]
        self.store.save()
        self.changed.emit()
        if self.current_task() and self.current_task()["id"] == task_id:
            self.taskChanged.emit()

    def set_task_done(self, task_id, done):
        """任务表里的勾选框：勾上 = 完成，取消 = 回到进行中。"""
        task = self.store.task(task_id)
        if not task:
            return
        self.update_task(task_id, status="done" if done else "inprogress")

    def go_step(self, step):
        if self.step is None:
            return
        if step == STEP_LAST and self.step in (STEP_FIRST, STEP_WORK):
            self._set_step(STEP_LAST)
        elif step == STEP_WORK and self.step == STEP_LAST:
            self._set_step(STEP_WORK)

    # ---------- 合并 ----------
    def shots_of(self, task, kind):
        return [s for s in (task or {}).get("shots", []) if s["kind"] == kind]

    def merge(self, task, kind):
        shots = self.shots_of(task, kind)
        if not shots:
            return None
        labels = [s["label"] or naming.default_label(kind, dt.datetime.fromisoformat(s["time"]))
                  for s in shots]
        out = os.path.join(task["folder"], f"合并_{kind}.png")
        path = capture.merge_images([s["path"] for s in shots], labels, out)
        if not path:
            self.toast.emit("error", "合并失败：截图文件读不到")
            return None
        task["merged_first" if kind == KIND_FIRST else "merged_last"] = path
        self.store.save()
        if self.settings["auto_copy_merged"] and capture.copy_image(path):
            self.toast.emit("info", f"已合并 {len(shots)} 张{kind}并复制到剪贴板")
        else:
            self.toast.emit("info", f"已合并 {len(shots)} 张{kind}")
        self.taskChanged.emit()
        self.changed.emit()
        return path

    # ---------- 总表 ----------
    def save_customer(self, form, cid=None):
        if cid:
            c = self.store.customer(cid)
            if not c:
                return None
            c.update(form)
        else:
            c = new_customer(form["name"], form["game"], form["content"], form["schedule"],
                             form.get("est_minutes"), form.get("price", ""), form.get("contact", ""),
                             form.get("account_note", ""), form.get("note", ""), form.get("icon", ""))
            c["order"] = len(self.data["customers"])
            self.data["customers"].append(c)
        self._ensure_plan(self.today())
        self.store.save()
        self.changed.emit()
        return c

    def delete_customer(self, cid):
        self.data["customers"] = [c for c in self.data["customers"] if c["id"] != cid]
        self._ensure_plan(self.today())
        self.store.save()
        self.changed.emit()

    def set_customer_enabled(self, cid, enabled):
        c = self.store.customer(cid)
        if c:
            c["enabled"] = bool(enabled)
            self._ensure_plan(self.today())
            self.store.save()
            self.changed.emit()

    # ---------- OBS ----------
    def _ensure_task_folder(self, task):
        if not task.get("folder"):
            task["folder"] = naming.task_folder(self.settings["root_path"], task)
        os.makedirs(task["folder"], exist_ok=True)
        return task["folder"]

    @staticmethod
    def _unique_path(folder, name):
        dest = os.path.join(folder, name)
        stem, ext = os.path.splitext(dest)
        n = 2
        while os.path.exists(dest):
            dest = f"{stem}_{n}{ext}"
            n += 1
        return dest

    @classmethod
    def _move_into_folder(cls, path, folder):
        """把录像移到目标文件夹；本来就在里面则不动。返回新路径。"""
        folder_abs = os.path.abspath(folder)
        src = os.path.abspath(path)
        if os.path.dirname(src) == folder_abs and os.path.exists(src):
            return src
        os.makedirs(folder_abs, exist_ok=True)
        dest = cls._unique_path(folder_abs, naming.record_filename(src))
        shutil.move(src, dest)
        return dest

    def toggle_record(self):
        if not self.obs:
            return
        if self.obs.state == "recording":
            self.obs.stop_record()
            return
        if self.obs.state != STATE_CONNECTED:
            self.toast.emit("warn", f"OBS {self.obs.state_text}，还录不了")
            return
        task = self.current_task()
        self._recording_task_id = task["id"] if task else None
        if task:
            task["record_started_by_tool"] = True
            try:
                self._ensure_task_folder(task)
            except OSError as e:
                self.toast.emit("warn", f"任务文件夹创建失败：{e}")
            self.store.save()
        self.obs.start_record()

    def _maybe_auto_record(self, task):
        if not (self.settings["obs_auto_record"] and self.obs and task):
            return
        if self.obs.state != STATE_CONNECTED:
            return
        self._recording_task_id = task["id"]
        task["record_started_by_tool"] = True
        try:
            self._ensure_task_folder(task)
        except OSError:
            pass
        self.obs.start_record()

    def _maybe_stop_record(self, task):
        if (task.get("record_started_by_tool") and self.settings["obs_auto_stop"]
                and self.obs and self.obs.state == "recording"):
            self.obs.stop_record()

    def _on_record_stopped(self, path):
        task = self.store.task(self._recording_task_id) if self._recording_task_id else None
        if task is None:
            task = self.current_task()          # 在 OBS 里手动开录的，也归到当前任务
        self._recording_task_id = None
        if not path or not os.path.isfile(path):
            return
        if task:
            self._archive_record(task, path)
        else:
            self._archive_unattached(path)

    def _on_record_file(self, path):
        if self.obs and self.obs.state == "recording" and path:
            if self._recording_task_id is None and self.current_task():
                self._recording_task_id = self.current_task()["id"]      # OBS 里手动开录的，也归到当前任务
            task = self.store.task(self._recording_task_id) if self._recording_task_id else self.current_task()
            if task:
                task["record_path"] = path
                self.store.save()
                if self.current_task() and self.current_task()["id"] == task["id"]:
                    self.taskChanged.emit()

    def _archive_record(self, task, path, attempt=0):
        """录像停止后放进任务文件夹（和截图在一起），并把 record_path 指过去。"""
        try:
            dest = self._move_into_folder(path, self._ensure_task_folder(task))
        except OSError as e:
            if attempt < 4:                     # OBS 刚写完文件时可能还占着，稍等重试
                QTimer.singleShot(600, lambda: self._archive_record(task, path, attempt + 1))
                return
            task["record_path"] = path
            self.store.save()
            self.toast.emit("warn", f"录像没能移进任务文件夹（{e}），还在 {path}")
            return
        task["record_path"] = dest
        self.store.save()
        self.taskChanged.emit()
        self.changed.emit()
        self.toast.emit("info", f"录像已归档到任务文件夹：{os.path.basename(dest)}")

    def _archive_unattached(self, path, attempt=0):
        """没选任务时录的像：放到 <截图根目录>/录屏/<日期>/ 下，同样在截图目录里。"""
        folder = os.path.join(self.settings["root_path"], "录屏", dt.date.today().isoformat())
        try:
            os.makedirs(folder, exist_ok=True)
            dest = self._move_into_folder(path, folder)
        except OSError as e:
            if attempt < 4:
                QTimer.singleShot(600, lambda: self._archive_unattached(path, attempt + 1))
                return
            self.toast.emit("warn", f"录像归档失败：{e}（文件还在 {path}）")
            return
        self.toast.emit("info", f"录像已保存到：{dest}")

    def _assign_record(self, task):
        """把录像文件关联到任务：录制中的任务用 OBS 回传的当前文件；否则到设置的 OBS 文件夹里找任务开始后最新的视频。"""
        if not task:
            return
        if (self.obs and self.obs.state == STATE_RECORDING and self.obs.current_file
                and self._recording_task_id == task["id"]):
            task["record_path"] = self.obs.current_file
            return
        if task.get("record_path") or not task["segments"]:
            return
        folder = self.settings.get("obs_folder")
        if not folder or not os.path.isdir(folder):
            return
        start = dt.datetime.fromisoformat(task["segments"][0][0]).timestamp() - 60
        newest, newest_mtime = None, start
        for name in os.listdir(folder):
            p = os.path.join(folder, name)
            if os.path.isfile(p) and name.lower().endswith((".mkv", ".flv", ".mp4", ".mov")):
                m = os.path.getmtime(p)
                if m >= newest_mtime:
                    newest, newest_mtime = p, m
        if newest:
            task["record_path"] = newest

    # ---------- 数据重载 / 演示数据 ----------
    def reload(self):
        """从磁盘重新读数据并刷新全部界面状态（演示数据载入 / 恢复后调用）。"""
        self.store.reload()
        self._day = self.today()
        self._recording_task_id = None
        self.data["current"] = None
        self._ensure_plan(self.today())
        self.store.save()
        self.changed.emit()
        self.taskChanged.emit()
        self.overlay_changed.emit()

    def load_demo(self):
        """把当前数据备份后换成一整套演示数据。返回 demo.install_demo 的信息。"""
        from . import demo
        info = demo.install_demo(self.store.path)
        self.reload()
        return info

    def restore_demo(self):
        """恢复载入演示数据之前自动备份的数据。没有备份标记时返回 False。"""
        from . import demo
        ok = demo.restore_demo_backup(self.store.path)
        if ok:
            self.reload()
        return ok

    def append_test_data(self):
        """在当前数据里追加一组带 [演示] 标记的测试客户 / 任务（不替换真实数据，先备份）。"""
        from . import demo
        info = demo.append_local_demo(self.store.path)
        self.reload()
        return info

    def remove_test_data(self):
        """只移除通过 append_test_data 追加的测试数据。"""
        from . import demo
        info = demo.remove_local_demo(self.store.path)
        if info.get("removed"):
            self.reload()
        return info

    # ---------- 计时 ----------
    def _on_tick(self):
        task = self.current_task()
        if self.is_running():
            self.tick.emit()
