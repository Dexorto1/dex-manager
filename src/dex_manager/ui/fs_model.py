"""Directory table/list model and natural-sort filter proxy for Dex Manager."""

from __future__ import annotations

import html
from pathlib import Path
from typing import TYPE_CHECKING, Any, Optional

from PyQt5.QtCore import (
    QAbstractTableModel,
    QMimeData,
    QModelIndex,
    QSize,
    QSortFilterProxyModel,
    Qt,
    QUrl,
)

from ..core.bookmarks import StarredStore
from ..core.fs_ops import (
    FileEntry,
    format_size,
    format_timestamp,
    inspect_entry,
    natural_sort_key,
    rename_item,
    scan_directory,
)
from ..core.memory import trim_process_memory
from ..core.metadata import MetadataStore, guess_mime_type
from ..core.vfs import is_vfs_uri, resolve_gvfs_mount_path
from .icons import clear_thumbnail_cache, icon_for_path

if TYPE_CHECKING:
    from ..core.search import SearchResult
    from ..core.trash import TrashItem

COLUMNS = ("Name", "Size", "Type", "Date Modified", "Permissions", "Owner", "Emblems")
ROLE_ENTRY = Qt.UserRole + 1
ROLE_PATH = Qt.UserRole + 2
ROLE_IS_DIR = Qt.UserRole + 3
ROLE_SORT_VALUE = Qt.UserRole + 4
ROLE_TRASH_NAME = Qt.UserRole + 5


_natural_key = natural_sort_key


