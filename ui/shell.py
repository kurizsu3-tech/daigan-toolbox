"""界面层公用小工具：登记当前悬浮窗；弹对话框 / 菜单 / 文件选择时让悬浮窗暂时退到下面，否则会挡住按钮。"""
from PySide6.QtWidgets import QFileDialog, QInputDialog, QMessageBox

_overlay = None


def set_overlay(overlay):
    global _overlay
    _overlay = overlay


def overlay():
    return _overlay


def exec_dialog(dlg):
    ov = _overlay
    if ov is not None and ov.isVisible():
        with ov.below_others():
            return dlg.exec()
    return dlg.exec()


def exec_menu(menu, pos):
    ov = _overlay
    if ov is not None and ov.isVisible():
        with ov.below_others():
            return menu.exec(pos)
    return menu.exec(pos)


def pick_dir(parent, title, start=""):
    dlg = QFileDialog(parent, title, start)
    dlg.setFileMode(QFileDialog.FileMode.Directory)
    dlg.setOption(QFileDialog.Option.ShowDirsOnly, True)
    if exec_dialog(dlg) == QFileDialog.DialogCode.Accepted:
        return dlg.selectedFiles()[0]
    return ""


def pick_save_path(parent, title, start, name_filter):
    dlg = QFileDialog(parent, title, start, name_filter)
    dlg.setAcceptMode(QFileDialog.AcceptMode.AcceptSave)
    if exec_dialog(dlg) == QFileDialog.DialogCode.Accepted:
        return dlg.selectedFiles()[0]
    return ""


def pick_open_file(parent, title, start="", name_filter=""):
    dlg = QFileDialog(parent, title, start, name_filter)
    dlg.setFileMode(QFileDialog.FileMode.ExistingFile)
    if exec_dialog(dlg) == QFileDialog.DialogCode.Accepted:
        return dlg.selectedFiles()[0]
    return ""


def ask_text(parent, title, label, text=""):
    dlg = QInputDialog(parent)
    dlg.setWindowTitle(title)
    dlg.setLabelText(label)
    dlg.setTextValue(text)
    if exec_dialog(dlg) == QInputDialog.DialogCode.Accepted:
        return dlg.textValue(), True
    return "", False


def ask_yes(parent, title, text):
    box = QMessageBox(QMessageBox.Icon.Question, title, text,
                      QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, parent)
    return exec_dialog(box) == QMessageBox.StandardButton.Yes
