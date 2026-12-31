"""主窗口可替换背景：内置预设 + 自定义图片（遮罩 / 柔化），缩放与模糊结果缓存。"""
import os

from PIL import Image, ImageFilter, ImageOps
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QImage, QLinearGradient, QPainter, QPixmap, QRadialGradient
from PySide6.QtWidgets import QWidget

from app.constants import DATA_DIR, default_settings
from . import assets

BG_PRESETS = [
    ("meadow", "晨光绿意"),
    ("mist", "薄荷薄雾"),
    ("plain", "奶白极简"),
]

BG_DIR = os.path.join(assets.asset_dir(), "art", "backgrounds")
_MEADOW_FILE = os.path.join(BG_DIR, "meadow.jpg")


def custom_bg_dir():
    path = os.path.join(DATA_DIR, "backgrounds")
    os.makedirs(path, exist_ok=True)
    return path


def _cover_pil(im, w, h):
    return ImageOps.fit(im.convert("RGB"), (max(1, w), max(1, h)), method=Image.Resampling.LANCZOS,
                        centering=(0.5, 0.42))


def _pil_to_pixmap(im):
    data = im.tobytes("raw", "RGB")
    img = QImage(data, im.width, im.height, im.width * 3, QImage.Format.Format_RGB888).copy()
    return QPixmap.fromImage(img)


class BackgroundWidget(QWidget):
    def __init__(self, settings=None, parent=None):
        super().__init__(parent)
        self.setObjectName("root")
        self._settings = dict(settings or {})
        self._cache_key = None
        self._cache_pm = QPixmap()
        self._mist_blobs = [
            (0.12, 0.18, 0.34, QColor(166, 226, 196, 95)),
            (0.86, 0.16, 0.30, QColor(180, 224, 232, 90)),
            (0.72, 0.88, 0.38, QColor(205, 236, 184, 90)),
            (0.18, 0.86, 0.28, QColor(255, 238, 205, 85)),
        ]

    def set_settings(self, settings):
        merged = default_settings()
        merged.update(settings or {})
        keys = ("bg_preset", "bg_image", "bg_dim", "bg_blur")
        changed = any(merged.get(k) != self._settings.get(k) for k in keys)
        self._settings = merged
        if changed:
            self._cache_key = None
        self.update()

    def _load_photo(self, path, w, h, blur):
        try:
            with Image.open(path) as src:
                im = _cover_pil(src, w, h)
            if blur > 0:
                im = im.filter(ImageFilter.GaussianBlur(radius=blur))
            return _pil_to_pixmap(im)
        except Exception:
            return QPixmap()

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        s = self._settings
        w, h = max(1, self.width()), max(1, self.height())
        preset = s.get("bg_preset") or "meadow"
        custom = (s.get("bg_image") or "").strip()
        path = custom if (custom and os.path.isfile(custom)) else (
            _MEADOW_FILE if preset == "meadow" and os.path.isfile(_MEADOW_FILE) else "")
        blur = int(s.get("bg_blur") or 0)
        dim = max(0, min(60, int(s.get("bg_dim", 24))))
        key = (path, os.path.getmtime(path) if path and os.path.isfile(path) else 0, w, h, blur)

        if path:
            if self._cache_key != key:
                self._cache_pm = self._load_photo(path, w, h, blur)
                self._cache_key = key
            if not self._cache_pm.isNull():
                p.drawPixmap(0, 0, self._cache_pm)
            else:
                p.fillRect(self.rect(), QColor("#EEF6F0"))
        elif preset == "plain":
            grad = QLinearGradient(0, 0, 0, h)
            grad.setColorAt(0, QColor("#F7FBF8"))
            grad.setColorAt(1, QColor("#EFF6F1"))
            p.fillRect(self.rect(), grad)
            p.end()
            return
        else:
            grad = QLinearGradient(0, 0, w, h)
            grad.setColorAt(0, QColor("#DFF3E8"))
            grad.setColorAt(0.55, QColor("#F1F8F3"))
            grad.setColorAt(1, QColor("#E4F2EC"))
            p.fillRect(self.rect(), grad)
            for cx, cy, rad, col in self._mist_blobs:
                r = QRadialGradient(QPointF(w * cx, h * cy), w * rad)
                c0 = QColor(col)
                c1 = QColor(col)
                c1.setAlpha(0)
                r.setColorAt(0, c0)
                r.setColorAt(1, c1)
                p.fillRect(self.rect(), r)
            for i in range(22):
                x = ((i * 173 + 61) % 997) / 997 * w
                y = ((i * 89 + 37) % 991) / 991 * h
                r = QRectF(x, y, 7 + (i % 3) * 2, 4 + (i % 2) * 2)
                p.save()
                p.translate(r.center())
                p.rotate((i * 29) % 180 - 90)
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor(128, 200, 158, 55))
                p.drawEllipse(QRectF(-r.width() / 2, -r.height() / 2, r.width(), r.height()))
                p.restore()

        if dim > 0:
            p.fillRect(self.rect(), QColor(248, 252, 249, round(255 * dim / 100)))
        p.end()