class DirectoryTableModel(QAbstractTableModel):
    """Unified model backing local directories, virtual locations, and search results."""

    def __init__(
        self,
        metadata_store: MetadataStore,
        starred_store: StarredStore,
        parent: Optional[Any] = None,
    ) -> None:
        super().__init__(parent)
        self._metadata = metadata_store
        self._starred = starred_store
        self._entries: list[FileEntry] = []
        self._trash_map: dict[Path, TrashItem] = {}
        self._mime_cache: dict[str, str] = {}
        self._sort_name_keys: dict[int, str] = {}
        self._location: str = str(Path.home())
        self._date_format: str = "%Y-%m-%d %H:%M"
        self._show_folder_item_count: bool = True
        self._show_thumbnails: bool = True
        self._icon_size: int = 18
        self._row_height_hint: Optional[int] = 26
        self._cached_row_size: Optional[QSize] = QSize(-1, 26)
        self._dir_count: int = 0
        self._file_count: int = 0
        self._is_search_mode: bool = False
        self._rename_callback: Optional[Any] = None
        self._drop_callback: Optional[Any] = None

    def _refresh_row_size_cache(self) -> None:
        self._cached_row_size = (
            QSize(-1, self._row_height_hint) if self._row_height_hint is not None else None
        )

    def _recompute_counts(self) -> None:
        dirs = sum(1 for e in self._entries if e.is_dir)
        self._dir_count = dirs
        self._file_count = len(self._entries) - dirs

    def entry_counts(self) -> tuple[int, int, int]:
        """Return (total, dir_count, file_count) in O(1) without copying entry lists."""
        return len(self._entries), self._dir_count, self._file_count

    def set_callbacks(self, *, on_rename: Any = None, on_drop: Any = None) -> None:
        self._rename_callback = on_rename
        self._drop_callback = on_drop

    def configure(
        self,
        *,
        date_format: str,
        show_folder_item_count: bool,
        show_thumbnails: bool,
        icon_size: int,
        row_height_hint: Optional[int] = None,
    ) -> None:
        self._date_format = date_format
        self._show_folder_item_count = show_folder_item_count
        self._show_thumbnails = show_thumbnails
        self._icon_size = icon_size
        self._row_height_hint = row_height_hint
        self._refresh_row_size_cache()

    def set_icon_zoom(self, icon_px: int, row_height_hint: Optional[int] = None) -> None:
        """Update rendered icon size & optional row height live without rescanning disk."""
        if self._icon_size == icon_px and self._row_height_hint == row_height_hint:
            return
        self._icon_size = icon_px
        self._row_height_hint = row_height_hint
        self._refresh_row_size_cache()
        if self._entries:
            self.dataChanged.emit(
                self.index(0, 0),
                self.index(len(self._entries) - 1, len(COLUMNS) - 1),
                [Qt.DecorationRole, Qt.SizeHintRole],
            )

    @property
    def location(self) -> str:
        return self._location

    @property
    def is_virtual(self) -> bool:
        return (
            self._location.startswith(("trash://", "recent://", "starred://"))
            or self._is_search_mode
            or is_vfs_uri(self._location)
        )

    @property
    def is_vfs_remote(self) -> bool:
        return is_vfs_uri(self._location)

    def entries(self) -> list[FileEntry]:
        return list(self._entries)

    def entry_at(self, row: int) -> Optional[FileEntry]:
        if 0 <= row < len(self._entries):
            return self._entries[row]
        return None

    def trash_item_for(self, path: Path) -> Optional[TrashItem]:
        return self._trash_map.get(path)

    def clear_entries(self) -> None:
        self.beginResetModel()
        self._entries.clear()
        self._trash_map.clear()
        self._mime_cache.clear()
        self._sort_name_keys.clear()
        self._dir_count = 0
        self._file_count = 0
        clear_thumbnail_cache()
        self.endResetModel()

    def load_location(self, location: str, *, show_hidden: bool = False) -> Optional[str]:
        """Populate model from local dir or virtual URI. Returns error message if failed."""
        had_many = len(self._entries) > 80
        self.beginResetModel()
        self._entries.clear()
        self._trash_map.clear()
        self._mime_cache.clear()
        self._sort_name_keys.clear()
        self._dir_count = 0
        self._file_count = 0
        clear_thumbnail_cache()
        self._is_search_mode = False
        self._location = location
        err: Optional[str] = None

        try:
            if location == "trash://":
                from ..core.trash import list_trash

                for titem in list_trash():
                    self._trash_map[titem.files_path] = titem
                    try:
                        self._entries.append(inspect_entry(titem.files_path, count_dir_items=False))
                    except OSError:
                        continue
            elif location == "recent://":
                from ..core.bookmarks import load_recent_files

                for rec in load_recent_files(limit=120):
                    try:
                        self._entries.append(inspect_entry(rec.path, count_dir_items=False))
                    except OSError:
                        continue
            elif location == "starred://":
                for p in self._starred.list_existing():
                    try:
                        self._entries.append(inspect_entry(p, count_dir_items=self._show_folder_item_count))
                    except OSError:
                        continue
            elif location.startswith(("ftp://", "ftps://")):
                from ..core.vfs import list_ftp_entries

                self._entries = list_ftp_entries(location, show_hidden=show_hidden)
            elif location.startswith("cloud://"):
                from ..core.vfs import list_cloud_entries

                self._entries = list_cloud_entries(location, show_hidden=show_hidden)
            elif is_vfs_uri(location):
                gvfs_local = resolve_gvfs_mount_path(location)
                if gvfs_local is not None and gvfs_local.is_dir():
                    self._entries = scan_directory(
                        gvfs_local,
                        show_hidden=show_hidden,
                        count_dir_items=self._show_folder_item_count,
                    )
                else:
                    err = f"Mount {location} via File -> Connect to Server..."
            else:
                dir_path = Path(location)
                self._entries = scan_directory(
                    dir_path,
                    show_hidden=show_hidden,
                    count_dir_items=self._show_folder_item_count,
                )
        except PermissionError:
            err = f"Permission denied: {location}"
        except Exception as exc:
            err = str(exc)

        self._recompute_counts()
        self.endResetModel()
        if had_many:
            trim_process_memory()
        return err

    def load_search_results(self, results: list[SearchResult], root_location: str) -> None:
        self.beginResetModel()
        self._entries.clear()
        self._trash_map.clear()
        self._mime_cache.clear()
        self._sort_name_keys.clear()
        self._is_search_mode = True
        self._location = f"search://{root_location}"
        for res in results:
            try:
                self._entries.append(inspect_entry(res.path, count_dir_items=False))
            except OSError:
                continue
        self._recompute_counts()
        self.endResetModel()

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:
        if parent.isValid():
            return 0
        return len(self._entries)

    def columnCount(self, parent: QModelIndex = QModelIndex()) -> int:
        if parent.isValid():
            return 0
        return len(COLUMNS)

    def headerData(
        self,
        section: int,
        orientation: Qt.Orientation,
        role: int = Qt.DisplayRole,
    ) -> Any:
        if orientation == Qt.Horizontal and role == Qt.DisplayRole:
            if 0 <= section < len(COLUMNS):
                return COLUMNS[section]
        return None

    def _mime_for(self, entry: FileEntry) -> str:
        if entry.is_dir:
            return "Folder"
        ext = entry.extension
        key = f".{ext}" if ext else entry.name
        cached = self._mime_cache.get(key)
        if cached is None:
            cached = guess_mime_type(entry.path, allow_subprocess=False)
            if len(self._mime_cache) > 48:
                self._mime_cache.clear()
            self._mime_cache[key] = cached
        return cached

    def data(self, index: QModelIndex, role: int = Qt.DisplayRole) -> Any:
        if not index.isValid():
            return None
        row, col = index.row(), index.column()
        if row < 0 or row >= len(self._entries):
            return None
        entry = self._entries[row]

        if role == ROLE_ENTRY:
            return entry
        if role == ROLE_PATH:
            return entry.target_str
        if role == ROLE_IS_DIR:
            return entry.is_dir
        if role == ROLE_TRASH_NAME:
            t = self._trash_map.get(entry.path)
            return t.trash_name if t else ""

        if role == Qt.SizeHintRole and self._cached_row_size is not None:
            return self._cached_row_size

        if role == Qt.DecorationRole and col == 0:
            if self._location == "trash://" and entry.path in self._trash_map:
                return icon_for_path(
                    entry.path,
                    is_dir=entry.is_dir,
                    is_symlink=entry.is_symlink,
                    is_executable=entry.is_executable,
                    size=self._icon_size,
                    use_thumbnail=False,
                )
            return icon_for_path(
                entry.path,
                is_dir=entry.is_dir,
                is_symlink=entry.is_symlink,
                is_executable=entry.is_executable,
                size=self._icon_size,
                use_thumbnail=self._show_thumbnails,
            )

        if role == Qt.EditRole and col == 0:
            return entry.name

        if role == Qt.ToolTipRole:
            if col != 0:
                return None
            target = entry.target_str
            if len(target) > 100:
                target = f"{target[:46]}…{target[-46:]}"
            parts = [target]
            if entry.is_symlink and entry.symlink_target:
                parts.append(f"Link: -> {entry.symlink_target}")
            if entry.is_dir:
                items_txt = f" ({entry.item_count} items)" if entry.item_count is not None else ""
                parts.append(f"Type: Folder{items_txt}")
            else:
                parts.append(f"Size: {format_size(entry.size)} ({entry.size:,} bytes)")
            if entry.mtime > 0:
                parts.append(f"Modified: {format_timestamp(entry.mtime, self._date_format)}")
            parts.append(f"Permissions: {entry.permissions_str} ({entry.permissions_octal})")
            note = self._metadata.get_note(entry.path)
            if note:
                parts.append(f"Note: {note}")
            tip = "\n".join(parts)
            if "<" in tip and ">" in tip:
                return html.escape(tip).replace("\n", "<br>")
            return tip

        if role == ROLE_SORT_VALUE:
            if col == 0:
                cached_key = self._sort_name_keys.get(row)
                if cached_key is None:
                    cached_key = _natural_key(entry.name)
                    self._sort_name_keys[row] = cached_key
                return cached_key
            if col == 1:
                return entry.item_count if (entry.is_dir and entry.item_count is not None) else entry.size
            if col == 2:
                return self._mime_for(entry).lower()
            if col == 3:
                return entry.mtime
            if col == 4:
                return entry.mode
            if col == 5:
                return entry.owner_name.lower()
            if col == 6:
                return ",".join(self._metadata.get_emblems(entry.path))

        if role == Qt.DisplayRole:
            if col == 0:
                prefix = "★ " if self._starred.is_starred(entry.path) else ""
                suffix = f" ({entry.path.parent})" if self._is_search_mode else ""
                return f"{prefix}{entry.name}{suffix}"
            if col == 1:
                if entry.is_dir:
                    if entry.item_count is not None:
                        return f"{entry.item_count} items"
                    return "—"
                return format_size(entry.size)
            if col == 2:
                if entry.is_symlink:
                    return "Symlink"
                return self._mime_for(entry)
            if col == 3:
                if self._location == "trash://" and entry.path in self._trash_map:
                    return self._trash_map[entry.path].deletion_date.replace("T", " ")
                return format_timestamp(entry.mtime, self._date_format)
            if col == 4:
                return f"{entry.permissions_str}"
            if col == 5:
                return f"{entry.owner_name}:{entry.group_name}"
            if col == 6:
                emblems = self._metadata.get_emblems(entry.path)
                if self._starred.is_starred(entry.path) and "favorite" not in emblems:
                    emblems = ["starred", *emblems]
                return ", ".join(e.capitalize() for e in emblems)

        return None

    def flags(self, index: QModelIndex) -> Qt.ItemFlags:
        base = super().flags(index)
        if not index.isValid():
            return base | Qt.ItemIsDropEnabled
        entry = self._entries[index.row()]
        flags = base | Qt.ItemIsDragEnabled
        if not self.is_virtual and index.column() == 0:
            flags |= Qt.ItemIsEditable
        if entry.is_dir and not self.is_virtual:
            flags |= Qt.ItemIsDropEnabled
        return flags

    def setData(self, index: QModelIndex, value: Any, role: int = Qt.EditRole) -> bool:
        if role != Qt.EditRole or not index.isValid() or index.column() != 0 or self.is_virtual:
            return False
        new_name = str(value).strip()
        entry = self._entries[index.row()]
        if not new_name or new_name == entry.name:
            return False
        try:
            new_path = rename_item(entry.path, new_name)
            if self._rename_callback:
                self._rename_callback(entry.path, new_path)
            self._entries[index.row()] = inspect_entry(
                new_path,
                count_dir_items=self._show_folder_item_count,
            )
            self._sort_name_keys.pop(index.row(), None)
            self.dataChanged.emit(index, self.index(index.row(), len(COLUMNS) - 1))
            return True
        except Exception:
            return False

    def supportedDropActions(self) -> Qt.DropActions:
        return Qt.CopyAction | Qt.MoveAction | Qt.LinkAction

    def mimeTypes(self) -> list[str]:
        return ["text/uri-list"]

    def mimeData(self, indexes: list[QModelIndex]) -> QMimeData:
        mime = QMimeData()
        seen: set[int] = set()
        urls: list[QUrl] = []
        for idx in indexes:
            if idx.isValid() and idx.row() not in seen:
                seen.add(idx.row())
                entry = self._entries[idx.row()]
                urls.append(QUrl.fromLocalFile(str(entry.path)))
        mime.setUrls(urls)
        return mime

    def dropMimeData(
        self,
        data: QMimeData,
        action: Qt.DropAction,
        row: int,
        column: int,
        parent: QModelIndex,
    ) -> bool:
        if self.is_virtual or not data.hasUrls() or self._drop_callback is None:
            return False
        dest_dir = Path(self._location)
        if parent.isValid():
            target_entry = self._entries[parent.row()]
            if target_entry.is_dir:
                dest_dir = target_entry.path
        sources = [Path(u.toLocalFile()) for u in data.urls() if u.isLocalFile()]
        if not sources:
            return False
        self._drop_callback(sources, dest_dir, action)
        return True


