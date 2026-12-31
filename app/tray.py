"""托盘图标与通知气泡。"""
from PySide6.QtCore import QPoint, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPainterPath, QPixmap
from PySide6.QtWidgets import QMenu, QSystemTrayIcon


def make_icon():
    pm = QPixmap(64, 64)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    path = QPainterPath()
    path.addRoundedRect(QRectF(2, 2, 60, 60), 16, 16)
    p.fillPath(path, QColor("#43A57D"))
    f = QFont("Microsoft YaHei UI")
    f.setPixelSize(38)
    f.setBold(True)
    p.setFont(f)
    p.setPen(QColor("#ffffff"))
    p.drawText(pm.rect(), Qt.AlignmentFlag.AlignCenter, "肝")
    p.end()
    return QIcon(pm)


class Tray(QSystemTrayIcon):
    def __init__(self, ctrl, main_window, overlay, icon, quit_app):
        super().__init__(icon, None)
        self.ctrl, self.win, self.overlay = ctrl, main_window, overlay
        self.setToolTip("代肝工具箱")
        menu = QMenu()
        menu.aboutToShow.connect(self._rebuild)
        self.setContextMenu(menu)
        self._menu = menu
        self._quit = quit_app
        self.activated.connect(self._activated)

    def _rebuild(self):
        menu = self._menu
        menu.clear()
        menu.addAction("打开主窗口", self.win.show_normal)
        menu.addAction("隐藏悬浮窗" if self.overlay.isVisible() else "显示悬浮窗",
                       lambda: self.overlay.setVisible(not self.overlay.isVisible()))
        through = menu.addAction("鼠标穿透（开）" if self.overlay.click_through else "鼠标穿透（关）")
        through.triggered.connect(lambda: self.overlay.toggle_click_through())
        menu.addSeparator()
        menu.addAction("退出", self._quit)

    def _activated(self, reason):
        if reason in (QSystemTrayIcon.ActivationReason.Trigger, QSystemTrayIcon.ActivationReason.DoubleClick):
            self.win.show_normal()

    def notify(self, level, text, ms=3500):
        icon = {"error": QSystemTrayIcon.MessageIcon.Critical,
                "warn": QSystemTrayIcon.MessageIcon.Warning}.get(level, QSystemTrayIcon.MessageIcon.Information)
        if self.isVisible():
            self.showMessage("代肝工具箱", text, icon, ms)
