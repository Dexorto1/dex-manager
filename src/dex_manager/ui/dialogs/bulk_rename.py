"""Thunar-inspired Bulk Renamer dialog with live collision preview and Undo support."""

from __future__ import annotations

from pathlib import Path
from typing import Optional

from PyQt5.QtCore import Qt
from PyQt5.QtGui import QColor
from PyQt5.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ...core.renamer import (
    CaseRule,
    DateTimeRule,
    InsertOverwriteRule,
    NumberingRule,
    RemoveCharsRule,
    RenamePreview,
    RenameRule,
    RenameScope,
    SearchReplaceRule,
    execute_renames,
    preview_renames,
)


class BulkRenameDialog(QDialog):
    """Full Thunar-style multi-file Bulk Renamer dialog."""

    def __init__(self, paths: list[Path], parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Bulk Rename — Dex Manager")
        self.resize(840, 560)
        self._paths: list[Path] = [Path(p) for p in paths]
        self._previews: list[RenamePreview] = []
        self.completed_pairs: list[tuple[Path, Path]] = []

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(10)

        # Top file list management controls
        top_bar = QHBoxLayout()
        top_bar.addWidget(QLabel(f"Files queued for rename:"))
        self._lbl_count = QLabel(f"{len(self._paths)} items")
        self._lbl_count.setObjectName("SectionBadge")
        top_bar.addWidget(self._lbl_count)
        top_bar.addStretch(1)

        btn_add = QPushButton("+ Add Files...")
        btn_add.clicked.connect(self._add_files)
        btn_up = QPushButton("Move Up")
        btn_up.clicked.connect(lambda: self._move_selected(-1))
        btn_down = QPushButton("Move Down")
        btn_down.clicked.connect(lambda: self._move_selected(1))
        btn_remove = QPushButton("Remove Selected")
        btn_remove.clicked.connect(self._remove_selected)
        for b in (btn_add, btn_up, btn_down, btn_remove):
            top_bar.addWidget(b)
        layout.addLayout(top_bar)

        # Preview Table
        self._table = QTableWidget(0, 3, self)
        self._table.setHorizontalHeaderLabels(["Current Name", "New Name", "Status"])
        self._table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self._table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self._table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeToContents)
        self._table.setSelectionBehavior(QTableWidget.SelectRows)
        self._table.setAlternatingRowColors(True)
        layout.addWidget(self._table, 1)

        # Rule & Scope Selector
        mode_row = QHBoxLayout()
        mode_row.addWidget(QLabel("Rename Mode:"))
        self._mode_combo = QComboBox()
        self._mode_combo.addItems([
            "Search & Replace",
            "Insert / Overwrite",
            "Remove Characters",
            "Numbering",
            "Uppercase / Lowercase / Case",
            "Insert Date / Time",
        ])
        self._mode_combo.currentIndexChanged.connect(self._on_mode_changed)
        mode_row.addWidget(self._mode_combo, 1)

        mode_row.addWidget(QLabel("Apply To:"))
        self._scope_combo = QComboBox()
        self._scope_combo.addItem("Name only", "name_only")
        self._scope_combo.addItem("Extension only", "ext_only")
        self._scope_combo.addItem("Name and Extension", "both")
        self._scope_combo.currentIndexChanged.connect(self.update_preview)
        mode_row.addWidget(self._scope_combo)
        layout.addLayout(mode_row)

        # Stacked rule panels
        self._stack = QStackedWidget()
        layout.addWidget(self._stack)
        self._build_rule_panels()

        # Bottom action buttons
        btn_row = QHBoxLayout()
        self._lbl_summary = QLabel("")
        btn_row.addWidget(self._lbl_summary, 1)
        btn_cancel = QPushButton("Cancel")
        btn_cancel.clicked.connect(self.reject)
        self._btn_apply = QPushButton("Rename Files")
        self._btn_apply.setObjectName("WhitePillButton")
        self._btn_apply.clicked.connect(self._apply_renames)
        btn_row.addWidget(btn_cancel)
        btn_row.addWidget(self._btn_apply)
        layout.addLayout(btn_row)

        self.update_preview()

    def _build_rule_panels(self) -> None:
        # 0: Search & Replace
        p0 = QWidget()
        f0 = QFormLayout(p0)
        self._sr_find = QLineEdit()
        self._sr_repl = QLineEdit()
        self._sr_regex = QCheckBox("Regular Expression")
        self._sr_case = QCheckBox("Case Sensitive")
        self._sr_all = QCheckBox("Replace All Occurrences")
        self._sr_all.setChecked(True)
        for w in (self._sr_find, self._sr_repl):
            w.textChanged.connect(self.update_preview)
        for cb in (self._sr_regex, self._sr_case, self._sr_all):
            cb.toggled.connect(self.update_preview)
        f0.addRow("Search For:", self._sr_find)
        f0.addRow("Replace With:", self._sr_repl)
        opts0 = QHBoxLayout()
        opts0.addWidget(self._sr_regex)
        opts0.addWidget(self._sr_case)
        opts0.addWidget(self._sr_all)
        f0.addRow("Options:", opts0)
        self._stack.addWidget(p0)

        # 1: Insert / Overwrite
        p1 = QWidget()
        f1 = QFormLayout(p1)
        self._io_mode = QComboBox()
        self._io_mode.addItems(["Insert", "Overwrite"])
        self._io_text = QLineEdit()
        self._io_pos = QSpinBox()
        self._io_pos.setRange(0, 500)
        self._io_from_end = QCheckBox("From End (Right)")
        self._io_mode.currentIndexChanged.connect(self.update_preview)
        self._io_text.textChanged.connect(self.update_preview)
        self._io_pos.valueChanged.connect(self.update_preview)
        self._io_from_end.toggled.connect(self.update_preview)
        f1.addRow("Operation:", self._io_mode)
        f1.addRow("Text:", self._io_text)
        pos_row = QHBoxLayout()
        pos_row.addWidget(self._io_pos)
        pos_row.addWidget(self._io_from_end)
        f1.addRow("At Position:", pos_row)
        self._stack.addWidget(p1)

        # 2: Remove Characters
        p2 = QWidget()
        f2 = QFormLayout(p2)
        self._rm_start = QSpinBox()
        self._rm_start.setRange(0, 500)
        self._rm_count = QSpinBox()
        self._rm_count.setRange(0, 500)
        self._rm_count.setValue(1)
        self._rm_from_end = QCheckBox("From End (Right)")
        self._rm_start.valueChanged.connect(self.update_preview)
        self._rm_count.valueChanged.connect(self.update_preview)
        self._rm_from_end.toggled.connect(self.update_preview)
        f2.addRow("Start Position:", self._rm_start)
        f2.addRow("Character Count:", self._rm_count)
        f2.addRow("", self._rm_from_end)
        self._stack.addWidget(p2)

        # 3: Numbering
        p3 = QWidget()
        f3 = QFormLayout(p3)
        self._num_mode = QComboBox()
        self._num_mode.addItem("Suffix (Name_001)", "suffix")
        self._num_mode.addItem("Prefix (001_Name)", "prefix")
        self._num_mode.addItem("Replace Name (Base_001)", "replace")
        self._num_start = QSpinBox()
        self._num_start.setRange(0, 999999)
        self._num_start.setValue(1)
        self._num_step = QSpinBox()
        self._num_step.setRange(1, 1000)
        self._num_step.setValue(1)
        self._num_pad = QSpinBox()
        self._num_pad.setRange(1, 8)
        self._num_pad.setValue(3)
        self._num_sep = QLineEdit("_")
        self._num_base = QLineEdit("Item")
        for w in (self._num_mode,):
            w.currentIndexChanged.connect(self.update_preview)
        for sp in (self._num_start, self._num_step, self._num_pad):
            sp.valueChanged.connect(self.update_preview)
        self._num_sep.textChanged.connect(self.update_preview)
        self._num_base.textChanged.connect(self.update_preview)
        f3.addRow("Number Mode:", self._num_mode)
        num_row = QHBoxLayout()
        num_row.addWidget(QLabel("Start:"))
        num_row.addWidget(self._num_start)
        num_row.addWidget(QLabel("Step:"))
        num_row.addWidget(self._num_step)
        num_row.addWidget(QLabel("Digits:"))
        num_row.addWidget(self._num_pad)
        f3.addRow("Sequence:", num_row)
        f3.addRow("Separator:", self._num_sep)
        f3.addRow("Base Name (Replace mode):", self._num_base)
        self._stack.addWidget(p3)

        # 4: Case Transform
        p4 = QWidget()
        f4 = QFormLayout(p4)
        self._case_combo = QComboBox()
        self._case_combo.addItem("lowercase", "lower")
        self._case_combo.addItem("UPPERCASE", "upper")
        self._case_combo.addItem("Title Case", "title")
        self._case_combo.addItem("Sentence case", "sentence")
        self._case_combo.addItem("snake_case", "snake")
        self._case_combo.addItem("camelCase", "camel")
        self._case_combo.currentIndexChanged.connect(self.update_preview)
        f4.addRow("Transform Case To:", self._case_combo)
        self._stack.addWidget(p4)

        # 5: Date / Time
        p5 = QWidget()
        f5 = QFormLayout(p5)
        self._dt_source = QComboBox()
        self._dt_source.addItem("File Modified Time", "mtime")
        self._dt_source.addItem("File Created Time", "ctime")
        self._dt_source.addItem("Current Time (Now)", "now")
        self._dt_fmt = QLineEdit("%Y-%m-%d")
        self._dt_pos = QComboBox()
        self._dt_pos.addItem("Prefix", "prefix")
        self._dt_pos.addItem("Suffix", "suffix")
        self._dt_sep = QLineEdit("_")
        self._dt_source.currentIndexChanged.connect(self.update_preview)
        self._dt_pos.currentIndexChanged.connect(self.update_preview)
        self._dt_fmt.textChanged.connect(self.update_preview)
        self._dt_sep.textChanged.connect(self.update_preview)
        f5.addRow("Timestamp Source:", self._dt_source)
        f5.addRow("Format (strftime):", self._dt_fmt)
        f5.addRow("Placement:", self._dt_pos)
        f5.addRow("Separator:", self._dt_sep)
        self._stack.addWidget(p5)

    def _on_mode_changed(self, idx: int) -> None:
        self._stack.setCurrentIndex(idx)
        self.update_preview()

    def _build_rule(self) -> RenameRule:
        idx = self._mode_combo.currentIndex()
        if idx == 0:
            return SearchReplaceRule(
                pattern=self._sr_find.text(),
                replacement=self._sr_repl.text(),
                use_regex=self._sr_regex.isChecked(),
                case_sensitive=self._sr_case.isChecked(),
                replace_all=self._sr_all.isChecked(),
            )
        if idx == 1:
            return InsertOverwriteRule(
                mode="overwrite" if self._io_mode.currentIndex() == 1 else "insert",
                text=self._io_text.text(),
                position=self._io_pos.value(),
                from_end=self._io_from_end.isChecked(),
            )
        if idx == 2:
            return RemoveCharsRule(
                start=self._rm_start.value(),
                count=self._rm_count.value(),
                from_end=self._rm_from_end.isChecked(),
            )
        if idx == 3:
            return NumberingRule(
                mode=self._num_mode.currentData(),
                start=self._num_start.value(),
                step=self._num_step.value(),
                padding=self._num_pad.value(),
                separator=self._num_sep.text(),
                base_text=self._num_base.text(),
            )
        if idx == 4:
            return CaseRule(case_mode=self._case_combo.currentData())
        return DateTimeRule(
            source=self._dt_source.currentData(),
            fmt=self._dt_fmt.text() or "%Y-%m-%d",
            position=self._dt_pos.currentData(),
            separator=self._dt_sep.text(),
        )

    def _add_files(self) -> None:
        chosen, _ = QFileDialog.getOpenFileNames(self, "Add Files to Bulk Rename")
        if chosen:
            existing = set(self._paths)
            for p_str in chosen:
                p = Path(p_str)
                if p not in existing:
                    self._paths.append(p)
            self.update_preview()

    def _remove_selected(self) -> None:
        rows = sorted({idx.row() for idx in self._table.selectionModel().selectedRows()}, reverse=True)
        for r in rows:
            if 0 <= r < len(self._paths):
                self._paths.pop(r)
        self.update_preview()

    def _move_selected(self, delta: int) -> None:
        rows = sorted({idx.row() for idx in self._table.selectionModel().selectedRows()})
        if len(rows) != 1:
            return
        r = rows[0]
        target = r + delta
        if 0 <= target < len(self._paths):
            self._paths[r], self._paths[target] = self._paths[target], self._paths[r]
            self.update_preview()
            self._table.selectRow(target)

    def update_preview(self) -> None:
        self._lbl_count.setText(f"{len(self._paths)} items")
        scope: RenameScope = self._scope_combo.currentData() or "name_only"
        rule = self._build_rule()
        self._previews = preview_renames(self._paths, rule, scope=scope)

        self._table.setRowCount(len(self._previews))
        changed_count = 0
        conflict_count = 0
        for row, prev in enumerate(self._previews):
            old_item = QTableWidgetItem(prev.old_name)
            new_item = QTableWidgetItem(prev.new_name)
            if prev.conflict:
                status = f"Conflict: {prev.conflict}"
                conflict_count += 1
                status_item = QTableWidgetItem(status)
                status_item.setBackground(QColor("#66141E"))
                status_item.setForeground(QColor("#FFFFFF"))
            elif prev.changed:
                changed_count += 1
                status_item = QTableWidgetItem("Will Rename")
                new_item.setBackground(QColor("#142952"))
                new_item.setForeground(QColor("#FFFFFF"))
            else:
                status_item = QTableWidgetItem("Unchanged")
            self._table.setItem(row, 0, old_item)
            self._table.setItem(row, 1, new_item)
            self._table.setItem(row, 2, status_item)

        self._lbl_summary.setText(f"{changed_count} changes queued, {conflict_count} conflicts")
        self._btn_apply.setEnabled(changed_count > 0 and conflict_count == 0)

    def _apply_renames(self) -> None:
        try:
            self.completed_pairs = execute_renames(self._previews)
            self.accept()
        except Exception as exc:
            QMessageBox.critical(self, "Bulk Rename Error", str(exc))
