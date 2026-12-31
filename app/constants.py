"""全局常量与默认设置。"""
import os

APP_NAME = "代肝工具箱"
APP_SLUG = "daigan-toolbox"
APP_VERSION = "1.2.1"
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
    "shot_any": "随时截图（选区后选任务文件夹）",
    "finish": "完成本次代练",
    "video_toggle": "网页视频：播放 / 暂停切换",
    "video_back": "网页视频：倒退（步长可设）",
    "video_forward": "网页视频：前进（步长可设）",
}
DEFAULT_HOTKEYS = {
    "toggle_overlay": "Ctrl+Alt+Shift+D",
    "toggle_clickthrough": "Ctrl+Alt+Shift+M",
    "next_step": "Ctrl+Alt+Enter",
    "shot_first": "Ctrl+Alt+2",
    "toggle_pause": "Ctrl+Alt+Space",
    "shot_mid": "Ctrl+Alt+3",
    "shot_last": "Ctrl+Alt+4",
    "shot_any": "Ctrl+Alt+1",
    "finish": "Ctrl+Alt+0",
    "video_toggle": "Ctrl+Alt+Shift+K",
    "video_back": "Ctrl+Alt+Shift+J",
    "video_forward": "Ctrl+Alt+Shift+L",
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
        "region_capture": True,          # 首图/过程/尾图截图时手动框选区域（False = 直接截整屏）
        "hide_overlay_on_capture": True,
        "auto_copy_merged": True,        # 合并后自动复制到剪贴板
        "merge_width": 0,                # 合并长图宽度上限（0 = 原始宽度不缩小，如 1440 / 1280）
        "merge_auto_split": True,        # 合并长图超过 merge_max_height 时自动拆成多张
        "merge_max_height": 8000,        # 单张合并图最大高度（px）
        "overtime_remind": True,         # 任务超过预计用时提醒一次（Toast + 提示音）
        "min_free_disk_gb": 5,           # 截图/开录前磁盘剩余空间低于该值告警（0 = 关闭）
        "video_seek_seconds": 10,        # 网页视频热键倒退 / 前进的步长（秒）
        "video_target_app": "",          # 网页视频会话 SourceAppUserModelId 子串过滤，空 = 自动当前会话
        "video_show_toast": True,        # 网页视频控制后弹 Toast 提示
        "video_keyboard_fallback": True, # 网页不支持拖动进度时用方向键兜底（5秒/次）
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
        "onboarded": False,               # 首次进入软件已看过功能介绍
        "overlay_opacity": 0.95,
        "remind_expire_days": 3,
    }