class DirectorySortFilterProxy(QSortFilterProxyModel):
    """Natural sorting (folders-first option) and instant filename filter."""

    def __init__(self, parent: Optional[Any] = None) -> None:
        super().__init__(parent)
        self.folders_first: bool = True
        self._quick_filter: str = ""

    def set_quick_filter(self, text: str) -> None:
        self._quick_filter = text.strip().lower()
        self.invalidateFilter()

    def filterAcceptsRow(self, source_row: int, source_parent: QModelIndex) -> bool:
        if not self._quick_filter:
            return True
        idx = self.sourceModel().index(source_row, 0, source_parent)
        entry = idx.data(ROLE_ENTRY)
        if entry is None:
            return True
        return self._quick_filter in entry.name.lower()

    def lessThan(self, left: QModelIndex, right: QModelIndex) -> bool:
        left_is_dir = bool(left.data(ROLE_IS_DIR))
        right_is_dir = bool(right.data(ROLE_IS_DIR))
        if self.folders_first and left_is_dir != right_is_dir:
            # Always keep directories grouped above files regardless of sort order
            order = self.sortOrder()
            return left_is_dir if order == Qt.AscendingOrder else not left_is_dir

        lval = left.data(ROLE_SORT_VALUE)
        rval = right.data(ROLE_SORT_VALUE)
        if lval is None or rval is None:
            return super().lessThan(left, right)
        try:
            return lval < rval
        except TypeError:
            return str(lval) < str(rval)
