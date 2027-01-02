"""悬浮窗：常驻屏幕上方的竖向小面板。列表模式显示当日计划，点"开始"后切到单任务模式。
主操作按钮永远在最下方；弹对话框 / 菜单时临时取消置顶，避免挡住它们。"""
import ctypes.wintypes as wintypes
import datetime as dt
from contextlib import contextmanager

from PySide6.QtCore import QPoint, QSize, QRect, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import (QColor, QCursor, QGuiApplication, QLinearGradient, QPainter, QPainterPath, QPen)
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMenu,
                               QPushButton, QStackedWidget, QToolButton, QVBoxLayout, QWidget, QSizePolicy)

from app import capture, timefmt, win32util
from app.constants import (HOTKEY_LABELS, KIND_FIRST, KIND_LAST, KIND_MID, STEP_DONE, STEP_FIRST, STEP_LAST,
                           STEP_LOGIN, STEP_WORK, WORK_MODE_CAPTURE, WORK_MODE_LABELS, WORK_MODE_PURE)
from . import assets, style as st
from .dialogs import ItemDialog, TempTaskDialog, ask_label, ask_minutes
from .plan_list import ROW_H, PlanList
from .record_bar import RecordBar
from .shell import ask_yes, exec_menu, set_overlay
from .widgets import StripedProgress, Toast

WIDTH = 360
MAX_ROWS = 8
WEEKDAYS = ["一", "二", "三", "四", "五", "六", "日"]


def _hint(ctrl, action):
    key = ctrl.settings["hotkeys"].get(action)
    return f"{HOTKEY_LABELS[action]}（{key}）" if key else HOTKEY_LABELS[action]


def _secondary(btn, icon_name=None):
    btn.setProperty("flat", False)
    if icon_name:
        assets.set_btn_icon(btn, icon_name, 16)
    btn.setCursor(Qt.CursorShape.PointingHandCursor)
    return btn


def _flat(btn, icon_name=None):
    btn.setProperty("flat", True)
    if icon_name:
        assets.set_btn_icon(btn, icon_name, 16)
    btn.setCursor(Qt.CursorShape.PointingHandCursor)
    return btn


class DragHeader(QFrame):
    """悬浮窗顶栏：浅薄荷圆角顶栏，按住空白处可拖动窗口。"""

    def __init__(self, overlay):
        super().__init__()
        self._overlay = overlay
        self._start = None
        self.setFixedHeight(42)
        self.setLayout(QHBoxLayout(self))
        self.layout().setContentsMargins(12, 4, 10, 4)
        self.layout().setSpacing(6)

    def mousePressEvent(self, e):
        self._start = (e.globalPosition().toPoint(), self._overlay.pos())

    def mouseMoveEvent(self, e):
        if self._start:
            self._overlay.move(self._start[1] + e.globalPosition().toPoint() - self._start[0])

    def mouseReleaseEvent(self, e):
        self._start = None
        self._overlay.save_position()

    def mouseDoubleClickEvent(self, e):
        self._start = None
        self._overlay.toggle_collapse()

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        r = QRectF(1, 1, w - 2, h - 2)
        path = QPainterPath()
        path.addRoundedRect(QRectF(r.x(), r.y(), r.width(), r.height() + 14), 13, 13)
        grad = QLinearGradient(0, 0, 0, h)
        grad.setColorAt(0, QColor("#E5F3EB"))
        grad.setColorAt(1, QColor("#F2FAF5"))
        p.fillPath(path, grad)
        p.end()


class _ClickBox(QWidget):
    clicked = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("clickPill")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setStyleSheet("#clickPill { background: transparent; border-radius: 7px; }"
                           "#clickPill:hover { background: rgba(67, 165, 125, 32); }")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedHeight(28)
        self.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()


class StepRow(QWidget):
    def __init__(self, n, label, icon, buttons):
        super().__init__()
        self.n = n
        h = QHBoxLayout(self)
        h.setContentsMargins(2, 2, 2, 2)
        h.setSpacing(8)
        self.badge = QLabel(str(n))
        self.badge.setFixedSize(24, 24)
        self.badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.badge.setFont(st.font(12, True))
        self.icon = QLabel()
        self.icon.setPixmap(assets.pixmap(icon, 18))
        self.label = QLabel(label)
        h.addWidget(self.badge)
        h.addWidget(self.icon)
        h.addWidget(self.label)
        h.addStretch(1)
        self.buttons = []
        for text, ic, cb in buttons:
            b = _secondary(QPushButton(text), ic)
            b.setFixedHeight(28)
            b.clicked.connect(cb)
            h.addWidget(b)
            self.buttons.append(b)

    def set_state(self, current, badge_text=None, force_hide_buttons=False, step_num=None):
        n_eff = step_num if step_num is not None else self.n
        done, active = n_eff < current, n_eff == current
        # 首图/尾图：当前步、已经过的步（可以补截）、以及代练中时可以直接截尾图；完成后全部收起
        show_buttons = (not force_hide_buttons and current != STEP_DONE and (
            active or (self.n in (STEP_FIRST, STEP_LAST)
                       and (done or (self.n == STEP_LAST and current == STEP_WORK)))))
        if active:
            self.badge.setStyleSheet(f"background: {st.ACCENT.name()}; color: #FFFFFF; border: 1px solid transparent; border-radius: 12px;")
        elif done:
            self.badge.setStyleSheet(f"background: {st.ACCENT_LT.name()}; color: {st.ACCENT_DK.name()}; border: 1px solid transparent; border-radius: 12px;")
        else:
            self.badge.setStyleSheet(f"background: #FFFFFF; color: {st.MUTED.name()}; border: 1px solid {st.LINE.name()}; border-radius: 12px;")
        self.badge.setText("√" if done else (badge_text or str(n_eff)))
        color = st.INK.name() if active else (st.DIM.name() if done else st.MUTED.name())
        self.label.setStyleSheet(f"color: {color}; font-weight: {'700' if active else 'normal'}; font-size: {'14px' if active else '13px'};")
        for b in self.buttons:
            b.setVisible(show_buttons)


