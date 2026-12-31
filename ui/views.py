"""主窗口里的页面：当日计划、总表、日历、任务表。"""
import csv
import datetime as dt
import os
import zlib

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QFrame, QGridLayout,
                               QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMenu, QPushButton, QSizePolicy,
                               QTableWidget, QTableWidgetItem, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from app import capture, scheduler as S, timefmt
from app.constants import KIND_FIRST, KIND_LAST
from . import style as st
from .dialogs import (CopyPlanDialog, CustomerDialog, ItemDialog, SegmentsDialog, TempTaskDialog, ask_choice,
                      ask_date, ask_form, ask_minutes, ask_task_delete, parse_amount_text)
from . import assets
from .plan_list import PlanList
from .shell import exec_menu, pick_save_path, ask_yes

WEEKDAYS = ["一", "二", "三", "四", "五", "六", "日"]
STATUS_TEXT = {"todo": "待开始", "skip": "跳过", "inprogress": "进行中", "done": "完成", "aborted": "中断"}

# 游戏名胶囊配色：(柔和底色, 深字色)，按游戏名哈希固定分配，同一游戏颜色稳定一致
GAME_TAG_COLORS = [
    ("#E3F4EB", "#257456"),  # 薄荷绿
    ("#E2EEFB", "#2C6BA8"),  # 天空蓝
    ("#EDE8FB", "#6B56B8"),  # 薰衣草紫
    ("#FFEFE0", "#C26A21"),  # 暖杏橙
    ("#FBE6EF", "#BD4A79"),  # 樱花粉
    ("#FFF5D1", "#93760F"),  # 奶油黄
    ("#DFF4F3", "#1F7A77"),  # 青瓷
    ("#F2E8E0", "#8A5D3B"),  # 可可
    ("#E7ECF9", "#465EA6"),  # 靛蓝
    ("#ECF3DA", "#647A27"),  # 橄榄绿
]


def game_tag_colors(game):
    idx = zlib.crc32((game or "未知").encode("utf-8")) % len(GAME_TAG_COLORS)
    return GAME_TAG_COLORS[idx]


def _muted(text=""):
    lab = QLabel(text)
    lab.setObjectName("muted")
    return lab


def _btn(text, prop=None, value=True, flat=False, icon=None):
    if prop == "accent" and icon in ("plus", "play_button"):
        icon = "ui/plus_white" if icon == "plus" else "ui/play_white"
    b = QPushButton(text)
    if prop:
        b.setProperty(prop, value)
    if flat:
        b.setProperty("flat", True)
    if icon:
        assets.set_btn_icon(b, icon, 16)
    return b


def _weekday(d):
    return WEEKDAYS[dt.date.fromisoformat(d).weekday()] if isinstance(d, str) else WEEKDAYS[d.weekday()]


class Page(QWidget):
    def __init__(self, ctrl):
        super().__init__()
        self.ctrl = ctrl

    def refresh(self):
        pass


def edit_item_dialog(parent, ctrl, item_id, day):
    """右键 / 按钮「修改属性」共用的入口。"""
    _, it = ctrl.store.plan_item(day.isoformat(), item_id)
    if not it:
        return
    values, sync = ItemDialog.edit(parent, it, ctrl.store.games())
    if not values:
        return
    if not values["name"]:
        ctrl.toast.emit("warn", "客户 / 老板 不能为空")
        return
    ctrl.update_item(day, item_id, sync_customer=sync, **values)


