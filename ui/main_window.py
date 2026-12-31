"""主窗口：顶部 Logo + 直角标签页 + 切角白面板（页面区）+ 右侧炭黑立绘侧栏。"""
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QHBoxLayout, QLabel, QMainWindow, QPushButton, QStackedWidget, QToolButton, QVBoxLayout,
                               QWidget)

from app import scheduler as S
from app import timefmt
from app.constants import APP_NAME, APP_VERSION
from . import assets, style as st
from .settings_view import SettingsView
from .views import CalendarView, CustomersView, PlanView, TasksView
from .widgets import CharacterArt, ChamferPanel, OutlineText, RibbonTabs, SpeechBubble, StripedProgress, logo_pixmap

NAV = [("plan", "当日计划", "clipboard"), ("customers", "总表", "card_index"), ("calendar", "日历", "calendar"),
       ("tasks", "任务表", "scroll"), ("settings", "设置", "gear")]


class SidePanel(ChamferPanel):
    """炭黑面板：标题 + 角色立绘 + 状态框 + 三个数字 + 进度 + 开始下一项。"""

    def __init__(self, ctrl):
        super().__init__(dark=True, cut=16)
        self.ctrl = ctrl
        self.setFixedWidth(248)
        v = QVBoxLayout(self)
        v.setContentsMargins(14, 14, 30, 14)
        v.setSpacing(8)
        head = QHBoxLayout()
        head.setSpacing(8)
        title = QLabel("今日状态")
        title.setFont(st.font(17, display=True))
        title.setStyleSheet("color: #FFFFFF;")
        hud = QLabel("[ STATUS ]")
        hud.setFont(st.hud_font(10))
        hud.setStyleSheet(f"color: {st.ACCENT.name()};")
        head.addWidget(title)
        head.addStretch(1)
        head.addWidget(hud)
        v.addLayout(head)
        self.art = CharacterArt(ctrl)
        self.art.setFixedHeight(250)
        v.addWidget(self.art)
        self.bubble = SpeechBubble("")
        v.addWidget(self.bubble)
        # 三个小统计：白底数字 + 灰字说明
        self.chips = QHBoxLayout()
        self.chips.setSpacing(6)
        self.chip_labels = []
        for _ in range(3):
            lab = QLabel("0")
            lab.setAlignment(Qt.AlignmentFlag.AlignCenter)
            lab.setObjectName("chip")
            self.chips.addWidget(lab, 1)
            self.chip_labels.append(lab)
        v.addLayout(self.chips)
        caps = QHBoxLayout()
        caps.setSpacing(6)
        for text in ("待办", "进行中", "已完成"):
            c = QLabel(text)
            c.setAlignment(Qt.AlignmentFlag.AlignCenter)
            c.setObjectName("chipCap")
            caps.addWidget(c, 1)
        v.addLayout(caps)
        self.progress = StripedProgress()
        v.addWidget(self.progress)
        self.progress_cap = QLabel()
        self.progress_cap.setObjectName("onDarkMuted")
        v.addWidget(self.progress_cap)
        self.next_btn = QPushButton("开始下一项")
        self.next_btn.setProperty("yellow", True)
        assets.set_btn_icon(self.next_btn, "play_button", 18)
        self.next_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.next_btn.clicked.connect(self.start_next)
        v.addWidget(self.next_btn)
        self.tip = QLabel()
        self.tip.setWordWrap(True)
        self.tip.setObjectName("tip")
        v.addWidget(self.tip)
        v.addStretch(1)
        # 底部装饰：空心大号日期数字
        self.day_text = OutlineText("", color=QColor(255, 255, 255, 70), size=58)
        self.day_text.setFixedHeight(56)
        v.addWidget(self.day_text)
        ctrl.changed.connect(self.refresh)
        ctrl.overlay_changed.connect(self.refresh)
        if ctrl.obs:
            ctrl.obs.stateChanged.connect(lambda _s: self.refresh())
        self.refresh()

    def refresh(self):
        ctrl = self.ctrl
        self.art.set_character(assets.current_character(ctrl.settings))
        self.day_text.set_text(f"{ctrl.today():%d}")
        plan = ctrl.plan()
        items = plan["items"]
        n = len(items)
        done = sum(1 for it in items if it["status"] == "done")
        inprog = sum(1 for it in items if it["status"] == "inprogress")
        todo = n - done - inprog - sum(1 for it in items if it["status"] == "skip")
        self.chip_labels[0].setText(str(todo))
        self.chip_labels[1].setText(str(inprog))
        self.chip_labels[2].setText(str(done))
        if n == 0:
            text = "今天还没有任务。\n去「总表」加客户，或者加个临时任务。"
        elif done == n:
            text = "今天的任务全部完成。\n记得把合并图发给老板。"
        else:
            left = sum(it.get("est_minutes") or 0 for it in items if it["status"] in ("todo", "inprogress"))
            eta = ctrl.eta()
            text = f"今天 {done}/{n}，还有 {n - done} 项"
            if eta and left:
                text += f"，按预计用时 {max(eta.values()):%H:%M} 左右全部完成。"
            else:
                text += "。"
            if ctrl.obs and ctrl.settings["obs_enabled"] and ctrl.obs.state in ("connecting", "off"):
                text += "\nOBS 还没连上，录屏暂时用不了。"
        self.bubble.set_text(text)
        self.progress.set_value(done / n if n else 0)
        self.progress_cap.setText(f"今日完成 {done}/{n}" if n else "今天还没有任务")
        self.next_btn.setEnabled(any(it["status"] == "todo" for it in items))
        exp = S.expiring_customers(ctrl.data["customers"], ctrl.today(), ctrl.settings["remind_expire_days"])
        if exp:
            self.tip.setText("到期提醒：" + "、".join(
                f"{c['name']}（{c['game']}）" + (f"还有 {d} 天" if d >= 0 else f"已过期 {-d} 天") for c, d in exp[:3]))
        else:
            self.tip.setText("")

    def start_next(self):
        plan = self.ctrl.plan()
        for it in plan["items"]:
            if it["status"] == "todo":
                self.ctrl.start_task(self.ctrl.today(), it["id"])
                return


