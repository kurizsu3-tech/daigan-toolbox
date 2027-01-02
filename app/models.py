"""数据结构：全部用 JSON 友好的 dict，字段在这里集中定义。"""
import datetime as dt
import re
import uuid

_PRICE_NUM_RE = re.compile(r"^\s*(\d+(?:\.\d+)?)\s*(?:元|块)?\s*$")


def parse_price_number(text):
    """把 '30' / '30元' 解析成金额数字；'30/月' 这类非纯单价文本返回 None。"""
    m = _PRICE_NUM_RE.match(str(text or ""))
    if not m:
        return None
    val = round(float(m.group(1)), 2)
    return int(val) if val == int(val) else val


def uid() -> str:
    return uuid.uuid4().hex[:12]


def now_iso() -> str:
    return dt.datetime.now().replace(microsecond=0).isoformat()


def today_str() -> str:
    return dt.date.today().isoformat()


def new_schedule(type_="daily", weekdays=None, interval_days=1, dates=None,
                 start_date=None, expire_date=None):
    return {
        "type": type_,                       # daily | weekly | interval | dates
        "weekdays": sorted(weekdays or []),  # 1=周一 … 7=周日
        "interval_days": int(interval_days or 1),
        "dates": sorted(dates or []),        # 'YYYY-MM-DD'
        "start_date": start_date,
        "expire_date": expire_date,
    }


def new_customer(name, game, content, schedule, est_minutes=None,
                 price="", contact="", account_note="", note="", icon=""):
    return {
        "id": uid(),
        "name": (name or "").strip(),
        "game": (game or "").strip(),
        "content": (content or "").strip(),
        "est_minutes": est_minutes,
        "price": (price or "").strip(),
        "contact": (contact or "").strip(),
        "account_note": (account_note or "").strip(),
        "note": (note or "").strip(),
        "icon": icon or "",             # 自定义图标；空 = 按内容自动选
        "schedule": schedule,
        "enabled": True,
        "order": 0,
        "created_at": now_iso(),
    }


def new_plan(date_str):
    return {"date": date_str, "items": [], "removed_sources": [], "initialized": False}


def new_plan_item(type_, name, game, content, est_minutes=None, source_id=None, icon=None, is_quick=False):
    return {
        "id": uid(),
        "type": type_,                # daily | temp
        "is_quick": bool(is_quick),   # 快速任务标记（仍按临时任务规则顺延）
        "source_id": source_id,
        "name": name, "game": game, "content": content,
        "est_minutes": est_minutes,
        "icon": icon,                 # None = 默认（临时任务用固定图标，日常按内容选）
        "status": "todo",             # todo | skip | inprogress | done | aborted
        "task_id": None,
        "carried_from": None,
        "carried_to": None,
        "root_id": None,              # 临时任务的最初 id，顺延去重用
        "note": "",
        "custom": False,              # 这一项被单独改过属性：总表刷新时不覆盖它
        "amount": None,               # 本单金额（元），None = 未填写
    }


def item_from_customer(c):
    it = new_plan_item("daily", c["name"], c["game"], c["content"],
                       c.get("est_minutes"), c["id"], c.get("icon"))
    it["amount"] = parse_price_number(c.get("price"))
    return it


def new_task(date_str, item):
    return {
        "id": uid(),
        "date": date_str,
        "plan_item_id": item["id"],
        "source_id": item.get("source_id"),
        "type": item["type"],
        "is_quick": bool(item.get("is_quick", False)),
        "name": item["name"], "game": item["game"], "content": item["content"],
        "est_minutes": item.get("est_minutes"),
        "amount": item.get("amount"),
        "icon": item.get("icon"),
        "segments": [],               # [[start_iso, end_iso|None], ...]
        "status": "inprogress",       # inprogress | done | aborted
        "folder": None,
        "shots": [],                  # [{"kind","label","time","path"}]
        "record_path": None,
        "record_started_by_tool": False,
        "record_started_by_builtin": False,
        "note": "",
        "merged_first": None,
        "merged_last": None,
        "created_at": now_iso(),
    }
