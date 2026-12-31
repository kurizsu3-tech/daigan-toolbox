"""首次进入软件的功能介绍弹窗（含网页视频控制说明），设置页也可随时重看。"""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QDialog, QFrame, QHBoxLayout, QLabel, QPushButton, QScrollArea, QVBoxLayout, QWidget)

from . import assets, style as st
from .shell import exec_dialog
from .widgets import logo_pixmap


# 合并同类后的精简介绍：(图标, 标题, 描述[≤20字], 右侧热键小标签)
SECTIONS = [
    ("clipboard", "任务计划与金额", "分步做单记金额，月底自动汇总", ""),
    ("camera", "截图标注与合并", "框选可打码，拼图直接发老板", ""),
    ("video_camera", "网页视频热键", "不切窗口控制网页播放与快进", "Ctrl+Alt+Shift+K / J / L"),
    ("clapper_board", "OBS 录制与计时", "暂停联动录像，录像自动归档", ""),
    ("computer_mouse", "穿透与折叠暂停", "点穿透钮即关，收起能暂停", ""),
    ("bar_chart", "备份与回收站", "自动备份可恢复，清理可还原", ""),
]


class WelcomeDialog(QDialog):
    def __init__(self, parent=None, ctrl=None):
        super().__init__(parent)
        self.ctrl = ctrl
        self.setWindowTitle("欢迎使用代肝工具箱")
        self.setMinimumSize(560, 450)
        self.resize(600, 540)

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

        for icon_name, stitle, body, tag in SECTIONS:
            card = QFrame()
            card.setStyleSheet(
                "QFrame { background: #F4FAF6; border: 1px solid #D8EDE0; border-radius: 10px; }"
                "QLabel { background: transparent; border: none; }")
            cv = QVBoxLayout(card)
            cv.setContentsMargins(12, 8, 12, 9)
            cv.setSpacing(3)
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
            if tag:
                tl = QLabel(tag)
                tl.setStyleSheet("color: #52796A; font-size: 11px; font-weight: 600;")
                head.addWidget(tl)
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
