"""生成 assets/icon.ico（多尺寸 PNG 打包进 ICO）。用法：python scripts/make_icon.py"""
import os
import struct
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from PySide6.QtCore import QBuffer, QIODevice, QRectF, Qt  # noqa: E402
from PySide6.QtGui import QGuiApplication  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from app.tray import make_icon  # noqa: E402


def png_bytes(size):
    pm = make_icon().pixmap(size, size)
    buf = QBuffer()
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    pm.save(buf, "PNG")
    return bytes(buf.data())


def build_ico(path, sizes=(16, 24, 32, 48, 64, 128, 256)):
    blobs = [png_bytes(s) for s in sizes]
    header = struct.pack("<HHH", 0, 1, len(sizes))
    offset = len(header) + 16 * len(sizes)
    entries = b""
    body = b""
    for s, blob in zip(sizes, blobs):
        entries += struct.pack("<BBBBHHII", 0 if s >= 256 else s, 0 if s >= 256 else s, 0, 0, 1, 32, len(blob), offset)
        body += blob
        offset += len(blob)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(header + entries + body)


if __name__ == "__main__":
    app = QApplication.instance() or QApplication(sys.argv)
    out = os.path.join(ROOT, "assets", "icon.ico")
    build_ico(out)
    print("icon written:", out, os.path.getsize(out), "bytes")
