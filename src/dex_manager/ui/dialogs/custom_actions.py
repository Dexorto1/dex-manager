"""Thunar Custom Actions (UCA) manager dialog."""

from __future__ import annotations

import uuid
from pathlib import Path
from typing import Optional

from PyQt5.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ...core.custom_actions import CustomAction, CustomActionManager


class CustomActionsDialog(QDialog):
    """Create, edit, delete, and import Thunar Custom Actions (%f, %F, %n, %N, %d, %D)."""

    def __init__(self, manager: CustomActionManager, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Configure Custom Actions — Dex Manager")
        self.resize(780, 490)
        self._manager = manager
        self._actions: list[CustomAction] = []

        layout = QHBoxLayout(self)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(12)

        # Left list
        left = QVBoxLayout()
        self._list = QListWidget()
        self._list.currentRowChanged.connect(self._load_selected)
        left.addWidget(self._list, 1)

        l_btns = QHBoxLayout()
        btn_new = QPushButton("+ New")
        btn_new.clicked.connect(self._new_action)
        btn_del = QPushButton("Delete")
        btn_del.setObjectName("DangerButton")
        btn_del.clicked.connect(self._delete_selected)
        btn_imp = QPushButton("Import Thunar uca.xml")
        btn_imp.clicked.connect(self._import_uca)
        l_btns.addWidget(btn_new)
        l_btns.addWidget(btn_del)
        l_btns.addWidget(btn_imp)
        left.addLayout(l_btns)
        layout.addLayout(left, 2)

        # Right editor
        right = QVBoxLayout()
        form = QFormLayout()
        self._ed_name = QLineEdit()
        self._ed_desc = QLineEdit()
        self._ed_cmd = QLineEdit()
        self._ed_patterns = QLineEdit("*")
        self._cb_enabled = QCheckBox("Action Enabled")
        self._cb_enabled.setChecked(True)
        self._sel_mode = QComboBox()
        self._sel_mode.addItem("Any Selection", "any")
        self._sel_mode.addItem("Single Item Only", "single")
        self._sel_mode.addItem("Multiple Items Only", "multiple")
        self._sel_mode.addItem("No Selection (Directory Background)", "none")

        form.addRow("Name:", self._ed_name)
        form.addRow("Description:", self._ed_desc)
        form.addRow("Command:", self._ed_cmd)
        form.addRow("File Pattern(s):", self._ed_patterns)
        form.addRow("Selection Rule:", self._sel_mode)
        form.addRow("", self._cb_enabled)
        right.addLayout(form)

        help_lbl = QLabel(
            "Placeholders: %f (first path)  %F (all paths)  %n (first name)  %N (all names)  %d (parent dir)  %D (all dirs)"
        )
        help_lbl.setObjectName("MutedLabel")
        help_lbl.setWordWrap(True)
        right.addWidget(help_lbl)

        grp = QGroupBox("Appears If Selection Contains")
        g_lay = QHBoxLayout(grp)
        self._cb_dirs = QCheckBox("Directories")
        self._cb_text = QCheckBox("Text")
        self._cb_img = QCheckBox("Images")
        self._cb_arc = QCheckBox("Archives")
        self._cb_other = QCheckBox("Other Files")
        for cb in (self._cb_dirs, self._cb_text, self._cb_img, self._cb_arc, self._cb_other):
            cb.setChecked(True)
            g_lay.addWidget(cb)
        right.addWidget(grp)

        r_btns = QHBoxLayout()
        btn_save = QPushButton("Save Action")
        btn_save.setObjectName("WhitePillButton")
        btn_save.clicked.connect(self._save_current)
        btn_close = QPushButton("Close")
        btn_close.clicked.connect(self.accept)
        r_btns.addStretch(1)
        r_btns.addWidget(btn_save)
        r_btns.addWidget(btn_close)
        right.addStretch(1)
        right.addLayout(r_btns)
        layout.addLayout(right, 3)

        self._reload_list()

    def _reload_list(self) -> None:
        self._actions = self._manager.list()
        self._list.clear()
        for act in self._actions:
            prefix = "✓ " if act.enabled else "○ "
            self._list.addItem(f"{prefix}{act.name}")
        if self._actions:
            self._list.setCurrentRow(0)

    def _load_selected(self, row: int) -> None:
        if not (0 <= row < len(self._actions)):
            return
        act = self._actions[row]
        self._ed_name.setText(act.name)
        self._ed_desc.setText(act.description)
        self._ed_cmd.setText(act.command)
        self._ed_patterns.setText(act.patterns)
        self._cb_enabled.setChecked(act.enabled)
        self._cb_dirs.setChecked(act.directories)
        self._cb_text.setChecked(act.text_files)
        self._cb_img.setChecked(act.image_files)
        self._cb_arc.setChecked(act.archive_files)
        self._cb_other.setChecked(act.other_files)
        idx = self._sel_mode.findData(act.selection_mode)
        self._sel_mode.setCurrentIndex(max(0, idx))

    def _new_action(self) -> None:
        act = CustomAction(
            id=f"uca-{uuid.uuid4().hex[:8]}",
            name="New Custom Action",
            description="",
            command="echo %F",
        )
        self._manager.add(act)
        self._reload_list()
        self._list.setCurrentRow(len(self._actions) - 1)

    def _save_current(self) -> None:
        row = self._list.currentRow()
        if not (0 <= row < len(self._actions)):
            return
        act = self._actions[row]
        act.name = self._ed_name.text().strip() or "Unnamed Action"
        act.description = self._ed_desc.text().strip()
        act.command = self._ed_cmd.text().strip()
        act.patterns = self._ed_patterns.text().strip() or "*"
        act.enabled = self._cb_enabled.isChecked()
        act.directories = self._cb_dirs.isChecked()
        act.text_files = self._cb_text.isChecked()
        act.image_files = self._cb_img.isChecked()
        act.archive_files = self._cb_arc.isChecked()
        act.other_files = self._cb_other.isChecked()
        act.selection_mode = str(self._sel_mode.currentData() or "any")
        self._manager.update(act)
        self._reload_list()
        self._list.setCurrentRow(row)

    def _delete_selected(self) -> None:
        row = self._list.currentRow()
        if 0 <= row < len(self._actions):
            self._manager.delete(self._actions[row].id)
            self._reload_list()

    def _import_uca(self) -> None:
        default_uca = Path.home() / ".config" / "Thunar" / "uca.xml"
        chosen, _ = QFileDialog.getOpenFileName(
            self,
            "Select Thunar uca.xml",
            str(default_uca.parent if default_uca.parent.exists() else Path.home()),
            "XML Files (*.xml)",
        )
        if chosen:
            count = self._manager.import_thunar_uca_xml(Path(chosen))
            self._reload_list()
            QMessageBox.information(self, "Import Complete", f"Imported {count} custom action(s) from Thunar.")
