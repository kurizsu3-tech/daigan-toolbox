"""首次进入软件的功能介绍弹窗（含网页视频控制说明），设置页也可随时重看。"""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QDialog, QFrame, QHBoxLayout, QLabel, QPushButton, QScrollArea, QVBoxLayout, QWidget)

from . import assets, style as st
from .shell import exec_dialog
from .widgets import logo_pixmap


SECTIONS = [
    ("clipboard", "悬浮窗逐步任务流",
     "在列表双击任务开始，按「上号 → 首图 → 代练中 → 尾图 → 完成」一步步走，悬浮窗底部的大按钮永远是当前这一步的主操作。"
     "代练中开始计时，点暂停时计时与 OBS 录制会一起暂停。"),
    ("camera", "手动框选截图与直接标注",
     "截首图 / 过程 / 尾图默认先弹出全屏框选层（支持跨屏拖拽、放大镜、一键当前屏整图）。框好后可在选区里直接画方框、箭头、文字或打马赛克"
     "（快捷键 1~5 切工具、Z 撤销、Esc 退回框选），确认后连标注一起保存。设置里可关闭手动框选恢复直接截整屏。"),
    ("camera_with_flash", "随时截图 + 合并长图发老板",
     "按 Ctrl+Alt+1 或点「随时截图」按钮，任何时候都能框选一张，预览后选择存进哪个任务文件夹（或任意自选文件夹）。"
     "首图 / 尾图可一键合并成竖向长图并复制剪贴板，支持设置合并宽度、超长自动拆成多张一起粘贴发送，减少聊天软件压糊。"),
    ("video_camera", "网页视频全局热键控制（重点功能）",
     "打游戏或做别的事时，不用切回浏览器就能控制网页里播放的视频：播放/暂停切换（Ctrl+Alt+Shift+K）、倒退（Ctrl+Alt+Shift+J）、"
     "前进（Ctrl+Alt+Shift+L），默认每次 10 秒。底层走 Windows 系统媒体控制接口（GSMTC），不切换前台窗口、不抢游戏焦点。\n"
     "使用前提：先在浏览器里把网页视频播放一下让系统接管媒体。到「设置 → 截图与录屏 → 网页视频全局控制」可改步长秒数、"
     "指定只控制哪个浏览器、开关提示条，以及「不支持拖进度时用方向键兜底」。这组热键可在「热键」分页修改。"),
    ("computer_mouse", "鼠标穿透与收起状态条",
     "鼠标穿透开启后，鼠标直接点到悬浮窗下面的游戏；穿透期间依然可以直接点击悬浮窗右上角的「穿透」按钮关闭穿透（热键也能关）。"
     "收起悬浮窗后仍保留当前任务已用时间和录制状态：此时点击计时区域可暂停 / 继续计时，点击录制区域可暂停 / 继续录制（穿透模式下不拦截鼠标，全部点到游戏）。"
     "右上角托盘右键菜单保持简洁，只有显示主界面、显示/隐藏悬浮窗和退出。"),
    ("clapper_board", "OBS 录制联动",
     "通过 OBS 自带的 WebSocket 控制录制（工具 → WebSocket 服务器设置，端口默认 4455）。支持暂停联动、自动开录 / 完成自动停录，"
     "停止后录像自动移入当前任务文件夹（和截图放一起），断线重连会校准录制时长并补归档断线期间的录像。"),
    ("bar_chart", "金额统计、计划复用与数据安全",
     "任务可填本单金额（元），任务表按月汇总金额合计与已完成金额、导出 CSV；可把其它日期未完成的计划复制过来、一键「再来一单」。"
     "每次启动自动备份数据快照，设置页支持「从备份恢复…」；删除任务或清理旧截图默认移入 Windows 回收站，误删可还原。"),
]


class WelcomeDialog(QDialog):
    def __init__(self, parent=None, ctrl=None):
        super().__init__(parent)
        self.ctrl = ctrl
        self.setWindowTitle("欢迎使用代肝工具箱")
        self.setMinimumSize(660, 560)
        self.resize(700, 640)

        v = QVBoxLayout(self)
        v.setContentsMargins(20, 16, 20, 16)
        v.setSpacing(12)

        top = QHBoxLayout()
        logo = QLabel()
        logo.setPixmap(logo_pixmap(46))
        logo.setFixedSize(46, 46)
        tcol = QVBoxLayout()
        title = QLabel("欢迎使用代肝工具箱")
        title.setFont(st.font(20, True))
        sub = QLabel("纯本地运行，不上传数据 · 帮你把每个代肝任务的上号、截图、计时、录屏和交付串起来")
        sub.setObjectName("muted")
        tcol.addWidget(title)
        tcol.addWidget(sub)
        top.addWidget(logo)
        top.addLayout(tcol, 1)
        v.addLayout(top)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        inner = QWidget(objectName="transparentContainer")
        lay = QVBoxLayout(inner)
        lay.setContentsMargins(0, 0, 6, 0)
        lay.setSpacing(8)

        for icon_name, stitle, body in SECTIONS:
            card = QFrame()
            card.setStyleSheet(
                "QFrame { background: #F4FAF6; border: 1px solid #D8EDE0; border-radius: 10px; }"
                "QLabel { background: transparent; border: none; }")
            cv = QVBoxLayout(card)
            cv.setContentsMargins(12, 9, 12, 10)
            cv.setSpacing(4)
            head = QHBoxLayout()
            ic = QLabel()
            ic.setPixmap(assets.pixmap(icon_name, 20))
            ic.setFixedSize(22, 20)
            tt = QLabel(stitle)
            tt.setFont(st.font(13, True))
            tt.setStyleSheet("color: #257456; font-weight: 700;")
            head.addWidget(ic)
            head.addWidget(tt)
            head.addStretch(1)
            cv.addLayout(head)
            bl = QLabel(body)
            bl.setWordWrap(True)
            bl.setTextFormat(Qt.TextFormat.PlainText)
            bl.setStyleSheet("color: #24332B; font-size: 12px;")
            cv.addWidget(bl)
            lay.addWidget(card)
        lay.addStretch(1)
        scroll.setWidget(inner)
        v.addWidget(scroll, 1)

        bottom = QHBoxLayout()
        hint = QLabel("之后可在「设置 → 通用与数据 → 查看软件功能介绍」随时重看本页")
        hint.setObjectName("muted")
        hint.setWordWrap(True)
        start = QPushButton("开始使用")
        start.setProperty("accent", True)
        start.setDefault(True)
        start.setMinimumWidth(120)
        start.setFixedHeight(36)
        start.setCursor(Qt.CursorShape.PointingHandCursor)
        start.clicked.connect(self.accept)
        bottom.addWidget(hint, 1)
        bottom.addWidget(start)
        v.addLayout(bottom)


def maybe_show_first_welcome(ctrl, parent=None, exec_fn=None):
    """首次启动弹出功能介绍并把 onboarded 标记为 True。返回是否弹出了介绍。"""
    if ctrl.settings.get("onboarded", False):
        return False
    ctrl.store.set_settings({"onboarded": True})
    dlg = WelcomeDialog(parent, ctrl)
    fn = exec_fn or exec_dialog
    fn(dlg)
    return True
