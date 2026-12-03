"""XDG User Places, Bookmarks, Starred/Pinned files, and Recent files."""

from __future__ import annotations

import json
import os
import pwd
import urllib.parse
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from .config import get_config_dir, get_data_dir


@dataclass(frozen=True, slots=True)
class PlaceEntry:
    label: str
    path: str
    icon_name: str
    category: str  # "place" | "virtual" | "bookmark"


@dataclass(frozen=True, slots=True)
class RecentEntry:
    path: Path
    name: str
    mime_type: str
    modified: str


def _real_home() -> Path:
    try:
        pw = pwd.getpwuid(os.getuid()).pw_dir
        p = Path(pw)
        if p.is_dir():
            return p
    except Exception:
        pass
    return Path.home()


def get_xdg_user_places() -> list[PlaceEntry]:
    """Return standard Linux user directories (respecting ~/.config/user-dirs.dirs)."""
    home = _real_home()
    defaults = [
        ("Home", str(home), "user-home"),
        ("Desktop", str(home / "Desktop"), "user-desktop"),
        ("Documents", str(home / "Documents"), "folder-documents"),
        ("Downloads", str(home / "Downloads"), "folder-download"),
        ("Music", str(home / "Music"), "folder-music"),
        ("Pictures", str(home / "Pictures"), "folder-pictures"),
        ("Videos", str(home / "Videos"), "folder-videos"),
    ]
    user_dirs_map: dict[str, str] = {}
    for cfg_base in (
        Path(os.environ.get("XDG_CONFIG_HOME") or (Path.home() / ".config")),
        home / ".config",
    ):
        udd = cfg_base / "user-dirs.dirs"
        try:
            if udd.is_file():
                for line in udd.read_text(encoding="utf-8", errors="ignore").splitlines():
                    line = line.strip()
                    if not line or line.startswith("#") or "=" not in line:
                        continue
                    k, v = line.split("=", 1)
                    v = v.strip().strip('"').replace("$HOME", str(home))
                    user_dirs_map[k.strip()] = v
                break
        except OSError:
            continue

    key_map = {
        "Desktop": "XDG_DESKTOP_DIR",
        "Documents": "XDG_DOCUMENTS_DIR",
        "Downloads": "XDG_DOWNLOAD_DIR",
        "Music": "XDG_MUSIC_DIR",
        "Pictures": "XDG_PICTURES_DIR",
        "Videos": "XDG_VIDEOS_DIR",
    }

    places: list[PlaceEntry] = []
    for label, fallback_dir, icon in defaults:
        resolved = user_dirs_map.get(key_map.get(label, ""), fallback_dir)
        if label == "Home" or Path(resolved).exists():
            places.append(PlaceEntry(label=label, path=resolved, icon_name=icon, category="place"))

    places.append(PlaceEntry(label="File System", path="/", icon_name="drive-harddisk", category="place"))
    return places


def get_virtual_places() -> list[PlaceEntry]:
    return [
        PlaceEntry(label="Recent Files", path="recent://", icon_name="document-open-recent", category="virtual"),
        PlaceEntry(label="Starred", path="starred://", icon_name="starred", category="virtual"),
        PlaceEntry(label="Trash", path="trash://", icon_name="user-trash", category="virtual"),
    ]


