"""设置页：外观、截图与录屏、热键、通用与数据。"""
import os
import shutil

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QKeySequence, QPixmap
from PySide6.QtWidgets import (QAbstractSpinBox, QCheckBox, QComboBox, QFileDialog, QFormLayout, QGridLayout,
                               QGroupBox, QHBoxLayout, QLabel, QLineEdit, QPushButton, QScrollArea, QSlider,
                               QSpinBox, QTabWidget, QVBoxLayout, QWidget)

from app import capture, demo
from app.autostart import is_autostart, set_autostart
from app.constants import APP_NAME, DEFAULT_HOTKEYS, DATA_DIR, DATA_FILE, HOTKEY_LABELS, default_settings
from . import assets
from .shell import ask_yes, pick_dir, pick_save_path

try:
    from .background import BG_PRESETS, custom_bg_dir
except ImportError:
    BG_PRESETS = [("meadow", "晨光绿意"), ("mist", "薄荷薄雾"), ("plain", "奶白极简")]

    def custom_bg_dir():
        return os.path.join(DATA_DIR, "backgrounds")


TAB_KEYS = {"appearance": 0, "capture": 1, "hotkeys": 2, "general": 3}


def _group(title):
    g = QGroupBox(title)
    v = QVBoxLayout(g)
    v.setSpacing(8)
    return g, v


