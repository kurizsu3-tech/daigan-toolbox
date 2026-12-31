"""全屏手动框选层：在冻结桌面截图上拖拽选区，可直接画方框 / 箭头 / 文字 / 马赛克标注，Enter / 双击确认，Esc 取消。"""
from PySide6.QtCore import QPoint, QRect, QSize, Qt, Signal
from PySide6.QtGui import QColor, QCursor, QFontMetrics, QImage, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QHBoxLayout, QLabel, QLineEdit, QPushButton, QWidget

from app import capture
from . import style as st

MIN_SIDE = 3
TOOLS = [("select", "框选(1)"), ("rect", "方框(2)"), ("arrow", "箭头(3)"), ("text", "文字(4)"), ("mosaic", "马赛克(5)")]
TOOL_HINTS = {
    "select": "拖拽框选 · 拖动框内移动选区 · 右键清空 · Enter/双击确认 · Esc 取消",
    "rect": "方框：在选区内拖拽画矩形 · Enter 确认保存 · Z 撤销 · Esc 退回框选",
    "arrow": "箭头：按住箭头尾部拖向箭头指向处 · Enter 确认保存 · Z 撤销",
    "text": "文字：在选区内点一下输入文字（Enter 完成）· Enter 确认保存",
    "mosaic": "马赛克：在选区内拖涂抹块遮住 UID / 昵称 · Enter 确认保存 · Z 撤销",
}
_BAR_QSS = (
    "#shotBar { background: rgba(25, 32, 28, 238); border-radius: 10px; }"
    "#shotBar QLabel { color: #FFFFFF; background: transparent; font-size: 12px; }"
    "#shotBar QPushButton { background: #FFFFFF; color: #222222; border: none; border-radius: 6px;"
    "                       padding: 4px 9px; font-size: 12px; }"
    "#shotBar QPushButton:hover { background: #E3F4EB; }"
    "#shotBar QPushButton:checked { background: #43A57D; color: #FFFFFF; font-weight: bold; }"
    "#shotBar QPushButton[accent=\"true\"] { background: #43A57D; color: #FFFFFF; font-weight: bold; }"
    "#shotBar QPushButton[accent=\"true\"]:hover { background: #257456; }"
)


