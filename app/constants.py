"""全局常量与默认设置。"""
import os

APP_NAME = "代肝工具箱"
APP_SLUG = "daigan-toolbox"
APP_VERSION = "1.3.0"
DATA_DIR = os.path.join(os.environ.get("APPDATA") or os.path.expanduser("~"), APP_NAME)
DATA_FILE = os.path.join(DATA_DIR, "data.json")

DEFAULT_ROOT = os.path.join(os.path.expanduser("~"), "Pictures", "代肝截图")

KIND_FIRST, KIND_MID, KIND_LAST = "首图", "过程", "尾图"

STEP_LOGIN, STEP_FIRST, STEP_WORK, STEP_LAST, STEP_DONE = 1, 2, 3, 4, 5

WORK_MODE_CAPTURE = "capture"       # 截图录屏模式：上号 → 截图首图 → 代练中（截图/录屏）→ 截图尾图 → 完成
WORK_MODE_PURE = "pure"             # 不截图录屏模式：上号 → 代练中（无截图/录屏步骤，保留随时截图）→ 完成
WORK_MODE_LABELS = {
    WORK_MODE_CAPTURE: "截图录屏模式",
    WORK_MODE_PURE: "不截图录屏模式",
}

HOTKEY_LABELS = {
    "toggle_overlay": "显示/隐藏悬浮窗",
    "toggle_clickthrough": "悬浮窗鼠标穿透 开/关",
    "next_step": "下一步（截图录屏：上号→首图→代练→尾图；不截图录屏：上号→代练→完成）",
    "toggle_record": "开始 / 停止录屏（按当前录屏引擎）",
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
    # 游戏中高频操作：Alt + 单键，左手拇指 + 一指即可，避开 Alt+Enter（全屏）和 Alt+Space（系统菜单）
    "next_step": "Alt+Q",             # 推进上号 / 首图 / 计时 / 尾图
    "toggle_pause": "Alt+S",          # S = Stop，紧急暂停 / 继续
    "shot_first": "Alt+1",            # 首图 → 过程 → 尾图按数字顺序排
    "shot_mid": "Alt+2",
    "shot_last": "Alt+3",
    "shot_any": "Alt+4",              # 随时截图
    "toggle_clickthrough": "Alt+M",   # M = Mouse，穿透开 / 关必须随时能按回
    "toggle_overlay": "Alt+H",          # H = Hide，老板键式快速显隐（可逆操作一律两键）
    "toggle_record": "Alt+R",           # R = Record，录屏开 / 关（不截图录屏模式下不生效）
    # 唯一不可轻易撤销的操作保留三键，防误触直接结算
    "finish": "Ctrl+Alt+Enter",
    # 后台视频：J / K / L 相邻一排，倒退 / 暂停 / 快进右手位置固定
    "video_back": "Alt+J",
    "video_toggle": "Alt+K",
    "video_forward": "Alt+L",
}
# 历史版本默认热键：存储值仍等于旧默认时自动升级；用户自己改过的组合不在列表里，保持不变。
LEGACY_HOTKEYS = {
    "toggle_overlay": ("Ctrl+Alt+Shift+D", "Ctrl+Alt+D"),
    "toggle_record": (),
    "toggle_clickthrough": ("Ctrl+Alt+Shift+M", "Ctrl+Alt+P", "Ctrl+Alt+Shift+P"),
    "next_step": ("Ctrl+Alt+Enter",),
    "shot_first": ("Ctrl+Alt+2",),
    "toggle_pause": ("Ctrl+Alt+Space",),
    "shot_mid": ("Ctrl+Alt+3",),
    "shot_last": ("Ctrl+Alt+4",),
    "shot_any": ("Ctrl+Alt+1",),
    "finish": ("Ctrl+Alt+0",),
    "video_toggle": ("Ctrl+Alt+Shift+K",),
    "video_back": ("Ctrl+Alt+Shift+J",),
    "video_forward": ("Ctrl+Alt+Shift+L",),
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
        "work_mode": WORK_MODE_CAPTURE,     # capture=截图录屏模式；pure=不截图录屏模式
        "record_backend": "obs",            # obs / builtin（内置录屏）
        "recorder_source": "monitor",       # region / window / game / monitor
        "recorder_quality": "1080p",        # original / 2k / 1080p / 720p / 540p
        "recorder_encoder": "libx264",      # libx264 / h264_mf / h264_nvenc / mpeg4
        "recorder_fps": 30,
        "recorder_monitor_index": 0,        # 0 = 鼠标所在显示器，1..N = 第 N 台
        "recorder_region": None,            # [x, y, w, h] 物理像素，框选后保存
        "recorder_region_ask": False,       # 每次开录都重新框选区域
        "recorder_target_hwnd": 0,          # 选择窗口：句柄 + 标题（句柄失效时按标题/进程找回）
        "recorder_target_title": "",
        "recorder_target_exe": "",
        "recorder_game_hwnd": 0,            # 选择游戏：记住进程名，游戏重启后也能自动匹配
        "recorder_game_title": "",
        "recorder_game_exe": "",
        "recorder_hide_overlay": False,     # 内置录制时把悬浮窗设为透明（不摄入画面）
        "recorder_auto_record": False,      # 内置录屏：进入代练中时自动开录
        "recorder_ffmpeg_path": "",         # 可选：自定义 ffmpeg.exe 路径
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
