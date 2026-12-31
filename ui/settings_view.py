"""设置页：截图保存、OBS、热键、立绘、其他、数据。"""
import os
import shutil

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QKeySequence, QPainter, QPixmap
from PySide6.QtWidgets import (QAbstractSpinBox, QCheckBox, QComboBox, QFileDialog, QFormLayout, QGridLayout,
                               QGroupBox, QHBoxLayout, QLabel, QLineEdit, QPushButton, QScrollArea, QSlider,
                               QSpinBox, QVBoxLayout, QWidget)

from app import capture, demo
from app.autostart import is_autostart, set_autostart
from app.constants import APP_NAME, DEFAULT_HOTKEYS, DATA_DIR, DATA_FILE, HOTKEY_LABELS
from . import assets, style as st
from .shell import ask_yes, pick_dir, pick_save_path


def _group(title):
    g = QGroupBox(title)
    v = QVBoxLayout(g)
    return g, v


class KeyButton(QPushButton):
    """点一下，然后按组合键即可录入。"""
    changed = Signal(str)

    def __init__(self, combo=""):
        super().__init__(combo or "未设置")
        self._combo = combo or ""
        self._recording = False
        self.setCheckable(True)
        self.setMinimumWidth(150)
        self.clicked.connect(self._click)
        self.setToolTip("点击后按下新的组合键；按 Esc 取消")

    def _click(self, checked):
        self._recording = checked
        self.setText("请按下组合键…" if checked else (self._combo or "未设置"))

    def keyPressEvent(self, e):
        if not self._recording:
            super().keyPressEvent(e)
            return
        key = e.key()
        if key in (Qt.Key.Key_Control, Qt.Key.Key_Alt, Qt.Key.Key_Shift, Qt.Key.Key_Meta, Qt.Key.Key_AltGr):
            return
        if key == Qt.Key.Key_Escape:
            self._stop(self._combo)
            return
        seq = QKeySequence(e.keyCombination()).toString(QKeySequence.SequenceFormat.PortableText)
        self._combo = seq
        self._stop(seq)
        self.changed.emit(seq)

    def _stop(self, text):
        self._recording = False
        self.setChecked(False)
        self.setText(text or "未设置")

    def combo(self):
        return self._combo


