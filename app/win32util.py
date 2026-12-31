"""少量 Win32 调用：窗口扩展样式（置顶 / 鼠标穿透）。"""
import ctypes
import ctypes.wintypes as wt

user32 = ctypes.WinDLL("user32", use_last_error=True)

GWL_EXSTYLE = -20
WS_EX_TOPMOST = 0x00000008
WS_EX_TRANSPARENT = 0x00000020
SWP_NOSIZE, SWP_NOMOVE, SWP_NOZORDER, SWP_NOACTIVATE, SWP_FRAMECHANGED = 0x1, 0x2, 0x4, 0x10, 0x20

user32.GetWindowLongPtrW.argtypes = [wt.HWND, ctypes.c_int]
user32.GetWindowLongPtrW.restype = ctypes.c_longlong
user32.SetWindowLongPtrW.argtypes = [wt.HWND, ctypes.c_int, ctypes.c_longlong]
user32.SetWindowLongPtrW.restype = ctypes.c_longlong
HWND_TOPMOST, HWND_NOTOPMOST = -1, -2
WM_NCHITTEST = 0x0084
HTCLIENT, HTTRANSPARENT = 1, -1
user32.SetWindowPos.argtypes = [wt.HWND, wt.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wt.UINT]
user32.SetWindowPos.restype = wt.BOOL


def ex_style(hwnd):
    return user32.GetWindowLongPtrW(hwnd, GWL_EXSTYLE)


def _set_ex_style(hwnd, value):
    user32.SetWindowLongPtrW(hwnd, GWL_EXSTYLE, value)
    user32.SetWindowPos(hwnd, None, 0, 0, 0, 0,
                        SWP_NOMOVE | SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE | SWP_FRAMECHANGED)


def set_topmost(hwnd, on):
    """置顶 / 取消置顶。直接改 WS_EX_TOPMOST 在 Windows 上不管用，要走 SetWindowPos 的 z 序。"""
    user32.SetWindowPos(hwnd, HWND_TOPMOST if on else HWND_NOTOPMOST, 0, 0, 0, 0,
                        SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE)


def set_click_through(hwnd, on):
    """WS_EX_TRANSPARENT：鼠标事件直接穿到下面的窗口。"""
    ex = ex_style(hwnd)
    _set_ex_style(hwnd, (ex | WS_EX_TRANSPARENT) if on else (ex & ~WS_EX_TRANSPARENT))


class _SHFILEOPSTRUCTW(ctypes.Structure):
    _fields_ = [("hwnd", wt.HWND), ("wFunc", wt.UINT), ("pFrom", wt.LPCWSTR), ("pTo", wt.LPCWSTR),
                ("fFlags", wt.USHORT), ("fAnyOperationsAborted", wt.BOOL),
                ("hNameMappings", wt.LPVOID), ("lpszProgressTitle", wt.LPCWSTR)]


FO_DELETE = 3
FOF_ALLOWUNDO, FOF_NOCONFIRMATION, FOF_SILENT, FOF_NOERRORUI = 0x40, 0x10, 0x4, 0x400


def move_to_recycle_bin(path):
    """把文件或文件夹移入 Windows 回收站（可还原），成功且已不存在原路径返回 True。调用方需先确认路径安全。"""
    import os
    if not path or not os.path.exists(path):
        return False
    src = os.path.normpath(os.path.abspath(path))
    buf = src + "\x00\x00"
    op = _SHFILEOPSTRUCTW(None, FO_DELETE, buf, None,
                          FOF_ALLOWUNDO | FOF_NOCONFIRMATION | FOF_SILENT | FOF_NOERRORUI,
                          False, None, None)
    try:
        shell32 = ctypes.WinDLL("shell32", use_last_error=True)
        shell32.SHFileOperationW.argtypes = [ctypes.POINTER(_SHFILEOPSTRUCTW)]
        shell32.SHFileOperationW.restype = wt.INT
        res = shell32.SHFileOperationW(ctypes.byref(op))
        return res == 0 and not op.fAnyOperationsAborted and not os.path.exists(src)
    except Exception:
        return False
