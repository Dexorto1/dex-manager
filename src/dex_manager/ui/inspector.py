"""Right Inspector & Preview Division: live preview, metadata, emblems, and checksums."""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Optional

from PyQt5.QtCore import Qt, QThread, pyqtSignal
from PyQt5.QtWidgets import (
    QApplication,
    QComboBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from ..core.archives import is_archive_path, list_archive
from ..core.checksums import SUPPORTED_ALGORITHMS, compute_checksum
from ..core.fs_ops import FileEntry, format_size, format_timestamp
from ..core.metadata import AVAILABLE_EMBLEMS, MetadataStore, detect_git_summary, guess_mime_type
from .icons import IMAGE_SUFFIXES, get_vector_icon, load_scaled_pixmap


class _ChecksumWorker(QThread):
    finishedHash = pyqtSignal(str, str, str)  # path, algo, digest

    def __init__(self, path: Path, algo: str) -> None:
        super().__init__()
        self._path = path
        self._algo = algo
        self._cancel = threading.Event()

    def cancel(self) -> None:
        self._cancel.set()

    def run(self) -> None:
        try:
            digest = compute_checksum(self._path, self._algo, cancel_event=self._cancel)
            self.finishedHash.emit(str(self._path), self._algo, digest)
        except Exception:
            pass


class InspectorDivision(QFrame):
    """Curved right division displaying Preview, Metadata, Emblems, and Checksums."""

    emblemChanged = pyqtSignal(str)
    propertiesRequested = pyqtSignal(Path)

    def __init__(self, metadata: MetadataStore, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("InspectorDivision")
        self._metadata = metadata
        self._current_entry: Optional[FileEntry] = None
        self._hash_worker: Optional[_ChecksumWorker] = None
        self.setMinimumWidth(250)
        self.setMaximumWidth(420)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        header = QFrame(self)
        header.setObjectName("DivisionHeader")
        h_lay = QHBoxLayout(header)
        h_lay.setContentsMargins(8, 6, 8, 6)
        stripe = QFrame(header)
        stripe.setObjectName("RedAccentStripe")
        stripe.setFixedSize(4, 16)
        h_lay.addWidget(stripe)
        h_lay.addWidget(QLabel("INSPECTOR & PREVIEW", header))
        h_lay.addStretch(1)
        outer.addWidget(header)

        scroll = QScrollArea(self)
        scroll.setObjectName("InspectorScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        body = QWidget()
        body.setObjectName("ScrollBody")
        self._body_lay = QVBoxLayout(body)
        self._body_lay.setContentsMargins(10, 10, 10, 10)
        self._body_lay.setSpacing(10)
        scroll.setWidget(body)
        outer.addWidget(scroll, 1)

        # Card 1: Visual / Text / Archive Preview
        self._preview_card = QFrame()
        self._preview_card.setObjectName("SubCard")
        pv_lay = QVBoxLayout(self._preview_card)
        pv_lay.setContentsMargins(10, 10, 10, 10)
        pv_lay.setSpacing(6)

        self._lbl_title = QLabel("No selection")
        self._lbl_title.setObjectName("HeadingLabel")
        self._lbl_title.setWordWrap(True)
        pv_lay.addWidget(self._lbl_title)

        self._lbl_git = QLabel("")
        self._lbl_git.setObjectName("SectionBadge")
        self._lbl_git.setVisible(False)
        pv_lay.addWidget(self._lbl_git)

        self._lbl_preview_img = QLabel()
        self._lbl_preview_img.setAlignment(Qt.AlignCenter)
        self._lbl_preview_img.setMinimumHeight(130)
        pv_lay.addWidget(self._lbl_preview_img)

        self._txt_preview = QPlainTextEdit()
        self._txt_preview.setObjectName("MonoPreview")
        self._txt_preview.setReadOnly(True)
        self._txt_preview.setMaximumHeight(180)
        self._txt_preview.setVisible(False)
        pv_lay.addWidget(self._txt_preview)
        self._body_lay.addWidget(self._preview_card)

        # Card 2: Properties Metadata Grid
        meta_card = QFrame()
        meta_card.setObjectName("SubCard")
        m_lay = QVBoxLayout(meta_card)
        m_lay.setContentsMargins(10, 10, 10, 10)
        m_lay.setSpacing(6)
        m_lay.addWidget(QLabel("DETAILS"))
        grid = QGridLayout()
        grid.setSpacing(4)
        self._meta_labels: dict[str, QLabel] = {}
        fields = ("Type", "Size", "Modified", "Permissions", "Owner", "Target")
        for row, key in enumerate(fields):
            k_lbl = QLabel(f"{key}:")
            k_lbl.setObjectName("MutedLabel")
            v_lbl = QLabel("—")
            v_lbl.setWordWrap(True)
            v_lbl.setTextInteractionFlags(Qt.TextSelectableByMouse)
            grid.addWidget(k_lbl, row, 0, Qt.AlignTop)
            grid.addWidget(v_lbl, row, 1)
            self._meta_labels[key] = v_lbl
        m_lay.addLayout(grid)

        self._btn_props = QPushButton("Full Properties & Permissions...")
        self._btn_props.clicked.connect(self._open_properties)
        m_lay.addWidget(self._btn_props)
        self._body_lay.addWidget(meta_card)

        # Card 3: Nemo Emblems
        emb_card = QFrame()
        emb_card.setObjectName("SubCard")
        e_lay = QVBoxLayout(emb_card)
        e_lay.setContentsMargins(10, 10, 10, 10)
        e_lay.setSpacing(6)
        e_lay.addWidget(QLabel("EMBLEMS & TAGS"))
        emb_grid = QGridLayout()
        emb_grid.setSpacing(5)
        self._emblem_btns: dict[str, QToolButton] = {}
        for idx, (key, (label, _)) in enumerate(AVAILABLE_EMBLEMS.items()):
            btn = QToolButton()
            btn.setText(label)
            btn.setCheckable(True)
            btn.clicked.connect(lambda _=False, k=key: self._toggle_emblem(k))
            emb_grid.addWidget(btn, idx // 2, idx % 2)
            self._emblem_btns[key] = btn
        e_lay.addLayout(emb_grid)
        self._body_lay.addWidget(emb_card)

        # Card 4: Checksum Calculator
        chk_card = QFrame()
        chk_card.setObjectName("SubCard")
        c_lay = QVBoxLayout(chk_card)
        c_lay.setContentsMargins(10, 10, 10, 10)
        c_lay.setSpacing(6)
        c_lay.addWidget(QLabel("CHECKSUM VERIFICATION"))
        row_c = QHBoxLayout()
        self._algo_combo = QComboBox()
        for algo in SUPPORTED_ALGORITHMS:
            self._algo_combo.addItem(algo.upper(), algo)
        self._algo_combo.setCurrentIndex(2)  # SHA256
        self._btn_hash = QPushButton("Compute")
        self._btn_hash.clicked.connect(self._compute_hash)
        row_c.addWidget(self._algo_combo)
        row_c.addWidget(self._btn_hash, 1)
        c_lay.addLayout(row_c)

        self._lbl_hash = QLabel("Select a file and click Compute.")
        self._lbl_hash.setWordWrap(True)
        self._lbl_hash.setTextInteractionFlags(Qt.TextSelectableByMouse)
        c_lay.addWidget(self._lbl_hash)
        self._body_lay.addWidget(chk_card)

        self._body_lay.addStretch(1)
        self.clear()

    def clear(self) -> None:
        self._current_entry = None
        self._lbl_title.setText("No item selected")
        self._lbl_git.setVisible(False)
        self._txt_preview.clear()
        self._txt_preview.setVisible(False)
        self._lbl_preview_img.clear()
        self._lbl_preview_img.setVisible(True)
        self._lbl_preview_img.setPixmap(get_vector_icon("folder", 48).pixmap(48, 48))
        for lbl in self._meta_labels.values():
            lbl.setText("—")
        for btn in self._emblem_btns.values():
            btn.setChecked(False)
            btn.setEnabled(False)
        self._btn_props.setEnabled(False)
        self._btn_hash.setEnabled(False)
        self._lbl_hash.setText("Select a file to compute MD5/SHA256.")

    def inspect_entries(self, entries: list[FileEntry], current_dir: Optional[Path] = None) -> None:
        if not entries:
            if current_dir and current_dir.is_dir():
                self._show_directory_overview(current_dir)
            else:
                self.clear()
            return

        if len(entries) > 1:
            total_sz = sum(e.size for e in entries if not e.is_dir)
            dirs = sum(1 for e in entries if e.is_dir)
            files = len(entries) - dirs
            self._current_entry = entries[0]
            self._lbl_title.setText(f"{len(entries)} items selected")
            self._lbl_git.setVisible(False)
            self._txt_preview.setVisible(False)
            self._lbl_preview_img.setVisible(True)
            self._lbl_preview_img.setPixmap(get_vector_icon("file", 64).pixmap(64, 64))
            self._meta_labels["Type"].setText(f"{dirs} folders, {files} files")
            self._meta_labels["Size"].setText(format_size(total_sz))
            self._meta_labels["Modified"].setText("Multiple")
            self._meta_labels["Permissions"].setText("Mixed")
            self._meta_labels["Owner"].setText("—")
            self._meta_labels["Target"].setText("—")
            for btn in self._emblem_btns.values():
                btn.setEnabled(False)
            self._btn_props.setEnabled(True)
            self._btn_hash.setEnabled(False)
            return

        self._show_single_entry(entries[0])

    def _show_directory_overview(self, directory: Path) -> None:
        self._current_entry = None
        self._lbl_title.setText(directory.name or str(directory))
        git_info = detect_git_summary(directory)
        self._lbl_git.setVisible(bool(git_info))
        if git_info:
            self._lbl_git.setText(git_info)
        self._txt_preview.setVisible(False)
        self._lbl_preview_img.setVisible(True)
        self._lbl_preview_img.setPixmap(get_vector_icon("folder", 64).pixmap(64, 64))
        self._meta_labels["Type"].setText("Current Directory")
        self._meta_labels["Size"].setText("—")
        self._meta_labels["Modified"].setText("—")
        self._meta_labels["Permissions"].setText("—")
        self._meta_labels["Owner"].setText("—")
        self._meta_labels["Target"].setText(str(directory))
        for btn in self._emblem_btns.values():
            btn.setEnabled(False)
        self._btn_props.setEnabled(False)
        self._btn_hash.setEnabled(False)

    def _show_single_entry(self, entry: FileEntry) -> None:
        self._current_entry = entry
        self._lbl_title.setText(entry.name)
        self._btn_props.setEnabled(True)

        # Emblems
        active_emblems = set(self._metadata.get_emblems(entry.path))
        for key, btn in self._emblem_btns.items():
            btn.setEnabled(True)
            btn.setChecked(key in active_emblems)

        # Git badge if directory
        git_info = detect_git_summary(entry.path) if entry.is_dir else None
        self._lbl_git.setVisible(bool(git_info))
        if git_info:
            self._lbl_git.setText(git_info)

        # Metadata
        mime = "Folder" if entry.is_dir else guess_mime_type(entry.path)
        self._meta_labels["Type"].setText(mime)
        if entry.is_dir:
            self._meta_labels["Size"].setText(
                f"{entry.item_count} items" if entry.item_count is not None else "Directory"
            )
        else:
            self._meta_labels["Size"].setText(f"{format_size(entry.size)} ({entry.size:,} B)")
        self._meta_labels["Modified"].setText(format_timestamp(entry.mtime))
        self._meta_labels["Permissions"].setText(f"{entry.permissions_str} ({entry.permissions_octal})")
        self._meta_labels["Owner"].setText(f"{entry.owner_name}:{entry.group_name}")
        self._meta_labels["Target"].setText(entry.symlink_target or "—")

        # Preview rendering
        self._txt_preview.setVisible(False)
        self._lbl_preview_img.setVisible(True)
        self._btn_hash.setEnabled(not entry.is_dir and entry.path.is_file())
        self._lbl_hash.setText("Click Compute to verify digest." if not entry.is_dir else "Folder (no hash).")

        if entry.is_dir:
            self._lbl_preview_img.setPixmap(get_vector_icon("folder", 72).pixmap(72, 72))
            try:
                children = sorted(entry.path.iterdir(), key=lambda x: x.name.lower())[:16]
                if children:
                    lines = [f"{'[DIR] ' if c.is_dir() else '      '}{c.name}" for c in children]
                    self._txt_preview.setPlainText("\n".join(lines))
                    self._txt_preview.setVisible(True)
            except OSError:
                pass
            return

        suffix = entry.path.suffix.lower()
        self._lbl_preview_img.clear()
        self._txt_preview.clear()
        if suffix in IMAGE_SUFFIXES and entry.size <= 16 * 1024 * 1024:
            scaled, orig_w, orig_h = load_scaled_pixmap(entry.path, 220, 150)
            if not scaled.isNull():
                self._lbl_preview_img.setPixmap(scaled)
                self._meta_labels["Type"].setText(f"{mime} ({orig_w}×{orig_h})")
                return

        if is_archive_path(entry.path):
            self._lbl_preview_img.setPixmap(get_vector_icon("archive", 64).pixmap(64, 64))
            try:
                arc_items = list_archive(entry.path, limit=25)
                if arc_items:
                    lines = [f"{a.name}  ({format_size(a.size)})" for a in arc_items]
                    self._txt_preview.setPlainText("\n".join(lines))
                    self._txt_preview.setVisible(True)
            except Exception:
                pass
            return

        # Text preview (capped at 6 KiB for minimal RAM)
        try:
            with entry.path.open("rb") as fp:
                chunk = fp.read(6144)
            if chunk and b"\x00" not in chunk[:2048]:
                self._lbl_preview_img.setVisible(False)
                self._txt_preview.setPlainText(chunk.decode("utf-8", errors="replace"))
                self._txt_preview.setVisible(True)
                return
        except OSError:
            pass

        self._lbl_preview_img.setPixmap(get_vector_icon("file", 64).pixmap(64, 64))

    def _toggle_emblem(self, emblem_key: str) -> None:
        if self._current_entry is None:
            return
        self._metadata.toggle_emblem(self._current_entry.path, emblem_key)
        self.emblemChanged.emit(str(self._current_entry.path))

    def _open_properties(self) -> None:
        if self._current_entry is not None:
            self.propertiesRequested.emit(self._current_entry.path)

    def _compute_hash(self) -> None:
        if self._current_entry is None or self._current_entry.is_dir:
            return
        if self._hash_worker and self._hash_worker.isRunning():
            self._hash_worker.cancel()
            self._hash_worker.wait(200)

        algo = str(self._algo_combo.currentData())
        self._lbl_hash.setText(f"Computing {algo.upper()}...")
        self._hash_worker = _ChecksumWorker(self._current_entry.path, algo)
        self._hash_worker.finishedHash.connect(self._on_hash_ready)
        self._hash_worker.start()

    def _on_hash_ready(self, path_str: str, algo: str, digest: str) -> None:
        if self._current_entry and str(self._current_entry.path) == path_str:
            self._lbl_hash.setText(f"{algo.upper()}:\n{digest}")
            QApplication.clipboard().setText(digest)