class TaskPage(QWidget):
    def __init__(self, ctrl, overlay):
        super().__init__()
        self.ctrl = ctrl
        self.overlay = overlay
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(6)

        # ---- 标题 ----
        trow = QHBoxLayout()
        trow.setSpacing(10)
        self.icon_lab = QLabel()
        self.title = QLabel()
        self.title.setFont(st.font(16, True))
        self.title.setToolTip("右键可以修改这项任务的属性")
        col = QVBoxLayout()
        col.setSpacing(0)
        col.addWidget(self.title)
        self.sub = QLabel()
        self.sub.setObjectName("muted")
        self.sub.setStyleSheet(f"color: {st.MUTED.name()}; font-size: 11px;")
        col.addWidget(self.sub)
        trow.addWidget(self.icon_lab)
        trow.addLayout(col, 1)
        v.addLayout(trow)

        # ---- 步骤 ----
        self.steps = [
            StepRow(1, "上号", "laptop", []),
            StepRow(2, "截图首图", "camera", [("截首图", "camera", lambda: ctrl.take_shot(KIND_FIRST)),
                                            ("", "label", lambda: self.labeled_shot(KIND_FIRST))]),
            StepRow(3, "代练中", "stopwatch", []),
            StepRow(4, "截图尾图", "camera_with_flash", [("截尾图", "camera_with_flash", lambda: ctrl.take_shot(KIND_LAST)),
                                                      ("", "label", lambda: self.labeled_shot(KIND_LAST))]),
        ]
        for row in self.steps:
            for b in row.buttons:
                if not b.text():
                    b.setToolTip("带标签截一张（活动页面 / 探索度 / 贵重道具…）")
                    b.setFixedWidth(34)
            v.addWidget(row)

        # ---- 代练中区域 ----
        self.work = QWidget()
        w = QVBoxLayout(self.work)
        w.setContentsMargins(2, 0, 2, 0)
        w.setSpacing(6)
        trow = QHBoxLayout()
        trow.setSpacing(10)
        self.timer = QLabel("00:00")
        self.timer.setFont(st.hud_font(34))
        self.run_state = QLabel()
        self.run_state.setStyleSheet(f"color: {st.MUTED.name()}; font-size: 11px;")
        trow.addWidget(self.timer)
        trow.addWidget(self.run_state, 0, Qt.AlignmentFlag.AlignBottom)
        trow.addStretch(1)
        w.addLayout(trow)
        self.progress = StripedProgress()
        w.addWidget(self.progress)
        self.progress_text = QLabel()
        self.progress_text.setStyleSheet(f"color: {st.MUTED.name()}; font-size: 11px;")
        w.addWidget(self.progress_text)
        brow = QHBoxLayout()
        brow.setSpacing(6)
        self.pause_btn = _secondary(QPushButton("暂停"), "pause_button")
        self.pause_btn.setToolTip(_hint(ctrl, "toggle_pause"))
        self.pause_btn.clicked.connect(ctrl.toggle_pause)
        self.mid_btn = _secondary(QPushButton("过程截图"), "camera")
        self.mid_btn.setToolTip(_hint(ctrl, "shot_mid"))
        self.mid_btn.clicked.connect(lambda: ctrl.take_shot(KIND_MID))
        self.mid_tag = _secondary(QPushButton(""), "label")
        self.mid_tag.setFixedWidth(36)
        self.mid_tag.setToolTip("过程截图（带标签）")
        self.mid_tag.clicked.connect(lambda: self.labeled_shot(KIND_MID))
        brow.addWidget(self.pause_btn, 1)
        brow.addWidget(self.mid_btn, 1)
        brow.addWidget(self.mid_tag)
        w.addLayout(brow)
        self.note = QLineEdit()
        self.note.setPlaceholderText("备注：老板交代的事、做到哪了…")
        self.note.textChanged.connect(ctrl.set_note)
        w.addWidget(self.note)
        v.addWidget(self.work)

        # ---- 截图列表 ----
        self.shots_label = QLabel("截图（双击打开，右键改标签 / 用途）")
        self.shots_label.setStyleSheet(f"color: {st.MUTED.name()}; font-size: 11px;")
        v.addWidget(self.shots_label)
        self.shots = QListWidget()
        self.shots.setIconSize(QSize(18, 18))
        self.shots.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.shots.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.shots.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.shots.customContextMenuRequested.connect(self._shots_menu)
        self.shots.itemDoubleClicked.connect(self._shot_open)
        v.addWidget(self.shots)

        v.addStretch(1)

        # ---- 链接行 + 最下方主按钮 ----
        lrow = QHBoxLayout()
        lrow.setSpacing(4)
        self.back_link = _flat(QPushButton("← 返回列表"))
        self.back_link.setToolTip("任务保持进行中，随时回来继续")
        self.back_link.clicked.connect(ctrl.close_current)
        self.to_work_link = _flat(QPushButton("← 回到代练中"))
        self.to_work_link.clicked.connect(lambda: ctrl.go_step(STEP_WORK))
        self.abort_btn = QPushButton("中断")
        self.abort_btn.setProperty("danger", True)
        self.abort_btn.setFixedHeight(26)
        self.abort_btn.setToolTip("做一半放弃：用时照样记进任务表")
        self.abort_btn.clicked.connect(ctrl.abort)
        lrow.addWidget(self.back_link)
        lrow.addWidget(self.to_work_link)
        self.any_shot_link = _flat(QPushButton("随时截图"))
        self.any_shot_link.setToolTip(_hint(ctrl, "shot_any"))
        self.any_shot_link.clicked.connect(ctrl.shot_anywhere)
        lrow.addWidget(self.any_shot_link)
        lrow.addStretch(1)
        lrow.addWidget(self.abort_btn)
        self.links = QWidget()
        self.links.setLayout(lrow)
        v.addWidget(self.links)

        self.primary = QPushButton()
        self.primary.setProperty("accent", True)
        self.primary.setFixedHeight(42)
        self.primary.setCursor(Qt.CursorShape.PointingHandCursor)
        self.primary.setIconSize(QSize(20, 20))
        self.primary.clicked.connect(self.on_primary)
        v.addWidget(self.primary)

        # ---- 完成总结 ----
        self.summary = QWidget()
        s = QVBoxLayout(self.summary)
        s.setContentsMargins(0, 2, 0, 0)
        s.setSpacing(6)
        self.summary_text = QLabel()
        self.summary_text.setWordWrap(True)
        s.addWidget(self.summary_text)
        mrow = QHBoxLayout()
        mrow.setSpacing(6)
        self.merge_first_btn = _secondary(QPushButton("合并首图"), "sparkles")
        self.merge_first_btn.setProperty("accent", True)
        self.merge_first_btn.setProperty("flat", False)
        self.merge_first_btn.clicked.connect(lambda: self.merge(KIND_FIRST))
        self.merge_last_btn = _secondary(QPushButton("合并尾图"), "sparkles")
        self.merge_last_btn.setProperty("accent", True)
        self.merge_last_btn.setProperty("flat", False)
        self.merge_last_btn.clicked.connect(lambda: self.merge(KIND_LAST))
        for b in (self.merge_first_btn, self.merge_last_btn):
            b.setFixedHeight(40)
        mrow.addWidget(self.merge_first_btn, 1)
        mrow.addWidget(self.merge_last_btn, 1)
        self.summary_merges = QWidget()
        self.summary_merges.setLayout(mrow)
        s.addWidget(self.summary_merges)
        orow = QHBoxLayout()
        orow.setSpacing(6)
        open_btn = _secondary(QPushButton("打开文件夹"), "open_file_folder")
        open_btn.clicked.connect(self.open_folder)
        back_btn = _secondary(QPushButton("回到列表 →"), "play_button")
        back_btn.setProperty("accent", True)
        back_btn.clicked.connect(ctrl.close_current)
        for b in (open_btn, back_btn):
            b.setFixedHeight(36)
        orow.addWidget(open_btn, 1)
        orow.addWidget(back_btn, 1)
        s.addLayout(orow)
        v.addWidget(self.summary)

        # 单任务模式下在页面任意空白 / 文字处右键都能改属性（截图列表保留自己的菜单）
        for w in (self, self.title, self.sub, self.icon_lab, self.work, self.timer, self.run_state,
                  self.progress, self.progress_text, self.shots_label, self.summary, self.summary_text):
            w.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
            w.customContextMenuRequested.connect(self._task_menu)
        for row in self.steps:
            for w in (row, row.badge, row.icon, row.label):
                w.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
                w.customContextMenuRequested.connect(self._task_menu)

    # ---------- 行为 ----------
    def build_task_menu(self):
        item = self.ctrl.current_item()
        if not item:
            return None
        day = self.ctrl.current_day()
        menu = QMenu(self)
        menu.addAction("修改属性…", lambda: self.overlay.edit_item(item["id"], day))
        menu.addAction("改预计用时…", lambda: self.overlay._edit_est(item["id"], day))
        menu.addSeparator()
        cur_mode = self.ctrl.work_mode
        for mk in (WORK_MODE_CAPTURE, WORK_MODE_PURE):
            a = menu.addAction(WORK_MODE_LABELS[mk])
            a.setCheckable(True)
            a.setChecked(cur_mode == mk)
            a.triggered.connect(lambda _=False, m=mk: self.ctrl.set_work_mode(m))
        return menu

    def _task_menu(self, _pos=None):
        menu = self.build_task_menu()
        if menu is not None:
            exec_menu(menu, QCursor.pos())

    def labeled_shot(self, kind):
        label = ask_label(self.overlay, kind)
        if label is not None:
            self.ctrl.take_shot(kind, label)

    def on_primary(self):
        self.ctrl.next_step()

    def merge(self, kind):
        self.ctrl.merge(self.ctrl.current_task(), kind)

    def open_folder(self):
        task = self.ctrl.current_task()
        if task and task.get("folder"):
            capture.open_path(task["folder"])

    def _shot_open(self, item):
        task = self.ctrl.current_task()
        if task:
            idx = item.data(Qt.ItemDataRole.UserRole)
            if idx is not None and 0 <= idx < len(task["shots"]):
                capture.open_path(task["shots"][idx]["path"])

    def _shots_menu(self, pos):
        task = self.ctrl.current_task()
        item = self.shots.itemAt(pos)
        if not task or not item:
            return
        idx = item.data(Qt.ItemDataRole.UserRole)
        shot = task["shots"][idx]
        menu = QMenu(self)
        menu.addAction(f"改标签（当前：{shot['label'] or '默认'}）", lambda: self._edit_label(idx))
        for kind in (KIND_FIRST, KIND_MID, KIND_LAST):
            a = menu.addAction(f"设为「{kind}」")
            a.triggered.connect(lambda _=False, k=kind: self.ctrl.set_shot_kind(task["id"], idx, k))
        menu.addSeparator()
        menu.addAction("打开文件", lambda: capture.open_path(shot["path"]))
        menu.addAction("删除这条记录（不删文件）", lambda: self.ctrl.remove_shot(task["id"], idx))
        menu.addAction("删除截图文件（移入回收站）", lambda: self._delete_shot_file(idx))
        exec_menu(menu, self.shots.viewport().mapToGlobal(pos))

    def _delete_shot_file(self, idx):
        task = self.ctrl.current_task()
        if not task or not (0 <= idx < len(task["shots"])):
            return
        if ask_yes(self.overlay, "删除截图文件", "确定把这个截图文件移入回收站吗？（误删可从回收站还原）"):
            self.ctrl.remove_shot(task["id"], idx, delete_file=True)

    def _edit_label(self, idx):
        task = self.ctrl.current_task()
        if not task:
            return
        label = ask_label(self.overlay, task["shots"][idx]["kind"])
        if label is not None:
            self.ctrl.set_shot_label(task["id"], idx, label)

    # ---------- 刷新 ----------
    def refresh(self):
        task = self.ctrl.current_task()
        step = self.ctrl.step
        if not task or step is None:
            return
        est = task.get("est_minutes")
        self.icon_lab.setPixmap(assets.pixmap(assets.icon_for_item(task), 30))
        self.title.setText(task["name"])
        self.sub.setText(" · ".join(p for p in (task.get("game"), task.get("content"),
                                                  f"预计 {est} 分" if est else None) if p))
        pure = self.ctrl.is_pure_mode
        disp_step = STEP_WORK if (pure and step in (STEP_FIRST, STEP_LAST)) else step
        if pure:
            pure_cur = 1 if step == STEP_LOGIN else (2 if step in (STEP_FIRST, STEP_WORK) else step)
            self.steps[0].set_state(pure_cur, badge_text="1", force_hide_buttons=True, step_num=1)
            self.steps[2].set_state(pure_cur, badge_text="2", force_hide_buttons=True, step_num=2)
        else:
            self.steps[0].set_state(step)
            self.steps[2].set_state(step)
        self.steps[1].setVisible(not pure)
        self.steps[2].setVisible(True)
        self.steps[3].setVisible(not pure)
        self.work.setVisible(disp_step in (STEP_WORK, STEP_LAST))
        self.pause_btn.setVisible(disp_step == STEP_WORK)
        self.mid_btn.setVisible(not pure)
        self.mid_tag.setVisible(not pure)
        has_shots = bool(task.get("shots")) if pure else step >= STEP_FIRST
        self.shots_label.setVisible(has_shots)
        self.shots.setVisible(has_shots)
        self.summary.setVisible(step == STEP_DONE)
        self.summary_merges.setVisible(not pure)
        self.links.setVisible(step != STEP_DONE)
        self.primary.setVisible(step != STEP_DONE)
        self.to_work_link.setVisible(step == STEP_LAST and not pure)
        self.reload_shots(task)
        if self.note.text() != (task.get("note") or ""):
            self.note.blockSignals(True)
            self.note.setText(task.get("note") or "")
            self.note.blockSignals(False)
        if pure:
            primary = {
                STEP_LOGIN: ("已上号，开始代练 →", "play_button"),
                STEP_FIRST: ("已上号，开始代练 →", "play_button"),
                STEP_WORK: ("完成代练 →", "check_mark_button"),
                STEP_LAST: ("完成代练 →", "check_mark_button"),
            }.get(step)
        else:
            primary = {
                STEP_LOGIN: ("已上号，下一步 →", "camera"),
                STEP_FIRST: ("首图截好了，开始代练 →", "stopwatch"),
                STEP_WORK: ("去截尾图 →", "camera_with_flash"),
                STEP_LAST: ("完成", "check_mark_button"),
            }.get(step)
        if primary:
            self.primary.setText(primary[0])
            assets.set_btn_icon(self.primary, primary[1], 20)
            self.primary.setToolTip(_hint(self.ctrl, "next_step"))
        self.on_tick()

    def reload_shots(self, task):
        self.shots.clear()
        icons = {KIND_FIRST: "camera", KIND_MID: "camera_with_flash", KIND_LAST: "clapper_board"}
        for i, s in enumerate(task["shots"]):
            t = dt.datetime.fromisoformat(s["time"])
            text = f"{s['kind']}  {t:%H:%M}" + (f"  {s['label']}" if s["label"] else "")
            item = QListWidgetItem(assets.icon(icons.get(s["kind"], "camera")), text)
            item.setData(Qt.ItemDataRole.UserRole, i)
            item.setSizeHint(QSize(0, 30))
            self.shots.addItem(item)
        n = len(task["shots"])
        self.shots.setFixedHeight(min(max(n, 1), 3) * 30 + 8)

    def on_tick(self):
        task = self.ctrl.current_task()
        step = self.ctrl.step
        if not task:
            return
        secs = self.ctrl.elapsed_seconds()
        running = self.ctrl.is_running()
        started = bool(task["segments"])
        color = st.INK.name() if running else st.DIM.name()
        self.timer.setStyleSheet(f"color: {color};")
        self.timer.setText(timefmt.fmt_clock(secs))
        self.run_state.setText("计时中" if running else ("已暂停" if started else "未开始"))
        self.pause_btn.setText("暂停" if running else ("继续" if started else "开始计时"))
        assets.set_btn_icon(self.pause_btn, "pause_button" if running else "play_button", 16)
        est = (task.get("est_minutes") or 0) * 60
        if est:
            pct = secs / est
            self.progress.set_value(pct)
            self.progress.set_over(pct > 1)
            now = dt.datetime.now()
            eta = f" · 预计 {now + dt.timedelta(seconds=max(0, est - secs)):%H:%M} 完成" if pct <= 1 else "  超时"
            self.progress_text.setText(
                f"已用 {timefmt.fmt_minutes(round(secs / 60))} / 预计 {task['est_minutes']} 分 · {int(pct * 100)}%" + eta)
        else:
            self.progress.set_value(0)
            self.progress_text.setText(f"已用 {timefmt.fmt_minutes(round(secs / 60))} · 没设预计用时（右键标题可补）")
        if step == STEP_DONE:
            mins = timefmt.seg_seconds(task["segments"]) // 60
            n1, n2 = len(self.ctrl.shots_of(task, KIND_FIRST)), len(self.ctrl.shots_of(task, KIND_LAST))
            if self.ctrl.is_pure_mode:
                n_any = len(task.get("shots") or [])
                extra = f"\n随时截图 {n_any} 张" if n_any else ""
                self.summary_text.setText(f"完成！用时 {timefmt.fmt_minutes(mins)}{extra}")
            else:
                self.summary_text.setText(f"完成！用时 {timefmt.fmt_minutes(mins)}\n"
                                          f"首图 {n1} 张 · 尾图 {n2} 张 · 过程 {len(self.ctrl.shots_of(task, KIND_MID))} 张")
            self.merge_first_btn.setText(("重新合并首图" if task.get("merged_first") else "合并首图") + f"（{n1}）")
            self.merge_last_btn.setText(("重新合并尾图" if task.get("merged_last") else "合并尾图") + f"（{n2}）")
            self.merge_first_btn.setEnabled(n1 > 0)
            self.merge_last_btn.setEnabled(n2 > 0)


