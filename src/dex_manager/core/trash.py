"""FreeDesktop.org Trash specification implementation (trash://)."""

from __future__ import annotations

import os
import shutil
import urllib.parse
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Optional

from .fs_ops import resolve_unique_name


@dataclass(frozen=True, slots=True)
class TrashItem:
    trash_name: str
    original_path: Path
    deletion_date: str
    files_path: Path
    info_path: Path
    is_dir: bool
    size: int


def get_default_trash_dir() -> Path:
    data_home = Path(os.environ.get("XDG_DATA_HOME") or (Path.home() / ".local" / "share"))
    trash_dir = data_home / "Trash"
    (trash_dir / "files").mkdir(parents=True, exist_ok=True)
    (trash_dir / "info").mkdir(parents=True, exist_ok=True)
    return trash_dir


def _ensure_trash_dirs(trash_root: Optional[Path] = None) -> tuple[Path, Path]:
    root = trash_root or get_default_trash_dir()
    files_dir = root / "files"
    info_dir = root / "info"
    files_dir.mkdir(parents=True, exist_ok=True)
    info_dir.mkdir(parents=True, exist_ok=True)
    return files_dir, info_dir


def _unique_trash_name(base_name: str, files_dir: Path, info_dir: Path) -> str:
    candidate = base_name
    stem = Path(base_name).stem if "." in base_name and not base_name.startswith(".") else base_name
    suffix = Path(base_name).suffix if "." in base_name and not base_name.startswith(".") else ""
    counter = 1
    while (files_dir / candidate).exists() or (files_dir / candidate).is_symlink() or (
        info_dir / f"{candidate}.trashinfo"
    ).exists():
        counter += 1
        candidate = f"{stem}.{counter}{suffix}"
    return candidate


def trash_item(path: Path, trash_root: Optional[Path] = None) -> TrashItem:
    """Move a file or directory to FreeDesktop Trash and write .trashinfo."""
    src = Path(path).absolute()
    if not src.exists() and not src.is_symlink():
        raise FileNotFoundError(f"Cannot trash missing path: {src}")

    files_dir, info_dir = _ensure_trash_dirs(trash_root)
    trash_name = _unique_trash_name(src.name, files_dir, info_dir)
    dst_file = files_dir / trash_name
    info_file = info_dir / f"{trash_name}.trashinfo"
    deletion_date = datetime.now().strftime("%Y-%m-%dT%H:%M:%S")

    encoded_path = urllib.parse.quote(str(src), safe="/")
    info_content = f"[Trash Info]\nPath={encoded_path}\nDeletionDate={deletion_date}\n"
    info_file.write_text(info_content, encoding="utf-8")

    try:
        shutil.move(str(src), str(dst_file))
    except Exception:
        info_file.unlink(missing_ok=True)
        raise

    is_dir = dst_file.is_dir() and not dst_file.is_symlink()
    size = 0 if is_dir else dst_file.lstat().st_size
    return TrashItem(
        trash_name=trash_name,
        original_path=src,
        deletion_date=deletion_date,
        files_path=dst_file,
        info_path=info_file,
        is_dir=is_dir,
        size=size,
    )


def count_trash_items(trash_root: Optional[Path] = None) -> int:
    """Count Trash items in O(N) scandir without reading or parsing .trashinfo files."""
    if trash_root is not None:
        root = trash_root
    else:
        data_home = Path(os.environ.get("XDG_DATA_HOME") or (Path.home() / ".local" / "share"))
        root = data_home / "Trash"
    files_dir = root / "files"
    info_dir = root / "info"
    if not info_dir.is_dir() or not files_dir.is_dir():
        return 0
    count = 0
    try:
        with os.scandir(info_dir) as it:
            for dirent in it:
                name = dirent.name
                if not name.endswith(".trashinfo"):
                    continue
                target = files_dir / name[: -len(".trashinfo")]
                if target.exists() or target.is_symlink():
                    count += 1
    except OSError:
        return 0
    return count


def list_trash(trash_root: Optional[Path] = None) -> list[TrashItem]:
    """List all entries currently inside Trash."""
    files_dir, info_dir = _ensure_trash_dirs(trash_root)
    items: list[TrashItem] = []

    for info_file in sorted(info_dir.glob("*.trashinfo")):
        trash_name = info_file.name[: -len(".trashinfo")]
        files_path = files_dir / trash_name
        if not files_path.exists() and not files_path.is_symlink():
            continue

        orig_path = Path.home() / trash_name
        del_date = ""
        try:
            for line in info_file.read_text(encoding="utf-8", errors="replace").splitlines():
                if line.startswith("Path="):
                    orig_path = Path(urllib.parse.unquote(line[5:].strip()))
                elif line.startswith("DeletionDate="):
                    del_date = line[13:].strip()
        except OSError:
            pass

        is_dir = files_path.is_dir() and not files_path.is_symlink()
        try:
            size = 0 if is_dir else files_path.lstat().st_size
        except OSError:
            size = 0

        items.append(
            TrashItem(
                trash_name=trash_name,
                original_path=orig_path,
                deletion_date=del_date,
                files_path=files_path,
                info_path=info_file,
                is_dir=is_dir,
                size=size,
            )
        )
    return items


def restore_trash_item(
    trash_name: str,
    trash_root: Optional[Path] = None,
    *,
    overwrite: bool = False,
) -> Path:
    """Restore an entry from Trash back to its original path."""
    files_dir, info_dir = _ensure_trash_dirs(trash_root)
    files_path = files_dir / trash_name
    info_path = info_dir / f"{trash_name}.trashinfo"
    if not files_path.exists() and not files_path.is_symlink():
        raise FileNotFoundError(f"Trash item not found: {trash_name}")

    target_path: Optional[Path] = None
    if info_path.is_file():
        for line in info_path.read_text(encoding="utf-8", errors="replace").splitlines():
            if line.startswith("Path="):
                target_path = Path(urllib.parse.unquote(line[5:].strip()))
                break
    if target_path is None:
        target_path = Path.home() / trash_name

    target_path.parent.mkdir(parents=True, exist_ok=True)
    if target_path.exists() or target_path.is_symlink():
        if overwrite:
            if target_path.is_dir() and not target_path.is_symlink():
                shutil.rmtree(target_path)
            else:
                target_path.unlink()
        else:
            target_path = resolve_unique_name(target_path)

    shutil.move(str(files_path), str(target_path))
    info_path.unlink(missing_ok=True)
    return target_path


def delete_trash_item(trash_name: str, trash_root: Optional[Path] = None) -> None:
    files_dir, info_dir = _ensure_trash_dirs(trash_root)
    files_path = files_dir / trash_name
    info_path = info_dir / f"{trash_name}.trashinfo"
    if files_path.is_dir() and not files_path.is_symlink():
        shutil.rmtree(files_path)
    elif files_path.exists() or files_path.is_symlink():
        files_path.unlink()
    info_path.unlink(missing_ok=True)


def empty_trash(trash_root: Optional[Path] = None) -> int:
    """Permanently delete every item inside Trash. Returns number of entries removed."""
    items = list_trash(trash_root)
    for item in items:
        delete_trash_item(item.trash_name, trash_root)
    # Clean any orphaned files/info left behind
    files_dir, info_dir = _ensure_trash_dirs(trash_root)
    for leftover in list(files_dir.iterdir()):
        if leftover.is_dir() and not leftover.is_symlink():
            shutil.rmtree(leftover)
        else:
            leftover.unlink(missing_ok=True)
    for info_left in list(info_dir.glob("*.trashinfo")):
        info_left.unlink(missing_ok=True)
    return len(items)
