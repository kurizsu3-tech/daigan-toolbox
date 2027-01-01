"""资源：图标（Fluent Emoji 3D PNG）、界面字体、按任务内容选图标、角色立绘。"""
import json
import os
import sys

from PySide6.QtCore import QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QFontDatabase, QIcon, QPainter, QPainterPath, QPen, QPixmap

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def asset_dir():
    base = getattr(sys, "_MEIPASS", None)
    if base and os.path.isdir(os.path.join(base, "assets")):
        return os.path.join(base, "assets")
    return os.path.join(ROOT, "assets")


ICON_DIR = os.path.join(asset_dir(), "icons")
UI_ICON_DIR = os.path.join(ICON_DIR, "ui")
UI_FONT_FAMILY = "Microsoft YaHei UI"
DISPLAY_FAMILY = UI_FONT_FAMILY
_ui_font_loaded = False
_pm_cache = {}
_icon_cache = {}


def load_fonts():
    """显式注册 Windows 自带微软雅黑，避免 Qt 字体后端只匹配到斜体展示字体。"""
    global UI_FONT_FAMILY, DISPLAY_FAMILY, _ui_font_loaded
    if _ui_font_loaded:
        return UI_FONT_FAMILY
    windir = os.environ.get("WINDIR") or r"C:\Windows"
    candidates = [os.path.join(windir, "Fonts", name) for name in ("msyh.ttc", "msyh.ttf", "Deng.ttf", "simhei.ttf")]
    path = next((p for p in candidates if os.path.isfile(p)), None)
    fams = []
    if path:
        fid = QFontDatabase.addApplicationFont(path)
        if fid >= 0:
            fams = QFontDatabase.applicationFontFamilies(fid)
    for name in ("Microsoft YaHei UI", "Microsoft YaHei", "DengXian", "SimHei"):
        if name in fams:
            UI_FONT_FAMILY = name
            break
    else:
        if fams:
            UI_FONT_FAMILY = fams[0]
    DISPLAY_FAMILY = UI_FONT_FAMILY
    _ui_font_loaded = True
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance()
    if app is not None:
        f = QFont(UI_FONT_FAMILY)
        f.setPixelSize(13)
        app.setFont(f)
    return UI_FONT_FAMILY


def display_font(px):
    f = QFont(DISPLAY_FAMILY)
    f.setPixelSize(px)
    return f


def _path(name):
    if name.startswith("ui/"):
        return os.path.join(UI_ICON_DIR, name[3:] + ".png")
    return os.path.join(ICON_DIR, name + ".png")


def pixmap(name, size=None):
    key = (name, size)
    if key not in _pm_cache:
        pm = QPixmap(_path(name))
        if pm.isNull():
            pm = QPixmap(_path("game_die"))
        if size:
            pm = pm.scaled(size, size, Qt.AspectRatioMode.KeepAspectRatio,
                           Qt.TransformationMode.SmoothTransformation)
        _pm_cache[key] = pm
    return _pm_cache[key]


def icon(name, size=None) -> QIcon:
    key = (name, size)
    if key not in _icon_cache:
        ic = QIcon(pixmap(name))
        if size:
            ic = QIcon(pixmap(name, size))
        _icon_cache[key] = ic
    return _icon_cache[key]


def set_btn_icon(btn, name, size=18):
    btn.setIcon(icon(name))
    btn.setIconSize(QSize(size, size))


# 任务内容 -> 图标（按关键词）
CONTENT_ICONS = [
    ("周本", "trident_emblem"), ("周常", "trident_emblem"), ("深渊", "crescent_moon"),
    ("活动", "party_popper"), ("探索", "compass"), ("采集", "compass"), ("宝箱", "gem_stone"),
    ("模拟宇宙", "crystal_ball"), ("差分", "crystal_ball"), ("抽卡", "gem_stone"), ("代抽", "gem_stone"),
    ("托管", "alarm_clock"), ("录像", "video_camera"), ("日常", "calendar"), ("委托", "memo"),
    ("体力", "high_voltage"), ("培养", "sparkles"), ("刷", "cyclone"), ("副本", "game_die"),
]


def icon_for_content(text):
    text = text or ""
    for kw, ic in CONTENT_ICONS:
        if kw in text:
            return ic
    return "game_die"


STATUS_ICONS = {"done": "check_mark_button", "inprogress": "stopwatch", "skip": "minus", "aborted": "cross_mark"}

TEMP_ICON = "pushpin"          # 临时任务的默认图标（日常任务按内容自动选）


def icon_for_item(it):
    """计划里的每一项用哪个图标：用户设了就用设的；否则临时任务用固定图标，日常按内容关键词选。"""
    it = it or {}
    if it.get("icon"):
        return it["icon"]
    if it.get("type") == "temp":
        return TEMP_ICON
    return icon_for_content(it.get("content"))