class MainWindow(QMainWindow):
    def __init__(self, ctrl, hotkeys, obs):
        super().__init__()
        self.ctrl = ctrl
        self.setWindowTitle(f"{APP_NAME} v{APP_VERSION}")
        self.resize(1240, 780)
        self.setMinimumSize(1000, 620)
        root = QWidget(objectName="root")
        self.setCentralWidget(root)
        v = QVBoxLayout(root)
        v.setContentsMargins(14, 10, 14, 14)
        v.setSpacing(10)

        top = QWidget()
        th = QHBoxLayout(top)
        th.setContentsMargins(0, 0, 0, 0)
        th.setSpacing(12)
        logo = QLabel()
        logo.setPixmap(logo_pixmap(38))
        title = QLabel("代肝工具箱")
        title.setFont(st.font(22, display=True))
        hud = QLabel(f"[ DAIGAN TOOLBOX · v{APP_VERSION} ]")
        hud.setFont(st.hud_font(10))
        hud.setStyleSheet(f"color: {st.MUTED.name()};")
        self.tabs = RibbonTabs(NAV)
        self.tabs.changed.connect(self.show_page)
        th.addWidget(logo)
        tcol = QVBoxLayout()
        tcol.setSpacing(0)
        tcol.addWidget(title)
        tcol.addWidget(hud)
        th.addLayout(tcol)
        th.addSpacing(10)
        th.addWidget(self.tabs)
        th.addStretch(1)
        self.overlay_btn = QToolButton()
        self.overlay_btn.setText("悬浮窗")
        self.overlay_btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.overlay_btn.setCheckable(True)
        assets.set_btn_icon(self.overlay_btn, "desktop_computer", 18)
        self.overlay_btn.setToolTip("显示 / 隐藏悬浮窗")
        self.overlay_btn.clicked.connect(self.toggle_overlay)
        self.through_btn = QToolButton()
        self.through_btn.setText("鼠标穿透")
        self.through_btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.through_btn.setCheckable(True)
        assets.set_btn_icon(self.through_btn, "computer_mouse", 18)
        self.through_btn.setToolTip("打开后点不到悬浮窗，鼠标直接点到游戏；再点一次关闭")
        self.through_btn.clicked.connect(self.toggle_through)
        th.addWidget(self.overlay_btn)
        th.addWidget(self.through_btn)
        v.addWidget(top)

        body = QHBoxLayout()
        body.setSpacing(12)
        self.stack = QStackedWidget()
        self.plan_view = PlanView(ctrl)
        self.customers_view = CustomersView(ctrl)
        self.calendar_view = CalendarView(ctrl)
        self.tasks_view = TasksView(ctrl)
        self.settings_view = SettingsView(ctrl, hotkeys, obs)
        for w in (self.plan_view, self.customers_view, self.calendar_view, self.tasks_view, self.settings_view):
            self.stack.addWidget(w)
        card = ChamferPanel(dark=False, cut=18)
        cl = QVBoxLayout(card)
        cl.setContentsMargins(14, 14, 34, 14)
        cl.addWidget(self.stack)
        body.addWidget(card, 1)
        self.side = SidePanel(ctrl)
        body.addWidget(self.side)
        v.addLayout(body, 1)

        self.overlay = None
        ctrl.changed.connect(self.refresh)
        ctrl.open_plan.connect(self.open_plan)
        ctrl.overlay_changed.connect(self.apply_settings)
        self.apply_settings()
        self.show_page("plan")

    def set_overlay(self, overlay):
        self.overlay = overlay
        overlay.clickthroughChanged.connect(lambda on: self.through_btn.setChecked(on))
        self.overlay_btn.setChecked(overlay.isVisible())

    def apply_settings(self):
        self.side.setVisible(bool(self.ctrl.settings.get("show_art", True)))
        self.side.refresh()

    def show_page(self, key):
        self.stack.setCurrentIndex([k for k, _t, _i in NAV].index(key))
        self.tabs.set_current(key, emit=False)
        self.tabs.update()
        self.refresh()

    def open_plan(self, d):
        self.plan_view.set_date(d)
        self.show_page("plan")

    def refresh(self):
        w = self.stack.currentWidget()
        if hasattr(w, "refresh"):
            w.refresh()

    def toggle_overlay(self):
        if self.overlay:
            self.overlay.setVisible(not self.overlay.isVisible())
            self.overlay_btn.setChecked(self.overlay.isVisible())

    def toggle_through(self):
        if self.overlay:
            self.overlay.set_click_through(self.through_btn.isChecked())

    def show_normal(self):
        self.show()
        self.raise_()
        self.activateWindow()

    def showEvent(self, e):
        super().showEvent(e)
        if self.overlay:
            self.overlay_btn.setChecked(self.overlay.isVisible())

    def closeEvent(self, e):
        if self.ctrl.settings["close_to_tray"]:
            e.ignore()
            self.hide()
        else:
            super().closeEvent(e)