class RegionSelector(QWidget):
    confirmed = Signal(object)      # 全局逻辑坐标 QRect
    cancelled = Signal()

    def __init__(self, image, origin, parent=None):
        super().__init__(parent, Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
                         | Qt.WindowType.Tool)
        self._image = image
        self._origin = QPoint(origin)
        self.output_image = None
        self.setWindowTitle("框选截图")
        self._rect = QRect()
        self._anchor = QPoint()
        self._dragging = False
        self._moved = False
        self._moving = False
        self._move_offset = QPoint()
        self._cursor = self.mapFromGlobal(QCursor.pos())
        self._in_widget = False
        self._done = False
        self._kb_grabbed = False

        # 标注状态：shapes 存相对选区左上角的像素坐标
        self._tool = "select"
        self._color = "#FF3B30"
        self._shapes = []
        self._draft = None

        self.setCursor(Qt.CursorShape.CrossCursor)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setGeometry(QRect(self._origin, image.size()))

        # ---- 顶部提示与确认栏 ----
        self.toolbar = QWidget(self)
        self.toolbar.setObjectName("shotBar")
        self.toolbar.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.toolbar.setStyleSheet(_BAR_QSS)
        tb = QHBoxLayout(self.toolbar)
        tb.setContentsMargins(12, 6, 8, 6)
        tb.setSpacing(8)
        self.hint_lab = QLabel(TOOL_HINTS["select"])
        tb.addWidget(self.hint_lab)
        full_btn = QPushButton("当前屏整图")
        full_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        full_btn.setToolTip("不框选，直接取鼠标所在屏幕的完整画面")
        full_btn.clicked.connect(self.confirm_cursor_screen)
        ok_btn = QPushButton("确认")
        ok_btn.setProperty("accent", True)
        ok_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        ok_btn.clicked.connect(self._confirm)
        cancel_btn = QPushButton("取消")
        cancel_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        cancel_btn.clicked.connect(self._cancel)
        for b in (full_btn, ok_btn, cancel_btn):
            tb.addWidget(b)
        self.toolbar.adjustSize()

        # ---- 标注工具栏 ----
        self._tool_bar = QWidget(self)
        self._tool_bar.setObjectName("shotBar")
        self._tool_bar.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self._tool_bar.setStyleSheet(_BAR_QSS)
        t2 = QHBoxLayout(self._tool_bar)
        t2.setContentsMargins(10, 5, 8, 5)
        t2.setSpacing(5)
        self._tool_btns = {}
        for key, text in TOOLS:
            b = QPushButton(text)
            b.setCheckable(True)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda _on=False, k=key: self._set_tool(k))
            t2.addWidget(b)
            self._tool_btns[key] = b
        sep = QLabel("颜色")
        t2.addWidget(sep)
        for cname in ("#FF3B30", "#FFD60A", "#43A57D", "#FFFFFF"):
            cb = QPushButton("")
            cb.setFixedSize(22, 22)
            cb.setCursor(Qt.CursorShape.PointingHandCursor)
            cb.setStyleSheet(f"QPushButton {{ background: {cname}; border: 2px solid #FFFFFF; border-radius: 11px; padding: 0; }}"
                             f"QPushButton:hover {{ background: {cname}; border-color: #43A57D; }}")
            cb.clicked.connect(lambda _on=False, col=cname: self._set_color(col))
            t2.addWidget(cb)
        undo_btn = QPushButton("撤销")
        undo_btn.clicked.connect(self.undo_shape)
        clear_btn = QPushButton("清除标注")
        clear_btn.clicked.connect(self.clear_shapes)
        t2.addWidget(undo_btn)
        t2.addWidget(clear_btn)
        self._tool_bar.adjustSize()
        self._sync_tool_buttons()

        # 文字标注内联输入框
        self._text_input = QLineEdit(self)
        self._text_input.setPlaceholderText("输入标注文字后回车")
        self._text_input.setStyleSheet(
            "QLineEdit { background: rgba(20,20,20,230); color: #FFFFFF; border: 2px solid #43A57D;"
            "            border-radius: 4px; padding: 3px 8px; font-size: 14px; }")
        self._text_input.setFixedSize(200, 32)
        self._text_input.setVisible(False)
        self._text_input.returnPressed.connect(self._commit_text)
        self._text_input.installEventFilter(self)

        self._place_toolbar()

    # ---------- 工具与标注 ----------
    def _set_color(self, col):
        self._color = col

    def _sync_tool_buttons(self):
        for key, b in self._tool_btns.items():
            b.blockSignals(True)
            b.setChecked(key == self._tool)
            b.blockSignals(False)
        self.hint_lab.setText(TOOL_HINTS[self._tool])
        self.toolbar.adjustSize()
        self._place_toolbar()

    def _set_tool(self, tool):
        if tool != "select" and not self._has_selection():
            self.hint_lab.setText("先拖拽框选出一块区域，再在选区内画标注")
            return
        self._commit_text()
        self._tool = tool
        self._draft = None
        self._sync_tool_buttons()
        self.setCursor(Qt.CursorShape.CrossCursor)
        self.update()

    def _has_selection(self):
        return self._rect.width() >= MIN_SIDE and self._rect.height() >= MIN_SIDE

    def undo_shape(self):
        if self._shapes:
            self._shapes.pop()
            self.update()

    def clear_shapes(self):
        self._shapes = []
        self._draft = None
        self.update()

    def eventFilter(self, obj, e):
        if obj is self._text_input and e.type() == e.Type.KeyPress:
            if e.key() == Qt.Key.Key_Escape:
                self._cancel_text()
                return True
        if obj is self._text_input and e.type() == e.Type.FocusOut and self._text_input.isVisible() and not self._done:
            self._commit_text()
            return False
        return super().eventFilter(obj, e)

    def _open_text_editor(self, local_pos):
        self._commit_text()
        local_to_rect = local_pos - self._rect.topLeft()
        self._pending_text_offset = (local_to_rect.x(), local_to_rect.y())
        self._text_input.move(local_pos.x(), local_pos.y())
        self._text_input.clear()
        self._text_input.show()
        self._text_input.raise_()
        self._release_kb()
        self._text_input.setFocus(Qt.FocusReason.MouseFocusReason)

    def _hide_text_editor(self):
        self._text_input.hide()
        self._text_input.clear()
        self._pending_text_offset = None
        if not self._done:
            self._grab_kb()
            self.setFocus(Qt.FocusReason.OtherFocusReason)
        self.update()

    def _commit_text(self):
        if not self._text_input.isVisible():
            return
        txt = self._text_input.text().strip()
        offset = self._pending_text_offset
        self._hide_text_editor()
        if txt and offset is not None:
            ox, oy = offset
            self._shapes.append({"type": "text", "pos": (ox, oy), "text": txt, "color": self._color, "size": 22})

    def _cancel_text(self):
        if self._text_input.isVisible():
            self._hide_text_editor()

    # ---------- 窗口与键盘 ----------
    def _place_toolbar(self):
        scr = capture.pick_screen("cursor")
        sg = scr.geometry() if scr is not None else self.geometry()
        tw, th = self.toolbar.sizeHint().width(), self.toolbar.sizeHint().height()
        x = sg.center().x() - tw // 2 - self._origin.x()
        x = max(8, min(x, max(8, self.width() - tw - 8)))
        y = max(10, sg.top() - self._origin.y() + 24)
        self.toolbar.setGeometry(QRect(QPoint(x, y), QSize(tw, th)))
        w2, h2 = self._tool_bar.sizeHint().width(), self._tool_bar.sizeHint().height()
        x2 = max(8, min(x + (tw - w2) // 2, max(8, self.width() - w2 - 8)))
        self._tool_bar.setGeometry(QRect(QPoint(x2, y + th + 8), QSize(w2, h2)))
        self.toolbar.raise_()
        self._tool_bar.raise_()

    def showEvent(self, e):
        super().showEvent(e)
        self._place_toolbar()
        self.activateWindow()
        self.setFocus(Qt.FocusReason.ActiveWindowFocusReason)
        self._grab_kb()

    def _grab_kb(self):
        if not self._kb_grabbed and self.isVisible():
            try:
                self.grabKeyboard()
                self._kb_grabbed = True
            except Exception:
                pass

    def closeEvent(self, e):
        if not self._done:
            self._done = True
            self._release_kb()
            self.cancelled.emit()
        super().closeEvent(e)

    def _release_kb(self):
        if self._kb_grabbed:
            try:
                self.releaseKeyboard()
            except Exception:
                pass
            self._kb_grabbed = False

    # ---------- 鼠标交互 ----------
    def _clamp(self, p):
        return QPoint(max(0, min(p.x(), self.width())), max(0, min(p.y(), self.height())))

    def _clamp_to_sel(self, p):
        r = self._rect
        return QPoint(max(r.left(), min(p.x(), r.right())), max(r.top(), min(p.y(), r.bottom())))

    def mousePressEvent(self, e):
        if self._text_input.isVisible():
            self._commit_text()
            return
        if e.button() == Qt.MouseButton.LeftButton:
            self._anchor = self._clamp(e.position().toPoint())
            self._dragging = True
            self._moved = False
            self._moving = False
            if self._tool == "select":
                if self._has_selection() and self._rect.contains(self._anchor):
                    self._moving = True
                    self._move_offset = self._anchor - self._rect.topLeft()
            else:
                if self._tool == "text" and self._has_selection() and self._rect.contains(self._anchor):
                    self._dragging = False
                    self._open_text_editor(self._anchor)
        elif e.button() == Qt.MouseButton.RightButton:
            self._rect = QRect()
            self._shapes = []
            self._draft = None
            self._tool = "select"
            self._sync_tool_buttons()
            self.update()

    def mouseMoveEvent(self, e):
        self._cursor = e.position().toPoint()
        self._in_widget = True
        if self._dragging:
            p = self._clamp(self._cursor)
            if (p - self._anchor).manhattanLength() >= 2:
                self._moved = True
            if self._tool == "select":
                if self._moving and self._has_selection():
                    top = p - self._move_offset
                    nx = max(0, min(top.x(), self.width() - self._rect.width()))
                    ny = max(0, min(top.y(), self.height() - self._rect.height()))
                    self._rect.moveTopLeft(QPoint(nx, ny))
                elif self._moved:
                    self._rect = QRect(self._anchor, p).normalized().intersected(self.rect())
                    if self._shapes:
                        self._shapes = []       # 重画选区时旧标注相对新选区已错位，清掉更直观
            elif self._has_selection():
                self._moved = True
                cp = self._clamp_to_sel(p)
                ox, oy = self._rect.left(), self._rect.top()
                if self._tool in ("rect", "mosaic"):
                    r = QRect(self._anchor, cp).normalized().intersected(self._rect)
                    self._draft = {"type": self._tool,
                                   "rect": (r.x() - ox, r.y() - oy, r.width(), r.height()),
                                   "color": self._color, "width": 3, "block": 12}
                elif self._tool == "arrow":
                    self._draft = {"type": "arrow",
                                   "start": (self._anchor.x() - ox, self._anchor.y() - oy),
                                   "end": (cp.x() - ox, cp.y() - oy),
                                   "color": self._color, "width": 4}
        self.update()

    def mouseReleaseEvent(self, e):
        if e.button() != Qt.MouseButton.LeftButton:
            return
        if self._tool in ("rect", "mosaic") and self._draft is not None:
            _x, _y, w, h = self._draft["rect"]
            if w >= 4 and h >= 4:
                self._shapes.append(self._draft)
            self._draft = None
        elif self._tool == "arrow" and self._draft is not None:
            (x1, y1), (x2, y2) = self._draft["start"], self._draft["end"]
            if ((x2 - x1) ** 2 + (y2 - y1) ** 2) ** 0.5 >= 8:
                self._shapes.append(self._draft)
            self._draft = None
        was_moving = self._moving
        self._dragging = False
        self._moving = False
        if self._tool == "select" and self._moved and not was_moving:
            if self._rect.width() < MIN_SIDE or self._rect.height() < MIN_SIDE:
                self._rect = QRect()
        self.update()

    def mouseDoubleClickEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton and self._tool == "select":
            self._confirm()

    def leaveEvent(self, e):
        self._in_widget = False
        super().leaveEvent(e)

    def keyPressEvent(self, e):
        if self._text_input.isVisible():
            super().keyPressEvent(e)
            return
        key = e.key()
        if key == Qt.Key.Key_Escape:
            if self._tool != "select":
                self._set_tool("select")
            else:
                self._cancel()
        elif key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self._confirm()
        elif (key == Qt.Key.Key_Z and e.modifiers() & Qt.KeyboardModifier.ControlModifier) or key == Qt.Key.Key_Z:
            self.undo_shape()
        elif key in (Qt.Key.Key_1, Qt.Key.Key_2, Qt.Key.Key_3, Qt.Key.Key_4, Qt.Key.Key_5):
            self._set_tool(TOOLS[key - Qt.Key.Key_1][0])
        elif key in (Qt.Key.Key_Left, Qt.Key.Key_Right, Qt.Key.Key_Up, Qt.Key.Key_Down) and not self._rect.isEmpty():
            step = 10 if e.modifiers() & Qt.KeyboardModifier.ShiftModifier else 1
            dx = -step if key == Qt.Key.Key_Left else (step if key == Qt.Key.Key_Right else 0)
            dy = -step if key == Qt.Key.Key_Up else (step if key == Qt.Key.Key_Down else 0)
            r = self._rect.translated(dx, dy)
            if self.rect().contains(r):
                self._rect = r
                self.update()
        else:
            super().keyPressEvent(e)

    # ---------- 确认 / 取消 ----------
    def selection_global_rect(self):
        if self._has_selection():
            r = self._rect.intersected(self.rect())
            return QRect(self._origin + r.topLeft(), r.size())
        scr = capture.pick_screen("cursor")
        return QRect(scr.geometry()) if scr is not None else QRect(self.geometry())

    def confirm_cursor_screen(self):
        self._commit_text()
        scr = capture.pick_screen("cursor")
        r = QRect(scr.geometry()) if scr is not None else QRect(self.geometry())
        self._finish(rect=r, apply_shapes=False)

    def _confirm(self):
        self._commit_text()
        self._finish(rect=self.selection_global_rect(), apply_shapes=True)

    def _cancel(self):
        self._text_input.hide()
        self._finish(cancelled=True)

    def _finish(self, rect=None, cancelled=False, apply_shapes=False):
        if self._done:
            return
        self._done = True
        self._release_kb()
        if not cancelled and rect is not None:
            local = rect.translated(-self._origin)
            base = capture.crop_image(self._image, local)
            if base is not None and apply_shapes and self._shapes:
                self.output_image = capture.draw_annotations(base, self._shapes)
            else:
                self.output_image = base
        self.hide()
        if cancelled:
            self.cancelled.emit()
        else:
            self.confirmed.emit(rect)
        self.deleteLater()

    # ---------- 绘制 ----------
    def paintEvent(self, _e):
        p = QPainter(self)
        p.drawImage(self.rect(), self._image, self._image.rect())
        p.fillRect(self.rect(), QColor(0, 0, 0, 105))

        if self._rect.width() >= 1 and self._rect.height() >= 1:
            r = self._rect.intersected(self.rect())
            p.save()
            p.setClipRect(r)
            p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
            p.drawImage(self.rect(), self._image, self._image.rect())
            p.restore()

            shapes = list(self._shapes) + ([self._draft] if self._draft else [])
            if shapes and r.width() > 0 and r.height() > 0:
                src_crop = self._image.copy(r)
                p.save()
                p.setClipRect(r)
                p.translate(r.topLeft())
                capture.draw_annotations_into_painter(p, shapes, src_crop)
                p.restore()

            p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(st.ACCENT, 2))
            p.drawRect(r.adjusted(0, 0, -1, -1))
            self._draw_handles(p, r)
            self._draw_size_tag(p, r)

        if self._in_widget and not self._done and self._tool == "select" \
                and not self.toolbar.geometry().contains(self._cursor) \
                and not self._tool_bar.geometry().contains(self._cursor):
            self._draw_loupe(p)
        p.end()

    def _draw_handles(self, p, r):
        half = 3
        pts = [r.topLeft(), QPoint(r.right(), r.top()), r.bottomLeft(), r.bottomRight(),
               QPoint(r.center().x(), r.top()), QPoint(r.center().x(), r.bottom()),
               QPoint(r.left(), r.center().y()), QPoint(r.right(), r.center().y())]
        p.setPen(QPen(st.ACCENT, 1))
        p.setBrush(QColor("#FFFFFF"))
        for c in pts:
            p.drawRect(QRect(c.x() - half, c.y() - half, half * 2, half * 2))

    def _draw_size_tag(self, p, r):
        text = f"{r.width()} × {r.height()}"
        f = st.font(11, True)
        p.setFont(f)
        fm = QFontMetrics(f)
        w, h = fm.horizontalAdvance(text) + 18, 24
        x = max(4, min(r.left(), self.width() - w - 4))
        y = r.top() - h - 8
        min_y = max(self.toolbar.geometry().bottom(), self._tool_bar.geometry().bottom()) + 6
        if y < min_y:
            y = r.bottom() + 8
        if y + h > self.height() - 4:
            y = r.top() + 8
        path = QPainterPath()
        path.addRoundedRect(x, y, w, h, 6, 6)
        p.fillPath(path, QColor(25, 32, 28, 235))
        p.setPen(QColor("#FFFFFF"))
        p.drawText(QRect(x, y, w, h), Qt.AlignmentFlag.AlignCenter, text)

    def _draw_loupe(self, p):
        src_half = 8
        side = src_half * 2
        box = side * 4
        gx, gy = self._cursor.x(), self._cursor.y()
        x, y = gx + 22, gy + 22
        if x + box > self.width() - 4:
            x = gx - box - 22
        if y + box + 28 > self.height():
            y = gy - box - 50
        x, y = max(4, x), max(4, y)

        patch = QImage(side, side, QImage.Format.Format_RGB32)
        patch.fill(QColor("#202020"))
        src_local = QRect(gx - src_half, gy - src_half, side, side)
        inside = src_local.intersected(self._image.rect())
        if not inside.isEmpty():
            pp = QPainter(patch)
            pp.drawImage(inside.topLeft() - src_local.topLeft(), self._image, inside)
            pp.end()

        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        rect_dst = QRect(x, y, box, box)
        p.drawImage(rect_dst, patch, patch.rect())
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QColor("#43A57D"), 2))
        p.drawRect(rect_dst)
        cx, cy = x + box // 2, y + box // 2
        p.setPen(QPen(QColor(255, 60, 60, 200), 1))
        p.drawLine(cx - 7, cy, cx + 7, cy)
        p.drawLine(cx, cy - 7, cx, cy + 7)
        p.fillRect(x, y + box + 3, 92, 20, QColor(25, 32, 28, 235))
        p.setPen(QColor("#FFFFFF"))
        p.drawText(QRect(x, y + box + 3, 92, 20), Qt.AlignmentFlag.AlignCenter,
                   f"{self._origin.x() + gx}, {self._origin.y() + gy}")
        p.restore()
