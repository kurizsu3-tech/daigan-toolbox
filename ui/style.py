"""视觉主题：清新绿色日系风。集中维护颜色令牌与全局 QSS，自绘代码统一引用这里的颜色名。"""
from PySide6.QtGui import QColor, QFont

from . import assets

INK = QColor("#2F3E36")
INK_SOFT = QColor("#4B5F54")
CHARCOAL = QColor("#2F5D49")
ACCENT = QColor("#43A57D")
ACCENT_DK = QColor("#257456")
ACCENT_LT = QColor("#E3F4EB")
ACCENT_BG = QColor("#EFF9F3")
ACCENT_2 = QColor("#86CBA8")
ORANGE = QColor("#E5914B")
ORANGE_LT = QColor("#FFF0E1")
GREEN = QColor("#35A678")
AMBER = QColor("#D59A2F")
RED = QColor("#DE636B")
VIOLET = QColor("#8A84D8")
BG = QColor("#F3F8F4")
CARD = QColor("#FFFFFF")
PANEL = CHARCOAL
LINE = QColor("#DCE8E0")
LINE_DK = QColor(47, 62, 54, 30)
MUTED = QColor("#73847A")
DIM = QColor("#A8B5AD")
ICON_BG = QColor("#EAF5EE")
TEMP_ICON_BG = ORANGE_LT

HUD_GRADIENT = ["#43A57D", "#86CBA8"]

TEXT = INK
OVERLAY_BG = CARD
ROW = CARD
ROW_SEL = ACCENT_BG


def font(size=None, bold=False, display=False):
    f = assets.display_font(size or 14) if display else QFont("Microsoft YaHei UI")
    if size:
        f.setPixelSize(size)
    f.setBold(bold)
    return f


