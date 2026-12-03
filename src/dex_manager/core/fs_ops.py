"""Core filesystem operations, permissions, stats, and conflict handling."""

from __future__ import annotations

import grp
import os
import pwd
import re
import shutil
import stat
import threading
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Callable, Iterable, Literal, Optional

ConflictResolution = Literal["overwrite", "skip", "rename", "overwrite_older", "cancel"]
ConflictResolver = Callable[[Path, Path], ConflictResolution]
ProgressCallback = Callable[[int, int, str], None]


@dataclass(frozen=True, slots=True)
class FileEntry:
    """Snapshot metadata for a directory entry."""

    path: Path
    name: str
    is_dir: bool
    is_symlink: bool
    is_hidden: bool
    is_executable: bool
    size: int
    mtime: float
    ctime: float
    atime: float
    mode: int
    uid: int
    gid: int
    symlink_target: Optional[str] = None
    item_count: Optional[int] = None
    uri: Optional[str] = None

    @property
    def target_str(self) -> str:
        """Canonical string path or VFS URI preserving protocol double slashes."""
        return self.uri if self.uri else str(self.path)

    @property
    def extension(self) -> str:
        if self.is_dir:
            return ""
        return self.path.suffix.lstrip(".").lower()

    @property
    def owner_name(self) -> str:
        try:
            return pwd.getpwuid(self.uid).pw_name
        except KeyError:
            return str(self.uid)

    @property
    def group_name(self) -> str:
        try:
            return grp.getgrgid(self.gid).gr_name
        except KeyError:
            return str(self.gid)

    @property
    def permissions_str(self) -> str:
        return format_permissions(self.mode)

    @property
    def permissions_octal(self) -> str:
        return format(stat.S_IMODE(self.mode), "04o")


def format_size(num_bytes: int) -> str:
    """Format byte size using human-readable IEC units."""
    if num_bytes < 0:
        return "0 B"
    if num_bytes < 1024:
        return f"{num_bytes} B"
    value = float(num_bytes)
    for unit in ("KiB", "MiB", "GiB", "TiB", "PiB"):
        value /= 1024.0
        if value < 1024.0:
            return f"{value:.1f} {unit}" if value < 100 else f"{value:.0f} {unit}"
    return f"{value:.1f} EiB"


def format_permissions(mode: int) -> str:
    """Return classic rwxr-xr-x string for a POSIX st_mode."""
    return stat.filemode(mode)


def format_timestamp(ts: float, date_format: str = "%Y-%m-%d %H:%M") -> str:
    try:
        return datetime.fromtimestamp(ts).strftime(date_format)
    except Exception:
        return ""


def inspect_entry(path: Path, count_dir_items: bool = False) -> FileEntry:
    """Gather stat metadata safely, preserving broken symlinks."""
    st_link = path.lstat()
    is_sym = stat.S_ISLNK(st_link.st_mode)
    target: Optional[str] = None
    st_eff = st_link
    if is_sym:
        try:
            target = os.readlink(path)
        except OSError:
            target = None
        try:
            st_eff = path.stat()
        except OSError:
            st_eff = st_link

    is_dir = stat.S_ISDIR(st_eff.st_mode)
    is_exec = (not is_dir) and bool(st_eff.st_mode & (stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH))
    item_count: Optional[int] = None
    if is_dir and count_dir_items:
        try:
            with os.scandir(path) as it:
                item_count = sum(1 for _ in it)
        except OSError:
            item_count = None

    return FileEntry(
        path=path,
        name=path.name or str(path),
        is_dir=is_dir,
        is_symlink=is_sym,
        is_hidden=path.name.startswith("."),
        is_executable=is_exec,
        size=0 if is_dir else st_eff.st_size,
        mtime=st_eff.st_mtime,
        ctime=st_eff.st_ctime,
        atime=st_eff.st_atime,
        mode=st_eff.st_mode,
        uid=st_eff.st_uid,
        gid=st_eff.st_gid,
        symlink_target=target,
        item_count=item_count,
    )


