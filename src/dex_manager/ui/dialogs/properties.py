"""Full Properties & Permissions, Open With, Checksums, and Emblems/Notes dialog."""

from __future__ import annotations

import os
import stat
import subprocess
import threading
from pathlib import Path
from typing import Optional

from PyQt5.QtCore import Qt, QThread, pyqtSignal
from PyQt5.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QFormLayout,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from ...core.checksums import SUPPORTED_ALGORITHMS, compute_checksum, verify_checksum
from ...core.fs_ops import (
    apply_permissions,
    compute_recursive_stats,
    format_size,
    format_timestamp,
    inspect_entry,
    rename_item,
)
from ...core.metadata import (
    AVAILABLE_EMBLEMS,
    DesktopApp,
    MetadataStore,
    find_desktop_apps,
    guess_mime_type,
    launch_desktop_app,
)


class _StatsWorker(QThread):
    statsUpdated = pyqtSignal(int, int, int)

    def __init__(self, path: Path) -> None:
        super().__init__()
        self._path = path
        self._cancel = threading.Event()

    def cancel(self) -> None:
        self._cancel.set()

    def run(self) -> None:
        total, files, dirs = compute_recursive_stats([self._path], cancel_event=self._cancel)
        if not self._cancel.is_set():
            self.statsUpdated.emit(total, files, dirs)