def hud_font(size=12, bold=True):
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
    color: #2F3E36;
}
QMainWindow, QDialog { background: #F3F8F4; }
QWidget#root, QWidget#transparentContainer, QWidget#qt_scrollarea_viewport { background: transparent; }
QScrollArea { background: transparent; border: none; }
QLabel { background: transparent; }
QLabel#muted { color: #73847A; }
QLabel#title { font-size: 18px; font-weight: 700; color: #2F3E36; }
QLabel#display { color: #2F3E36; }
QLabel#hud { font-family: "Cascadia Mono", "Consolas", monospace; font-weight: 600; color: #73847A; }
QLabel#onDark { color: #FFFFFF; }
QLabel#chip { background: #E7F5ED; border: none; border-radius: 10px; color: #257456; font-size: 17px; font-weight: 700; padding: 5px 2px; }
QLabel#chipCap { color: #73847A; font-size: 11px; background: transparent; }
QLabel#onDarkMuted { color: #73847A; font-size: 11px; }
QLabel#tip { color: #257456; font-size: 11px; }

QPushButton {
    background: rgba(255, 255, 255, 232); border: 1px solid #D6E5DC; border-radius: 9px;
    padding: 6px 14px; color: #2F3E36; font-weight: 600;
}
QPushButton:hover { background: #EDF8F2; border-color: #9FD3B9; color: #257456; }
QPushButton:pressed { background: #DDF1E6; }
QPushButton:disabled { color: #A8B5AD; border-color: #E3ECE6; background: rgba(244, 248, 245, 200); }
QPushButton[accent="true"], QPushButton[success="true"], QPushButton[yellow="true"] {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #43A57D, stop:1 #63B891);
    border: none; color: #FFFFFF; font-weight: 700; border-radius: 10px; padding: 7px 16px;
}
QPushButton[accent="true"]:hover, QPushButton[success="true"]:hover, QPushButton[yellow="true"]:hover {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #389770, stop:1 #54AD84);
}
QPushButton[accent="true"]:pressed, QPushButton[success="true"]:pressed, QPushButton[yellow="true"]:pressed {
    background: #2F8763;
}
QPushButton[accent="true"]:disabled, QPushButton[success="true"]:disabled, QPushButton[yellow="true"]:disabled {
    background: #B7D6C7; color: #F4FAF7;
}
QPushButton[danger="true"] { background: #FFF7F7; border-color: #F1C7CA; color: #DE636B; }
QPushButton[danger="true"]:hover { background: #DE636B; border-color: #DE636B; color: #FFFFFF; }
QPushButton[flat="true"] {
    background: transparent; border: none; border-radius: 8px; padding: 5px 9px;
    color: #4B5F54; font-weight: normal;
}
QPushButton[flat="true"]:hover { background: #E3F4EB; color: #257456; }
QPushButton[flat="true"]:pressed { background: #D5EDDF; }
QPushButton[flat="true"]:disabled { color: #B6C2BA; background: transparent; }

QToolButton {
    background: rgba(255, 255, 255, 230); border: 1px solid #D6E5DC; border-radius: 8px;
    padding: 4px 9px; color: #2F3E36;
}
QToolButton:hover { background: #EAF7F0; border-color: #A8D8C0; color: #257456; }
QToolButton:checked { background: #E3F4EB; border-color: #7DC4A0; color: #257456; font-weight: 600; }
QToolButton:disabled { color: #A8B5AD; border-color: #E5EDE8; background: #F3F7F4; }
QToolButton[onDark="true"] {
    background: rgba(255, 255, 255, 215); border: 1px solid #D2E6DA; border-radius: 7px;
    color: #2F3E36; padding: 3px 7px; font-weight: 600;
}
QToolButton[onDark="true"]:hover { background: #FFFFFF; border-color: #86CBA8; color: #257456; }
QToolButton[onDark="true"]:checked { background: #43A57D; border-color: #43A57D; color: #FFFFFF; }

QLineEdit, QPlainTextEdit, QTextEdit, QComboBox, QSpinBox, QDateEdit, QDateTimeEdit {
    background: rgba(255, 255, 255, 240); border: 1px solid #D4E4DA; border-radius: 8px; padding: 5px 10px;
    selection-background-color: #B9E4CE; selection-color: #2F3E36; min-height: 18px; max-height: 18px;
}
QPlainTextEdit { min-height: 60px; max-height: 600px; }
QLineEdit:hover, QComboBox:hover, QSpinBox:hover, QDateEdit:hover { border-color: #A6D4BC; }
QLineEdit:focus, QPlainTextEdit:focus, QTextEdit:focus, QComboBox:focus, QSpinBox:focus, QDateEdit:focus {
    border: 1px solid #43A57D; background: #FFFFFF;
}
QLineEdit:disabled, QComboBox:disabled, QSpinBox:disabled { border-color: #E2EAE5; color: #A8B5AD; background: #F2F6F3; }
QComboBox::drop-down { border: none; width: 24px; }
QComboBox::down-arrow { image: url(@ICONS@/ui/chevron_down.png); width: 12px; height: 12px; margin-right: 6px; }
QComboBox QAbstractItemView {
    background: #FFFFFF; border: 1px solid #D6E5DC; border-radius: 8px; padding: 4px;
    selection-background-color: #E3F4EB; selection-color: #257456; outline: none;
}

QCheckBox, QRadioButton { spacing: 8px; background: transparent; }
QCheckBox::indicator, QRadioButton::indicator {
    width: 17px; height: 17px; border: 1.5px solid #9DBBA9; border-radius: 5px; background: #FFFFFF;
}
QRadioButton::indicator { border-radius: 10px; }
QCheckBox::indicator:hover, QRadioButton::indicator:hover { border-color: #43A57D; }
QCheckBox::indicator:checked { background: #43A57D; border-color: #43A57D; image: url(@ICONS@/ui/check_white.png); }
QRadioButton::indicator:checked { background: #43A57D; border: 3px solid #FFFFFF; }

QTreeWidget, QTableWidget, QListWidget {
    background: rgba(255, 255, 255, 235); border: 1px solid #E0EBE4; border-radius: 12px;
    outline: none; padding: 4px;
}
QTreeWidget::item, QTableWidget::item {
    padding: 5px 6px; border-bottom: 1px solid #EEF4F0; border-radius: 5px;
}
QTreeWidget::item:hover, QTableWidget::item:hover { background: #F4FAF6; }
QTreeWidget::item:selected, QTableWidget::item:selected { background: #E3F4EB; color: #257456; }
QTreeWidget::branch { background: transparent; }
QListWidget::item { padding: 5px 8px; border-radius: 6px; color: #2F3E36; }
QListWidget::item:hover { background: #F2F9F5; }
QListWidget::item:selected { background: #E3F4EB; color: #257456; }
QHeaderView::section {
    background: #EDF5F0; color: #385C4B; border: none; border-bottom: 1px solid #D9E9DF;
    padding: 8px 6px; font-weight: 700;
}
QHeaderView::section:first { border-top-left-radius: 8px; }
QTableCornerButton::section { background: #EDF5F0; border: none; }

QTabWidget::pane { border: none; top: -1px; }
QTabBar::tab {
    background: transparent; color: #73847A; padding: 7px 15px; margin: 2px 3px;
    border-radius: 9px; font-weight: 600;
}
QTabBar::tab:hover { background: #EEF8F2; color: #257456; }
QTabBar::tab:selected { background: #E3F4EB; color: #257456; }

QScrollBar:vertical { background: transparent; width: 8px; margin: 3px 2px; }
QScrollBar::handle:vertical { background: #C2D8CB; border-radius: 4px; min-height: 30px; }
QScrollBar::handle:vertical:hover { background: #86CBA8; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QScrollBar:horizontal { background: transparent; height: 8px; margin: 2px 3px; }
QScrollBar::handle:horizontal { background: #C2D8CB; border-radius: 4px; min-width: 30px; }
QScrollBar::handle:horizontal:hover { background: #86CBA8; }
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal { width: 0; }

QPushButton::menu-indicator { image: none; width: 0; }
QMenu {
    background: #FCFEFD; border: 1px solid #D9E8DF; border-radius: 10px; padding: 5px;
}
QMenu::item { padding: 7px 22px; border-radius: 6px; }
QMenu::item:selected { background: #E3F4EB; color: #257456; }
QMenu::separator { height: 1px; background: #E6EFE9; margin: 4px 10px; }
QToolTip { background: #2F5D49; color: #FFFFFF; border: none; border-radius: 6px; padding: 6px 9px; }

QGroupBox {
    border: 1px solid #E1ECE5; border-radius: 12px; margin-top: 13px; padding: 14px 14px 12px 14px;
    background: rgba(255, 255, 255, 225); font-weight: 700; color: #2F3E36;
}
QGroupBox::title {
    subcontrol-origin: margin; left: 12px; padding: 0 6px; color: #257456;
    background: transparent;
}

QSlider::groove:horizontal { height: 5px; background: #E2EEE7; border-radius: 2px; }
QSlider::sub-page:horizontal { background: #43A57D; border-radius: 2px; }
QSlider::handle:horizontal {
    background: #FFFFFF; border: 2px solid #43A57D; width: 14px; height: 14px;
    margin: -6px 0; border-radius: 9px;
}
QSlider::handle:horizontal:hover { background: #E3F4EB; }

QCalendarWidget QWidget { background: #FFFFFF; color: #2F3E36; }
QCalendarWidget QWidget#qt_calendar_navigationbar { background: #EDF5F0; }
QCalendarWidget QToolButton { background: transparent; color: #257456; border: none; border-radius: 6px; padding: 5px 9px; }
QCalendarWidget QToolButton:hover { background: #E3F4EB; }
QCalendarWidget QMenu { background: #FFFFFF; }
QCalendarWidget QAbstractItemView { selection-background-color: #43A57D; selection-color: #FFFFFF; outline: none; }

QFrame#calDay { background: rgba(255, 255, 255, 232); border: 1px solid #E1ECE5; border-radius: 12px; }
QFrame#calDay:hover { border-color: #A6D4BC; background: #F8FCF9; }
QFrame#calDay[today="true"] { border: 2px solid #43A57D; }
QFrame#calDay[selected="true"] { background: #E3F4EB; border-color: #43A57D; }
QFrame#calDay[out="true"] { background: rgba(238, 245, 240, 170); border-color: transparent; }
"""