class SettingsView(QWidget):
    def __init__(self, ctrl, hotkeys, obs):
        super().__init__()
        self.ctrl, self.hotkeys, self.obs = ctrl, hotkeys, obs
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        outer.addWidget(scroll, 1)
        root = QWidget(objectName="root")
        scroll.setWidget(root)
        v = QVBoxLayout(root)
        v.setContentsMargins(0, 0, 12, 0)
        v.setSpacing(12)

        # ---- 截图 ----
        g, gv = _group("截图与文件")
        form = QFormLayout()
        self.root_path = QLineEdit()
        browse = QPushButton("浏览…")
        browse.clicked.connect(self._browse_root)
        row = QHBoxLayout()
        row.addWidget(self.root_path, 1)
        row.addWidget(browse)
        form.addRow("保存路径（每个任务一个文件夹）", row)
        self.screen = QComboBox()
        form.addRow("截哪块屏幕", self.screen)
        self.hide_overlay = QCheckBox("截图瞬间自动隐藏悬浮窗")
        self.auto_copy = QCheckBox("合并长图后自动复制到剪贴板")
        for c in (self.hide_overlay, self.auto_copy):
            form.addRow("", c)
        gv.addLayout(form)
        v.addWidget(g)

        # ---- OBS ----
        g, gv = _group("录屏（通过 OBS 自带的 WebSocket 控制）")
        self.obs_enabled = QCheckBox("启用 OBS 控制")
        gv.addWidget(self.obs_enabled)
        form = QFormLayout()
        self.obs_host = QLineEdit()
        self.obs_port = QSpinBox()
        self.obs_port.setRange(1, 65535)
        self.obs_port.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)
        self.obs_pass = QLineEdit()
        self.obs_pass.setEchoMode(QLineEdit.EchoMode.Password)
        self.obs_folder = QLineEdit()
        frow = QHBoxLayout()
        frow.addWidget(self.obs_folder, 1)
        fb = QPushButton("浏览…")
        fb.clicked.connect(self._browse_obs)
        frow.addWidget(fb)
        form.addRow("地址", self.obs_host)
        form.addRow("端口", self.obs_port)
        form.addRow("密码（OBS 里没设就留空）", self.obs_pass)
        form.addRow("OBS 录制文件夹（可选，用来核对录像）", frow)
        self.obs_auto_record = QCheckBox("进入「代练中」时自动开始录制")
        self.obs_auto_stop = QCheckBox("完成任务时自动停止由本工具开始的录制")
        form.addRow("", self.obs_auto_record)
        form.addRow("", self.obs_auto_stop)
        gv.addLayout(form)
        srow = QHBoxLayout()
        self.obs_status = QLabel()
        self.obs_status.setObjectName("muted")
        self.obs_status.setWordWrap(True)
        reconnect = QPushButton("重新连接")
        reconnect.clicked.connect(self._reconnect)
        srow.addWidget(self.obs_status, 1)
        srow.addWidget(reconnect)
        gv.addLayout(srow)
        help_lab = QLabel("第一次用：OBS 菜单「工具 → WebSocket 服务器设置」→ 勾选「启用 WebSocket 服务器」，端口保持 4455；"
                          "如果那里设了密码，把密码填到上面。")
        help_lab.setObjectName("muted")
        help_lab.setWordWrap(True)
        gv.addWidget(help_lab)
        v.addWidget(g)

        # ---- 热键 ----
        g, gv = _group("全局热键（游戏里也能按）")
        grid = QGridLayout()
        self.key_buttons = {}
        for i, (action, label) in enumerate(HOTKEY_LABELS.items()):
            grid.addWidget(QLabel(label), i, 0)
            btn = KeyButton()
            self.key_buttons[action] = btn
            grid.addWidget(btn, i, 1)
        reset = QPushButton("恢复默认")
        reset.clicked.connect(self._reset_keys)
        grid.addWidget(reset, len(HOTKEY_LABELS), 1)
        gv.addLayout(grid)
        self.key_errors = QLabel()
        self.key_errors.setStyleSheet("color: #f59e0b;")
        self.key_errors.setWordWrap(True)
        gv.addWidget(self.key_errors)
        v.addWidget(g)

        # ---- 立绘 ----
        g, gv = _group("立绘（主窗口侧栏 + 悬浮窗头像）")
        row = QHBoxLayout()
        self.character = QComboBox()
        self.character.setMinimumWidth(170)
        self.character.currentIndexChanged.connect(lambda _i: self._preview_character())
        custom = QPushButton("自定义图片…")
        custom.clicked.connect(self._pick_character)
        row.addWidget(self.character, 1)
        row.addWidget(custom)
        gv.addLayout(row)
        self.char_preview = QLabel()
        self.char_preview.setFixedHeight(120)
        self.char_preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.char_preview.setStyleSheet(f"background: {st.CHARCOAL.name()}; border: 1px solid #191919;")
        gv.addWidget(self.char_preview)
        note = QLabel("内置立绘来自 OpenGameArt 的免费素材（CC0 / CC-BY 4.0，作者与出处见 assets/CREDITS.md）。"
                      "自定义图片请选透明背景的 PNG。")
        note.setObjectName("muted")
        note.setWordWrap(True)
        gv.addWidget(note)
        self.show_art = QCheckBox("主窗口显示立绘侧栏")
        gv.addWidget(self.show_art)
        v.addWidget(g)

        # ---- 其他 ----
        g, gv = _group("其他")
        self.autostart = QCheckBox("开机自动启动")
        self.close_to_tray = QCheckBox("关闭主窗口时缩到托盘（不退出）")
        gv.addWidget(self.autostart)
        gv.addWidget(self.close_to_tray)
        form = QFormLayout()
        orow = QHBoxLayout()
        self.opacity = QSlider(Qt.Orientation.Horizontal)
        self.opacity.setRange(50, 100)
        self.opacity_label = QLabel()
        self.opacity.valueChanged.connect(lambda val: self.opacity_label.setText(f"{val}%"))
        orow.addWidget(self.opacity, 1)
        orow.addWidget(self.opacity_label)
        form.addRow("悬浮窗不透明度", orow)
        self.remind = QSpinBox()
        self.remind.setRange(0, 30)
        self.remind.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)
        self.remind.setSuffix(" 天")
        form.addRow("到期前几天开始提醒", self.remind)
        gv.addLayout(form)
        v.addWidget(g)

        # ---- 数据 ----
        g, gv = _group("数据")
        gv.addWidget(QLabel(f"数据文件：{DATA_FILE}"))
        drow = QHBoxLayout()
        b1 = QPushButton("打开数据文件夹")
        b1.clicked.connect(lambda: capture.open_path(DATA_DIR))
        b2 = QPushButton("备份数据文件…")
        b2.clicked.connect(self._backup)
        drow.addWidget(b1)
        drow.addWidget(b2)
        drow.addStretch(1)
        gv.addLayout(drow)
        demo_note = QLabel("演示数据会生成一组假客户、今天 / 未来 / 历史任务、示例截图和假录像，只用于测试和演示。"
                           "载入前会自动备份当前数据，截图路径临时改到演示文件夹；之后可以点右边按钮恢复。")
        demo_note.setObjectName("muted")
        demo_note.setWordWrap(True)
        gv.addWidget(demo_note)
        drow2 = QHBoxLayout()
        self.demo_btn = QPushButton("载入演示数据…")
        self.demo_btn.clicked.connect(self._load_demo)
        self.demo_restore_btn = QPushButton("恢复演示前的数据")
        self.demo_restore_btn.clicked.connect(self._restore_demo)
        drow2.addWidget(self.demo_btn)
        drow2.addWidget(self.demo_restore_btn)
        drow2.addStretch(1)
        gv.addLayout(drow2)
        test_note = QLabel("想保留现有真实数据、只加一组假数据来测试？点「追加一组测试数据」会在当前数据里追加"
                           "5 个以 [演示] 开头的客户、今天的待办 / 已完成样例（带截图和假录像）以及未来日期的任务，"
                           "不会改动原有客户和任务；追加前自动备份。试完可以点「移除追加的测试数据」只删掉这一组。")
        test_note.setObjectName("muted")
        test_note.setWordWrap(True)
        gv.addWidget(test_note)
        drow3 = QHBoxLayout()
        self.test_append_btn = QPushButton("追加一组测试数据")
        self.test_append_btn.clicked.connect(self._append_test_data)
        self.test_remove_btn = QPushButton("移除追加的测试数据")
        self.test_remove_btn.clicked.connect(self._remove_test_data)
        drow3.addWidget(self.test_append_btn)
        drow3.addWidget(self.test_remove_btn)
        drow3.addStretch(1)
        gv.addLayout(drow3)
        v.addWidget(g)

        bar = QHBoxLayout()
        self.save_btn = QPushButton("保存设置")
        self.save_btn.setProperty("accent", True)
        self.save_btn.clicked.connect(self.apply)
        bar.addStretch(1)
        bar.addWidget(self.save_btn)
        v.addLayout(bar)
        v.addStretch(1)
        self.load()

    # ---------- 读写 ----------
    def refresh(self):
        self.obs_status.setText(self.obs.state_text if self.obs else "OBS 控制不可用")
        self._refresh_demo_buttons()

    def load(self):
        s = self.ctrl.settings
        self.root_path.setText(s["root_path"])
        self.screen.clear()
        self.screen.addItem("鼠标所在的屏幕")
        self.screen.addItems(capture.screen_names())
        cs = s["capture_screen"]
        self.screen.setCurrentIndex(0 if cs == "cursor" else int(cs) + 1)
        self.hide_overlay.setChecked(s["hide_overlay_on_capture"])
        self.auto_copy.setChecked(s["auto_copy_merged"])
        self.obs_enabled.setChecked(s["obs_enabled"])
        self.obs_host.setText(s["obs_host"])
        self.obs_port.setValue(int(s["obs_port"]))
        self.obs_pass.setText(s["obs_password"])
        self.obs_folder.setText(s["obs_folder"])
        self.obs_auto_record.setChecked(s["obs_auto_record"])
        self.obs_auto_stop.setChecked(s["obs_auto_stop"])
        for action, btn in self.key_buttons.items():
            btn._combo = s["hotkeys"].get(action, "")
            btn._stop(btn._combo)
        # 立绘下拉：内置角色 + 可能存在的自定义图片
        self.character.blockSignals(True)
        self.character.clear()
        for key, name, _f, _face in assets.characters():
            self.character.addItem(f"{name}", key)
        cur = assets.current_character(s)
        builtin = [k for k, *_ in assets.characters()]
        if cur not in builtin and os.path.isfile(cur):
            self.character.addItem(f"自定义：{os.path.basename(cur)}", cur)
        elif cur not in builtin:
            cur = assets.DEFAULT_CHARACTER
        idx = self.character.findData(cur)
        self.character.setCurrentIndex(max(0, idx))
        self.character.blockSignals(False)
        self._preview_character()
        self.autostart.setChecked(is_autostart())
        self.close_to_tray.setChecked(s["close_to_tray"])
        self.show_art.setChecked(bool(s.get("show_art", True)))
        self.opacity.setValue(int(float(s["overlay_opacity"]) * 100))
        self.opacity_label.setText(f"{self.opacity.value()}%")
        self.remind.setValue(int(s["remind_expire_days"]))
        self._refresh_demo_buttons()
        self.refresh()

    def apply(self):
        cs = "cursor" if self.screen.currentIndex() <= 0 else str(self.screen.currentIndex() - 1)
        values = {
            "root_path": self.root_path.text().strip() or self.ctrl.settings["root_path"],
            "capture_screen": cs,
            "hide_overlay_on_capture": self.hide_overlay.isChecked(),
            "auto_copy_merged": self.auto_copy.isChecked(),
            "obs_enabled": self.obs_enabled.isChecked(),
            "obs_host": self.obs_host.text().strip() or "127.0.0.1",
            "obs_port": self.obs_port.value(),
            "obs_password": self.obs_pass.text(),
            "obs_folder": self.obs_folder.text().strip(),
            "obs_auto_record": self.obs_auto_record.isChecked(),
            "obs_auto_stop": self.obs_auto_stop.isChecked(),
            "hotkeys": {a: b.combo() for a, b in self.key_buttons.items()},
            "character": self.character.currentData() or "",
            "close_to_tray": self.close_to_tray.isChecked(),
            "show_art": self.show_art.isChecked(),
            "overlay_opacity": self.opacity.value() / 100,
            "remind_expire_days": self.remind.value(),
        }
        self.ctrl.store.set_settings(values)
        try:
            set_autostart(self.autostart.isChecked())
        except OSError as e:
            self.ctrl.toast.emit("warn", f"设置开机自启失败：{e}")
        errors = self.hotkeys.register(values["hotkeys"])
        self.key_errors.setText("；".join(f"{HOTKEY_LABELS[k]}：{v}" for k, v in errors.items()) if errors else "")
        if self.obs:
            self.obs.configure(values["obs_enabled"], values["obs_host"], values["obs_port"], values["obs_password"])
        self.ctrl.overlay_changed.emit()
        self.ctrl.toast.emit("info", "设置已保存" + ("（有热键没注册上）" if errors else ""))

    # ---------- 小动作 ----------
    def _preview_character(self):
        key = self.character.currentData()
        pm = assets.character_pixmap(key, height=110)
        face = assets.avatar(key, 40)
        if not pm.isNull():
            canvas = QPixmap(pm.width() + 60, 120)
            canvas.fill(st.CHARCOAL)
            p = QPainter(canvas)
            p.drawPixmap(0, 10, pm)
            p.drawPixmap(pm.width() + 8, 40, face)
            p.end()
            self.char_preview.setPixmap(canvas)
        else:
            self.char_preview.setPixmap(face)

    def _pick_character(self):
        path, _ = QFileDialog.getOpenFileName(self, "选择立绘图片", "", "图片 (*.png *.webp)")
        if not path:
            return
        if QPixmap(path).isNull():
            self.ctrl.toast.emit("warn", "这个文件读不出来，请换一张 PNG")
            return
        self.character.blockSignals(True)
        if self.character.itemData(self.character.count() - 1) not in [k for k, *_ in assets.characters()]:
            self.character.removeItem(self.character.count() - 1)
        self.character.addItem(f"自定义：{os.path.basename(path)}", path)
        self.character.setCurrentIndex(self.character.count() - 1)
        self.character.blockSignals(False)
        self._preview_character()
        self.ctrl.toast.emit("info", "记得点「保存设置」")

    def _browse_root(self):
        d = pick_dir(self, "选择截图保存路径", self.root_path.text())
        if d:
            self.root_path.setText(d)

    def _browse_obs(self):
        d = pick_dir(self, "选择 OBS 录制文件夹", self.obs_folder.text())
        if d:
            self.obs_folder.setText(d)

    # ---------- 演示数据 ----------
    def _refresh_demo_buttons(self):
        self.demo_restore_btn.setEnabled(bool(demo.demo_backup_info(self.ctrl.store.path)))
        self.test_remove_btn.setEnabled(bool(demo.local_demo_info(self.ctrl.store.path)))

    def _load_demo(self):
        if not ask_yes(self, "载入演示数据",
                       "会先把当前数据备份到数据文件夹的 backups 下，再换成一整套演示数据"
                       "（客户、今天 / 未来 / 历史任务、示例截图和假录像）。\n"
                       "当前界面会立即刷新，截图保存路径会临时改到演示文件夹。确定继续？"):
            return
        try:
            info = self.ctrl.load_demo()
        except Exception as e:
            self.ctrl.toast.emit("error", f"载入演示数据失败：{e}")
            return
        self.load()
        self.ctrl.overlay_changed.emit()
        self.ctrl.toast.emit("done", f"演示数据已载入，截图 / 录像在：{info['root_dir']}")

    def _restore_demo(self):
        if not demo.demo_backup_info(self.ctrl.store.path):
            return
        if not ask_yes(self, "恢复演示前的数据",
                       "确定恢复为载入演示数据之前的真实数据吗？演示期间新做的改动会丢失。"):
            return
        try:
            ok = self.ctrl.restore_demo()
        except Exception as e:
            self.ctrl.toast.emit("error", f"恢复数据失败：{e}")
            return
        self.load()
        self.ctrl.overlay_changed.emit()
        self.ctrl.toast.emit("done" if ok else "warn", "已恢复演示前的数据" if ok else "没有找到可恢复的备份")

    def _append_test_data(self):
        if not ask_yes(self, "追加一组测试数据",
                       "会在当前数据里追加一组以 [演示] 开头的客户、今天的待办 / 已完成样例和未来日期的任务，"
                       "不会替换你原来的数据；追加前会自动备份。\n当前界面会立即刷新，确定继续？"):
            return
        try:
            info = self.ctrl.append_test_data()
        except Exception as e:
            self.ctrl.toast.emit("error", f"追加测试数据失败：{e}")
            return
        self.load()
        self.ctrl.toast.emit("done", f"已追加测试数据（原数据已备份：{info.get('backup') or '无'}）")

    def _remove_test_data(self):
        if not demo.local_demo_info(self.ctrl.store.path):
            return
        if not ask_yes(self, "移除追加的测试数据",
                       "只会删除以 [演示] 开头的测试客户、临时任务、样例任务和演示文件，你原来的数据会保留。确定移除？"):
            return
        try:
            info = self.ctrl.remove_test_data()
        except Exception as e:
            self.ctrl.toast.emit("error", f"移除测试数据失败：{e}")
            return
        self.load()
        self.ctrl.toast.emit("done", f"已移除追加的测试数据（客户 {info.get('customers', 0)}、任务 {info.get('tasks', 0)}）")

    def _reconnect(self):
        if self.obs:
            self.obs.configure(self.obs_enabled.isChecked(), self.obs_host.text(), self.obs_port.value(),
                               self.obs_pass.text())
            self.ctrl.toast.emit("info", "正在连接 OBS…")

    def _reset_keys(self):
        for action, combo in DEFAULT_HOTKEYS.items():
            self.key_buttons[action]._combo = combo
            self.key_buttons[action]._stop(combo)

    def _backup(self):
        if not os.path.exists(DATA_FILE):
            self.ctrl.toast.emit("warn", "还没有数据文件")
            return
        path = pick_save_path(self, "备份数据文件", os.path.join(
            os.path.expanduser("~"), f"{APP_NAME}-备份.json"), "JSON (*.json)")
        if path:
            shutil.copyfile(DATA_FILE, path)
            self.ctrl.toast.emit("info", f"已备份到 {path}")