class ListPage(QWidget):
    def __init__(self, ctrl, overlay):
        super().__init__()
        self.ctrl = ctrl
        self.overlay = overlay
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(6)
        self.list = PlanList(ctrl, self, compact=True)
        self.list.moveRequested.connect(lambda s, d: ctrl.move_item(ctrl.today(), s, d))
        self.list.startRequested.connect(lambda i: ctrl.start_task(ctrl.today(), i))
        self.list.editRequested.connect(self.edit_item)
        self.list.estRequested.connect(self._edit_est)
        self.list.doneToggled.connect(lambda i: ctrl.toggle_done(ctrl.today(), i))
        v.addWidget(self.list)

        self.empty = QWidget()
        ev = QVBoxLayout(self.empty)
        ev.setContentsMargins(0, 6, 0, 6)
        m = QLabel()
        m.setPixmap(assets.face_pixmap(assets.current_character(ctrl.settings), 72))
        self.empty_icon = m
        m.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lab = QLabel("今天还没有任务。\n在「任务管理 → 客户表」加客户，或点右上角「+」新增。")
        lab.setStyleSheet(f"color: {st.MUTED.name()}; font-size: 11px;")
        lab.setAlignment(Qt.AlignmentFlag.AlignCenter)
        ev.addWidget(m)
        ev.addWidget(lab)
        v.addWidget(self.empty)

        bottom = QHBoxLayout()
        self.mode_btn = _flat(QPushButton())
        self.mode_btn.clicked.connect(lambda: self.overlay._show_mode_menu(self.mode_btn))
        self.any_shot_btn = _flat(QPushButton("随时截图"), "camera")
        self.any_shot_btn.setToolTip(_hint(ctrl, "shot_any"))
        self.any_shot_btn.clicked.connect(ctrl.shot_anywhere)
        bottom.addWidget(self.mode_btn)
        bottom.addStretch(1)
        bottom.addWidget(self.any_shot_btn)
        v.addLayout(bottom)

    def add_temp(self):
        values = TempTaskDialog.create(self.overlay, self.ctrl.store.games(),
                                       defaults=self.ctrl.quick_defaults(),
                                       customers=self.ctrl.data.get("customers", []))
        if values and values[0]:
            self.ctrl.add_temp(self.ctrl.today(), *values)
        elif values:
            self.ctrl.toast.emit("warn", "客户 / 老板 不能为空")

    def edit_item(self, item_id):
        """右键「修改属性」：名字、游戏、内容、预计用时、图标、备注。"""
        self.overlay.edit_item(item_id)

    def _edit_est(self, item_id):
        self.overlay._edit_est(item_id)

    def refresh(self):
        plan = self.ctrl.plan()
        n = len(plan["items"])
        pure = self.ctrl.is_pure_mode
        self.mode_btn.setText(f"模式：{'不截图录屏' if pure else '截图录屏'}")
        self.mode_btn.setToolTip("点击切换「截图录屏模式 / 不截图录屏模式」")
        self.list.reload(plan)
        self.list.setVisible(n > 0)
        self.empty.setVisible(n == 0)
        self.list.setFixedHeight(min(n, MAX_ROWS) * ROW_H + 2)

    def on_tick(self):
        self.list.tick_eta()


