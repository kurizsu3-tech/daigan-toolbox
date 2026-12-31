"""悬浮窗内嵌的录制控制条：在卡片底部一行显示 OBS 状态 / 录制计时，不再单独悬浮在窗户外侧。"""
from PySide6.QtCore import QRect, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QWidget

from app import timefmt
from app.obs import STATE_CONNECTED, STATE_CONNECTING, STATE_RECORDING
from . import assets, style as st
from .widgets import chamfer_path


class RecordBar(QWidget):
    """白色（就绪）/ 灰色（未连接）/ 红色计时（录制中）/ 深色红边（已暂停），点一下开始或停止。"""

    clicked = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(34)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._state = "off"
        self._paused = False
        self._seconds = 0
        self._hover = False
        self.setToolTip("开始 / 停止 OBS 录制")

    def set_state(self, state, seconds=0, paused=False, tooltip=None):
        self._state = state
        self._paused = bool(paused)
        self._seconds = int(seconds or 0)
        if tooltip is not None:
            self.setToolTip(tooltip)
        self.update()

    def enterEvent(self, e):
        self._hover = True
        self.update()
        super().enterEvent(e)

    def leaveEvent(self, e):
        self._hover = False
        self.update()
        super().leaveEvent(e)

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton and self.rect().contains(e.position().toPoint()):
            self.clicked.emit()

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        path = chamfer_path(QRect(0, 0, w, h), 9)
        rec = self._state == STATE_RECORDING
        connected = self._state == STATE_CONNECTED
        if rec and self._paused:
            bg = QColor("#4A4A4A") if self._hover else QColor("#333333")
            fg, border, accent = QColor("#FFFFFF"), st.RED, st.RED
        elif rec:
            bg = QColor("#FF6B6B") if self._hover else st.RED
            fg, border, accent = QColor("#FFFFFF"), QColor("#8E1F22"), QColor("#FFFFFF")
        elif connected:
            bg = st.ACCENT if self._hover else st.CARD
            fg, border, accent = st.INK, st.INK, st.ACCENT
        else:
            bg = st.ACCENT if self._hover else QColor("#F0EFEA")
            fg = QColor("#6E6E6E") if self._hover else QColor("#8A8A8A")
            border, accent = QColor("#B6B6B6"), QColor("#B6B6B6")
        p.fillPath(path, bg)
        p.setPen(QPen(border, 1.3))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(path)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(accent)
        p.drawRect(QRectF(4, 7, 3, h - 14))
        p.drawPixmap(QRect(12, (h - 18) // 2, 18, 18), assets.pixmap("clapper_board", 18))
        if rec:
            title = "录制已暂停" if self._paused else "录制中"
            p.setFont(st.font(13, True))
            p.setPen(fg)
            p.drawText(QRect(36, 0, 130, h), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, title)
            title_w = p.fontMetrics().horizontalAdvance(title)
            p.setFont(st.hud_font(13, True))
            p.drawText(QRect(36 + title_w + 10, 0, 110, h),
                       Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, timefmt.fmt_clock(self._seconds))
            hint = "点击停止"
        elif connected:
            title, hint = "录制", "OBS 就绪"
        elif self._state == STATE_CONNECTING:
            title, hint = "OBS 连接中…", ""
        else:
            title, hint = "OBS 未连接", ""
        if not rec:
            p.setFont(st.font(13, True))
            p.setPen(fg)
            p.drawText(QRect(36, 0, w - 48, h), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, title)
        p.setFont(st.font(11))
        p.setPen(QColor(255, 255, 255, 210) if rec else st.MUTED)
        p.drawText(QRect(0, 0, w - 12, h), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, hint)
        p.end()