# ---------------------------------------------------------------- 当日计划
class PlanView(Page):
    def __init__(self, ctrl):
        super().__init__(ctrl)
        self.view_date = ctrl.today()
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(12)
        bar = QHBoxLayout()
        bar.setSpacing(8)
        prev, nxt = _btn("‹", flat=True), _btn("›", flat=True)
        prev.setFixedWidth(32)
        nxt.setFixedWidth(32)
        prev.setStyleSheet("font-size: 20px; font-weight: 600;")
        nxt.setStyleSheet("font-size: 20px; font-weight: 600;")
        prev.clicked.connect(lambda: self.shift(-1))
        nxt.clicked.connect(lambda: self.shift(1))
        self.date_lab = QLabel()
        self.date_lab.setStyleSheet("font-size: 16px; font-weight: 700;")
        today_btn = _btn("回到今天", flat=True)
        today_btn.clicked.connect(lambda: self.set_date(self.ctrl.today()))
        self.summary = _muted()
        self.add_btn = _btn("临时任务", "accent", icon="plus")
        self.add_btn.clicked.connect(self.add_temp)
        bar.addWidget(prev)
        bar.addWidget(self.date_lab)
        bar.addWidget(nxt)
        bar.addWidget(today_btn)
        bar.addStretch(1)
        bar.addWidget(self.summary)
        bar.addSpacing(6)
        bar.addWidget(self.add_btn)
        v.addLayout(bar)

        self.list = PlanList(ctrl, self, compact=False)
        self.list.setToolTip("拖动排序 · 双击开始 · 点右侧方框勾选完成 · 右键更多操作")
        self.list.moveRequested.connect(lambda s, d: ctrl.move_item(self.view_date, s, d))
        self.list.startRequested.connect(self.start)
        self.list.editRequested.connect(self.edit_item)
        self.list.estRequested.connect(self.edit_est)
        self.list.doneToggled.connect(self.toggle_done)
        v.addWidget(self.list, 1)

        actions = QHBoxLayout()
        actions.setSpacing(8)
        self.start_a = _btn("开始 / 继续代练", "accent", icon="play_button")
        self.edit_a = _btn("修改属性", flat=True, icon="pencil")
        self.more_btn = _btn("更多")
        self.more_menu = QMenu(self.more_btn)
        self.done_a = self.more_menu.addAction("标记完成", self.toggle_done)
        self.skip_a = self.more_menu.addAction("跳过 / 取消跳过", self.skip)
        self.more_menu.addAction("改预计用时…", lambda: self.edit_est())
        self.reuse_a = self.more_menu.addAction("复用其它日期的未完成计划…", self.reuse_plan)
        self.sort_menu = self.more_menu.addMenu("排序任务列表")
        for mode, label in self.ctrl.PLAN_SORT_MODES:
            self.sort_menu.addAction(label, lambda _c=False, m=mode: self.ctrl.sort_plan(self.view_date, m))
        self.more_menu.addSeparator()
        self.del_a = self.more_menu.addAction("从计划中删除", self.remove)
        self.more_btn.setMenu(self.more_menu)
        self.batch_del_btn = _btn("批量删除", flat=True, icon="cross_mark")
        self.batch_del_btn.setToolTip("按住 Ctrl 或 Shift 多选临时任务后同步删除（日常任务请到总表管理）")
        self.batch_del_btn.clicked.connect(self.remove_selected_batch)
        self.list.itemSelectionChanged.connect(self._sync_batch_btn)
        self.start_a.clicked.connect(lambda: self.start())
        self.edit_a.clicked.connect(lambda: self.edit_item())
        self.hint = _muted("双击开始 · Ctrl/Shift 多选 · 右键更多")
        for b in (self.start_a, self.edit_a, self.batch_del_btn, self.more_btn):
            actions.addWidget(b)
        actions.addSpacing(4)
        actions.addWidget(self.hint)
        actions.addStretch(1)
        self.day_state_lab = _muted()
        actions.addWidget(self.day_state_lab)
        v.addLayout(actions)

    # ---- 日期 ----
    def set_date(self, d):
        self.view_date = d
        self.refresh()

    def shift(self, n):
        self.set_date(self.view_date + dt.timedelta(days=n))

    def _plan(self):
        if self.view_date > self.ctrl.today():
            return self.ctrl.preview_plan(self.view_date)          # 按总表实时推算，不改数据
        if self.view_date == self.ctrl.today():
            return self.ctrl.plan(self.view_date)
        key = self.view_date.isoformat()
        return self.ctrl.store.data["plans"].get(key) or {"date": key, "items": []}

    def _selected(self):
        d = self.list.data_at(self.list.currentRow())
        return d["id"] if d else None

    def refresh(self):
        is_today = self.view_date == self.ctrl.today()
        plan = self._plan()
        if is_today:
            suffix = ""
        elif self.view_date > self.ctrl.today():
            suffix = "（未来预览，按总表实时推算，只读）"
        else:
            suffix = "（历史，只读）"
        self.date_lab.setText(f"{self.view_date:%Y-%m-%d} 周{_weekday(self.view_date)}" + suffix)
        self.hint.setText("双击开始 · 拖动或右键排序 · Ctrl/Shift 多选" if is_today else
                          ("未来预览 · 到当天自动生效" if self.view_date > self.ctrl.today()
                           else "历史计划 · 只读"))
        for w in (self.add_btn, self.start_a, self.edit_a, self.skip_a, self.done_a, self.del_a, self.reuse_a,
                  self.batch_del_btn, self.sort_menu):
            w.setEnabled(is_today)
        self._sync_batch_btn()
        self.list.set_read_only(not is_today)
        self.list.reload(plan)
        items = plan["items"]
        done = sum(1 for it in items if it["status"] == "done")
        self.summary.setText(f"共 {len(items)} 项 · 已完成 {done}")
        st_ = S.day_state(plan)
        if not st_:
            self.day_state_lab.setText("当天没有日常任务，日历不打勾")
        elif st_["complete"]:
            self.day_state_lab.setText("日历：✓ 日常全部完成" + (f"（跳过 {st_['skip']}）" if st_["skip"] else ""))
        else:
            self.day_state_lab.setText(f"日历：日常 {st_['done']}/{st_['total']}" + (f"（跳过 {st_['skip']}）" if st_["skip"] else ""))

    # ---- 操作 ----
    def start(self, item_id=None):
        if self.view_date != self.ctrl.today():
            return
        item_id = item_id or self._selected()
        if item_id:
            self.ctrl.start_task(self.view_date, item_id)

    def skip(self):
        if self.view_date != self.ctrl.today():
            return
        item_id = self._selected()
        if item_id:
            self.ctrl.toggle_skip(self.view_date, item_id)

    def edit_item(self, item_id=None):
        if self.view_date != self.ctrl.today():
            return
        edit_item_dialog(self, self.ctrl, item_id or self._selected(), self.view_date)

    def edit_est(self, item_id=None):
        if self.view_date != self.ctrl.today():
            return
        item_id = item_id or self._selected()
        if not item_id:
            return
        _, it = self.ctrl.store.plan_item(self.view_date.isoformat(), item_id)
        if not it:
            return
        val, ok = ask_minutes(self, "预计用时", it.get("est_minutes"))
        if ok:
            self.ctrl.update_item(self.view_date, item_id, est_minutes=val)

    def toggle_done(self, item_id=None):
        if self.view_date != self.ctrl.today():
            return
        item_id = item_id or self._selected()
        if item_id:
            self.ctrl.toggle_done(self.view_date, item_id)

    def remove(self):
        if self.view_date != self.ctrl.today():
            return
        item_id = self._selected()
        if item_id and self.ctrl.remove_item(self.view_date, item_id):
            self.list.setCurrentRow(-1)

    def _sync_batch_btn(self):
        n = len(self.list.selected_item_ids()) if hasattr(self, "list") else 0
        self.batch_del_btn.setText(f"批量删除（{n}）" if n else "批量删除")
        if hasattr(self, "del_a"):
            cur = self.list.data_at(self.list.currentRow())
            self.del_a.setEnabled(self.view_date == self.ctrl.today()
                                  and not (cur and cur.get("type") == "daily"))

    def remove_selected_batch(self):
        if self.view_date != self.ctrl.today():
            return
        if not self.list.selected_item_ids():
            self.ctrl.toast.emit("info", "先在列表里按住 Ctrl 或 Shift 多选任务，再点「批量删除」")
            return
        self.list.remove_selected(self)

    def add_temp(self):
        if self.view_date != self.ctrl.today():
            return
        add_temp_for(self, self.ctrl, self.view_date)

    def reuse_plan(self):
        values = CopyPlanDialog.run(self, self.view_date - dt.timedelta(days=1), self.view_date)
        if values:
            self.ctrl.copy_plan_items(*values)