class BookmarkStore:
    """Manages user bookmarks (persisted to dex-manager and compatible with GTK-3.0)."""

    def __init__(self, file_path: Optional[Path] = None) -> None:
        self._path = file_path or (get_config_dir() / "bookmarks.json")
        self._bookmarks: list[PlaceEntry] = []
        self.load()

    def load(self) -> None:
        if self._path.is_file():
            try:
                raw = json.loads(self._path.read_text(encoding="utf-8"))
                self._bookmarks = [
                    PlaceEntry(
                        label=item["label"],
                        path=item["path"],
                        icon_name=item.get("icon_name", "folder-bookmark"),
                        category="bookmark",
                    )
                    for item in raw
                    if isinstance(item, dict) and "path" in item
                ]
                return
            except Exception:
                pass

        # Seed from GTK-3.0 bookmarks if available
        self._bookmarks = self._read_gtk3_bookmarks()

    @staticmethod
    def _read_gtk3_bookmarks() -> list[PlaceEntry]:
        home = _real_home()
        candidates = [
            Path(os.environ.get("XDG_CONFIG_HOME") or (Path.home() / ".config")) / "gtk-3.0" / "bookmarks",
            home / ".config" / "gtk-3.0" / "bookmarks",
        ]
        entries: list[PlaceEntry] = []
        seen: set[str] = set()
        for cand in candidates:
            try:
                if not cand.is_file():
                    continue
                for line in cand.read_text(encoding="utf-8", errors="ignore").splitlines():
                    line = line.strip()
                    if not line:
                        continue
                    parts = line.split(" ", 1)
                    uri = parts[0]
                    if uri.startswith("file://"):
                        path_str = urllib.parse.unquote(uri[7:])
                    else:
                        path_str = uri
                    if path_str in seen:
                        continue
                    seen.add(path_str)
                    label = parts[1].strip() if len(parts) > 1 and parts[1].strip() else (Path(path_str).name or path_str)
                    entries.append(
                        PlaceEntry(
                            label=label,
                            path=path_str,
                            icon_name="folder-bookmark",
                            category="bookmark",
                        )
                    )
            except OSError:
                continue
        return entries

    def save(self) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        data = [{"label": b.label, "path": b.path, "icon_name": b.icon_name} for b in self._bookmarks]
        self._path.write_text(json.dumps(data, indent=2), encoding="utf-8")

    def list(self) -> list[PlaceEntry]:
        return list(self._bookmarks)

    def add(self, path: str, label: Optional[str] = None) -> PlaceEntry:
        norm = str(Path(path).resolve()) if not path.startswith(("sftp://", "smb://", "ftp://", "ssh://")) else path
        for existing in self._bookmarks:
            if existing.path == norm:
                return existing
        lbl = label or (Path(norm).name or norm)
        entry = PlaceEntry(label=lbl, path=norm, icon_name="folder-bookmark", category="bookmark")
        self._bookmarks.append(entry)
        self.save()
        return entry

    def remove(self, path: str) -> bool:
        before = len(self._bookmarks)
        self._bookmarks = [b for b in self._bookmarks if b.path != path]
        if len(self._bookmarks) != before:
            self.save()
            return True
        return False

    def rename(self, path: str, new_label: str) -> bool:
        updated = False
        new_list: list[PlaceEntry] = []
        for b in self._bookmarks:
            if b.path == path:
                new_list.append(PlaceEntry(label=new_label, path=b.path, icon_name=b.icon_name, category="bookmark"))
                updated = True
            else:
                new_list.append(b)
        if updated:
            self._bookmarks = new_list
            self.save()
        return updated


class StarredStore:
    """Stores Nemo-style starred/pinned files and folders."""

    def __init__(self, file_path: Optional[Path] = None) -> None:
        self._path = file_path or (get_data_dir() / "starred.json")
        self._items: list[str] = []
        self.load()

    def load(self) -> None:
        if self._path.is_file():
            try:
                raw = json.loads(self._path.read_text(encoding="utf-8"))
                if isinstance(raw, list):
                    self._items = [str(x) for x in raw]
            except Exception:
                self._items = []

    def save(self) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._path.write_text(json.dumps(self._items, indent=2), encoding="utf-8")

    def is_starred(self, path: Path | str) -> bool:
        return str(Path(path)) in self._items

    def toggle(self, path: Path | str) -> bool:
        key = str(Path(path))
        if key in self._items:
            self._items.remove(key)
            self.save()
            return False
        self._items.append(key)
        self.save()
        return True

    def list_existing(self) -> list[Path]:
        return [Path(p) for p in self._items if Path(p).exists() or Path(p).is_symlink()]


def load_recent_files(limit: int = 80) -> list[RecentEntry]:
    """Read FreeDesktop recently-used.xbel entries."""
    import xml.etree.ElementTree as ET

    home = _real_home()
    candidates = [
        Path(os.environ.get("XDG_DATA_HOME") or (Path.home() / ".local" / "share")) / "recently-used.xbel",
        home / ".local" / "share" / "recently-used.xbel",
    ]
    results: list[RecentEntry] = []
    seen: set[Path] = set()
    for xbel in candidates:
        try:
            if not xbel.is_file():
                continue
            tree = ET.parse(xbel)
            for bm in tree.findall(".//bookmark"):
                href = bm.attrib.get("href", "")
                if not href.startswith("file://"):
                    continue
                fpath = Path(urllib.parse.unquote(href[7:]))
                if fpath in seen or not fpath.exists():
                    continue
                seen.add(fpath)
                mime_el = bm.find(".//{http://www.freedesktop.org/standards/shared-mime-info}mime-type")
                mime_type = mime_el.attrib.get("type", "") if mime_el is not None else ""
                results.append(
                    RecentEntry(
                        path=fpath,
                        name=fpath.name,
                        mime_type=mime_type,
                        modified=bm.attrib.get("modified", ""),
                    )
                )
        except Exception:
            continue

    results.sort(key=lambda r: r.modified, reverse=True)
    return results[:limit]
