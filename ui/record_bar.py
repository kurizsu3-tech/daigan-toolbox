"""悬浮窗内嵌的录制控制条：在卡片底部一行显示 OBS 状态 / 录制计时，不再单独悬浮在窗户外侧。"""
from PySide6.QtCore import QRect, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QWidget

from app import timefmt
from app.obs import STATE_CONNECTED, STATE_CONNECTING, STATE_RECORDING
from . import assets, style as st


class RecordBar(QWidget):
    """浅绿白底（就绪）/ 浅灰绿（未连接）/ 红色计时（录制中）/ 柔和深灰（已暂停）。左键开始/停止，右键设置。"""

    clicked = Signal()
    configureRequested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(34)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._state = "off"
        self._paused = False
        self._seconds = 0
        self._hover = False
        self._standalone = False
        self._engine_name = "OBS"
        self.setToolTip("开始 / 停止 OBS 录制（右键设置）")

    def set_state(self, state, seconds=0, paused=False, tooltip=None, standalone=False, engine_name="OBS"):
        self._state = state
        self._paused = bool(paused)
        self._seconds = int(seconds or 0)
        self._standalone = bool(standalone)
        self._engine_name = engine_name or "OBS"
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
        elif e.button() == Qt.MouseButton.RightButton and self.rect().contains(e.position().toPoint()):
            self.configureRequested.emit()

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        path = QPainterPath()
        path.addRoundedRect(QRectF(0.5, 0.5, w - 1, h - 1), 10, 10)
        rec = self._state == STATE_RECORDING
        connected = self._state == STATE_CONNECTED or (self._standalone and self._state not in (STATE_RECORDING, STATE_CONNECTING))
        if rec and self._paused:
            bg = QColor("#46534C") if self._hover else QColor("#55645C")
            fg, border, dot, hint_color = QColor("#FFFFFF"), st.RED, QColor("#FF8F93"), QColor(255, 255, 255, 210)
        elif rec:
            bg = QColor("#D93F45") if self._hover else st.RED
            fg, border, dot = QColor("#FFFFFF"), QColor("#D93F45"), QColor("#FFFFFF")
            hint_color = QColor(255, 255, 255, 225)
        elif connected:
            bg = st.ACCENT_LT if self._hover else QColor("#F2FAF5")
            fg, border, dot, hint_color = st.ACCENT_DK, QColor("#BFE3CF"), st.ACCENT, st.MUTED
        else:
            bg = st.ACCENT_BG if self._hover else QColor("#F2F5F3")
            fg, border, dot, hint_color = st.MUTED, st.LINE, QColor("#A9B6AE"), st.MUTED
        p.fillPath(path, bg)
        p.setPen(QPen(border, 1))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(path)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(dot)
        p.drawEllipse(QRectF(11, h / 2 - 4, 8, 8))
        p.drawPixmap(QRect(25, (h - 16) // 2, 16, 16), assets.pixmap("clapper_board", 16))
        if rec:
            title = "录制已暂停" if self._paused else "录制中"
            p.setFont(st.font(13, True))
            p.setPen(fg)
            p.drawText(QRect(47, 0, 110, h), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, title)
            title_w = p.fontMetrics().horizontalAdvance(title)
            p.setFont(st.font(13, True))
            p.drawText(QRect(int(47 + title_w + 10), 0, 90, h),
                       Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, timefmt.fmt_clock(self._seconds))
            hint = "点击停止"
        elif connected:
            title = "录制"
            hint = f"{self._engine_name} 就绪" if self._engine_name else "就绪"
        elif self._state == STATE_CONNECTING:
            title, hint = (f"{self._engine_name} 启动中…", "") if self._standalone else ("OBS 连接中…", "")
        else:
            title, hint = f"{self._engine_name} 未连接", "" if not self._standalone else "点击重试"
        if not rec:
            p.setFont(st.font(13, True))
            p.setPen(fg)
            p.drawText(QRect(47, 0, w - 47 - 70, h), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, title)
        p.setFont(st.font(11))
        p.setPen(hint_color)
        p.drawText(QRect(0, 0, w - 12, h), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, hint)
        p.end()
