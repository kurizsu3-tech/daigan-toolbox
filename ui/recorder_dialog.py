"""内置录屏参数面板（主设置页与悬浮窗右键弹窗共用）及录屏设置对话框。"""
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QFormLayout, QGroupBox, QHBoxLayout, QLabel,
                              QPushButton, QStackedWidget, QVBoxLayout, QWidget)

from app import capture
from app.recorder import (ANTI_CHEAT_TIPS, ENCODER_PRESETS, QUALITY_PRESETS, REC_GAME, REC_MONITOR, REC_REGION,
                          REC_WINDOW, SOURCE_LABELS, builtin_recorder_available, enum_windows, find_ffmpeg)


class RecorderOptionsWidget(QWidget):
    def __init__(self, ctrl, parent=None):
        super().__init__(parent)
        self.ctrl = ctrl
        self._region = None
        self._loading = False

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(8)

        top_form = QFormLayout()
        self.engine = QComboBox()
        self.engine.addItem("OBS 录制（需本机打开 OBS 并启用 WebSocket）", "obs")
        self.engine.addItem("内置录屏（免 OBS，本地编码 MP4）", "builtin")
        self.engine.currentIndexChanged.connect(self._on_engine_changed)
        top_form.addRow("录屏引擎", self.engine)
        outer.addLayout(top_form)

        self.engine_status = QLabel()
        self.engine_status.setWordWrap(True)
        self.engine_status.setStyleSheet("color: #6E7D74; font-size: 12px;")
        outer.addWidget(self.engine_status)

        self.builtin_group = QGroupBox("内置录屏参数")
        gv = QVBoxLayout(self.builtin_group)
        form = QFormLayout()

        src_row = QHBoxLayout()
        self.source = QComboBox()
        for key in (REC_REGION, REC_WINDOW, REC_GAME, REC_MONITOR):
            self.source.addItem(SOURCE_LABELS[key], key)
        self.source.currentIndexChanged.connect(self._on_source_changed)
        src_row.addWidget(self.source, 1)
        form.addRow("录制范围", src_row)

        self.pages = QStackedWidget()
        form.addRow(self.pages)

        # 0 框选区域
        region_w = QWidget()
        rv = QVBoxLayout(region_w)
        rv.setContentsMargins(0, 0, 0, 0)
        self.region_lab = QLabel()
        self.region_lab.setWordWrap(True)
        self.region_ask = QCheckBox("每次开录前都重新框选区域")
        pick_btn = QPushButton("框选录制区域…")
        pick_btn.clicked.connect(self._pick_region)
        rrow = QHBoxLayout()
        rrow.addWidget(pick_btn)
        rrow.addWidget(self.region_ask, 1)
        rv.addLayout(rrow)
        rv.addWidget(self.region_lab)
        self.pages.addWidget(region_w)

        # 1 选择窗口
        win_w = QWidget()
        wv = QVBoxLayout(win_w)
        wv.setContentsMargins(0, 0, 0, 0)
        self.win_combo = QComboBox()
        win_refresh = QPushButton("刷新窗口")
        win_refresh.clicked.connect(lambda: self._fill_windows(self.win_combo, False))
        wrow = QHBoxLayout()
        wrow.addWidget(self.win_combo, 1)
        wrow.addWidget(win_refresh)
        wv.addLayout(wrow)
        whint = QLabel("录制时跟随窗口位置移动；窗口被最小化时暂用最后一帧补时，不会生成花屏。")
        whint.setWordWrap(True)
        whint.setStyleSheet("color: #6E7D74; font-size: 11px;")
        wv.addWidget(whint)
        self.pages.addWidget(win_w)

        # 2 选择游戏
        game_w = QWidget()
        gamev = QVBoxLayout(game_w)
        gamev.setContentsMargins(0, 0, 0, 0)
        self.game_filter = QComboBox()
        self.game_filter.addItem("游戏候选窗口（已排除浏览器/办公软件）", False)
        self.game_filter.addItem("全部可见窗口", True)
        self.game_filter.currentIndexChanged.connect(
            lambda _i: self._fill_windows(self.game_combo, bool(self.game_filter.currentData())))
        grow = QHBoxLayout()
        game_refresh = QPushButton("刷新")
        game_refresh.clicked.connect(
            lambda: self._fill_windows(self.game_combo, bool(self.game_filter.currentData())))
        self.game_combo = QComboBox()
        grow.addWidget(self.game_filter, 1)
        grow.addWidget(self.game_combo, 2)
        grow.addWidget(game_refresh)
        gamev.addLayout(grow)
        anti = QLabel(ANTI_CHEAT_TIPS)
        anti.setWordWrap(True)
        anti.setStyleSheet("color: #5A6A61; font-size: 11px; background: #F2F8F4; border-radius: 6px; padding: 6px;")
        gamev.addWidget(anti)
        self.pages.addWidget(game_w)

        # 3 显示器
        mon_w = QWidget()
        mv = QVBoxLayout(mon_w)
        mv.setContentsMargins(0, 0, 0, 0)
        self.mon_combo = QComboBox()
        mv.addWidget(self.mon_combo)
        mhint = QLabel("录制整台显示器的画面（无边框/窗口化游戏推荐使用）。")
        mhint.setStyleSheet("color: #6E7D74; font-size: 11px;")
        mv.addWidget(mhint)
        self.pages.addWidget(mon_w)

        self.quality = QComboBox()
        for key, p in QUALITY_PRESETS.items():
            self.quality.addItem(p["label"], key)
        form.addRow("清晰度", self.quality)

        self.encoder = QComboBox()
        for key, p in ENCODER_PRESETS.items():
            self.encoder.addItem(p["label"], key)
        form.addRow("编码器", self.encoder)

        self.fps = QComboBox()
        for v, label in ((15, "15 帧（最省 CPU / 体积）"), (24, "24 帧（电影感）"),
                         (30, "30 帧（推荐）"), (60, "60 帧（高帧率，文件更大）")):
            self.fps.addItem(label, v)
        form.addRow("帧率", self.fps)

        self.hide_overlay = QCheckBox("内置录制时将悬浮窗设为透明（避免工具箱入镜）")
        self.auto_record = QCheckBox("内置录屏：进入「代练中」时自动开始录制（完成/中断自动停止）")
        form.addRow("", self.hide_overlay)
        form.addRow("", self.auto_record)
        gv.addLayout(form)
        outer.addWidget(self.builtin_group)
        self._on_engine_changed()

    def _on_engine_changed(self, *_args):
        is_builtin = self.engine.currentData() == "builtin"
        self.builtin_group.setEnabled(is_builtin)
        ff = find_ffmpeg(self.ctrl.settings)
        if is_builtin:
            if ff:
                self.engine_status.setText(f"编码器就绪：{ff}")
            else:
                self.engine_status.setText(
                    "当前未检测到内置 ffmpeg 组件（精简安装包不带此组件）。"
                    "请使用带 recorder 标识的安装包，或在开发目录运行 python scripts/build_minimal_ffmpeg.py。")
        else:
            self.engine_status.setText("使用外部 OBS 录制；OBS 地址、端口、密码在下方「OBS 参数」里设置。")

    def _on_source_changed(self, *_args):
        idx = max(0, self.source.currentIndex())
        self.pages.setCurrentIndex(idx)

    def _fill_monitors(self):
        cur = self.mon_combo.currentData()
        self.mon_combo.blockSignals(True)
        self.mon_combo.clear()
        self.mon_combo.addItem("鼠标所在的显示器", 0)
        for i, name in enumerate(capture.screen_names()):
            self.mon_combo.addItem(name, i + 1)
        idx = self.mon_combo.findData(cur)
        self.mon_combo.setCurrentIndex(max(0, idx))
        self.mon_combo.blockSignals(False)

    def _fill_windows(self, combo, include_all, saved=None):
        cur = combo.currentData()
        combo.blockSignals(True)
        combo.clear()
        for w in enum_windows(include_all=include_all):
            text = f"{w['title']}  [{w['exe'] or '?'} · {w['rect'][2]}×{w['rect'][3]}]"
            combo.addItem(text, w)
        target = saved or cur
        chosen = 0
        if target and target.get("hwnd"):
            found = -1
            for i in range(combo.count()):
                d = combo.itemData(i)
                if d and (d.get("hwnd") == target.get("hwnd")
                          or (d.get("exe") and d.get("exe").lower() == (target.get("exe") or "").lower()
                              and target.get("title") and d.get("title") == target.get("title"))):
                    found = i
                    break
            if found >= 0:
                chosen = found
            else:
                combo.addItem(f"已保存：{target.get('title') or '窗口'} [{target.get('exe') or '?'}]", target)
                chosen = combo.count() - 1
        combo.setCurrentIndex(chosen)
        combo.blockSignals(False)

    def _combo_target(self, combo):
        d = combo.currentData()
        return d if isinstance(d, dict) else {}

    def _pick_region(self):
        self.ctrl.pick_recorder_region(self._region_picked)

    def _region_picked(self, rect):
        self._region = list(rect)
        self.region_lab.setText(f"当前选区（物理像素）：x={rect[0]}，y={rect[1]}，宽 {rect[2]} × 高 {rect[3]}")

    def load(self, s):
        self._loading = True
        try:
            idx = self.engine.findData(s.get("record_backend", "obs"))
            self.engine.setCurrentIndex(max(0, idx))

            src = s.get("recorder_source", REC_MONITOR)
            sidx = self.source.findData(src)
            self.source.setCurrentIndex(max(0, sidx))
            self.pages.setCurrentIndex(max(0, sidx))

            self._region = s.get("recorder_region")
            if self._region and len(self._region) == 4:
                r = self._region
                self.region_lab.setText(f"当前选区（物理像素）：x={r[0]}，y={r[1]}，宽 {r[2]} × 高 {r[3]}")
            else:
                self.region_lab.setText("尚未框选（首次开录会自动弹出框选；也可现在点上方按钮框选）")
            self.region_ask.setChecked(bool(s.get("recorder_region_ask", False)))

            self._fill_windows(self.win_combo, True, {
                "hwnd": int(s.get("recorder_target_hwnd") or 0),
                "title": s.get("recorder_target_title") or "",
                "exe": s.get("recorder_target_exe") or "",
            } if (s.get("recorder_target_hwnd") or s.get("recorder_target_title")) else None)

            self.game_filter.blockSignals(True)
            self.game_filter.setCurrentIndex(0)
            self.game_filter.blockSignals(False)
            self._fill_windows(self.game_combo, False, {
                "hwnd": int(s.get("recorder_game_hwnd") or 0),
                "title": s.get("recorder_game_title") or "",
                "exe": s.get("recorder_game_exe") or "",
            } if (s.get("recorder_game_hwnd") or s.get("recorder_game_exe")) else None)

            self._fill_monitors()
            midx = self.mon_combo.findData(int(s.get("recorder_monitor_index", 0) or 0))
            self.mon_combo.setCurrentIndex(max(0, midx))

            qidx = self.quality.findData(s.get("recorder_quality", "1080p"))
            self.quality.setCurrentIndex(max(0, qidx))
            eidx = self.encoder.findData(s.get("recorder_encoder", "libx264"))
            self.encoder.setCurrentIndex(max(0, eidx))
            fidx = self.fps.findData(int(s.get("recorder_fps", 30) or 30))
            self.fps.setCurrentIndex(max(0, fidx))

            self.hide_overlay.setChecked(bool(s.get("recorder_hide_overlay", False)))
            self.auto_record.setChecked(bool(s.get("recorder_auto_record", False)))
            self._on_engine_changed()
        finally:
            self._loading = False

    def values(self):
        w = self._combo_target(self.win_combo)
        g = self._combo_target(self.game_combo)
        return {
            "record_backend": self.engine.currentData() or "obs",
            "recorder_source": self.source.currentData() or REC_MONITOR,
            "recorder_region": self._region,
            "recorder_region_ask": self.region_ask.isChecked(),
            "recorder_target_hwnd": int(w.get("hwnd") or 0),
            "recorder_target_title": w.get("title") or "",
            "recorder_target_exe": w.get("exe") or "",
            "recorder_game_hwnd": int(g.get("hwnd") or 0),
            "recorder_game_title": g.get("title") or "",
            "recorder_game_exe": g.get("exe") or "",
            "recorder_monitor_index": int(self.mon_combo.currentData() or 0),
            "recorder_quality": self.quality.currentData() or "1080p",
            "recorder_encoder": self.encoder.currentData() or "libx264",
            "recorder_fps": int(self.fps.currentData() or 30),
            "recorder_hide_overlay": self.hide_overlay.isChecked(),
            "recorder_auto_record": self.auto_record.isChecked(),
        }


