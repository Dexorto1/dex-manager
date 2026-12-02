"""Archive Compress and Extract dialogs."""

from __future__ import annotations

from pathlib import Path
from typing import Optional

from PyQt5.QtWidgets import (
    QComboBox,
    QDialog,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ...core.archives import ArchiveFormat, create_archive


class ArchiveCreateDialog(QDialog):
    """Compress selected files/folders into zip / tar.gz / tar.xz / tar.bz2."""

    def __init__(self, sources: list[Path], default_dir: Path, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Compress Items — Dex Manager")
        self.resize(480, 210)
        self._sources = sources
        self._default_dir = default_dir
        self.created_archive: Optional[Path] = None

        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 14, 14, 14)
        lay.setSpacing(10)

        form = QFormLayout()
        base_name = sources[0].stem if len(sources) == 1 else "Archive"
        self._name_edit = QLineEdit(base_name)
        self._fmt_combo = QComboBox()
        for fmt in ("zip", "tar.gz", "tar.xz", "tar.bz2", "tar"):
            self._fmt_combo.addItem(f".{fmt}", fmt)
        self._dest_edit = QLineEdit(str(default_dir))
        btn_browse = QPushButton("Browse...")
        btn_browse.clicked.connect(self._browse_dest)

        dest_row = QHBoxLayout()
        dest_row.addWidget(self._dest_edit, 1)
        dest_row.addWidget(btn_browse)

        form.addRow("Items:", QLabel(f"{len(sources)} selected"))
        form.addRow("Archive Name:", self._name_edit)
        form.addRow("Format:", self._fmt_combo)
        form.addRow("Destination:", dest_row)
        lay.addLayout(form)

        btns = QHBoxLayout()
        btns.addStretch(1)
        btn_cancel = QPushButton("Cancel")
        btn_cancel.clicked.connect(self.reject)
        btn_ok = QPushButton("Create Archive")
        btn_ok.setObjectName("WhitePillButton")
        btn_ok.clicked.connect(self._create)
        btns.addWidget(btn_cancel)
        btns.addWidget(btn_ok)
        lay.addLayout(btns)

    def _browse_dest(self) -> None:
        chosen = QFileDialog.getExistingDirectory(self, "Choose Destination Folder", self._dest_edit.text())
        if chosen:
            self._dest_edit.setText(chosen)

    def _create(self) -> None:
        name = self._name_edit.text().strip() or "Archive"
        fmt: ArchiveFormat = self._fmt_combo.currentData()
        dest_dir = Path(self._dest_edit.text().strip() or str(self._default_dir))
        out_path = dest_dir / f"{name}.{fmt}"
        try:
            self.created_archive = create_archive(self._sources, out_path, fmt=fmt)
            self.accept()
        except Exception as exc:
            QMessageBox.critical(self, "Compression Error", str(exc))
