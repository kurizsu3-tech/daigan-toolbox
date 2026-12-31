"""视觉风格：科幻工业风 UI——米白底、黑炭面板、标志性亮黄块、直角 / 切角、
斜纹警示条、括号式 HUD 小标签（等宽数字）。自绘代码只用这里的颜色名，换肤改这一处即可。"""
from PySide6.QtGui import QColor, QFont

from . import assets

# ---- 调色板 ----
INK = QColor("#191919")         # 主文字 / 描边 / 深色按钮
INK_SOFT = QColor("#3A3A3A")
CHARCOAL = QColor("#262626")    # 深色面板（侧栏、悬浮窗顶栏）
ACCENT = QColor("#FFDE00")      # 标志性亮黄：完成框、选中、进度条
ACCENT_DK = QColor("#9A7B00")   # 黄的深版：白底上要写"黄色文字"时用它保证可读
ACCENT_LT = QColor("#FFF3B0")   # 浅黄填充
ACCENT_BG = QColor("#FFFBDF")   # 更浅的黄底（选中行）
ORANGE = QColor("#FE5A00")      # 次强调：进行中 / 预计时间 / 临时任务
ORANGE_LT = QColor("#FFE2D1")   # 临时任务图标的圆底
GREEN = QColor("#0E9F6E")
AMBER = QColor("#E0A800")
RED = QColor("#E5484D")
VIOLET = QColor("#9452FA")
BG = QColor("#F4F3EE")          # 窗口底色：米白
CARD = QColor("#FFFFFF")
PANEL = CHARCOAL
LINE = QColor("#D9D9D9")
LINE_DK = QColor(25, 25, 25, 70)     # 行卡片描边
MUTED = QColor("#6E6E6E")
DIM = QColor("#A3A3A3")
ICON_BG = QColor("#EDECE8")          # 日常任务图标的圆底（中性）
TEMP_ICON_BG = ORANGE_LT            # 临时任务图标的圆底

# HUD 微渐变（官网下划线用的 青→绿→品红→黄）
HUD_GRADIENT = ["#00D2FF", "#00FFA2", "#FF00F0", "#FFFA00"]

# 兼容旧名字
TEXT = INK
OVERLAY_BG = CARD
ROW = QColor("#FFFFFF")
ROW_SEL = ACCENT_BG


def font(size=None, bold=False, display=False):
    if display:
        return assets.display_font(size or 14)
    f = QFont("Microsoft YaHei UI")
    if size:
        f.setPixelSize(size)
    f.setBold(bold)
    return f


def hud_font(size=12, bold=True):
    """等宽的 HUD 数字（时间、计数、[ 标签 ]）。"""
    f = QFont("Cascadia Mono")
    f.setStyleHint(QFont.StyleHint.Monospace)
    f.setPixelSize(size)
    f.setBold(bold)
    return f


def qss():
    icons = assets.ICON_DIR.replace("\\", "/")
    return _QSS.replace("@ICONS@", icons)


