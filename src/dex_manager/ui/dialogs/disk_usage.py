"""Interactive Disk Usage Analyzer dialog."""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Optional

from PyQt5.QtCore import Qt, QThread, pyqtSignal
from PyQt5.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QProgressBar,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ...core.fs_ops import compute_recursive_stats, format_size


class _DiskScanWorker(QThread):
    finishedScan = pyqtSignal(list, int)

    def __init__(self, root: Path) -> None:
        super().__init__()
        self._root = root
        self._cancel = threading.Event()

    def cancel(self) -> None:
        self._cancel.set()

    def run(self) -> None:
        rows: list[tuple[str, Path, int, int, int, bool]] = []
        total_all = 0
        try:
            children = list(self._root.iterdir())
        except OSError:
            children = []

        for child in children:
            if self._cancel.is_set():
                break
            if child.is_dir() and not child.is_symlink():
                sz, files, dirs = compute_recursive_stats([child], cancel_event=self._cancel)
                rows.append((child.name, child, sz, files, dirs, True))
                total_all += sz
            else:
                try:
                    sz = child.lstat().st_size
                except OSError:
                    sz = 0
                rows.append((child.name, child, sz, 1, 0, False))
                total_all += sz

        rows.sort(key=lambda x: x[2], reverse=True)
        if not self._cancel.is_set():
            self.finishedScan.emit(rows, total_all)


class DiskUsageDialog(QDialog):
    """Recursive directory size analyzer with proportional Dark Blue / Dark Red bars."""

    navigateRequested = pyqtSignal(str)

    def __init__(self, root: Path, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._root = Path(root)
        self.setWindowTitle(f"Disk Usage Analyzer — {self._root}")
        self.resize(760, 520)
        self._worker: Optional[_DiskScanWorker] = None

        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 14, 14, 14)
        lay.setSpacing(10)

        self._lbl_status = QLabel(f"Scanning {self._root}...")
        lay.addWidget(self._lbl_status)

        self._table = QTableWidget(0, 5, self)
        self._table.setHorizontalHeaderLabels(["Item", "Size", "Share", "Files", "Folders"])
        self._table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self._table.horizontalHeader().setSectionResizeMode(2, QHeaderView.Fixed)
        self._table.setColumnWidth(2, 180)
        self._table.setAlternatingRowColors(True)
        self._table.doubleClicked.connect(self._on_double_click)
        lay.addWidget(self._table, 1)

        btns = QHBoxLayout()
        btn_rescan = QPushButton("Rescan")
        btn_rescan.clicked.connect(self._start_scan)
        btns.addWidget(btn_rescan)
        btns.addStretch(1)
        btn_close = QPushButton("Close")
        btn_close.clicked.connect(self.accept)
        btns.addWidget(btn_close)
        lay.addLayout(btns)

        self._start_scan()

    def closeEvent(self, event: object) -> None:
        if self._worker and self._worker.isRunning():
            self._worker.cancel()
            self._worker.wait(200)
        super().closeEvent(event)  # type: ignore[arg-type]

    def _start_scan(self) -> None:
        if self._worker and self._worker.isRunning():
            self._worker.cancel()
            self._worker.wait(200)
        self._lbl_status.setText(f"Scanning {self._root}...")
        self._table.setRowCount(0)
        self._worker = _DiskScanWorker(self._root)
        self._worker.finishedScan.connect(self._populate)
        self._worker.start()

    def _populate(self, rows: list[tuple[str, Path, int, int, int, bool]], total: int) -> None:
        self._lbl_status.setText(f"Total under {self._root}: {format_size(total)} across {len(rows)} top-level items")
        self._table.setRowCount(len(rows))
        for r, (name, path, sz, files, dirs, is_dir) in enumerate(rows):
            item = QTableWidgetItem(f"[DIR] {name}" if is_dir else name)
            item.setData(Qt.UserRole, (str(path), is_dir))
            self._table.setItem(r, 0, item)
            self._table.setItem(r, 1, QTableWidgetItem(format_size(sz)))

            pct = (sz / total * 100.0) if total > 0 else 0.0
            bar = QProgressBar()
            bar.setMaximum(100)
            bar.setValue(int(round(pct)))
            bar.setProperty("highUsage", "true" if pct >= 40.0 else "false")
            bar.setFormat(f"{pct:.1f}%")
            self._table.setCellWidget(r, 2, bar)

            self._table.setItem(r, 3, QTableWidgetItem(str(files)))
            self._table.setItem(r, 4, QTableWidgetItem(str(dirs)))

    def _on_double_click(self, idx: object) -> None:
        row = idx.row()  # type: ignore[attr-defined]
        item = self._table.item(row, 0)
        if not item:
            return
        path_str, is_dir = item.data(Qt.UserRole)
        if is_dir:
            self._root = Path(path_str)
            self.setWindowTitle(f"Disk Usage Analyzer — {self._root}")
            self.navigateRequested.emit(path_str)
            self._start_scan()
