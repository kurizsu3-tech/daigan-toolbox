"""当日计划列表：自绘行（委托），支持拖动排序、点右侧的框直接勾选完成。悬浮窗和主窗口共用。"""
import datetime as dt
import os

from PySide6.QtCore import QPointF, QRect, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen, QPolygonF
from PySide6.QtWidgets import (QAbstractItemView, QListWidget, QListWidgetItem, QMenu, QStyle,
                               QStyledItemDelegate)

from app import capture, scheduler as S
from . import assets, style as st
from .shell import ask_yes, exec_menu

ROW_H = 58
BOX = 20                      # 右侧完成框的边长


def status_is_current(ctrl, item_id):
    cur = ctrl.data.get("current")
    return bool(cur and cur.get("item_id") == item_id)


def box_rect(row_rect):
    """完成框在行里的位置：绘制和点击判定共用。"""
    r = row_rect.adjusted(6, 3, -6, -3)
    return QRect(r.right() - 22, r.center().y() - BOX // 2, BOX, BOX)


def draw_status_box(p, rect, status, current=False, hover=False):
    """右侧圆角勾选框：浅绿边 = 待办，绿底白勾 = 完成，灰底横线 = 跳过，绿/深色三角 = 进行中。"""
    x, y, size = rect.x(), rect.y(), rect.width()
    r = QRectF(x, y, size, size)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    white = QColor("#FFFFFF")
    fill, glyph, glyph_color, border = st.CARD, None, white, QColor("#8FB5A1")
    if status == "done":
        fill, glyph, glyph_color, border = st.ACCENT, "check", white, st.ACCENT
    elif status == "skip":
        fill, glyph, glyph_color, border = st.DIM, "dash", white, st.DIM
    elif status == "inprogress":
        fill = st.ACCENT if current else st.ACCENT_DK
        glyph, glyph_color, border = "play", white, fill
    elif status == "aborted":
        fill, glyph, glyph_color, border = QColor("#FFF6F6"), "cross", st.RED, st.RED
    p.setPen(QPen(border, 1.4) if status in ("todo", "aborted") else Qt.PenStyle.NoPen)
    p.setBrush(fill)
    p.drawRoundedRect(r.adjusted(0.5, 0.5, -0.5, -0.5), 6, 6)
    if glyph == "check":
        p.setPen(QPen(glyph_color, 2.3, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        p.drawLine(QPointF(x + size * 0.26, y + size * 0.52), QPointF(x + size * 0.44, y + size * 0.7))
        p.drawLine(QPointF(x + size * 0.44, y + size * 0.7), QPointF(x + size * 0.76, y + size * 0.3))
    elif glyph == "dash":
        p.setPen(QPen(glyph_color, 2.3, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawLine(QPointF(x + size * 0.28, y + size / 2), QPointF(x + size * 0.72, y + size / 2))
    elif glyph == "play":
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(glyph_color)
        p.drawPolygon(QPolygonF([QPointF(x + size * 0.38, y + size * 0.27), QPointF(x + size * 0.72, y + size / 2),
                                 QPointF(x + size * 0.38, y + size * 0.73)]))
    elif glyph == "cross":
        p.setPen(QPen(glyph_color, 2.1, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawLine(QPointF(x + size * 0.32, y + size * 0.32), QPointF(x + size * 0.68, y + size * 0.68))
        p.drawLine(QPointF(x + size * 0.68, y + size * 0.32), QPointF(x + size * 0.32, y + size * 0.68))
    if hover:
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(st.ACCENT, 1.3))
        p.drawRoundedRect(r.adjusted(-3.0, -3.0, 3.0, 3.0), 8, 8)
        p.setPen(Qt.PenStyle.NoPen)


class PlanDelegate(QStyledItemDelegate):
    def __init__(self, ctrl, compact=True):
        super().__init__()
        self.ctrl = ctrl
        self.compact = compact
        self.row_height = ROW_H
        self.eta = {}                # item_id -> 预计完成 datetime（只有今天的计划才有）
        self.now = dt.datetime.now()
        self.hover_row = -1

    def sizeHint(self, option, index):
        return QSize(0, self.row_height)

    def _right_text(self, it):
        if self.eta:
            return S.eta_text(self.eta, it, self.now)
        return f"≈{it['est_minutes']}分" if it["status"] not in ("done", "skip") and it.get("est_minutes") else ""

    def paint(self, painter, option, index):
        it = index.data(Qt.ItemDataRole.UserRole)
        if not it:
            return
        r = option.rect.adjusted(5, 4, -5, -4)
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        hovered = index.row() == self.hover_row
        current = status_is_current(self.ctrl, it["id"])
        status = it["status"]
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        path = QPainterPath()
        path.addRoundedRect(QRectF(r), 11, 11)
        border = st.ACCENT if (current or selected) else (QColor("#B8DDC9") if hovered else QColor("#E4EFE8"))
        painter.setPen(QPen(border, 1.2 if (current or selected) else 1.0))
        zebra = QColor("#E3F2EA") if index.row() % 2 == 1 else QColor("#FFFFFF")
        bg = QColor("#D4EFE0") if selected else (QColor("#E1F3E8") if current else (QColor("#E4F4EB") if hovered else zebra))
        painter.setBrush(bg)
        painter.drawPath(path)

        painter.setBrush(st.DIM)
        painter.setPen(Qt.PenStyle.NoPen)
        for dy in (-6, 0, 6):
            painter.drawEllipse(QPointF(r.x() + 10, r.center().y() + dy), 1.5, 1.5)

        cx, cy = r.x() + 31, r.center().y()
        temp = it["type"] == "temp"
        painter.setBrush(st.TEMP_ICON_BG if temp else st.ICON_BG)
        painter.drawEllipse(QPointF(cx, cy), 16, 16)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(QColor("#FFFFFF"), 1.4))
        painter.drawEllipse(QPointF(cx, cy), 15.5, 15.5)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawPixmap(QRect(cx - 11, cy - 11, 22, 22), assets.pixmap(assets.icon_for_item(it), 22))

        # 右侧：完成框 + 预计完成时间（第二行右端）
        box = box_rect(option.rect)
        draw_status_box(painter, box, status, current, index.row() == self.hover_row)
        right = box.left() - 10
        small = st.font(11)
        right_text = self._right_text(it)
        right_w = 0
        if right_text:
            painter.setFont(small)
            right_w = painter.fontMetrics().horizontalAdvance(right_text)
            painter.setPen(st.ACCENT_DK if current else st.MUTED)
            painter.drawText(QRect(right - right_w, r.y() + 29, right_w, 20),
                             Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, right_text)
        x = cx + 22
        text_w = right - x
        if text_w <= 40:
            return
        name_w = text_w
        dim = status in ("done", "skip")

        # 第一行：客户名 + 标签
        painter.setFont(st.font(13, True))
        painter.setPen(st.DIM if dim else st.INK)
        name = painter.fontMetrics().elidedText(it["name"] or "未命名", Qt.TextElideMode.ElideRight, name_w)
        painter.drawText(QRect(x, r.y() + 4, name_w, 22), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, name)
        if status == "done":
            nw = painter.fontMetrics().horizontalAdvance(name)
            painter.setPen(QPen(st.DIM, 1.2))
            yy = r.y() + 15
            painter.drawLine(x, yy, x + nw, yy)
        nx = x + painter.fontMetrics().horizontalAdvance(name) + 8
        tag_font = st.font(10, True)
        for tag, color in self._tags(it):
            painter.setFont(tag_font)
            tw = painter.fontMetrics().horizontalAdvance(tag) + 10
            if nx + tw > right - 8:
                break
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(color)
            painter.drawRect(QRectF(nx, r.y() + 8, tw, 15))
            painter.setPen(QColor("#FFFFFF"))
            painter.drawText(QRect(nx, r.y() + 8, tw, 15), Qt.AlignmentFlag.AlignCenter, tag)
            nx += tw + 4

        # 第二行：游戏 · 内容
        painter.setFont(small)
        painter.setPen(st.DIM if dim else st.MUTED)
        second = " · ".join(p for p in (it.get("game"), it.get("content")) if p)
        second_w = text_w - right_w - 8 if right_w else text_w
        second = painter.fontMetrics().elidedText(second, Qt.TextElideMode.ElideRight, max(10, second_w))
        painter.drawText(QRect(x, r.y() + 29, max(10, second_w), 20), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, second)

    def _tags(self, it):
        tags = []
        if it.get("is_quick"):
            tags.append(("快速任务", st.ACCENT_DK))
        elif it["type"] == "temp":
            tags.append(("临时", st.ORANGE))
        if it.get("carried_from"):
            tags.append((f"顺延自{it['carried_from'][5:]}", st.AMBER))
        if it["status"] == "skip":
            tags.append(("跳过", st.DIM))
        if it["status"] == "aborted":
            tags.append(("中断", st.RED))
        return tags


class PlanList(QListWidget):
    moveRequested = Signal(int, int)       # 源行 -> 目标行
    startRequested = Signal(str)           # 任务 id
    editRequested = Signal(str)            # 修改属性
    estRequested = Signal(str)             # 改预计用时
    doneToggled = Signal(str)              # 点了右侧的完成框

    def __init__(self, ctrl, parent=None, compact=True):
        super().__init__(parent)
        self.ctrl = ctrl
        self.date_str = None
        self.delegate = PlanDelegate(ctrl, compact)
        self.setItemDelegate(self.delegate)
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.setDragEnabled(True)
        self.setAcceptDrops(True)
        self.setDragDropMode(QAbstractItemView.DragDropMode.DragDrop)
        self.setDefaultDropAction(Qt.DropAction.MoveAction)
        self.setDragDropOverwriteMode(False)
        self.setDropIndicatorShown(True)
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setMouseTracking(True)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(self._menu)
        self.itemDoubleClicked.connect(self._double)
        self.setStyleSheet("QListWidget { background: transparent; border: none; padding: 0; }")
        self._press_row = -1
        self._hover_row = -1
        self.read_only = False          # 历史 / 未来预览：只能看，不能改
        # 预计完成时间随"现在"变化：每 30 秒重画一次
        self._eta_timer = QTimer(self)
        self._eta_timer.setInterval(30000)
        self._eta_timer.timeout.connect(self.tick_eta)
        self._eta_timer.start()

    def reload(self, plan):
        self.date_str = plan["date"]
        today = self.ctrl.today() == dt.date.fromisoformat(plan["date"])
        self.delegate.eta = self.ctrl.eta(plan["date"]) if today else {}
        self.delegate.now = dt.datetime.now()
        self.clear()
        for it in plan["items"]:
            item = QListWidgetItem()
            item.setData(Qt.ItemDataRole.UserRole, it)
            item.setSizeHint(QSize(0, self.delegate.row_height))
            self.addItem(item)
        self.viewport().update()

    def set_read_only(self, on):
        self.read_only = bool(on)
        self.setDragEnabled(not self.read_only)

    def tick_eta(self):
        """重算预计完成时间并重画（进行中的任务剩余时间在变）。"""
        if self.date_str and self.ctrl.today() == dt.date.fromisoformat(self.date_str):
            self.delegate.eta = self.ctrl.eta(self.date_str)
            self.delegate.now = dt.datetime.now()
            self.viewport().update()

    def day(self):
        return dt.date.fromisoformat(self.date_str) if self.date_str else None

    def data_at(self, row):
        item = self.item(row)
        return item.data(Qt.ItemDataRole.UserRole) if item else None

    def _box_at(self, pos):
        idx = self.indexAt(pos)
        if idx.isValid() and box_rect(self.visualRect(idx)).adjusted(-6, -6, 6, 6).contains(pos):
            return idx
        return None

    def _double(self, item):
        if self.read_only:
            return
        d = item.data(Qt.ItemDataRole.UserRole)
        if d and d["status"] != "done":
            self.startRequested.emit(d["id"])

    def keyPressEvent(self, e):
        if self.read_only:
            super().keyPressEvent(e)
            return
        if e.key() in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace) and len(self.selected_item_ids()) > 1:
            self.remove_selected(self)
            return
        d = self.data_at(self.currentRow())
        if d and e.key() in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace):
            if self.ctrl.remove_item(self.day(), d["id"]):
                self.setCurrentRow(-1)
            return
        if d and e.key() == Qt.Key.Key_Space:
            self.doneToggled.emit(d["id"])
            return
        if d and e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and d["status"] != "done":
            self.startRequested.emit(d["id"])
            return
        super().keyPressEvent(e)

    def mouseMoveEvent(self, e):
        pos = e.position().toPoint()
        over_box = self._box_at(pos) is not None
        self.viewport().setCursor(Qt.CursorShape.PointingHandCursor if over_box else Qt.CursorShape.ArrowCursor)
        idx = self.indexAt(pos)
        row = idx.row() if idx.isValid() else -1
        if row != self.delegate.hover_row:
            self.delegate.hover_row = row
            self.viewport().update()
        super().mouseMoveEvent(e)

    def leaveEvent(self, e):
        self.delegate.hover_row = -1
        self.viewport().update()
        super().leaveEvent(e)

    def mousePressEvent(self, e):
        pos = e.position().toPoint()
        idx = self._box_at(pos)
        if idx is not None and e.button() == Qt.MouseButton.LeftButton and not self.read_only:
            d = self.data_at(idx.row())
            if d:
                self.doneToggled.emit(d["id"])
            return                      # 点的是完成框：不选中、不拖动
        idx = self.indexAt(pos)
        self._press_row = idx.row() if idx.isValid() else -1
        super().mousePressEvent(e)

    def mouseReleaseEvent(self, e):
        super().mouseReleaseEvent(e)
        self._press_row = -1

    def mouseDoubleClickEvent(self, e):
        if self._box_at(e.position().toPoint()) is not None:
            return                      # 双击完成框不要开始任务
        super().mouseDoubleClickEvent(e)

    def dropEvent(self, e):
        if self._press_row < 0:
            e.ignore()
            return
        idx = self.indexAt(e.position().toPoint())
        row = idx.row() if idx.isValid() else self.count() - 1
        self.moveRequested.emit(self._press_row, row)
        # 不让 Qt 自己动列表（否则会重复移动），由控制器改数据后重新加载
        e.setDropAction(Qt.DropAction.IgnoreAction)
        e.accept()
        self._press_row = -1

    def selected_item_ids(self):
        rows = sorted({i.row() for i in self.selectedIndexes() if i.isValid()})
        out = []
        for r in rows:
            d = self.data_at(r)
            if d and d["id"] not in out:
                out.append(d["id"])
        return out

    def remove_selected(self, parent=None):
        ids = self.selected_item_ids()
        day = self.day()
        if not ids or not day:
            return 0
        sel_items = [self._item_by_id(iid) for iid in ids]
        temp_ids = [d["id"] for d in sel_items if d and d.get("type") == "temp"]
        daily_n = len(ids) - len(temp_ids)
        if not temp_ids:
            self.ctrl.toast.emit("warn", "日常任务不能直接在当日计划里删除，请到「客户表」停用或删除对应客户")
            return 0
        if len(ids) > 1:
            extra = f"\n（另有 {daily_n} 项日常任务不可在此删除，将自动跳过）" if daily_n else ""
            ok = ask_yes(parent or self, "批量删除临时任务",
                         f"确定把选中的 {len(temp_ids)} 项临时任务从今天计划中删除吗？\n"
                         f"会同步从「任务表」移除对应任务记录（截图与录像文件保留在磁盘）。{extra}")
            if not ok:
                return 0
        n = self.ctrl.remove_items(day, temp_ids)
        self.clearSelection()
        self.setCurrentRow(-1)
        return n

    def _item_by_id(self, iid):
        for r in range(self.count()):
            d = self.data_at(r)
            if d and d["id"] == iid:
                return d
        return None

    def _menu(self, pos):
        if self.read_only:
            return
        idx = self.indexAt(pos)
        if not idx.isValid():
            return
        if not self.selectionModel().isSelected(idx):
            self.setCurrentIndex(idx)
        d = self.data_at(idx.row())
        menu = self.build_menu(d)
        if menu.actions():
            exec_menu(menu, self.viewport().mapToGlobal(pos))

    def build_menu(self, d):
        day = self.day()
        menu = QMenu(self)
        menu.addAction("修改属性…", lambda: self.editRequested.emit(d["id"]))
        if d["status"] != "done":
            menu.addAction("继续代练" if d["status"] == "inprogress" else "开始代练",
                           lambda: self.startRequested.emit(d["id"]))
        task = self.ctrl.store.task(d["task_id"]) if d.get("task_id") else None
        folder = (task or {}).get("folder")
        if folder and os.path.isdir(folder):
            menu.addAction("打开任务文件夹", lambda: capture.open_path(folder))
        menu.addAction("取消完成" if d["status"] == "done" else "标记完成", lambda: self.doneToggled.emit(d["id"]))
        if d["status"] in ("todo", "skip"):
            menu.addAction("取消跳过" if d["status"] == "skip" else "今天跳过",
                           lambda: self.ctrl.toggle_skip(day, d["id"]))
            menu.addAction("改预计用时…", lambda: self.estRequested.emit(d["id"]))
        menu.addAction("再来一单（复制一份到列表末尾）", lambda: self.ctrl.clone_item(day, d["id"]))
        menu.addAction("复制到明天", lambda: self.ctrl.clone_item(day, d["id"], day + dt.timedelta(days=1)))
        if day == self.ctrl.today():
            menu.addAction("复用其它日期的未完成计划…", self._reuse_plan)
        menu.addSeparator()
        sort_menu = menu.addMenu("排序任务列表")
        for mode, label in self.ctrl.PLAN_SORT_MODES:
            sort_menu.addAction(label, lambda _c=False, m=mode: self.ctrl.sort_plan(day, m))
        menu.addSeparator()
        ids = self.selected_item_ids()
        sel_datas = [self._item_by_id(iid) for iid in ids]
        temp_sel_n = sum(1 for it in sel_datas if it and it.get("type") == "temp")
        if len(ids) > 1 and temp_sel_n > 0 and d.get("type") == "temp":
            menu.addAction(f"删除选中的 {temp_sel_n} 项临时任务（从今天计划中删除）",
                           lambda: self.remove_selected(self))
        if d.get("type") == "temp":
            menu.addAction("从今天的计划中删除", lambda: self.ctrl.remove_item(day, d["id"]))
        else:
            tip = menu.addAction("日常任务请到「客户表（总表）」停用或删除（不可在此直接删）")
            tip.setEnabled(False)
        return menu

    def _reuse_plan(self):
        from .dialogs import CopyPlanDialog
        day = self.day()
        values = CopyPlanDialog.run(self, day - dt.timedelta(days=1), day)
        if values:
            self.ctrl.copy_plan_items(*values)
