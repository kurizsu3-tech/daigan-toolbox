"""主窗口：可替换背景层 + 胶囊顶栏导航 + 磨砂内容卡片 + 清新立绘侧栏。"""
from PySide6.QtCore import QEasingCurve, QPropertyAnimation, Qt
from PySide6.QtWidgets import (QGraphicsOpacityEffect, QHBoxLayout, QLabel, QMainWindow, QPushButton, QStackedWidget,
                               QToolButton, QVBoxLayout, QWidget)

from app import scheduler as S
from app.constants import APP_NAME, APP_VERSION
from . import assets, style as st
from .background import BackgroundWidget
from .settings_view import SettingsView
from .views import CalendarView, CustomersView, PlanView, TaskCenterView, TasksView
from .widgets import ChamferPanel, CharacterArt, RibbonTabs, SpeechBubble, StripedProgress, logo_pixmap

NAV = [("plan", "当日计划", "clipboard"), ("tasks", "任务管理", "tasks"), ("calendar", "日历", "calendar"),
       ("settings", "设置", "gear")]

CHAT_LINES = [
    "今天也辛苦啦，小栀为您加油！",
    "累了就喝口茶吧，身体最重要～",
    "我会一直在这里陪着您，一项项来吧！",
    "任务马上就能清完啦，加油哦！",
    "需要休息的时候，随时可以叫我～",
]