class Overlay(QWidget):
    """常驻顶部的竖向悬浮面板。"""
    clickthroughChanged = Signal(bool)

    def __init__(self, ctrl):
        super().__init__(None, Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
                         | Qt.WindowType.Tool)
        self.ctrl = ctrl
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setWindowTitle("代肝工具箱")
        self.setFixedWidth(WIDTH)
        self._opacity = float(ctrl.settings["overlay_opacity"])
        self._hidden = False
        self._collapsed = False
        self._click_through = False
        self._below_depth = 0

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        self.body = QWidget()
        root.addWidget(self.body)
        lay = QVBoxLayout(self.body)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        self.header = DragHeader(self)
        lay.addWidget(self.header)

        # 折叠时显示的紧凑状态条：点击计时区暂停/继续计时、点击录制区暂停/继续录制（穿透模式下不拦截鼠标）
        self.collapsed_bar = QWidget(self.body)
        self.collapsed_bar.setFixedHeight(34)
        cb = QHBoxLayout(self.collapsed_bar)
        cb.setContentsMargins(10, 0, 10, 6)
        cb.setSpacing(6)

        self.coll_timer_box = _ClickBox(self.collapsed_bar)
        tb_lay = QHBoxLayout(self.coll_timer_box)
        tb_lay.setContentsMargins(5, 0, 8, 0)
        tb_lay.setSpacing(5)
        self.coll_task_icon = QLabel()
        self.coll_task_icon.setPixmap(assets.pixmap("stopwatch", 15))
        self.coll_task_icon.setFixedSize(16, 16)
        self.coll_task_icon.setStyleSheet("background: transparent;")
        self.coll_time_label = QLabel("00:00")
        self.coll_time_label.setFont(st.font(13, True))
        self.coll_time_label.setStyleSheet(f"color: {st.INK.name()}; background: transparent;")
        self.coll_state_label = QLabel()
        self.coll_state_label.setStyleSheet(f"color: {st.MUTED.name()}; font-size: 11px; background: transparent;")
        for lab in (self.coll_task_icon, self.coll_time_label, self.coll_state_label):
            lab.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        tb_lay.addWidget(self.coll_task_icon)
        tb_lay.addWidget(self.coll_time_label)
        tb_lay.addWidget(self.coll_state_label)

        self.coll_rec_box = _ClickBox(self.collapsed_bar)
        rb_lay = QHBoxLayout(self.coll_rec_box)
        rb_lay.setContentsMargins(6, 0, 6, 0)
        self.coll_rec_label = QLabel()
        self.coll_rec_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        rb_lay.addWidget(self.coll_rec_label)

        self.coll_timer_box.clicked.connect(self._collapsed_timer_clicked)
        self.coll_rec_box.clicked.connect(self._collapsed_rec_clicked)
        cb.addWidget(self.coll_timer_box)
        cb.addStretch(1)
        cb.addWidget(self.coll_rec_box)
        self.collapsed_bar.setVisible(False)
        lay.addWidget(self.collapsed_bar)

        self.content = QWidget()
        lay.addWidget(self.content)
        cl = QVBoxLayout(self.content)
        cl.setContentsMargins(12, 10, 12, 12)
        cl.setSpacing(6)
        h = self.header.layout()
        h.setSpacing(4)
        self.mascot = QLabel()
        self.mascot.setPixmap(assets.avatar(assets.current_character(ctrl.settings), 28))
        self.date_label = QLabel()
        self.date_label.setFont(st.font(12, False))
        self.date_label.setStyleSheet(f"color: {st.INK.name()}; background: transparent;")
        self.count_label = QLabel("0/0")
        self.count_label.setFont(st.font(11, True))
        self.count_label.setStyleSheet(f"background: {st.ACCENT.name()}; color: #FFFFFF; border-radius: 10px; padding: 2px 8px;")
        for lab in (self.mascot, self.date_label, self.count_label):
            lab.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        h.addWidget(self.mascot)
        h.addWidget(self.date_label)
        h.addWidget(self.count_label)
        h.addStretch(1)
        self.mode_btn = QToolButton()
        self.mode_btn.setProperty("onDark", True)
        self.mode_btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
        self.mode_btn.setFixedSize(30, 26)
        self.mode_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.mode_btn.clicked.connect(lambda: self._show_mode_menu(self.mode_btn))
        self.through_btn = QToolButton()
        self.through_btn.setProperty("onDark", True)
        self.through_btn.setText("穿透")
        self.through_btn.setCheckable(True)
        self.through_btn.setFixedWidth(42)
        self.through_btn.setToolTip("鼠标穿透：打开后鼠标直接点到游戏，但「穿透」按钮本身仍可点击，点它直接关回来")
        self.through_btn.toggled.connect(lambda on: self.set_click_through(on))
        self.add_btn = QToolButton()
        self.add_btn.setProperty("onDark", True)
        assets.set_btn_icon(self.add_btn, "plus", 16)
        self.add_btn.setFixedSize(30, 26)
        self.add_btn.setToolTip("新增任务（弹窗中可勾选快速任务）")
        self.add_btn.clicked.connect(self._add_temp)
        self.collapse_btn = QToolButton()
        self.collapse_btn.setProperty("onDark", True)
        self.collapse_btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.collapse_btn.setFixedHeight(26)
        self._style_collapse_btn()
        self.collapse_btn.clicked.connect(self.toggle_collapse)
        for b in (self.mode_btn, self.through_btn, self.add_btn, self.collapse_btn):
            h.addWidget(b)

        self.pages = QStackedWidget()
        cl.addWidget(self.pages)
        self.list_page = ListPage(ctrl, self)
        self.task_page = TaskPage(ctrl, self)
        self.pages.addWidget(self.list_page)
        self.pages.addWidget(self.task_page)

        # 录制控制条内嵌在悬浮窗卡片底部（列表 / 单任务模式都在），不再挂在窗户外侧
        self.rec_bar = RecordBar(self.content)
        self.rec_bar.clicked.connect(ctrl.toggle_record)
        self.rec_bar.configureRequested.connect(ctrl.open_recorder_settings)
        cl.addWidget(self.rec_bar)
        self._bound_builtin = None

        set_overlay(self)
        ctrl.changed.connect(self.refresh)
        ctrl.taskChanged.connect(self.refresh)
        ctrl.tick.connect(self._on_tick)
        ctrl.overlay_changed.connect(self.refresh_character)
        ctrl.overlay_changed.connect(self.refresh)
        self._ticks = 0
        if ctrl.obs:
            ctrl.obs.stateChanged.connect(lambda _s: self.update_record())
            ctrl.obs.tick.connect(lambda _n: self.update_record())
            ctrl.obs.pausedChanged.connect(lambda _p: self.update_record())
        self.update_record()
        self.refresh()
        self._restore_position()
        self.apply_opacity()
        if ctrl.settings.get("click_through"):
            self.set_click_through(True, persist=False, quiet=True)
        # 有些程序会抢置顶 / 顶掉 z 序：定时把悬浮窗重新提到最上层（不改焦点）
        self._topmost_timer = QTimer(self)
        self._topmost_timer.setInterval(1200)
        self._topmost_timer.timeout.connect(self.ensure_topmost)
        self._topmost_timer.start()

    # ---------- 外观 ----------
    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        path = QPainterPath()
        path.addRoundedRect(QRectF(0.5, 0.5, self.width() - 1, self.height() - 1), 14, 14)
        p.fillPath(path, st.CARD)
        p.setPen(QPen(st.LINE, 1))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(path)
        p.end()

    def nativeEvent(self, event_type, message):
        """鼠标穿透开启时用 WM_NCHITTEST 做选择性穿透：只有「穿透」按钮收鼠标，其它位置全部透到下层窗口。"""
        if event_type == b"windows_generic_MSG" and self._click_through and self.isVisible():
            msg = wintypes.MSG.from_address(int(message))
            if msg.message == win32util.WM_NCHITTEST and int(msg.lParam) != -1:
                lp = int(msg.lParam)
                x = lp & 0xFFFF
                y = (lp >> 16) & 0xFFFF
                if x >= 0x8000:
                    x -= 0x10000
                if y >= 0x8000:
                    y -= 0x10000
                local = self.mapFromGlobal(QPoint(x, y))
                can_click_btn = (not self._hidden and self.through_btn.isVisible()
                                 and self.through_btn.isEnabled() and self._below_depth == 0)
                if can_click_btn:
                    r = QRect(self.through_btn.mapTo(self, QPoint(0, 0)), self.through_btn.size())
                    if r.contains(local):
                        return True, win32util.HTCLIENT
                return True, win32util.HTTRANSPARENT
        return False, 0

    def apply_opacity(self):
        self._opacity = float(self.ctrl.settings["overlay_opacity"])
        if not self._hidden:
            self.setWindowOpacity(self._opacity)

    def set_capture_hidden(self, hidden):
        self._hidden = hidden
        self.setWindowOpacity(0.0 if hidden else self._opacity)

    # ---------- 折叠 ----------
    def _style_collapse_btn(self):
        if self._collapsed:
            self.collapse_btn.setText("展开")
            assets.set_btn_icon(self.collapse_btn, "ui/chevron_down", 14)
            self.collapse_btn.setToolTip("展开悬浮窗（双击顶栏或状态条也可以）")
        else:
            self.collapse_btn.setText("收起")
            assets.set_btn_icon(self.collapse_btn, "ui/chevron_up", 14)
            self.collapse_btn.setToolTip("收起悬浮窗（保留顶栏、用时和录制状态）")

    def toggle_collapse(self):
        self.set_collapsed(not self._collapsed)

    def set_collapsed(self, collapsed):
        self._collapsed = bool(collapsed)
        self._style_collapse_btn()
        self.refresh()

    def showEvent(self, e):
        super().showEvent(e)
        self.update_record()
        self.ensure_topmost()
        QTimer.singleShot(0, self.ensure_topmost)

    def closeEvent(self, e):
        self._topmost_timer.stop()
        super().closeEvent(e)

    def save_position(self):
        self.ctrl.store.set_settings({"overlay_pos": [self.x(), self.y()]})

    def _restore_position(self):
        pos = self.ctrl.settings.get("overlay_pos")
        screens = QGuiApplication.screens()
        if pos and len(pos) == 2:
            for s in screens:
                if s.geometry().intersects(QRect(pos[0], pos[1], WIDTH, 40)):
                    self.move(pos[0], pos[1])
                    return
        scr = QGuiApplication.primaryScreen().availableGeometry()
        self.move(scr.center().x() - WIDTH // 2, scr.top() + 8)

    # ---------- 置顶 / 穿透 ----------
    def ensure_topmost(self):
        """把悬浮窗重新压到所有普通窗口之上；弹菜单 / 对话框让位期间不动它。"""
        if self._below_depth or not self.isVisible():
            return
        try:
            win32util.set_topmost(int(self.winId()), True)
        except Exception:
            pass

    @contextmanager
    def below_others(self):
        """弹对话框 / 菜单期间临时取消置顶，结束后恢复并重新置顶。嵌套调用只让位一次。"""
        if not self.isVisible():
            yield
            return
        hwnd = int(self.winId())
        self._below_depth += 1
        if self._below_depth == 1:
            win32util.set_topmost(hwnd, False)
        try:
            yield
        finally:
            self._below_depth = max(0, self._below_depth - 1)
            if self._below_depth == 0:
                win32util.set_topmost(hwnd, True)
                self.raise_()

    def set_click_through(self, on, persist=True, quiet=False):
        self._click_through = bool(on)
        # 不用整窗 WS_EX_TRANSPARENT（会让「穿透」按钮也点不到），改用 nativeEvent 的 WM_NCHITTEST 选择性穿透
        win32util.set_click_through(int(self.winId()), False)
        self.through_btn.blockSignals(True)
        self.through_btn.setChecked(self._click_through)
        self.through_btn.blockSignals(False)
        self.through_btn.setToolTip(
            "鼠标穿透已开启：鼠标直接点到游戏；直接点击此按钮（或按热键）即可关闭穿透"
            if self._click_through else
            "鼠标穿透：打开后鼠标直接点到游戏，但「穿透」按钮本身仍可点击，点它直接关回来")
        if persist:
            self.ctrl.store.set_settings({"click_through": self._click_through})
        self.clickthroughChanged.emit(self._click_through)
        if not quiet:
            if self._click_through:
                Toast.show_message("warn", f"鼠标穿透已打开：直接点右上角「穿透」按钮或按热键 {self.ctrl.settings['hotkeys'].get('toggle_clickthrough', '')} 关闭", self)
            else:
                Toast.show_message("done", "鼠标穿透已关闭", self)
        self.ensure_topmost()

    def toggle_click_through(self):
        self.set_click_through(not self._click_through)

    @property
    def click_through(self):
        return self._click_through

    # ---------- 刷新 ----------
    def refresh_character(self):
        """设置里换了立绘：顶栏头像和空状态图跟着换。"""
        key = assets.current_character(self.ctrl.settings)
        self.mascot.setPixmap(assets.avatar(key, 28))
        self.list_page.empty_icon.setPixmap(assets.face_pixmap(key, 72))
        self.update()

    def _on_tick(self):
        self.task_page.on_tick()
        if self._collapsed:
            self._update_collapsed_bar()
        self._ticks += 1
        if self._ticks % 15 == 0:          # 预计完成时间跟着"现在"走
            self.list_page.list.tick_eta()

    def refresh(self):
        task = self.ctrl.current_task()
        self.pages.setCurrentWidget(self.task_page if task else self.list_page)
        if task:
            self.task_page.refresh()
        else:
            self.list_page.refresh()
        plan = self.ctrl.plan()
        today = dt.date.today()
        self.date_label.setText(f"{today:%m-%d} 周{WEEKDAYS[today.weekday()]}")
        assets.set_btn_icon(self.mode_btn, "stopwatch" if self.ctrl.is_pure_mode else "camera", 15)
        self.mode_btn.setToolTip(
            f"当前为「{WORK_MODE_LABELS[self.ctrl.work_mode]}」，点击切换截图录屏 / 不截图录屏模式或设置录屏参数")
        done = sum(1 for it in plan["items"] if it["status"] == "done")
        self.count_label.setText(f"{done}/{len(plan['items'])}")
        self.add_btn.setVisible(not task and not self._collapsed)
        self.content.setVisible(not self._collapsed)
        self.pages.setVisible(not self._collapsed)
        self.collapsed_bar.setVisible(self._collapsed)
        self.update_record()
        self._adjust_height()

    def _adjust_height(self):
        if self._collapsed:
            h = (self.header.height() or 42) + 34
        else:
            h = self.header.sizeHint().height() + 10 + 12
            # 用 layout 的实时尺寸：子控件刚显隐时 QWidget.sizeHint 还是旧值
            page = self.pages.currentWidget()
            h += (page.layout().totalSizeHint() if page.layout() else page.sizeHint()).height()
            if not self.rec_bar.isHidden():           # 内嵌录制条（OBS 客户端存在时显示）
                h += self.rec_bar.height() + 6
        screen = QGuiApplication.screenAt(self.frameGeometry().center()) or QGuiApplication.primaryScreen()
        h = min(h, int(screen.availableGeometry().height() * 0.9))
        self.setFixedHeight(h)

    def update_record(self):
        """内嵌录制条：支持 OBS 和内置录屏两种引擎；不截图录屏模式下隐藏录屏控件。"""
        pure = self.ctrl.is_pure_mode
        self._update_collapsed_bar()
        if hasattr(self, "coll_rec_box"):
            self.coll_rec_box.setVisible(not pure)
        if pure:
            self.rec_bar.hide()
            return
        if self.ctrl.settings.get("record_backend") == "builtin":
            b = self.ctrl.builtin_recorder()
            if self._bound_builtin is not b:
                self._bound_builtin = b
                b.stateChanged.connect(lambda _s: self.update_record())
                b.tick.connect(lambda _n: self.update_record())
                b.pausedChanged.connect(lambda _p: self.update_record())
            self.rec_bar.show()
            self.rec_bar.set_state(b.state, b.record_seconds, b.record_paused,
                                   f"内置录屏（{b.state_text}）· 左键开始/停止 · 右键录屏设置",
                                   standalone=True, engine_name="内置")
            return
        obs = self.ctrl.obs
        if not obs:
            self.rec_bar.hide()
            return
        self.rec_bar.show()
        self.rec_bar.set_state(obs.state, obs.record_seconds, obs.record_paused,
                               f"OBS {obs.state_text} · 左键开始/停止 · 右键录屏设置")

    def _show_mode_menu(self, anchor=None):
        menu = QMenu(self)
        cur_mode = self.ctrl.work_mode
        for mode_key in (WORK_MODE_CAPTURE, WORK_MODE_PURE):
            a = menu.addAction(WORK_MODE_LABELS[mode_key])
            a.setCheckable(True)
            a.setChecked(cur_mode == mode_key)
            a.triggered.connect(lambda _=False, m=mode_key: self.ctrl.set_work_mode(m))
        menu.addSeparator()
        menu.addAction("录屏参数设置…", self.ctrl.open_recorder_settings)
        if not isinstance(anchor, QWidget):
            anchor = self.mode_btn
        exec_menu(menu, anchor.mapToGlobal(anchor.rect().bottomLeft()))

    def _collapsed_timer_clicked(self):
        if self._click_through or self.ctrl.step != STEP_WORK:
            return
        self.ctrl.toggle_pause()

    def _collapsed_rec_clicked(self):
        if self._click_through or self.ctrl.is_pure_mode:
            return
        if self.ctrl.settings.get("record_backend") == "builtin":
            b = self.ctrl.builtin
            if b and b.state == "recording":
                if b.record_paused:
                    b.resume_record()
                else:
                    b.pause_record()
            else:
                self.ctrl.toggle_record()
            return
        obs = self.ctrl.obs
        if obs and obs.state == "recording":
            if obs.record_paused:
                obs.resume_record()
            else:
                obs.pause_record()
        else:
            self.ctrl.toggle_record()

    def _update_collapsed_bar(self):
        if not hasattr(self, "collapsed_bar"):
            return
        ctrl = self.ctrl
        pure = ctrl.is_pure_mode
        task = ctrl.current_task()
        secs = ctrl.elapsed_seconds() if task else 0
        self.coll_time_label.setText(timefmt.fmt_clock(secs))
        if not task:
            state_txt = "未选任务"
            timer_tip = "当前没有进行中的任务（计时不可用）"
        else:
            started = bool(task.get("segments"))
            running = ctrl.is_running()
            state_txt = "计时中" if running else ("已暂停" if started else "未计时")
            can_pause = ctrl.step == STEP_WORK
            action = "暂停" if running else "继续"
            timer_tip = (f"当前任务：{task['name']} · {task.get('content') or ''}\n点击此处{action}计时（联动录制）"
                         if can_pause else f"当前任务：{task['name']}\n进入「代练中」后可点击暂停或继续")
            self.coll_timer_box.setCursor(Qt.CursorShape.PointingHandCursor if can_pause else Qt.CursorShape.ArrowCursor)
        if not task:
            self.coll_timer_box.setCursor(Qt.CursorShape.ArrowCursor)
        self.coll_state_label.setText(state_txt)
        self.coll_timer_box.setToolTip(timer_tip)

        self.coll_rec_box.setVisible(not pure)
        if pure:
            return
        if ctrl.settings.get("record_backend") == "builtin":
            b = ctrl.builtin
            is_rec = bool(b and b.state == "recording")
            if is_rec and b.record_paused:
                rec_txt, color = f"● 录制暂停 {timefmt.fmt_clock(b.record_seconds)}", "#D97706"
                rec_tip = "点击继续录制"
            elif is_rec:
                rec_txt, color = f"● 录制中 {timefmt.fmt_clock(b.record_seconds)}", "#DC4C4C"
                rec_tip = "点击暂停录制"
            else:
                rec_txt, color = "未录制", st.DIM.name()
                rec_tip = "点击开始内置录屏"
            self.coll_rec_label.setText(rec_txt)
            self.coll_rec_box.setToolTip(rec_tip)
            self.coll_rec_label.setStyleSheet(
                f"color: {color}; font-size: 11px; font-weight: {'700' if is_rec else '400'}; background: transparent;")
            return
        obs = ctrl.obs
        is_rec = bool(obs and obs.state == "recording")
        if not obs:
            rec_txt, color = "录制不可用", st.MUTED.name()
        elif is_rec and obs.record_paused:
            rec_txt, color = f"● 录制暂停 {timefmt.fmt_clock(obs.record_seconds)}", "#D97706"
        elif is_rec:
            rec_txt, color = f"● 录制中 {timefmt.fmt_clock(obs.record_seconds)}", "#DC4C4C"
        elif obs.state == "connected":
            rec_txt, color = "未录制", st.DIM.name()
        elif obs.state == "connecting":
            rec_txt, color = "OBS 连接中…", st.MUTED.name()
        else:
            rec_txt, color = "OBS 未连接", st.MUTED.name()
        self.coll_rec_label.setText(rec_txt)
        if is_rec:
            rec_tip = "点击继续录制" if obs.record_paused else "点击暂停录制"
        else:
            rec_tip = "点击开始录制（OBS 连接就绪时）" if obs and obs.state == "connected" else f"OBS 当前状态：{obs.state_text if obs else '不可用'}"
        self.coll_rec_box.setToolTip(rec_tip)
        weight = "700" if is_rec else "400"
        self.coll_rec_label.setStyleSheet(f"color: {color}; font-size: 11px; font-weight: {weight}; background: transparent;")

    # ---------- 改属性 ----------
    def edit_item(self, item_id, day=None):
        """右键「修改属性」：名字、游戏、内容、预计用时、图标、备注。"""
        day = day or self.ctrl.today()
        _, it = self.ctrl.store.plan_item(day.isoformat(), item_id)
        if not it:
            return
        values, sync = ItemDialog.edit(self, it, self.ctrl.store.games())
        if not values:
            return
        if not values["name"]:
            self.ctrl.toast.emit("warn", "客户 / 老板 不能为空")
            return
        self.ctrl.update_item(day, item_id, sync_customer=sync, **values)

    def _edit_est(self, item_id, day=None):
        day = day or self.ctrl.today()
        _, it = self.ctrl.store.plan_item(day.isoformat(), item_id)
        if not it:
            return
        val, ok = ask_minutes(self, "预计用时", it.get("est_minutes"))
        if ok:
            self.ctrl.update_item(day, item_id, est_minutes=val)

    def _add_temp(self):
        if self._collapsed:
            self.set_collapsed(False)
        if self.ctrl.current_task():
            return
        self.pages.setCurrentWidget(self.list_page)
        self.list_page.add_temp()
