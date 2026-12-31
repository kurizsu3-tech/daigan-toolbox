"""自绘控件：圆角玻璃卡片、胶囊导航、平滑进度条、对话气泡、Toast、Logo 与动态角色立绘。"""
import math

from PySide6.QtCore import (Property, QEasingCurve, QElapsedTimer, QPoint, QPointF, QRect, QRectF, QSize, Qt,
                            QTimer, QVariantAnimation, QPropertyAnimation, Signal)
from PySide6.QtGui import (QColor, QCursor, QFontMetrics, QGuiApplication, QIcon, QLinearGradient, QPainter,
                           QPainterPath, QPen, QPixmap, QPolygonF, QRadialGradient)
from PySide6.QtWidgets import QHBoxLayout, QLabel, QVBoxLayout, QWidget

from . import assets, style as st


def chamfer_path(rect, cut=14, corner="tr"):
    x1, y1, x2, y2 = rect.left(), rect.top(), rect.right() + 1, rect.bottom() + 1
    if corner == "tr":
        pts = [(x1, y1), (x2 - cut, y1), (x2, y1 + cut), (x2, y2), (x1, y2)]
    elif corner == "bl":
        pts = [(x1, y1), (x2, y1), (x2, y2), (x1 + cut, y2), (x1, y2 - cut)]
    else:
        pts = [(x1 + cut, y1), (x2, y1), (x2, y2), (x1, y2), (x1, y1 + cut)]
    path = QPainterPath()
    path.addPolygon(QPolygonF([QPointF(x, y) for x, y in pts]))
    path.closeSubpath()
    return path


def paint_dotgrid(p, rect, color, spacing=14, r=1.0):
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(color)
    y = rect.top() + spacing / 2
    while y < rect.bottom():
        x = rect.left() + spacing / 2
        while x < rect.right():
            p.drawEllipse(QPointF(x, y), r, r)
            x += spacing
        y += spacing


def paint_hazard(p, rect, a=st.INK, b=st.ACCENT, width=6):
    p.save()
    p.setClipRect(rect)
    p.fillRect(rect, b)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(a)
    x = rect.left() - rect.height()
    while x < rect.right() + rect.height():
        poly = QPolygonF([QPointF(x, rect.bottom() + 1), QPointF(x + width, rect.bottom() + 1),
                          QPointF(x + width + rect.height(), rect.top() - 1), QPointF(x + rect.height(), rect.top() - 1)])
        p.drawPolygon(poly)
        x += width * 2
    p.restore()


def paint_gradient_bar(p, rect, colors=st.HUD_GRADIENT, vertical=False):
    grad = QLinearGradient(rect.topLeft(), rect.bottomLeft() if vertical else rect.topRight())
    for i, c in enumerate(colors):
        grad.setColorAt(i / max(1, len(colors) - 1), QColor(c))
    p.fillRect(rect, grad)


def bracket(text):
    return f"[ {text} ]"


class ChamferPanel(QWidget):
    """兼容原类名的圆角玻璃卡片：半透明白底、浅绿细边，无切角。"""

    def __init__(self, dark=False, cut=16, parent=None):
        super().__init__(parent)
        self.dark, self.cut = dark, cut
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(0.5, 0.5, self.width() - 1, self.height() - 1)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(47, 80, 62, 12))
        p.drawRoundedRect(r.adjusted(0, 2, 0, 2), 16, 16)
        p.setBrush(QColor(255, 255, 255, 218) if not self.dark else QColor(247, 252, 249, 222))
        p.setPen(QPen(QColor("#DCEAE2"), 1))
        p.drawRoundedRect(r, 16, 16)
        p.end()


class HazardStripe(QWidget):
    def __init__(self, height=4, parent=None, a=st.ACCENT, b=st.ACCENT_2, width=6):
        super().__init__(parent)
        self.a, self.b = a, b
        self.setFixedHeight(height)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        paint_gradient_bar(p, self.rect(), [self.a.name(), self.b.name()])
        p.end()


class GradientBar(QWidget):
    def __init__(self, height=3, parent=None):
        super().__init__(parent)
        self.setFixedHeight(height)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)

    def paintEvent(self, _e):
        p = QPainter(self)
        paint_gradient_bar(p, self.rect())
        p.end()