_QSS = """
* {
    font-family: "Microsoft YaHei UI", "Microsoft YaHei", "Segoe UI";
    font-size: 13px;
    color: #191919;
}
QMainWindow, QDialog, QWidget#root { background: #F4F3EE; }
QLabel#muted { color: #6E6E6E; }
QLabel#title { font-size: 18px; font-weight: 700; color: #191919; }
QLabel#display { color: #191919; }
QLabel#hud { font-family: "Cascadia Mono", "Consolas", monospace; font-weight: 700; color: #6E6E6E; }
QLabel#onDark { color: #FFFFFF; }
QPushButton {
    background: #FFFFFF; border: 1px solid #191919; border-radius: 0;
    padding: 5px 14px; color: #191919; font-weight: 600;
}
QPushButton:hover { background: #FFDE00; }
QPushButton:pressed { background: #191919; color: #FFFFFF; }
QPushButton:disabled { color: #A3A3A3; border-color: #D9D9D9; background: #F0EFEA; }
QPushButton[accent="true"], QPushButton[success="true"] {
    background: #191919; border-color: #191919; color: #FFFFFF;
}
QPushButton[accent="true"]:hover, QPushButton[success="true"]:hover { background: #FFDE00; border-color: #191919; color: #191919; }
QPushButton[accent="true"]:disabled { background: #B6B6B6; border-color: #B6B6B6; color: #FFFFFF; }
QPushButton[danger="true"] { background: #FFFFFF; border-color: #E5484D; color: #E5484D; }
QPushButton[danger="true"]:hover { background: #E5484D; color: #FFFFFF; }
QPushButton[yellow="true"] { background: #FFDE00; border: 1px solid #191919; color: #191919; font-weight: 700; }
QPushButton[yellow="true"]:hover { background: #FFFFFF; }
QPushButton[yellow="true"]:disabled { background: #545454; border-color: #545454; color: #A3A3A3; }
QToolButton[onDark="true"] { background: #FFFFFF; border: 1px solid #191919; color: #191919; padding: 4px 6px; font-weight: 700; }
QToolButton[onDark="true"]:hover { background: #FFDE00; }
QToolButton[onDark="true"]:checked { background: #FFDE00; border-color: #191919; color: #191919; }
QLabel#chip { background: #FFFFFF; border: 1px solid #191919; color: #191919; font-size: 15px; font-weight: 700; padding: 4px 2px; }
QLabel#chipCap { color: #B6B6B6; font-size: 10px; }
QLabel#onDarkMuted { color: #B6B6B6; font-size: 11px; }
QLabel#tip { color: #FFDE00; font-size: 11px; }
QPushButton[flat="true"] { background: transparent; border: none; border-bottom: 2px solid transparent; padding: 4px 6px; color: #3A3A3A; font-weight: normal; }
QPushButton[flat="true"]:hover { background: #FFF7C4; border-bottom-color: #FFDE00; color: #191919; }
QPushButton[flat="true"]:disabled { color: #C4C4C4; background: transparent; }
QToolButton {
    background: #FFFFFF; border: 1px solid #191919; border-radius: 0; padding: 4px 8px; color: #191919;
}
QToolButton:hover { background: #FFDE00; }
QToolButton:pressed { background: #191919; color: #FFFFFF; }
QToolButton:checked { background: #191919; border-color: #191919; color: #FFFFFF; }
QToolButton:disabled { color: #A3A3A3; border-color: #D9D9D9; background: #F4F3EE; }
QLineEdit, QPlainTextEdit, QTextEdit, QComboBox, QSpinBox, QDateEdit, QDateTimeEdit {
    background: #FFFFFF; border: 1px solid #191919; border-radius: 0; padding: 5px 9px;
    selection-background-color: #FFDE00; selection-color: #191919; min-height: 18px; max-height: 18px;
}
QPlainTextEdit { min-height: 60px; max-height: 600px; }
QLineEdit:focus, QPlainTextEdit:focus, QComboBox:focus, QSpinBox:focus, QDateEdit:focus { border: 2px solid #FFDE00; }
QLineEdit:disabled, QComboBox:disabled, QSpinBox:disabled { border-color: #D9D9D9; color: #A3A3A3; background: #F4F3EE; }
QComboBox::drop-down { border: none; width: 24px; }
QComboBox::down-arrow { image: url(@ICONS@/ui/chevron_down.png); width: 12px; height: 12px; margin-right: 6px; }
QComboBox QAbstractItemView { background: #FFFFFF; border: 1px solid #191919; padding: 4px; selection-background-color: #FFDE00; selection-color: #191919; outline: none; }
QCheckBox::indicator, QRadioButton::indicator { width: 16px; height: 16px; border: 2px solid #191919; border-radius: 0; background: #FFFFFF; }
QRadioButton::indicator { border-radius: 8px; }
QCheckBox::indicator:hover, QRadioButton::indicator:hover { border-color: #FE5A00; }
QCheckBox::indicator:checked { background: #191919; border-color: #191919; image: url(@ICONS@/ui/check_white.png); }
QRadioButton::indicator:checked { background: #191919; border-color: #191919; }
QTreeWidget, QTableWidget, QListWidget { background: #FFFFFF; border: 1px solid #191919; border-radius: 0; outline: none; padding: 0; }
QTreeWidget::item, QTableWidget::item { padding: 5px 6px; border-bottom: 1px solid #E8E7E2; }
QTreeWidget::item:selected, QTableWidget::item:selected { background: #FFF3B0; color: #191919; }
QTreeWidget::branch { background: transparent; }
QListWidget::item { padding: 4px 6px; color: #191919; }
QListWidget::item:selected { background: #FFF3B0; color: #191919; }
QHeaderView::section { background: #191919; color: #FFFFFF; border: none; border-right: 1px solid #3A3A3A; padding: 6px 4px; font-weight: 700; }
QTableCornerButton::section { background: #191919; border: none; }
QScrollBar:vertical { background: transparent; width: 10px; margin: 2px; }
QScrollBar::handle:vertical { background: #B6B6B6; border-radius: 0; min-height: 30px; }
QScrollBar::handle:vertical:hover { background: #191919; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QScrollBar:horizontal { background: transparent; height: 10px; margin: 2px; }
QScrollBar::handle:horizontal { background: #B6B6B6; border-radius: 0; min-width: 30px; }
QScrollBar::handle:horizontal:hover { background: #191919; }
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal { width: 0; }
QMenu { background: #FFFFFF; border: 1px solid #191919; padding: 4px; }
QMenu::item { padding: 6px 18px; }
QMenu::item:selected { background: #191919; color: #FFFFFF; }
QMenu::separator { height: 1px; background: #D9D9D9; margin: 4px 6px; }
QToolTip { background: #191919; color: #FFDE00; border: 1px solid #FFDE00; padding: 5px 8px; }
QGroupBox { border: 1px solid #191919; border-radius: 0; margin-top: 12px; padding: 12px; background: #FFFFFF; font-weight: 700; }
QGroupBox::title { subcontrol-origin: margin; left: 12px; padding: 0 6px; color: #191919; background: #F4F3EE; }
QCalendarWidget QWidget { background: #FFFFFF; color: #191919; }
QCalendarWidget QWidget#qt_calendar_navigationbar { background: #191919; }
QCalendarWidget QToolButton { background: #191919; color: #FFFFFF; border: none; padding: 4px 8px; }
QCalendarWidget QToolButton:hover { background: #3A3A3A; }
QCalendarWidget QMenu { background: #FFFFFF; }
QCalendarWidget QAbstractItemView { selection-background-color: #FFDE00; selection-color: #191919; outline: none; }
QFrame#calDay { background: #FFFFFF; border: 1px solid #D9D9D9; border-radius: 0; }
QFrame#calDay[today="true"] { border: 2px solid #FFDE00; }
QFrame#calDay[selected="true"] { background: #FFFBDF; border-color: #191919; }
QFrame#calDay[out="true"] { background: #EBEAE5; border-color: #E3E2DD; }
"""
