"""对话框：临时任务、修改任务属性、选图标、改预计用时、截图标签、总表客户编辑、任务表各列的编辑。"""
import datetime as dt
import re

from PySide6.QtCore import QDate, QSize, Qt, Signal
from PySide6.QtWidgets import (QAbstractSpinBox, QCalendarWidget, QCheckBox, QComboBox, QDialog,
                               QDialogButtonBox, QFormLayout, QGridLayout, QHBoxLayout, QInputDialog, QLabel,
                               QLineEdit, QPushButton, QSpinBox, QStackedWidget, QPlainTextEdit, QToolButton,
                               QVBoxLayout, QWidget)

from app import scheduler as S, timefmt
from app.models import new_schedule
from . import assets
from .shell import exec_dialog

LABEL_PRESETS = ["活动页面", "探索度", "贵重道具", "周本", "深渊", "日常", "体力"]


def _spin(low, high, suffix=""):
    """无边框箭头的数字框（深色主题下原生箭头看不见，直接去掉，滚轮和输入都能改）。"""
    sp = QSpinBox()
    sp.setRange(low, high)
    sp.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)
    sp.setSuffix(suffix)
    return sp


# ---------------------------------------------------------------- 选图标
class IconPickerDialog(QDialog):
    """点一个图标就选定。第一项是「默认」（临时任务 / 日常各自的自动图标）。"""

    def __init__(self, parent, default_icon, default_text="自动"):
        super().__init__(parent)
        self.setWindowTitle("选图标")
        self.chosen = ""
        v = QVBoxLayout(self)
        v.addWidget(_title("给这个任务换个图标"))
        grid = QGridLayout()
        grid.setSpacing(6)
        grid.addWidget(self._btn(default_icon, default_text, True), 0, 0, Qt.AlignmentFlag.AlignCenter)
        row, col = 1, 0
        for group, names in assets.ICON_CHOICES:
            lab = QLabel(group)
            lab.setObjectName("muted")
            grid.addWidget(lab, row, 0, 1, 9)
            row += 1
            for name in names:
                grid.addWidget(self._btn(name, name, False), row, col, Qt.AlignmentFlag.AlignCenter)
                col += 1
                if col == 9:
                    col, row = 0, row + 1
            if col:
                col, row = 0, row + 1
        v.addLayout(grid)
        v.addWidget(QLabel("点一下即选中。选「" + default_text + "」= 临时任务固定用一个图标，日常任务按内容关键词自动选。"))
        self.adjustSize()

    def _btn(self, icon, text, is_default):
        b = QToolButton()
        if is_default:
            b.setText(text)
            b.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        else:
            b.setFixedSize(44, 44)
        assets.set_btn_icon(b, icon, 28)
        b.setToolTip(text)
        b.clicked.connect(lambda: self._pick("" if is_default else icon))
        return b

    def _pick(self, name):
        self.chosen = name
        self.accept()


class IconField(QWidget):
    """表单里的「图标」一行：当前图标 + 说明，点一下弹选图标对话框。icon() 为空 = 用默认。"""

    def __init__(self, default_icon, current="", default_text="自动", parent=None):
        super().__init__(parent)
        self._icon = current or ""
        self._default_icon, self._default_text = default_icon, default_text
        h = QHBoxLayout(self)
        h.setContentsMargins(0, 0, 0, 0)
        self.btn = QToolButton()
        self.btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.btn.clicked.connect(self._pick)
        h.addWidget(self.btn)
        h.addStretch(1)
        self._refresh()

    def _refresh(self):
        name = self._icon or self._default_icon
        assets.set_btn_icon(self.btn, name, 22)
        self.btn.setText(self._icon or f"默认（{self._default_text}）")

    def _pick(self):
        dlg = IconPickerDialog(self, self._default_icon, self._default_text)
        if exec_dialog(dlg) == QDialog.DialogCode.Accepted:
            self._icon = dlg.chosen
            self._refresh()

    def icon(self):
        return self._icon


