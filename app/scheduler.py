"""日期规则、当日计划生成、临时任务顺延、日历打勾状态。纯函数，不依赖 Qt。"""
import copy
import datetime as dt
from datetime import date, timedelta

from .models import new_plan, item_from_customer, uid, now_iso

WEEKDAY_NAMES = ["一", "二", "三", "四", "五", "六", "日"]
RESOLVED = ("done", "skip")   # 算"处理完"的状态：做完 或 跳过


def parse_date(s):
    return dt.date.fromisoformat(s)


def schedule_text(s):
    t = s.get("type", "daily")
    if t == "weekly":
        days = s.get("weekdays") or []
        return "每周" + "、".join(WEEKDAY_NAMES[w - 1] for w in days) if days else "每周（未选）"
    if t == "interval":
        return f"每{int(s.get('interval_days') or 1)}天"
    if t == "dates":
        return f"指定日期 {len(s.get('dates') or [])} 天"
    return "每天"


def is_due(schedule, d: date) -> bool:
    sd, ed = schedule.get("start_date"), schedule.get("expire_date")
    key = d.isoformat()
    if sd and key < sd:
        return False
    if ed and key > ed:
        return False
    t = schedule.get("type", "daily")
    if t == "weekly":
        return d.isoweekday() in (schedule.get("weekdays") or [])
    if t == "interval":
        if not sd:
            return True
        n = max(1, int(schedule.get("interval_days") or 1))
        return (d - parse_date(sd)).days % n == 0
    if t == "dates":
        return key in (schedule.get("dates") or [])
    return True


def next_dates(schedule, start: date, count=5):
    out, d = [], start
    limit = start + timedelta(days=740)
    while len(out) < count and d <= limit:
        if is_due(schedule, d):
            out.append(d.isoformat())
        d += timedelta(days=1)
    return out


def sorted_customers(customers):
    return sorted(customers, key=lambda c: (c.get("order", 0), c.get("created_at") or ""))


def generate_day(data, d: date):
    key = d.isoformat()
    plans = data["plans"]
    if key not in plans:
        plans[key] = new_plan(key)
    return plans[key]


def _unstarted(it, data):
    """计划项未开始：status 为 todo 且关联任务记录里没有时间段和截图（即使已预建 task_id 也算未开始）。"""
    if it["status"] != "todo":
        return False
    tid = it.get("task_id")
    if not tid:
        return True
    for t in data.get("tasks", []):
        if t.get("id") == tid:
            return not t.get("segments") and not t.get("shots")
    return True


def sync_daily_items(data, d: date, prune=False):
    """把命中当天、但还不在计划里的日常补进来；手动删掉过的（removed_sources）不补。返回新增项 id。
    未开始且未单独改过的日常项始终跟随总表刷新属性（客户已删除时保留原值快照）。
    prune=True 时才清掉「总表里已停用 / 已删除 / 规则不再命中，而且还没开始」的日常项（控制器默认不裁剪已排计划）。"""
    plan = generate_day(data, d)
    customers = {c["id"]: c for c in data["customers"]}
    for it in plan["items"]:
        if it["type"] == "daily" and _unstarted(it, data) and not it.get("custom"):
            c = customers.get(it.get("source_id"))
            if c is not None:
                for k in ("name", "game", "content", "est_minutes", "icon"):
                    it[k] = c.get(k)
    if prune:
        kept = []
        for it in plan["items"]:
            if it["type"] == "daily" and _unstarted(it, data):
                c = customers.get(it.get("source_id"))
                due = bool(c and c.get("enabled", True) and is_due(c["schedule"], d))
                if not due:
                    continue
            kept.append(it)
        if len(kept) != len(plan["items"]):
            plan["items"] = kept
    removed = set(plan.get("removed_sources") or [])
    have = {it["source_id"] for it in plan["items"] if it["type"] == "daily"}
    added = []
    for c in sorted_customers(data["customers"]):
        if not c.get("enabled", True) or c["id"] in have or c["id"] in removed:
            continue
        if is_due(c["schedule"], d):
            it = item_from_customer(c)
            plan["items"].append(it)
            added.append(it["id"])
    return added


