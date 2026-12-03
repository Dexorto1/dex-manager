"""Top curved HeaderDivision: root warning, navigation, breadcrumb pathbar, and action controls."""

from __future__ import annotations

import os
import urllib.parse
from pathlib import Path
from typing import Optional

from PyQt5.QtCore import Qt, QStringListModel, pyqtSignal
from PyQt5.QtWidgets import (
    QCompleter,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QSizePolicy,
    QStackedWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from ..core.config import DEFAULT_ICON_SIZE


class BreadcrumbBar(QFrame):
    """Nemo/Thunar-style clickable curved breadcrumb segments with sibling chevron menus."""

    pathClicked = pyqtSignal(str)
    editRequested = pyqtSignal()

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("PathBarFrame")
        self._layout = QHBoxLayout(self)
        self._layout.setContentsMargins(6, 3, 6, 3)
        self._layout.setSpacing(2)
        self._current_path = str(Path.home())

    def set_path(self, location: str) -> None:
        self._current_path = location
        while self._layout.count():
            item = self._layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()

        if location.startswith(("trash://", "recent://", "starred://", "search://")):
            btn = QToolButton(self)
            btn.setObjectName("BreadcrumbButton")
            btn.setProperty("currentSegment", "true")
            btn.setText(location)
            btn.clicked.connect(lambda: self.pathClicked.emit(location))
            self._layout.addWidget(btn)
            self._layout.addStretch(1)
            return

        if location.startswith(("ftp://", "ftps://", "cloud://", "sftp://", "smb://", "dav://", "davs://")):
            parsed = urllib.parse.urlparse(location)
            root_uri = f"{parsed.scheme}://{parsed.netloc}/"
            parts = [p for p in parsed.path.split("/") if p]
            segments: list[tuple[str, str]] = [(f"{parsed.scheme}://{parsed.netloc}", root_uri)]
            cur_p = ""
            for part in parts:
                cur_p += "/" + part
                segments.append((part, f"{parsed.scheme}://{parsed.netloc}{cur_p}"))
            for idx, (label, full_target) in enumerate(segments):
                is_last = idx == len(segments) - 1
                btn = QToolButton(self)
                btn.setObjectName("BreadcrumbButton")
                btn.setProperty("currentSegment", "true" if is_last else "false")
                btn.setText(label)
                btn.setToolTip(full_target)
                btn.clicked.connect(lambda _=False, t=full_target: self.pathClicked.emit(t))
                self._layout.addWidget(btn)
                if not is_last:
                    sep = QLabel("›")
                    sep.setObjectName("BreadcrumbSep")
                    self._layout.addWidget(sep)
            self._layout.addStretch(1)
            return

        path = Path(location)
        parts = path.parts
        accum = Path("/")
        segments: list[tuple[str, str]] = []
        for idx, part in enumerate(parts):
            if idx == 0 and part == "/":
                segments.append(("/", "/"))
            else:
                accum = accum / part
                segments.append((part, str(accum)))

        # Keep most recent segments visible if path is very deep
        if len(segments) > 6:
            segments = [segments[0], ("…", str(Path(segments[-5][1]).parent)), *segments[-4:]]

        for idx, (label, full_target) in enumerate(segments):
            is_last = idx == len(segments) - 1
            btn = QToolButton(self)
            btn.setObjectName("BreadcrumbButton")
            btn.setProperty("currentSegment", "true" if is_last else "false")
            btn.setText(label)
            btn.setToolTip(full_target)
            btn.clicked.connect(lambda _=False, t=full_target: self.pathClicked.emit(t))
            self._layout.addWidget(btn)

            if not is_last:
                chev = QToolButton(self)
                chev.setObjectName("BreadcrumbChevron")
                chev.setText("›")
                chev.setToolTip("Browse subfolders")
                chev.clicked.connect(lambda _=False, p=full_target, b=chev: self._open_sub_menu(p, b))
                self._layout.addWidget(chev)

        self._layout.addStretch(1)

    def _open_sub_menu(self, parent_dir: str, anchor: QToolButton) -> None:
        menu = QMenu(self)
        p = Path(parent_dir)
        try:
            subdirs = sorted(
                [d for d in p.iterdir() if d.is_dir() and not d.name.startswith(".")],
                key=lambda x: x.name.lower(),
            )[:40]
        except OSError:
            subdirs = []
        if not subdirs:
            act = menu.addAction("(No visible subfolders)")
            act.setEnabled(False)
        else:
            for d in subdirs:
                act = menu.addAction(d.name)
                act.triggered.connect(lambda _=False, target=str(d): self.pathClicked.emit(target))
        menu.exec_(anchor.mapToGlobal(anchor.rect().bottomLeft()))

    def mouseDoubleClickEvent(self, event: Any) -> None:
        self.editRequested.emit()
        super().mouseDoubleClickEvent(event)


class HeaderToolbar(QFrame):
    """Curved top header division containing navigation, dual-mode path bar, and quick controls."""

    backClicked = pyqtSignal()
    forwardClicked = pyqtSignal()
    upClicked = pyqtSignal()
    homeClicked = pyqtSignal()
    reloadClicked = pyqtSignal()
    pathSubmitted = pyqtSignal(str)
    viewModeSelected = pyqtSignal(str)
    zoomInClicked = pyqtSignal()
    zoomOutClicked = pyqtSignal()
    zoomResetClicked = pyqtSignal()
    uploadClicked = pyqtSignal()
    downloadClicked = pyqtSignal()
    deleteClicked = pyqtSignal()
    splitToggled = pyqtSignal(bool)
    inspectorToggled = pyqtSignal(bool)
    terminalToggled = pyqtSignal(bool)
    searchToggled = pyqtSignal(bool)
    themeQuickToggled = pyqtSignal()

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("HeaderDivision")
        root_layout = QVBoxLayout(self)
        root_layout.setContentsMargins(8, 5, 8, 5)
        root_layout.setSpacing(5)

        # Elevated root banner (shown only when running as root UID 0, like Thunar/Nemo)
        self._root_banner = QFrame(self)
        self._root_banner.setObjectName("RootWarningBanner")
        rb_lay = QHBoxLayout(self._root_banner)
        rb_lay.setContentsMargins(10, 4, 10, 4)
        rb_lbl = QLabel("WARNING: Running as ROOT administrator — exercise caution with file operations.", self._root_banner)
        rb_lay.addWidget(rb_lbl)
        self._root_banner.setVisible(os.geteuid() == 0)
        root_layout.addWidget(self._root_banner)

        row = QHBoxLayout()
        row.setSpacing(3)
        row.setAlignment(Qt.AlignVCenter)

        self.btn_back = self._make_btn("◀", "Back (Alt+Left)")
        self.btn_forward = self._make_btn("▶", "Forward (Alt+Right)")
        self.btn_up = self._make_btn("▲", "Parent Folder (Alt+Up)")
        self.btn_home = self._make_btn("⌂", "Home (Alt+Home)")
        self.btn_reload = self._make_btn("↻", "Reload (F5)")

        self.btn_back.clicked.connect(self.backClicked)
        self.btn_forward.clicked.connect(self.forwardClicked)
        self.btn_up.clicked.connect(self.upClicked)
        self.btn_home.clicked.connect(self.homeClicked)
        self.btn_reload.clicked.connect(self.reloadClicked)

        for b in (self.btn_back, self.btn_forward, self.btn_up, self.btn_home, self.btn_reload):
            row.addWidget(b, 0, Qt.AlignVCenter)

        row.addWidget(self._make_sep(), 0, Qt.AlignVCenter)

        # Dual-mode Thunar Location Bar (Breadcrumb pills <-> Ctrl+L Text Entry)
        self._path_stack = QStackedWidget(self)
        self._path_stack.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self._path_stack.setFixedHeight(28)

        self.breadcrumbs = BreadcrumbBar(self)
        self.breadcrumbs.pathClicked.connect(self.pathSubmitted)
        self.breadcrumbs.editRequested.connect(self.focus_path_entry)

        self.path_entry = QLineEdit(self)
        self.path_entry.setPlaceholderText("Enter path, ~, trash://, recent://, starred:// ...")
        self._completer_model: Optional[QStringListModel] = None
        self._completer: Optional[QCompleter] = None
        self.path_entry.textEdited.connect(self._refresh_path_completions)
        self.path_entry.returnPressed.connect(self._submit_entry)

        self._path_stack.addWidget(self.breadcrumbs)
        self._path_stack.addWidget(self.path_entry)
        row.addWidget(self._path_stack, 1)

        self.btn_edit_path = self._make_btn("✎", "Toggle Path Entry (Ctrl+L)", checkable=True)
        self.btn_edit_path.clicked.connect(self._toggle_path_mode)
        row.addWidget(self.btn_edit_path)

        # Compact Thunar View Mode Cluster
        self.btn_view_icons = self._make_btn("⊞", "Icon Grid View (Ctrl+1)", checkable=True)
        self.btn_view_details = self._make_btn("☰", "Details List View (Ctrl+2)", checkable=True)
        self.btn_view_compact = self._make_btn("▤", "Compact View (Ctrl+3)", checkable=True)
        self.btn_view_icons.clicked.connect(lambda: self.viewModeSelected.emit("icons"))
        self.btn_view_details.clicked.connect(lambda: self.viewModeSelected.emit("details"))
        self.btn_view_compact.clicked.connect(lambda: self.viewModeSelected.emit("compact"))

        # Explicit Zoom Cluster (works across Details, Icons, and Compact views)
        self.btn_zoom_out = self._make_btn("−", "Zoom Out (Ctrl+-)")
        self.btn_zoom_reset = self._make_btn("100%", "Reset Zoom (Ctrl+0)", wide=True)
        self.btn_zoom_in = self._make_btn("+", "Zoom In (Ctrl++)")
        self.btn_zoom_out.clicked.connect(self.zoomOutClicked)
        self.btn_zoom_reset.clicked.connect(self.zoomResetClicked)
        self.btn_zoom_in.clicked.connect(self.zoomInClicked)

        # Quick Actions: Upload, Download, Delete, Search
        self.btn_upload = self._make_btn("↑", "Upload Files to Remote / Target Folder")
        self.btn_download = self._make_btn("↓", "Download File or URL to Active Folder")
        self.btn_delete = self._make_btn("🗑", "Move to Trash / Delete Selected (Del)")
        self.btn_delete.setObjectName("DangerButton")
        self.btn_upload.clicked.connect(self.uploadClicked)
        self.btn_download.clicked.connect(self.downloadClicked)
        self.btn_delete.clicked.connect(self.deleteClicked)

        # Compact Tool Toggles
        self.btn_search = self._make_btn("⌕", "Search Files & Content (Ctrl+F)", checkable=True)
        self.btn_split = self._make_btn("◫", "Dual Pane Split View (F3)", checkable=True)
        self.btn_inspector = self._make_btn("◨", "Preview & Inspector Pane (F4)", checkable=True)
        self.btn_terminal = self._make_btn(">_", "Console & Operations Drawer (F9)", checkable=True)
        self.btn_theme = self._make_btn("◐", "Switch macOS Dark / macOS Light Theme")

        self.btn_search.toggled.connect(self.searchToggled)
        self.btn_split.toggled.connect(self.splitToggled)
        self.btn_inspector.toggled.connect(self.inspectorToggled)
        self.btn_terminal.toggled.connect(self.terminalToggled)
        self.btn_theme.clicked.connect(self.themeQuickToggled)

        groups = (
            (self.btn_upload, self.btn_download, self.btn_delete),
            (self.btn_view_icons, self.btn_view_details, self.btn_view_compact),
            (self.btn_zoom_out, self.btn_zoom_reset, self.btn_zoom_in),
            (self.btn_search, self.btn_split, self.btn_inspector, self.btn_terminal, self.btn_theme),
        )
        for grp in groups:
            row.addWidget(self._make_sep(), 0, Qt.AlignVCenter)
            for b in grp:
                row.addWidget(b, 0, Qt.AlignVCenter)

        root_layout.addLayout(row)

    def _make_sep(self) -> QFrame:
        sep = QFrame(self)
        sep.setObjectName("ToolbarSeparator")
        sep.setFixedSize(1, 18)
        return sep

    def set_zoom_percent(self, icon_px: int) -> None:
        pct = int(round((icon_px / float(DEFAULT_ICON_SIZE)) * 100.0))
        self.btn_zoom_reset.setText(f"{pct}%")

    def _make_btn(self, text: str, tip: str, *, checkable: bool = False, wide: bool = False) -> QToolButton:
        btn = QToolButton(self)
        btn.setObjectName("GhostButton")
        btn.setText(text)
        btn.setToolTip(tip)
        btn.setCheckable(checkable)
        btn.setAutoRaise(False)
        btn.setFixedHeight(28)
        if wide:
            btn.setMinimumWidth(46)
        else:
            btn.setFixedWidth(28)
        return btn

    def set_location(self, location: str) -> None:
        self.breadcrumbs.set_path(location)
        self.path_entry.setText(location)

    def set_nav_state(self, can_back: bool, can_forward: bool, can_up: bool) -> None:
        self.btn_back.setEnabled(can_back)
        self.btn_forward.setEnabled(can_forward)
        self.btn_up.setEnabled(can_up)

    def set_view_mode(self, mode: str) -> None:
        self.btn_view_icons.setChecked(mode == "icons")
        self.btn_view_details.setChecked(mode == "details")
        self.btn_view_compact.setChecked(mode == "compact")

    def _ensure_completer(self) -> QStringListModel:
        if self._completer_model is None or self._completer is None:
            self._completer_model = QStringListModel(self)
            completer = QCompleter(self._completer_model, self.path_entry)
            completer.setCaseSensitivity(Qt.CaseSensitive)
            completer.setCompletionMode(QCompleter.PopupCompletion)
            self.path_entry.setCompleter(completer)
            self._completer = completer
        return self._completer_model

    def focus_path_entry(self) -> None:
        self._ensure_completer()
        self._path_stack.setCurrentWidget(self.path_entry)
        self.btn_edit_path.setChecked(True)
        self.path_entry.setFocus()
        self.path_entry.selectAll()

    def show_breadcrumbs(self) -> None:
        self._path_stack.setCurrentWidget(self.breadcrumbs)
        self.btn_edit_path.setChecked(False)

    def _toggle_path_mode(self, checked: bool) -> None:
        if checked:
            self.focus_path_entry()
        else:
            self.show_breadcrumbs()

    def _refresh_path_completions(self, text: str) -> None:
        model = self._ensure_completer()
        raw = os.path.expanduser(text.strip())
        if not raw or raw.startswith(("trash://", "recent://", "starred://")):
            model.setStringList([])
            return
        p = Path(raw)
        search_dir = p if raw.endswith("/") and p.is_dir() else p.parent
        if not search_dir.is_dir():
            return
        try:
            dirs = sorted(
                str(d) for d in search_dir.iterdir()
                if d.is_dir() and not d.name.startswith(".")
            )[:32]
            model.setStringList(dirs)
        except OSError:
            model.setStringList([])

    def _submit_entry(self) -> None:
        raw = self.path_entry.text().strip()
        if raw.startswith("~"):
            raw = os.path.expanduser(raw)
        if raw:
            self.pathSubmitted.emit(raw)
        self.show_breadcrumbs()