# ---------------------------------------------------------------- 修改计划项属性
class ItemDialog(QDialog):
    """悬浮窗 / 当日计划里右键「修改属性」。values() 对应 controller.update_item 的字段。"""

    def __init__(self, parent, item, games):
        super().__init__(parent)
        self.item = item
        self.setWindowTitle("修改任务属性")
        self.setMinimumWidth(380)
        v = QVBoxLayout(self)
        v.addWidget(_title("修改任务属性"))
        form = QFormLayout()
        self.name = QLineEdit(item.get("name") or "")
        self.game = QComboBox()
        self.game.setEditable(True)
        self.game.addItems(games)
        self.game.setCurrentText(item.get("game") or "")
        self.content = QLineEdit(item.get("content") or "")
        self.est = _spin(0, 600, " 分钟")
        self.est.setSpecialValueText("不设预计用时")
        self.est.setValue(item.get("est_minutes") or 0)
        self.icon = IconField(assets.icon_for_item(item), item.get("icon") or "",
                              "临时" if item.get("type") == "temp" else "按内容")
        self.note = QLineEdit(item.get("note") or "")
        form.addRow("客户 / 老板", self.name)
        form.addRow("游戏", self.game)
        form.addRow("内容", self.content)
        form.addRow("预计用时", self.est)
        form.addRow("图标", self.icon)
        form.addRow("备注", self.note)
        v.addLayout(form)
        self.sync = QCheckBox("同时更新总表里的这个客户（以后每天都用新属性）")
        self.sync.setVisible(item.get("type") == "daily" and bool(item.get("source_id")))
        v.addWidget(self.sync)
        v.addWidget(QLabel("修改预计用时会立刻反映到「预计完成时间」。"))
        buttons = ok_cancel()
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        v.addWidget(buttons)

    def values(self):
        return {"name": self.name.text().strip(), "game": self.game.currentText().strip(),
                "content": self.content.text().strip(), "est_minutes": self.est.value() or None,
                "icon": self.icon.icon(), "note": self.note.text().strip()}

    @staticmethod
    def edit(parent, item, games):
        dlg = ItemDialog(parent, item, games)
        if exec_dialog(dlg) == QDialog.DialogCode.Accepted:
            return dlg.values(), dlg.sync.isChecked()
        return None, False


# ---------------------------------------------------------------- 任务表各列的编辑
def ask_form(parent, title, fields):
    """几个文本框的小表单。fields: {标签: 当前值}。返回 {标签: 新值} 或 None。"""
    dlg = QDialog(parent)
    dlg.setWindowTitle(title)
    v = QVBoxLayout(dlg)
    v.addWidget(_title(title))
    form = QFormLayout()
    edits = {}
    for label, value in fields.items():
        e = QLineEdit(str(value or ""))
        e.returnPressed.connect(dlg.accept)
        form.addRow(label, e)
        edits[label] = e
    v.addLayout(form)
    buttons = ok_cancel()
    buttons.accepted.connect(dlg.accept)
    buttons.rejected.connect(dlg.reject)
    v.addWidget(buttons)
    if exec_dialog(dlg) == QDialog.DialogCode.Accepted:
        return {k: e.text().strip() for k, e in edits.items()}
    return None


def ask_choice(parent, title, label, options, current=""):
    dlg = QInputDialog(parent)
    dlg.setWindowTitle(title)
    dlg.setLabelText(label)
    dlg.setComboBoxItems(options)
    dlg.setComboBoxEditable(False)
    dlg.setCurrentText(current or options[0])
    if exec_dialog(dlg) == QDialog.DialogCode.Accepted:
        return dlg.textValue()
    return None


