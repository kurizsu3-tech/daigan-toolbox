"""截图、竖向合并长图、剪贴板、打开文件。"""
import math
import os
import re
import shutil

from PySide6.QtCore import QPoint, QPointF, QRect, QRectF, Qt, QUrl
from PySide6.QtGui import (QColor, QCursor, QDesktopServices, QFont, QFontDatabase, QGuiApplication, QImage,
                           QPainter, QPainterPath, QPen)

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


def virtual_geometry():
    geo = None
    for s in QGuiApplication.screens():
        g = QRect(s.geometry())
        geo = g if geo is None else geo.united(g)
    return geo


def grab_desktop():
    """抓整个虚拟桌面（所有屏幕拼成一张逻辑像素图），返回 (QImage, 左上角全局坐标 QPoint)。"""
    geo = virtual_geometry()
    if geo is None or geo.width() <= 0 or geo.height() <= 0:
        return None, None
    out = QImage(geo.width(), geo.height(), QImage.Format.Format_RGB32)
    out.fill(QColor("#000000"))
    p = QPainter(out)
    for s in QGuiApplication.screens():
        g = s.geometry()
        pm = s.grabWindow(0, g.x(), g.y(), g.width(), g.height())
        p.drawPixmap(QRect(g.x() - geo.x(), g.y() - geo.y(), g.width(), g.height()), pm, pm.rect())
    p.end()
    return out, geo.topLeft()


def crop_image(image, local_rect):
    """按图片像素坐标裁一块，范围无效时返回 None。"""
    if image is None or image.isNull() or local_rect is None:
        return None
    r = QRect(local_rect).normalized().intersected(image.rect())
    if r.width() < 2 or r.height() < 2:
        return None
    return image.copy(r)


def save_shot(folder, kind, label, image, when=None):
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, shot_filename(kind, label, when))
    stem, ext = os.path.splitext(path)
    n = 2
    while os.path.exists(path):
        path = f"{stem}_{n}{ext}"
        n += 1
    image.save(path, "PNG")
    return path


def merge_images(paths, labels, out_path, font_family=None):
    """把多张截图竖向拼成一张长图（保持旧签名兼容）。返回首张输出路径，失败返回 None。"""
    parts = merge_images_multi(paths, labels, out_path)
    return parts[0] if parts else None


def merge_images_multi(paths, labels, out_path, max_width=0, auto_split=False, max_height=8000):
    """合并长图，支持宽度缩放和按最大高度自动拆成多张。返回生成的文件路径列表（失败为 []）。
    输出多张时命名 '<原名>_1.png'、'<原名>_2.png'；合并变少时会清理本次输出之外残留的旧分片。"""
    pairs = [(QImage(p), l) for p, l in zip(paths, labels)]
    pairs = [(img, l) for img, l in pairs if not img.isNull()]
    if not pairs:
        return []
    width = max(img.width() for img, _ in pairs)
    if max_width and int(max_width) > 0:
        width = min(width, int(max_width))
    label_h = LABEL_H if any((l or "").strip() for _, l in pairs) else 0
    scaled = []
    for img, label in pairs:
        h = max(1, round(img.height() * width / img.width()))
        scaled.append((img.scaled(width, h, Qt.AspectRatioMode.IgnoreAspectRatio,
                                  Qt.TransformationMode.SmoothTransformation), label))

    blocks = [(img, label, img.height() + label_h) for img, label in scaled]
    groups = []
    if auto_split and max_height and int(max_height) > 0:
        cur, cur_h = [], 0
        for b in blocks:
            if cur and cur_h + b[2] > int(max_height):
                groups.append(cur)
                cur, cur_h = [], 0
            cur.append(b)
            cur_h += b[2]
        if cur:
            groups.append(cur)
    else:
        groups = [blocks]

    stem, ext = os.path.splitext(out_path)
    stem_dir = os.path.dirname(stem) or "."
    stem_name = os.path.basename(stem)
    ext = ext or ".png"
    expected = [out_path] if len(groups) == 1 else [f"{stem}_{i}{ext}" for i in range(1, len(groups) + 1)]
    expected_abs = {os.path.normcase(os.path.abspath(p)) for p in expected}

    old_re = re.compile(re.escape(stem_name) + r"_(\d+)" + re.escape(ext) + r"$")
    if os.path.isdir(stem_dir):
        for name in os.listdir(stem_dir):
            m = old_re.fullmatch(name)
            if m and int(m.group(1)) >= 2:
                p = os.path.join(stem_dir, name)
                if os.path.normcase(os.path.abspath(p)) not in expected_abs:
                    try:
                        os.remove(p)
                    except OSError:
                        pass

    families = set(QFontDatabase.families())
    family = next((name for name in ("Microsoft YaHei UI", "Microsoft YaHei", "SimHei", "Noto Sans CJK SC")
                   if name in families), QFont().defaultFamily())
    saved = []
    for group, target in zip(groups, expected):
        height = sum(b[2] for b in group)
        out = QImage(width, height, QImage.Format.Format_RGB32)
        out.fill(QColor("#ffffff"))
        p = QPainter(out)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        f = QFont(family)
        f.setPixelSize(int(label_h * 0.42) if label_h else 16)
        f.setBold(True)
        p.setFont(f)
        y = 0
        for img, label, _bh in group:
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
        os.makedirs(os.path.dirname(target) or ".", exist_ok=True)
        if out.save(target, "PNG"):
            saved.append(target)
    return saved