class RecorderSettingsDialog(QDialog):
    def __init__(self, ctrl, parent=None):
        super().__init__(parent)
        self.ctrl = ctrl
        self.setWindowTitle("录屏设置")
        self.setMinimumWidth(640)
        v = QVBoxLayout(self)
        v.setContentsMargins(16, 14, 16, 14)
        v.setSpacing(10)
        self.opts = RecorderOptionsWidget(ctrl)
        v.addWidget(self.opts)

        tip = QLabel("提示：左键点击悬浮窗底部录制条 = 开始 / 停止；右键点击录制条 = 打开本设置面板。"
                     "内置录屏生成的 MP4 会自动放进当前任务文件夹（无任务时放到 截图目录/录屏/日期）。")
        tip.setWordWrap(True)
        tip.setStyleSheet("color: #6E7D74; font-size: 12px;")
        v.addWidget(tip)

        row = QHBoxLayout()
        row.addStretch(1)
        ok = QPushButton("保存设置")
        ok.setProperty("accent", True)
        ok.clicked.connect(self._save)
        cancel = QPushButton("取消")
        cancel.clicked.connect(self.reject)
        row.addWidget(ok)
        row.addWidget(cancel)
        v.addLayout(row)
        self.opts.load(ctrl.settings)

    def _save(self):
        vals = self.opts.values()
        self.ctrl.store.set_settings(vals)
        if vals["record_backend"] == "builtin" and not builtin_recorder_available(self.ctrl.settings):
            self.ctrl.toast.emit("warn", "已保存设置，但当前未找到内置 ffmpeg 组件；内置录屏暂不可用")
        self.ctrl.log_operation("设置", "保存录屏设置", f"引擎={vals['record_backend']} 范围={vals['recorder_source']}")
        self.ctrl.overlay_changed.emit()
        self.ctrl.taskChanged.emit()
        self.ctrl.toast.emit("info", "录屏设置已保存")
        self.accept()
