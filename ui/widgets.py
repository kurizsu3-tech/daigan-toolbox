"""自绘控件（科幻工业风）：切角面板、斜纹警示条、点阵网格、HUD 进度条、标签页、状态框、吐司、Logo、角色立绘。"""
from PySide6.QtCore import QPoint, QPointF, QRect, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import (QColor, QCursor, QFontMetrics, QGuiApplication, QIcon, QLinearGradient, QPainter,
                           QPainterPath, QPen, QPixmap, QPolygonF)
from PySide6.QtWidgets import QHBoxLayout, QLabel, QVBoxLayout, QWidget

from . import assets, style as st


# ----------------------------------------------------------------- 几何
def chamfer_path(rect, cut=14, corner="tr"):
    """直角矩形，切掉一个角（默认右上）。"""
    x1, y1, x2, y2 = rect.left(), rect.top(), rect.right() + 1, rect.bottom() + 1
    if corner == "tr":
        pts = [(x1, y1), (x2 - cut, y1), (x2, y1 + cut), (x2, y2), (x1, y2)]
    elif corner == "bl":
        pts = [(x1, y1), (x2, y1), (x2, y2), (x1 + cut, y2), (x1, y2 - cut)]
    else:                                    # 左上
        pts = [(x1 + cut, y1), (x2, y1), (x2, y2), (x1, y2), (x1, y1 + cut)]
    path = QPainterPath()
    path.addPolygon(QPolygonF([QPointF(x, y) for x, y in pts]))
    path.closeSubpath()
    return path