class SidePanel(ChamferPanel):
    """通透立绘卡：立绘 + 对话气泡 + 三项统计 + 进度 + 开始下一项。"""

    def __init__(self, ctrl, settings_provider=None):
        super().__init__(dark=False, cut=16)
        self.ctrl = ctrl
        self._settings_provider = settings_provider
        self._chat_seq = 0
        self._chat_text = None
        self._chat_idx = 0
        self.setFixedWidth(272)
        v = QVBoxLayout(self)
        v.setContentsMargins(16, 14, 16, 14)
        v.setSpacing(8)

        head = QHBoxLayout()
        head.setSpacing(6)
        title = QLabel("今日状态")
        title.setFont(st.font(16, True))
        head.addWidget(title)
        head.addStretch(1)
        self.style_btn = QToolButton()
        self.style_btn.setFixedSize(30, 28)
        self.style_btn.setToolTip("更换背景或立绘")
        self.style_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        assets.set_btn_icon(self.style_btn, "framed_picture", 17)
        head.addWidget(self.style_btn)
        v.addLayout(head)

        self.art = CharacterArt(ctrl)
        self.art.setMinimumHeight(210)
        self.art.interacted.connect(self._on_art_click)
        v.addWidget(self.art, 1)

        self.bubble = SpeechBubble("", caption="小助手")
        v.addWidget(self.bubble)

        self.chips = QHBoxLayout()
        self.chips.setSpacing(7)
        self.chip_labels = []
        for _ in range(3):
            lab = QLabel("0")
            lab.setAlignment(Qt.AlignmentFlag.AlignCenter)
            lab.setObjectName("chip")
            lab.setMinimumHeight(32)
            self.chips.addWidget(lab, 1)
            self.chip_labels.append(lab)
        v.addLayout(self.chips)

        caps = QHBoxLayout()
        caps.setSpacing(7)
        for text in ("待办", "进行中", "已完成"):
            c = QLabel(text)
            c.setAlignment(Qt.AlignmentFlag.AlignCenter)
            c.setObjectName("chipCap")
            caps.addWidget(c, 1)
        v.addLayout(caps)

        self.progress = StripedProgress()
        v.addWidget(self.progress)
        self.progress_cap = QLabel()
        self.progress_cap.setObjectName("muted")
        v.addWidget(self.progress_cap)

        self.next_btn = QPushButton("开始下一项")
        self.next_btn.setProperty("accent", True)
        assets.set_btn_icon(self.next_btn, "ui/play_white", 16)
        self.next_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.next_btn.setMinimumHeight(36)
        self.next_btn.clicked.connect(self.start_next)
        v.addWidget(self.next_btn)

        self.tip = QLabel()
        self.tip.setWordWrap(True)
        self.tip.setObjectName("tip")
        v.addWidget(self.tip)

        ctrl.changed.connect(self.refresh)
        ctrl.overlay_changed.connect(self.refresh)
        if ctrl.obs:
            ctrl.obs.stateChanged.connect(lambda _s: self.refresh())
        self.refresh()

    def _settings(self):
        return self._settings_provider() if self._settings_provider else self.ctrl.settings

    def _status_text(self):
        ctrl = self.ctrl
        plan = ctrl.plan()
        items = plan["items"]
        n = len(items)
        done = sum(1 for it in items if it["status"] == "done")
        if n == 0:
            text = "今天还没有任务。\n去「任务管理 → 客户表」加客户，或者加个快速任务。"
        elif done == n:
            text = "今天的任务全部完成啦！\n记得把合并图发给老板～"
        else:
            left = sum(it.get("est_minutes") or 0 for it in items if it["status"] in ("todo", "inprogress"))
            eta = ctrl.eta()
            text = f"今天完成 {done}/{n}，还剩 {n - done} 项"
            if eta and left:
                text += f"\n预计 {max(eta.values()):%H:%M} 左右全部完成。"
            else:
                text += "。"
            if ctrl.obs and ctrl.settings.get("obs_enabled") and ctrl.obs.state in ("connecting", "off"):
                text += "\nOBS 未连接，录屏暂不可用。"
        return text

    def _on_art_click(self):
        self._chat_text = CHAT_LINES[self._chat_idx % len(CHAT_LINES)]
        self._chat_idx += 1
        self._chat_seq += 1
        seq = self._chat_seq
        self.bubble.set_text(self._chat_text)
        from PySide6.QtCore import QTimer
        QTimer.singleShot(3400, lambda s=seq: self._end_chat(s))

    def _end_chat(self, seq):
        if seq != self._chat_seq:
            return
        self._chat_text = None
        self.bubble.set_text(self._status_text())

    def refresh(self, *_args):
        ctrl = self.ctrl
        s = self._settings()
        key = assets.current_character(s)
        self.art.set_motion_enabled(bool(s.get("motion_enabled", True)))
        self.art.set_character(key)
        name = next((n for k, n, *_ in assets.characters() if k == key), "小助手")
        self.bubble.caption = name[:8] or "小助手"
        self.bubble.update()

        plan = ctrl.plan()
        items = plan["items"]
        n = len(items)
        done = sum(1 for it in items if it["status"] == "done")
        inprog = sum(1 for it in items if it["status"] == "inprogress")
        todo = sum(1 for it in items if it["status"] == "todo")
        self.chip_labels[0].setText(str(todo))
        self.chip_labels[1].setText(str(inprog))
        self.chip_labels[2].setText(str(done))
        self.progress.set_motion_enabled(bool(s.get("motion_enabled", True)))
        self.progress.set_value(done / n if n else 0)
        self.progress_cap.setText(f"今日完成 {done}/{n}（{round(done * 100 / n) if n else 0}%）" if n else "今天还没有任务")
        self.next_btn.setEnabled(any(it["status"] == "todo" for it in items))
        if self._chat_text is None:
            self.bubble.set_text(self._status_text())
        exp = S.expiring_customers(ctrl.data["customers"], ctrl.today(), s["remind_expire_days"])
        if exp:
            self.tip.setText("到期提醒：" + "、".join(
                f"{c['name']}（{c['game']}）" + (f" {d}天" if d >= 0 else f" 过期{-d}天") for c, d in exp[:2]))
            self.tip.setVisible(True)
        else:
            self.tip.clear()
            self.tip.setVisible(False)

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
        self._appearance_overrides = {}
        self._page_anims = []
        self.setWindowTitle(f"{APP_NAME} v{APP_VERSION}")
        self.resize(1280, 800)
        self.setMinimumSize(1060, 680)
        self.root = BackgroundWidget(self._effective_settings())
        self.setCentralWidget(self.root)
        v = QVBoxLayout(self.root)
        v.setContentsMargins(18, 14, 18, 16)
        v.setSpacing(12)

        top = QWidget(objectName="transparentContainer")
        th = QHBoxLayout(top)
        th.setContentsMargins(2, 0, 2, 0)
        th.setSpacing(10)
        logo = QLabel()
        logo.setPixmap(logo_pixmap(36))
        logo.setFixedSize(36, 36)
        title = QLabel("代肝工具箱")
        title.setFont(st.font(19, True))
        hud = QLabel(f"DAIGAN TOOLBOX · v{APP_VERSION}")
        hud.setFont(st.font(10))
        hud.setStyleSheet(f"color: {st.MUTED.name()}; letter-spacing: 1px;")
        self.tabs = RibbonTabs(NAV)
        self.tabs.changed.connect(self.show_page)
        th.addWidget(logo)
        tcol = QVBoxLayout()
        tcol.setSpacing(1)
        tcol.addWidget(title)
        tcol.addWidget(hud)
        th.addLayout(tcol)
        th.addSpacing(16)
        th.addWidget(self.tabs)
        th.addStretch(1)

        self.overlay_btn = QToolButton()
        self.overlay_btn.setText("悬浮窗")
        self.overlay_btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.overlay_btn.setCheckable(True)
        self.overlay_btn.setFixedHeight(34)
        assets.set_btn_icon(self.overlay_btn, "desktop_computer", 17)
        self.overlay_btn.setToolTip("显示 / 隐藏悬浮窗")
        self.overlay_btn.clicked.connect(self.toggle_overlay)
        self.through_btn = QToolButton()
        self.through_btn.setText("穿透")
        self.through_btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.through_btn.setCheckable(True)
        self.through_btn.setFixedHeight(34)
        assets.set_btn_icon(self.through_btn, "computer_mouse", 17)
        self.through_btn.setToolTip("鼠标穿透：打开后鼠标直接点到游戏；穿透时悬浮窗上的「穿透」按钮仍可点击关闭")
        self.through_btn.clicked.connect(self.toggle_through)
        self.shot_btn = QToolButton()
        self.shot_btn.setText("随时截图")
        self.shot_btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.shot_btn.setFixedHeight(34)
        assets.set_btn_icon(self.shot_btn, "camera", 17)
        self.shot_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.shot_btn.clicked.connect(self.ctrl.shot_anywhere)
        th.addWidget(self.shot_btn)
        th.addWidget(self.overlay_btn)
        th.addWidget(self.through_btn)
        v.addWidget(top)

        body = QHBoxLayout()
        body.setSpacing(14)
        self.stack = QStackedWidget()
        self.plan_view = PlanView(ctrl)
        self.customers_view = CustomersView(ctrl)
        self.tasks_view = TasksView(ctrl)
        self.task_center_view = TaskCenterView(ctrl, self.tasks_view, self.customers_view)
        self.calendar_view = CalendarView(ctrl)
        self.settings_view = SettingsView(ctrl, hotkeys, obs)
        for w in (self.plan_view, self.task_center_view, self.calendar_view, self.settings_view):
            self.stack.addWidget(w)
        card = ChamferPanel(dark=False, cut=16)
        card.setObjectName("mainCard")
        cl = QVBoxLayout(card)
        cl.setContentsMargins(20, 16, 20, 16)
        cl.addWidget(self.stack)
        body.addWidget(card, 1)
        self.side = SidePanel(ctrl, settings_provider=self._effective_settings)
        self.side.style_btn.clicked.connect(self.open_appearance_settings)
        body.addWidget(self.side)
        v.addLayout(body, 1)

        self.overlay = None
        ctrl.changed.connect(self.refresh)
        ctrl.open_plan.connect(self.open_plan)
        ctrl.overlay_changed.connect(self.apply_settings)
        self.apply_settings()
        self.show_page("plan")

    def _effective_settings(self):
        s = self.ctrl.settings.copy()
        s.update(self._appearance_overrides)
        return s

    def preview_appearance(self, values):
        self._appearance_overrides.update(values or {})
        self.apply_settings()

    def clear_appearance_preview(self):
        self._appearance_overrides.clear()
        self.apply_settings()

    def open_appearance_settings(self):
        self.show_page("settings")
        self.settings_view.select_tab("appearance")

    def set_overlay(self, overlay):
        self.overlay = overlay
        overlay.clickthroughChanged.connect(lambda on: self.through_btn.setChecked(on))
        self.overlay_btn.setChecked(overlay.isVisible())

    def apply_settings(self, *_args):
        s = self._effective_settings()
        key = s.get("hotkeys", {}).get("shot_any", "")
        self.shot_btn.setToolTip(f"随时截图：手动框选后选择保存到哪个任务文件夹（{key or '可在设置里绑热键'}）")
        self.root.set_settings(s)
        self.tabs.set_motion_enabled(bool(s.get("motion_enabled", True)))
        self.side.setVisible(bool(s.get("show_art", True)))
        self.side.refresh()

    def show_page(self, key):
        inner_tab = None
        if key == "customers":
            key, inner_tab = "tasks", 1
        elif key == "tasks":
            inner_tab = 0
        cur_w = self.stack.currentWidget()
        if cur_w is self.settings_view and key != "settings" and hasattr(self.settings_view, "confirm_leave"):
            if not self.settings_view.confirm_leave():
                self.tabs.set_current("settings", emit=False)
                return
        idx = [k for k, _t, _i in NAV].index(key)
        changed = self.stack.currentIndex() != idx
        self.stack.setCurrentIndex(idx)
        if inner_tab is not None:
            self.task_center_view.tabs.setCurrentIndex(inner_tab)
        self.tabs.set_current(key, emit=False, instant=self.testAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen))
        self.tabs.update()
        self.refresh()
        w = self.stack.widget(idx)
        s = self._effective_settings()
        if (changed and s.get("motion_enabled", True) and self.isVisible()
                and not self.testAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)):
            effect = QGraphicsOpacityEffect(w)
            effect.setOpacity(0.0)
            w.setGraphicsEffect(effect)
            anim = QPropertyAnimation(effect, b"opacity", self)
            anim.setDuration(190)
            anim.setStartValue(0.0)
            anim.setEndValue(1.0)
            anim.setEasingCurve(QEasingCurve.Type.OutCubic)
            self._page_anims.append(anim)

            def cleanup(w=w, effect=effect, anim=anim):
                if w.graphicsEffect() is effect:
                    w.setGraphicsEffect(None)
                if anim in self._page_anims:
                    self._page_anims.remove(anim)
                anim.deleteLater()

            anim.finished.connect(cleanup)
            anim.start()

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
        if not self.settings_view.confirm_leave():
            e.ignore()
            return
        if self.ctrl.settings["close_to_tray"]:
            e.ignore()
            self.hide()
        else:
            super().closeEvent(e)
