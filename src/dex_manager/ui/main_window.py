"""MainWindow orchestrating all Dex Manager sections, divisions, menus, and tools."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from collections import deque
from pathlib import Path
from typing import Any, Optional

from PyQt5.QtCore import QMimeData, Qt, QTimer, QUrl, pyqtSignal
from PyQt5.QtGui import QFont, QKeySequence
from PyQt5.QtWidgets import (
    QApplication,
    QFileDialog,
    QInputDialog,
    QLabel,
    QMainWindow,
    QMenu,
    QMessageBox,
    QShortcut,
    QSlider,
    QSplitter,
    QToolBar,
    QToolButton,
    QToolTip,
    QVBoxLayout,
    QWidget,
)

from .. import __app_name__, __display_name__, __version__
from ..core.bookmarks import BookmarkStore, StarredStore, get_xdg_user_places
from ..core.config import DEFAULT_ICON_SIZE, MAX_ICON_SIZE, MIN_ICON_SIZE, ZOOM_STEP, AppConfig
from ..core.font_resolver import FontSpec, detect_monospace_font, detect_thunar_font
from ..core.fs_ops import (
    FileEntry,
    copy_items,
    create_directory,
    create_empty_file,
    create_symlink,
    delete_permanently,
    duplicate_items,
    format_size,
    move_items,
)
from ..core.memory import format_rss_mib, trim_process_memory
from ..core.metadata import (
    MetadataStore,
    guess_mime_type,
    launch_external_terminal,
    open_with_system_default,
)
from ..core.mounts import get_filesystem_space
from ..core.theme import build_qpalette, build_stylesheet, get_palette
from ..core.undo import UndoManager, UndoRecord
from ..core.vfs import is_vfs_uri
from .icons import clear_thumbnail_cache, get_app_icon
from .pane import FilePane
from .sidebar import SidebarDivision
from .toolbar import HeaderToolbar


class MainWindow(QMainWindow):
    """Primary desktop window for Dex Manager."""

    newWindowRequested = pyqtSignal(str)
    windowClosed = pyqtSignal(object)

    def __init__(
        self,
        initial_paths: Optional[list[str]] = None,
        config: Optional[AppConfig] = None,
    ) -> None:
        super().__init__()
        self._config = config or AppConfig.load()
        self._bookmarks = BookmarkStore()
        self._starred = StarredStore()
        self._metadata = MetadataStore()
        self._undo = UndoManager()
        self._custom_actions_store: Any = None
        self._clipboard_mode: str = "copy"  # "copy" | "cut"
        self._clipboard_paths: list[Path] = []
        self._initial_paths: Optional[list[str]] = initial_paths
        self._op_log_buffer: deque[str] = deque(maxlen=40)
        self._theme_initialized: bool = False
        self._cached_ui_font: Optional[FontSpec] = None
        self._cached_mono_font: Optional[FontSpec] = None
        self._idle_trim_timer = QTimer(self)
        self._idle_trim_timer.setSingleShot(True)
        self._idle_trim_timer.timeout.connect(self._run_idle_trim)

        self.setWindowTitle(f"{__display_name__}")
        self.setWindowIcon(get_app_icon())
        self.setWindowFlags(Qt.Window)
        self.setAttribute(Qt.WA_DeleteOnClose, True)
        self.resize(self._config.window_width, self._config.window_height)

        # 1. Native Docked Main Toolbar
        self._main_toolbar = QToolBar("Navigation", self)
        self._main_toolbar.setObjectName("MainAppToolbar")
        self._main_toolbar.setMovable(False)
        self._main_toolbar.setFloatable(False)
        self.toolbar = HeaderToolbar(self)
        self._main_toolbar.addWidget(self.toolbar)
        self.addToolBar(Qt.TopToolBarArea, self._main_toolbar)

        # Central application workspace
        central = QWidget(self)
        self.setCentralWidget(central)
        main_lay = QVBoxLayout(central)
        main_lay.setContentsMargins(6, 6, 6, 4)
        main_lay.setSpacing(6)

        # 2. Vertical Main Splitter (Workspace Row | Bottom Drawer)
        self._v_splitter = QSplitter(Qt.Vertical, self)
        main_lay.addWidget(self._v_splitter, 1)

        # Workspace Horizontal Splitter (Sidebar | Dual Pane Splitter | Inspector)
        self._h_splitter = QSplitter(Qt.Horizontal, self)
        self._v_splitter.addWidget(self._h_splitter)

        # 2A. Sidebar Division
        self.sidebar = SidebarDivision(self._bookmarks, self)
        self.sidebar.set_mode(self._config.sidebar_mode)
        self._h_splitter.addWidget(self.sidebar)

        # 2B. Center Dual-Pane Splitter
        self._pane_splitter = QSplitter(
            Qt.Vertical if self._config.split_orientation == "vertical" else Qt.Horizontal,
            self,
        )
        self._h_splitter.addWidget(self._pane_splitter)

        start_left = (
            initial_paths[0]
            if initial_paths
            else (self._config.open_tabs_left[0] if self._config.open_tabs_left else str(Path.home()))
        )

        self.left_pane = FilePane(self._config, self._metadata, self._starred, start_left, self)
        self.right_pane: Optional[FilePane] = None
        if not initial_paths:
            for extra in self._config.open_tabs_left[1:]:
                self.left_pane.add_tab(extra, switch=False)

        self._pane_splitter.addWidget(self.left_pane)
        self._active_pane: FilePane = self.left_pane
        if self._config.dual_pane:
            self._ensure_right_pane()

        # 2C. Right Inspector Division (lazy-created on F4 so default matches Thunar)
        self.inspector: Any = None
        if self._config.show_inspector:
            self._ensure_inspector()

        self._h_splitter.setStretchFactor(0, 0)
        self._h_splitter.setStretchFactor(1, 1)
        self._h_splitter.setStretchFactor(2, 0)

        # 3. Bottom Workbench Console & Operations Drawer (lazy-created on F9)
        self.bottom_drawer: Any = None
        if self._config.show_bottom_drawer:
            self._ensure_bottom_drawer()
        self._v_splitter.setStretchFactor(0, 1)
        self._v_splitter.setStretchFactor(1, 0)

        # 4. Native Application Status Bar
        self._build_status_bar()

        # 5. Menu Bar & Shortcuts
        self._build_menus()
        self._wire_signals()
        self._register_shortcuts()

        # Sync initial division button states & theme
        self.sidebar.setVisible(self._config.show_sidebar)
        self.toolbar.btn_split.setChecked(self._config.dual_pane)
        self.toolbar.btn_inspector.setChecked(self._config.show_inspector)
        self.toolbar.btn_terminal.setChecked(self._config.show_bottom_drawer)
        self.apply_theme_and_font()
        self._sync_ui_from_active_pane()

        if self._config.window_maximized:
            self.setWindowState(Qt.WindowMaximized)

    def _build_status_bar(self) -> None:
        sb = self.statusBar()
        sb.setObjectName("StatusBarDivision")
        sb.setSizeGripEnabled(True)

        self._lbl_items = QLabel("0 items")
        self._lbl_selected = QLabel("")
        self._lbl_space = QLabel("")
        self._lbl_font_badge = QLabel("")

        self._btn_sb_zoom_out = QToolButton()
        self._btn_sb_zoom_out.setObjectName("GhostButton")
        self._btn_sb_zoom_out.setText("−")
        self._btn_sb_zoom_out.setToolTip("Zoom Out (Ctrl+-)")
        self._btn_sb_zoom_out.clicked.connect(lambda: self._step_zoom(-ZOOM_STEP))

        self._zoom_slider = QSlider(Qt.Horizontal)
        self._zoom_slider.setRange(MIN_ICON_SIZE, MAX_ICON_SIZE)
        self._zoom_slider.setSingleStep(ZOOM_STEP)
        self._zoom_slider.setPageStep(ZOOM_STEP)
        self._zoom_slider.setFixedWidth(165)
        self._zoom_slider.setValue(self._config.icon_size)
        self._zoom_slider.setToolTip("Adjust Icon Size (24px – 256px)")
        self._zoom_slider.valueChanged.connect(self._on_zoom_changed)

        self._btn_sb_zoom_in = QToolButton()
        self._btn_sb_zoom_in.setObjectName("GhostButton")
        self._btn_sb_zoom_in.setText("+")
        self._btn_sb_zoom_in.setToolTip("Zoom In (Ctrl++)")
        self._btn_sb_zoom_in.clicked.connect(lambda: self._step_zoom(ZOOM_STEP))

        self._btn_status_hidden = QToolButton()
        self._btn_status_hidden.setText("Hidden")
        self._btn_status_hidden.setCheckable(True)
        self._btn_status_hidden.setToolTip("Toggle Hidden Files (Ctrl+H)")
        self._btn_status_hidden.toggled.connect(self._toggle_hidden_files)

        sb.addWidget(self._lbl_items)
        sb.addWidget(self._lbl_selected, 1)
        sb.addPermanentWidget(self._lbl_space)
        sb.addPermanentWidget(self._lbl_font_badge)
        sb.addPermanentWidget(self._btn_status_hidden)
        sb.addPermanentWidget(self._btn_sb_zoom_out)
        sb.addPermanentWidget(self._zoom_slider)
        sb.addPermanentWidget(self._btn_sb_zoom_in)

    def _build_menus(self) -> None:
        mb = self.menuBar()
        mb.setVisible(self._config.show_menubar)

        # File Menu
        m_file = mb.addMenu("&File")
        m_file.addAction("New Window", self._open_new_window, QKeySequence("Ctrl+N"))
        m_file.addAction("New Tab", lambda: self.active_pane().add_tab(self.active_pane().current_location()), QKeySequence("Ctrl+T"))
        m_file.addSeparator()
        m_file.addAction("New Folder...", self._create_new_folder, QKeySequence("Ctrl+Shift+N"))
        self._m_new_doc = m_file.addMenu("Create Document")
        self._m_new_doc.aboutToShow.connect(self._populate_templates_menu)
        m_file.addSeparator()
        m_file.addAction("Open Terminal Here", self._open_external_terminal, QKeySequence("F10"))
        m_file.addAction("Connect to Server...", self._open_connect_server, QKeySequence("Ctrl+K"))
        m_file.addAction("Open as Administrator (Root)", self._open_as_root)
        m_file.addSeparator()
        m_file.addAction("Properties...", self._open_properties, QKeySequence("Alt+Return"))
        m_file.addAction("Close Tab", lambda: self.active_pane().close_tab(self.active_pane().tab_bar.currentIndex()), QKeySequence("Ctrl+W"))
        m_file.addAction("Quit", self.close, QKeySequence("Ctrl+Q"))

        # Edit Menu
        m_edit = mb.addMenu("&Edit")
        self._act_undo = m_edit.addAction("Undo", self._perform_undo, QKeySequence("Ctrl+Z"))
        self._act_redo = m_edit.addAction("Redo", self._perform_redo, QKeySequence("Ctrl+Y"))
        m_edit.addSeparator()
        m_edit.addAction("Cut", self._cut_selection, QKeySequence("Ctrl+X"))
        m_edit.addAction("Copy", self._copy_selection, QKeySequence("Ctrl+C"))
        m_edit.addAction("Paste", self._paste_into_active, QKeySequence("Ctrl+V"))
        m_edit.addAction("Duplicate", self._duplicate_selection, QKeySequence("Ctrl+D"))
        m_edit.addAction("Create Symlink", self._make_symlink)
        m_edit.addSeparator()
        m_edit.addAction("Copy To...", lambda: self._copy_or_move_to(move=False))
        m_edit.addAction("Move To...", lambda: self._copy_or_move_to(move=True))
        m_edit.addSeparator()
        m_edit.addAction("Rename", lambda: self.active_pane().start_inline_rename(), QKeySequence("F2"))
        m_edit.addAction("Bulk Rename (Thunar)...", self._open_bulk_rename, QKeySequence("Shift+F2"))
        m_edit.addSeparator()
        m_edit.addAction("Select All", lambda: self.active_pane().select_all(), QKeySequence("Ctrl+A"))
        m_edit.addAction("Invert Selection", lambda: self.active_pane().invert_selection(), QKeySequence("Ctrl+Shift+I"))
        m_edit.addSeparator()
        m_edit.addAction("Move to Trash", self._trash_selection, QKeySequence("Delete"))
        m_edit.addAction("Delete Permanently", self._delete_selection_permanently, QKeySequence("Shift+Delete"))
        m_edit.addSeparator()
        m_edit.addAction("Preferences...", self._open_preferences, QKeySequence("Ctrl+,"))

        # View Menu
        m_view = mb.addMenu("&View")
        m_view.addAction("Icon Grid View", lambda: self._set_view_mode("icons"), QKeySequence("Ctrl+1"))
        m_view.addAction("Details List View", lambda: self._set_view_mode("details"), QKeySequence("Ctrl+2"))
        m_view.addAction("Compact View", lambda: self._set_view_mode("compact"), QKeySequence("Ctrl+3"))
        m_view.addSeparator()
        m_view.addAction("Show Hidden Files", self._toggle_hidden_action, QKeySequence("Ctrl+H"))
        m_view.addAction("Quick Filter Strip", lambda: self.active_pane().show_quick_filter(), QKeySequence("Ctrl+S"))
        m_view.addAction("Deep Search Bar", lambda: self.toolbar.btn_search.toggle(), QKeySequence("Ctrl+F"))
        m_view.addSeparator()
        m_view.addAction("Toggle Sidebar", self._toggle_sidebar, QKeySequence("Ctrl+B"))
        m_view.addAction("Toggle Split View", lambda: self.toolbar.btn_split.toggle(), QKeySequence("F3"))
        m_view.addAction("Flip Split Horizontal / Vertical", self._flip_split_orientation)
        m_view.addAction("Toggle Preview & Inspector", lambda: self.toolbar.btn_inspector.toggle(), QKeySequence("F4"))
        m_view.addAction("Toggle Workbench Console", lambda: self.toolbar.btn_terminal.toggle(), QKeySequence("F9"))
        m_view.addAction("Toggle Menu Bar", self._toggle_menubar, QKeySequence("Ctrl+M"))
        m_view.addSeparator()
        m_view.addAction("Zoom In", lambda: self._step_zoom(ZOOM_STEP), QKeySequence("Ctrl++"))
        m_view.addAction("Zoom Out", lambda: self._step_zoom(-ZOOM_STEP), QKeySequence("Ctrl+-"))
        m_view.addAction("Reset Zoom (100%)", self._reset_zoom, QKeySequence("Ctrl+0"))
        m_sort = m_view.addMenu("Sort By")
        self._sort_ascending = True
        m_sort.addAction("Name", lambda: self._sort_active_pane(0), QKeySequence("Ctrl+Alt+1"))
        m_sort.addAction("Size", lambda: self._sort_active_pane(1), QKeySequence("Ctrl+Alt+2"))
        m_sort.addAction("Type", lambda: self._sort_active_pane(2), QKeySequence("Ctrl+Alt+3"))
        m_sort.addAction("Date Modified", lambda: self._sort_active_pane(3), QKeySequence("Ctrl+Alt+4"))
        m_sort.addSeparator()
        m_sort.addAction("Reverse Sort Order", self._reverse_sort_order, QKeySequence("Ctrl+Alt+R"))
        m_view.addAction("Reload", lambda: self.active_pane().reload(), QKeySequence("F5"))

        # Go Menu
        m_go = mb.addMenu("&Go")
        m_go.addAction("Back", lambda: self.active_pane().go_back(), QKeySequence("Alt+Left"))
        m_go.addAction("Forward", lambda: self.active_pane().go_forward(), QKeySequence("Alt+Right"))
        m_go.addAction("Parent Folder", lambda: self.active_pane().go_up(), QKeySequence("Alt+Up"))
        m_go.addAction("Home", lambda: self.active_pane().navigate_to(str(Path.home())), QKeySequence("Alt+Home"))
        m_go.addAction("Edit Path...", self.toolbar.focus_path_entry, QKeySequence("Ctrl+L"))
        m_go.addSeparator()
        for place in get_xdg_user_places():
            m_go.addAction(place.label, lambda _=False, p=place.path: self.active_pane().navigate_to(p))
        m_go.addSeparator()
        m_go.addAction("Recent Files", lambda: self.active_pane().navigate_to("recent://"))
        m_go.addAction("Starred Items", lambda: self.active_pane().navigate_to("starred://"))
        m_go.addAction("Trash", lambda: self.active_pane().navigate_to("trash://"))

        # Bookmarks Menu
        m_bm = mb.addMenu("&Bookmarks")
        m_bm.addAction("Bookmark Current Folder", lambda: self.sidebar.add_bookmark(self.active_pane().current_location()))
        m_bm.addSeparator()
        self._m_bm = m_bm
        m_bm.aboutToShow.connect(self._populate_bookmarks_menu)

        # Tools Menu
        m_tools = mb.addMenu("&Tools")
        m_tools.addAction("Upload Files...", self._upload_action)
        m_tools.addAction("Download File / URL...", self._download_action)
        m_tools.addSeparator()
        m_tools.addAction("Copy Selected to Other Pane", lambda: self._transfer_to_other_pane(move=False), QKeySequence("F7"))
        m_tools.addAction("Move Selected to Other Pane", lambda: self._transfer_to_other_pane(move=True), QKeySequence("F8"))
        m_tools.addSeparator()
        m_tools.addAction("Bulk Rename (Thunar)...", self._open_bulk_rename)
        m_tools.addAction("Configure Custom Actions...", self._open_custom_actions)
        m_tools.addAction("Compare Selected Files / Folders...", self._open_diff)
        m_tools.addAction("Disk Usage Analyzer...", self._open_disk_usage)
        m_tools.addSeparator()
        m_tools.addAction("Compress Selected...", self._open_compress)
        m_tools.addAction("Extract Selected Here", self._extract_selected_here)
        m_tools.addSeparator()
        m_tools.addAction("Copy Full Path", self._copy_paths_to_clipboard)
        m_tools.addAction("Trim Unused RAM Now", self._trim_memory_now, QKeySequence("Ctrl+Shift+M"))
        m_tools.addAction("Empty Trash...", self._empty_trash_confirm)

        # Tabs Menu
        m_tabs = mb.addMenu("&Tabs")
        m_tabs.addAction("New Tab", lambda: self.active_pane().add_tab(self.active_pane().current_location()))
        m_tabs.addAction("Duplicate Tab", lambda: self.active_pane().duplicate_current_tab())
        m_tabs.addAction("Reopen Closed Tab", lambda: self.active_pane().reopen_closed_tab(), QKeySequence("Ctrl+Shift+T"))
        m_tabs.addAction("Switch Active Split Pane", self._switch_active_pane, QKeySequence("F6"))

        # Help Menu
        m_help = mb.addMenu("&Help")
        m_help.addAction("Keyboard Shortcuts", self._show_shortcuts_help)
        m_help.addAction("About Dex Manager", self._show_about)

    def _wire_pane_signals(self, pane: FilePane) -> None:
        pane.activated.connect(self._set_active_pane)
        pane.locationChanged.connect(lambda loc, p=pane: self._on_pane_location_changed(p, loc))
        pane.selectionChanged.connect(lambda entries, p=pane: self._on_pane_selection_changed(p, entries))
        pane.openEntryRequested.connect(lambda entry, p=pane: self._open_entry(p, entry))
        pane.contextMenuRequested.connect(self._show_file_context_menu)
        pane.renameOccurred.connect(self._on_inline_rename)
        pane.dropRequested.connect(self._on_drop_requested)
        pane.moveTabToOtherPane.connect(self._open_in_other_pane)
        pane.zoomStepRequested.connect(self._step_zoom)
        pane.statusMessage.connect(self._show_status)

    def _ensure_right_pane(self) -> FilePane:
        if self.right_pane is None:
            start_right = (
                self._initial_paths[1]
                if self._initial_paths and len(self._initial_paths) > 1
                else (self._config.open_tabs_right[0] if self._config.open_tabs_right else self.left_pane.current_location())
            )
            rp = FilePane(self._config, self._metadata, self._starred, start_right, self)
            if not self._initial_paths:
                for extra in self._config.open_tabs_right[1:]:
                    rp.add_tab(extra, switch=False)
            self._wire_pane_signals(rp)
            rp.set_active(False)
            self._pane_splitter.addWidget(rp)
            self.right_pane = rp
        return self.right_pane

    def _release_right_pane(self) -> None:
        if self.right_pane is not None:
            self._config.open_tabs_right = self.right_pane.tab_locations()
            if self._active_pane is self.right_pane:
                self._set_active_pane(self.left_pane)
            self.right_pane.cleanup()
            self.right_pane.setParent(None)
            self.right_pane.deleteLater()
            self.right_pane = None
            trim_process_memory()

    def _ensure_bottom_drawer(self) -> Any:
        if self.bottom_drawer is None:
            from .bottom_drawer import BottomDrawerDivision

            bd = BottomDrawerDivision(self._undo, self)
            bd.undoRequested.connect(self._perform_undo)
            bd.redoRequested.connect(self._perform_redo)
            bd.directoryChangedFromTerminal.connect(lambda p: self.active_pane().navigate_to(p))
            bd.commandFinishedRefresh.connect(self._reload_all_panes)
            for msg in self._op_log_buffer:
                bd.log_operation(msg)
            loc = self.active_pane().current_location()
            if not loc.startswith(("trash://", "recent://", "starred://", "search://")):
                bd.set_cwd(Path(loc))
            self._v_splitter.addWidget(bd)
            self.bottom_drawer = bd
        return self.bottom_drawer

    def _release_bottom_drawer(self) -> None:
        if self.bottom_drawer is not None:
            self.bottom_drawer.setParent(None)
            self.bottom_drawer.deleteLater()
            self.bottom_drawer = None
            trim_process_memory()

    def _ensure_inspector(self) -> Any:
        if self.inspector is None:
            from .inspector import InspectorDivision

            insp = InspectorDivision(self._metadata, self)
            insp.emblemChanged.connect(lambda _p: self.active_pane().reload())
            insp.propertiesRequested.connect(lambda path: self._open_properties_for(path))
            self._h_splitter.addWidget(insp)
            self.inspector = insp
        return self.inspector

    def _release_inspector(self) -> None:
        if self.inspector is not None:
            self.inspector.setParent(None)
            self.inspector.deleteLater()
            self.inspector = None
            trim_process_memory()

    def _wire_signals(self) -> None:
        self.toolbar.backClicked.connect(lambda: self.active_pane().go_back())
        self.toolbar.forwardClicked.connect(lambda: self.active_pane().go_forward())
        self.toolbar.upClicked.connect(lambda: self.active_pane().go_up())
        self.toolbar.homeClicked.connect(lambda: self.active_pane().navigate_to(str(Path.home())))
        self.toolbar.reloadClicked.connect(lambda: self.active_pane().reload())
        self.toolbar.pathSubmitted.connect(lambda p: self.active_pane().navigate_to(p))
        self.toolbar.viewModeSelected.connect(self._set_view_mode)
        self.toolbar.zoomOutClicked.connect(lambda: self._step_zoom(-ZOOM_STEP))
        self.toolbar.zoomResetClicked.connect(self._reset_zoom)
        self.toolbar.zoomInClicked.connect(lambda: self._step_zoom(ZOOM_STEP))
        self.toolbar.uploadClicked.connect(self._upload_action)
        self.toolbar.downloadClicked.connect(self._download_action)
        self.toolbar.deleteClicked.connect(self._trash_selection)
        self.toolbar.splitToggled.connect(self._toggle_split_pane)
        self.toolbar.inspectorToggled.connect(self._toggle_inspector)
        self.toolbar.terminalToggled.connect(self._toggle_bottom_drawer)
        self.toolbar.searchToggled.connect(lambda v: self.active_pane().toggle_search_bar(v))
        self.toolbar.themeQuickToggled.connect(self._quick_toggle_theme)

        self.sidebar.locationSelected.connect(lambda p: self.active_pane().navigate_to(p))
        self.sidebar.openInNewTabRequested.connect(lambda p: self.active_pane().add_tab(p))
        self.sidebar.openInOtherPaneRequested.connect(self._open_in_other_pane)
        self.sidebar.connectServerRequested.connect(self._open_connect_server)
        self.sidebar.modeChanged.connect(self._on_sidebar_mode_changed)
        self.sidebar.statusMessage.connect(self._show_status)

        self._wire_pane_signals(self.left_pane)

    def _register_shortcuts(self) -> None:
        QShortcut(QKeySequence("/"), self, lambda: self.active_pane().show_quick_filter())
        QShortcut(QKeySequence("Esc"), self, self._handle_escape)
        QShortcut(QKeySequence("Ctrl+Shift+Z"), self, self._perform_redo)
        QShortcut(QKeySequence("Alt+D"), self, self.toolbar.focus_path_entry)
        QShortcut(QKeySequence("Ctrl+="), self, lambda: self._step_zoom(ZOOM_STEP))
        QShortcut(QKeySequence("Backspace"), self, lambda: self.active_pane().go_up())

    def _handle_escape(self) -> None:
        self.toolbar.show_breadcrumbs()
        self.active_pane().hide_quick_filter()

    def active_pane(self) -> FilePane:
        return self._active_pane

    def inactive_pane(self) -> FilePane:
        rp = self._ensure_right_pane()
        return rp if self._active_pane is self.left_pane else self.left_pane

    def _set_active_pane(self, pane: FilePane) -> None:
        if self._active_pane is pane:
            return
        self._active_pane = pane
        self.left_pane.set_active(pane is self.left_pane)
        if self.right_pane is not None:
            self.right_pane.set_active(pane is self.right_pane)
        self._sync_ui_from_active_pane()

    def _switch_active_pane(self) -> None:
        if self.right_pane is None or not self.right_pane.isVisible():
            self.toolbar.btn_split.setChecked(True)
        self._set_active_pane(self.inactive_pane())

    def apply_theme_and_font(self, *, force_font_refresh: bool = False) -> None:
        if self._config.match_thunar_font:
            if force_font_refresh or self._cached_ui_font is None:
                self._cached_ui_font = detect_thunar_font()
            ui_font = self._cached_ui_font
        else:
            ui_font = FontSpec(
                family=self._config.custom_font_family,
                size=self._config.custom_font_size,
                source="custom",
            )
            self._cached_ui_font = ui_font

        if self._cached_mono_font is None:
            need_mono = (
                force_font_refresh
                or self._config.show_inspector
                or self._config.show_bottom_drawer
            )
            self._cached_mono_font = (
                detect_monospace_font()
                if need_mono
                else FontSpec("DejaVu Sans Mono", 10.0, source="lazy")
            )
        elif force_font_refresh:
            self._cached_mono_font = detect_monospace_font()
        mono_font = self._cached_mono_font

        palette = get_palette(self._config.theme_variant)
        qss = build_stylesheet(palette, ui_font, mono_font, radius=self._config.corner_radius)
        app = QApplication.instance()
        if app is not None:
            self.setUpdatesEnabled(False)
            try:
                qfont = QFont(ui_font.family, int(round(ui_font.size)))
                qpal = build_qpalette(palette)
                tip_font = QFont(ui_font.family, max(8, int(round(ui_font.size - 1))))
                app.setPalette(qpal)  # type: ignore[arg-type]
                app.setFont(qfont)
                QToolTip.setPalette(qpal)  # type: ignore[arg-type]
                QToolTip.setFont(tip_font)
                app.setStyleSheet(qss)
                self.left_pane.set_active(self._active_pane is self.left_pane)
                if self.right_pane is not None:
                    self.right_pane.set_active(self._active_pane is self.right_pane)
                self.sidebar.sync_location(self.active_pane().current_location())
                if self._theme_initialized:
                    for widget in (
                        self.sidebar,
                        self.toolbar,
                        self.statusBar(),
                        self.inspector,
                        self.bottom_drawer,
                        *self.sidebar.findChildren(QWidget),
                        *self.toolbar.breadcrumbs.findChildren(QToolButton),
                    ):
                        if widget is not None:
                            widget.style().unpolish(widget)
                            widget.style().polish(widget)
            finally:
                self.setUpdatesEnabled(True)
                self.update()
                if self.isVisible():
                    self.repaint()
                self._theme_initialized = True
        self._lbl_font_badge.setText(f"Font: {ui_font.family} {ui_font.size:g}pt")

    def _quick_toggle_theme(self) -> None:
        self._config.theme_variant = (
            "crisp_white_navy" if self._config.theme_variant == "obsidian_navy" else "obsidian_navy"
        )
        self._config.save()
        self.apply_theme_and_font()

    def _sync_ui_from_active_pane(self) -> None:
        pane = self.active_pane()
        loc = pane.current_location()
        self.toolbar.set_location(loc)
        self.toolbar.set_nav_state(pane.can_back(), pane.can_forward(), pane.can_up())
        self.toolbar.set_view_mode(pane.view_mode())
        self._btn_status_hidden.blockSignals(True)
        self._btn_status_hidden.setChecked(pane.show_hidden())
        self._btn_status_hidden.blockSignals(False)
        self._zoom_slider.blockSignals(True)
        self._zoom_slider.setValue(pane.icon_size())
        self._zoom_slider.blockSignals(False)
        self.toolbar.set_zoom_percent(pane.icon_size())
        self.sidebar.sync_location(loc)
        if not loc.startswith(("trash://", "recent://", "starred://", "search://")):
            if self.bottom_drawer is not None:
                self.bottom_drawer.set_cwd(Path(loc))
            self.setWindowTitle(f"{Path(loc).name or loc} — {__display_name__}")
        else:
            self.setWindowTitle(f"{loc} — {__display_name__}")
        self._update_status_counts(pane.selected_entries())
        self._update_undo_actions()

    def _get_custom_actions(self) -> Any:
        if self._custom_actions_store is None:
            from ..core.custom_actions import CustomActionManager

            self._custom_actions_store = CustomActionManager()
        return self._custom_actions_store

    def _run_idle_trim(self) -> None:
        trim_process_memory()
        self._lbl_font_badge.setToolTip(format_rss_mib())

    def _schedule_idle_trim(self) -> None:
        self._idle_trim_timer.start(600)

    def _on_pane_location_changed(self, pane: FilePane, _loc: str) -> None:
        if pane is self._active_pane:
            self._sync_ui_from_active_pane()
        self._schedule_idle_trim()

    def _on_pane_selection_changed(self, pane: FilePane, entries: list[FileEntry]) -> None:
        if pane is not self._active_pane:
            return
        self._update_status_counts(entries)
        loc = pane.current_location()
        cur_dir = None if loc.startswith(("trash://", "recent://", "starred://", "search://")) else Path(loc)
        if self.inspector is not None and self.inspector.isVisible():
            self.inspector.inspect_entries(entries, current_dir=cur_dir)

    def _update_status_counts(self, selected: list[FileEntry]) -> None:
        pane = self.active_pane()
        total_items, dirs, files = pane.model.entry_counts()
        self._lbl_items.setText(f"{total_items} items ({dirs} folders, {files} files)")

        if selected:
            sel_sz = sum(e.size for e in selected if not e.is_dir)
            self._lbl_selected.setText(f"• {len(selected)} selected ({format_size(sel_sz)})")
        else:
            self._lbl_selected.setText("")

        loc = pane.current_location()
        if not loc.startswith(("trash://", "recent://", "starred://", "search://")) and not is_vfs_uri(loc):
            free_b, total_b, pct = get_filesystem_space(Path(loc))
            self._lbl_space.setText(f"{format_size(free_b)} free of {format_size(total_b)} ({pct:.0f}% used)")
        else:
            self._lbl_space.setText("")

    def _trim_memory_now(self) -> None:
        clear_thumbnail_cache()
        trim_process_memory()
        self._show_status(f"Memory trimmed ({format_rss_mib()}).")

    def _show_status(self, msg: str) -> None:
        self._lbl_selected.setText(f"• {msg}")
        self._op_log_buffer.appendleft(msg)
        if self.bottom_drawer is not None:
            self.bottom_drawer.log_operation(msg)

    def _set_view_mode(self, mode: str) -> None:
        self.active_pane().set_view_mode(mode)
        self.toolbar.set_view_mode(mode)
        self._schedule_idle_trim()

    def _toggle_hidden_files(self, checked: bool) -> None:
        self.active_pane().set_show_hidden(checked)
        self._sync_ui_from_active_pane()

    def _toggle_hidden_action(self) -> None:
        cur = self.active_pane().show_hidden()
        self._toggle_hidden_files(not cur)

    def _on_zoom_changed(self, val: int) -> None:
        self.active_pane().set_icon_size(val)
        self.toolbar.set_zoom_percent(self.active_pane().icon_size())

    def _step_zoom(self, delta: int) -> None:
        pane = self.active_pane()
        pane.set_icon_size(pane.icon_size() + delta)
        self._zoom_slider.blockSignals(True)
        self._zoom_slider.setValue(pane.icon_size())
        self._zoom_slider.blockSignals(False)
        self.toolbar.set_zoom_percent(pane.icon_size())

    def _reset_zoom(self) -> None:
        pane = self.active_pane()
        pane.set_icon_size(DEFAULT_ICON_SIZE)
        self._zoom_slider.blockSignals(True)
        self._zoom_slider.setValue(DEFAULT_ICON_SIZE)
        self._zoom_slider.blockSignals(False)
        self.toolbar.set_zoom_percent(DEFAULT_ICON_SIZE)

    def _toggle_sidebar(self) -> None:
        vis = not self.sidebar.isVisible()
        self.sidebar.setVisible(vis)
        self._config.show_sidebar = vis

    def _on_sidebar_mode_changed(self, mode: str) -> None:
        self._config.sidebar_mode = mode

    def _toggle_split_pane(self, visible: bool) -> None:
        self._config.dual_pane = visible
        if visible:
            rp = self._ensure_right_pane()
            rp.setVisible(True)
        else:
            if self._config.low_ram_mode:
                self._release_right_pane()
            elif self.right_pane is not None:
                self.right_pane.setVisible(False)
                self._set_active_pane(self.left_pane)

    def _flip_split_orientation(self) -> None:
        if self._pane_splitter.orientation() == Qt.Horizontal:
            self._pane_splitter.setOrientation(Qt.Vertical)
            self._config.split_orientation = "vertical"
        else:
            self._pane_splitter.setOrientation(Qt.Horizontal)
            self._config.split_orientation = "horizontal"

    def _toggle_inspector(self, visible: bool) -> None:
        self._config.show_inspector = visible
        if visible:
            insp = self._ensure_inspector()
            insp.setVisible(True)
            pane = self.active_pane()
            loc = pane.current_location()
            cur_dir = None if loc.startswith(("trash://", "recent://", "starred://", "search://")) else Path(loc)
            insp.inspect_entries(pane.selected_entries(), current_dir=cur_dir)
        else:
            if self._config.low_ram_mode:
                self._release_inspector()
            elif self.inspector is not None:
                self.inspector.setVisible(False)

    def _toggle_bottom_drawer(self, visible: bool) -> None:
        self._config.show_bottom_drawer = visible
        if visible:
            bd = self._ensure_bottom_drawer()
            bd.setVisible(True)
            bd.refresh_undo_history()
        else:
            if self._config.low_ram_mode:
                self._release_bottom_drawer()
            elif self.bottom_drawer is not None:
                self.bottom_drawer.setVisible(False)

    def _toggle_menubar(self) -> None:
        vis = not self.menuBar().isVisible()
        self.menuBar().setVisible(vis)
        self._config.show_menubar = vis

    def _open_in_other_pane(self, location: str) -> None:
        if self.right_pane is None or not self.right_pane.isVisible():
            self.toolbar.btn_split.setChecked(True)
        other = self.inactive_pane()
        other.add_tab(location)

    def _reload_all_panes(self) -> None:
        self.left_pane.reload()
        if self.right_pane is not None and self.right_pane.isVisible():
            self.right_pane.reload()
        self.sidebar.refresh()
        self._update_undo_actions()

    # ── File Activation & Operations ──────────────────────────────────
    def _sort_active_pane(self, col: int) -> None:
        self.active_pane().sort_by(col, self._sort_ascending)

    def _reverse_sort_order(self) -> None:
        self._sort_ascending = not self._sort_ascending
        pane = self.active_pane()
        col = pane.proxy.sortColumn()
        pane.sort_by(max(0, col), self._sort_ascending)

    def _open_entry(self, pane: FilePane, entry: FileEntry) -> None:
        if pane.current_location() == "trash://":
            self._open_properties_for(entry.path)
            return
        if is_vfs_uri(pane.current_location()):
            if entry.is_dir:
                pane.navigate_to(entry.target_str)
            else:
                self._download_vfs_entries([entry], Path.home() / "Downloads")
            return
        if entry.is_dir:
            pane.navigate_to(str(entry.path))
        else:
            if not open_with_system_default(entry.path):
                QMessageBox.information(self, "Open File", f"No default system opener found for {entry.name}.")

    def _on_inline_rename(self, old_path: Path, new_path: Path) -> None:
        self._undo.push(UndoRecord("rename", f"Rename {old_path.name} -> {new_path.name}", [(old_path, new_path)]))
        self._update_undo_actions()

    def _run_transfer_job(
        self,
        title: str,
        subtitle: str,
        runner: Any,
    ) -> tuple[bool, Any]:
        from .dialogs.transfer_dialog import TransferProgressDialog

        dlg = TransferProgressDialog(title, subtitle, runner, self)
        accepted = dlg.start() == TransferProgressDialog.Accepted
        res = dlg.result_data
        err = dlg.error_message
        dlg.deleteLater()
        if not accepted and err and err != "CANCELLED":
            QMessageBox.critical(self, title, err)
        elif not accepted:
            self._show_status(f"{title} cancelled.")
        trim_process_memory()
        return accepted, res

    def _on_drop_requested(self, sources: list[Path], dest_dir: Path, action: Any) -> None:
        if not dest_dir.is_dir():
            return
        if action == Qt.LinkAction:
            created = []
            for s in sources:
                lnk = create_symlink(s, dest_dir / s.name)
                created.append((s, lnk))
            self._undo.push(UndoRecord("create", f"Link {len(created)} item(s)", created))
            self._reload_all_panes()
        elif action == Qt.CopyAction:
            ok, created = self._run_transfer_job(
                "Copying Files",
                f"Copying {len(sources)} item(s) to {dest_dir.name or dest_dir}",
                lambda resolver, cb, pe, ce: copy_items(
                    sources, dest_dir, conflict_resolver=resolver, on_progress=cb, pause_event=pe, cancel_event=ce
                ),
            )
            if ok and created:
                self._undo.push(UndoRecord("copy", f"Copy {len(created)} item(s)", created))
            self._reload_all_panes()
        else:
            ok, moved = self._run_transfer_job(
                "Moving Files",
                f"Moving {len(sources)} item(s) to {dest_dir.name or dest_dir}",
                lambda resolver, cb, pe, ce: move_items(
                    sources, dest_dir, conflict_resolver=resolver, on_progress=cb, pause_event=pe, cancel_event=ce
                ),
            )
            if ok and moved:
                self._undo.push(UndoRecord("move", f"Move {len(moved)} item(s)", moved))
            self._reload_all_panes()

    def _cut_selection(self) -> None:
        entries = self.active_pane().selected_entries()
        if not entries:
            return
        self._clipboard_mode = "cut"
        self._clipboard_paths = [e.path for e in entries]
        self._set_system_clipboard(self._clipboard_paths)
        self._show_status(f"Cut {len(self._clipboard_paths)} item(s) to clipboard.")

    def _copy_selection(self) -> None:
        entries = self.active_pane().selected_entries()
        if not entries:
            return
        self._clipboard_mode = "copy"
        self._clipboard_paths = [e.path for e in entries]
        self._set_system_clipboard(self._clipboard_paths)
        self._show_status(f"Copied {len(self._clipboard_paths)} item(s) to clipboard.")

    def _set_system_clipboard(self, paths: list[Path]) -> None:
        mime = QMimeData()
        mime.setUrls([QUrl.fromLocalFile(str(p)) for p in paths])
        mime.setText("\n".join(str(p) for p in paths))
        QApplication.clipboard().setMimeData(mime)

    def _paste_into(self, dest_dir: Path) -> None:
        if not dest_dir.is_dir():
            return
        sources = list(self._clipboard_paths)
        if not sources:
            mime = QApplication.clipboard().mimeData()
            if mime and mime.hasUrls():
                sources = [Path(u.toLocalFile()) for u in mime.urls() if u.isLocalFile()]
        if not sources:
            return

        if self._clipboard_mode == "cut":
            ok, moved = self._run_transfer_job(
                "Moving Files",
                f"Moving {len(sources)} item(s) to {dest_dir.name or dest_dir}",
                lambda resolver, cb, pe, ce: move_items(
                    sources, dest_dir, conflict_resolver=resolver, on_progress=cb, pause_event=pe, cancel_event=ce
                ),
            )
            if ok and moved:
                self._undo.push(UndoRecord("move", f"Move {len(moved)} item(s)", moved))
                self._clipboard_paths.clear()
        else:
            ok, created = self._run_transfer_job(
                "Copying Files",
                f"Copying {len(sources)} item(s) to {dest_dir.name or dest_dir}",
                lambda resolver, cb, pe, ce: copy_items(
                    sources, dest_dir, conflict_resolver=resolver, on_progress=cb, pause_event=pe, cancel_event=ce
                ),
            )
            if ok and created:
                self._undo.push(UndoRecord("copy", f"Copy {len(created)} item(s)", created))
        self._reload_all_panes()

    def _paste_into_active(self) -> None:
        loc = self.active_pane().current_location()
        if not loc.startswith(("trash://", "recent://", "starred://", "search://")):
            self._paste_into(Path(loc))

    def _duplicate_selection(self) -> None:
        entries = self.active_pane().selected_entries()
        if not entries or self.active_pane().model.is_virtual:
            return
        try:
            created = duplicate_items([e.path for e in entries])
            if created:
                self._undo.push(UndoRecord("copy", f"Duplicate {len(created)} item(s)", created))
            self._reload_all_panes()
        except Exception as exc:
            QMessageBox.critical(self, "Duplicate Error", str(exc))

    def _make_symlink(self) -> None:
        entries = self.active_pane().selected_entries()
        if not entries or self.active_pane().model.is_virtual:
            return
        created = []
        for e in entries:
            lnk = create_symlink(e.path, e.path.parent / f"Link to {e.name}")
            created.append((e.path, lnk))
        self._undo.push(UndoRecord("create", f"Create {len(created)} symlink(s)", created))
        self._reload_all_panes()

    def _copy_or_move_to(self, *, move: bool) -> None:
        entries = self.active_pane().selected_entries()
        if not entries:
            return
        title = "Move Items To..." if move else "Copy Items To..."
        dest = QFileDialog.getExistingDirectory(self, title, self.active_pane().current_location())
        if not dest:
            return
        self._quick_transfer(entries, Path(dest), move=move)

    def _transfer_to_other_pane(self, *, move: bool) -> None:
        if self.right_pane is None or not self.right_pane.isVisible():
            self.toolbar.btn_split.setChecked(True)
        entries = self.active_pane().selected_entries()
        if not entries:
            return
        target_loc = self.inactive_pane().current_location()
        if is_vfs_uri(target_loc) and not move:
            self._upload_local_files_to_vfs([e.path for e in entries if e.path.is_file()], target_loc)
            return
        if Path(target_loc).is_dir():
            self._quick_transfer(entries, Path(target_loc), move=move)

    def _upload_action(self) -> None:
        pane = self.active_pane()
        loc = pane.current_location()
        if loc.startswith(("ftp://", "ftps://", "cloud://")):
            chosen, _ = QFileDialog.getOpenFileNames(self, "Select Files to Upload")
            if chosen:
                self._upload_local_files_to_vfs([Path(c) for c in chosen], loc)
            return
        if self.right_pane is not None and self.right_pane.isVisible():
            other_loc = self.inactive_pane().current_location()
            if other_loc.startswith(("ftp://", "ftps://", "cloud://")):
                entries = [e.path for e in pane.selected_entries() if e.path.is_file()]
                if entries:
                    self._upload_local_files_to_vfs(entries, other_loc)
                    return
        target_uri, ok = QInputDialog.getText(
            self,
            "Upload to Remote Server",
            "Target FTP/Cloud URI (e.g. ftp://host/folder or cloud://remote/):",
        )
        if ok and target_uri.strip():
            entries = [e.path for e in pane.selected_entries() if e.path.is_file()]
            if not entries:
                chosen, _ = QFileDialog.getOpenFileNames(self, "Select Files to Upload")
                entries = [Path(c) for c in chosen]
            if entries:
                self._upload_local_files_to_vfs(entries, target_uri.strip())

    def _upload_local_files_to_vfs(self, files: list[Path], dest_uri: str) -> None:
        if not files:
            return

        def _run(_res: Any, cb: Any, _pe: Any, ce: Any) -> list[str]:
            from ..core.vfs import cloud_upload_file, ftp_upload_file

            uploaded = []
            for f in files:
                if ce.is_set():
                    raise InterruptedError("Upload cancelled")
                if dest_uri.startswith("cloud://"):
                    cb(0, 1, f.name)
                    uploaded.append(cloud_upload_file(f, dest_uri))
                    cb(1, 1, f.name)
                else:
                    uploaded.append(ftp_upload_file(f, dest_uri, on_progress=cb, cancel_event=ce))
            return uploaded

        ok, uploaded = self._run_transfer_job("Uploading Files", f"Uploading {len(files)} file(s) to {dest_uri}", _run)
        if ok and uploaded:
            self._show_status(f"Uploaded {len(uploaded)} file(s).")
            self._reload_all_panes()

    def _download_action(self) -> None:
        pane = self.active_pane()
        loc = pane.current_location()
        if loc.startswith(("ftp://", "ftps://", "cloud://")):
            entries = [e for e in pane.selected_entries() if not e.is_dir]
            if not entries:
                QMessageBox.information(self, "Download", "Select one or more remote files to download.")
                return
            dest = QFileDialog.getExistingDirectory(self, "Download To Folder", str(Path.home() / "Downloads"))
            if dest:
                self._download_vfs_entries(entries, Path(dest))
            return

        dest_dir = Path(loc) if Path(loc).is_dir() else (Path.home() / "Downloads")
        url, ok = QInputDialog.getText(
            self,
            "Download File / URL",
            f"Enter URL (http://, https://, ftp://, cloud://) to download into {dest_dir}:",
        )
        if not ok or not url.strip():
            return
        url_str = url.strip()

        def _run_url(_res: Any, cb: Any, _pe: Any, ce: Any) -> Path:
            from ..core.vfs import download_url_to_dir

            return download_url_to_dir(url_str, dest_dir, on_progress=cb, cancel_event=ce)

        ok_dl, out_p = self._run_transfer_job("Downloading File", f"Downloading {url_str}", _run_url)
        if ok_dl and out_p:
            self._show_status(f"Downloaded {Path(out_p).name}")
            self._reload_all_panes()

    def _download_vfs_entries(self, entries: list[FileEntry], dest_dir: Path) -> None:
        def _run_dl(_res: Any, cb: Any, _pe: Any, ce: Any) -> list[Path]:
            from ..core.vfs import cloud_download_file, ftp_download_file

            outs = []
            for e in entries:
                if ce.is_set():
                    raise InterruptedError("Download cancelled")
                uri = e.target_str
                if uri.startswith("cloud://"):
                    cb(0, max(1, e.size), e.name)
                    outs.append(cloud_download_file(uri, dest_dir))
                    cb(max(1, e.size), max(1, e.size), e.name)
                else:
                    outs.append(ftp_download_file(uri, dest_dir, on_progress=cb, cancel_event=ce))
            return outs

        ok_dl, outs = self._run_transfer_job("Downloading Files", f"Downloading {len(entries)} file(s) to {dest_dir}", _run_dl)
        if ok_dl and outs:
            self._show_status(f"Downloaded {len(outs)} file(s) to {dest_dir}.")
            self._reload_all_panes()

    def _create_new_folder(self) -> None:
        loc = self.active_pane().current_location()
        if loc.startswith(("trash://", "recent://", "starred://", "search://")):
            return
        name, ok = QInputDialog.getText(self, "New Folder", "Folder name:", text="New Folder")
        if ok and name.strip():
            try:
                if loc.startswith(("ftp://", "ftps://")):
                    from ..core.vfs import ftp_mkdir

                    ftp_mkdir(f"{loc.rstrip('/')}/{name.strip()}")
                    self._reload_all_panes()
                    return
                created = create_directory(Path(loc), name.strip())
                self._undo.push(UndoRecord("create", f"New Folder {created.name}", [(created, created)]))
                self._reload_all_panes()
            except Exception as exc:
                QMessageBox.critical(self, "Create Folder Error", str(exc))

    def _populate_templates_menu(self) -> None:
        self._m_new_doc.clear()
        self._m_new_doc.addAction("Empty File...", lambda: self._create_doc_prompt("untitled.txt", ""))
        self._m_new_doc.addAction("Python Script (.py)...", lambda: self._create_doc_prompt("script.py", "#!/usr/bin/env python3\n\ndef main() -> None:\n    pass\n\nif __name__ == '__main__':\n    main()\n"))
        self._m_new_doc.addAction("Bash Script (.sh)...", lambda: self._create_doc_prompt("script.sh", "#!/usr/bin/env bash\nset -euo pipefail\n"))
        self._m_new_doc.addAction("Markdown Note (.md)...", lambda: self._create_doc_prompt("notes.md", "# Title\n\n"))

        tpl_dir = Path.home() / "Templates"
        if tpl_dir.is_dir():
            files = [f for f in sorted(tpl_dir.iterdir()) if f.is_file()]
            if files:
                self._m_new_doc.addSeparator()
                for f in files[:20]:
                    self._m_new_doc.addAction(
                        f.name,
                        lambda _=False, tpl=f: self._create_from_template(tpl),
                    )

    def _create_doc_prompt(self, default_name: str, initial_content: str) -> None:
        loc = self.active_pane().current_location()
        if loc.startswith(("trash://", "recent://", "starred://", "search://")):
            return
        name, ok = QInputDialog.getText(self, "Create Document", "File name:", text=default_name)
        if ok and name.strip():
            try:
                created = create_empty_file(Path(loc), name.strip(), initial_content=initial_content)
                self._undo.push(UndoRecord("create", f"Create {created.name}", [(created, created)]))
                self._reload_all_panes()
            except Exception as exc:
                QMessageBox.critical(self, "Create File Error", str(exc))

    def _create_from_template(self, template: Path) -> None:
        loc = self.active_pane().current_location()
        if loc.startswith(("trash://", "recent://", "starred://", "search://")):
            return
        try:
            created = copy_items([template], Path(loc))
            if created:
                self._undo.push(UndoRecord("create", f"From template {template.name}", created))
            self._reload_all_panes()
        except Exception as exc:
            QMessageBox.critical(self, "Template Error", str(exc))

    def _trash_selection(self) -> None:
        pane = self.active_pane()
        entries = pane.selected_entries()
        if not entries:
            return
        loc = pane.current_location()
        if loc.startswith(("ftp://", "ftps://")):
            ans = QMessageBox.warning(
                self, "Delete Remote Items", f"Delete {len(entries)} remote item(s)?", QMessageBox.Yes | QMessageBox.No
            )
            if ans == QMessageBox.Yes:
                from ..core.vfs import ftp_delete

                for e in entries:
                    try:
                        ftp_delete(e.target_str, is_dir=e.is_dir)
                    except Exception as exc:
                        QMessageBox.critical(self, "Remote Delete Error", str(exc))
                self._reload_all_panes()
            return
        if loc == "trash://":
            self._delete_selection_permanently()
            return
        if self._config.confirm_trash:
            ans = QMessageBox.question(
                self, "Move to Trash", f"Move {len(entries)} item(s) to Trash?"
            )
            if ans != QMessageBox.Yes:
                return
        from ..core.trash import trash_item

        names: list[str] = []
        pairs: list[tuple[Path, Path]] = []
        for e in entries:
            titem = trash_item(e.path)
            names.append(titem.trash_name)
            pairs.append((e.path, e.path))
        self._undo.push(UndoRecord("trash", f"Trash {len(names)} item(s)", pairs=pairs, trash_names=names))
        self._reload_all_panes()

    def _delete_selection_permanently(self) -> None:
        pane = self.active_pane()
        entries = pane.selected_entries()
        if not entries:
            return
        if self._config.confirm_permanent_delete:
            ans = QMessageBox.warning(
                self,
                "Permanent Delete",
                f"Permanently delete {len(entries)} item(s)? This cannot be undone.",
                QMessageBox.Yes | QMessageBox.No,
            )
            if ans != QMessageBox.Yes:
                return
        if pane.current_location() == "trash://":
            from ..core.trash import delete_trash_item

            for e in entries:
                t = pane.model.trash_item_for(e.path)
                if t:
                    delete_trash_item(t.trash_name)
        else:
            delete_permanently([e.path for e in entries])
        self._reload_all_panes()

    def _restore_trash_selection(self) -> None:
        pane = self.active_pane()
        if pane.current_location() != "trash://":
            return
        from ..core.trash import restore_trash_item

        for e in pane.selected_entries():
            t = pane.model.trash_item_for(e.path)
            if t:
                restore_trash_item(t.trash_name)
        self._reload_all_panes()

    def _empty_trash_confirm(self) -> None:
        ans = QMessageBox.warning(
            self,
            "Empty Trash",
            "Permanently delete everything in Trash?",
            QMessageBox.Yes | QMessageBox.No,
        )
        if ans == QMessageBox.Yes:
            from ..core.trash import empty_trash

            count = empty_trash()
            self._show_status(f"Emptied Trash ({count} item(s) removed).")
            self._reload_all_panes()

    def _perform_undo(self) -> None:
        rec = self._undo.undo()
        if rec:
            self._show_status(f"Undid: {rec.description}")
            self._reload_all_panes()
            if self.bottom_drawer is not None:
                self.bottom_drawer.refresh_undo_history()

    def _perform_redo(self) -> None:
        rec = self._undo.redo()
        if rec:
            self._show_status(f"Redid: {rec.description}")
            self._reload_all_panes()
            if self.bottom_drawer is not None:
                self.bottom_drawer.refresh_undo_history()

    def _update_undo_actions(self) -> None:
        self._act_undo.setEnabled(self._undo.can_undo())
        self._act_undo.setText(self._undo.undo_label())
        self._act_redo.setEnabled(self._undo.can_redo())
        self._act_redo.setText(self._undo.redo_label())
        if self.bottom_drawer is not None and self.bottom_drawer.isVisible():
            self.bottom_drawer.refresh_undo_history()

    # ── Context Menu (Nemo + Thunar complete) ─────────────────────────
    def _show_file_context_menu(self, pane: FilePane, global_pos: Any, entries: list[FileEntry]) -> None:
        menu = QMenu(self)
        loc = pane.current_location()

        if loc == "trash://":
            if entries:
                menu.addAction("Restore from Trash", self._restore_trash_selection)
                menu.addAction("Delete Permanently", self._delete_selection_permanently)
                menu.addSeparator()
            menu.addAction("Empty Trash", self._empty_trash_confirm)
            menu.exec_(global_pos)
            return

        if is_vfs_uri(loc):
            if entries:
                if len(entries) == 1 and entries[0].is_dir:
                    menu.addAction("Open", lambda: pane.navigate_to(entries[0].target_str))
                if any(not e.is_dir for e in entries):
                    menu.addAction("Download...", self._download_action)
                menu.addAction("Delete Remote", self._trash_selection)
                menu.addSeparator()
            menu.addAction("Upload Files Here...", self._upload_action)
            menu.addAction("New Folder...", self._create_new_folder)
            menu.addAction("Reload", pane.reload)
            menu.exec_(global_pos)
            return

        if entries:
            if len(entries) == 1:
                e = entries[0]
                menu.addAction("Open", lambda: self._open_entry(pane, e))
                if e.is_dir:
                    menu.addAction("Open in New Tab", lambda: pane.add_tab(str(e.path)))
                    menu.addAction("Open in Other Pane", lambda: self._open_in_other_pane(str(e.path)))
                m_ow = menu.addMenu("Open With")
                mime = "inode/directory" if e.is_dir else guess_mime_type(e.path)
                from ..core.metadata import find_desktop_apps, launch_desktop_app

                for app in find_desktop_apps(mime_type=mime, limit=14):
                    m_ow.addAction(app.name, lambda _=False, a=app, p=e.path: launch_desktop_app(a, [p]))
                m_ow.addSeparator()
                m_ow.addAction("Choose Application...", lambda: self._open_properties_for(e.path))

            menu.addSeparator()
            menu.addAction("Cut", self._cut_selection)
            menu.addAction("Copy", self._copy_selection)
            if len(entries) == 1 and entries[0].is_dir:
                menu.addAction("Paste Into Folder", lambda: self._paste_into(entries[0].path))
            menu.addAction("Duplicate", self._duplicate_selection)
            menu.addAction("Create Symlink", self._make_symlink)

            m_copy_to = menu.addMenu("Copy To")
            m_move_to = menu.addMenu("Move To")
            for pl in get_xdg_user_places():
                m_copy_to.addAction(pl.label, lambda _=False, d=pl.path: self._quick_transfer(entries, Path(d), move=False))
                m_move_to.addAction(pl.label, lambda _=False, d=pl.path: self._quick_transfer(entries, Path(d), move=True))
            if self.right_pane is not None and self.right_pane.isVisible():
                other_loc = self.inactive_pane().current_location()
                if Path(other_loc).is_dir():
                    m_copy_to.addAction(f"Other Pane ({Path(other_loc).name})", lambda: self._quick_transfer(entries, Path(other_loc), move=False))
                    m_move_to.addAction(f"Other Pane ({Path(other_loc).name})", lambda: self._quick_transfer(entries, Path(other_loc), move=True))
            m_copy_to.addSeparator()
            m_copy_to.addAction("Browse...", lambda: self._copy_or_move_to(move=False))
            m_move_to.addSeparator()
            m_move_to.addAction("Browse...", lambda: self._copy_or_move_to(move=True))

            menu.addSeparator()
            if len(entries) == 1:
                menu.addAction("Rename (F2)", pane.start_inline_rename)
            menu.addAction("Bulk Rename (Shift+F2)...", self._open_bulk_rename)

            # Archive operations
            from ..core.archives import is_archive_path

            if len(entries) == 1 and is_archive_path(entries[0].path):
                menu.addAction("Extract Here", self._extract_selected_here)
                menu.addAction("Extract To Subfolder", lambda: self._extract_selected_to_subfolder(entries[0].path))
            menu.addAction("Compress...", self._open_compress)

            if len(entries) == 2:
                menu.addAction("Compare Selected (Diff)...", self._open_diff)

            # Nemo Star / Emblems
            menu.addSeparator()
            if len(entries) == 1:
                starred = self._starred.is_starred(entries[0].path)
                menu.addAction(
                    "Remove Star" if starred else "Star / Pin Item",
                    lambda: (self._starred.toggle(entries[0].path), self._reload_all_panes()),
                )
            from ..core.metadata import AVAILABLE_EMBLEMS

            m_emb = menu.addMenu("Emblems")
            for k, (lbl, _) in AVAILABLE_EMBLEMS.items():
                m_emb.addAction(lbl, lambda _=False, ek=k: self._toggle_emblem_batch(entries, ek))

            # Thunar Custom Actions
            paths = [e.path for e in entries]
            matched_actions = self._get_custom_actions().matching_for(paths)
            if matched_actions:
                m_ca = menu.addMenu("Custom Actions")
                for ca in matched_actions:
                    m_ca.addAction(ca.name, lambda _=False, act=ca, ps=paths: self._run_custom_action(act, ps))

            menu.addSeparator()
            menu.addAction("Copy Full Path", self._copy_paths_to_clipboard)
            menu.addAction("Open Terminal Here", lambda: launch_external_terminal(entries[0].path if entries[0].is_dir else entries[0].path.parent))
            menu.addSeparator()
            menu.addAction("Move to Trash", self._trash_selection)
            menu.addAction("Delete Permanently", self._delete_selection_permanently)
            menu.addSeparator()
            menu.addAction("Properties...", lambda: self._open_properties_for(entries[0].path))
        else:
            # Directory background menu
            menu.addAction("New Folder...", self._create_new_folder)
            m_doc = menu.addMenu("Create Document")
            m_doc.addAction("Empty File...", lambda: self._create_doc_prompt("untitled.txt", ""))
            m_doc.addAction("Python Script (.py)...", lambda: self._create_doc_prompt("script.py", "#!/usr/bin/env python3\n"))
            m_doc.addAction("Bash Script (.sh)...", lambda: self._create_doc_prompt("script.sh", "#!/usr/bin/env bash\n"))
            menu.addSeparator()
            menu.addAction("Paste", self._paste_into_active)
            menu.addAction("Select All", pane.select_all)
            menu.addSeparator()
            menu.addAction("Bookmark This Folder", lambda: self.sidebar.add_bookmark(loc))
            menu.addAction("Open Terminal Here", self._open_external_terminal)
            menu.addAction("Open as Administrator (Root)", self._open_as_root)
            menu.addSeparator()
            menu.addAction("Reload", pane.reload)
            if Path(loc).is_dir():
                menu.addAction("Properties...", lambda: self._open_properties_for(Path(loc)))

        menu.exec_(global_pos)

    def _quick_transfer(self, entries: list[FileEntry], dest_dir: Path, *, move: bool) -> None:
        sources = [e.path for e in entries]
        if move:
            ok, res = self._run_transfer_job(
                "Moving Files",
                f"Moving {len(sources)} item(s) to {dest_dir.name or dest_dir}",
                lambda resolver, cb, pe, ce: move_items(
                    sources, dest_dir, conflict_resolver=resolver, on_progress=cb, pause_event=pe, cancel_event=ce
                ),
            )
            if ok and res:
                self._undo.push(UndoRecord("move", f"Move {len(res)} item(s)", res))
        else:
            ok, res = self._run_transfer_job(
                "Copying Files",
                f"Copying {len(sources)} item(s) to {dest_dir.name or dest_dir}",
                lambda resolver, cb, pe, ce: copy_items(
                    sources, dest_dir, conflict_resolver=resolver, on_progress=cb, pause_event=pe, cancel_event=ce
                ),
            )
            if ok and res:
                self._undo.push(UndoRecord("copy", f"Copy {len(res)} item(s)", res))
        self._reload_all_panes()

    def _toggle_emblem_batch(self, entries: list[FileEntry], emblem: str) -> None:
        for e in entries:
            self._metadata.toggle_emblem(e.path, emblem)
        self._reload_all_panes()

    def _run_custom_action(self, action: Any, paths: list[Path]) -> None:
        loc = self.active_pane().current_location()
        cwd = Path(loc) if Path(loc).is_dir() else Path.home()
        self._get_custom_actions().run_action(action, paths, cwd=cwd)
        self._show_status(f"Executed custom action: {action.name}")

    def _copy_paths_to_clipboard(self) -> None:
        entries = self.active_pane().selected_entries()
        if entries:
            QApplication.clipboard().setText("\n".join(e.target_str for e in entries))
        else:
            QApplication.clipboard().setText(self.active_pane().current_location())
        self._show_status("Copied path(s) to clipboard.")

    # ── Power Tool Dialogs (lazy-imported & trimmed on close) ─────────
    def _open_bulk_rename(self) -> None:
        pane = self.active_pane()
        entries = pane.selected_entries()
        if not entries:
            entries = pane.model.entries()
        paths = [e.path for e in entries if not pane.model.is_virtual]
        if not paths:
            QMessageBox.information(self, "Bulk Rename", "No local files selected or present in this folder.")
            return
        from .dialogs.bulk_rename import BulkRenameDialog

        dlg = BulkRenameDialog(paths, self)
        accepted = dlg.exec_() == BulkRenameDialog.Accepted
        pairs = list(dlg.completed_pairs)
        dlg.deleteLater()
        if accepted and pairs:
            self._undo.push(
                UndoRecord(
                    "bulk_rename",
                    f"Bulk Rename {len(pairs)} item(s)",
                    pairs,
                )
            )
            self._reload_all_panes()
        trim_process_memory()

    def _open_properties(self) -> None:
        entries = self.active_pane().selected_entries()
        if entries:
            self._open_properties_for(entries[0].path)
        else:
            loc = self.active_pane().current_location()
            if Path(loc).exists():
                self._open_properties_for(Path(loc))

    def _open_properties_for(self, path: Path) -> None:
        from .dialogs.properties import PropertiesDialog

        dlg = PropertiesDialog(path, self._metadata, self)
        dlg.changed.connect(self._reload_all_panes)
        dlg.exec_()
        dlg.deleteLater()
        trim_process_memory()

    def _open_custom_actions(self) -> None:
        from .dialogs.custom_actions import CustomActionsDialog

        dlg = CustomActionsDialog(self._get_custom_actions(), self)
        dlg.exec_()
        dlg.deleteLater()
        trim_process_memory()

    def _open_preferences(self) -> None:
        from .dialogs.preferences import PreferencesDialog

        dlg = PreferencesDialog(self._config, self)
        dlg.settingsApplied.connect(self._on_prefs_applied)
        dlg.exec_()
        dlg.deleteLater()
        trim_process_memory()

    def _on_prefs_applied(self) -> None:
        self.apply_theme_and_font(force_font_refresh=True)
        self.left_pane.proxy.folders_first = self._config.folders_first
        if self.right_pane is not None:
            self.right_pane.proxy.folders_first = self._config.folders_first
        self._reload_all_panes()
        self._schedule_idle_trim()

    def _open_compress(self) -> None:
        entries = self.active_pane().selected_entries()
        if not entries:
            return
        loc = self.active_pane().current_location()
        dest = Path(loc) if Path(loc).is_dir() else Path.home()
        from .dialogs.archive_dialog import ArchiveCreateDialog

        dlg = ArchiveCreateDialog([e.path for e in entries], dest, self)
        accepted = dlg.exec_() == ArchiveCreateDialog.Accepted
        created = dlg.created_archive
        dlg.deleteLater()
        if accepted and created:
            self._show_status(f"Created archive: {created.name}")
            self._reload_all_panes()
        trim_process_memory()

    def _extract_selected_here(self) -> None:
        from ..core.archives import extract_archive, is_archive_path

        for e in self.active_pane().selected_entries():
            if is_archive_path(e.path):
                try:
                    extract_archive(e.path, e.path.parent)
                    self._show_status(f"Extracted {e.name}")
                except Exception as exc:
                    QMessageBox.critical(self, "Extraction Error", str(exc))
        self._reload_all_panes()

    def _extract_selected_to_subfolder(self, arc: Path) -> None:
        from ..core.archives import extract_archive

        try:
            dest = arc.parent / arc.stem
            extract_archive(arc, dest)
            self._show_status(f"Extracted {arc.name} -> {dest.name}")
            self._reload_all_panes()
        except Exception as exc:
            QMessageBox.critical(self, "Extraction Error", str(exc))

    def _open_diff(self) -> None:
        from .dialogs.diff_dialog import DiffDialog

        entries = self.active_pane().selected_entries()
        if len(entries) == 2:
            dlg = DiffDialog(entries[0].path, entries[1].path, self)
            dlg.exec_()
            dlg.deleteLater()
            trim_process_memory()
        elif self.right_pane is not None and self.right_pane.isVisible():
            l_loc = Path(self.left_pane.current_location())
            r_loc = Path(self.right_pane.current_location())
            if l_loc.is_dir() and r_loc.is_dir():
                dlg = DiffDialog(l_loc, r_loc, self)
                dlg.exec_()
                dlg.deleteLater()
                trim_process_memory()
                return
            QMessageBox.information(self, "Compare", "Select exactly 2 files or folders to compare.")
        else:
            QMessageBox.information(self, "Compare", "Select 2 files/folders, or enable Split View to compare both panes.")

    def _open_disk_usage(self) -> None:
        from .dialogs.disk_usage import DiskUsageDialog

        loc = self.active_pane().current_location()
        root = Path(loc) if Path(loc).is_dir() else Path.home()
        dlg = DiskUsageDialog(root, self)
        dlg.navigateRequested.connect(lambda p: self.active_pane().navigate_to(p))
        dlg.exec_()
        dlg.deleteLater()
        trim_process_memory()

    def _open_connect_server(self) -> None:
        from .dialogs.connect_server import ConnectServerDialog

        dlg = ConnectServerDialog(self)
        accepted = dlg.exec_() == ConnectServerDialog.Accepted
        uri = dlg.mounted_uri
        save_bm = dlg.save_bookmark
        dlg.deleteLater()
        if accepted and uri:
            if save_bm:
                self._bookmarks.add(uri, label=uri)
                self.sidebar.refresh()
            self.active_pane().navigate_to(uri)
            self._show_status(f"Connected to {uri}")
        trim_process_memory()

    def _open_external_terminal(self) -> None:
        loc = self.active_pane().current_location()
        target = Path(loc) if Path(loc).is_dir() else Path.home()
        if not launch_external_terminal(target, self._config.preferred_terminal):
            self.toolbar.btn_terminal.setChecked(True)

    def _open_as_root(self) -> None:
        loc = self.active_pane().current_location()
        if not Path(loc).is_dir():
            loc = str(Path.home())
        pkexec = shutil.which("pkexec")
        if pkexec:
            exe = shutil.which("dex-manager") or str(Path(sys.argv[0]).resolve())
            cmd = [pkexec, exe, loc] if os.access(exe, os.X_OK) else [pkexec, sys.executable, exe, loc]
            subprocess.Popen(cmd, start_new_session=True)
        else:
            QMessageBox.information(self, "Administrator Mode", "pkexec is not installed on this system.")

    def _open_new_window(self) -> None:
        self.newWindowRequested.emit(self.active_pane().current_location())

    def _populate_bookmarks_menu(self) -> None:
        acts = self._m_bm.actions()
        for a in acts[2:]:
            self._m_bm.removeAction(a)
        for bm in self._bookmarks.list():
            self._m_bm.addAction(bm.label, lambda _=False, p=bm.path: self.active_pane().navigate_to(p))

    def _show_shortcuts_help(self) -> None:
        QMessageBox.information(
            self,
            "Keyboard Shortcuts — Dex Manager",
            "Ctrl+T / Ctrl+W: New / Close Tab\n"
            "Ctrl+Shift+T: Reopen Closed Tab\n"
            "Ctrl+1 / 2 / 3: Icon / Details / Compact View\n"
            "F3: Toggle Dual-Pane Split View\n"
            "F4: Toggle Preview & Inspector Division\n"
            "F9: Toggle Bottom Workbench Console\n"
            "Ctrl+B: Toggle Sidebar (Places / Tree)\n"
            "Ctrl+L: Edit Path Bar\n"
            "Ctrl+F: Deep Search (Name & Content)\n"
            "Ctrl+S or /: Quick Folder Filter\n"
            "Ctrl+H: Toggle Hidden Files\n"
            "F2 / Shift+F2: Inline Rename / Thunar Bulk Rename\n"
            "Ctrl+Z / Ctrl+Y: Undo / Redo File Operations\n"
            "Alt+Return: Properties & Permissions\n"
            "Delete / Shift+Delete: Trash / Permanent Delete",
        )

    def _show_about(self) -> None:
        QMessageBox.about(
            self,
            f"About {__display_name__}",
            f"<b>{__display_name__}</b> ({__app_name__}) v{__version__}<br><br>"
            "Professional cross-distro Linux file manager combining Nemo and Thunar power tools "
            "with a clean White, Dark Blue, Black, and Dark Red curved matte design.<br><br>"
            f"Process Footprint: {format_rss_mib()}",
        )

    def closeEvent(self, event: Any) -> None:
        self._idle_trim_timer.stop()
        self._config.window_maximized = self.isMaximized()
        if not self.isMaximized():
            self._config.window_width = self.width()
            self._config.window_height = self.height()
        self._config.open_tabs_left = self.left_pane.tab_locations()
        if self.right_pane is not None:
            self._config.open_tabs_right = self.right_pane.tab_locations()
        self._config.save()
        self.left_pane.cleanup()
        if self.right_pane is not None:
            self.right_pane.cleanup()
        self._release_inspector()
        self._release_bottom_drawer()
        clear_thumbnail_cache()
        trim_process_memory()
        self.windowClosed.emit(self)
        super().closeEvent(event)
