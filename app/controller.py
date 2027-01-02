"""控制器：把存储、截图、OBS、任务流程串起来。界面只调用这里的方法、监听这里的信号。"""
import copy
import os
import re
import shutil
import threading
import time
from datetime import date, timedelta

import datetime as dt
from PySide6.QtCore import QObject, QTimer, Signal

from . import capture, naming, recorder as rec_mod, scheduler as S, timefmt, win32util
from .constants import (KIND_FIRST, KIND_LAST, KIND_MID, STEP_DONE, STEP_FIRST, STEP_LAST, STEP_LOGIN, STEP_WORK,
                        WORK_MODE_CAPTURE, WORK_MODE_PURE)
from .models import new_customer, new_plan_item, new_task, now_iso, parse_price_number, uid
from .obs import STATE_CONNECTED, STATE_RECORDING


class Controller(QObject):
    changed = Signal()            # 计划 / 总表 / 任务数据有变化
    taskChanged = Signal()        # 当前任务的步骤、截图、备注有变化
    tick = Signal()               # 每秒一次，供计时器刷新
    toast = Signal(str, str)      # 级别 info | warn | error，文本
    open_plan = Signal(object)    # 请求主窗口切到某天的当日计划
    overlay_changed = Signal()    # 设置里的悬浮窗外观变了
    settingsReloaded = Signal()   # 恢复备份后：主程序需重新注册热键、重连 OBS，设置页重载
    videoSessionsFound = Signal(list)

    def __init__(self, store, obs=None, builtin=None):
        super().__init__()
        self.store = store
        self.obs = obs
        self.builtin = builtin
        self._builtin_bound = False
        self._builtin_task_id = None      # 内置录屏对应的任务 id（与 OBS 的 _recording_task_id 分开，互不干扰）
        self._rec_picker = None           # 正在进行的录屏框选层
        self.overlay = None       # 由 main 注入，截图时需要临时隐藏
        self.main_window = None   # 由 main 注入，随时截图框选时临时隐藏、截完恢复
        self._picker = None       # 正在显示的框选层，避免热键连按叠出多个
        self._day = date.today()
        self._recording_task_id = None      # 这次录制属于哪个任务（停止时据此归档）
        self._pending_deleted_tasks = {}    # 删任务时录像还在停写：task_id -> 快照，用于录像归档到原文件夹
        self._media = None        # 网页视频控制后端，首次使用时才创建
        self._overtime_warned = set()
        self._last_disk_warn = 0.0
        self._last_weekly_check = 0.0
        self._note_dirty = False
        self._note_timer = QTimer(self)
        self._note_timer.setSingleShot(True)
        self._note_timer.setInterval(700)
        self._note_timer.timeout.connect(self.flush_note)
        from PySide6.QtCore import QCoreApplication
        app = QCoreApplication.instance()
        if app is not None:
            app.aboutToQuit.connect(self.flush_note)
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
        if builtin is not None:
            self._bind_builtin(builtin)

    def _bind_builtin(self, b):
        if b is None or self._builtin_bound:
            return
        b.recordStopped.connect(self._on_builtin_record_stopped)
        b.currentFileChanged.connect(self._on_builtin_record_file)
        b.startFailed.connect(self._on_builtin_start_failed)
        b.message.connect(lambda t: self.toast.emit("warn", t))
        self._builtin_bound = True

    def builtin_recorder(self):
        if self.builtin is None:
            from .recorder import BuiltinRecorder
            self.builtin = BuiltinRecorder(self)
        self._bind_builtin(self.builtin)
        return self.builtin

    def _rec_client(self):
        if self.settings.get("record_backend") == "builtin":
            return self.builtin_recorder()
        return self.obs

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
        """启动：周备份与日志清理、顺延临时任务、生成今天的计划、恢复没做完的任务。返回要提示用户的信息。"""
        today = date.today()
        try:
            self.store.auto_backup()
        except OSError:
            pass
        moved = S.rollover(self.data, today)
        self._ensure_plan(today)
        sync_added = self.startup_sync_today()
        self._day_timer.start()
        self._timer.start()
        notes = []
        if sync_added:
            notes.append(f"启动同步检查：已将 {sync_added} 项客户表日常任务补进今天的计划和任务表")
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
        self._run_housekeeping()
        self.log_operation("系统", "启动检查", f"补入日常 {sync_added} 项；顺延临时任务 {len(moved)} 项")
        return notes

    def log_operation(self, category, action, detail="", target_id=None):
        try:
            entry = self.store.append_log(action, detail=detail, category=category, target_id=target_id)
        except OSError:
            return None
        return entry

    @staticmethod
    def _log_value(value):
        if value is None or value == "":
            return "空"
        if isinstance(value, bool):
            return "是" if value else "否"
        labels = {"todo": "待开始", "skip": "跳过", "inprogress": "进行中", "done": "完成",
                  "aborted": "中断", "daily": "日常", "temp": "临时"}
        if isinstance(value, str) and value in labels:
            return labels[value]
        if isinstance(value, dict) and "type" in value:
            return S.schedule_text(value)
        if isinstance(value, (list, dict)):
            return str(value)
        return str(value)

    def _diff_detail(self, before, after, labels):
        parts = []
        for key, label in labels.items():
            if key in before and key in after and before[key] != after[key]:
                parts.append(f"{label}：{self._log_value(before[key])} → {self._log_value(after[key])}")
        return "；".join(parts)

    def _run_housekeeping(self):
        removed = 0
        try:
            removed = self.store.cleanup_logs(keep_days=7, today=self.today())
        except OSError:
            pass
        try:
            weekly = self.store.weekly_backup(now=dt.datetime.combine(self.today(), dt.datetime.now().time()))
        except OSError:
            weekly = None
        self._last_weekly_check = time.time()
        if weekly:
            self.log_operation("数据", "每周自动备份", os.path.basename(weekly))
        if removed:
            self.log_operation("数据", "清理过期日志", f"自动删除超过 7 天的日志文件 {removed} 个")

    def startup_sync_today(self):
        """每次启动做一次同步检查：清理旧版本残留在今日计划 removed_sources 里的客户 id，
        把总表中「启用且今天命中规则」的客户全部补进今日计划并关联任务表记录。返回本次补进的新增项数。
        运行中不重复清 removed_sources，不影响用户在任务表手动删除后不立即复活的规则。"""
        today = self.today()
        plan = self._ensure_plan(today)
        due_sources = {c["id"] for c in self.data.get("customers", [])
                       if c.get("enabled", True) and S.is_due(c.get("schedule") or {}, today)}
        removed = list(plan.get("removed_sources") or [])
        kept_removed = [sid for sid in removed if sid not in due_sources]
        if len(kept_removed) != len(removed):
            plan["removed_sources"] = kept_removed
            self.store.save()
        before_ids = {it["id"] for it in plan["items"]}
        self._ensure_plan(today)
        added = sum(1 for it in plan["items"] if it["id"] not in before_ids)
        return added

    def _ensure_plan(self, d):
        plan = S.generate_day(self.data, d)
        before_ids = {it["id"] for it in plan["items"]}
        plan["initialized"] = True
        # 已排进计划的项目不因总表停用/删除/改规则而被自动移走（prune=False），总表启停删只影响后续日期自动排入
        S.sync_daily_items(self.data, d, prune=False)
        if d == self.today():
            # 日常任务只在「当天」自动创建进任务表；未来日期只在计划里预览/存在，不提前建任务记录
            self._sync_tasks_for_plan(d, plan, before_ids)
        return plan

    def _ensure_task_for_item(self, date_iso, it):
        """确保计划项在任务表里有关联任务记录；返回 (task, 是否新建)。"""
        task = self.store.task(it.get("task_id")) if it.get("task_id") else None
        if task is None or task.get("plan_item_id") != it["id"]:
            task = new_task(date_iso, it)
            task["status"] = it.get("status") or "todo"
            self.data["tasks"].append(task)
            self.store.invalidate_tasks()
            it["task_id"] = task["id"]
            self._prepare_task_folder(task)
            return task, True
        return task, False

    def _sync_tasks_for_plan(self, d, plan, before_ids=None):
        """今日计划项与任务表自动同步：今日项建任务记录；裁剪项清理未开始的空记录；顺延占位原项不重复建行。"""
        changed = False
        after_ids = {it["id"] for it in plan["items"]}
        pruned_ids = (set(before_ids or ()) - after_ids)
        items_by_id = {it["id"]: it for p in self.data.get("plans", {}).values() for it in p.get("items", [])}

        # 跨天顺延占位原项的空任务记录一并清掉（只清完全没计时也没截图的 todo 占位，绝不动历史任务）
        carried_ids = {it["id"] for it in items_by_id.values() if it.get("carried_to") and it.get("status") == "todo"}
        if carried_ids or pruned_ids:
            keep = []
            for t in self.data.get("tasks", []):
                pid = t.get("plan_item_id")
                is_empty_placeholder = not t.get("segments") and not t.get("shots") and t.get("status") in ("todo", "skip")
                if is_empty_placeholder and pid in (carried_ids | pruned_ids):
                    if pid in carried_ids and items_by_id[pid].get("task_id") == t["id"]:
                        items_by_id[pid]["task_id"] = None
                    changed = True
                    continue
                keep.append(t)
            if changed:
                self.data["tasks"] = keep
                self.store.invalidate_tasks()

        for it in plan["items"]:
            if it.get("carried_to") and it.get("status") == "todo":
                it["task_id"] = None
                continue
            task, created = self._ensure_task_for_item(d.isoformat(), it)
            changed = changed or created
            for k in ("name", "game", "content", "est_minutes", "icon"):
                if task.get(k) != it.get(k):
                    task[k] = it.get(k)
                    changed = True
            if it.get("status") in ("todo", "skip") and task.get("status") != it["status"] and not task.get("segments"):
                task["status"] = it["status"]
                changed = True
        if changed:
            self.store.save()

    def _check_day(self):
        if time.time() - self._last_weekly_check >= 3600:
            self._run_housekeeping()
        today = date.today()
        if today == self._day:
            return
        self._run_housekeeping()
        self._day = today
        S.rollover(self.data, today)
        self._ensure_plan(today)
        self.store.save()
        self.changed.emit()
        self.log_operation("系统", "跨日切换", f"切换到 {today.isoformat()}，当日计划已更新")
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
    def work_mode(self):
        mode = self.settings.get("work_mode", WORK_MODE_CAPTURE)
        return mode if mode in (WORK_MODE_CAPTURE, WORK_MODE_PURE) else WORK_MODE_CAPTURE

    @property
    def is_pure_mode(self):
        return self.work_mode == WORK_MODE_PURE

    def set_work_mode(self, mode):
        if mode not in (WORK_MODE_CAPTURE, WORK_MODE_PURE) or mode == self.work_mode:
            return
        self.store.set_settings({"work_mode": mode})
        if mode == WORK_MODE_PURE and self.builtin and self.builtin.state in (STATE_RECORDING, "connecting"):
            self.builtin.stop_record()
        cur = self.data.get("current")
        task = self.current_task()
        if mode == WORK_MODE_PURE and cur and task:
            if self.step in (STEP_FIRST, STEP_LAST):
                cur["step"] = STEP_WORK if task.get("segments") else STEP_LOGIN
                self.store.save()
        self.log_operation("设置", "切换代练模式", "不截图录屏模式" if mode == WORK_MODE_PURE else "截图录屏模式")
        self.changed.emit()
        self.taskChanged.emit()
        self.overlay_changed.emit()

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
    def quick_defaults(self, name=""):
        """快速任务的补齐来源：优先同名客户，其次最近一次任务，再退回第一个启用客户。"""
        customers = self.data.get("customers", [])
        key = (name or "").strip().casefold()
        matched = next((c for c in customers if key and c.get("name", "").casefold() == key), None)
        enabled = [c for c in customers if c.get("enabled", True)]
        fallback_c = enabled[0] if enabled else (customers[0] if customers else {})

        def sort_time(t):
            segs = t.get("segments") or []
            return segs[-1][0] if segs and segs[-1] else (t.get("created_at") or "")

        indexed_tasks = list(enumerate(self.data.get("tasks", [])))
        recent = max(indexed_tasks, key=lambda pair: (sort_time(pair[1]), pair[0]), default=(0, {}))[1]
        name0 = (name or "").strip() or matched and matched.get("name") or recent.get("name") or fallback_c.get("name") or "临时客户"
        primary = matched or recent or fallback_c
        game0 = (primary.get("game") or fallback_c.get("game") or (self.store.games() or [""])[0] or "未分类")
        content0 = (primary.get("content") or fallback_c.get("content") or "日常代肝")
        est0 = primary.get("est_minutes") if primary.get("est_minutes") is not None else fallback_c.get("est_minutes")
        icon0 = primary.get("icon") or fallback_c.get("icon") or ""
        amount = parse_price_number((matched or fallback_c).get("price")) if (matched or fallback_c) else None
        if amount is None and recent:
            amount = recent.get("amount")
        return {"name": name0, "game": game0, "content": content0,
                "est_minutes": est0, "icon": icon0, "amount": amount}

    def add_temp(self, d, name, game, content, est=None, icon=None, is_quick=False):
        d = self._as_day(d)
        plan = self._ensure_plan(d)
        defaults = self.quick_defaults(name) if is_quick else {}
        if is_quick:
            name = name or defaults["name"]
            game = game or defaults["game"]
            content = content or defaults["content"]
            est = est if est is not None else defaults["est_minutes"]
            icon = icon or defaults["icon"] or None
        it = new_plan_item("temp", name or "临时任务", game or "", content or "", est,
                           icon=icon, is_quick=is_quick)
        if is_quick and defaults.get("amount") is not None:
            it["amount"] = defaults["amount"]
        it["root_id"] = it["id"]
        plan["items"].append(it)
        task, _ = self._ensure_task_for_item(d.isoformat(), it)
        self.store.save()
        kind = "快速任务" if is_quick else "临时任务"
        self.log_operation("任务", f"新增{kind}",
                           f"{it['name']}｜{it['game']}｜{it['content']}｜计划日期 {d.isoformat()}｜文件夹 {task.get('folder') or ''}",
                           target_id=it["id"])
        self.changed.emit()
        self.taskChanged.emit()
        return it

    def add_quick(self, d, name="", game="", content="", est=None, icon=None):
        return self.add_temp(d, name, game, content, est, icon=icon, is_quick=True)

    def remove_item(self, d, item_id):
        return self.remove_items(d, [item_id]) > 0

    def remove_items(self, d, item_ids):
        """从当日计划移除临时任务项并同步删除任务表关联记录。日常任务不可在计划侧直接删除（请到总表管理）。"""
        d = self._as_day(d)
        plan = self.store.plan(d.isoformat())
        if not plan:
            return 0
        req = set(item_ids or [])
        matched = [it for it in plan["items"] if it["id"] in req]
        temp_items = [it for it in matched if it.get("type") == "temp"]
        skipped_daily = len(matched) - len(temp_items)
        n_items, _nt, _failed = (self._sync_delete(item_refs=[(d.isoformat(), it["id"]) for it in temp_items],
                                                   delete_files=False) if temp_items else (0, 0, 0))
        if skipped_daily and not n_items:
            self.toast.emit("warn", "日常任务不能直接在当日计划里删除，请到「客户表」停用或删除对应客户")
        elif n_items:
            msg = f"已删除 {n_items} 项任务（当日计划与任务表同步移除，文件保留）"
            if skipped_daily:
                msg += f"；{skipped_daily} 项日常任务已跳过（请到客户表管理）"
            self.toast.emit("info", msg)
        return n_items

    def _sync_delete(self, item_refs=None, task_ids=None, delete_files=False):
        """统一同步删除核心：把计划项 id 和任务 id 的双向关联找全后一起从两处移除。
        返回 (移除计划项数, 删除任务记录数, 文件回收失败数)。录像未落盘的保留任务快照供停止回调归档。"""
        iid_set = {iid for _d, iid in (item_refs or [])}
        tid_set = set(task_ids or [])
        for _ in range(4):          # 双向关联扩散直到收敛（一般 1~2 轮就够）
            before = (len(iid_set), len(tid_set))
            for p in self.data.get("plans", {}).values():
                for it in p.get("items", []):
                    if it["id"] in iid_set and it.get("task_id"):
                        tid_set.add(it["task_id"])
                    if it.get("task_id") and it["task_id"] in tid_set:
                        iid_set.add(it["id"])
            for t in self.data.get("tasks", []):
                if t["id"] in tid_set and t.get("plan_item_id"):
                    iid_set.add(t["plan_item_id"])
                if t.get("plan_item_id") in iid_set:
                    tid_set.add(t["id"])
            if (len(iid_set), len(tid_set)) == before:
                break

        removed_tasks = [t for t in self.data.get("tasks", []) if t["id"] in tid_set]
        removed_items_count = sum(1 for p in self.data.get("plans", {}).values()
                                  for it in p.get("items", []) if it["id"] in iid_set)
        if not removed_tasks and not removed_items_count:
            return 0, 0, 0

        if self.current_task() or self.data.get("current"):
            cur = self.data.get("current") or {}
            if cur.get("task_id") in tid_set or cur.get("item_id") in iid_set:
                self.flush_note()
                self.data["current"] = None

        for t in removed_tasks:
            if t["segments"] and t["segments"][-1][1] is None:
                t["segments"][-1][1] = now_iso()
            self._pending_deleted_tasks[t["id"]] = t
            self._maybe_stop_record(t)
        self.data["tasks"] = [t for t in self.data["tasks"] if t["id"] not in tid_set]
        self.store.invalidate_tasks()

        for p in self.data.get("plans", {}).values():
            kept = []
            for it in p.get("items", []):
                if it["id"] in iid_set:
                    if it.get("type") == "daily" and it.get("source_id") and it["source_id"] not in p["removed_sources"]:
                        p["removed_sources"].append(it["source_id"])
                else:
                    kept.append(it)
            p["items"] = kept

        failed = self._recycle_tasks_files(removed_tasks) if delete_files else 0
        self.store.save()
        for t in removed_tasks:
            self.log_operation("任务", "删除任务记录",
                               f"{t.get('name')}｜{t.get('game')}｜{t.get('content')}｜任务日期 {t.get('date')}" +
                               ("｜文件移入回收站" if delete_files else "｜文件保留"),
                               target_id=t.get("id"))
        if not removed_tasks and removed_items_count:
            self.log_operation("任务", "删除计划项", f"同步移除计划项 {removed_items_count} 项")
        self.taskChanged.emit()
        self.changed.emit()
        return removed_items_count, len(removed_tasks), failed

    def _recycle_tasks_files(self, tasks):
        """把指定任务在截图根目录内的文件夹 / 录像文件移入回收站，返回失败处数。"""
        root = self.settings["root_path"]
        failed = 0
        recycled_dirs = []
        for task in tasks:
            folder = task.get("folder")
            if folder and folder not in recycled_dirs and os.path.isdir(folder) and self._inside_roots(folder, [root]):
                if win32util.move_to_recycle_bin(folder):
                    recycled_dirs.append(folder)
                else:
                    failed += 1
        for task in tasks:
            rec = task.get("record_path")
            if not rec or not os.path.isfile(rec):
                continue
            nrec = os.path.normcase(os.path.abspath(rec))
            if any(nrec.startswith(os.path.normcase(os.path.abspath(d)) + os.sep) for d in recycled_dirs):
                continue      # 已在刚才整个回收的文件夹里
            if self._inside_roots(rec, [root]) and not win32util.move_to_recycle_bin(rec):
                failed += 1
        return failed

    PLAN_SORT_MODES = (
        ("status", "未完成优先"),
        ("est_asc", "预计用时：短 → 长"),
        ("est_desc", "预计用时：长 → 短"),
        ("name", "按客户名称排序"),
    )

    def sort_plan(self, d, mode):
        """对计划列表排序（保持同组内原有相对顺序的稳定排序）。mode 见 PLAN_SORT_MODES。"""
        plan = self.plan(self._as_day(d))
        items = plan["items"]
        if mode == "status":
            rank = {"inprogress": 0, "todo": 1, "skip": 3, "aborted": 4, "done": 5}
            items.sort(key=lambda it: rank.get(it["status"], 2))
        elif mode == "est_asc":
            items.sort(key=lambda it: it.get("est_minutes") or 10 ** 9)
        elif mode == "est_desc":
            items.sort(key=lambda it: -(it.get("est_minutes") or 0))
        elif mode == "name":
            items.sort(key=lambda it: it.get("name") or "")
        else:
            return False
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
        task = self.store.task(it.get("task_id")) if it.get("task_id") else None
        if task:
            task["status"] = status
            if task["status"] != "inprogress" and task["segments"] and task["segments"][-1][1] is None:
                task["segments"][-1][1] = now_iso()
        self.store.save()
        self.log_operation("任务", "修改状态", f"{it.get('name')}：状态改为 {self._log_value(status)}", target_id=it.get("id"))
        self.changed.emit()
        self.taskChanged.emit()

    def toggle_skip(self, d, item_id):
        d = self._as_day(d)
        _, it = self.store.plan_item(d.isoformat(), item_id)
        if not it or it["status"] == "inprogress":
            return
        self.set_status(d, item_id, "todo" if it["status"] == "skip" else "skip")

    ITEM_FIELDS = ("name", "game", "content", "est_minutes", "note", "icon", "amount")

    def update_item(self, d, item_id, sync_customer=False, **fields):
        """改计划里某一项的属性。已经开始的任务同步改它的任务记录；日常项可以选择连客户表一起改。"""
        d = self._as_day(d)
        _, it = self.store.plan_item(d.isoformat(), item_id)
        if not it:
            return
        before = copy.deepcopy(it)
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
                    if k in fields and k not in ("note", "amount"):
                        c[k] = fields[k]
        self.store.save()
        detail = self._diff_detail(before, it, {"name": "客户", "game": "游戏", "content": "内容",
                                                 "est_minutes": "预计用时", "amount": "金额", "note": "备注", "icon": "图标"})
        if detail:
            self.log_operation("任务", "修改计划项", f"{it.get('name')}｜{detail}", target_id=it.get("id"))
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
            # 取消完成：计过时的回到进行中（暂停态），没计时过的回到待开始；两处记录保持同步
            it["status"] = "inprogress" if (task and task["segments"]) else "todo"
            if task:
                task["status"] = it["status"]
                if task["segments"] and task["segments"][-1][1] is None:
                    task["segments"][-1][1] = now_iso()
            if is_current and self.data.get("current"):
                self.data["current"]["step"] = (STEP_WORK if task and task["segments"]
                                                else (STEP_LOGIN if self.is_pure_mode else STEP_FIRST))
        else:
            task, _ = self._ensure_task_for_item(d.isoformat(), it)
            if task["segments"] and task["segments"][-1][1] is None:
                task["segments"][-1][1] = now_iso()
            task["status"] = "done"
            it["status"] = "done"
            if is_current:
                self._maybe_stop_record(task)
                self._assign_record(task)
                self.data["current"]["step"] = STEP_DONE
        self.store.save()
        self.log_operation("任务", "勾选完成" if it["status"] == "done" else "取消完成",
                           f"{it.get('name')}｜{it.get('game')}｜{it.get('content')}", target_id=it.get("id"))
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
        linked = self.store.task(it.get("task_id")) if it.get("task_id") else None
        if linked and linked.get("plan_item_id") == it["id"] and (
                it["status"] == "inprogress" or not linked.get("segments")):
            task = linked
            task["status"] = "inprogress"
        else:
            task = new_task(d.isoformat(), it)
            self.data["tasks"].append(task)
            self.store.invalidate_tasks()
            it["task_id"] = task["id"]
            self._prepare_task_folder(task)
        it["status"] = "inprogress"
        self.data["current"] = {"date": d.isoformat(), "item_id": it["id"], "task_id": task["id"],
                                "step": STEP_LOGIN if not task["segments"] else STEP_WORK}
        self.store.save()
        self.log_operation("任务", "开始任务", f"{it.get('name')}｜{it.get('game')}｜{it.get('content')}", target_id=task["id"])
        self.changed.emit()
        self.taskChanged.emit()
        return task

    def next_step(self):
        """截图录屏：上号 → 首图（自动录制）→ 代练中 → 尾图 → 完成；
        不截图录屏：上号 → 代练中 → 完成（步骤中不含截图与录屏）。"""
        step = self.step
        if self.is_pure_mode:
            if step in (STEP_LOGIN, STEP_FIRST):
                self._set_step(STEP_WORK)
                if not self.is_running():
                    self._start_segment()
            elif step in (STEP_WORK, STEP_LAST):
                self.finish()
            return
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

    def take_shot(self, kind, label="", region=None):
        task = self.current_task()
        if not task:
            self.toast.emit("warn", "先在列表里选一个任务点开始")
            return None
        if self.is_pure_mode and kind in (KIND_FIRST, KIND_MID, KIND_LAST):
            self.toast.emit("info", "当前为「不截图录屏模式」，步骤中不截图；可使用「随时截图」（默认 Alt+4）")
            return None
        if self.step in (None, STEP_LOGIN, STEP_DONE):
            self.toast.emit("warn", "请先完成「上号」，进入首图步骤后再截图")
            return None
        if region is None:
            region = bool(self.settings.get("region_capture", True))
        if not task["folder"]:
            task["folder"] = naming.task_folder(self.settings["root_path"], task)
        when = dt.datetime.now()
        if region:
            if self._picker is not None:
                self.toast.emit("warn", "正在框选截图，请先确认或按 Esc 取消")
                return None

            def save_crop(crop):
                self._check_disk_space(task["folder"])
                path = capture.save_shot(task["folder"], kind, label, crop, when)
                self._record_saved_shot(task, kind, label, when, path)
            return self._begin_region_pick(hide_main=False, on_confirmed=save_crop)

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
            self._check_disk_space(task["folder"])
            path = capture.save_shot(task["folder"], kind, label, image, when)
        finally:
            if hide:
                self.overlay.set_capture_hidden(False)
        self._record_saved_shot(task, kind, label, when, path)

    def _record_saved_shot(self, task, kind, label, when, path):
        task["shots"].append({"kind": kind, "label": label, "time": when.isoformat(), "path": path})
        cur = self.current_task()
        if kind == KIND_LAST and cur and cur["id"] == task["id"] and self.step in (STEP_FIRST, STEP_WORK):
            self._set_step(STEP_LAST)     # 首图不自动推进：可能要连着截好几张，由用户点"下一步"
        self._assign_record(task)
        self.store.save()
        self.log_operation("任务", f"保存{kind}", f"{task.get('name')}｜{os.path.basename(path)}", target_id=task.get("id"))
        self.taskChanged.emit()
        self.toast.emit("info", f"已保存 {os.path.basename(path)}")

    # ---------- 框选 / 随时截图 ----------
    def _begin_region_pick(self, hide_main=False, on_confirmed=None):
        if self._picker is not None:
            self.toast.emit("warn", "正在框选截图，请先确认或按 Esc 取消")
            return None
        ov_vis = bool(self.overlay is not None and self.overlay.isVisible())
        win = self.main_window
        main_vis = bool(hide_main and win is not None and win.isVisible())
        if ov_vis:
            self.overlay.hide()
        if main_vis:
            win.hide()
        QTimer.singleShot(150 if (ov_vis or main_vis) else 0,
                          lambda: self._open_picker(ov_vis, main_vis, on_confirmed))
        return True

    def _open_picker(self, ov_vis, main_vis, on_confirmed):
        def restore():
            if ov_vis and self.overlay is not None:
                self.overlay.show()
            if main_vis and self.main_window is not None:
                self.main_window.show()

        try:
            image, origin = capture.grab_desktop()
        except Exception as e:
            restore()
            self.toast.emit("error", f"截图失败：{e}")
            return
        if image is None or image.isNull() or origin is None:
            restore()
            self.toast.emit("error", "截图失败：没有可用的屏幕")
            return

        from ui.region_select import RegionSelector
        picker = RegionSelector(image, origin)
        self._picker = picker

        def done():
            if self._picker is picker:
                self._picker = None
            restore()

        def on_ok(global_rect):
            out_image = getattr(picker, "output_image", None)
            done()
            local = global_rect.translated(-origin) if global_rect is not None else None
            crop = out_image or capture.crop_image(image, local)
            if crop is None:
                self.toast.emit("warn", "框选范围太小，未保存截图")
                return
            if on_confirmed is not None:
                on_confirmed(crop)

        def on_cancel():
            done()
            self.toast.emit("info", "已取消截图")

        picker.confirmed.connect(on_ok)
        picker.cancelled.connect(on_cancel)
        picker.show()
        picker.raise_()
        picker.activateWindow()
        return True

    def shot_anywhere(self):
        """随时截图：不要求有进行中的任务，框选后弹窗选择保存到哪个任务文件夹。"""
        return self._begin_region_pick(
            hide_main=True,
            on_confirmed=lambda crop: self._prompt_shot_target(crop, dt.datetime.now()))

    def _prompt_shot_target(self, image, when):
        from PySide6.QtWidgets import QDialog
        from ui.dialogs import ShotTargetDialog
        from ui.shell import exec_dialog
        parent = self.main_window if (self.main_window is not None and self.main_window.isVisible()) else None
        dlg = ShotTargetDialog(parent, self, image)
        if exec_dialog(dlg) == QDialog.DialogCode.Accepted:
            return self.save_shot_to_folder(image, dlg.folder(), label=dlg.label(),
                                            task=dlg.selected_task(), when=when,
                                            copy=dlg.copy_to_clipboard())
        self.toast.emit("info", "已取消保存截图")
        return None

    def shot_target_options(self, limit=120):
        """随时截图可选的任务文件夹：当前任务置顶，其余按日期从新到旧。"""
        cur = self.current_task()
        cur_id = cur["id"] if cur else None
        tasks = [t for t in self.data.get("tasks", []) if t]
        tasks.sort(key=lambda t: (t.get("date") or "", t.get("created_at") or ""), reverse=True)
        tasks.sort(key=lambda t: 1 if t["id"] == cur_id else 0, reverse=True)
        out, seen = [], set()
        for t in tasks[:limit]:
            folder = t.get("folder") or naming.task_folder(self.settings["root_path"], t)
            key = os.path.normcase(os.path.abspath(folder))
            if key in seen:
                continue
            seen.add(key)
            sub = " · ".join(p for p in (t.get("game"), t.get("content")) if p)
            day = (t.get("date") or "")[5:]
            text = f"{day}  {t.get('name') or '未命名'}" + (f"  {sub}" if sub else "")
            if t["id"] == cur_id:
                text = "【当前】" + text
            out.append({"task": t, "folder": folder, "text": text, "key": key})
        return out

    def save_shot_to_folder(self, image, folder, label="", task=None, when=None, copy=False):
        """把随时截图存进指定文件夹；匹配到任务时同时记入该任务的截图列表（kind='截图'，不参与首/尾图合并）。"""
        if image is None or image.isNull() or not folder:
            self.toast.emit("error", "截图保存失败：图像或文件夹无效")
            return None
        when = when or dt.datetime.now()
        self._check_disk_space(folder)
        try:
            target_dir = self._ensure_task_folder(task) if task is not None else folder
            os.makedirs(target_dir, exist_ok=True)
            path = capture.save_shot(target_dir, "截图", label, image, when)
        except OSError as e:
            self.toast.emit("error", f"截图保存失败：{e}")
            return None
        if task is not None:
            task["shots"].append({"kind": "截图", "label": label, "time": when.isoformat(), "path": path})
            self.store.save()
            self.taskChanged.emit()
            self.changed.emit()
        if copy:
            capture.copy_image(path)
        self.toast.emit("done", f"截图已保存到「{os.path.basename(target_dir)}」"
                                + ("，已复制到剪贴板" if copy else ""))
        return path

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

    def _recording_task(self, task, client=None):
        """当前录制是否算这个任务的（工具开的，或在任务里手动开录的）。"""
        client = client if client is not None else self.obs
        return bool(client and task and self._recording_task_id in (None, task["id"]))

    def _pause_record_for(self, task):
        if self.is_pure_mode:
            return
        if self.settings.get("record_backend") == "builtin":
            b = self.builtin
            if (b and self._builtin_task_id in (None, task["id"] if task else None)
                    and b.state == STATE_RECORDING and not b.record_paused):
                b.pause_record()
            return
        if (self._recording_task(task) and self.obs.state == STATE_RECORDING
                and not self.obs.record_paused):
            self.obs.pause_record()

    def _resume_record_for(self, task):
        if self.is_pure_mode:
            return
        if self.settings.get("record_backend") == "builtin":
            b = self.builtin
            if (b and self._builtin_task_id in (None, task["id"] if task else None)
                    and b.state == STATE_RECORDING and b.record_paused):
                b.resume_record()
            return
        if (self._recording_task(task) and self.obs.state == STATE_RECORDING
                and self.obs.record_paused):
            self.obs.resume_record()

    def set_note(self, text):
        """备注先立刻写进内存（切任务/刷新都能马上读到），停止输入 700ms 后再落盘，避免每敲一个字母全量写 JSON。"""
        task = self.current_task()
        if task:
            task["note"] = text
        item = self.current_item()
        if item:
            item["note"] = text
        self._note_dirty = True
        self._note_timer.start()

    def flush_note(self):
        if self._note_timer.isActive():
            self._note_timer.stop()
        if self._note_dirty:
            self._note_dirty = False
            self.store.save()

    def _check_disk_space(self, folder):
        thr = float(self.settings.get("min_free_disk_gb", 5) or 0)
        if thr <= 0:
            return True
        free = capture.disk_free_gb(folder)
        if free < thr:
            now = time.time()
            if now - self._last_disk_warn >= 600:      # 10 分钟内最多提醒一次，避免刷屏
                self._last_disk_warn = now
                self.toast.emit("warn", f"磁盘剩余空间只剩 {free:.1f} GB（预警线 {thr:g} GB），建议清理旧截图 / 录像")
            return False
        return True

    def _check_overtime(self, task):
        est = task.get("est_minutes") or 0
        if not est or est <= 0 or not self.settings.get("overtime_remind", True):
            return
        tid = task["id"]
        secs = self.elapsed_seconds()
        if secs >= est * 60 and tid not in self._overtime_warned:
            self._overtime_warned.add(tid)
            self.toast.emit("warn", f"「{task['name']} · {task['content']}」已超过预计用时 {est} 分钟")
            try:
                from PySide6.QtWidgets import QApplication
                QApplication.beep()
            except Exception:
                pass
        elif secs < est * 60 and tid in self._overtime_warned:
            self._overtime_warned.discard(tid)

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

    def _inside_roots(self, path, roots):
        if not path:
            return False
        try:
            rp = os.path.normcase(os.path.realpath(path))
            for r in roots:
                if not r:
                    continue
                rr = os.path.normcase(os.path.realpath(r))
                if rp != rr and os.path.commonpath([rp, rr]) == rr:
                    return True
        except (OSError, ValueError):
            pass
        return False

    def remove_shot(self, task_id, index, delete_file=False):
        task = self.store.task(task_id)
        if not task or not (0 <= index < len(task["shots"])):
            return
        path = task["shots"][index].get("path")
        if delete_file and path and os.path.exists(path):
            if self._inside_roots(path, [self.settings["root_path"], task.get("folder")]):
                if win32util.move_to_recycle_bin(path):
                    self.toast.emit("done", "截图文件已移入回收站")
                else:
                    self.toast.emit("warn", "文件移入回收站失败，只移除了记录（原文件仍在磁盘）")
            else:
                self.toast.emit("warn", "文件不在截图根目录内，为安全起见只移除了记录")
        task["shots"].pop(index)
        self.store.save()
        self.taskChanged.emit()
        self.changed.emit()

    def delete_task(self, task_id, delete_files=False):
        """删除任务表中的一条记录，并同步从当日计划移除对应项。delete_files=True 时根目录内文件移入回收站。"""
        return self.delete_tasks([task_id], delete_files=delete_files) > 0

    def delete_tasks(self, task_ids, delete_files=False):
        """批量删除任务表记录，并同步从当日计划移除对应计划项。返回删除的任务记录数。"""
        id_set = set(task_ids or [])
        _ni, n_tasks, failed = self._sync_delete(item_refs=None, task_ids=list(id_set), delete_files=delete_files)
        if not n_tasks:
            return 0
        head = "任务记录已删除" if n_tasks == 1 else f"已删除 {n_tasks} 条任务记录"
        if _ni > 0:
            head += "，已同步移出当日计划"
        if failed:
            self.toast.emit("warn", head + f"（但有 {failed} 处文件没能移入回收站，保留在磁盘）")
        else:
            self.toast.emit("info", head + ("，文件已移入回收站" if delete_files else "，截图与录像文件保留"))
        return n_tasks

    # ---------- 截图清理 ----------
    def scan_cleanup(self, mode=0, days=30):
        """预览清理范围（不改动任何文件）。返回 {files: [...], folders: [...], bytes: N}。
        mode 0 = N 天前日期目录里的原图/录像（保留合并_*.png）；mode 1 = N 天前的整个日期任务子文件夹；mode 2 = 孤儿文件夹。"""
        root = self.settings["root_path"]
        cutoff = self.today() - timedelta(days=max(0, int(days)))
        files, folders, total = [], [], 0
        date_re = re.compile(r"^\d{4}-\d{2}-\d{2}$")

        def dir_size(p):
            s = 0
            for dp, _dn, fn in os.walk(p):
                for name in fn:
                    try:
                        s += os.path.getsize(os.path.join(dp, name))
                    except OSError:
                        pass
            return s

        known_folders = {os.path.normcase(os.path.abspath(t["folder"]))
                         for t in self.data.get("tasks", []) if t.get("folder")}
        for dp in self._all_child_task_dirs(root):
            parent_date = os.path.basename(os.path.dirname(dp))
            is_old_date = bool(date_re.match(parent_date)) and dt.date.fromisoformat(parent_date) < cutoff
            is_task_folder = os.path.normcase(os.path.abspath(dp)) in known_folders
            if mode == 0 and is_old_date:
                for p in self._walk_files(dp):
                    if os.path.basename(p).startswith("合并_") and p.lower().endswith(".png"):
                        continue
                    files.append(p)
                    try:
                        total += os.path.getsize(p)
                    except OSError:
                        pass
            elif mode == 1 and is_old_date:
                folders.append(dp)
                total += dir_size(dp)
            elif mode == 2 and date_re.match(parent_date) and not is_task_folder:
                # 只把不在任何任务目录链路上的目录视为孤儿（父目录已算孤儿就不重复收子目录）
                ap = os.path.normcase(os.path.abspath(dp))
                if not any(ap.startswith(os.path.normcase(os.path.abspath(f)) + os.sep) for f in folders):
                    folders.append(dp)
                    total += dir_size(dp)
        return {"mode": mode, "days": days, "files": files, "folders": folders, "bytes": total}

    def _all_child_task_dirs(self, root):
        """遍历 <根目录>/<日期或目录>/<子目录> 两级目录（跳过客不相关顶层目录）。"""
        if not root or not os.path.isdir(root):
            return []
        out = []
        for d1 in sorted(os.listdir(root)):
            p1 = os.path.join(root, d1)
            if not os.path.isdir(p1) or d1 == "录屏":
                continue
            for d2 in sorted(os.listdir(p1)):
                p2 = os.path.join(p1, d2)
                if os.path.isdir(p2):
                    out.append(p2)
        return out

    @staticmethod
    def _walk_files(folder):
        out = []
        for dp, _dn, fn in os.walk(folder):
            for name in fn:
                out.append(os.path.join(dp, name))
        return out

    def execute_cleanup(self, plan):
        """按 scan_cleanup 的结果把文件 / 文件夹移入回收站，并清理任务记录里指向已删文件的引用。返回 (成功数, 总数)。"""
        files, folders = list(plan.get("files") or []), list(plan.get("folders") or [])
        moved, total = 0, len(files) + len(folders)
        removed_files = set()
        removed_folders = []
        for p in files:
            if os.path.exists(p) and win32util.move_to_recycle_bin(p):
                moved += 1
                removed_files.add(os.path.normcase(os.path.abspath(p)))
        for f in folders:
            if os.path.isdir(f) and win32util.move_to_recycle_bin(f):
                moved += 1
                removed_folders.append(os.path.normcase(os.path.abspath(f)))

        for t in self.data.get("tasks", []):
            t["shots"] = [s for s in t.get("shots", [])
                          if os.path.normcase(os.path.abspath(s.get("path") or "")) not in removed_files
                          and not any(os.path.normcase(os.path.abspath(s.get("path") or "")).startswith(rf + os.sep)
                                      for rf in removed_folders)]
            rec = t.get("record_path") or ""
            nrec = os.path.normcase(os.path.abspath(rec))
            if rec and (nrec in removed_files or any(nrec.startswith(rf + os.sep) for rf in removed_folders)):
                t["record_path"] = None
            tf = os.path.normcase(os.path.abspath(t["folder"])) if t.get("folder") else ""
            if tf and any(tf == rf or tf.startswith(rf + os.sep) for rf in removed_folders):
                t["folder"] = None
        self.store.save()
        self.taskChanged.emit()
        self.changed.emit()
        self.toast.emit("done" if moved == total else "warn", f"已把 {moved} 项移入回收站" + (f"（共 {total} 项，部分失败）" if moved != total else ""))
        return moved, total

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
        self.flush_note()
        self.store.save()
        self.log_operation("任务", "完成任务", f"{task.get('name')}｜{task.get('game')}｜{task.get('content')}", target_id=task["id"])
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
        self.log_operation("任务", "中断任务", f"{task.get('name')}｜{task.get('content')}", target_id=task["id"])
        self.close_current()
        self.toast.emit("info", f"「{task['content']}」已标记为中断，用时已记入任务表")

    def close_current(self):
        self.data["current"] = None
        self.store.save()
        self.taskChanged.emit()
        self.changed.emit()

    # ---------- 任务表 ----------
    TASK_FIELDS = ("name", "game", "content", "type", "is_quick", "note", "date", "est_minutes", "icon", "amount")

    def update_task(self, task_id, sync_customer=False, **fields):
        """改任务表里的一行，并把关联计划项、可选的客户表属性一并同步。"""
        task = self.store.task(task_id)
        if not task:
            return
        before = copy.deepcopy(task)
        old_date = task["date"]
        _, item = self.store.plan_item(old_date, task["plan_item_id"])
        for k in self.TASK_FIELDS:
            if k in fields:
                task[k] = fields[k]
        if "status" in fields:
            task["status"] = fields["status"]
            if task["status"] != "inprogress" and task["segments"] and task["segments"][-1][1] is None:
                task["segments"][-1][1] = now_iso()
        if "segments" in fields:
            task["segments"] = [list(s) for s in fields["segments"]]
            if task["segments"] and task["segments"][-1][1] is None and task["status"] != "inprogress":
                task["segments"][-1][1] = now_iso()
        if item is not None and item.get("task_id") == task_id:
            for k in ("name", "game", "content", "note", "est_minutes", "icon", "amount", "type", "is_quick"):
                if k in fields:
                    item[k] = fields[k]
            if any(k in fields for k in ("name", "game", "content", "est_minutes", "icon")):
                item["custom"] = not sync_customer
            if "status" in fields and task["status"] in ("todo", "skip", "inprogress", "done", "aborted"):
                item["status"] = task["status"]
        if sync_customer and task.get("type") == "daily" and task.get("source_id"):
            c = self.store.customer(task["source_id"])
            if c:
                for k in ("name", "game", "content", "est_minutes", "icon"):
                    if k in fields:
                        c[k] = fields[k]
        self.store.save()
        after = dict(task)
        if "segments" in fields:
            before["segments"] = f"{len(before.get('segments') or [])} 段"
            after["segments"] = f"{len(task.get('segments') or [])} 段"
        detail = self._diff_detail(before, after, {
            "name": "客户", "game": "游戏", "content": "内容", "date": "日期", "amount": "金额",
            "status": "状态", "note": "备注", "est_minutes": "预计用时", "type": "类型",
            "is_quick": "快速任务", "segments": "时间段"})
        if detail:
            self.log_operation("任务", "修改任务", f"{task.get('name')}｜{detail}", target_id=task_id)
        self.changed.emit()
        if self.current_task() and self.current_task()["id"] == task_id:
            self.taskChanged.emit()

    def set_task_done(self, task_id, done):
        """任务表里的勾选框：勾上 = 完成，取消 = 回到进行中（从未计时的回到待开始）。"""
        task = self.store.task(task_id)
        if not task:
            return
        next_st = "done" if done else ("inprogress" if task.get("segments") else "todo")
        self.update_task(task_id, status=next_st)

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
            self.toast.emit("warn", f"还没有{kind}，先截一张再合并")
            return None
        valid = [s for s in shots if os.path.isfile(s.get("path") or "")]
        missing = len(shots) - len(valid)
        if not valid:
            self.toast.emit("error", "合并失败：截图文件都已找不到（可能被移动或清理）")
            return None
        labels = [s["label"] or naming.default_label(kind, dt.datetime.fromisoformat(s["time"]))
                  for s in valid]
        folder = self._ensure_task_folder(task)
        out = os.path.join(folder, f"合并_{kind}.png")
        s = self.settings
        parts = capture.merge_images_multi(
            [x["path"] for x in valid], labels, out,
            max_width=int(s.get("merge_width", 0) or 0),
            auto_split=bool(s.get("merge_auto_split", True)),
            max_height=int(s.get("merge_max_height", 8000) or 8000))
        if not parts:
            self.toast.emit("error", "合并失败：截图处理出错")
            return None
        path = parts[0]
        task["merged_first" if kind == KIND_FIRST else "merged_last"] = path
        task["merged_parts_" + ("first" if kind == KIND_FIRST else "last")] = parts
        self.store.save()
        self.log_operation("任务", f"合并{kind}", f"{task.get('name')}｜{len(valid)} 张 → {os.path.basename(path)}", target_id=task.get("id"))
        msg = f"已合并 {len(valid)} 张{kind}"
        if len(parts) > 1:
            msg += f"（超长拆成 {len(parts)} 张）"
        if missing:
            msg += f"，{missing} 张原图缺失未拼入"
            self.toast.emit("warn", msg)
        elif s["auto_copy_merged"]:
            copied = capture.copy_image(path) if len(parts) == 1 else capture.copy_images_or_files(parts)
            self.toast.emit("info", msg + ("并复制到剪贴板" if copied and len(parts) == 1 else
                                            ("（多张文件已复制，可直接粘贴发送）" if copied else "")))
        else:
            self.toast.emit("info", msg)
        self.taskChanged.emit()
        self.changed.emit()
        return path

    # ---------- 客户表 ----------
    def save_customer(self, form, cid=None):
        if cid:
            c = self.store.customer(cid)
            if not c:
                return None
            before = copy.deepcopy(c)
            c.update(form)
            action = "修改客户"
        else:
            c = new_customer(form["name"], form["game"], form["content"], form["schedule"],
                             form.get("est_minutes"), form.get("price", ""), form.get("contact", ""),
                             form.get("account_note", ""), form.get("note", ""), form.get("icon", ""))
            c["order"] = len(self.data["customers"])
            self.data["customers"].append(c)
            before = None
            action = "新增客户"
        self._ensure_plan(self.today())
        self.store.save()
        if before is None:
            detail = f"{c['name']}｜{c['game']}｜{c['content']}｜{S.schedule_text(c['schedule'])}｜价格 {c.get('price') or '未填'}"
        else:
            detail = self._diff_detail(before, c, {
                "name": "客户", "game": "游戏", "content": "内容", "schedule": "周期",
                "est_minutes": "预计用时", "price": "价格", "contact": "联系方式",
                "note": "备注", "enabled": "启用"}) or "无字段变化"
        self.log_operation("客户", action, detail, target_id=c["id"])
        self.changed.emit()
        return c

    def delete_customer(self, cid):
        target = self.store.customer(cid)
        self.data["customers"] = [c for c in self.data["customers"] if c["id"] != cid]
        self._ensure_plan(self.today())
        self.store.save()
        if target:
            self.log_operation("客户", "删除客户", f"{target['name']}｜{target['game']}｜{target['content']}", target_id=cid)
        self.changed.emit()

    def set_customer_enabled(self, cid, enabled):
        c = self.store.customer(cid)
        if c:
            c["enabled"] = bool(enabled)
            self._ensure_plan(self.today())
            self.store.save()
            self.log_operation("客户", "启用客户" if enabled else "停用客户",
                               f"{c['name']}｜{c['game']}", target_id=cid)
            self.changed.emit()

    def clone_customer(self, cid):
        """复制一个客户作为新客户（新 id、排在末尾），用于同游戏开新老板单。"""
        src = self.store.customer(cid)
        if not src:
            return None
        c = copy.deepcopy(src)
        c["id"] = uid()
        c["order"] = len(self.data["customers"])
        c["enabled"] = True
        c["created_at"] = now_iso()
        self.data["customers"].append(c)
        self._ensure_plan(self.today())
        self.store.save()
        self.log_operation("客户", "复制客户", f"由「{src['name']}」复制为「{c['name']}」", target_id=c["id"])
        self.changed.emit()
        return c

    # ---------- 计划复用 ----------
    def copy_plan_items(self, src_day, dst_day, temp_only=True, dedup=True):
        """把 src_day 未完成（todo / inprogress）的项复制到 dst_day，统一以 todo 临时项落位。返回复制数量。"""
        src_day, dst_day = self._as_day(src_day), self._as_day(dst_day)
        src_items = list(self.preview_plan(src_day)["items"])
        dst_plan = self.plan(dst_day)
        existing = {(it.get("name"), it.get("content"), it.get("game")) for it in dst_plan["items"]}
        added = 0
        for it in src_items:
            if it.get("status") not in ("todo", "inprogress"):
                continue
            if temp_only and it.get("type") != "temp":
                continue
            key = (it.get("name"), it.get("content"), it.get("game"))
            if dedup and key in existing:
                continue
            new = new_plan_item("temp", it.get("name"), it.get("game"), it.get("content"),
                                it.get("est_minutes"), icon=it.get("icon"), is_quick=it.get("is_quick", False))
            new["root_id"] = new["id"]
            new["note"] = it.get("note") or ""
            new["amount"] = it.get("amount")
            dst_plan["items"].append(new)
            self._ensure_task_for_item(dst_day.isoformat(), new)
            existing.add(key)
            added += 1
        self.store.save()
        self.changed.emit()
        if added:
            self.toast.emit("done", f"已复制 {added} 项到 {dst_day:%Y-%m-%d}")
        else:
            self.toast.emit("info", "没有可复制的项（来源为空或目标日期已有同名项）")
        return added

    def clone_item(self, d, item_id, dst_day=None):
        """复制单项：dst_day 为 None 时克隆到今天列表末尾（「再来一单」），否则克隆到指定日期。"""
        d = self._as_day(d)
        _plan, src = self.store.plan_item(d.isoformat(), item_id)
        if not src:
            return None
        dst_day = self._as_day(dst_day) if dst_day is not None else d
        dst_plan = self.plan(dst_day)
        new = new_plan_item("temp", src.get("name"), src.get("game"), src.get("content"),
                            src.get("est_minutes"), icon=src.get("icon"), is_quick=src.get("is_quick", False))
        new["root_id"] = new["id"]
        new["note"] = src.get("note") or ""
        new["amount"] = src.get("amount")
        dst_plan["items"].append(new)
        self._ensure_task_for_item(dst_day.isoformat(), new)
        self.store.save()
        self.changed.emit()
        return new

    # ---------- 网页视频控制 ----------
    def _media_ctrl(self):
        if self._media is None:
            from .media_control import MediaController
            self._media = MediaController(self)
            self._media.feedback.connect(lambda lvl, text: self.toast.emit(lvl, text))
        return self._media

    def control_video(self, action):
        s = self.settings
        self._media_ctrl().control(
            action,
            seek_seconds=float(s.get("video_seek_seconds", 10) or 10),
            target_app=s.get("video_target_app", "") or "",
            toast_enabled=bool(s.get("video_show_toast", True)),
            keyboard_fallback=bool(s.get("video_keyboard_fallback", True)))
        return True

    def refresh_video_sessions(self):
        """后台线程列一次系统媒体会话，结果通过 videoSessionsFound 信号回到主线程。"""
        def run():
            from .media_control import PowerShellMediaWorker
            try:
                w = PowerShellMediaWorker()
                try:
                    resp = w.request({"cmd": "list", "seconds": 0, "app": ""})
                finally:
                    w.close()
                self.videoSessionsFound.emit(resp.get("sessions") or [])
            except Exception:
                self.videoSessionsFound.emit([])
        threading.Thread(target=run, name="gsmtc-list", daemon=True).start()

    # ---------- OBS / 任务文件夹 ----------
    def ensure_day_folder(self, day):
        d = self._as_day(day)
        folder = naming.day_folder(self.settings["root_path"], d.isoformat())
        os.makedirs(folder, exist_ok=True)
        return folder

    def _prepare_task_folder(self, task):
        try:
            folder = self._ensure_task_folder(task)
            return folder
        except OSError as e:
            self.toast.emit("warn", f"任务文件夹创建失败：{e}")
            return None

    def _ensure_task_folder(self, task):
        if not task.get("folder"):
            base = naming.task_folder(self.settings["root_path"], task)
            candidate = base
            used = {os.path.normcase(os.path.abspath(t["folder"])) for t in self.data.get("tasks", [])
                    if t is not task and t.get("folder")}
            n = 2
            while os.path.normcase(os.path.abspath(candidate)) in used:
                candidate = f"{base}_{n}"
                n += 1
            task["folder"] = candidate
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
        if self.is_pure_mode:
            self.toast.emit("info", "「不截图录屏模式」下不启用录屏；需要截图可随时点「随时截图」")
            return
        if self.settings.get("record_backend") == "builtin":
            self.toggle_builtin_record()
            return
        if not self.obs:
            return
        if self.obs.state == STATE_RECORDING:
            self.obs.stop_record()
            return
        if self.obs.state != STATE_CONNECTED:
            self.toast.emit("warn", f"{self.obs.state_text}，还录不了")
            return
        task = self.current_task()
        self._recording_task_id = task["id"] if task else None
        if task:
            task["record_started_by_tool"] = True
            try:
                self._ensure_task_folder(task)
            except OSError as e:
                self.toast.emit("warn", f"任务文件夹创建失败：{e}")
            self._check_disk_space(self.settings["root_path"])
            self.store.save()
        self.obs.start_record()

    # ---------- 内置录屏 ----------
    def toggle_builtin_record(self):
        if self.is_pure_mode:
            self.toast.emit("info", "「不截图录屏模式」下不启用录屏")
            return
        b = self.builtin_recorder()
        if b.state in (STATE_RECORDING, "connecting") or getattr(b, "_stopping", False):
            b.stop_record()
            return
        self._start_builtin_flow(force_pick=False)

    def _start_builtin_flow(self, force_pick=False):
        s = self.settings
        source = s.get("recorder_source", rec_mod.REC_MONITOR)
        if source not in (rec_mod.REC_REGION, rec_mod.REC_WINDOW, rec_mod.REC_GAME, rec_mod.REC_MONITOR):
            source = rec_mod.REC_MONITOR
        rect = s.get("recorder_region")
        if source == rec_mod.REC_REGION and (force_pick or not rect or s.get("recorder_region_ask")):
            self.pick_recorder_region(lambda r: self._begin_builtin_record(source, r))
            return True
        return self._begin_builtin_record(source, rect)

    def _begin_builtin_record(self, source, rect=None):
        if self.is_pure_mode:
            return False
        b = self.builtin_recorder()
        s = self.settings
        task = self.current_task()
        try:
            folder = self._ensure_task_folder(task) if task else os.path.join(
                s["root_path"], "录屏", dt.date.today().isoformat())
            os.makedirs(folder, exist_ok=True)
        except OSError as e:
            self.toast.emit("warn", f"录像目录创建失败：{e}")
            return False
        self._check_disk_space(folder)
        name = f"录屏_{dt.datetime.now():%H-%M-%S}.mp4"
        out_path = self._unique_path(folder, name)
        hwnd, title, exe = 0, "", ""
        if source == rec_mod.REC_WINDOW:
            hwnd, title, exe = (int(s.get("recorder_target_hwnd") or 0), s.get("recorder_target_title") or "",
                                s.get("recorder_target_exe") or "")
            if not hwnd and not title:
                self.toast.emit("warn", "请先在录屏设置里选择一个窗口")
                return False
        elif source == rec_mod.REC_GAME:
            hwnd, title, exe = (int(s.get("recorder_game_hwnd") or 0), s.get("recorder_game_title") or "",
                                s.get("recorder_game_exe") or "")
            if not hwnd and not exe:
                self.toast.emit("warn", "请先在录屏设置里选择要录制的游戏")
                return False
        self._builtin_task_id = task["id"] if task else None
        if task:
            task["record_started_by_builtin"] = True
            task["record_path"] = out_path
            self.store.save()
            self.taskChanged.emit()
        ok = b.start_record(
            out_path, source=source, quality=s.get("recorder_quality", "1080p"),
            encoder=s.get("recorder_encoder", "libx264"), fps=int(s.get("recorder_fps", 30) or 30),
            rect=rect, monitor_index=int(s.get("recorder_monitor_index", 0) or 0),
            target_hwnd=hwnd, target_title=title, target_exe=exe,
            hide_overlay=bool(s.get("recorder_hide_overlay", False)), overlay=self.overlay)
        if not ok:
            self._builtin_task_id = None
            if task and not os.path.isfile(out_path):
                task["record_path"] = None
                task["record_started_by_builtin"] = False
                self.store.save()
        return ok

    def _on_builtin_start_failed(self, _msg):
        task = self.store.task(self._builtin_task_id) if self._builtin_task_id else None
        if task and task.get("record_path") and not os.path.isfile(task["record_path"]):
            task["record_path"] = None
        if task:
            task["record_started_by_builtin"] = False
            self.store.save()
            self.taskChanged.emit()

    def pick_recorder_region(self, on_rect):
        """弹出纯框选层选录制区域；确认后保存到设置并回调 (x, y, w, h)。"""
        if self._rec_picker is not None or self._picker is not None:
            self.toast.emit("warn", "正在框选，请先确认或按 Esc 取消")
            return False
        ov_vis = bool(self.overlay is not None and self.overlay.isVisible())
        if ov_vis:
            self.overlay.hide()
        QTimer.singleShot(150 if ov_vis else 0, lambda: self._open_rec_picker(ov_vis, on_rect))
        return True

    def _open_rec_picker(self, ov_vis, on_rect):
        def restore():
            if ov_vis and self.overlay is not None:
                self.overlay.show()

        try:
            image, origin = capture.grab_desktop()
        except Exception as e:
            restore()
            self.toast.emit("error", f"框选失败：{e}")
            return
        if image is None or image.isNull() or origin is None:
            restore()
            self.toast.emit("error", "框选失败：没有可用的屏幕")
            return
        from ui.region_select import RegionSelector
        picker = RegionSelector(image, origin, simple=True)
        self._rec_picker = picker

        def done():
            if self._rec_picker is picker:
                self._rec_picker = None
            restore()

        def on_ok(global_rect):
            done()
            if global_rect is None:
                return
            try:
                r = rec_mod.qt_logical_to_physical_rect(global_rect)
            except Exception as e:
                self.toast.emit("error", f"计算录制区域失败：{e}")
                return
            rect_list = [int(r["left"]), int(r["top"]), int(r["width"]), int(r["height"])]
            self.store.set_settings({"recorder_region": rect_list})
            self.overlay_changed.emit()
            on_rect(rect_list)

        def on_cancel():
            done()
            self.toast.emit("info", "已取消框选录屏区域")

        picker.confirmed.connect(on_ok)
        picker.cancelled.connect(on_cancel)
        picker.show()
        picker.raise_()
        picker.activateWindow()
        return True

    def open_recorder_settings(self):
        from PySide6.QtWidgets import QDialog
        from ui.recorder_dialog import RecorderSettingsDialog
        from ui.shell import exec_dialog
        parent = self.main_window if (self.main_window is not None and self.main_window.isVisible()) else self.overlay
        dlg = RecorderSettingsDialog(self, parent)
        return exec_dialog(dlg) == QDialog.DialogCode.Accepted

    def _maybe_auto_record(self, task):
        if self.is_pure_mode or not task:
            return
        if self.settings.get("record_backend") == "builtin":
            if not self.settings.get("recorder_auto_record"):
                return
            self._start_builtin_flow(force_pick=False)
            return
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
        self._check_disk_space(self.settings["root_path"])
        self.obs.start_record()

    def _maybe_stop_record(self, task):
        if not self.settings.get("obs_auto_stop", True):
            return
        if (task.get("record_started_by_tool") and self.obs and self.obs.state == STATE_RECORDING):
            self.obs.stop_record()
        if task.get("record_started_by_builtin") and self.builtin and self.builtin.state == STATE_RECORDING:
            self.builtin.stop_record()

    def _on_builtin_record_stopped(self, path):
        rid = self._builtin_task_id
        task = self.store.task(rid) if rid else None
        if task is None and rid and rid in self._pending_deleted_tasks:
            task = self._pending_deleted_tasks.pop(rid)
        if task is None:
            task = self.current_task()
        self._builtin_task_id = None
        if task and task.get("record_path") == path and os.path.isfile(path):
            task["record_started_by_builtin"] = False
            self.store.save()
        if not path or not os.path.isfile(path):
            return
        if task:
            self._archive_record(task, path)
        else:
            self._archive_unattached(path)

    def _on_builtin_record_file(self, path):
        b = self.builtin
        if b and b.state == STATE_RECORDING and path:
            if self._builtin_task_id is None and self.current_task():
                self._builtin_task_id = self.current_task()["id"]
            task = self.store.task(self._builtin_task_id) if self._builtin_task_id else self.current_task()
            if task:
                task["record_path"] = path
                self.store.save()
                if self.current_task() and self.current_task()["id"] == task["id"]:
                    self.taskChanged.emit()

    def _on_record_stopped(self, path):
        rid = self._recording_task_id
        task = self.store.task(rid) if rid else None
        if task is None and rid and rid in self._pending_deleted_tasks:
            task = self._pending_deleted_tasks.pop(rid)     # 任务记录已删：仍归档回它原来的任务文件夹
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
        if self.obs and self.obs.state == STATE_RECORDING and path:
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
        if self.settings.get("record_backend") == "builtin":
            b = self.builtin
            if b and b.state == STATE_RECORDING and b.current_file and self._builtin_task_id == task["id"]:
                task["record_path"] = b.current_file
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
        if self.builtin and self.builtin.state == STATE_RECORDING:
            self.builtin.stop_record()
        self._note_dirty = False
        self._note_timer.stop()
        self.store.reload()
        self._day = self.today()
        self._recording_task_id = None
        self.data["current"] = None
        self._ensure_plan(self.today())
        self.store.save()
        self.changed.emit()
        self.taskChanged.emit()
        self.overlay_changed.emit()
        self.settingsReloaded.emit()

    def restore_data_from(self, backup_path):
        """从指定备份 JSON 恢复数据。返回 (ok, message)。当前数据会先自动备份，成功后重载全部状态。"""
        try:
            pre = self.store.restore_from_file(backup_path)
        except Exception as e:
            self.toast.emit("error", f"恢复备份失败：{e}")
            return False, str(e)
        self._note_dirty = False
        self._note_timer.stop()
        self._day = self.today()
        self._recording_task_id = None
        self.data["current"] = None
        self._ensure_plan(self.today())
        self.store.save()
        self.log_operation("数据", "恢复备份", f"备份文件：{os.path.basename(backup_path)}" + (f"；原数据备份：{os.path.basename(pre)}" if pre else ""))
        self.changed.emit()
        self.taskChanged.emit()
        self.overlay_changed.emit()
        self.settingsReloaded.emit()
        msg = "已从备份恢复数据" + (f"（原数据已备份到 {os.path.basename(pre)}）" if pre else "")
        self.toast.emit("done", msg)
        return True, msg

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
            self._check_overtime(task)