class StripedProgress(QWidget):
    """圆角平滑进度条：薄荷渐变填充，数值变化时平滑过渡。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._v = 0.0
        self._display = 0.0
        self._over = False
        self._motion = True
        self.setFixedHeight(8)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self._anim = QVariantAnimation(self)
        self._anim.setDuration(240)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._anim.valueChanged.connect(self._on_anim)

    def _on_anim(self, val):
        self._display = float(val)
        self.update()

    def set_motion_enabled(self, enabled):
        self._motion = bool(enabled)

    def set_value(self, v):
        v = max(0.0, min(1.0, v))
        if abs(v - self._v) < 1e-6:
            return
        self._v = v
        self._anim.stop()
        if not self._motion:
            self._display = v
            self.update()
            return
        self._anim.setStartValue(self._display)
        self._anim.setEndValue(v)
        self._anim.start()

    def set_over(self, on):
        self._over = bool(on)
        self.update()

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        r = QRectF(0, 0, w, h)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#E4EFE8"))
        p.drawRoundedRect(r, h / 2, h / 2)
        fill_w = max(0.0, w * self._display)
        if fill_w > 1:
            grad = QLinearGradient(0, 0, w, 0)
            grad.setColorAt(0, st.ORANGE if self._over else st.ACCENT)
            grad.setColorAt(1, QColor("#F0B47E") if self._over else st.ACCENT_2)
            p.setBrush(grad)
            p.drawRoundedRect(QRectF(0, 0, max(h, fill_w), h), h / 2, h / 2)
        p.end()


class RibbonTabs(QWidget):
    """圆角胶囊分段导航：浅色底槽 + 白色选中滑块平滑移动。"""

    changed = Signal(str)

    def __init__(self, items, parent=None):
        super().__init__(parent)
        self.items = items
        self.current = items[0][0]
        self._hover = None
        self.setMouseTracking(True)
        self.setFixedHeight(42)
        self.setFont(st.font(13, True))
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        lay = self._layout()
        first = lay[0]
        self._from_x, self._from_w = float(first[2]), float(first[3])
        self._to_x, self._to_w = self._from_x, self._from_w
        self._t = 1.0
        self._motion_enabled = True
        self._anim = QPropertyAnimation(self, b"animT", self)
        self._anim.setDuration(200)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)

    def _get_t(self):
        return self._t

    def _set_t(self, v):
        self._t = float(v)
        self.update()

    animT = Property(float, _get_t, _set_t)

    def _layout(self):
        fm = QFontMetrics(self.font())
        x, out = 5.0, []
        for key, text, _ic in self.items:
            w = 13 + 18 + 6 + fm.horizontalAdvance(text) + 14
            out.append((key, text, x, w))
            x += w + 3
        return out

    def _target_rect(self, key):
        for k, _text, x, w in self._layout():
            if k == key:
                return float(x), float(w)
        return self._to_x, self._to_w

    def sizeHint(self):
        lay = self._layout()
        return QSize(int(lay[-1][2] + lay[-1][3] + 5), 42)

    def set_motion_enabled(self, enabled):
        self._motion_enabled = bool(enabled)

    def set_current(self, key, emit=True, instant=False):
        if key == self.current and not instant:
            return
        cur_x = self._from_x + (self._to_x - self._from_x) * self._t
        cur_w = self._from_w + (self._to_w - self._from_w) * self._t
        target_x, target_w = self._target_rect(key)
        self.current = key
        self._anim.stop()
        if instant or not self._motion_enabled:
            self._from_x = self._to_x = target_x
            self._from_w = self._to_w = target_w
            self._t = 1.0
        else:
            self._from_x, self._from_w = cur_x, cur_w
            self._to_x, self._to_w = target_x, target_w
            self._t = 0.0
            self._anim.setStartValue(0.0)
            self._anim.setEndValue(1.0)
            self._anim.start()
        self.update()
        if emit:
            self.changed.emit(key)

    def _key_at(self, x):
        for key, _t, tx, w in self._layout():
            if tx <= x < tx + w:
                return key
        return None

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            key = self._key_at(e.position().x())
            if key:
                self.set_current(key)

    def mouseMoveEvent(self, e):
        key = self._key_at(e.position().x())
        if key != self._hover:
            self._hover = key
            self.update()
        super().mouseMoveEvent(e)

    def leaveEvent(self, _e):
        self._hover = None
        self.update()

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        h = self.height()
        track = QRectF(0.5, 0.5, self.width() - 1, h - 1)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(232, 244, 237, 228))
        p.drawRoundedRect(track, h / 2 - 1, h / 2 - 1)

        x = self._from_x + (self._to_x - self._from_x) * self._t
        w = self._from_w + (self._to_w - self._from_w) * self._t
        pill = QRectF(x, 3.5, w, h - 7)
        p.setBrush(QColor(47, 93, 73, 20))
        p.drawRoundedRect(pill.translated(0, 1.5), (h - 7) / 2, (h - 7) / 2)
        p.setBrush(QColor("#FFFFFF"))
        p.drawRoundedRect(pill, (h - 7) / 2, (h - 7) / 2)

        for key, text, tx, tw in self._layout():
            active, hover = key == self.current, key == self._hover
            color = st.ACCENT_DK if (active or hover) else st.INK_SOFT
            self._draw_nav_icon(p, key, tx + 22, h / 2, color)
            p.setFont(self.font())
            p.setPen(color)
            p.drawText(QRectF(tx + 13 + 18 + 6, 0, tw - 35, h),
                       Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, text)
        p.end()

    @staticmethod
    def _draw_nav_icon(p, key, cx, cy, color):
        p.save()
        p.setPen(QPen(color, 1.65, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        p.setBrush(Qt.BrushStyle.NoBrush)
        if key == "plan":
            p.drawRoundedRect(QRectF(cx - 6.5, cy - 6, 13, 13.5), 2.5, 2.5)
            p.drawLine(QPointF(cx - 3, cy - 7.5), QPointF(cx + 3, cy - 7.5))
            p.drawLine(QPointF(cx - 3.5, cy - 1), QPointF(cx + 3.5, cy - 1))
            p.drawLine(QPointF(cx - 3.5, cy + 3), QPointF(cx + 1.5, cy + 3))
        elif key == "customers":
            p.drawRoundedRect(QRectF(cx - 7, cy - 6, 14, 12.5), 2.5, 2.5)
            p.drawLine(QPointF(cx - 3.5, cy - 1.8), QPointF(cx + 3.5, cy - 1.8))
            p.drawLine(QPointF(cx - 3.5, cy + 2), QPointF(cx + 1.5, cy + 2))
        elif key == "calendar":
            p.drawRoundedRect(QRectF(cx - 7, cy - 5.5, 14, 12), 2.5, 2.5)
            p.drawLine(QPointF(cx - 7, cy - 1.5), QPointF(cx + 7, cy - 1.5))
            p.drawLine(QPointF(cx - 3.5, cy - 7), QPointF(cx - 3.5, cy - 4))
            p.drawLine(QPointF(cx + 3.5, cy - 7), QPointF(cx + 3.5, cy - 4))
        elif key == "tasks":
            for dy in (-4.5, 0, 4.5):
                p.setBrush(color)
                p.drawEllipse(QPointF(cx - 5.5, cy + dy), 1.1, 1.1)
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawLine(QPointF(cx - 2.2, cy + dy), QPointF(cx + 6.5, cy + dy))
        else:
            for dy, kx in ((-4.5, 2.0), (0, -2.0), (4.5, 2.8)):
                p.drawLine(QPointF(cx - 6.5, cy + dy), QPointF(cx + 6.5, cy + dy))
                p.setBrush(color)
                p.drawEllipse(QPointF(cx + kx, cy + dy), 2.1, 2.1)
                p.setBrush(Qt.BrushStyle.NoBrush)
        p.restore()

    def _icon_of(self, key):
        return next(ic for k, _t, ic in self.items if k == key)


class OutlineText(QWidget):
    def __init__(self, text, color=st.INK, size=64, parent=None, align=Qt.AlignmentFlag.AlignRight):
        super().__init__(parent)
        self.text, self.color, self.size, self.align = text, QColor(color), size, align
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)

    def set_text(self, text):
        self.text = text
        self.update()

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        path = QPainterPath()
        f = st.font(self.size, display=True)
        fm = QFontMetrics(f)
        x = self.width() - fm.horizontalAdvance(self.text) - 4 if self.align & Qt.AlignmentFlag.AlignRight else 4
        path.addText(x, self.height() - 6, f, self.text)
        p.setPen(QPen(self.color, 1.2))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(path)
        p.end()


class SpeechBubble(QWidget):
    """柔白圆角对话气泡：左上角绿色小胶囊标签。"""

    def __init__(self, text="", parent=None, caption="小贴士"):
        super().__init__(parent)
        self.caption = caption
        v = QVBoxLayout(self)
        v.setContentsMargins(14, 34, 14, 12)
        v.setSpacing(0)
        self.label = QLabel(text)
        self.label.setWordWrap(True)
        self.label.setStyleSheet(f"color: {st.INK.name()}; font-size: 12px; background: transparent; line-height: 1.4;")
        v.addWidget(self.label)
        self.setMinimumHeight(88)

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, w):
        return self.label.heightForWidth(max(10, w - 28)) + 46

    def sizeHint(self):
        return QSize(236, self.heightForWidth(self.width() or 236))

    def set_text(self, text):
        self.label.setText(text)
        self.updateGeometry()

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(0.5, 10.5, self.width() - 1, self.height() - 11)
        p.setPen(QPen(QColor("#D6E9DD"), 1))
        p.setBrush(QColor(255, 255, 255, 238))
        p.drawRoundedRect(r, 13, 13)
        f = st.font(11, True)
        fm = QFontMetrics(f)
        cw = fm.horizontalAdvance(self.caption) + 22
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(st.ACCENT)
        p.drawRoundedRect(QRectF(12, 1, cw, 22), 11, 11)
        p.setFont(f)
        p.setPen(QColor("#FFFFFF"))
        p.drawText(QRectF(12, 1, cw, 22), Qt.AlignmentFlag.AlignCenter, self.caption)
        p.end()


class Toast(QWidget):
    """深鼠尾草绿圆角提示条，滑入时轻微淡入；位置优先级保持原规则。"""

    _inst = None
    _main = None
    _overlay = None

    def __init__(self):
        super().__init__(None, Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint
                         | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.WindowDoesNotAcceptFocus
                         | Qt.WindowType.WindowTransparentForInput)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.ico = QLabel()
        self.label = QLabel()
        self.label.setStyleSheet("color: #FFFFFF; font-size: 13px; font-weight: 600; background: transparent;")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(16, 10, 20, 10)
        lay.setSpacing(9)
        lay.addWidget(self.ico)
        lay.addWidget(self.label)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.hide)
        self._fade = QPropertyAnimation(self, b"windowOpacity", self)
        self._fade.setDuration(170)
        self._fade.setStartValue(0.0)
        self._fade.setEndValue(1.0)
        self._fade.setEasingCurve(QEasingCurve.Type.OutCubic)

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(40, 76, 59, 242))
        p.drawRoundedRect(r, 12, 12)
        p.setBrush(st.ACCENT_2)
        p.drawRoundedRect(QRectF(8, 11, 4, self.height() - 22), 2, 2)
        p.end()

    @classmethod
    def show_message(cls, level, text, anchor=None, ms=2800):
        if cls._inst is None:
            cls._inst = Toast()
        t = cls._inst
        icon = {"error": "cross_mark", "warn": "bell", "done": "check_mark_button"}.get(level, "sparkles")
        t.ico.setPixmap(assets.pixmap(icon, 20))
        t.label.setText(text)
        t.adjustSize()
        t._place(anchor)
        t.show()
        t.raise_()
        t._fade.stop()
        t._fade.start()
        t._timer.start(ms)

    @classmethod
    def set_context(cls, main_window=None, overlay=None):
        cls._main = main_window
        cls._overlay = overlay

    @staticmethod
    def _visible(w):
        return w is not None and w.isVisible() and not w.isMinimized()

    def _place(self, anchor=None):
        w, h = self.width(), self.height()
        main = type(self)._main
        overlay = type(self)._overlay or anchor
        if self._visible(main):
            g = main.frameGeometry()
            screen = QGuiApplication.screenAt(g.center()) or QGuiApplication.primaryScreen()
            avail = screen.availableGeometry()
            pos = main.mapToGlobal(QPoint((main.width() - w) // 2, main.height() - h - 28))
            x = max(avail.left() + 8, min(pos.x(), avail.right() - w - 8))
            y = max(avail.top() + 8, min(pos.y(), avail.bottom() - h - 8))
            self.move(x, y)
            return
        if self._visible(overlay):
            g = overlay.frameGeometry()
            screen = QGuiApplication.screenAt(g.center()) or QGuiApplication.primaryScreen()
            avail = screen.availableGeometry()
            x = max(avail.left() + 8, min(g.center().x() - w // 2, avail.right() - w - 8))
            y = g.bottom() + 8
            if y + h > avail.bottom() - 8:
                y = g.top() - h - 8
            y = max(avail.top() + 8, y)
            self.move(x, y)
            return
        screen = QGuiApplication.screenAt(QCursor.pos()) or QGuiApplication.primaryScreen()
        avail = screen.availableGeometry()
        self.move(avail.center().x() - w // 2, avail.bottom() - h - 64)


def logo_pixmap(size=64) -> QPixmap:
    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    k = size / 64
    grad = QLinearGradient(0, 0, size, size)
    grad.setColorAt(0, st.ACCENT_2)
    grad.setColorAt(1, st.CHARCOAL)
    path = QPainterPath()
    path.addRoundedRect(QRectF(2 * k, 2 * k, 60 * k, 60 * k), 16 * k, 16 * k)
    p.fillPath(path, grad)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(255, 255, 255, 170))
    p.save()
    p.translate(48 * k, 16 * k)
    p.rotate(35)
    p.drawEllipse(QRectF(-7 * k, -4 * k, 14 * k, 8 * k))
    p.restore()
    f = st.font(int(36 * k), True)
    p.setFont(f)
    p.setPen(QColor("#FFFFFF"))
    p.drawText(QRectF(0, 4 * k, size, size - 4 * k), Qt.AlignmentFlag.AlignCenter, "肝")
    p.end()
    return pm


def logo_icon():
    return QIcon(logo_pixmap(64))


class CharacterArt(QWidget):
    """柔和光晕 + 樱花/绿叶微粒 + 呼吸浮动立绘；点击时轻轻跳一下并发出 interacted 信号。"""

    interacted = Signal()

    def __init__(self, ctrl, parent=None):
        super().__init__(parent)
        self.ctrl = ctrl
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip("点我一下～")
        self._pm = QPixmap()
        self._prev_pm = QPixmap()
        self._key = None
        self._caption = ""
        self._fade = 1.0
        self._hop = 0.0
        self._motion_enabled = bool(ctrl.settings.get("motion_enabled", True))
        self._clock = QElapsedTimer()
        self._clock.start()
        self._timer = QTimer(self)
        self._timer.setInterval(33)
        self._timer.timeout.connect(self._on_tick)
        self._fade_anim = QPropertyAnimation(self, b"fadeValue", self)
        self._fade_anim.setDuration(230)
        self._fade_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._hop_anim = QPropertyAnimation(self, b"hopOffset", self)
        self._hop_anim.setDuration(360)
        self._hop_anim.setEasingCurve(QEasingCurve.Type.OutQuad)
        self._hop_anim.setKeyValueAt(0.0, 0.0)
        self._hop_anim.setKeyValueAt(0.35, -10.0)
        self._hop_anim.setKeyValueAt(1.0, 0.0)

    def _get_fade(self):
        return self._fade

    def _set_fade(self, v):
        self._fade = float(v)
        self.update()

    fadeValue = Property(float, _get_fade, _set_fade)

    def _get_hop(self):
        return self._hop

    def _set_hop(self, v):
        self._hop = float(v)
        self.update()

    hopOffset = Property(float, _get_hop, _set_hop)

    def set_motion_enabled(self, enabled):
        self._motion_enabled = bool(enabled)
        if self._motion_enabled and self.isVisible():
            self._timer.start()
        else:
            self._timer.stop()
        self.update()

    def showEvent(self, e):
        super().showEvent(e)
        if self._motion_enabled:
            self._timer.start()

    def hideEvent(self, e):
        self._timer.stop()
        super().hideEvent(e)

    def _on_tick(self):
        self.update()

    def set_character(self, key):
        if key == self._key:
            return
        self._key = key
        target_h = max(200, (int((self.height() or 320) * 0.97) // 16) * 16)
        new_pm = assets.character_pixmap(key, height=target_h)
        if self._pm.isNull():
            self._pm = new_pm
            self._fade = 1.0
        else:
            self._prev_pm = self._pm
            self._pm = new_pm
            self._fade_anim.stop()
            self._fade_anim.setStartValue(0.0)
            self._fade_anim.setEndValue(1.0)
            self._fade_anim.start()
        entries = assets.characters()
        idx = next((i for i, (k, *_r) in enumerate(entries) if k == key), None)
        name = entries[idx][1] if idx is not None else "CUSTOM"
        self._caption = name
        self.update()

    def resizeEvent(self, e):
        if self._key is not None:
            target_h = max(200, (int(self.height() * 0.97) // 16) * 16)
            self._pm = assets.character_pixmap(self._key, height=target_h)
        self.update()

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton and self.rect().contains(e.position().toPoint()):
            if self._motion_enabled:
                self._hop_anim.stop()
                self._hop_anim.start()
            self.interacted.emit()
        super().mouseReleaseEvent(e)

    def _draw_petals(self, p, w, h, t, front):
        for i in range(12):
            if (i % 2 == 0) == front:
                continue
            speed = 0.028 + (i % 4) * 0.007
            phase = (t * speed + i * 0.137) % 1.0
            x = w * (0.08 + ((i * 0.23) % 0.86)) + math.sin(t * 0.9 + i) * 9
            y = phase * (h + 24) - 12
            size = 4.0 + (i % 3) * 1.3
            p.save()
            p.translate(x, y)
            p.rotate((t * 24 + i * 47) % 360)
            p.setPen(Qt.PenStyle.NoPen)
            col = QColor(255, 255, 255, 135) if i % 3 == 0 else (
                QColor(255, 205, 214, 105) if i % 3 == 1 else QColor(119, 197, 151, 95))
            if front:
                col.setAlpha(min(160, col.alpha() + 35))
            p.setBrush(col)
            p.drawEllipse(QRectF(-size, -size * 0.55, size * 2, size * 1.1))
            p.restore()

    def paintEvent(self, _e):
        w, h = self.width(), self.height()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        t = self._clock.elapsed() / 1000.0 if self._motion_enabled else 0.0

        halo = QRadialGradient(QPointF(w * 0.5, h * 0.45), max(w, h) * 0.58)
        halo.setColorAt(0, QColor(157, 222, 186, 105))
        halo.setColorAt(0.65, QColor(196, 238, 213, 55))
        halo.setColorAt(1, QColor(220, 246, 231, 0))
        p.fillRect(self.rect(), halo)

        cx, cy, rad = w * 0.5, h * 0.45, min(w * 0.41, h * 0.34)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(255, 255, 255, 150))
        p.drawEllipse(QPointF(cx, cy), rad, rad)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QColor(103, 178, 139, 55), 1.2))
        p.drawEllipse(QPointF(cx, cy), rad + 9, rad + 9)

        for i, (sx, sy, sr) in enumerate(((0.15, 0.2, 5), (0.86, 0.25, 6), (0.18, 0.64, 4), (0.85, 0.7, 4))):
            twinkle = 0.75 + 0.25 * math.sin(t * 2 + i * 1.7) if self._motion_enabled else 1.0
            r = sr * twinkle
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(110, 190, 145, 130))
            p.drawPolygon(QPolygonF([QPointF(w * sx, h * sy - r), QPointF(w * sx + r * 0.35, h * sy - r * 0.35),
                                     QPointF(w * sx + r, h * sy), QPointF(w * sx + r * 0.35, h * sy + r * 0.35),
                                     QPointF(w * sx, h * sy + r), QPointF(w * sx - r * 0.35, h * sy + r * 0.35),
                                     QPointF(w * sx - r, h * sy), QPointF(w * sx - r * 0.35, h * sy - r * 0.35)]))

        if self._motion_enabled:
            self._draw_petals(p, w, h, t, front=False)

        float_y = math.sin(t * 2.0) * 2.8 if self._motion_enabled else 0.0
        bottom = h - 4 + float_y + self._hop
        if not self._prev_pm.isNull() and self._fade < 1.0:
            p.setOpacity(1.0 - self._fade)
            x = int((w - self._prev_pm.width()) / 2)
            p.drawPixmap(x, int(bottom - self._prev_pm.height()), self._prev_pm)
        if not self._pm.isNull():
            p.setOpacity(self._fade if not self._prev_pm.isNull() else 1.0)
            x = int((w - self._pm.width()) / 2)
            p.drawPixmap(x, int(bottom - self._pm.height()), self._pm)
        p.setOpacity(1.0)

        if self._motion_enabled:
            self._draw_petals(p, w, h, t, front=True)
        p.end()
