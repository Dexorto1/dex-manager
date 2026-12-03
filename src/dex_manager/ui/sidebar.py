"""Left SidebarDivision: Places, Virtual Locations, Bookmarks, Drives & Directory Tree."""

from __future__ import annotations

import getpass
from pathlib import Path
from typing import Any, Optional

from PyQt5.QtCore import QDir, QFileSystemWatcher, QModelIndex, QSize, Qt, QTimer, pyqtSignal
from PyQt5.QtWidgets import (
    QFileSystemModel,
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QMenu,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QStackedWidget,
    QToolButton,
    QTreeView,
    QVBoxLayout,
    QWidget,
)

from ..core.bookmarks import (
    BookmarkStore,
    PlaceEntry,
    get_virtual_places,
    get_xdg_user_places,
)
from ..core.fs_ops import format_size
from ..core.memory import trim_process_memory
from ..core.mounts import MountDevice, eject_device, list_mounted_devices, mount_device, unmount_device
from ..core.trash import count_trash_items, empty_trash
from ..core.vfs import list_rclone_remotes
from .icons import get_vector_icon


class SidebarDivision(QFrame):
    """Curved left navigation division combining Places/Devices and Directory Tree."""

    locationSelected = pyqtSignal(str)
    openInNewTabRequested = pyqtSignal(str)
    openInOtherPaneRequested = pyqtSignal(str)
    connectServerRequested = pyqtSignal()
    modeChanged = pyqtSignal(str)
    statusMessage = pyqtSignal(str)

    def __init__(self, bookmarks: BookmarkStore, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("SidebarDivision")
        self._bookmarks = bookmarks
        self._current_location = str(Path.home())
        self._place_buttons: list[tuple[str, QPushButton]] = []
        self.setMinimumWidth(195)
        self.setMaximumWidth(310)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        # Clean Thunar-style Places / Tree segmented toggle bar (no dashboard header)
        mode_bar = QFrame(self)
        mode_bar.setObjectName("SidebarModeBar")
        h_lay = QHBoxLayout(mode_bar)
        h_lay.setContentsMargins(8, 6, 8, 6)
        h_lay.setSpacing(6)

        self.btn_places = QToolButton(mode_bar)
        self.btn_places.setObjectName("GhostButton")
        self.btn_places.setText("Places")
        self.btn_places.setCheckable(True)
        self.btn_places.setChecked(True)
        self.btn_tree = QToolButton(mode_bar)
        self.btn_tree.setObjectName("GhostButton")
        self.btn_tree.setText("Tree")
        self.btn_tree.setCheckable(True)

        self.btn_places.clicked.connect(lambda: self.set_mode("places"))
        self.btn_tree.clicked.connect(lambda: self.set_mode("tree"))
        h_lay.addWidget(self.btn_places, 1)
        h_lay.addWidget(self.btn_tree, 1)
        layout.addWidget(mode_bar)

        self._stack = QStackedWidget(self)
        layout.addWidget(self._stack, 1)

        # Page 0: Places Scroll Area
        self._places_scroll = QScrollArea(self)
        self._places_scroll.setObjectName("SidebarScroll")
        self._places_scroll.setWidgetResizable(True)
        self._places_scroll.setFrameShape(QFrame.NoFrame)
        self._places_scroll.verticalScrollBar().setSingleStep(42)
        self._places_container = QWidget()
        self._places_container.setObjectName("SidebarScrollBody")
        self._places_layout = QVBoxLayout(self._places_container)
        self._places_layout.setContentsMargins(6, 6, 6, 6)
        self._places_layout.setSpacing(2)
        self._places_scroll.setWidget(self._places_container)
        self._stack.addWidget(self._places_scroll)

        # Page 1: Full Directory Tree (lazy-instantiated only when Tree mode is active)
        self._tree_model: Optional[QFileSystemModel] = None
        self._tree: Optional[QTreeView] = None

        # Auto-refresh mounted/unmounted drives & USB pendrives on hotplug
        self._dev_refresh_timer = QTimer(self)
        self._dev_refresh_timer.setSingleShot(True)
        self._dev_refresh_timer.timeout.connect(self.refresh)
        self._mount_watcher = QFileSystemWatcher(self)
        self._setup_mount_watcher()
        self._mount_watcher.directoryChanged.connect(lambda _p: self._dev_refresh_timer.start(350))

        self.refresh()

    def _setup_mount_watcher(self) -> None:
        user = getpass.getuser()
        candidates = (
            Path("/media"),
            Path("/media") / user,
            Path("/run/media"),
            Path("/run/media") / user,
            Path("/mnt"),
            Path("/dev/disk/by-uuid"),
        )
        for p in candidates:
            try:
                if p.is_dir():
                    self._mount_watcher.addPath(str(p))
            except OSError:
                continue

    def _ensure_tree_widget(self) -> None:
        if self._tree is not None:
            return
        self._tree_model = QFileSystemModel(self)
        self._tree_model.setFilter(QDir.Dirs | QDir.NoDotAndDotDot)
        self._tree_model.setRootPath("/")

        self._tree = QTreeView(self)
        self._tree.setObjectName("SidebarTree")
        self._tree.setModel(self._tree_model)
        self._tree.setRootIndex(self._tree_model.index("/"))
        for col in (1, 2, 3):
            self._tree.hideColumn(col)
        self._tree.setHeaderHidden(True)
        self._tree.clicked.connect(self._on_tree_clicked)
        self._stack.addWidget(self._tree)

    def _release_tree_widget(self) -> None:
        if self._tree is not None:
            self._stack.removeWidget(self._tree)
            self._tree.deleteLater()
            self._tree = None
        if self._tree_model is not None:
            self._tree_model.deleteLater()
            self._tree_model = None
        trim_process_memory()

    def set_mode(self, mode: str) -> None:
        is_tree = mode == "tree"
        self.btn_places.setChecked(not is_tree)
        self.btn_tree.setChecked(is_tree)
        if is_tree:
            self._ensure_tree_widget()
            if self._tree is not None:
                self._stack.setCurrentWidget(self._tree)
            if not self._current_location.startswith(("trash://", "recent://", "starred://", "search://")):
                self.sync_location(self._current_location)
        else:
            self._stack.setCurrentWidget(self._places_scroll)
            self._release_tree_widget()
        self.modeChanged.emit("tree" if is_tree else "places")

    def sync_location(self, location: str) -> None:
        self._current_location = location
        for btn_loc, btn in self._place_buttons:
            is_act = btn_loc == location
            if btn.property("activePlace") != ("true" if is_act else "false"):
                btn.setProperty("activePlace", "true" if is_act else "false")
                btn.style().unpolish(btn)
                btn.style().polish(btn)
        if (
            self._tree is not None
            and self._tree_model is not None
            and self._stack.currentWidget() is self._tree
            and Path(location).is_dir()
        ):
            idx = self._tree_model.index(location)
            if idx.isValid():
                self._tree.setCurrentIndex(idx)
                self._tree.scrollTo(idx)

    def _on_tree_clicked(self, index: QModelIndex) -> None:
        if self._tree_model is None:
            return
        path = self._tree_model.filePath(index)
        if path:
            self.locationSelected.emit(path)

    def _add_section_header(self, title: str, right_widget: Optional[QWidget] = None) -> None:
        row = QHBoxLayout()
        row.setContentsMargins(6, 8, 4, 2)
        lbl = QLabel(title)
        lbl.setObjectName("SidebarSectionLabel")
        row.addWidget(lbl)
        row.addStretch(1)
        if right_widget is not None:
            row.addWidget(right_widget)
        self._places_layout.addLayout(row)

    def _make_place_btn(self, entry: PlaceEntry, icon_kind: str, badge_text: str = "") -> QPushButton:
        text = entry.label + (f"  ({badge_text})" if badge_text else "")
        btn = QPushButton(text)
        btn.setObjectName("SidebarItem")
        btn.setProperty("activePlace", "true" if entry.path == self._current_location else "false")
        btn.setIcon(get_vector_icon(icon_kind, 14))
        btn.setIconSize(QSize(14, 14))
        btn.setFixedHeight(26)
        btn.setToolTip(entry.path)
        btn.clicked.connect(lambda: self.locationSelected.emit(entry.path))
        btn.setContextMenuPolicy(Qt.CustomContextMenu)
        btn.customContextMenuRequested.connect(lambda pos, e=entry, w=btn: self._place_menu(e, w, pos))
        self._place_buttons.append((entry.path, btn))
        return btn

    def _place_menu(self, entry: PlaceEntry, anchor: QWidget, pos: Any) -> None:
        menu = QMenu(self)
        act_tab = menu.addAction("Open in New Tab")
        act_tab.triggered.connect(lambda: self.openInNewTabRequested.emit(entry.path))
        act_pane = menu.addAction("Open in Other Pane")
        act_pane.triggered.connect(lambda: self.openInOtherPaneRequested.emit(entry.path))
        if entry.category == "bookmark":
            menu.addSeparator()
            act_ren = menu.addAction("Rename Bookmark...")
            act_ren.triggered.connect(lambda: self._rename_bookmark(entry))
            act_rem = menu.addAction("Remove Bookmark")
            act_rem.triggered.connect(lambda: self._remove_bookmark(entry))
        if entry.path == "trash://":
            menu.addSeparator()
            act_empty = menu.addAction("Empty Trash")
            act_empty.triggered.connect(self._empty_trash_now)
        menu.exec_(anchor.mapToGlobal(pos))

    def _rename_bookmark(self, entry: PlaceEntry) -> None:
        name, ok = QInputDialog.getText(self, "Rename Bookmark", "Bookmark Label:", text=entry.label)
        if ok and name.strip():
            self._bookmarks.rename(entry.path, name.strip())
            self.refresh()

    def _remove_bookmark(self, entry: PlaceEntry) -> None:
        self._bookmarks.remove(entry.path)
        self.refresh()

    def _empty_trash_now(self) -> None:
        count = empty_trash()
        self.statusMessage.emit(f"Emptied Trash ({count} items permanently removed).")
        self.refresh()

    def refresh(self) -> None:
        self._place_buttons.clear()
        while self._places_layout.count():
            item = self._places_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
            elif item.layout():
                sub = item.layout()
                while sub.count():
                    si = sub.takeAt(0)
                    if si.widget():
                        si.widget().deleteLater()

        # 1. Places
        self._add_section_header("PLACES")
        for p in get_xdg_user_places():
            kind = "drive" if p.path == "/" else "folder"
            self._places_layout.addWidget(self._make_place_btn(p, kind))

        # 2. Virtual Library
        self._add_section_header("LIBRARY")
        try:
            trash_count = count_trash_items()
        except Exception:
            trash_count = 0
        for vp in get_virtual_places():
            if vp.path == "trash://":
                kind = "trash-full" if trash_count > 0 else "trash"
                badge = str(trash_count) if trash_count > 0 else ""
            elif vp.path == "starred://":
                kind, badge = "star", ""
            else:
                kind, badge = "recent", ""
            self._places_layout.addWidget(self._make_place_btn(vp, kind, badge))

        # 3. Bookmarks
        add_bm = QToolButton()
        add_bm.setObjectName("GhostButton")
        add_bm.setFixedSize(22, 22)
        add_bm.setText("+")
        add_bm.setToolTip("Bookmark current folder (Ctrl+D)")
        add_bm.clicked.connect(lambda: self.add_bookmark(self._current_location))
        self._add_section_header("BOOKMARKS", add_bm)
        bms = self._bookmarks.list()
        if not bms:
            empty_lbl = QLabel("No bookmarks yet")
            empty_lbl.setObjectName("MutedLabel")
            self._places_layout.addWidget(empty_lbl)
        else:
            for bm in bms:
                self._places_layout.addWidget(self._make_place_btn(bm, "folder-bookmark"))

        # 4. Devices & Mounts
        ref_btn = QToolButton()
        ref_btn.setObjectName("GhostButton")
        ref_btn.setFixedSize(22, 22)
        ref_btn.setText("↻")
        ref_btn.setToolTip("Refresh drives")
        ref_btn.clicked.connect(self.refresh)
        self._add_section_header("DEVICES & DRIVES", ref_btn)
        for dev in list_mounted_devices():
            self._places_layout.addWidget(self._make_device_card(dev))

        # 5. Network & Cloud Storage Providers (FTP / SFTP / SMB / rclone)
        conn_btn = QToolButton()
        conn_btn.setObjectName("GhostButton")
        conn_btn.setFixedSize(22, 22)
        conn_btn.setText("+")
        conn_btn.setToolTip("Connect to FTP / SFTP / SMB / Cloud Server (Ctrl+K)")
        conn_btn.clicked.connect(self.connectServerRequested)
        self._add_section_header("NETWORK & CLOUD", conn_btn)
        btn_srv = QPushButton("Connect to Server...")
        btn_srv.setObjectName("SidebarItem")
        btn_srv.setIcon(get_vector_icon("drive", 14))
        btn_srv.setIconSize(QSize(14, 14))
        btn_srv.setFixedHeight(26)
        btn_srv.clicked.connect(self.connectServerRequested)
        self._places_layout.addWidget(btn_srv)

        for rem in list_rclone_remotes():
            pe = PlaceEntry(label=f"Cloud: {rem}", path=f"cloud://{rem}/", icon_name="drive", category="virtual")
            self._places_layout.addWidget(self._make_place_btn(pe, "drive"))

        self._places_layout.addStretch(1)

    def add_bookmark(self, location: str) -> None:
        if location.startswith(("trash://", "recent://", "starred://", "search://")):
            return
        self._bookmarks.add(location)
        self.refresh()
        self.statusMessage.emit(f"Bookmarked: {location}")

    def _make_device_card(self, dev: MountDevice) -> QWidget:
        row_box = QWidget()
        lay = QVBoxLayout(row_box)
        lay.setContentsMargins(2, 1, 2, 2)
        lay.setSpacing(2)

        top = QHBoxLayout()
        top.setSpacing(4)
        if dev.is_mounted:
            btn_text = dev.label
            mnt_str = str(dev.mountpoint)
            is_active = "true" if mnt_str == self._current_location else "false"
            free_str = format_size(dev.free_bytes) if dev.total_bytes > 0 else ""
            tip = f"{dev.device} ({dev.fstype})\nMount: {mnt_str}" + (
                f"\n{free_str} free ({dev.usage_percent:.0f}% used)" if free_str else ""
            )
        else:
            sz_str = format_size(dev.total_bytes) if dev.total_bytes > 0 else dev.fstype
            btn_text = f"{dev.label} ({sz_str})"
            is_active = "false"
            tip = f"{dev.device} ({dev.fstype})\nSize: {sz_str}\nUnmounted — click to mount and open"

        btn = QPushButton(btn_text)
        btn.setObjectName("SidebarItem")
        btn.setProperty("activePlace", is_active)
        btn.setIcon(get_vector_icon("usb" if dev.is_removable else "drive", 14))
        btn.setIconSize(QSize(14, 14))
        btn.setFixedHeight(26)
        btn.setToolTip(tip)
        btn.clicked.connect(lambda _=False, d=dev: self._activate_device(d, target="current"))
        btn.setContextMenuPolicy(Qt.CustomContextMenu)
        btn.customContextMenuRequested.connect(lambda pos, d=dev, w=btn: self._device_menu(d, w, pos))
        if dev.is_mounted and str(dev.mountpoint):
            self._place_buttons.append((str(dev.mountpoint), btn))
        top.addWidget(btn, 1)

        if not dev.is_mounted:
            mnt_btn = QToolButton()
            mnt_btn.setObjectName("GhostButton")
            mnt_btn.setFixedSize(22, 22)
            mnt_btn.setText("▸")
            mnt_btn.setToolTip(f"Mount {dev.label}")
            mnt_btn.clicked.connect(lambda _=False, d=dev: self._activate_device(d, target="current"))
            top.addWidget(mnt_btn)
        elif str(dev.mountpoint) != "/":
            ej = QToolButton()
            ej.setObjectName("GhostButton")
            ej.setFixedSize(22, 22)
            ej.setText("⏏")
            ej.setToolTip(f"Safely unmount/eject {dev.label}")
            ej.clicked.connect(lambda _=False, d=dev: self._handle_eject(d))
            top.addWidget(ej)

        lay.addLayout(top)

        if dev.is_mounted and dev.total_bytes > 0:
            bar = QProgressBar()
            bar.setMaximum(100)
            bar.setValue(int(round(dev.usage_percent)))
            bar.setProperty("highUsage", "true" if dev.usage_percent >= 85.0 else "false")
            bar.setTextVisible(False)
            bar.setFixedHeight(4)
            lay.addWidget(bar)

        return row_box

    def _activate_device(self, dev: MountDevice, *, target: str = "current") -> None:
        if dev.is_mounted and str(dev.mountpoint):
            loc = str(dev.mountpoint)
        else:
            self.statusMessage.emit(f"Mounting {dev.label}...")
            ok, mnt_path, msg = mount_device(dev)
            self.statusMessage.emit(msg)
            if not ok or mnt_path is None:
                QMessageBox.warning(self, "Mount Drive Error", msg)
                return
            loc = str(mnt_path)
            QTimer.singleShot(50, self.refresh)

        if target == "new_tab":
            self.openInNewTabRequested.emit(loc)
        elif target == "other_pane":
            self.openInOtherPaneRequested.emit(loc)
        else:
            self.locationSelected.emit(loc)

    def _device_menu(self, dev: MountDevice, anchor: QWidget, pos: Any) -> None:
        menu = QMenu(self)
        open_lbl = "Open" if dev.is_mounted else "Mount && Open"
        menu.addAction(open_lbl, lambda: self._activate_device(dev, target="current"))
        menu.addAction("Open in New Tab", lambda: self._activate_device(dev, target="new_tab"))
        menu.addAction("Open in Other Pane", lambda: self._activate_device(dev, target="other_pane"))
        if dev.is_mounted and str(dev.mountpoint) != "/":
            menu.addSeparator()
            menu.addAction(
                "Unmount",
                lambda: self._handle_unmount(dev),
            )
            if dev.is_removable:
                menu.addAction("Safely Eject", lambda: self._handle_eject(dev))
        menu.exec_(anchor.mapToGlobal(pos))

    def _handle_unmount(self, dev: MountDevice) -> None:
        ok, msg = unmount_device(dev)
        self.statusMessage.emit(msg)
        if ok:
            self.refresh()

    def _handle_eject(self, dev: MountDevice) -> None:
        ok, msg = eject_device(dev) if dev.is_removable else unmount_device(dev)
        self.statusMessage.emit(msg)
        if ok:
            self.refresh()