def add_temp_for(parent, ctrl, d):
    """给某一天加临时任务（当日计划页和日历共用）。过去的日期不允许。"""
    if d < ctrl.today():
        ctrl.toast.emit("warn", "不能给过去的日期加任务")
        return
    values = TempTaskDialog.create(parent, ctrl.store.games())
    if values and values[0]:
        ctrl.add_temp(d, *values)
    elif values:
        ctrl.toast.emit("warn", "客户 / 老板 不能为空")


# ---------------------------------------------------------------- 总表
class CustomersView(Page):
    COLS = ["客户", "代肝内容", "需代肝的日期", "预计用时", "到期日", "价格 / 包月", "联系方式", "备注"]

    def __init__(self, ctrl):
        super().__init__(ctrl)
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        bar = QHBoxLayout()
        self.expiring = QLabel()
        self.expiring.setStyleSheet(f"color: {st.AMBER.name()};")
        bar.addWidget(self.expiring)
        bar.addStretch(1)
        self.game_filter = QComboBox()
        self.game_filter.setMinimumWidth(130)
        self.game_filter.currentTextChanged.connect(lambda _t: self.reload())
        self.search = QLineEdit()
        self.search.setPlaceholderText("搜索客户 / 内容 / 备注")
        self.search.setClearButtonEnabled(True)
        self.search.setMaximumWidth(220)
        self.search.textChanged.connect(lambda _t: self.reload())
        add = _btn("新增日常客户", "accent", icon="plus")
        add.clicked.connect(self.add)
        bar.addWidget(self.game_filter)
        bar.addWidget(self.search)
        bar.addWidget(add)
        v.addLayout(bar)
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(self.COLS)
        self.tree.setRootIsDecorated(True)
        self.tree.setUniformRowHeights(True)
        self.tree.setIconSize(QSize(18, 18))
        self.tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._menu)
        self.tree.itemDoubleClicked.connect(lambda item, _c: self.edit(item.data(0, Qt.ItemDataRole.UserRole)))
        hdr = self.tree.header()
        hdr.setStretchLastSection(False)
        for col, w in ((0, 150), (1, 180), (2, 160), (3, 64), (4, 84), (5, 80), (6, 100)):
            hdr.setSectionResizeMode(col, QHeaderView.ResizeMode.Interactive)
            hdr.resizeSection(col, w)
        hdr.setSectionResizeMode(7, QHeaderView.ResizeMode.Stretch)       # 备注
        v.addWidget(self.tree, 1)
        self.count = _muted()
        v.addWidget(self.count)

    def refresh(self):
        self.reload()

    def reload(self):
        customers = self.ctrl.data["customers"]
        games = sorted({c["game"] for c in customers if c["game"]})
        cur = self.game_filter.currentText()
        self.game_filter.blockSignals(True)
        self.game_filter.clear()
        self.game_filter.addItem("全部游戏")
        self.game_filter.addItems(games)
        idx = self.game_filter.findText(cur) if cur else 0
        self.game_filter.setCurrentIndex(max(0, idx))
        self.game_filter.blockSignals(False)
        game = self.game_filter.currentText()
        q = self.search.text().strip().lower()

        self.tree.clear()
        groups = {}
        for c in S.sorted_customers(customers):
            groups.setdefault(c["game"], []).append(c)
        n = 0
        for g, cs in groups.items():
            if game != "全部游戏" and g != game:
                continue
            rows = [c for c in cs if not q or q in " ".join(
                [c["name"], c["content"], c.get("note", ""), c.get("contact", "")]).lower()]
            if not rows:
                continue
            top = QTreeWidgetItem([g, f"{len(rows)} 个客户"])
            top.setForeground(0, st.TEXT)
            f = top.font(0)
            f.setBold(True)
            top.setFont(0, f)
            self.tree.addTopLevelItem(top)
            top.setExpanded(True)
            for c in rows:
                s = c["schedule"]
                sched = S.schedule_text(s) + (f"（{s['start_date']} 起）" if s.get("start_date") else "")
                item = QTreeWidgetItem([c["name"] + ("" if c.get("enabled", True) else "（已停用）"), c["content"], sched,
                                        f"{c['est_minutes']} 分" if c.get("est_minutes") else "—",
                                        s.get("expire_date") or "长期", c.get("price", ""), c.get("contact", ""), c.get("note", "")])
                item.setData(0, Qt.ItemDataRole.UserRole, c["id"])
                item.setIcon(0, assets.icon(assets.icon_for_item({"type": "daily", "content": c["content"], "icon": c.get("icon")})))
                if not c.get("enabled", True):
                    for col in range(self.tree.columnCount()):
                        item.setForeground(col, st.DIM)
                elif s.get("expire_date"):
                    diff = (dt.date.fromisoformat(s["expire_date"]) - self.ctrl.today()).days
                    if diff <= self.ctrl.settings["remind_expire_days"]:
                        item.setForeground(4, st.AMBER)
                top.addChild(item)
                n += 1
        self.count.setText(f"共 {n} 个日常客户")
        exp = S.expiring_customers(customers, self.ctrl.today(), self.ctrl.settings["remind_expire_days"])
        if exp:
            parts = [f"{c['name']}（{c['game']}）" + (f"还有 {d} 天" if d >= 0 else f"已过期 {-d} 天") for c, d in exp]
            self.expiring.setText("到期提醒：" + "、".join(parts))
        else:
            self.expiring.setText("")

    def add(self):
        values = CustomerDialog.create(self, self.ctrl.store.games())
        if values:
            self.ctrl.save_customer(values)

    def edit(self, cid):
        c = self.ctrl.store.customer(cid)
        if c:
            values = CustomerDialog.create(self, self.ctrl.store.games(), c)
            if values:
                self.ctrl.save_customer(values, cid)

    def _menu(self, pos):
        item = self.tree.itemAt(pos)
        if not item or not item.data(0, Qt.ItemDataRole.UserRole):
            return
        cid = item.data(0, Qt.ItemDataRole.UserRole)
        c = self.ctrl.store.customer(cid)
        menu = QMenu(self)
        menu.addAction("修改属性…", lambda: self.edit(cid))
        menu.addAction("复制为新客户", lambda: self.ctrl.clone_customer(cid))
        menu.addAction("启用" if not c.get("enabled", True) else "停用（不再自动加入计划）",
                       lambda: self.ctrl.set_customer_enabled(cid, not c.get("enabled", True)))
        menu.addSeparator()
        menu.addAction("删除", lambda: self.delete(cid))
        exec_menu(menu, self.tree.viewport().mapToGlobal(pos))

    def delete(self, cid):
        c = self.ctrl.store.customer(cid)
        if not c:
            return
        if ask_yes(self, "删除日常客户", f"确定删除「{c['name']} · {c['game']}」吗？\n历史任务记录不受影响。"):
            self.ctrl.delete_customer(cid)