# 选图标对话框里的候选，按用途分组
ICON_CHOICES = [
    ("常用", ["pushpin", "calendar", "memo", "clipboard", "alarm_clock", "stopwatch", "hourglass_not_done"]),
    ("副本 / 战斗", ["trident_emblem", "collision", "fire", "trophy", "guard", "goblin", "alien_monster", "troll", "ogre"]),
    ("探索 / 收集", ["compass", "world_map", "telescope", "gem_stone", "old_key", "ringed_planet", "star", "glowing_star", "crown"]),
    ("抽卡 / 资源", ["slot_machine", "crystal_ball", "party_popper", "wrapped_gift", "hundred_points", "bar_chart", "money_bag", "key"]),
    ("培养 / 工具", ["sparkles", "magic_wand", "rocket", "hammer_and_wrench", "gear", "high_voltage", "light_bulb"]),
    ("娱乐", ["game_die", "joystick", "laptop", "desktop_computer", "video_camera", "clapper_board", "teapot", "strawberry"]),
    ("标记", ["bell", "label", "bookmark", "pencil", "megaphone", "speech_balloon", "thought_balloon"]),
]


# ---------------------------------------------------------------- 角色立绘
ART_DIR = os.path.join(asset_dir(), "art")
CHARACTER_DIR = os.path.join(ART_DIR, "characters")
CHARACTER_INDEX = os.path.join(CHARACTER_DIR, "characters.json")
DEFAULT_CHARACTER = "qingzhi"    # 默认立绘：青栀（本地 AI 生成的绿色女仆半身像）


def characters():
    """[(key, 名字, 文件名, 人脸区域 [x, y, w, h])]，来自 assets/art/characters/characters.json。"""
    try:
        with open(CHARACTER_INDEX, encoding="utf-8") as f:
            data = json.load(f)
    except Exception:
        return []
    return [(c["key"], c["name"], c["file"], c.get("face")) for c in data.get("characters", [])]


def character_path(key):
    """key 可以是内置角色的 key，也可以是一张自定义图片的路径。找不到返回 None。"""
    if not key:
        return None
    if os.path.isfile(key):
        return key
    for k, _name, file, _face in characters():
        if k == key:
            path = os.path.join(CHARACTER_DIR, file)
            return path if os.path.isfile(path) else None
    return None


def character_pixmap(key, height=None):
    """整身立绘；给了 height 就按高度等比缩放。"""
    path = character_path(key)
    if not path:
        return QPixmap()
    cache_key = ("char", path, height)
    if cache_key not in _pm_cache:
        pm = QPixmap(path)
        if height and not pm.isNull():
            pm = pm.scaled(round(pm.width() * height / pm.height()), height, Qt.AspectRatioMode.KeepAspectRatio,
                           Qt.TransformationMode.SmoothTransformation)
        _pm_cache[cache_key] = pm
    return _pm_cache[cache_key]


def face_pixmap(key, size):
    """方形头像：内置角色按 characters.json 里的 face 区域裁；自定义图片取顶部中间一块当脸。"""
    path = character_path(key)
    if not path:
        return pixmap("technologist", size)
    cache_key = ("face", path, size)
    if cache_key not in _pm_cache:
        pm = QPixmap(path)
        if not pm.isNull():
            rect = next((f for k, _n, _f, f in characters() if k == key), None)
            if not (rect and len(rect) == 4):
                w, h = pm.width(), pm.height()
                side = min(w, round(h * 0.3))
                rect = [(w - side) // 2, round(h * 0.04), side, side]
            face = pm.copy(*[int(v) for v in rect])
            pm = face.scaled(size, size, Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                             Qt.TransformationMode.SmoothTransformation)
        _pm_cache[cache_key] = pm
    return _pm_cache[cache_key]


def avatar(key, size):
    """圆形头像（悬浮窗顶栏用）。"""
    cache_key = ("avatar", key, size)
    if cache_key not in _pm_cache:
        src = face_pixmap(key, size)
        out = QPixmap(size, size)
        out.fill(Qt.GlobalColor.transparent)
        p = QPainter(out)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        path = QPainterPath()
        path.addEllipse(QRectF(0, 0, size, size))
        p.setClipPath(path)
        p.drawPixmap(0, 0, src)
        p.setClipping(False)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QColor("#FFFFFF"), 2))
        p.drawEllipse(QRectF(1, 1, size - 2, size - 2))
        p.end()
        _pm_cache[cache_key] = out
    return _pm_cache[cache_key]


def current_character(settings):
    key = (settings or {}).get("character") or DEFAULT_CHARACTER
    if character_path(key):          # 旧版本内置角色 / 已不存在的自定义图：回落到默认
        return key
    return DEFAULT_CHARACTER