def scan_directory(
    directory: Path,
    *,
    show_hidden: bool = False,
    count_dir_items: bool = False,
) -> list[FileEntry]:
    """Scan a directory via os.scandir reusing dentry stat info cleanly."""
    entries: list[FileEntry] = []
    with os.scandir(directory) as it:
        for dirent in it:
            name = dirent.name
            if not show_hidden and name.startswith("."):
                continue
            try:
                st_link = dirent.stat(follow_symlinks=False)
                is_sym = stat.S_ISLNK(st_link.st_mode)
                target: Optional[str] = None
                st_eff = st_link
                p = Path(dirent.path)
                if is_sym:
                    try:
                        target = os.readlink(dirent.path)
                    except OSError:
                        target = None
                    try:
                        st_eff = dirent.stat(follow_symlinks=True)
                    except OSError:
                        st_eff = st_link
                is_dir = stat.S_ISDIR(st_eff.st_mode)
                is_exec = (not is_dir) and bool(st_eff.st_mode & (stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH))
                item_count: Optional[int] = None
                if is_dir and count_dir_items:
                    try:
                        with os.scandir(dirent.path) as sub_it:
                            item_count = sum(1 for _ in sub_it)
                    except OSError:
                        item_count = None
                entries.append(
                    FileEntry(
                        path=p,
                        name=name or dirent.path,
                        is_dir=is_dir,
                        is_symlink=is_sym,
                        is_hidden=name.startswith("."),
                        is_executable=is_exec,
                        size=0 if is_dir else st_eff.st_size,
                        mtime=st_eff.st_mtime,
                        ctime=st_eff.st_ctime,
                        atime=st_eff.st_atime,
                        mode=st_eff.st_mode,
                        uid=st_eff.st_uid,
                        gid=st_eff.st_gid,
                        symlink_target=target,
                        item_count=item_count,
                    )
                )
            except OSError:
                continue
    return entries


def compute_recursive_stats(
    paths: Iterable[Path],
    cancel_event: Optional[threading.Event] = None,
) -> tuple[int, int, int]:
    """Return (total_bytes, file_count, dir_count) recursively for given paths."""
    total_bytes = 0
    file_count = 0
    dir_count = 0
    for p in paths:
        if cancel_event and cancel_event.is_set():
            break
        try:
            st = p.lstat()
        except OSError:
            continue
        if stat.S_ISLNK(st.st_mode) or not stat.S_ISDIR(st.st_mode):
            file_count += 1
            total_bytes += st.st_size
            continue
        dir_count += 1
        for root, dirs, files in os.walk(p, followlinks=False):
            if cancel_event and cancel_event.is_set():
                break
            dir_count += len(dirs)
            for fname in files:
                fpath = Path(root) / fname
                try:
                    fst = fpath.lstat()
                    file_count += 1
                    total_bytes += fst.st_size
                except OSError:
                    continue
    return total_bytes, file_count, dir_count


def resolve_unique_name(dest: Path) -> Path:
    """Return a non-colliding sibling path such as 'name (copy).ext'."""
    if not dest.exists() and not dest.is_symlink():
        return dest
    parent = dest.parent
    if dest.is_dir():
        stem = dest.name
        suffix = ""
    else:
        stem = dest.stem
        suffix = dest.suffix

    candidate = parent / f"{stem} (copy){suffix}"
    if not candidate.exists() and not candidate.is_symlink():
        return candidate

    index = 2
    while True:
        candidate = parent / f"{stem} (copy {index}){suffix}"
        if not candidate.exists() and not candidate.is_symlink():
            return candidate
        index += 1


def _wait_if_paused(
    pause_event: Optional[threading.Event],
    cancel_event: Optional[threading.Event],
) -> bool:
    """Wait while pause_event is set. Return True if cancelled."""
    while pause_event and pause_event.is_set():
        if cancel_event and cancel_event.is_set():
            return True
        threading.Event().wait(0.05)
    return bool(cancel_event and cancel_event.is_set())


def _copy_single_file_chunked(
    src: Path,
    dst: Path,
    done_ref: list[int],
    total_bytes: int,
    on_progress: Optional[ProgressCallback] = None,
    pause_event: Optional[threading.Event] = None,
    cancel_event: Optional[threading.Event] = None,
) -> None:
    if src.is_symlink():
        target = os.readlink(src)
        if dst.exists() or dst.is_symlink():
            dst.unlink()
        os.symlink(target, dst)
        return

    chunk_size = 1024 * 1024
    with src.open("rb") as rfp, dst.open("wb") as wfp:
        while True:
            if _wait_if_paused(pause_event, cancel_event):
                raise InterruptedError("Operation cancelled")
            buf = rfp.read(chunk_size)
            if not buf:
                break
            wfp.write(buf)
            done_ref[0] += len(buf)
            if on_progress:
                on_progress(done_ref[0], total_bytes, src.name)
    shutil.copystat(src, dst, follow_symlinks=False)