# ---------------------------------------------------------------- 日历
class DayCell(QFrame):
    clicked = Signal()
    double_clicked = Signal()
    right_clicked = Signal()

    def __init__(self):
        super().__init__()
        self.setObjectName("calDay")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setProperty("out", False)
        self.setProperty("today", False)
        self.setProperty("selected", False)
        v = QVBoxLayout(self)
        v.setContentsMargins(8, 6, 8, 6)
        v.setSpacing(2)
        top = QHBoxLayout()
        self.num = QLabel()
        self.num.setStyleSheet("font-size: 14px; font-weight: 600;")
        self.badge = QLabel()
        self.badge.setStyleSheet("font-size: 11px; font-weight: 600;")
        top.addWidget(self.num)
        top.addStretch(1)
        top.addWidget(self.badge)
        v.addLayout(top)
        self.lines = QLabel()
        self.lines.setWordWrap(True)
        self.lines.setStyleSheet(f"color: {st.MUTED.name()}; font-size: 11px;")
        v.addWidget(self.lines, 1)
        self.setToolTip("单击选中 · 双击加临时任务 · 右键更多")

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.RightButton:
            self.right_clicked.emit()
        else:
            self.clicked.emit()

    def mouseDoubleClickEvent(self, _e):
        self.double_clicked.emit()

    def set_state(self, state, selected):
        self.setProperty("selected", selected)
        if state is None:
            text, color = "", st.MUTED
        elif state["complete"]:
            text, color = "✓", st.GREEN
        else:
            text, color = f"{state['done']}/{state['total']}", st.AMBER
        self.badge.setText(text)
        self.badge.setStyleSheet(f"font-size: 11px; font-weight: 600; color: {color.name()};")
        self.style().unpolish(self)
        self.style().polish(self)