class PropertiesDialog(QDialog):
    """Nemo & Thunar combined Properties, POSIX Permissions, Open With, and Emblems dialog."""

    changed = pyqtSignal()

    def __init__(
        self,
        target_path: Path,
        metadata: MetadataStore,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self._path = Path(target_path)
        self._metadata = metadata
        self._entry = inspect_entry(self._path, count_dir_items=True)
        self._mime = "inode/directory" if self._entry.is_dir else guess_mime_type(self._path, allow_subprocess=True)
        self._stats_worker: Optional[_StatsWorker] = None
        self._apps: list[DesktopApp] = []

        self.setWindowTitle(f"{self._entry.name} — Properties")
        self.resize(560, 520)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(10)

        self._tabs = QTabWidget(self)
        layout.addWidget(self._tabs, 1)

        self._build_general_tab()
        self._build_permissions_tab()
        self._build_open_with_tab()
        self._build_emblems_tab()

        btn_row = QHBoxLayout()
        btn_row.addStretch(1)
        btn_close = QPushButton("Close")
        btn_close.clicked.connect(self.accept)
        btn_row.addWidget(btn_close)
        layout.addLayout(btn_row)

        if self._entry.is_dir:
            self._stats_worker = _StatsWorker(self._path)
            self._stats_worker.statsUpdated.connect(self._on_stats_ready)
            self._stats_worker.start()

    def closeEvent(self, event: object) -> None:
        if self._stats_worker and self._stats_worker.isRunning():
            self._stats_worker.cancel()
            self._stats_worker.wait(200)
        super().closeEvent(event)  # type: ignore[arg-type]

    def _build_general_tab(self) -> None:
        tab = QWidget()
        lay = QVBoxLayout(tab)
        form = QFormLayout()

        name_row = QHBoxLayout()
        self._name_edit = QLineEdit(self._entry.name)
        btn_ren = QPushButton("Rename")
        btn_ren.clicked.connect(self._apply_rename)
        name_row.addWidget(self._name_edit, 1)
        name_row.addWidget(btn_ren)
        form.addRow("Name:", name_row)

        form.addRow("Location:", QLabel(str(self._path.parent)))
        form.addRow("MIME Type:", QLabel(self._mime))

        self._lbl_size = QLabel(
            "Calculating folder contents..."
            if self._entry.is_dir
            else f"{format_size(self._entry.size)} ({self._entry.size:,} bytes)"
        )
        form.addRow("Size:", self._lbl_size)
        form.addRow("Modified:", QLabel(format_timestamp(self._entry.mtime, "%Y-%m-%d %H:%M:%S")))
        form.addRow("Accessed:", QLabel(format_timestamp(self._entry.atime, "%Y-%m-%d %H:%M:%S")))
        if self._entry.symlink_target:
            form.addRow("Symlink Target:", QLabel(self._entry.symlink_target))
        lay.addLayout(form)

        # Checksum verification box for regular files
        if not self._entry.is_dir and self._path.is_file():
            grp = QGroupBox("Checksum & Verification")
            g_lay = QVBoxLayout(grp)
            top = QHBoxLayout()
            self._hash_algo = QComboBox()
            for algo in SUPPORTED_ALGORITHMS:
                self._hash_algo.addItem(algo.upper(), algo)
            self._hash_algo.setCurrentIndex(2)
            btn_calc = QPushButton("Calculate")
            btn_calc.clicked.connect(self._calc_hash)
            top.addWidget(self._hash_algo)
            top.addWidget(btn_calc)
            g_lay.addLayout(top)

            self._hash_out = QLineEdit()
            self._hash_out.setReadOnly(True)
            self._hash_out.setPlaceholderText("Digest will appear here...")
            g_lay.addWidget(self._hash_out)

            ver_row = QHBoxLayout()
            self._hash_expect = QLineEdit()
            self._hash_expect.setPlaceholderText("Paste expected hash to verify...")
            btn_ver = QPushButton("Verify")
            btn_ver.clicked.connect(self._verify_hash)
            ver_row.addWidget(self._hash_expect, 1)
            ver_row.addWidget(btn_ver)
            g_lay.addLayout(ver_row)
            self._hash_status = QLabel("")
            g_lay.addWidget(self._hash_status)
            lay.addWidget(grp)

        lay.addStretch(1)
        self._tabs.addTab(tab, "General")

    def _on_stats_ready(self, total_bytes: int, files: int, dirs: int) -> None:
        self._lbl_size.setText(
            f"{format_size(total_bytes)} ({total_bytes:,} bytes) — {files} files, {dirs} folders"
        )

    def _apply_rename(self) -> None:
        new_name = self._name_edit.text().strip()
        if not new_name or new_name == self._entry.name:
            return
        try:
            self._path = rename_item(self._path, new_name)
            self._entry = inspect_entry(self._path, count_dir_items=True)
            self.setWindowTitle(f"{self._entry.name} — Properties")
            self.changed.emit()
        except Exception as exc:
            QMessageBox.critical(self, "Rename Error", str(exc))

    def _calc_hash(self) -> None:
        algo = str(self._hash_algo.currentData())
        digest = compute_checksum(self._path, algo)
        self._hash_out.setText(digest)
        QApplication.clipboard().setText(digest)
        self._hash_status.setText("Copied digest to clipboard.")

    def _verify_hash(self) -> None:
        algo = str(self._hash_algo.currentData())
        expected = self._hash_expect.text().strip()
        if not expected:
            return
        ok, actual = verify_checksum(self._path, expected, algo)
        self._hash_out.setText(actual)
        self._hash_status.setText("MATCH: Digest verified." if ok else "MISMATCH: Digest differs!")

    def _build_permissions_tab(self) -> None:
        tab = QWidget()
        lay = QVBoxLayout(tab)

        info_form = QFormLayout()
        info_form.addRow("Owner:", QLabel(self._entry.owner_name))
        info_form.addRow("Group:", QLabel(self._entry.group_name))
        lay.addLayout(info_form)

        grp = QGroupBox("POSIX Access Permissions")
        grid = QGridLayout(grp)
        grid.addWidget(QLabel("Scope"), 0, 0)
        grid.addWidget(QLabel("Read (r)"), 0, 1)
        grid.addWidget(QLabel("Write (w)"), 0, 2)
        grid.addWidget(QLabel("Execute (x)"), 0, 3)

        self._perm_boxes: dict[int, QCheckBox] = {}
        rows = [
            ("Owner", stat.S_IRUSR, stat.S_IWUSR, stat.S_IXUSR),
            ("Group", stat.S_IRGRP, stat.S_IWGRP, stat.S_IXGRP),
            ("Others", stat.S_IROTH, stat.S_IWOTH, stat.S_IXOTH),
        ]
        cur_mode = stat.S_IMODE(self._entry.mode)
        for r_idx, (label, r_bit, w_bit, x_bit) in enumerate(rows, start=1):
            grid.addWidget(QLabel(label), r_idx, 0)
            for c_idx, bit in enumerate((r_bit, w_bit, x_bit), start=1):
                cb = QCheckBox()
                cb.setChecked(bool(cur_mode & bit))
                cb.toggled.connect(self._sync_octal_from_boxes)
                grid.addWidget(cb, r_idx, c_idx)
                self._perm_boxes[bit] = cb
        lay.addWidget(grp)

        oct_row = QHBoxLayout()
        oct_row.addWidget(QLabel("Octal Mode:"))
        self._octal_edit = QLineEdit(format(cur_mode, "04o"))
        self._octal_edit.setMaximumWidth(90)
        self._octal_edit.editingFinished.connect(self._sync_boxes_from_octal)
        oct_row.addWidget(self._octal_edit)

        self._cb_exec_program = QCheckBox("Allow executing file as program")
        self._cb_exec_program.setChecked(bool(cur_mode & stat.S_IXUSR))
        self._cb_exec_program.toggled.connect(
            lambda checked: self._perm_boxes[stat.S_IXUSR].setChecked(checked)
        )
        oct_row.addWidget(self._cb_exec_program)

        self._cb_read_only = QCheckBox("Read-Only")
        self._cb_read_only.setChecked(not bool(cur_mode & (stat.S_IWUSR | stat.S_IWGRP | stat.S_IWOTH)))
        self._cb_read_only.toggled.connect(self._toggle_read_only_bits)
        oct_row.addWidget(self._cb_read_only)
        oct_row.addStretch(1)
        lay.addLayout(oct_row)

        apply_row = QHBoxLayout()
        btn_apply = QPushButton("Apply Permissions")
        btn_apply.clicked.connect(lambda: self._apply_perms(recursive=False))
        apply_row.addWidget(btn_apply)
        if self._entry.is_dir:
            btn_rec = QPushButton("Apply Recursively to Enclosed Files")
            btn_rec.setObjectName("DangerButton")
            btn_rec.clicked.connect(lambda: self._apply_perms(recursive=True))
            apply_row.addWidget(btn_rec)
        apply_row.addStretch(1)
        lay.addLayout(apply_row)
        lay.addStretch(1)
        self._tabs.addTab(tab, "Permissions")

    def _compute_mode_from_boxes(self) -> int:
        mode = 0
        for bit, cb in self._perm_boxes.items():
            if cb.isChecked():
                mode |= bit
        return mode

    def _toggle_read_only_bits(self, read_only: bool) -> None:
        if read_only:
            for bit in (stat.S_IWUSR, stat.S_IWGRP, stat.S_IWOTH):
                self._perm_boxes[bit].blockSignals(True)
                self._perm_boxes[bit].setChecked(False)
                self._perm_boxes[bit].blockSignals(False)
        else:
            self._perm_boxes[stat.S_IWUSR].blockSignals(True)
            self._perm_boxes[stat.S_IWUSR].setChecked(True)
            self._perm_boxes[stat.S_IWUSR].blockSignals(False)
        self._sync_octal_from_boxes()

    def _sync_octal_from_boxes(self) -> None:
        mode = self._compute_mode_from_boxes()
        self._octal_edit.setText(format(mode, "04o"))
        self._cb_exec_program.blockSignals(True)
        self._cb_exec_program.setChecked(bool(mode & stat.S_IXUSR))
        self._cb_exec_program.blockSignals(False)
        self._cb_read_only.blockSignals(True)
        self._cb_read_only.setChecked(not bool(mode & (stat.S_IWUSR | stat.S_IWGRP | stat.S_IWOTH)))
        self._cb_read_only.blockSignals(False)

    def _sync_boxes_from_octal(self) -> None:
        try:
            mode = int(self._octal_edit.text().strip(), 8)
            for bit, cb in self._perm_boxes.items():
                cb.blockSignals(True)
                cb.setChecked(bool(mode & bit))
                cb.blockSignals(False)
            self._cb_exec_program.blockSignals(True)
            self._cb_exec_program.setChecked(bool(mode & stat.S_IXUSR))
            self._cb_exec_program.blockSignals(False)
            self._cb_read_only.blockSignals(True)
            self._cb_read_only.setChecked(not bool(mode & (stat.S_IWUSR | stat.S_IWGRP | stat.S_IWOTH)))
            self._cb_read_only.blockSignals(False)
        except ValueError:
            pass

    def _apply_perms(self, *, recursive: bool) -> None:
        try:
            mode = int(self._octal_edit.text().strip(), 8)
            count = apply_permissions(self._path, mode, recursive=recursive)
            self._entry = inspect_entry(self._path, count_dir_items=True)
            self.changed.emit()
            QMessageBox.information(self, "Permissions Updated", f"Updated permissions on {count} item(s).")
        except Exception as exc:
            QMessageBox.critical(self, "Permission Error", str(exc))

    def _build_open_with_tab(self) -> None:
        tab = QWidget()
        lay = QVBoxLayout(tab)
        lay.addWidget(QLabel(f"Applications supporting {self._mime}:"))
        self._cb_all_apps = QCheckBox("Show all installed applications")
        self._cb_all_apps.toggled.connect(self._populate_apps)
        lay.addWidget(self._cb_all_apps)

        self._app_list = QListWidget()
        lay.addWidget(self._app_list, 1)

        row = QHBoxLayout()
        btn_open = QPushButton("Launch Selected")
        btn_open.clicked.connect(self._launch_selected_app)
        btn_default = QPushButton("Set as Default (xdg-mime)")
        btn_default.clicked.connect(self._set_default_app)
        row.addWidget(btn_open)
        row.addWidget(btn_default)
        lay.addLayout(row)
        self._populate_apps()
        self._tabs.addTab(tab, "Open With")

    def _populate_apps(self) -> None:
        self._app_list.clear()
        mime = None if self._cb_all_apps.isChecked() else self._mime
        self._apps = find_desktop_apps(mime_type=mime)
        for app in self._apps:
            item = QListWidgetItem(f"{app.name}  ({app.desktop_file.name})")
            self._app_list.addItem(item)

    def _selected_app(self) -> Optional[DesktopApp]:
        row = self._app_list.currentRow()
        if 0 <= row < len(self._apps):
            return self._apps[row]
        return None

    def _launch_selected_app(self) -> None:
        app = self._selected_app()
        if app:
            launch_desktop_app(app, [self._path])

    def _set_default_app(self) -> None:
        app = self._selected_app()
        if not app:
            return
        try:
            subprocess.run(
                ["xdg-mime", "default", app.desktop_file.name, self._mime],
                check=True,
                capture_output=True,
                text=True,
            )
            QMessageBox.information(self, "Default Set", f"Set {app.name} as default for {self._mime}.")
        except Exception as exc:
            QMessageBox.warning(self, "xdg-mime Failed", str(exc))

    def _build_emblems_tab(self) -> None:
        tab = QWidget()
        lay = QVBoxLayout(tab)
        grp = QGroupBox("Nemo Emblems")
        grid = QGridLayout(grp)
        active = set(self._metadata.get_emblems(self._path))
        self._emb_boxes: dict[str, QCheckBox] = {}
        for idx, (key, (label, _)) in enumerate(AVAILABLE_EMBLEMS.items()):
            cb = QCheckBox(label)
            cb.setChecked(key in active)
            cb.toggled.connect(lambda _=False, k=key: self._on_emblem_toggled(k))
            grid.addWidget(cb, idx // 2, idx % 2)
            self._emb_boxes[key] = cb
        lay.addWidget(grp)

        lay.addWidget(QLabel("File / Folder Notes:"))
        self._note_edit = QPlainTextEdit(self._metadata.get_note(self._path))
        lay.addWidget(self._note_edit, 1)
        btn_save_note = QPushButton("Save Note")
        btn_save_note.clicked.connect(self._save_note)
        lay.addWidget(btn_save_note)
        self._tabs.addTab(tab, "Emblems & Notes")

    def _on_emblem_toggled(self, key: str) -> None:
        self._metadata.toggle_emblem(self._path, key)
        self.changed.emit()

    def _save_note(self) -> None:
        self._metadata.set_note(self._path, self._note_edit.toPlainText())
        self.changed.emit()
        QMessageBox.information(self, "Saved", "Note saved for this item.")