def copy_items(
    sources: Iterable[Path],
    dest_dir: Path,
    *,
    conflict_resolver: Optional[ConflictResolver] = None,
    on_progress: Optional[ProgressCallback] = None,
    pause_event: Optional[threading.Event] = None,
    cancel_event: Optional[threading.Event] = None,
) -> list[tuple[Path, Path]]:
    """Copy files and directories into dest_dir. Returns [(src, created_dst), ...]."""
    src_list = [Path(s) for s in sources]
    total_bytes, _, _ = compute_recursive_stats(src_list, cancel_event=cancel_event)
    done_ref = [0]
    created: list[tuple[Path, Path]] = []

    dest_res = dest_dir.resolve()
    for src in src_list:
        if _wait_if_paused(pause_event, cancel_event):
            raise InterruptedError("Operation cancelled")
        src_res = src.resolve()
        if src.is_dir() and not src.is_symlink() and (dest_res == src_res or src_res in dest_res.parents):
            raise ValueError(f"Cannot copy folder '{src.name}' into itself or a subfolder.")
        dst = dest_dir / src.name
        if dst.resolve() == src_res:
            dst = resolve_unique_name(dst)
        elif dst.exists() or dst.is_symlink():
            decision: ConflictResolution = (
                conflict_resolver(src, dst) if conflict_resolver else "rename"
            )
            if decision == "cancel":
                raise InterruptedError("Operation cancelled")
            if decision == "skip":
                continue
            if decision == "overwrite_older":
                if src.stat().st_mtime <= dst.stat().st_mtime:
                    continue
            elif decision == "rename":
                dst = resolve_unique_name(dst)
            if decision in ("overwrite", "overwrite_older"):
                if dst.is_dir() and not dst.is_symlink():
                    shutil.rmtree(dst)
                elif dst.exists() or dst.is_symlink():
                    dst.unlink()

        if src.is_dir() and not src.is_symlink():
            _copy_dir_recursive(
                src,
                dst,
                done_ref,
                total_bytes,
                on_progress=on_progress,
                pause_event=pause_event,
                cancel_event=cancel_event,
            )
        else:
            _copy_single_file_chunked(
                src,
                dst,
                done_ref,
                total_bytes,
                on_progress=on_progress,
                pause_event=pause_event,
                cancel_event=cancel_event,
            )
        created.append((src, dst))

    return created


def _copy_dir_recursive(
    src_dir: Path,
    dst_dir: Path,
    done_ref: list[int],
    total_bytes: int,
    *,
    on_progress: Optional[ProgressCallback] = None,
    pause_event: Optional[threading.Event] = None,
    cancel_event: Optional[threading.Event] = None,
) -> None:
    dst_dir.mkdir(parents=True, exist_ok=True)
    for root, dirs, files in os.walk(src_dir, followlinks=False):
        if _wait_if_paused(pause_event, cancel_event):
            raise InterruptedError("Operation cancelled")
        rel = Path(root).relative_to(src_dir)
        target_root = dst_dir / rel
        target_root.mkdir(parents=True, exist_ok=True)
        for d in dirs:
            d_src = Path(root) / d
            d_dst = target_root / d
            if d_src.is_symlink():
                if d_dst.exists() or d_dst.is_symlink():
                    d_dst.unlink()
                os.symlink(os.readlink(d_src), d_dst)
            else:
                d_dst.mkdir(parents=True, exist_ok=True)
        for f in files:
            _copy_single_file_chunked(
                Path(root) / f,
                target_root / f,
                done_ref,
                total_bytes,
                on_progress=on_progress,
                pause_event=pause_event,
                cancel_event=cancel_event,
            )
    try:
        shutil.copystat(src_dir, dst_dir, follow_symlinks=False)
    except OSError:
        pass


def move_items(
    sources: Iterable[Path],
    dest_dir: Path,
    *,
    conflict_resolver: Optional[ConflictResolver] = None,
    on_progress: Optional[ProgressCallback] = None,
    pause_event: Optional[threading.Event] = None,
    cancel_event: Optional[threading.Event] = None,
) -> list[tuple[Path, Path]]:
    """Move files/dirs into dest_dir. Returns [(original_src, final_dst), ...]."""
    moved: list[tuple[Path, Path]] = []
    src_list = [Path(s) for s in sources]
    total_bytes, _, _ = compute_recursive_stats(src_list, cancel_event=cancel_event)
    done_ref = [0]

    dest_res = dest_dir.resolve()
    for src in src_list:
        if _wait_if_paused(pause_event, cancel_event):
            raise InterruptedError("Operation cancelled")
        src_res = src.resolve()
        if src.is_dir() and not src.is_symlink() and (dest_res == src_res or src_res in dest_res.parents):
            raise ValueError(f"Cannot move folder '{src.name}' into itself or a subfolder.")
        dst = dest_dir / src.name
        if dst.resolve() == src_res:
            continue
        if dst.exists() or dst.is_symlink():
            decision: ConflictResolution = (
                conflict_resolver(src, dst) if conflict_resolver else "rename"
            )
            if decision == "cancel":
                raise InterruptedError("Operation cancelled")
            if decision == "skip":
                continue
            if decision == "overwrite_older":
                if src.stat().st_mtime <= dst.stat().st_mtime:
                    continue
            if decision == "rename":
                dst = resolve_unique_name(dst)
            elif decision in ("overwrite", "overwrite_older"):
                if dst.is_dir() and not dst.is_symlink():
                    shutil.rmtree(dst)
                else:
                    dst.unlink()

        try:
            os.rename(src, dst)
            if on_progress:
                on_progress(total_bytes, total_bytes, src.name)
        except OSError:
            # Cross-device fallback
            if src.is_dir() and not src.is_symlink():
                _copy_dir_recursive(
                    src,
                    dst,
                    done_ref,
                    total_bytes,
                    on_progress=on_progress,
                    pause_event=pause_event,
                    cancel_event=cancel_event,
                )
                shutil.rmtree(src)
            else:
                _copy_single_file_chunked(
                    src,
                    dst,
                    done_ref,
                    total_bytes,
                    on_progress=on_progress,
                    pause_event=pause_event,
                    cancel_event=cancel_event,
                )
                src.unlink()
        moved.append((src, dst))

    return moved