def ask_date(parent, title, current):
    dlg = QDialog(parent)
    dlg.setWindowTitle(title)
    v = QVBoxLayout(dlg)
    v.addWidget(_title(title))
    field = DateField(QDate.fromString(current, "yyyy-MM-dd") if current else QDate.currentDate())
    v.addWidget(field)
    buttons = ok_cancel()
    buttons.accepted.connect(dlg.accept)
    buttons.rejected.connect(dlg.reject)
    v.addWidget(buttons)
    if exec_dialog(dlg) == QDialog.DialogCode.Accepted:
        return field.date().toString("yyyy-MM-dd")
    return None


_SEG_RE = re.compile(r"^\s*(?:(\d{1,2})-(\d{1,2})\s+)?(\d{1,2}):(\d{2})\s*(?:-\s*(?:(\d{1,2})-(\d{1,2})\s+)?(\d{1,2}):(\d{2}))?\s*$")


def parse_segments(text, base_date):
    """把 '14:02-15:10' 这样的行解析成 [[start_iso, end_iso|None], ...]；跨天可写 '12-31 23:50-00:10'。
    有错返回 (None, 行号)。"""
    out = []
    for i, raw in enumerate(text.splitlines(), start=1):
        line = raw.strip().replace("–", "-").replace("—", "-").replace("～", "-").replace("至", "-")
        if not line:
            continue
        m = _SEG_RE.match(line)
        if not m:
            return None, i
        sm, sd, sh, smin, em, ed, eh, emin = m.groups()

        def mk(month, day, hour, minute):
            d = base_date.replace(month=int(month), day=int(day)) if month else base_date
            try:
                return dt.datetime.combine(d, dt.time(int(hour), int(minute))).replace(microsecond=0)
            except ValueError:
                return None

        start = mk(sm, sd, sh, smin)
        end = mk(em, ed, eh, emin) if eh is not None else None
        if start is None or (eh is not None and end is None):
            return None, i
        if end and end <= start and not (em or ed):
            end += dt.timedelta(days=1)      # 同一天的 23:50-00:10
        out.append([start.isoformat(), end.isoformat() if end else None])
    return out, 0


def format_segments_lines(segments, base_date):
    lines = []
    for s, e in segments or []:
        start = dt.datetime.fromisoformat(s)
        pre = "" if start.date() == base_date else f"{start:%m-%d} "
        if e:
            end = dt.datetime.fromisoformat(e)
            end_txt = f"{end:%H:%M}" if end.date() == start.date() else f"{end:%m-%d} {end:%H:%M}"
        else:
            end_txt = ""
        lines.append(f"{pre}{start:%H:%M}" + (f"-{end_txt}" if end_txt else ""))
    return "\n".join(lines)


class SegmentsDialog(QDialog):
    """任务表「时间」列：一行一段，HH:MM-HH:MM；只写开始时间 = 进行中。"""

    def __init__(self, parent, task):
        super().__init__(parent)
        self.setWindowTitle("修改时间段")
        self.setMinimumWidth(360)
        self.task = task
        v = QVBoxLayout(self)
        v.addWidget(_title(f"{task['name']} · {task['content']} 的时间段"))
        self.edit = QPlainTextEdit()
        base = dt.date.fromisoformat(task["date"])
        self.edit.setPlainText(format_segments_lines(task["segments"], base))
        self.edit.setFixedHeight(120)
        v.addWidget(self.edit)
        v.addWidget(QLabel("每行一段时间，例如 14:02-15:10；中途暂停就写多行；只写开始时间表示还在进行。\n"
                           "跨天写 12-31 23:50-00:10。"))
        self.error = QLabel()
        self.error.setStyleSheet("color: #E24B4B;")
        v.addWidget(self.error)
        buttons = ok_cancel()
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)
        v.addWidget(buttons)

    def _accept(self):
        segs, bad = parse_segments(self.edit.toPlainText(), dt.date.fromisoformat(self.task["date"]))
        if segs is None:
            self.error.setText(f"第 {bad} 行看不懂，请按 14:02-15:10 的格式写")
            return
        self.segments = segs
        self.accept()

    @staticmethod
    def edit(parent, task):
        dlg = SegmentsDialog(parent, task)
        if exec_dialog(dlg) == QDialog.DialogCode.Accepted:
            return dlg.segments
        return None