def draw_annotations_into_painter(p, shapes, source_image=None):
    """在给定 painter 坐标系里绘制标注（实时预览和最终出图共用）。shapes 坐标相对图片左上角。"""
    p.save()
    for sh in shapes or []:
        kind = sh.get("type")
        color = QColor(sh.get("color") or "#FF3B30")
        if kind == "rect":
            x, y, w, h = sh["rect"]
            p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            p.setPen(QPen(color, float(sh.get("width") or 3)))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(QRectF(x, y, w, h), 4, 4)
        elif kind == "arrow":
            (x1, y1), (x2, y2) = sh["start"], sh["end"]
            dx, dy = x2 - x1, y2 - y1
            length = math.hypot(dx, dy)
            if length < 2:
                continue
            lw = float(sh.get("width") or 3)
            ux, uy = dx / length, dy / length
            head_len = max(12.0, lw * 4.2)
            bx, by = x2 - ux * head_len, y2 - uy * head_len
            hw = head_len * 0.55
            p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            p.setPen(QPen(color, lw, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            p.drawLine(QPointF(x1, y1), QPointF(bx + ux * head_len * 0.25, by + uy * head_len * 0.25))
            tri = QPainterPath()
            tri.moveTo(QPointF(x2, y2))
            tri.lineTo(QPointF(bx - uy * hw, by + ux * hw))
            tri.lineTo(QPointF(bx + uy * hw, by - ux * hw))
            tri.closeSubpath()
            p.fillPath(tri, color)
        elif kind == "mosaic" and source_image is not None:
            x, y, w, h = [int(round(v)) for v in sh["rect"]]
            r2 = QRect(x, y, w, h).intersected(source_image.rect())
            if r2.width() < 2 or r2.height() < 2:
                continue
            block = max(4, int(sh.get("block") or 12))
            small = source_image.copy(r2).scaled(max(1, r2.width() // block), max(1, r2.height() // block),
                                                 Qt.AspectRatioMode.IgnoreAspectRatio,
                                                 Qt.TransformationMode.SmoothTransformation)
            big = small.scaled(r2.width(), r2.height(), Qt.AspectRatioMode.IgnoreAspectRatio,
                               Qt.TransformationMode.FastTransformation)
            p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
            p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, False)
            p.drawImage(r2.topLeft(), big)
        elif kind == "text":
            txt = (sh.get("text") or "").strip()
            if not txt:
                continue
            f = p.font()
            f.setPixelSize(int(sh.get("size") or 22))
            f.setBold(True)
            p.setFont(f)
            p.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
            fm = p.fontMetrics()
            tw, th = fm.horizontalAdvance(txt) + 18, fm.height() + 10
            x, y = sh["pos"]
            p.fillRect(int(x), int(y), int(tw), int(th), QColor(20, 20, 20, 190))
            p.setPen(color)
            p.drawText(int(x) + 9, int(y) + 5 + fm.ascent(), txt)
    p.restore()


def draw_annotations(image, shapes):
    """把标注画到 image 副本上并返回新 QImage（shapes 为图片本地像素坐标）。"""
    out = image.copy()
    p = QPainter(out)
    draw_annotations_into_painter(p, shapes, image)
    p.end()
    return out


def copy_image(path):
    img = QImage(path)
    if img.isNull():
        return False
    QGuiApplication.clipboard().setImage(img)
    return True


def copy_images_or_files(paths):
    """单张复制图片本体（聊天框里直接贴图）；多张复制文件列表（QQ/微信/资源管理器里粘贴多张原图）。"""
    from PySide6.QtCore import QMimeData
    paths = [p for p in (paths or []) if p and os.path.exists(p)]
    if not paths:
        return False
    if len(paths) == 1:
        return copy_image(paths[0])
    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile(os.path.abspath(p)) for p in paths])
    QGuiApplication.clipboard().setMimeData(mime)
    return True


def copy_image_or_image_file(path):
    """合并图复制：存在合并文件时优先复制图片本体。"""
    return copy_image(path)


def open_path(path):
    """用系统默认方式打开文件或文件夹。"""
    return QDesktopServices.openUrl(QUrl.fromLocalFile(path))


def disk_free_gb(path):
    """所在磁盘分区的剩余空间（GB）。目录不存在时向上找到已存在的父目录或盘符根目录。"""
    p = os.path.abspath(path or ".")
    while not os.path.exists(p):
        parent = os.path.dirname(p)
        if parent == p:
            break
        p = parent
    try:
        return shutil.disk_usage(p).free / (1024 ** 3)
    except OSError:
        return 999.0
