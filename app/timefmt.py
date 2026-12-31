"""时间段：底层存若干段 [开始, 结束|None]，显示时合并小间隙。"""
import datetime as dt


def parse(s):
    return dt.datetime.fromisoformat(s)


def _hm(t):
    return t.strftime("%H:%M")


def _fmt_dt(t, with_date):
    return t.strftime("%m-%d %H:%M") if with_date else _hm(t)


def fmt_minutes(mins):
    mins = int(mins or 0)
    h, m = divmod(mins, 60)
    return f"{h} 小时 {m} 分" if h else f"{m} 分"


def fmt_clock(seconds):
    """秒数 -> 23:41 或 1:02:03"""
    seconds = int(seconds or 0)
    h, rem = divmod(seconds, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"


def seg_seconds(segments, now=None):
    now = now or dt.datetime.now()
    return int(sum(max(0.0, ((parse(e) if e else now) - parse(s)).total_seconds())
                   for s, e in segments or []))


def merged_ranges(segments, now=None, gap_min=10):
    """间隙不超过 gap_min 分钟的段合并成一段，返回 [(开始, 结束), ...]。"""
    if not segments:
        return []
    now = now or dt.datetime.now()
    pts = sorted((parse(s), parse(e) if e else now) for s, e in segments)
    merged = [list(pts[0])]
    for s, e in pts[1:]:
        if (s - merged[-1][1]).total_seconds() <= gap_min * 60:
            merged[-1][1] = max(merged[-1][1], e)
        else:
            merged.append([s, e])
    return [tuple(x) for x in merged]


def format_segments(segments, now=None, gap_min=10):
    """返回 (主文本, 副文本)。
    主文本：'14:02–15:10'；暂停很久则 '14:02–14:30 · 14:45–15:10'；进行中结尾为'至今'；跨天带日期。
    副文本：有暂停时给 '有效 53 分'，否则为空。"""
    if not segments:
        return "", ""
    now = now or dt.datetime.now()
    ranges = merged_ranges(segments, now, gap_min)
    with_date = ranges[0][0].date() != ranges[-1][1].date()
    open_ended = segments[-1][1] is None
    parts = []
    for i, (s, e) in enumerate(ranges):
        end = "至今" if (open_ended and i == len(ranges) - 1) else _fmt_dt(e, with_date)
        parts.append(f"{_fmt_dt(s, with_date)}–{end}")
    eff = seg_seconds(segments, now) // 60
    span = (ranges[-1][1] - ranges[0][0]).total_seconds() / 60
    sub = f"有效 {fmt_minutes(eff)}" if int(span) - eff >= 1 else ""
    return " · ".join(parts), sub