def paint_dotgrid(p, rect, color, spacing=14, r=1.0):
    """点阵网格（官网浅底 / 深底上都有的那层纹理）。"""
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
    """斜纹警示条：两种颜色交替的 45° 条纹。"""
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
    """青→绿→品红→黄 的微渐变条。"""
    n = len(colors)
    for i, c in enumerate(colors):
        if vertical:
            r = QRect(rect.left(), rect.top() + rect.height() * i // n, rect.width(), rect.height() // n + 1)
        else:
            r = QRect(rect.left() + rect.width() * i // n, rect.top(), rect.width() // n + 1, rect.height())
        p.fillRect(r, QColor(c))


def bracket(text):
    """HUD 括号式标签：[ REC ]"""
    return f"[ {text} ]"


# ----------------------------------------------------------------- 切角面板
class ChamferPanel(QWidget):
    """白底或炭黑底的面板，右上角切掉一块。子控件照常放进它的布局里。"""

    def __init__(self, dark=False, cut=16, parent=None):
        super().__init__(parent)
        self.dark, self.cut = dark, cut
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        path = chamfer_path(self.rect().adjusted(0, 0, -1, -1), self.cut)
        p.fillPath(path, st.PANEL if self.dark else st.CARD)
        if self.dark:
            paint_dotgrid(p, self.rect(), QColor(255, 255, 255, 22), 16, 1.1)
        p.setPen(QPen(st.INK, 1))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(path)
        if not self.dark:                       # 右上角的小黄三角，呼应切角
            w, h = self.width(), self.height()
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(st.ACCENT)
            p.drawPolygon(QPolygonF([QPointF(w - self.cut - 1, 0), QPointF(w - 1, self.cut), QPointF(w - self.cut - 1, self.cut)]))
        p.end()


# ----------------------------------------------------------------- 斜纹警示条
class HazardStripe(QWidget):
    def __init__(self, height=6, parent=None, a=st.INK, b=st.ACCENT, width=6):
        super().__init__(parent)
        self.a, self.b, self.width = a, b, width
        self.setFixedHeight(height)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        paint_hazard(p, self.rect(), self.a, self.b, self.width)
        p.end()


# ----------------------------------------------------------------- HUD 渐变条
class GradientBar(QWidget):
    def __init__(self, height=3, parent=None):
        super().__init__(parent)
        self.setFixedHeight(height)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)

    def paintEvent(self, _e):
        p = QPainter(self)
        paint_gradient_bar(p, self.rect())
        p.end()


# ----------------------------------------------------------------- 进度条
class StripedProgress(QWidget):
    """细条 HUD 进度：黑框、黄条、四格刻度；超时变橙。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._v, self._over = 0.0, False
        self.setFixedHeight(10)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)

    def set_value(self, v):
        self._v = max(0.0, min(1.0, v))
        self.update()

    def set_over(self, on):
        self._over = bool(on)
        self.update()

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        r = QRectF(0, 0, w, h)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(st.CARD)
        p.drawRect(r)
        fill_w = max(0.0, (w - 2) * self._v)
        p.setBrush(st.ORANGE if self._over else st.ACCENT)
        p.drawRect(QRectF(1, 1, fill_w, h - 2))
        p.setBrush(st.INK)
        for i in range(1, 4):                  # 25% 刻度
            x = 1 + (w - 2) * i / 4
            p.drawRect(QRectF(x, h / 2 - 2, 1, 4))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(st.INK, 1))
        p.drawRect(r.adjusted(0.5, 0.5, -0.5, -0.5))
        p.end()


# ----------------------------------------------------------------- 标签页（横向导航）
class RibbonTabs(QWidget):
    """直角标签：选中 = 黑底白字 + 底部四色微渐变；悬停 = 浅黄。"""

    changed = Signal(str)

    def __init__(self, items, parent=None):
        """items: [(key, 文字, 图标名), ...]"""
        super().__init__(parent)
        self.items = items
        self.current = items[0][0]
        self._hover = None
        self.setMouseTracking(True)
        self.setFixedHeight(40)
        self.setFont(st.font(13, True))
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def _layout(self):
        fm = QFontMetrics(self.font())
        x, out = 0, []
        for key, text, _ic in self.items:
            w = 12 + 18 + 6 + fm.horizontalAdvance(text) + 14
            out.append((key, text, x, w))
            x += w + 4
        return out

    def sizeHint(self):
        lay = self._layout()
        return QSize(lay[-1][2] + lay[-1][3] + 4, 40)

    def set_current(self, key, emit=True):
        if key == self.current:
            return
        self.current = key
        self.update()
        if emit:
            self.changed.emit(key)

    def _key_at(self, x):
        for key, _t, tx, w in self._layout():
            if tx <= x < tx + w:
                return key
        return None

    def mousePressEvent(self, e):
        key = self._key_at(e.position().x())
        if key:
            self.set_current(key)

    def mouseMoveEvent(self, e):
        key = self._key_at(e.position().x())
        if key != self._hover:
            self._hover = key
            self.update()

    def leaveEvent(self, _e):
        self._hover = None
        self.update()

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        h = self.height()
        for key, text, x, w in self._layout():
            active, hover = key == self.current, key == self._hover
            r = QRectF(x + 0.5, 3.5, w - 1, h - 7)
            p.setPen(QPen(st.INK, 1))
            p.setBrush(st.INK if active else (st.ACCENT_LT if hover else st.CARD))
            p.drawRect(r)
            p.drawPixmap(QRect(x + 12, (h - 18) // 2, 18, 18), assets.pixmap(self._icon_of(key), 18))
            p.setFont(self.font())
            p.setPen(QColor("#FFFFFF") if active else st.INK)
            p.drawText(QRect(x + 12 + 18 + 6, 0, w, h), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, text)
            if active:
                paint_gradient_bar(p, QRect(x, h - 4, w, 3))
        p.end()

    def _icon_of(self, key):
        return next(ic for k, _t, ic in self.items if k == key)


# ----------------------------------------------------------------- 轮廓字
class OutlineText(QWidget):
    """描边大字（官网那种空心大标题），当装饰用。"""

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


# ----------------------------------------------------------------- 状态框（原对话气泡）
class SpeechBubble(QWidget):
    """白色 HUD 信息框：1px 黑边 + 左上角的括号式小标题。"""

    def __init__(self, text="", parent=None, caption="INFO"):
        super().__init__(parent)
        self.caption = caption
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 24, 0, 0)       # 顶上留出标题条的位置
        v.setSpacing(0)
        self.label = QLabel(text)
        self.label.setWordWrap(True)
        self.label.setStyleSheet("color: #191919; font-size: 12px; background: transparent; padding: 0 12px 12px 12px;")
        v.addWidget(self.label)
        self.setMinimumHeight(80)

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, w):
        # 顶上标题条 24 + 文字 + 文字自己的下 padding 12
        return self.label.heightForWidth(max(10, w - 24)) + 24 + 12

    def sizeHint(self):
        return QSize(220, self.heightForWidth(self.width() or 220))

    def set_text(self, text):
        self.label.setText(text)
        self.updateGeometry()

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(0.5, 10.5, -0.5, -0.5)
        p.setBrush(st.CARD)
        p.setPen(QPen(st.INK, 1))
        p.drawRect(r)
        p.setBrush(st.INK)
        p.drawRect(QRectF(0.5, 0.5, 68, 20))
        p.setFont(st.hud_font(10))
        p.setPen(st.ACCENT)
        p.drawText(QRect(0, 0, 68, 21), Qt.AlignmentFlag.AlignCenter, bracket(self.caption))
        p.end()


# ----------------------------------------------------------------- 吐司提示
class Toast(QWidget):
    """黑底黄条的小提示条。鼠标可穿透。
    位置优先级：主窗口可见 → 主窗口底部居中；主窗口关掉（缩到托盘）→ 悬浮窗下方；
    两者都不可见 → 鼠标所在屏幕底部居中。"""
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
        lay.setContentsMargins(16, 8, 18, 8)
        lay.setSpacing(8)
        lay.addWidget(self.ico)
        lay.addWidget(self.label)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.hide)

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(st.INK)
        p.drawRoundedRect(QRectF(self.rect()).adjusted(1, 1, -1, -1), 2, 2)
        p.setBrush(st.ACCENT)
        p.drawRect(QRectF(0, 6, 5, self.height() - 12))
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
        t._timer.start(ms)

    @classmethod
    def set_context(cls, main_window=None, overlay=None):
        """登记主窗口和悬浮窗，之后所有提示都按这个优先级决定位置。"""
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
            # 主窗口开着：提示贴在主窗口内容区底部居中
            g = main.frameGeometry()
            screen = QGuiApplication.screenAt(g.center()) or QGuiApplication.primaryScreen()
            avail = screen.availableGeometry()
            pos = main.mapToGlobal(QPoint((main.width() - w) // 2, main.height() - h - 28))
            x = max(avail.left() + 8, min(pos.x(), avail.right() - w - 8))
            y = max(avail.top() + 8, min(pos.y(), avail.bottom() - h - 8))
            self.move(x, y)
            return
        if self._visible(overlay):
            # 主窗口关掉 / 缩到托盘了：才退到悬浮窗下方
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


# ----------------------------------------------------------------- Logo
def logo_pixmap(size=64) -> QPixmap:
    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    k = size / 64
    path = QPainterPath()
    path.addRoundedRect(QRectF(2 * k, 2 * k, 60 * k, 60 * k), 6 * k, 6 * k)
    p.fillPath(path, st.INK)
    p.setBrush(st.ACCENT)
    p.setPen(Qt.PenStyle.NoPen)
    p.drawPolygon(QPolygonF([QPointF(40 * k, 2 * k), QPointF(62 * k, 2 * k), QPointF(62 * k, 24 * k)]))
    f = st.font(int(40 * k), display=True)
    p.setFont(f)
    p.setPen(st.ACCENT)
    p.drawText(QRectF(0, 3 * k, size, size), Qt.AlignmentFlag.AlignCenter, "肝")
    p.end()
    return pm


def logo_icon():
    return QIcon(logo_pixmap(64))


# ----------------------------------------------------------------- 角色立绘
class CharacterArt(QWidget):
    """炭黑底 + 点阵 + 黄色斜切块 + 角色立绘 + HUD 小字。按设置里的角色画。"""

    def __init__(self, ctrl, parent=None):
        super().__init__(parent)
        self.ctrl = ctrl
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self._pm = QPixmap()
        self._key = None
        self._caption = ""

    def set_character(self, key):
        if key == self._key:
            return
        self._key = key
        self._pm = assets.character_pixmap(key, height=int(self.height() * 1.08) or 260)
        entries = assets.characters()
        idx = next((i for i, (k, *_r) in enumerate(entries) if k == key), None)
        name = entries[idx][1] if idx is not None else "CUSTOM"
        self._caption = (f"NO.{idx + 1:02d}" if idx is not None else "USER") + f"  {name}"
        self.update()

    def resizeEvent(self, _e):
        if self._key is not None:
            self._pm = assets.character_pixmap(self._key, height=max(1, int(self.height() * 1.08)))
            self.update()

    def paintEvent(self, _e):
        w, h = self.width(), self.height()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        # 轮廓线：几条同心弧，像等高线
        p.setPen(QPen(QColor(255, 255, 255, 38), 1.2))
        p.setBrush(Qt.BrushStyle.NoBrush)
        for rx in (0.42, 0.58, 0.74):
            path = QPainterPath()
            path.addEllipse(QPointF(w * 0.12, h * 0.18), w * rx, w * rx * 0.75)
            p.drawPath(path)
        # 黄色斜切块
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(st.ACCENT)
        p.drawPolygon(QPolygonF([QPointF(w * 0.22, h * 0.34), QPointF(w * 1.02, h * 0.24), QPointF(w * 1.02, h * 0.72), QPointF(w * 0.14, h * 0.66)]))
        # 角色立绘：按高度铺满，水平居中裁切
        if not self._pm.isNull():
            pw = self._pm.width()
            ph = self._pm.height()
            x = int((w - pw) / 2)
            y = h - ph + 6
            p.drawPixmap(x, y, self._pm)
            # 底部渐变融进面板
            grad = QLinearGradient(0, h * 0.72, 0, h)
            c0, c1 = QColor(st.PANEL), QColor(st.PANEL)
            c0.setAlpha(0)
            grad.setColorAt(0, c0)
            grad.setColorAt(1, c1)
            p.fillRect(QRect(0, int(h * 0.72), w, h - int(h * 0.72)), grad)
        # HUD 小字
        p.setFont(st.hud_font(9))
        p.setPen(QColor(255, 255, 255, 150))
        p.drawText(QRect(10, 8, w - 20, 14), Qt.AlignmentFlag.AlignLeft, bracket(self._caption))
        p.drawText(QRect(0, h - 20, w - 10, 14), Qt.AlignmentFlag.AlignRight, bracket("DAIGAN TOOLBOX"))
        p.end()