class CalendarView(Page):
    def __init__(self, ctrl):
        super().__init__(ctrl)
        self.month = ctrl.today().replace(day=1)
        self.selected = ctrl.today()
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        bar = QHBoxLayout()
        prev, nxt = _btn("‹", flat=True), _btn("›", flat=True)
        prev.setFixedWidth(32)
        nxt.setFixedWidth(32)
        prev.setStyleSheet("font-size: 20px; font-weight: 600;")
        nxt.setStyleSheet("font-size: 20px; font-weight: 600;")
        prev.clicked.connect(lambda: self.shift(-1))
        nxt.clicked.connect(lambda: self.shift(1))
        self.title = QLabel()
        self.title.setStyleSheet("font-size: 16px; font-weight: 600;")
        bar.addWidget(prev)
        bar.addWidget(self.title)
        bar.addWidget(nxt)
        bar.addStretch(1)
        legend = _muted("✓ 当天日常全部完成   2/5 日常完成进度   灰色 = 非本月（未来日期按总表实时推算）")
        bar.addWidget(legend)
        v.addLayout(bar)

        self.grid = QGridLayout()
        self.grid.setSpacing(7)
        for i, w in enumerate(WEEKDAYS):
            lab = QLabel(w)
            lab.setAlignment(Qt.AlignmentFlag.AlignCenter)
            lab.setObjectName("muted")
            self.grid.addWidget(lab, 0, i)
        self.cells = []
        for r in range(6):
            for c in range(7):
                cell = DayCell()
                cell.clicked.connect(self._cell_clicked)
                cell.double_clicked.connect(lambda cell=cell: self._cell_double(cell))
                cell.right_clicked.connect(lambda cell=cell: self._cell_menu(cell))
                self.grid.addWidget(cell, r + 1, c)
                self.cells.append(cell)
        for c in range(7):
            self.grid.setColumnStretch(c, 1)
        for r in range(6):
            self.grid.setRowStretch(r + 1, 1)
        v.addLayout(self.grid, 1)

        bottom = QHBoxLayout()
        self.sel_lab = QLabel()
        self.sel_lab.setStyleSheet("font-weight: 600;")
        self.add_btn = _btn("给这一天加临时任务", "accent", icon="plus")
        self.add_btn.clicked.connect(self.add_temp)
        open_btn = _btn("在「当日计划」里查看", flat=True)
        open_btn.clicked.connect(self.open_in_plan)
        bottom.addWidget(self.sel_lab)
        bottom.addStretch(1)
        bottom.addWidget(self.add_btn)
        bottom.addWidget(open_btn)
        v.addLayout(bottom)

    def shift(self, n):
        m = self.month.month + n
        y = self.month.year + (m - 1) // 12
        m = (m - 1) % 12 + 1
        self.month = dt.date(y, m, 1)
        self.refresh()

    def _date_of(self, cell):
        return self.first + dt.timedelta(days=self.cells.index(cell))

    def _select(self, cell):
        d = self._date_of(cell)
        if d.month == self.month.month:
            self.selected = d
            self.refresh()

    def _cell_clicked(self):
        for cell in self.cells:
            if cell is self.sender():
                self._select(cell)
                return

    def _cell_double(self, cell):
        self._select(cell)
        add_temp_for(self, self.ctrl, self._date_of(cell))

    def _cell_menu(self, cell):
        self._select(cell)
        d = self._date_of(cell)
        menu = QMenu(self)
        a = menu.addAction("加临时任务…", lambda: add_temp_for(self, self.ctrl, d))
        a.setEnabled(d >= self.ctrl.today())
        menu.addAction("在「当日计划」里查看", lambda: self.open_in_plan())
        exec_menu(menu, cell.mapToGlobal(cell.rect().center()))

    def add_temp(self):
        add_temp_for(self, self.ctrl, self.selected)

    def open_in_plan(self):
        self.ctrl.open_plan.emit(self.selected)

    def refresh(self):
        self.title.setText(f"{self.month.year} 年 {self.month.month} 月")
        self.first = self.month - dt.timedelta(days=self.month.weekday())
        today = self.ctrl.today()
        plans = self.ctrl.data["plans"]
        for i, cell in enumerate(self.cells):
            d = self.first + dt.timedelta(days=i)
            key = d.isoformat()
            in_month = d.month == self.month.month
            if d > today:
                plan = self.ctrl.preview_plan(d)          # 未来日期：按总表实时推算（不写盘）
            else:
                plan = plans.get(key)
            state = S.day_state(plan) if (plan and in_month) else None
            cell.num.setText(str(d.day) if in_month else "")
            cell.setProperty("out", not in_month)
            cell.setProperty("today", d == today)
            cell.set_state(state, d == self.selected)
            cell.setVisible(True)
            names = []
            if plan and in_month:
                for it in plan["items"][:4]:
                    mark = {"done": "✓", "skip": "–", "inprogress": "▶", "aborted": "×"}.get(it["status"], "○")
                    names.append(f"{mark} {it['name']}")
                if len(plan["items"]) > 4:
                    names.append(f"… 还有 {len(plan['items']) - 4} 项")
            cell.lines.setText("\n".join(names))
        self.sel_lab.setText(f"{self.selected:%Y-%m-%d} 周{_weekday(self.selected)}")
        self.add_btn.setEnabled(self.selected >= today)