def duplicate_items(sources: Iterable[Path]) -> list[tuple[Path, Path]]:
    """Create sibling duplicates ('name (copy).ext') for each item."""
    created: list[tuple[Path, Path]] = []
    for src in sources:
        src_p = Path(src)
        dst = resolve_unique_name(src_p)
        if src_p.is_dir() and not src_p.is_symlink():
            shutil.copytree(src_p, dst, symlinks=True)
        elif src_p.is_symlink():
            os.symlink(os.readlink(src_p), dst)
        else:
            shutil.copy2(src_p, dst)
        created.append((src_p, dst))
    return created


def create_directory(parent: Path, name: str) -> Path:
    target = parent / name
    target.mkdir(parents=False, exist_ok=False)
    return target


def create_empty_file(parent: Path, name: str, initial_content: str = "") -> Path:
    target = parent / name
    if target.exists() or target.is_symlink():
        raise FileExistsError(f"Target already exists: {target}")
    target.write_text(initial_content, encoding="utf-8")
    return target


def create_symlink(target: Path, link_path: Path) -> Path:
    final_link = resolve_unique_name(link_path)
    os.symlink(target, final_link)
    return final_link


def rename_item(src: Path, new_name: str) -> Path:
    if "/" in new_name or "\\" in new_name or new_name in ("", ".", ".."):
        raise ValueError(f"Invalid filename: {new_name!r}")
    dst = src.parent / new_name
    if dst == src:
        return dst
    if dst.exists() or dst.is_symlink():
        raise FileExistsError(f"Destination already exists: {dst}")
    os.rename(src, dst)
    return dst


def delete_permanently(paths: Iterable[Path]) -> list[Path]:
    removed: list[Path] = []
    for p in paths:
        path = Path(p)
        if path.is_dir() and not path.is_symlink():
            shutil.rmtree(path)
        elif path.exists() or path.is_symlink():
            path.unlink()
        removed.append(path)
    return removed


def apply_permissions(
    path: Path,
    mode: int,
    *,
    recursive: bool = False,
    dir_execute_follow: bool = True,
) -> int:
    """Apply POSIX mode bits to path (and optionally recursively). Returns count changed."""
    changed = 0
    eff_mode = mode
    if path.is_dir() and dir_execute_follow:
        # Ensure owner/group/other x bits mirror r bits if directory needs traversal
        if eff_mode & stat.S_IRUSR:
            eff_mode |= stat.S_IXUSR
    os.chmod(path, eff_mode)
    changed += 1

    if recursive and path.is_dir() and not path.is_symlink():
        for root, dirs, files in os.walk(path, followlinks=False):
            for d in dirs:
                dp = Path(root) / d
                if not dp.is_symlink():
                    dmode = mode
                    if dir_execute_follow and (dmode & stat.S_IRUSR):
                        dmode |= stat.S_IXUSR
                    os.chmod(dp, dmode)
                    changed += 1
            for f in files:
                fp = Path(root) / f
                if not fp.is_symlink():
                    os.chmod(fp, mode)
                    changed += 1
    return changed


_NAT_SORT_RE = re.compile(r"\d+")


def _nat_sort_repl(match: re.Match[str]) -> str:
    digits = match.group(0)
    if len(digits) <= 20:
        return f"\x01{int(digits):020d}"
    return f"\x02{len(digits):04d}{digits}"


def natural_sort_key(text: str) -> str:
    """Compact C-comparable natural sort string key avoiding list/tuple churn."""
    return _NAT_SORT_RE.sub(_nat_sort_repl, text.lower())
