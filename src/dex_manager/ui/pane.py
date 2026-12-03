"""PaneDivision: Multi-Tab File Pane supporting Icon Grid, Details Tree, Compact View, Quick Filter & Deep Search."""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Any, Optional

from PyQt5.QtCore import (
    QEvent,
    QFileSystemWatcher,
    QItemSelectionModel,
    QModelIndex,
    QObject,
    QPoint,
    QRect,
    QSize,
    Qt,
    QThread,
    QTimer,
    pyqtSignal,
)
from PyQt5.QtGui import QCursor
from PyQt5.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListView,
    QMenu,
    QPushButton,
    QStackedWidget,
    QTabBar,
    QToolButton,
    QToolTip,
    QTreeView,
    QVBoxLayout,
    QWidget,
)

from ..core.bookmarks import StarredStore
from ..core.config import (
    MAX_ICON_SIZE,
    MIN_ICON_SIZE,
    ZOOM_STEP,
    AppConfig,
    FolderViewState,
    compute_detail_icon_size,
)
from ..core.fs_ops import FileEntry
from ..core.memory import trim_process_memory
from ..core.metadata import MetadataStore
from ..core.search import SearchQuery, SearchResult, run_search
from ..core.vfs import is_vfs_uri, parent_vfs_uri
from .fs_model import ROLE_ENTRY, DirectorySortFilterProxy, DirectoryTableModel


class _TabSession:
    def __init__(self, location: str) -> None:
        self.location = location
        self.history: list[str] = [location]
        self.history_idx: int = 0

    def push(self, location: str) -> None:
        if location == self.location:
            return
        self.history = self.history[: self.history_idx + 1]
        self.history.append(location)
        if len(self.history) > 40:
            self.history = self.history[-40:]
        self.history_idx = len(self.history) - 1
        self.location = location

    def can_back(self) -> bool:
        return self.history_idx > 0

    def can_forward(self) -> bool:
        return self.history_idx < len(self.history) - 1

    def go_back(self) -> Optional[str]:
        if not self.can_back():
            return None
        self.history_idx -= 1
        self.location = self.history[self.history_idx]
        return self.location

    def go_forward(self) -> Optional[str]:
        if not self.can_forward():
            return None
        self.history_idx += 1
        self.location = self.history[self.history_idx]
        return self.location


class _SearchWorker(QThread):
    resultsReady = pyqtSignal(list, str)

    def __init__(self, query: SearchQuery) -> None:
        super().__init__()
        self._query = query
        self._cancel = threading.Event()

    def cancel(self) -> None:
        self._cancel.set()

    def run(self) -> None:
        hits = run_search(self._query, cancel_event=self._cancel)
        if not self._cancel.is_set():
            self.resultsReady.emit(hits, str(self._query.root_dir))