def _scroll_page():
    scroll = QScrollArea()
    scroll.setWidgetResizable(True)
    scroll.setFrameShape(QScrollArea.Shape.NoFrame)
    page = QWidget(objectName="transparentContainer")
    layout = QVBoxLayout(page)
    layout.setContentsMargins(2, 4, 8, 8)
    layout.setSpacing(12)
    scroll.setWidget(page)
    return scroll, layout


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
        self._loading = False
        self._bg_image = ""
        self._bg_preset = "meadow"

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(10)

        self.settings_tabs = QTabWidget()
        self.settings_tabs.setObjectName("settingsTabs")
        self.settings_tabs.setStyleSheet("QTabWidget::pane { border: none; background: transparent; }")
        outer.addWidget(self.settings_tabs, 1)

        # 外观
        page, v = _scroll_page()
        bg_group, bgv = _group("背景")
        bg_row = QHBoxLayout()
        self.bg_combo = QComboBox()
        for key, name in BG_PRESETS:
            self.bg_combo.addItem(name, key)
        self.bg_combo.setMinimumWidth(170)
        self.bg_combo.currentIndexChanged.connect(self._on_bg_combo_changed)
        bg_browse = QPushButton("选择图片…")
        bg_browse.clicked.connect(self._pick_bg_image)
        bg_reset = QPushButton("恢复内置背景")
        bg_reset.clicked.connect(self._reset_bg_preset)
        bg_row.addWidget(self.bg_combo, 1)
        bg_row.addWidget(bg_browse)
        bg_row.addWidget(bg_reset)
        bgv.addLayout(bg_row)
        self.bg_image_label = QLabel()
        self.bg_image_label.setObjectName("muted")
        self.bg_image_label.setWordWrap(True)
        bgv.addWidget(self.bg_image_label)

        bg_form = QFormLayout()
        bg_form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft)
        dim_row = QHBoxLayout()
        self.bg_dim = QSlider(Qt.Orientation.Horizontal)
        self.bg_dim.setRange(0, 60)
        self.bg_dim_label = QLabel("30%")
        self.bg_dim_label.setMinimumWidth(42)
        self.bg_dim.valueChanged.connect(self._on_bg_dim_changed)
        dim_row.addWidget(self.bg_dim, 1)
        dim_row.addWidget(self.bg_dim_label)
        bg_form.addRow("浅色遮罩", dim_row)

        blur_row = QHBoxLayout()
        self.bg_blur = QSlider(Qt.Orientation.Horizontal)
        self.bg_blur.setRange(0, 20)
        self.bg_blur_label = QLabel("8 px")
        self.bg_blur_label.setMinimumWidth(42)
        self.bg_blur.valueChanged.connect(self._on_bg_blur_changed)
        blur_row.addWidget(self.bg_blur, 1)
        blur_row.addWidget(self.bg_blur_label)
        bg_form.addRow("背景模糊", blur_row)
        bgv.addLayout(bg_form)
        bg_tip = QLabel("浅色遮罩越高背景越浅；调整会立即预览，点「保存设置」后长期生效。")
        bg_tip.setObjectName("muted")
        bg_tip.setWordWrap(True)
        bgv.addWidget(bg_tip)
        v.addWidget(bg_group)

        art_group, artv = _group("角色立绘")
        row = QHBoxLayout()
        self.character = QComboBox()
        self.character.setMinimumWidth(170)
        self.character.currentIndexChanged.connect(self._on_character_changed)
        custom = QPushButton("自定义图片…")
        custom.clicked.connect(self._pick_character)
        row.addWidget(self.character, 1)
        row.addWidget(custom)
        artv.addLayout(row)
        preview_row = QHBoxLayout()
        self.char_preview = QLabel()
        self.char_preview.setFixedSize(320, 176)
        self.char_preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.char_preview.setStyleSheet("background: #F0F7F2; border: 1px solid #D6EBDD; border-radius: 10px;")
        preview_row.addWidget(self.char_preview)
        preview_side = QVBoxLayout()
        preview_hint = QLabel("左：主窗口立绘\n右：悬浮窗圆形头像")
        preview_hint.setObjectName("muted")
        preview_hint.setWordWrap(True)
        preview_side.addWidget(preview_hint)
        self.show_art = QCheckBox("主窗口显示角色侧栏")
        self.show_art.toggled.connect(self._emit_preview)
        preview_side.addWidget(self.show_art)
        preview_side.addStretch(1)
        preview_row.addLayout(preview_side, 1)
        artv.addLayout(preview_row)
        note = QLabel("默认「青栀」为本机 ComfyUI 生成的绿色女仆半身像；也可点「自定义图片…」换自己的 PNG / WebP 立绘。")
        note.setObjectName("muted")
        note.setWordWrap(True)
        artv.addWidget(note)

        v.addWidget(art_group)

        motion_group, mv = _group("动效")
        self.motion_enabled = QCheckBox("启用界面与立绘动效（页面过渡、呼吸浮动、进度动画等）")
        self.motion_enabled.toggled.connect(self._emit_preview)
        mv.addWidget(self.motion_enabled)
        v.addWidget(motion_group)
        v.addStretch(1)
        self.settings_tabs.addTab(page, "外观")

        # 截图与录屏
        page, v = _scroll_page()
        g, gv = _group("截图与文件")
        form = QFormLayout()
        self.root_path = QLineEdit()
        browse = QPushButton("浏览…")
        browse.clicked.connect(self._browse_root)
        row = QHBoxLayout()
        row.addWidget(self.root_path, 1)
        row.addWidget(browse)
        form.addRow("保存路径（按任务分文件夹）", row)
        self.screen = QComboBox()
        form.addRow("截屏范围", self.screen)
        self.hide_overlay = QCheckBox("截图瞬间自动隐藏悬浮窗")
        self.auto_copy = QCheckBox("合并长图后自动复制到剪贴板")
        form.addRow("", self.hide_overlay)
        form.addRow("", self.auto_copy)
        gv.addLayout(form)
        v.addWidget(g)

        g, gv = _group("录屏（OBS）")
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
        form.addRow("密码", self.obs_pass)
        form.addRow("录制文件夹（可选，用于核对录像）", frow)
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
        help_lab = QLabel("首次使用：在 OBS「工具 → WebSocket 服务器设置」启用服务（默认端口 4455），若设置了密码请填入上方。")
        help_lab.setObjectName("muted")
        help_lab.setWordWrap(True)
        help_lab.setToolTip("密码留空表示 OBS 未设置密码；开启 OBS 控制后本工具可自动开始和停止录制。")
        gv.addWidget(help_lab)
        v.addWidget(g)
        v.addStretch(1)
        self.settings_tabs.addTab(page, "截图与录屏")

        # 热键
        page, v = _scroll_page()
        g, gv = _group("全局热键（游戏内也可使用）")
        grid = QGridLayout()
        grid.setColumnStretch(2, 1)
        grid.setHorizontalSpacing(16)
        grid.setVerticalSpacing(10)
        self.key_buttons = {}
        for i, (action, label) in enumerate(HOTKEY_LABELS.items()):
            label_w = QLabel(label)
            label_w.setWordWrap(True)
            grid.addWidget(label_w, i, 0)
            btn = KeyButton()
            self.key_buttons[action] = btn
            grid.addWidget(btn, i, 1)
        reset = QPushButton("恢复默认")
        reset.clicked.connect(self._reset_keys)
        grid.addWidget(reset, len(HOTKEY_LABELS), 1, Qt.AlignmentFlag.AlignLeft)
        gv.addLayout(grid)
        self.key_errors = QLabel()
        self.key_errors.setStyleSheet("color: #D97706;")
        self.key_errors.setWordWrap(True)
        gv.addWidget(self.key_errors)
        key_tip = QLabel("点击按键框后按下新组合键，Esc 取消；修改后点底部「保存设置」生效。")
        key_tip.setObjectName("muted")
        gv.addWidget(key_tip)
        v.addWidget(g)
        v.addStretch(1)
        self.settings_tabs.addTab(page, "热键")

        # 通用与数据
        page, v = _scroll_page()
        g, gv = _group("通用")
        self.autostart = QCheckBox("开机自动启动")
        self.close_to_tray = QCheckBox("关闭主窗口时缩到托盘（不退出）")
        gv.addWidget(self.autostart)
        gv.addWidget(self.close_to_tray)
        form = QFormLayout()
        orow = QHBoxLayout()
        self.opacity = QSlider(Qt.Orientation.Horizontal)
        self.opacity.setRange(50, 100)
        self.opacity_label = QLabel()
        self.opacity_label.setMinimumWidth(42)
        self.opacity.valueChanged.connect(lambda val: self.opacity_label.setText(f"{val}%"))
        orow.addWidget(self.opacity, 1)
        orow.addWidget(self.opacity_label)
        form.addRow("悬浮窗不透明度", orow)
        self.remind = QSpinBox()
        self.remind.setRange(0, 30)
        self.remind.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)
        self.remind.setSuffix(" 天")
        form.addRow("到期提醒（提前天数）", self.remind)
        gv.addLayout(form)
        v.addWidget(g)

        g, gv = _group("数据与备份")
        data_path = QLabel(f"数据文件：{DATA_FILE}")
        data_path.setObjectName("muted")
        data_path.setWordWrap(True)
        data_path.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        gv.addWidget(data_path)
        drow = QHBoxLayout()
        b1 = QPushButton("打开数据文件夹")
        b1.clicked.connect(lambda: capture.open_path(DATA_DIR))
        b2 = QPushButton("备份数据文件…")
        b2.clicked.connect(self._backup)
        drow.addWidget(b1)
        drow.addWidget(b2)
        drow.addStretch(1)
        gv.addLayout(drow)
        demo_note = QLabel("演示与测试操作前会自动备份；追加测试只新增带 [演示] 标记的客户与任务。")
        demo_note.setObjectName("muted")
        demo_note.setWordWrap(True)
        gv.addWidget(demo_note)
        drow2 = QHBoxLayout()
        self.demo_btn = QPushButton("载入演示数据…")
        self.demo_btn.setToolTip("备份后换成整套演示客户、任务、截图和假录像，可再恢复演示前数据。")
        self.demo_btn.clicked.connect(self._load_demo)
        self.demo_restore_btn = QPushButton("恢复演示前的数据")
        self.demo_restore_btn.clicked.connect(self._restore_demo)
        drow2.addWidget(self.demo_btn)
        drow2.addWidget(self.demo_restore_btn)
        drow2.addStretch(1)
        gv.addLayout(drow2)
        drow3 = QHBoxLayout()
        self.test_append_btn = QPushButton("追加一组测试数据")
        self.test_append_btn.setToolTip("保留现有数据，追加一批 [演示] 客户、样例任务、截图和假录像。")
        self.test_append_btn.clicked.connect(self._append_test_data)
        self.test_remove_btn = QPushButton("移除追加的测试数据")
        self.test_remove_btn.clicked.connect(self._remove_test_data)
        drow3.addWidget(self.test_append_btn)
        drow3.addWidget(self.test_remove_btn)
        drow3.addStretch(1)
        gv.addLayout(drow3)
        v.addWidget(g)
        v.addStretch(1)
        self.settings_tabs.addTab(page, "通用与数据")

        bar = QHBoxLayout()
        self.reset_appearance_btn = QPushButton("恢复默认外观")
        self.reset_appearance_btn.clicked.connect(self._reset_appearance)
        bar.addWidget(self.reset_appearance_btn)
        bar.addStretch(1)
        self.save_btn = QPushButton("保存设置")
        self.save_btn.setProperty("accent", True)
        self.save_btn.clicked.connect(self.apply)
        bar.addWidget(self.save_btn)
        outer.addLayout(bar)

        self.load()

    def select_tab(self, key):
        if key in TAB_KEYS:
            self.settings_tabs.setCurrentIndex(TAB_KEYS[key])

    # ---------- 读写 ----------
    def refresh(self):
        self.obs_status.setText(self.obs.state_text if self.obs else "OBS 控制不可用")
        self._refresh_demo_buttons()

    def load(self):
        s = self.ctrl.settings
        self._loading = True
        try:
            self.root_path.setText(s["root_path"])
            self.screen.blockSignals(True)
            self.screen.clear()
            self.screen.addItem("鼠标所在的屏幕")
            self.screen.addItems(capture.screen_names())
            cs = s["capture_screen"]
            self.screen.setCurrentIndex(0 if cs == "cursor" else int(cs) + 1)
            self.screen.blockSignals(False)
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

            self.character.blockSignals(True)
            self.character.clear()
            for key, name, _f, _face in assets.characters():
                self.character.addItem(name, key)
            cur = assets.current_character(s)
            builtin = [k for k, *_ in assets.characters()]
            if cur not in builtin and os.path.isfile(cur):
                self.character.addItem(f"自定义：{os.path.basename(cur)}", cur)
            elif cur not in builtin:
                cur = assets.DEFAULT_CHARACTER
            idx = self.character.findData(cur)
            self.character.setCurrentIndex(max(0, idx))
            self.character.blockSignals(False)

            self._bg_image = s.get("bg_image") or ""
            self._bg_preset = s.get("bg_preset") or "meadow"
            self._reload_bg_combo()
            self.bg_dim.setValue(int(s.get("bg_dim", 30)))
            self.bg_dim_label.setText(f"{self.bg_dim.value()}%")
            self.bg_blur.setValue(int(s.get("bg_blur", 8)))
            self.bg_blur_label.setText(f"{self.bg_blur.value()} px")
            self.motion_enabled.setChecked(bool(s.get("motion_enabled", True)))

            self.autostart.setChecked(is_autostart())
            self.close_to_tray.setChecked(s["close_to_tray"])
            self.show_art.setChecked(bool(s.get("show_art", True)))
            self.opacity.setValue(int(float(s["overlay_opacity"]) * 100))
            self.opacity_label.setText(f"{self.opacity.value()}%")
            self.remind.setValue(int(s["remind_expire_days"]))
            self.key_errors.clear()
        finally:
            self._loading = False
        self._preview_character()
        self._update_bg_label()
        self._refresh_demo_buttons()
        self.refresh()

    def apply(self):
        cs = "cursor" if self.screen.currentIndex() <= 0 else str(self.screen.currentIndex() - 1)
        custom_bg = self.bg_combo.currentData() == "custom"
        values = {
            "root_path": self.root_path.text().strip() or self.ctrl.settings["root_path"],
            "capture_screen": cs,
            "hide_overlay_on_capture": self.hide_overlay.isChecked(),
            "auto_copy_merged": self.auto_copy.isChecked(),
            "click_through": self.ctrl.settings.get("click_through", False),
            "obs_enabled": self.obs_enabled.isChecked(),
            "obs_host": self.obs_host.text().strip() or "127.0.0.1",
            "obs_port": self.obs_port.value(),
            "obs_password": self.obs_pass.text(),
            "obs_folder": self.obs_folder.text().strip(),
            "obs_auto_record": self.obs_auto_record.isChecked(),
            "obs_auto_stop": self.obs_auto_stop.isChecked(),
            "hotkeys": {a: b.combo() for a, b in self.key_buttons.items()},
            "character": self.character.currentData() or "",
            "autostart": self.autostart.isChecked(),
            "close_to_tray": self.close_to_tray.isChecked(),
            "show_art": self.show_art.isChecked(),
            "overlay_opacity": self.opacity.value() / 100,
            "remind_expire_days": self.remind.value(),
            "bg_preset": self._selected_bg_preset(),
            "bg_image": self._bg_image if custom_bg else "",
            "bg_dim": self.bg_dim.value(),
            "bg_blur": self.bg_blur.value(),
            "motion_enabled": self.motion_enabled.isChecked(),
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
        win = self.window()
        if hasattr(win, "clear_appearance_preview"):
            win.clear_appearance_preview()
        self.ctrl.overlay_changed.emit()
        self.ctrl.toast.emit("info", "设置已保存" + ("（有热键没注册上）" if errors else ""))

    # ---------- 外观预览 ----------
    def _selected_bg_preset(self):
        data = self.bg_combo.currentData()
        return self._bg_preset if data == "custom" or not data else data

    def _reload_bg_combo(self):
        self.bg_combo.blockSignals(True)
        self.bg_combo.clear()
        for key, name in BG_PRESETS:
            self.bg_combo.addItem(name, key)
        if self._bg_image:
            self.bg_combo.addItem(f"自定义图片：{os.path.basename(self._bg_image)}", "custom")
            idx = self.bg_combo.findData("custom")
        else:
            idx = self.bg_combo.findData(self._bg_preset)
        self.bg_combo.setCurrentIndex(max(0, idx))
        self.bg_combo.blockSignals(False)
        if self.bg_combo.currentData() != "custom":
            self._bg_preset = self.bg_combo.currentData() or "meadow"

    def _update_bg_label(self):
        if self.bg_combo.currentData() == "custom" and self._bg_image:
            state = "已选择" if os.path.isfile(self._bg_image) else "文件不存在"
            self.bg_image_label.setText(f"自定义背景（{state}）：{self._bg_image}")
            self.bg_image_label.setToolTip(self._bg_image)
        else:
            self.bg_image_label.setText("当前使用内置背景预设")
            self.bg_image_label.setToolTip("")

    def _emit_preview(self, *_args):
        if self._loading:
            return
        values = {
            "bg_preset": self._selected_bg_preset(),
            "bg_image": self._bg_image if self.bg_combo.currentData() == "custom" else "",
            "bg_dim": self.bg_dim.value(),
            "bg_blur": self.bg_blur.value(),
            "motion_enabled": self.motion_enabled.isChecked(),
            "character": self.character.currentData() or assets.DEFAULT_CHARACTER,
            "show_art": self.show_art.isChecked(),
        }
        win = self.window()
        if hasattr(win, "preview_appearance"):
            win.preview_appearance(values)

    def _on_bg_combo_changed(self, _index):
        data = self.bg_combo.currentData()
        if data != "custom" and data:
            self._bg_preset = data
        self._update_bg_label()
        self._emit_preview()

    def _on_bg_dim_changed(self, value):
        self.bg_dim_label.setText(f"{value}%")
        self._emit_preview()

    def _on_bg_blur_changed(self, value):
        self.bg_blur_label.setText(f"{value} px")
        self._emit_preview()

    def _on_character_changed(self, _index):
        self._preview_character()
        self._emit_preview()

    def _pick_bg_image(self):
        path, _ = QFileDialog.getOpenFileName(self, "选择背景图片", "", "图片 (*.png *.jpg *.jpeg *.webp)")
        if not path:
            return
        if QPixmap(path).isNull():
            self.ctrl.toast.emit("warn", "这个背景图片读不出来，请换一张 PNG / JPG / WebP")
            return
        folder = custom_bg_dir()
        ext = os.path.splitext(path)[1].lower() or ".png"
        target = os.path.join(folder, f"custom_bg{ext}")
        try:
            os.makedirs(folder, exist_ok=True)
            same = os.path.normcase(os.path.abspath(path)) == os.path.normcase(os.path.abspath(target))
            if not same:
                shutil.copyfile(path, target)
        except OSError as e:
            self.ctrl.toast.emit("warn", f"复制背景图片失败：{e}")
            return
        self._bg_image = target
        self.bg_combo.blockSignals(True)
        idx = self.bg_combo.findData("custom")
        label = f"自定义图片：{os.path.basename(target)}"
        if idx < 0:
            self.bg_combo.addItem(label, "custom")
            idx = self.bg_combo.count() - 1
        else:
            self.bg_combo.setItemText(idx, label)
        self.bg_combo.setCurrentIndex(idx)
        self.bg_combo.blockSignals(False)
        self._update_bg_label()
        self._emit_preview()
        self.ctrl.toast.emit("info", "已选择自定义背景，点「保存设置」后长期生效")

    def _reset_bg_preset(self):
        idx = self.bg_combo.findData(self._bg_preset if self.bg_combo.currentData() == "custom" else "meadow")
        if idx < 0:
            idx = 0
        self.bg_combo.setCurrentIndex(idx)
        self._update_bg_label()
        self._emit_preview()

    def _reset_appearance(self):
        defaults = default_settings()
        self._loading = True
        try:
            self._bg_image = ""
            self._bg_preset = defaults.get("bg_preset", "meadow")
            self.bg_combo.blockSignals(True)
            self.bg_combo.clear()
            for key, name in BG_PRESETS:
                self.bg_combo.addItem(name, key)
            idx = self.bg_combo.findData(self._bg_preset)
            self.bg_combo.setCurrentIndex(max(0, idx))
            self.bg_combo.blockSignals(False)
            self.bg_dim.setValue(int(defaults.get("bg_dim", 30)))
            self.bg_blur.setValue(int(defaults.get("bg_blur", 8)))
            self.bg_dim_label.setText(f"{self.bg_dim.value()}%")
            self.bg_blur_label.setText(f"{self.bg_blur.value()} px")
            self.motion_enabled.setChecked(bool(defaults.get("motion_enabled", True)))
            char = defaults.get("character") or assets.DEFAULT_CHARACTER
            idx = self.character.findData(char)
            self.character.setCurrentIndex(max(0, idx))
            self.show_art.setChecked(bool(defaults.get("show_art", True)))
        finally:
            self._loading = False
        self._preview_character()
        self._update_bg_label()
        self._emit_preview()
        self.ctrl.toast.emit("info", "外观已恢复默认值，点「保存设置」后生效")

    # ---------- 小动作 ----------
    def _preview_character(self):
        from PySide6.QtGui import QPainter
        key = self.character.currentData()
        pm = assets.character_pixmap(key, height=160)
        face = assets.avatar(key, 68)
        canvas = QPixmap(318, 174)
        canvas.fill(Qt.GlobalColor.transparent)
        p = QPainter(canvas)
        if not pm.isNull():
            p.drawPixmap(36, (174 - pm.height()) // 2, pm)
        if not face.isNull():
            p.drawPixmap(196, (174 - 68) // 2, face)
        p.end()
        self.char_preview.setPixmap(canvas)
        self.char_preview.setToolTip(f"当前立绘：{self.character.currentText()}")

    def _pick_character(self):
        path, _ = QFileDialog.getOpenFileName(self, "选择立绘图片", "", "图片 (*.png *.webp)")
        if not path:
            return
        if QPixmap(path).isNull():
            self.ctrl.toast.emit("warn", "这个文件读不出来，请换一张 PNG")
            return
        builtin = [k for k, *_ in assets.characters()]
        self.character.blockSignals(True)
        for i in reversed(range(self.character.count())):
            if self.character.itemData(i) not in builtin:
                self.character.removeItem(i)
        self.character.addItem(f"自定义：{os.path.basename(path)}", path)
        self.character.setCurrentIndex(self.character.count() - 1)
        self.character.blockSignals(False)
        self._preview_character()
        self._emit_preview()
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
