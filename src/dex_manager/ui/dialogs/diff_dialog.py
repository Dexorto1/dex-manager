"""File Diff & Folder Comparison dialog in White / Dark Blue / Black / Dark Red."""

from __future__ import annotations

from pathlib import Path
from typing import Optional

from PyQt5.QtGui import QColor, QTextCharFormat
from PyQt5.QtWidgets import (
    QCheckBox,
    QDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ...core.diff_engine import compare_directories, compare_text_files
from ...core.fs_ops import format_size


class DiffDialog(QDialog):
    """Compare two selected files (unified diff) or two folders (sync matrix)."""

    def __init__(self, left: Path, right: Path, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._left = Path(left)
        self._right = Path(right)
        self.setWindowTitle(f"Compare: {self._left.name} ↔ {self._right.name}")
        self.resize(880, 580)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 14, 14, 14)
        lay.setSpacing(10)

        hdr = QLabel(f"Left: {self._left}\nRight: {self._right}")
        hdr.setWordWrap(True)
        lay.addWidget(hdr)

        if self._left.is_dir() and self._right.is_dir():
            self._cb_identical = QCheckBox("Show identical files")
            self._cb_identical.toggled.connect(self._load_folder_diff)
            lay.addWidget(self._cb_identical)

            self._table = QTableWidget(0, 4, self)
            self._table.setHorizontalHeaderLabels(["Relative Path", "Status", "Left Size", "Right Size"])
            self._table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
            self._table.setAlternatingRowColors(True)
            lay.addWidget(self._table, 1)
            self._load_folder_diff()
        else:
            self._edit = QPlainTextEdit()
            self._edit.setObjectName("MonoPreview")
            self._edit.setReadOnly(True)
            lay.addWidget(self._edit, 1)
            self._load_file_diff()

        btns = QHBoxLayout()
        btns.addStretch(1)
        btn_close = QPushButton("Close")
        btn_close.clicked.connect(self.accept)
        btns.addWidget(btn_close)
        lay.addLayout(btns)

    def _load_file_diff(self) -> None:
        lines = compare_text_files(self._left, self._right)
        cursor = self._edit.textCursor()
        for dl in lines:
            fmt = QTextCharFormat()
            if dl.kind == "add":
                fmt.setBackground(QColor("#142952"))
                fmt.setForeground(QColor("#FFFFFF"))
            elif dl.kind == "delete":
                fmt.setBackground(QColor("#66141E"))
                fmt.setForeground(QColor("#FFFFFF"))
            elif dl.kind == "header":
                fmt.setForeground(QColor("#9AA6BD"))
            else:
                fmt.setForeground(QColor("#E2E6EE"))
            cursor.insertText(dl.text + "\n", fmt)

    def _load_folder_diff(self) -> None:
        rows = compare_directories(
            self._left,
            self._right,
            include_identical=self._cb_identical.isChecked(),
        )
        self._table.setRowCount(len(rows))
        status_labels = {
            "left_only": ("Only in Left", "#142952"),
            "right_only": ("Only in Right", "#1C3970"),
            "size_diff": ("Size Differs", "#851B29"),
            "newer_left": ("Left Newer", "#142952"),
            "newer_right": ("Right Newer", "#66141E"),
            "identical": ("Identical", "#0E121A"),
        }
        for r, item in enumerate(rows):
            lbl, bg = status_labels.get(item.status, (item.status, "#0E121A"))
            self._table.setItem(r, 0, QTableWidgetItem(item.relative_path))
            st_item = QTableWidgetItem(lbl)
            st_item.setBackground(QColor(bg))
            st_item.setForeground(QColor("#FFFFFF"))
            self._table.setItem(r, 1, st_item)
            self._table.setItem(r, 2, QTableWidgetItem(format_size(item.left_size) if item.left_size else "—"))
            self._table.setItem(r, 3, QTableWidgetItem(format_size(item.right_size) if item.right_size else "—"))