class FilePane(QFrame):
    """Independent curved workspace pane with multi-tab bar, 3 view modes, search, and D&D."""

    activated = pyqtSignal(object)            # self
    locationChanged = pyqtSignal(str)
    selectionChanged = pyqtSignal(list)       # list[FileEntry]
    openEntryRequested = pyqtSignal(object)   # FileEntry
    contextMenuRequested = pyqtSignal(object, object, list)  # pane, global_pos, list[FileEntry]
    renameOccurred = pyqtSignal(Path, Path)
    dropRequested = pyqtSignal(list, Path, object)           # sources, dest_dir, Qt.DropAction
    moveTabToOtherPane = pyqtSignal(str)
    zoomStepRequested = pyqtSignal(int)
    statusMessage = pyqtSignal(str)

    def __init__(
        self,
        config: AppConfig,
        metadata: MetadataStore,
        starred: StarredStore,
        initial_location: Optional[str] = None,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("PaneDivision")
        self.setProperty("activePane", "true")

        self._config = config
        self._metadata = metadata
        self._starred = starred
        self._tabs_state: list[_TabSession] = []
        self._closed_tabs: list[str] = []
        self._view_mode: str = config.default_view_mode
        self._show_hidden: bool = config.show_hidden_default
        self._icon_size: int = config.icon_size
        self._scroll_step_px: int = 84
        self._search_worker: Optional[_SearchWorker] = None
        self._hover_row: int = -1
        self._hover_view: Optional[QAbstractItemView] = None
        self._pending_tip_text: str = ""
        self._pending_tip_rect: QRect = QRect()
        self._hover_tip_timer = QTimer(self)
        self._hover_tip_timer.setSingleShot(True)
        self._hover_tip_timer.timeout.connect(self._show_pending_hover_tip)

        self._watcher = QFileSystemWatcher(self)
        self._watcher.directoryChanged.connect(self._on_fs_changed)

        self.model = DirectoryTableModel(metadata, starred, self)
        self.model.set_callbacks(
            on_rename=lambda old_p, new_p: self.renameOccurred.emit(old_p, new_p),
            on_drop=lambda srcs, dst, act: self.dropRequested.emit(srcs, dst, act),
        )
        self.proxy = DirectorySortFilterProxy(self)
        self.proxy.folders_first = config.folders_first
        self.proxy.setSourceModel(self.model)
        self.model.modelReset.connect(self._update_scroll_step)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(6)
        self._main_layout = layout

        # ── Tab Bar Row ─────────────────────────────────────────────
        tab_row = QHBoxLayout()
        tab_row.setSpacing(4)
        self.tab_bar = QTabBar(self)
        self.tab_bar.setTabsClosable(True)
        self.tab_bar.setMovable(True)
        self.tab_bar.setExpanding(False)
        self.tab_bar.setElideMode(Qt.ElideMiddle)
        self.tab_bar.setContextMenuPolicy(Qt.CustomContextMenu)
        self.tab_bar.currentChanged.connect(self._on_tab_changed)
        self.tab_bar.tabCloseRequested.connect(self.close_tab)
        self.tab_bar.tabMoved.connect(self._on_tab_moved)
        self.tab_bar.customContextMenuRequested.connect(self._show_tab_menu)

        self.btn_new_tab = QToolButton(self)
        self.btn_new_tab.setObjectName("GhostButton")
        self.btn_new_tab.setFixedSize(26, 26)
        self.btn_new_tab.setText("+")
        self.btn_new_tab.setToolTip("Open New Tab (Ctrl+T)")
        self.btn_new_tab.clicked.connect(lambda: self.add_tab(self.current_location()))

        tab_row.addWidget(self.tab_bar, 1)
        tab_row.addWidget(self.btn_new_tab)
        layout.addLayout(tab_row)

        # Quick Filter Strip & Deep Search Drawer are lazy-built on first open to save RAM
        self._filter_bar: Optional[QFrame] = None
        self._filter_edit: Optional[QLineEdit] = None
        self._search_bar: Optional[QFrame] = None
        self._search_name: Optional[QLineEdit] = None
        self._search_content: Optional[QLineEdit] = None
        self._search_type: Optional[QComboBox] = None
        self._search_regex: Optional[QCheckBox] = None

        # ── View Stack (lazy-instantiated: 1 active view widget at a time) ─
        self._view_stack = QStackedWidget(self)
        layout.addWidget(self._view_stack, 1)
        self.tree_view: Optional[QTreeView] = None
        self.list_view: Optional[QListView] = None

        self.set_view_mode(self._view_mode, persist=False)

        start = initial_location or str(Path.home())
        self.add_tab(start)

    def _wire_item_view(self, view: QAbstractItemView) -> None:
        view.setModel(self.proxy)
        view.setSelectionMode(QAbstractItemView.ExtendedSelection)
        view.setDragEnabled(True)
        view.setAcceptDrops(True)
        view.setDropIndicatorShown(True)
        view.setDragDropMode(QAbstractItemView.DragDrop)
        view.setDefaultDropAction(Qt.MoveAction)
        view.setEditTriggers(QAbstractItemView.EditKeyPressed)
        view.setContextMenuPolicy(Qt.CustomContextMenu)
        view.customContextMenuRequested.connect(lambda pos, v=view: self._emit_context_menu(v, pos))
        view.doubleClicked.connect(self._on_item_activated)
        view.clicked.connect(self._on_item_clicked)
        view.selectionModel().selectionChanged.connect(self._on_selection_changed)
        view.setMouseTracking(True)
        view.viewport().setMouseTracking(True)
        view.installEventFilter(self)
        view.viewport().installEventFilter(self)
        self._view_stack.addWidget(view)

    def _hide_hover_tip(self, *, reset_row: bool = False) -> None:
        self._hover_tip_timer.stop()
        self._pending_tip_text = ""
        if reset_row:
            self._hover_row = -1
            self._hover_view = None
        QToolTip.showText(QPoint(), "")

    def _show_pending_hover_tip(self) -> None:
        view = self._hover_view
        if view is None or not view.isVisible() or not self._pending_tip_text:
            return
        vp = view.viewport()
        local_pos = vp.mapFromGlobal(QCursor.pos())
        if not vp.rect().contains(local_pos):
            return
        idx = view.indexAt(local_pos)
        if not idx.isValid() or idx.row() != self._hover_row:
            return
        QToolTip.showText(QPoint(), "")
        QToolTip.showText(QCursor.pos(), self._pending_tip_text, vp, self._pending_tip_rect)

    def _view_for_watched(self, watched: QObject) -> Optional[QAbstractItemView]:
        for view in (self.tree_view, self.list_view):
            if view is not None and (watched is view or watched is view.viewport()):
                return view
        return None

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        etype = event.type()
        view = self._view_for_watched(watched)
        if view is not None:
            if etype == QEvent.Wheel and (event.modifiers() & Qt.ControlModifier):  # type: ignore[attr-defined]
                self._hide_hover_tip(reset_row=True)
                delta = event.angleDelta().y()  # type: ignore[attr-defined]
                if delta > 0:
                    self.zoomStepRequested.emit(ZOOM_STEP)
                    return True
                if delta < 0:
                    self.zoomStepRequested.emit(-ZOOM_STEP)
                    return True
            elif etype == QEvent.Wheel:
                self._hide_hover_tip(reset_row=True)
                if self._handle_view_wheel(view, event):
                    return True
            if etype == QEvent.MouseMove and watched is view.viewport():
                idx = view.indexAt(event.pos())  # type: ignore[attr-defined]
                new_row = idx.row() if idx.isValid() else -1
                if new_row != self._hover_row:
                    self._hide_hover_tip(reset_row=False)
                    self._hover_row = new_row
                    self._hover_view = view if new_row >= 0 else None
            elif etype == QEvent.ToolTip and watched is view.viewport():
                idx = view.indexAt(event.pos())  # type: ignore[attr-defined]
                if not idx.isValid():
                    self._hide_hover_tip(reset_row=True)
                    return True
                if idx.row() == self._hover_row and QToolTip.isVisible():
                    return True
                tip = idx.sibling(idx.row(), 0).data(Qt.ToolTipRole)
                if not tip:
                    self._hide_hover_tip(reset_row=True)
                    return True
                vr = view.visualRect(idx)
                rect = QRect(0, vr.top(), watched.width(), vr.height()) if view is self.tree_view else vr  # type: ignore[attr-defined]
                if idx.row() != self._hover_row:
                    self._hide_hover_tip(reset_row=False)
                    self._hover_row = idx.row()
                self._hover_view = view
                self._pending_tip_text = str(tip)
                self._pending_tip_rect = rect
                self._hover_tip_timer.start(140)
                return True
            elif etype in (QEvent.Leave, QEvent.MouseButtonPress, QEvent.FocusOut, QEvent.Hide, QEvent.Wheel):
                self._hide_hover_tip(reset_row=True)
            elif etype == QEvent.KeyPress and watched in (self.tree_view, self.list_view):
                self._hide_hover_tip(reset_row=True)
                key = event.key()  # type: ignore[attr-defined]
                if key in (Qt.Key_Return, Qt.Key_Enter):
                    if view.state() != QAbstractItemView.EditingState:  # type: ignore[attr-defined]
                        idx = view.currentIndex()
                        if idx.isValid():
                            self._on_item_activated(idx)
                            return True
        return super().eventFilter(watched, event)

    def _ensure_tree_view(self) -> QTreeView:
        if self.tree_view is None:
            tv = QTreeView(self)
            self._wire_item_view(tv)
            tv.setAlternatingRowColors(True)
            tv.setSortingEnabled(True)
            tv.setSelectionBehavior(QAbstractItemView.SelectRows)
            tv.setRootIsDecorated(False)
            tv.setUniformRowHeights(True)
            tv.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
            tv.setHorizontalScrollMode(QAbstractItemView.ScrollPerPixel)
            tv.verticalScrollBar().setSingleStep(self._scroll_step_px)
            tv.horizontalScrollBar().setSingleStep(max(48, int(round(self._scroll_step_px * 0.75))))
            hdr = tv.header()
            hdr.setStretchLastSection(False)
            hdr.setSectionResizeMode(0, QHeaderView.Stretch)
            hdr.setContextMenuPolicy(Qt.CustomContextMenu)
            hdr.customContextMenuRequested.connect(self._show_columns_menu)
            tv.setColumnWidth(1, 95)
            tv.setColumnWidth(2, 165)
            tv.setColumnWidth(3, 150)
            tv.setColumnWidth(4, 100)
            tv.setColumnWidth(5, 115)
            tv.setColumnWidth(6, 110)
            self._apply_visible_columns(tv)
            tv.sortByColumn(0, Qt.AscendingOrder)
            self.tree_view = tv
        return self.tree_view

    def _apply_visible_columns(self, tv: QTreeView) -> None:
        vis = self._config.visible_columns
        for col in range(1, 7):
            show = vis[col] if col < len(vis) else False
            tv.setColumnHidden(col, not show)

    def _show_columns_menu(self, pos: Any) -> None:
        if self.tree_view is None:
            return
        from .fs_model import COLUMNS

        menu = QMenu(self)
        for col in range(1, len(COLUMNS)):
            act = menu.addAction(COLUMNS[col])
            act.setCheckable(True)
            vis = self._config.visible_columns[col] if col < len(self._config.visible_columns) else False
            act.setChecked(vis)
            act.triggered.connect(lambda checked, c=col: self._toggle_column(c, checked))
        menu.exec_(self.tree_view.header().mapToGlobal(pos))

    def _toggle_column(self, col: int, visible: bool) -> None:
        while len(self._config.visible_columns) < 7:
            self._config.visible_columns.append(False)
        self._config.visible_columns[col] = visible
        self._config.save()
        if self.tree_view is not None:
            self.tree_view.setColumnHidden(col, not visible)

    def _ensure_list_view(self) -> QListView:
        if self.list_view is None:
            lv = QListView(self)
            self._wire_item_view(lv)
            lv.setResizeMode(QListView.Adjust)
            lv.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
            lv.setHorizontalScrollMode(QAbstractItemView.ScrollPerPixel)
            lv.verticalScrollBar().setSingleStep(self._scroll_step_px)
            lv.horizontalScrollBar().setSingleStep(max(48, int(round(self._scroll_step_px * 0.75))))
            self.list_view = lv
        return self.list_view

    def set_active(self, active: bool) -> None:
        self.setProperty("activePane", "true" if active else "false")
        self.style().unpolish(self)
        self.style().polish(self)

    def active_view(self) -> QAbstractItemView:
        return self._view_stack.currentWidget()  # type: ignore[return-value]

    def current_tab(self) -> Optional[_TabSession]:
        idx = self.tab_bar.currentIndex()
        if 0 <= idx < len(self._tabs_state):
            return self._tabs_state[idx]
        return None

    def current_location(self) -> str:
        tab = self.current_tab()
        return tab.location if tab else str(Path.home())

    def tab_locations(self) -> list[str]:
        return [t.location for t in self._tabs_state]

    def can_back(self) -> bool:
        tab = self.current_tab()
        return bool(tab and tab.can_back())

    def can_forward(self) -> bool:
        tab = self.current_tab()
        return bool(tab and tab.can_forward())

    def can_up(self) -> bool:
        loc = self.current_location()
        if loc.startswith(("trash://", "recent://", "starred://", "search://")):
            return False
        if is_vfs_uri(loc):
            return parent_vfs_uri(loc) is not None
        p = Path(loc)
        return p.parent != p

    def add_tab(self, location: str, switch: bool = True) -> int:
        sess = _TabSession(location)
        self._tabs_state.append(sess)
        label = self._tab_title(location)
        idx = self.tab_bar.addTab(label)
        self.tab_bar.setTabToolTip(idx, location)
        if switch:
            self.tab_bar.setCurrentIndex(idx)
            self._load_current_tab(location)
        return idx

    def close_tab(self, index: int) -> None:
        if len(self._tabs_state) <= 1:
            return
        if 0 <= index < len(self._tabs_state):
            removed = self._tabs_state.pop(index)
            self._closed_tabs.append(removed.location)
            if len(self._closed_tabs) > 10:
                self._closed_tabs = self._closed_tabs[-10:]
            self.tab_bar.removeTab(index)

    def reopen_closed_tab(self) -> None:
        if self._closed_tabs:
            self.add_tab(self._closed_tabs.pop())

    def duplicate_current_tab(self) -> None:
        self.add_tab(self.current_location())

    def _on_tab_moved(self, from_idx: int, to_idx: int) -> None:
        if 0 <= from_idx < len(self._tabs_state) and 0 <= to_idx < len(self._tabs_state):
            item = self._tabs_state.pop(from_idx)
            self._tabs_state.insert(to_idx, item)

    def _on_tab_changed(self, idx: int) -> None:
        self.activated.emit(self)
        if 0 <= idx < len(self._tabs_state):
            self._load_current_tab(self._tabs_state[idx].location)

    def _tab_title(self, loc: str) -> str:
        if loc == "trash://":
            return "Trash"
        if loc == "recent://":
            return "Recent"
        if loc == "starred://":
            return "Starred"
        if loc.startswith("search://"):
            return "Search"
        if is_vfs_uri(loc):
            return loc.rstrip("/").rsplit("/", 1)[-1] or loc
        p = Path(loc)
        return p.name or "/"

    def navigate_to(self, location: str) -> None:
        self.activated.emit(self)
        tab = self.current_tab()
        if tab is not None:
            tab.push(location)
        idx = self.tab_bar.currentIndex()
        if idx >= 0:
            self.tab_bar.setTabText(idx, self._tab_title(location))
            self.tab_bar.setTabToolTip(idx, location)
        self._load_current_tab(location)

    def go_back(self) -> None:
        tab = self.current_tab()
        if tab:
            loc = tab.go_back()
            if loc:
                idx = self.tab_bar.currentIndex()
                self.tab_bar.setTabText(idx, self._tab_title(loc))
                self._load_current_tab(loc)

    def go_forward(self) -> None:
        tab = self.current_tab()
        if tab:
            loc = tab.go_forward()
            if loc:
                idx = self.tab_bar.currentIndex()
                self.tab_bar.setTabText(idx, self._tab_title(loc))
                self._load_current_tab(loc)

    def go_up(self) -> None:
        if self.can_up():
            loc = self.current_location()
            if is_vfs_uri(loc):
                parent = parent_vfs_uri(loc)
                if parent:
                    self.navigate_to(parent)
            else:
                self.navigate_to(str(Path(loc).parent))

    def sort_by(self, column: int, ascending: bool = True) -> None:
        order = Qt.AscendingOrder if ascending else Qt.DescendingOrder
        self.proxy.sort(column, order)
        if self.tree_view is not None:
            self.tree_view.header().setSortIndicator(column, order)

    def reload(self) -> None:
        self._load_current_tab(self.current_location())

    def _load_current_tab(self, location: str) -> None:
        self._hide_hover_tip(reset_row=True)
        # Apply saved per-folder view state for real folders
        if not location.startswith(("trash://", "recent://", "starred://", "search://")) and not is_vfs_uri(location):
            fv = self._config.get_folder_view(location)
            self._show_hidden = fv.show_hidden
            self._icon_size = max(MIN_ICON_SIZE, min(MAX_ICON_SIZE, fv.icon_size))
            self.set_view_mode(fv.view_mode, persist=False)
            self._apply_icon_zoom()

        sz = self._icon_size
        detail_sz = compute_detail_icon_size(sz)
        render_sz = sz if self._view_mode == "icons" else detail_sz
        row_hint = (detail_sz + 8) if self._view_mode in ("details", "compact") else None

        self.model.configure(
            date_format=self._config.date_format,
            show_folder_item_count=self._config.show_folder_item_count,
            show_thumbnails=self._config.show_thumbnails,
            icon_size=render_sz,
            row_height_hint=row_hint,
        )
        err = self.model.load_location(location, show_hidden=self._show_hidden)
        if err:
            self.statusMessage.emit(err)

        # Update filesystem watcher
        watched = self._watcher.directories()
        if watched:
            self._watcher.removePaths(watched)
        if (
            not location.startswith(("trash://", "recent://", "starred://", "search://"))
            and not is_vfs_uri(location)
            and Path(location).is_dir()
        ):
            self._watcher.addPath(location)

        self.locationChanged.emit(location)
        self.selectionChanged.emit([])
        self._update_scroll_step()

    def _on_fs_changed(self, _path: str) -> None:
        # Preserve selection where possible when refreshing
        selected_paths = {e.path for e in self.selected_entries()}
        self.model.load_location(self.current_location(), show_hidden=self._show_hidden)
        if selected_paths:
            sel_model = self.active_view().selectionModel()
            for row in range(self.proxy.rowCount()):
                idx = self.proxy.index(row, 0)
                entry = idx.data(ROLE_ENTRY)
                if entry and entry.path in selected_paths:
                    sel_model.select(idx, QItemSelectionModel.Select | QItemSelectionModel.Rows)

    def set_view_mode(self, mode: str, persist: bool = True) -> None:
        self._view_mode = mode
        if mode == "icons":
            lv = self._ensure_list_view()
            lv.setViewMode(QListView.IconMode)
            lv.setWrapping(True)
            lv.setFlow(QListView.LeftToRight)
            lv.setMovement(QListView.Snap)
            lv.setWordWrap(True)
            self._view_stack.setCurrentWidget(lv)
        elif mode == "compact":
            lv = self._ensure_list_view()
            lv.setViewMode(QListView.ListMode)
            lv.setWrapping(True)
            lv.setFlow(QListView.TopToBottom)
            lv.setMovement(QListView.Static)
            lv.setWordWrap(False)
            lv.setGridSize(QSize())
            self._view_stack.setCurrentWidget(lv)
        else:
            tv = self._ensure_tree_view()
            self._view_stack.setCurrentWidget(tv)
        if self._config.low_ram_mode:
            self._release_hidden_view(mode)
        self._apply_icon_zoom()
        if persist:
            self._save_folder_view_state()

    def _release_hidden_view(self, active_mode: str) -> None:
        if active_mode in ("icons", "compact") and self.tree_view is not None:
            tv = self.tree_view
            self.tree_view = None
            self._view_stack.removeWidget(tv)
            tv.setModel(None)
            tv.deleteLater()
            trim_process_memory()
        elif active_mode == "details" and self.list_view is not None:
            lv = self.list_view
            self.list_view = None
            self._view_stack.removeWidget(lv)
            lv.setModel(None)
            lv.deleteLater()
            trim_process_memory()

    def cleanup(self) -> None:
        self._hide_hover_tip(reset_row=True)
        if self._search_worker and self._search_worker.isRunning():
            self._search_worker.cancel()
            self._search_worker.wait(150)
        watched = self._watcher.directories()
        if watched:
            self._watcher.removePaths(watched)
        self.model.clear_entries()
        trim_process_memory()

    def view_mode(self) -> str:
        return self._view_mode

    def set_show_hidden(self, show: bool) -> None:
        self._show_hidden = show
        self._save_folder_view_state()
        self.reload()

    def show_hidden(self) -> bool:
        return self._show_hidden

    def set_icon_size(self, px: int) -> None:
        new_sz = max(MIN_ICON_SIZE, min(MAX_ICON_SIZE, px))
        if new_sz == self._icon_size:
            return
        self._icon_size = new_sz
        self._config.icon_size = new_sz
        self._apply_icon_zoom()
        self._save_folder_view_state()

    def icon_size(self) -> int:
        return self._icon_size

    def _apply_icon_zoom(self) -> None:
        sz = max(MIN_ICON_SIZE, min(MAX_ICON_SIZE, self._icon_size))
        detail_sz = compute_detail_icon_size(sz)
        if self._view_mode == "icons":
            if self.list_view is not None:
                self.list_view.setIconSize(QSize(sz, sz))
                self.list_view.setGridSize(QSize(max(76, sz + 36), max(76, sz + 40)))
                self.list_view.setSpacing(6)
                self.list_view.setUniformItemSizes(True)
                self.list_view.doItemsLayout()
            self.model.set_icon_zoom(sz, row_height_hint=None)
        elif self._view_mode == "compact":
            if self.list_view is not None:
                self.list_view.setIconSize(QSize(detail_sz, detail_sz))
                self.list_view.setGridSize(QSize())
                self.list_view.setUniformItemSizes(False)
                self.list_view.setSpacing(2)
                self.list_view.doItemsLayout()
            self.model.set_icon_zoom(detail_sz, row_height_hint=detail_sz + 8)
        else:
            if self.tree_view is not None:
                self.tree_view.setIconSize(QSize(detail_sz, detail_sz))
                self.model.set_icon_zoom(detail_sz, row_height_hint=detail_sz + 8)
                self.tree_view.doItemsLayout()
                self.tree_view.updateGeometries()
        self._update_scroll_step()

    def _update_scroll_step(self, *_args: Any) -> None:
        from ..core.config import compute_scroll_step_px

        count = self.proxy.rowCount()
        sz = max(MIN_ICON_SIZE, min(MAX_ICON_SIZE, self._icon_size))
        detail_sz = compute_detail_icon_size(sz)
        row_h = max(76, sz + 40) if self._view_mode == "icons" else max(24, detail_sz + 8)
        step = compute_scroll_step_px(count, row_h, self._view_mode)

        view = self.tree_view if self._view_mode == "details" else self.list_view
        if view is not None:
            vp_h = view.viewport().height()
            if vp_h > 0:
                step = min(step, max(72, int(vp_h * 0.85)))
            view.verticalScrollBar().setSingleStep(step)
            view.horizontalScrollBar().setSingleStep(max(48, int(round(step * 0.75))))
        self._scroll_step_px = step

    def _handle_view_wheel(self, view: QAbstractItemView, event: QEvent) -> bool:
        pix = event.pixelDelta()  # type: ignore[attr-defined]
        ang = event.angleDelta()  # type: ignore[attr-defined]
        vbar = view.verticalScrollBar()
        hbar = view.horizontalScrollBar()
        step = self._scroll_step_px
        vp_h = view.viewport().height()
        if vp_h > 0:
            step = min(step, max(72, int(vp_h * 0.85)))

        horiz_only = bool(event.modifiers() & Qt.ShiftModifier) or (  # type: ignore[attr-defined]
            vbar.maximum() <= vbar.minimum() and hbar.maximum() > hbar.minimum()
        )
        raw_x = pix.x() if not pix.isNull() and pix.x() != 0 else 0
        raw_y = pix.y() if not pix.isNull() and pix.y() != 0 else 0
        scale = max(1.0, step / 84.0)

        def _delta_to_px(pixel_val: int, angle_val: int, base_step: int) -> int:
            if pixel_val != 0:
                scaled = int(round(pixel_val * scale))
                if scaled == 0:
                    return 1 if pixel_val > 0 else -1
                return scaled
            if angle_val != 0:
                scaled = int(round((angle_val / 120.0) * base_step))
                if scaled == 0:
                    return 1 if angle_val > 0 else -1
                return scaled
            return 0

        if horiz_only:
            dx = _delta_to_px(raw_y or raw_x, ang.y() or ang.x(), max(48, int(round(step * 0.75))))
            if dx != 0 and hbar.maximum() > hbar.minimum():
                hbar.setValue(hbar.value() - dx)
                return True
            return False

        moved = False
        dy = _delta_to_px(raw_y, ang.y(), step)
        if dy != 0 and vbar.maximum() > vbar.minimum():
            vbar.setValue(vbar.value() - dy)
            moved = True

        dx = _delta_to_px(raw_x, ang.x(), max(48, int(round(step * 0.75))))
        if dx != 0 and hbar.maximum() > hbar.minimum():
            hbar.setValue(hbar.value() - dx)
            moved = True

        return moved

    def _save_folder_view_state(self) -> None:
        loc = self.current_location()
        if loc.startswith(("trash://", "recent://", "starred://", "search://")):
            return
        self._config.set_folder_view(
            loc,
            FolderViewState(
                view_mode=self._view_mode,
                show_hidden=self._show_hidden,
                icon_size=self._icon_size,
            ),
        )

    def _ensure_filter_bar(self) -> QFrame:
        if self._filter_bar is None:
            bar = QFrame(self)
            bar.setObjectName("SubCard")
            fb_lay = QHBoxLayout(bar)
            fb_lay.setContentsMargins(8, 4, 8, 4)
            fb_lay.setSpacing(6)
            fb_lay.addWidget(QLabel("Filter:"))
            edit = QLineEdit(bar)
            edit.setPlaceholderText("Filter items in current folder...")
            edit.textChanged.connect(self.proxy.set_quick_filter)
            edit.textChanged.connect(self._update_scroll_step)
            btn_clr = QToolButton(bar)
            btn_clr.setText("✕")
            btn_clr.clicked.connect(self.hide_quick_filter)
            fb_lay.addWidget(edit, 1)
            fb_lay.addWidget(btn_clr)
            anchor = self._search_bar if self._search_bar is not None else self._view_stack
            self._main_layout.insertWidget(self._main_layout.indexOf(anchor), bar)
            self._filter_bar = bar
            self._filter_edit = edit
        return self._filter_bar

    def _ensure_search_bar(self) -> QFrame:
        if self._search_bar is None:
            bar = QFrame(self)
            bar.setObjectName("SubCard")
            sb_lay = QHBoxLayout(bar)
            sb_lay.setContentsMargins(8, 6, 8, 6)
            sb_lay.setSpacing(6)
            self._search_name = QLineEdit(bar)
            self._search_name.setPlaceholderText("Filename (e.g. *.py, report)...")
            self._search_content = QLineEdit(bar)
            self._search_content.setPlaceholderText("Containing text (grep)...")
            self._search_type = QComboBox(bar)
            self._search_type.addItems(["All", "Files", "Folders", "Symlinks"])
            self._search_regex = QCheckBox("Regex", bar)
            btn_go = QPushButton("Search", bar)
            btn_stop = QToolButton(bar)
            btn_stop.setText("✕")
            self._search_name.returnPressed.connect(self._execute_deep_search)
            self._search_content.returnPressed.connect(self._execute_deep_search)
            btn_go.clicked.connect(self._execute_deep_search)
            btn_stop.clicked.connect(lambda: self.toggle_search_bar(False))
            sb_lay.addWidget(self._search_name, 2)
            sb_lay.addWidget(self._search_content, 2)
            sb_lay.addWidget(self._search_type)
            sb_lay.addWidget(self._search_regex)
            sb_lay.addWidget(btn_go)
            sb_lay.addWidget(btn_stop)
            self._main_layout.insertWidget(self._main_layout.indexOf(self._view_stack), bar)
            self._search_bar = bar
        return self._search_bar

    def show_quick_filter(self) -> None:
        bar = self._ensure_filter_bar()
        bar.setVisible(True)
        if self._filter_edit is not None:
            self._filter_edit.setFocus()
            self._filter_edit.selectAll()

    def hide_quick_filter(self) -> None:
        if self._filter_edit is not None:
            self._filter_edit.clear()
        if self._filter_bar is not None:
            self._filter_bar.setVisible(False)

    def toggle_search_bar(self, visible: bool) -> None:
        if visible:
            bar = self._ensure_search_bar()
            bar.setVisible(True)
            if self._search_name is not None:
                self._search_name.setFocus()
                self._search_name.selectAll()
            return
        if self._search_bar is not None:
            self._search_bar.setVisible(False)
        if self.model._is_search_mode:
            self.reload()

    def _execute_deep_search(self) -> None:
        self._ensure_search_bar()
        if (
            self._search_name is None
            or self._search_content is None
            or self._search_regex is None
            or self._search_type is None
        ):
            return
        loc = self.current_location()
        if loc.startswith(("trash://", "recent://", "starred://", "search://")):
            root = Path.home()
        else:
            root = Path(loc)

        type_map = {"All": "all", "Files": "files", "Folders": "dirs", "Symlinks": "symlinks"}
        query = SearchQuery(
            root_dir=root,
            name_pattern=self._search_name.text().strip(),
            content_pattern=self._search_content.text().strip(),
            use_regex=self._search_regex.isChecked(),
            include_hidden=self._show_hidden,
            item_type=type_map.get(self._search_type.currentText(), "all"),  # type: ignore[arg-type]
        )
        if self._search_worker and self._search_worker.isRunning():
            self._search_worker.cancel()
            self._search_worker.wait(200)

        self.statusMessage.emit(f"Searching inside {root}...")
        self._search_worker = _SearchWorker(query)
        self._search_worker.resultsReady.connect(self._on_search_results)
        self._search_worker.start()

    def _on_search_results(self, hits: list[SearchResult], root_str: str) -> None:
        self.model.load_search_results(hits, root_str)
        self.statusMessage.emit(f"Search finished: {len(hits)} matching items found.")
        if self._search_worker is not None:
            self._search_worker.deleteLater()
            self._search_worker = None

    def selected_entries(self) -> list[FileEntry]:
        view = self.active_view()
        sel_rows = {idx.row() for idx in view.selectionModel().selectedIndexes()}
        entries: list[FileEntry] = []
        for r in sorted(sel_rows):
            src_idx = self.proxy.mapToSource(self.proxy.index(r, 0))
            entry = self.model.entry_at(src_idx.row())
            if entry is not None:
                entries.append(entry)
        return entries

    def select_all(self) -> None:
        self.active_view().selectAll()

    def invert_selection(self) -> None:
        view = self.active_view()
        sel = view.selectionModel()
        for r in range(self.proxy.rowCount()):
            idx = self.proxy.index(r, 0)
            sel.select(idx, QItemSelectionModel.Toggle | QItemSelectionModel.Rows)

    def start_inline_rename(self) -> None:
        view = self.active_view()
        idx = view.currentIndex()
        if idx.isValid():
            view.edit(idx.sibling(idx.row(), 0))

    def _on_item_clicked(self, index: QModelIndex) -> None:
        self.activated.emit(self)
        if self._config.single_click_open and index.isValid():
            entry = index.data(ROLE_ENTRY)
            if entry is not None:
                self.openEntryRequested.emit(entry)

    def _on_item_activated(self, index: QModelIndex) -> None:
        self.activated.emit(self)
        if index.isValid():
            entry = index.data(ROLE_ENTRY)
            if entry is not None:
                self.openEntryRequested.emit(entry)

    def _on_selection_changed(self, *_args: Any) -> None:
        self.activated.emit(self)
        self.selectionChanged.emit(self.selected_entries())

    def _emit_context_menu(self, view: QAbstractItemView, pos: Any) -> None:
        self.activated.emit(self)
        idx = view.indexAt(pos)
        if idx.isValid() and not view.selectionModel().isSelected(idx):
            view.selectionModel().select(idx, QItemSelectionModel.ClearAndSelect | QItemSelectionModel.Rows)
        self.contextMenuRequested.emit(self, view.viewport().mapToGlobal(pos), self.selected_entries())

    def _show_tab_menu(self, pos: Any) -> None:
        idx = self.tab_bar.tabAt(pos)
        if idx < 0:
            return
        menu = QMenu(self)
        act_dup = menu.addAction("Duplicate Tab")
        act_dup.triggered.connect(lambda: self.add_tab(self._tabs_state[idx].location))
        act_move = menu.addAction("Move Tab to Other Pane")
        act_move.triggered.connect(lambda: self._move_tab_out(idx))
        menu.addSeparator()
        act_close_others = menu.addAction("Close Other Tabs")
        act_close_others.triggered.connect(lambda: self._close_other_tabs(idx))
        act_close = menu.addAction("Close Tab")
        act_close.setEnabled(len(self._tabs_state) > 1)
        act_close.triggered.connect(lambda: self.close_tab(idx))
        menu.exec_(self.tab_bar.mapToGlobal(pos))

    def _move_tab_out(self, idx: int) -> None:
        loc = self._tabs_state[idx].location
        self.moveTabToOtherPane.emit(loc)
        if len(self._tabs_state) > 1:
            self.close_tab(idx)

    def _close_other_tabs(self, keep_idx: int) -> None:
        keep_loc = self._tabs_state[keep_idx].location
        for i in reversed(range(len(self._tabs_state))):
            if i != keep_idx:
                self.close_tab(i)
        if self._tabs_state:
            self._tabs_state[0].location = keep_loc