# ---------------------------------------------------------------- 任务表
class TasksView(Page):
    """每行一个任务。双击大部分单元格可以改；最左边勾选框直接标完成 / 取消完成。"""
    COLS = ["✓", "日期", "客户", "游戏 · 内容", "类型", "时间", "有效用时", "金额", "状态", "首图", "尾图", "录像", "备注"]
    C_DONE, C_DATE, C_NAME, C_GC, C_TYPE, C_SPAN, C_MINS, C_AMOUNT, C_STATUS, C_FIRST, C_LAST, C_REC, C_NOTE = range(13)
    INLINE = (C_NAME, C_AMOUNT, C_NOTE)     # 直接在格子里改的文字列

    def __init__(self, ctrl):
        super().__init__(ctrl)
        self._rows = []
        self._loading = False
        self._sort_col = None
        self._sort_asc = True
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        bar = QHBoxLayout()
        self.month = QComboBox()
        self.month.setMinimumWidth(110)
        self.game = QComboBox()
        self.game.setMinimumWidth(120)
        self.type = QComboBox()
        self.type.addItems(["全部类型", "日常", "临时"])
        self.search = QLineEdit()
        self.search.setPlaceholderText("搜索客户 / 内容")
        self.search.setClearButtonEnabled(True)
        self.search.setMaximumWidth(200)
        for w in (self.month, self.game, self.type):
            w.currentTextChanged.connect(lambda _t: self.reload())
        self.search.textChanged.connect(lambda _t: self.reload())
        export = _btn("导出 CSV", flat=True, icon="memo")
        export.clicked.connect(self.export_csv)
        bar.addWidget(self.month)
        bar.addWidget(self.game)
        bar.addWidget(self.type)
        bar.addWidget(self.search)
        bar.addStretch(1)
        self.summary = _muted("双击格子可以修改")
        bar.addWidget(self.summary)
        bar.addWidget(export)
        v.addLayout(bar)

        self.table = QTableWidget()
        self.table.setColumnCount(len(self.COLS))
        self.table.setHorizontalHeaderLabels(self.COLS)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(38)
        self.table.setShowGrid(False)
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._menu)
        self.table.cellDoubleClicked.connect(self._double)
        self.table.itemChanged.connect(self._item_changed)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        hdr = self.table.horizontalHeader()
        hdr.setSectionsClickable(True)
        hdr.setSortIndicatorShown(False)
        hdr.sectionClicked.connect(self._on_header_sort)
        hdr.setStretchLastSection(False)
        hdr.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        for col, w in ((self.C_DONE, 32), (self.C_DATE, 84), (self.C_NAME, 70), (self.C_GC, 176),
                       (self.C_TYPE, 46), (self.C_SPAN, 96), (self.C_MINS, 74), (self.C_AMOUNT, 50),
                       (self.C_STATUS, 50), (self.C_FIRST, 54), (self.C_LAST, 54), (self.C_REC, 44)):
            hdr.resizeSection(col, w)
        hdr.setSectionResizeMode(self.C_NOTE, QHeaderView.ResizeMode.Stretch)    # 备注自适应剩余宽度
        v.addWidget(self.table, 1)

    def refresh(self):
        months = sorted({t["date"][:7] for t in self.ctrl.data["tasks"]}, reverse=True)
        cur = self.month.currentText() or self.ctrl.today().strftime("%Y-%m")
        self.month.blockSignals(True)
        self.month.clear()
        self.month.addItems(months or [cur])
        self.month.setCurrentText(cur if cur in months else (months[0] if months else cur))
        self.month.blockSignals(False)
        games = sorted({t["game"] for t in self.ctrl.data["tasks"] if t["game"]})
        curg = self.game.currentText()
        self.game.blockSignals(True)
        self.game.clear()
        self.game.addItem("全部游戏")
        self.game.addItems(games)
        for i, gname in enumerate(games, start=1):
            bg, fg = game_tag_colors(gname)
            self.game.setItemData(i, QColor(bg), Qt.ItemDataRole.BackgroundRole)
            self.game.setItemData(i, QColor(fg), Qt.ItemDataRole.ForegroundRole)
        self.game.setCurrentText(curg if curg in games or curg == "全部游戏" else "全部游戏")
        self.game.blockSignals(False)
        self.reload()

    def _filtered(self):
        m, g, ty, q = self.month.currentText(), self.game.currentText(), self.type.currentText(), self.search.text().strip().lower()
        out = []
        for t in self.ctrl.data["tasks"]:
            if m and not t["date"].startswith(m):
                continue
            if g != "全部游戏" and t["game"] != g:
                continue
            if ty == "日常" and t["type"] != "daily":
                continue
            if ty == "临时" and t["type"] != "temp":
                continue
            if q and q not in f"{t['name']} {t['content']} {t.get('note', '')}".lower():
                continue
            out.append(t)
        out.sort(key=lambda t: ((t["segments"] or [[t["created_at"], None]])[0][0]), reverse=True)
        return out

    def _on_header_sort(self, col):
        if self._sort_col == col:
            self._sort_asc = not self._sort_asc
        else:
            self._sort_col = col
            self._sort_asc = True
        hdr = self.table.horizontalHeader()
        hdr.setSortIndicatorShown(True)
        hdr.setSortIndicator(col, Qt.SortOrder.AscendingOrder if self._sort_asc else Qt.SortOrder.DescendingOrder)
        self.reload()

    def _sort_key(self, col, t):
        C = self
        if col == C.C_DONE:
            return 1 if t["status"] == "done" else 0
        if col == C.C_DATE:
            return t.get("date") or ""
        if col == C.C_NAME:
            return t.get("name") or ""
        if col == C.C_GC:
            return (t.get("game") or "", t.get("content") or "")
        if col == C.C_TYPE:
            return t.get("type") or ""
        if col == C.C_SPAN:
            return (t.get("segments") or [[t.get("created_at", "")]])[0][0]
        if col == C.C_MINS:
            return timefmt.seg_seconds(t["segments"])
        if col == C.C_AMOUNT:
            return (t.get("amount") is not None, t.get("amount") or 0)
        if col == C.C_STATUS:
            return t.get("status") or ""
        if col == C.C_FIRST:
            return sum(1 for s in t["shots"] if s["kind"] == KIND_FIRST)
        if col == C.C_LAST:
            return sum(1 for s in t["shots"] if s["kind"] == KIND_LAST)
        if col == C.C_REC:
            return 1 if t.get("record_path") else 0
        return t.get("note") or ""

    def reload(self):
        rows = self._filtered()
        if self._sort_col is not None:
            rows = list(rows)
            rows.sort(key=lambda t: self._sort_key(self._sort_col, t), reverse=not self._sort_asc)
        self._rows = rows
        self._loading = True
        self.table.setRowCount(0)
        self.table.setRowCount(len(rows))
        total_min = 0
        for r, t in enumerate(rows):
            main, sub = timefmt.format_segments(t["segments"])
            mins = timefmt.seg_seconds(t["segments"]) // 60
            total_min += mins
            aborted = t["status"] == "aborted"
            self._text(r, self.C_DATE, f"{t['date'][5:]} 周{_weekday(t['date'])}", st.MUTED)
            self._text(r, self.C_NAME, t["name"], None, editable=True)
            self._text(r, self.C_GC, "", None, tip=f"{t.get('game') or ''} · {t.get('content') or ''}")
            self.table.setCellWidget(r, self.C_GC, self._game_cell(t))
            self._text(r, self.C_TYPE, "日常" if t["type"] == "daily" else "临时", st.MUTED)
            span = self._text(r, self.C_SPAN, main, st.MUTED)
            span.setToolTip(f"{main} {sub}".strip() or "双击填写时间")
            self._text(r, self.C_MINS, timefmt.fmt_minutes(mins), st.MUTED,
                       tip="由「时间」列算出，改时间就会变")
            self._text(r, self.C_AMOUNT, f"{t['amount']:g}" if t.get("amount") is not None else "", None,
                       editable=True, tip="双击填写本单金额（元），会自动汇总到下方收入统计")
            self._text(r, self.C_STATUS, STATUS_TEXT.get(t["status"], t["status"]), st.RED if aborted else (
                st.GREEN if t["status"] == "done" else (st.MUTED if t["status"] in ("todo", "skip") else st.ACCENT_DK)))
            for col in (self.C_FIRST, self.C_LAST, self.C_REC):
                self.table.setCellWidget(r, col, self._buttons(t, col))
            self._text(r, self.C_NOTE, t.get("note", ""), None, editable=True)
            # 最左边：完成勾选框
            w = QWidget()
            w.setStyleSheet("background: transparent;")
            h = QHBoxLayout(w)
            h.setContentsMargins(0, 0, 0, 0)
            box = QCheckBox()
            box.setChecked(t["status"] == "done")
            box.toggled.connect(lambda on, tid=t["id"]: self.ctrl.set_task_done(tid, on))
            h.addWidget(box, 0, Qt.AlignmentFlag.AlignCenter)
            self.table.setCellWidget(r, self.C_DONE, w)
            row_bg = QColor("#FFFFFF") if r % 2 == 0 else QColor("#E6F3EC")
            for col in range(self.table.columnCount()):
                itm = self.table.item(r, col)
                if itm is None:
                    itm = QTableWidgetItem("")
                    self.table.setItem(r, col, itm)
                itm.setBackground(row_bg)
        self._loading = False
        plan_amt = sum(t.get("amount") or 0 for t in rows if t["status"] != "aborted")
        done_amt = sum(t.get("amount") or 0 for t in rows if t["status"] == "done")
        fmt = lambda v: f"{v:,.0f}" if float(v).is_integer() else f"{v:,.2f}"
        self.summary.setText(f"{len(rows)} 条 · 用时 {timefmt.fmt_minutes(total_min)} · 金额 ¥{fmt(plan_amt)}（完成 ¥{fmt(done_amt)}）")
        self.summary.setToolTip("金额单位：元。当前筛选范围内：金额合计不含「中断」单；「完成」金额只统计已完成的单")

    def _game_cell(self, t):
        """游戏列单元格：彩色圆角胶囊游戏名 + 内容文字。胶囊底色按游戏名稳定分配。"""
        w = QWidget()
        w.setStyleSheet("background: transparent;")
        w.setToolTip(f"{t.get('game') or ''} · {t.get('content') or ''}")
        h = QHBoxLayout(w)
        h.setContentsMargins(6, 0, 6, 0)
        h.setSpacing(8)
        gname = t.get("game") or "未填游戏"
        bg, fg = game_tag_colors(gname)
        gl = QLabel(gname)
        gl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        gl.setStyleSheet(f"QLabel {{ background-color: {bg}; color: {fg}; border-radius: 12px;"
                         f" padding: 0 11px; font-weight: 600; font-size: 12px; }}")
        pill_w = gl.sizeHint().width()
        gl.setFixedSize(pill_w, 24)
        cl = QLabel(t.get("content") or "")
        cl.setStyleSheet("color: #2F3E36; font-size: 12px; background: transparent;")
        h.addWidget(gl, 0)
        h.addWidget(cl, 1)
        return w

    def _text(self, r, c, text, color=None, editable=False, tip=""):
        item = QTableWidgetItem(text or "")
        if color is not None:
            item.setForeground(color)
        if editable:
            item.setFlags(Qt.ItemFlag.ItemIsEditable | Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
        if tip:
            item.setToolTip(tip)
        self.table.setItem(r, c, item)
        return item

    def _task_at(self, r):
        return self._rows[r] if 0 <= r < len(self._rows) else None

    def _item_changed(self, item):
        if self._loading:
            return
        t = self._task_at(item.row())
        if not t:
            return
        col = item.column()
        text = item.text().strip()
        if col == self.C_NAME:
            if not text:
                self.reload()
                return
            self.ctrl.update_task(t["id"], name=text)
        elif col == self.C_NOTE:
            self.ctrl.update_task(t["id"], note=text)
        elif col == self.C_AMOUNT:
            try:
                amt = parse_amount_text(text)
            except ValueError:
                self.ctrl.toast.emit("warn", "本单金额请填数字（如 15 或 12.5），或留空")
                self.reload()
                return
            self.ctrl.update_task(t["id"], amount=amt)

    def _double(self, r, c):
        t = self._task_at(r)
        if not t:
            return
        if c in self.INLINE:
            item = self.table.item(r, c)
            if item:
                self.table.editItem(item)
        elif c == self.C_DATE:
            d = ask_date(self, "修改日期", t["date"])
            if d and d != t["date"]:
                self.ctrl.update_task(t["id"], date=d)
        elif c == self.C_GC:
            values = ask_form(self, "修改游戏和内容", {"游戏": t["game"], "内容": t["content"]})
            if values:
                self.ctrl.update_task(t["id"], game=values["游戏"], content=values["内容"])
        elif c == self.C_TYPE:
            v = ask_choice(self, "修改类型", "类型", ["日常", "临时"], "日常" if t["type"] == "daily" else "临时")
            if v:
                self.ctrl.update_task(t["id"], type="daily" if v == "日常" else "temp")
        elif c == self.C_SPAN:
            segs = SegmentsDialog.edit(self, t)
            if segs is not None:
                self.ctrl.update_task(t["id"], segments=segs)
        elif c == self.C_STATUS:
            v = ask_choice(self, "修改状态", "状态", list(STATUS_TEXT.values()), STATUS_TEXT.get(t["status"]))
            if v:
                self.ctrl.update_task(t["id"], status={txt: k for k, txt in STATUS_TEXT.items()}[v])

    def _selected_task_ids(self):
        rows = sorted({i.row() for i in self.table.selectedIndexes() if i.isValid()})
        out = []
        for r in rows:
            t = self._task_at(r)
            if t and t["id"] not in out:
                out.append(t["id"])
        return out

    def _menu(self, pos):
        row = self.table.rowAt(pos.y())
        if row < 0:
            return
        selected_rows = {i.row() for i in self.table.selectedIndexes()}
        if row not in selected_rows:
            self.table.selectRow(row)
        ids = self._selected_task_ids()
        if len(ids) > 1:
            menu = QMenu(self)
            menu.addAction(f"删除选中的 {len(ids)} 条任务记录（保留文件）",
                           lambda: self.delete_selected_batch(ids, False))
            menu.addAction(f"删除选中的 {len(ids)} 条记录并移文件入回收站",
                           lambda: self.delete_selected_batch(ids, True))
            exec_menu(menu, self.table.viewport().mapToGlobal(pos))
            return
        t = self._task_at(row)
        if not t:
            return
        menu = self.build_menu(t)
        exec_menu(menu, self.table.viewport().mapToGlobal(pos))

    def delete_selected_batch(self, ids, delete_files=False):
        if not ids:
            return
        if not ask_yes(self, "批量删除任务记录",
                       f"确定删除选中的 {len(ids)} 条任务记录吗？会同步从「当日计划」移除对应项。\n" +
                       ("对应截图与录像会移入回收站（可还原）。" if delete_files else "磁盘上的截图与录像文件保留不动。")):
            return
        self.ctrl.delete_tasks(ids, delete_files=delete_files)

    def build_menu(self, t):
        folder = t.get("folder")
        menu = QMenu(self)
        menu.addAction("修改属性…", lambda: self.edit_attrs(t))
        menu.addSeparator()
        a = menu.addAction("打开任务文件夹")
        a.setEnabled(bool(folder) and os.path.isdir(folder))
        a.triggered.connect(lambda: capture.open_path(folder))
        rec = t.get("record_path")
        a = menu.addAction("打开录像")
        a.setEnabled(bool(rec) and os.path.isfile(rec))
        a.triggered.connect(lambda: capture.open_path(rec))
        menu.addSeparator()
        n1 = len([s for s in t["shots"] if s["kind"] == KIND_FIRST])
        n2 = len([s for s in t["shots"] if s["kind"] == KIND_LAST])
        label1 = "重新合并首图" if t.get("merged_first") else "合并首图"
        label2 = "重新合并尾图" if t.get("merged_last") else "合并尾图"
        a = menu.addAction(f"{label1}（{n1} 张）", lambda: self.ctrl.merge(t, KIND_FIRST))
        a.setEnabled(n1 > 0)
        a = menu.addAction(f"{label2}（{n2} 张）", lambda: self.ctrl.merge(t, KIND_LAST))
        a.setEnabled(n2 > 0)
        menu.addSeparator()
        menu.addAction("删除任务记录…", lambda: self.delete_task(t))
        return menu

    def delete_task(self, t):
        ans = ask_task_delete(self, t)
        if ans is not None:
            self.ctrl.delete_task(t["id"], delete_files=bool(ans))

    def edit_attrs(self, t):
        """任务表里右键「修改属性」：改完同步回当天计划项；日常任务还能同时更新总表。"""
        values, sync = ItemDialog.edit(self, t, self.ctrl.store.games())
        if not values:
            return
        if not values["name"]:
            self.ctrl.toast.emit("warn", "客户 / 老板 不能为空")
            return
        self.ctrl.update_task(t["id"], sync_customer=sync, **values)

    def _buttons(self, t, col):
        w = QWidget()
        w.setStyleSheet("background: transparent;")
        h = QHBoxLayout(w)
        h.setContentsMargins(4, 2, 4, 2)
        h.setSpacing(4)
        n1, n2 = len([s for s in t["shots"] if s["kind"] == KIND_FIRST]), len([s for s in t["shots"] if s["kind"] == KIND_LAST])
        if col == self.C_FIRST:
            b = _btn(f"首图 ({n1})" if n1 else "—", flat=True)
            b.setEnabled(n1 > 0)
            b.clicked.connect(lambda: self._open_merged(t, "merged_first", KIND_FIRST))
            h.addWidget(b)
        elif col == self.C_LAST:
            b = _btn(f"尾图 ({n2})" if n2 else "—", flat=True)
            b.setEnabled(n2 > 0)
            b.clicked.connect(lambda: self._open_merged(t, "merged_last", KIND_LAST))
            h.addWidget(b)
        else:
            rec = t.get("record_path")
            b = _btn("录像" if rec else "—", flat=True)
            b.setEnabled(bool(rec))
            if rec:
                b.clicked.connect(lambda: capture.open_path(rec))
                b.setToolTip(rec)
            h.addWidget(b)
        h.addStretch(1)
        return w

    def _open_merged(self, t, key, kind):
        merged = t.get(key)
        if merged and os.path.exists(merged):
            capture.open_path(merged)
            return
        shots = [s for s in t["shots"] if s["kind"] == kind]
        if shots:
            capture.open_path(shots[0]["path"])
        elif t.get("folder") and os.path.isdir(t.get("folder")):
            capture.open_path(t["folder"])

    def export_csv(self):
        rows = self._filtered()
        if not rows:
            return
        default = os.path.join(self.ctrl.settings["root_path"], f"代肝任务表_{self.month.currentText()}.csv")
        path = pick_save_path(self, "导出任务表", default, "CSV 文件 (*.csv)")
        if not path:
            return
        with open(path, "w", newline="", encoding="utf-8-sig") as f:
            w = csv.writer(f)
            w.writerow(["日期", "客户", "游戏", "内容", "类型", "时间", "有效用时(分)", "本单金额(元)", "状态", "录像", "备注", "文件夹"])
            for t in rows:
                main, sub = timefmt.format_segments(t["segments"])
                w.writerow([t["date"], t["name"], t["game"], t["content"], "日常" if t["type"] == "daily" else "临时",
                            f"{main} {sub}".strip(), timefmt.seg_seconds(t["segments"]) // 60,
                            t.get("amount") if t.get("amount") is not None else "",
                            STATUS_TEXT.get(t["status"], t["status"]),
                            t.get("record_path") or "", t.get("note", ""), t.get("folder") or ""])
        self.ctrl.toast.emit("info", f"已导出 {len(rows)} 条到 {path}")
