"""File Conflict Resolution modal for copy/move collisions."""

from __future__ import annotations

from pathlib import Path
from typing import Optional

from PyQt5.QtWidgets import (
    QCheckBox,
    QDialog,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ...core.fs_ops import ConflictResolution, format_size, format_timestamp


class ConflictDialog(QDialog):
    """Prompt user when destination file/folder already exists."""

    def __init__(self, src: Path, dst: Path, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("File Conflict — Dex Manager")
        self.resize(500, 230)
        self.decision: ConflictResolution = "skip"
        self.apply_to_all: bool = False

        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 14, 14, 14)
        lay.setSpacing(10)

        lay.addWidget(QLabel(f"Destination already contains an item named '{dst.name}':"))

        src_stat = src.lstat()
        dst_stat = dst.lstat()
        lay.addWidget(
            QLabel(
                f"Source: {format_size(src_stat.st_size)} — {format_timestamp(src_stat.st_mtime)}\n"
                f"Target: {format_size(dst_stat.st_size)} — {format_timestamp(dst_stat.st_mtime)}"
            )
        )

        self._cb_all = QCheckBox("Apply this decision to all remaining conflicts")
        lay.addWidget(self._cb_all)

        btns = QHBoxLayout()
        for label, res, obj in (
            ("Auto-Rename", "rename", "WhitePillButton"),
            ("Overwrite", "overwrite", "DangerButton"),
            ("Overwrite if Newer", "overwrite_older", ""),
            ("Skip", "skip", ""),
            ("Cancel Job", "cancel", ""),
        ):
            b = QPushButton(label)
            if obj:
                b.setObjectName(obj)
            b.clicked.connect(lambda _=False, r=res: self._choose(r))  # type: ignore[arg-type]
            btns.addWidget(b)
        lay.addLayout(btns)

    def _choose(self, res: ConflictResolution) -> None:
        self.decision = res
        self.apply_to_all = self._cb_all.isChecked()
        self.accept()
