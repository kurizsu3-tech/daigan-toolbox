"""全局常量与默认设置。"""
import os

APP_NAME = "代肝工具箱"
APP_SLUG = "daigan-toolbox"
APP_VERSION = "1.1.0"
DATA_DIR = os.path.join(os.environ.get("APPDATA") or os.path.expanduser("~"), APP_NAME)
DATA_FILE = os.path.join(DATA_DIR, "data.json")

DEFAULT_ROOT = os.path.join(os.path.expanduser("~"), "Pictures", "代肝截图")

KIND_FIRST, KIND_MID, KIND_LAST = "首图", "过程", "尾图"

STEP_LOGIN, STEP_FIRST, STEP_WORK, STEP_LAST, STEP_DONE = 1, 2, 3, 4, 5

HOTKEY_LABELS = {
    "toggle_overlay": "显示/隐藏悬浮窗",
    "toggle_clickthrough": "悬浮窗鼠标穿透 开/关",
    "next_step": "下一步（上号 → 首图 → 代练中 → 尾图 → 完成）",
    "shot_first": "截首图",
    "toggle_pause": "暂停/继续计时",
    "shot_mid": "过程截图",
    "shot_last": "截尾图",
    "finish": "完成本次代练",
}
DEFAULT_HOTKEYS = {
    "toggle_overlay": "Ctrl+Alt+Shift+D",
    "toggle_clickthrough": "Ctrl+Alt+Shift+M",
    "next_step": "Ctrl+Alt+Enter",
    "shot_first": "Ctrl+Alt+2",
    "toggle_pause": "Ctrl+Alt+Space",
    "shot_mid": "Ctrl+Alt+3",
    "shot_last": "Ctrl+Alt+4",
    "finish": "Ctrl+Alt+0",
}
# 旧版本用过的默认热键（这台机器上被别的软件占着）。存的还是旧默认 = 用户没改过，升级时自动换成新默认。
LEGACY_HOTKEYS = {
    "toggle_overlay": ("Ctrl+Alt+D",),
    "toggle_clickthrough": ("Ctrl+Alt+P", "Ctrl+Alt+Shift+P"),
}


def default_settings():
    return {
        "root_path": DEFAULT_ROOT,
        "capture_screen": "cursor",      # 'cursor' = 鼠标所在屏幕；否则为屏幕序号（int）
        "hide_overlay_on_capture": True,
        "auto_copy_merged": True,        # 合并后自动复制到剪贴板
        "click_through": False,          # 悬浮窗鼠标穿透（只能用热键/托盘切回来）
        "show_art": True,                # 主窗口显示立绘侧栏
        "character": "",                 # 侧栏 / 悬浮窗头像用的角色：内置角色 key，或自定义图片路径；空 = 默认
        "bg_preset": "meadow",           # 主窗口背景预设：meadow / mist / plain
        "bg_image": "",                  # 自定义背景图片路径；非空时优先于 bg_preset
        "bg_dim": 30,                    # 背景浅色遮罩百分比（0~60）
        "bg_blur": 8,                    # 背景模糊半径（0~20）
        "motion_enabled": True,          # 界面与立绘动效总开关
        "obs_enabled": True,
        "obs_host": "127.0.0.1",
        "obs_port": 4455,
        "obs_password": "",
        "obs_folder": "",
        "obs_auto_record": False,       # 进入"代练中"时自动开始 OBS 录制
        "obs_auto_stop": True,          # 完成时自动停止由本工具启动的录制
        "hotkeys": dict(DEFAULT_HOTKEYS),
        "autostart": False,
        "close_to_tray": True,
        "overlay_opacity": 0.95,
        "remind_expire_days": 3,
    }