def preview_day(data, d: date):
    """不改数据，算出某天「按总表实时推算」应有的计划，给日历和未来日期的只读预览用。
    已有项（临时任务、已开始 / 已完成项）原样保留；还没开始的日常项按总表当前属性刷新，
    总表里已停用 / 删除 / 不再命中的未开始日常项不再出现；缺少的命中项补上（removed_sources 除外）。"""
    key = d.isoformat()
    existing = data["plans"].get(key)
    customers = {c["id"]: c for c in data["customers"]}
    removed = set((existing or {}).get("removed_sources") or [])
    plan = copy.deepcopy(existing) if existing else new_plan(key)
    items, have = [], set()
    for it in plan["items"]:
        if it["type"] == "daily":
            c = customers.get(it.get("source_id"))
            due = bool(c and c.get("enabled", True) and is_due(c["schedule"], d))
            pending = _unstarted(it, data)
            if pending:
                if not due:
                    continue
                if not it.get("custom"):
                    for k in ("name", "game", "content", "est_minutes", "icon"):
                        it[k] = c.get(k)
            have.add(it.get("source_id"))
        items.append(it)
    for c in sorted_customers(data["customers"]):
        if not c.get("enabled", True) or c["id"] in have or c["id"] in removed:
            continue
        if is_due(c["schedule"], d):
            items.append(item_from_customer(c))
            have.add(c["id"])
    plan["items"] = items
    plan["initialized"] = True
    return plan


def _abort_inprogress(data, item):
    task = next((t for t in data["tasks"] if t["id"] == item.get("task_id")), None)
    if task and task["status"] == "inprogress":
        if task["segments"] and task["segments"][-1][1] is None:
            task["segments"][-1][1] = now_iso()
        task["status"] = "aborted"


def _rollover_once(data, today: date):
    moved = []
    for key in sorted(list(data["plans"].keys())):
        d = parse_date(key)
        if d >= today:
            continue
        plan = data["plans"][key]
        for it in plan["items"]:
            if it["type"] != "temp" or it.get("carried_to"):
                continue
            if it["status"] in RESOLVED or it["status"] == "aborted":
                continue
            target_d = min(d + timedelta(days=1), today)
            target = generate_day(data, target_d)
            if it["status"] == "inprogress":
                _abort_inprogress(data, it)
                it["status"] = "aborted"
            new = copy.deepcopy(it)
            new.update({"id": uid(), "status": "todo", "task_id": None,
                        "carried_from": key, "carried_to": None,
                        "root_id": it.get("root_id") or it["id"]})
            target["items"].append(new)
            it["carried_to"] = target_d.isoformat()
            moved.append((key, target_d.isoformat(), new["id"]))
    return moved


def rollover(data, today: date):
    """过去几天没做完的临时任务顺延到次日（次日也已过去则直接到今天）。
    隔了多天时链式顺延，直到全部落到今天。返回 [(原日期, 新日期, 新项id)]。"""
    all_moved = []
    for _ in range(400):
        moved = _rollover_once(data, today)
        all_moved.extend(moved)
        if not moved:
            break
    return all_moved


def day_state(plan):
    """日历格子的状态：只看日常任务，临时任务不影响打勾。当天没有日常返回 None。"""
    if not plan:
        return None
    daily = [it for it in plan["items"] if it["type"] == "daily"]
    if not daily:
        return None
    done = sum(1 for it in daily if it["status"] == "done")
    skip = sum(1 for it in daily if it["status"] == "skip")
    return {"total": len(daily), "done": done, "skip": skip,
            "complete": done + skip == len(daily)}


def eta_finish(items, now=None, elapsed=None):
    """预计完成时间点：从现在起按列表顺序，把每个未完成项的预计用时依次累加。
    elapsed: {item_id: 已用秒数}，进行中的项只算剩余部分。
    返回 {item_id: datetime}；已完成的项不在里面。"""
    now = now or dt.datetime.now()
    cur = now
    out = {}
    for it in items:
        if it["status"] in RESOLVED or it["status"] == "aborted":
            continue
        est = it.get("est_minutes") or 0
        used = (elapsed or {}).get(it["id"], 0) / 60
        cur += dt.timedelta(minutes=max(0, est - used))
        out[it["id"]] = cur
    return out


def eta_text(eta, item, now=None):
    """列表右侧的文案。没设预计用时、而且前面也都没有的项不显示。"""
    if not eta or item["id"] not in eta:
        return ""
    end = eta[item["id"]]
    now = now or dt.datetime.now()
    if not item.get("est_minutes") and (end - now).total_seconds() < 30:
        return ""
    return f"预计 {end:%H:%M} 完成" if end.date() == now.date() else f"预计明天 {end:%H:%M} 完成"


def expiring_customers(customers, today: date, days=3):
    """near 天数内到期（或刚过期一周内）的日常客户，用于续费提醒。"""
    out = []
    for c in customers:
        if not c.get("enabled", True):
            continue
        ed = c["schedule"].get("expire_date")
        if ed:
            diff = (parse_date(ed) - today).days
            if -7 <= diff <= days:
                out.append((c, diff))
    return out
