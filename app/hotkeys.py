"""Windows 全局热键：RegisterHotKey + 一个隐藏窗口接收 WM_HOTKEY。"""
import ctypes
import ctypes.wintypes as wt

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QWidget

user32 = ctypes.WinDLL("user32", use_last_error=True)
user32.RegisterHotKey.argtypes = [wt.HWND, ctypes.c_int, wt.UINT, wt.UINT]
user32.RegisterHotKey.restype = wt.BOOL
user32.UnregisterHotKey.argtypes = [wt.HWND, ctypes.c_int]
user32.UnregisterHotKey.restype = wt.BOOL

WM_HOTKEY = 0x0312
MOD_ALT, MOD_CONTROL, MOD_SHIFT, MOD_WIN, MOD_NOREPEAT = 0x0001, 0x0002, 0x0004, 0x0008, 0x4000
MODS = {"ctrl": MOD_CONTROL, "control": MOD_CONTROL, "alt": MOD_ALT, "shift": MOD_SHIFT, "win": MOD_WIN}

VK = {str(i): 0x30 + i for i in range(10)}
VK.update({c: 0x41 + i for i, c in enumerate("abcdefghijklmnopqrstuvwxyz")})
VK.update({f"f{i}": 0x6F + i for i in range(1, 25)})
VK.update({
    "space": 0x20, "enter": 0x0D, "return": 0x0D, "tab": 0x09, "backspace": 0x08,
    "esc": 0x1B, "escape": 0x1B, "insert": 0x2D, "delete": 0x2E, "home": 0x24, "end": 0x23,
    "pageup": 0x21, "pgup": 0x21, "pagedown": 0x22, "pgdn": 0x22,
    "left": 0x25, "up": 0x26, "right": 0x27, "down": 0x28,
    "`": 0xC0, "-": 0xBD, "=": 0xBB, "[": 0xDB, "]": 0xDD, "\\": 0xDC, ";": 0xBA,
    "'": 0xDE, ",": 0xBC, ".": 0xBE, "/": 0xBF,
})


def parse_combo(combo):
    """'Ctrl+Alt+2' -> (修饰键位, 虚拟键码)。解析失败抛 ValueError。"""
    mods, vk = 0, None
    for part in (combo or "").replace("＋", "+").split("+"):
        p = part.strip().lower()
        if not p:
            continue
        if p in MODS:
            mods |= MODS[p]
        elif p in VK:
            if vk is not None:
                raise ValueError(f"只能有一个按键：{combo}")
            vk = VK[p]
        else:
            raise ValueError(f"无法识别的按键：{part}")
    if vk is None:
        raise ValueError(f"缺少按键：{combo}")
    return mods, vk


class _HotkeyWindow(QWidget):
    triggered = Signal(str)

    def __init__(self):
        super().__init__(None, Qt.WindowType.Tool)
        self._names = {}

    def nativeEvent(self, event_type, message):
        if event_type == b"windows_generic_MSG":
            msg = wt.MSG.from_address(int(message))
            if msg.message == WM_HOTKEY:
                name = self._names.get(int(msg.wParam))
                if name:
                    self.triggered.emit(name)
        return False, 0


class HotkeyManager:
    def __init__(self):
        self._win = _HotkeyWindow()
        self._ids = {}
        self.triggered = self._win.triggered

    def register(self, mapping):
        """注册 {名字: 组合键}。返回 {名字: 失败原因}，成功的不在里面。"""
        self.unregister_all()
        errors = {}
        hwnd = int(self._win.winId())
        self._win._names = {}
        for i, (name, combo) in enumerate(mapping.items()):
            if not combo:
                continue
            try:
                mods, vk = parse_combo(combo)
            except ValueError as e:
                errors[name] = str(e)
                continue
            hid = i + 1
            if user32.RegisterHotKey(hwnd, hid, mods | MOD_NOREPEAT, vk):
                self._ids[name] = hid
                self._win._names[hid] = name
            else:
                errors[name] = "已被其他程序占用"
        return errors

    def unregister_all(self):
        if self._ids:
            hwnd = int(self._win.winId())
            for hid in self._ids.values():
                user32.UnregisterHotKey(hwnd, hid)
        self._ids = {}
        self._win._names = {}
