"""截图、竖向合并长图、剪贴板、打开文件。"""
import os

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import (QColor, QCursor, QDesktopServices, QFont, QFontDatabase, QGuiApplication, QImage,
                           QPainter)

from .naming import shot_filename

LABEL_H = 48


def pick_screen(setting):
    """setting: 'cursor'（鼠标所在屏）或屏幕序号。"""
    screens = QGuiApplication.screens()
    if not screens:
        return None
    idx = None
    if isinstance(setting, int):
        idx = setting
    elif isinstance(setting, str) and setting.isdigit():
        idx = int(setting)
    if idx is not None and 0 <= idx < len(screens):
        return screens[idx]
    s = QGuiApplication.screenAt(QCursor.pos())
    return s or QGuiApplication.primaryScreen()


def screen_names():
    return [f"屏幕 {i + 1}：{s.name()}（{s.geometry().width()}×{s.geometry().height()}）"
            for i, s in enumerate(QGuiApplication.screens())]


def grab_screen(screen):
    g = screen.geometry()
    return screen.grabWindow(0, g.x(), g.y(), g.width(), g.height()).toImage()


def save_shot(folder, kind, label, image, when=None):
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, shot_filename(kind, label, when))
    image.save(path, "PNG")
    return path


def merge_images(paths, labels, out_path, font_family=None):
    """把多张截图竖向拼成一张长图，每张上方加一条标签。返回输出路径。"""
    pairs = [(QImage(p), l) for p, l in zip(paths, labels)]
    pairs = [(img, l) for img, l in pairs if not img.isNull()]
    if not pairs:
        return None
    width = max(img.width() for img, _ in pairs)
    label_h = LABEL_H if any((l or "").strip() for _, l in pairs) else 0
    scaled = []
    for img, label in pairs:
        h = max(1, round(img.height() * width / img.width()))
        scaled.append((img.scaled(width, h, Qt.AspectRatioMode.IgnoreAspectRatio,
                                  Qt.TransformationMode.SmoothTransformation), label))
    height = sum(img.height() + label_h for img, _ in scaled)
    out = QImage(width, height, QImage.Format.Format_RGB32)
    out.fill(QColor("#ffffff"))
    p = QPainter(out)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
    family = font_family
    if not family:
        families = set(QFontDatabase.families())
        family = next((name for name in ("Microsoft YaHei UI", "Microsoft YaHei", "SimHei", "Noto Sans CJK SC")
                       if name in families), QFont().defaultFamily())
    f = QFont(family)
    f.setPixelSize(int(label_h * 0.42) if label_h else 16)
    f.setBold(True)
    p.setFont(f)
    y = 0
    for img, label in scaled:
        if label_h:
            p.fillRect(0, y, width, label_h, QColor("#191919"))
            p.fillRect(0, y, 6, label_h, QColor("#FFDE00"))
            p.setPen(QColor("#ffffff"))
            p.drawText(22, y, width - 40, label_h, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                       label or "")
            y += label_h
        p.drawImage(0, y, img)
        y += img.height()
    p.end()
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    out.save(out_path, "PNG")
    return out_path


def copy_image(path):
    img = QImage(path)
    if img.isNull():
        return False
    QGuiApplication.clipboard().setImage(img)
    return True


def open_path(path):
    """用系统默认方式打开文件或文件夹。"""
    return QDesktopServices.openUrl(QUrl.fromLocalFile(path))