class DateField(QWidget):
    """日期选择：只读输入框 + 「选…」按钮弹日历。接口对齐 QDateEdit 用到的部分。"""
    dateChanged = Signal(QDate)

    def __init__(self, date=None, parent=None):
        super().__init__(parent)
        self._date = date or QDate.currentDate()
        h = QHBoxLayout(self)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(6)
        self.edit = QLineEdit(self._date.toString("yyyy-MM-dd"))
        self.edit.setReadOnly(True)
        self.btn = QPushButton("选…")
        self.btn.setFixedWidth(46)
        self.btn.clicked.connect(self._pick)
        h.addWidget(self.edit, 1)
        h.addWidget(self.btn)

    def date(self):
        return self._date

    def setDate(self, d):
        self._date = d
        self.edit.setText(d.toString("yyyy-MM-dd"))
        self.dateChanged.emit(d)

    def _pick(self):
        dlg = QDialog(self)
        dlg.setWindowTitle("选择日期")
        v = QVBoxLayout(dlg)
        cal = QCalendarWidget()
        cal.setSelectedDate(self._date)
        cal.activated.connect(lambda d: (self.setDate(d), dlg.accept()))
        v.addWidget(cal)
        buttons = ok_cancel()
        buttons.accepted.connect(lambda: (self.setDate(cal.selectedDate()), dlg.accept()))
        buttons.rejected.connect(dlg.reject)
        v.addWidget(buttons)
        exec_dialog(dlg)


def _title(text):
    lab = QLabel(text)
    lab.setObjectName("title")
    return lab


def ok_cancel():
    """对话框底部的「确定 / 取消」：确定是黑色主按钮。"""
    buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
    ok = buttons.button(QDialogButtonBox.StandardButton.Ok)
    ok.setText("确定")
    ok.setProperty("accent", True)
    ok.setDefault(True)
    buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("取消")
    return buttons


def ask_label(parent, kind):
    """给截图加自定义标签。返回标签文本；用户取消返回 None；直接确定返回 ''（用默认标签）。"""
    dlg = QInputDialog(parent)
    dlg.setWindowTitle(f"{kind}：加个标签")
    dlg.setLabelText("标签（留空就用默认标签）")
    dlg.setComboBoxItems([""] + LABEL_PRESETS)
    dlg.setComboBoxEditable(True)
    if exec_dialog(dlg) == QDialog.DialogCode.Accepted:
        return dlg.textValue().strip()
    return None


class MinutesDialog(QDialog):
    """预计用时：一个数字框，0 = 不设。"""

    def __init__(self, parent, title, current=None, allow_none=True):
        super().__init__(parent)
        self.setWindowTitle(title)
        v = QVBoxLayout(self)
        v.addWidget(_title(title))
        row = QHBoxLayout()
        self.spin = _spin(0 if allow_none else 1, 600, " 分钟")
        if allow_none:
            self.spin.setSpecialValueText("不设预计用时")
        self.spin.setValue(current or 0)
        self.spin.setFocus()
        self.spin.selectAll()
        row.addWidget(self.spin, 1)
        v.addLayout(row)
        buttons = ok_cancel()
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        v.addWidget(buttons)
        self.spin.editingFinished.connect(self.accept)

    def value(self):
        return self.spin.value() or None


def ask_minutes(parent, title, current=None, allow_none=True):
    dlg = MinutesDialog(parent, title, current, allow_none)
    if exec_dialog(dlg) == QDialog.DialogCode.Accepted:
        return dlg.value(), True
    return None, False


