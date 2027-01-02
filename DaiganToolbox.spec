# -*- mode: python ; coding: utf-8 -*-
import os

# 默认打精简包（不带内置 ffmpeg，体积小）；
# 通过 python scripts/release.py --with-recorder 打包时带上精简静态 ffmpeg 和 mss。
with_recorder = os.environ.get('DAIGAN_WITH_RECORDER', '0').strip().lower() in ('1', 'true', 'yes', 'on')

binaries = []
datas = [('assets', 'assets')]
hiddenimports = ['ui.region_select', 'app.media_control', 'ui.welcome']

if with_recorder:
    ff = os.path.join('vendor', 'ffmpeg', 'ffmpeg.exe')
    if not os.path.isfile(ff):
        raise SystemExit('未找到精简编码器 vendor/ffmpeg/ffmpeg.exe，请先运行 python scripts/build_minimal_ffmpeg.py')
    binaries.append((ff, 'ffmpeg'))
    hiddenimports += ['app.recorder', 'ui.recorder_dialog', 'mss', 'mss.base', 'mss.factory', 'mss.windows',
                      'mss.windows.gdi']

# 裁剪未使用的 Qt 组件与可选依赖，减少精简包体积
excludes = [
    'numpy', 'imageio_ffmpeg', 'imageio',
    'PySide6.QtQml', 'PySide6.QtQmlCore', 'PySide6.QtQmlModels', 'PySide6.QtQmlWorkerScript',
    'PySide6.QtQuick', 'PySide6.QtQuickWidgets', 'PySide6.QtQuickControls2',
    'PySide6.QtPdf', 'PySide6.QtPdfWidgets', 'PySide6.QtVirtualKeyboard',
    'PySide6.QtWebEngineCore', 'PySide6.QtWebEngineWidgets', 'PySide6.QtWebChannel',
    'PySide6.Qt3DCore', 'PySide6.Qt3DRender', 'PySide6.QtMultimedia', 'PySide6.QtMultimediaWidgets',
]

a = Analysis(
    ['main.py'],
    pathex=[],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=excludes,
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

# PySide6 hook 会把未使用组件的原生 DLL 一并拷过来（excludes 只排 Python 模块），这里按文件名再滤一次。
# Qt6Core/Gui/Widgets 均不依赖 Qml/Quick/Pdf/VirtualKeyboard（已用 objdump 核对导入表）。
DROP_BINARIES = {
    'opengl32sw.dll',
    'qt6qml.dll', 'qt6qmlcore.dll', 'qt6qmlmeta.dll', 'qt6qmlmodels.dll', 'qt6qmlworkerscript.dll',
    'qt6quick.dll', 'qt6quickwidgets.dll', 'qt6pdf.dll', 'qt6pdfwidgets.dll', 'qt6virtualkeyboard.dll',
}
a.binaries = [b for b in a.binaries if os.path.basename(b[0]).lower() not in DROP_BINARIES]

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='DaiganToolbox',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=['assets/icon.ico'],
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=['ffmpeg.exe'],
    name='DaiganToolbox',
)