class TempTaskDialog(QDialog):
    def __init__(self, parent, games):
        super().__init__(parent)
        self.setWindowTitle("加一个临时代肝任务")
        v = QVBoxLayout(self)
        v.addWidget(_title("临时代肝任务"))
        form = QFormLayout()
        self.name = QLineEdit()
        self.game = QComboBox()
        self.game.setEditable(True)
        self.game.addItems(games)
        self.content = QLineEdit()
        self.est = _spin(0, 600, " 分钟")
        self.est.setSpecialValueText("不设预计用时")
        self.icon = IconField(assets.TEMP_ICON, default_text="临时任务的固定图标")
        self.game.lineEdit().returnPressed.connect(self.accept)
        self.content.returnPressed.connect(self.accept)
        form.addRow("客户 / 老板", self.name)
        form.addRow("游戏", self.game)
        form.addRow("内容", self.content)
        form.addRow("预计用时", self.est)
        form.addRow("图标", self.icon)
        v.addLayout(form)
        v.addWidget(QLabel("临时任务当天没做完会自动顺延到次日。"))
        buttons = ok_cancel()
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        v.addWidget(buttons)

    def values(self):
        return (self.name.text().strip(), self.game.currentText().strip(), self.content.text().strip(),
                self.est.value() or None, self.icon.icon())

    @staticmethod
    def create(parent, games):
        dlg = TempTaskDialog(parent, games)
        if exec_dialog(dlg) == QDialog.DialogCode.Accepted:
            return dlg.values()
        return None


class _DatesPicker(QDialog):
    """从日历上点选多个日期。"""

    def __init__(self, parent, chosen):
        super().__init__(parent)
        self.setWindowTitle("选择代肝日期")
        self.chosen = set(chosen)
        v = QVBoxLayout(self)
        self.cal = QCalendarWidget()
        self.cal.setGridVisible(True)
        self.cal.activated.connect(self.toggle)
        v.addWidget(self.cal, 1)
        self.lab = QLabel()
        self.lab.setObjectName("muted")
        v.addWidget(self.lab)
        buttons = ok_cancel()
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        v.addWidget(buttons)
        self._refresh()

    def toggle(self, qdate):
        key = qdate.toString("yyyy-MM-dd")
        self.chosen.discard(key) if key in self.chosen else self.chosen.add(key)
        self._refresh()

    def _refresh(self):
        self.lab.setText("已选：" + ("、".join(sorted(self.chosen)) if self.chosen else "无") + "\n（点日期可选中 / 取消）")


class CustomerDialog(QDialog):
    """新增 / 编辑日常客户。values() 返回 controller.save_customer 需要的 form。"""

    def __init__(self, parent, games, customer=None):
        super().__init__(parent)
        self.customer = customer
        self.setWindowTitle("编辑日常客户" if customer else "新增日常客户")
        self.setMinimumWidth(460)
        v = QVBoxLayout(self)
        v.addWidget(_title(self.windowTitle()))
        form = QFormLayout()
        form.setLabelAlignment(Qt.AlignmentFlag.AlignRight)
        self.name = QLineEdit()
        self.game = QComboBox()
        self.game.setEditable(True)
        self.game.addItems(games)
        self.content = QLineEdit()
        self.est = _spin(0, 600, " 分钟")
        self.est.setSpecialValueText("不设预计用时")
        self.price = QLineEdit()
        self.contact = QLineEdit()
        self.account = QLineEdit()
        self.note = QLineEdit()
        self.icon = IconField(assets.icon_for_content(self.content.text()), default_text="按内容自动")
        self.content.textChanged.connect(self._icon_default)
        form.addRow("客户 / 老板 *", self.name)
        form.addRow("游戏 *", self.game)
        form.addRow("代肝内容 *", self.content)
        form.addRow("预计用时", self.est)
        form.addRow("图标", self.icon)
        v.addLayout(form)

        # 日期规则
        v.addWidget(QLabel("<b>需代肝的日期</b>"))
        rule_row = QHBoxLayout()
        self.rule = QComboBox()
        self.rule.addItems(["每天", "每周选星期几", "隔 N 天", "指定日期"])
        rule_row.addWidget(self.rule)
        rule_row.addStretch(1)
        v.addLayout(rule_row)
        self.rule_pages = QStackedWidget()
        # 每周
        w = QWidget()
        h = QHBoxLayout(w)
        h.setContentsMargins(0, 0, 0, 0)
        self.week_btns = []
        for i, name in enumerate(["一", "二", "三", "四", "五", "六", "日"], start=1):
            b = QToolButton()
            b.setText(name)
            b.setCheckable(True)
            b.setFixedSize(34, 28)
            b.clicked.connect(self._update_preview)
            h.addWidget(b)
            self.week_btns.append(b)
        h.addStretch(1)
        self.rule_pages.addWidget(w)
        # 隔 N 天
        w = QWidget()
        h = QHBoxLayout(w)
        h.setContentsMargins(0, 0, 0, 0)
        h.addWidget(QLabel("每"))
        self.every = _spin(1, 60)
        h.addWidget(self.every)
        h.addWidget(QLabel("天一次，从"))
        self.every_start = DateField()
        h.addWidget(self.every_start)
        h.addStretch(1)
        self.every.valueChanged.connect(lambda _n: self._update_preview())
        self.every_start.dateChanged.connect(lambda _d: self._update_preview())
        self.rule_pages.addWidget(w)
        # 指定日期
        w = QWidget()
        h = QHBoxLayout(w)
        h.setContentsMargins(0, 0, 0, 0)
        self.dates = []
        self.dates_lab = QLabel("还没选日期")
        h.addWidget(self.dates_lab, 1)
        pick = QPushButton("从日历选…")
        pick.clicked.connect(self._pick_dates)
        h.addWidget(pick)
        self.rule_pages.addWidget(w)
        v.addWidget(self.rule_pages)
        self.rule.currentIndexChanged.connect(self.rule_pages.setCurrentIndex)
        self.rule.currentIndexChanged.connect(lambda _i: self._update_preview())

        range_row = QHBoxLayout()
        self.start_check = QCheckBox("起始日期")
        self.start_date = DateField()
        self.expire_check = QCheckBox("到期日")
        self.expire_date = DateField(QDate.currentDate().addMonths(1))
        for wdg in (self.start_check, self.start_date, self.expire_check, self.expire_date):
            range_row.addWidget(wdg)
        range_row.addStretch(1)
        self.start_check.toggled.connect(self.start_date.setEnabled)
        self.expire_check.toggled.connect(self.expire_date.setEnabled)
        self.start_date.setEnabled(False)
        self.expire_date.setEnabled(False)
        self.start_check.toggled.connect(lambda _b: self._update_preview())
        self.expire_check.toggled.connect(lambda _b: self._update_preview())
        self.start_date.dateChanged.connect(lambda _d: self._update_preview())
        self.expire_date.dateChanged.connect(lambda _d: self._update_preview())
        v.addLayout(range_row)
        self.preview = QLabel()
        self.preview.setObjectName("muted")
        self.preview.setWordWrap(True)
        v.addWidget(self.preview)

        form2 = QFormLayout()
        form2.addRow("价格 / 包月费", self.price)
        form2.addRow("联系方式", self.contact)
        form2.addRow("账号备注（不建议存密码）", self.account)
        form2.addRow("备注", self.note)
        v.addLayout(form2)

        buttons = ok_cancel()
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)
        v.addWidget(buttons)
        if customer:
            self._load(customer)

    # ---------- 读写 ----------
    def _qdate(self, s):
        return QDate.fromString(s, "yyyy-MM-dd") if s else QDate.currentDate()

    def _load(self, c):
        s = c["schedule"]
        self.name.setText(c["name"])
        self.game.setCurrentText(c["game"])
        self.content.setText(c["content"])
        self.est.setValue(c.get("est_minutes") or 0)
        self.price.setText(c.get("price", ""))
        self.contact.setText(c.get("contact", ""))
        self.account.setText(c.get("account_note", ""))
        self.note.setText(c.get("note", ""))
        self.icon._icon = c.get("icon") or ""
        self._icon_default()
        t = s.get("type", "daily")
        self.rule.setCurrentIndex({"daily": 0, "weekly": 1, "interval": 2, "dates": 3}.get(t, 0))
        for i, b in enumerate(self.week_btns, start=1):
            b.setChecked(i in (s.get("weekdays") or []))
        self.every.setValue(int(s.get("interval_days") or 1))
        self.every_start.setDate(self._qdate(s.get("start_date")))
        self.dates = list(s.get("dates") or [])
        if s.get("start_date"):
            self.start_date.setDate(self._qdate(s["start_date"]))
            self.start_check.setChecked(True)
        if s.get("expire_date"):
            self.expire_date.setDate(self._qdate(s["expire_date"]))
            self.expire_check.setChecked(True)
        self._refresh_dates()
        self._update_preview()

    def _icon_default(self):
        self.icon._default_icon = assets.icon_for_content(self.content.text())
        self.icon._refresh()

    def _pick_dates(self):
        dlg = _DatesPicker(self, self.dates)
        if exec_dialog(dlg) == QDialog.DialogCode.Accepted:
            self.dates = sorted(dlg.chosen)
            self._refresh_dates()
            self._update_preview()

    def _refresh_dates(self):
        self.dates_lab.setText("、".join(self.dates) if self.dates else "还没选日期")

    def schedule(self):
        kind = self.rule.currentIndex()
        start = self.start_date.date().toString("yyyy-MM-dd") if self.start_check.isChecked() else None
        expire = self.expire_date.date().toString("yyyy-MM-dd") if self.expire_check.isChecked() else None
        if kind == 1:
            s = new_schedule("weekly", weekdays=[i for i, b in enumerate(self.week_btns, start=1) if b.isChecked()],
                             start_date=start, expire_date=expire)
        elif kind == 2:
            s = new_schedule("interval", interval_days=self.every.value(),
                             start_date=self.every_start.date().toString("yyyy-MM-dd"), expire_date=expire)
        elif kind == 3:
            s = new_schedule("dates", dates=list(self.dates), start_date=start, expire_date=expire)
        else:
            s = new_schedule("daily", start_date=start, expire_date=expire)
        return s

    def values(self):
        return {
            "name": self.name.text().strip(), "game": self.game.currentText().strip(),
            "content": self.content.text().strip(), "est_minutes": self.est.value() or None,
            "icon": self.icon.icon(),
            "schedule": self.schedule(), "price": self.price.text().strip(),
            "contact": self.contact.text().strip(), "account_note": self.account.text().strip(),
            "note": self.note.text().strip(),
        }

    def _accept(self):
        v = self.values()
        problems = []
        if not v["name"]:
            problems.append("客户名")
        if not v["game"]:
            problems.append("游戏")
        if not v["content"]:
            problems.append("代肝内容")
        if self.rule.currentIndex() == 1 and not v["schedule"]["weekdays"]:
            problems.append("至少选一个星期")
        if self.rule.currentIndex() == 3 and not v["schedule"]["dates"]:
            problems.append("至少选一个日期")
        if self.expire_check.isChecked() and self.start_check.isChecked() and v["schedule"]["expire_date"] < v["schedule"]["start_date"]:
            problems.append("到期日不能早于起始日期")
        if problems:
            self.preview.setText("请补全：" + "、".join(problems))
            return
        self.accept()

    def _update_preview(self):
        try:
            nxt = S.next_dates(self.schedule(), dt.date.today(), 5)
            text = "接下来：" + ("、".join(nxt) if nxt else "没有命中的日期")
        except Exception:
            text = ""
        self.preview.setText(text)

    @staticmethod
    def create(parent, games, customer=None):
        dlg = CustomerDialog(parent, games, customer)
        if exec_dialog(dlg) == QDialog.DialogCode.Accepted:
            return dlg.values()
        return None
