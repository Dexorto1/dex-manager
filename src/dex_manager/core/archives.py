"""Archive inspection, creation, and safe path-traversal-free extraction."""

from __future__ import annotations

import os
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Literal

ArchiveFormat = Literal["zip", "tar", "tar.gz", "tar.bz2", "tar.xz"]

ARCHIVE_EXTENSIONS = (
    ".zip",
    ".tar",
    ".tar.gz",
    ".tgz",
    ".tar.bz2",
    ".tbz2",
    ".tar.xz",
    ".txz",
    ".7z",
    ".rar",
)


@dataclass(frozen=True, slots=True)
class ArchiveEntry:
    name: str
    size: int
    compressed_size: int
    is_dir: bool


def is_archive_path(path: Path) -> bool:
    low = path.name.lower()
    return any(low.endswith(ext) for ext in ARCHIVE_EXTENSIONS)


def _ensure_within_dest(dest_root: Path, member_name: str) -> Path:
    dest_resolved = dest_root.resolve()
    target = (dest_resolved / member_name).resolve()
    if target != dest_resolved and dest_resolved not in target.parents:
        raise ValueError(f"Unsafe archive member path traversal blocked: {member_name}")
    return target


def list_archive(archive_path: Path, limit: int = 500) -> list[ArchiveEntry]:
    """List contents of zip or tar archives without extracting."""
    path = Path(archive_path)
    low = path.name.lower()
    entries: list[ArchiveEntry] = []

    if low.endswith(".zip"):
        import zipfile

        with zipfile.ZipFile(path, "r") as zf:
            for info in zf.infolist()[:limit]:
                entries.append(
                    ArchiveEntry(
                        name=info.filename,
                        size=info.file_size,
                        compressed_size=info.compress_size,
                        is_dir=info.is_dir(),
                    )
                )
        return entries

    if low.endswith((".tar", ".tar.gz", ".tgz", ".tar.bz2", ".tbz2", ".tar.xz", ".txz")):
        import tarfile

        with tarfile.open(path, "r:*") as tf:
            for idx, member in enumerate(tf):
                if idx >= limit:
                    break
                entries.append(
                    ArchiveEntry(
                        name=member.name,
                        size=member.size,
                        compressed_size=member.size,
                        is_dir=member.isdir(),
                    )
                )
        return entries

    if low.endswith(".7z") and shutil.which("7z"):
        proc = subprocess.run(["7z", "l", "-slt", str(path)], capture_output=True, text=True, check=False)
        if proc.returncode == 0:
            for line in proc.stdout.splitlines():
                if line.startswith("Path = ") and line[7:] != str(path):
                    entries.append(ArchiveEntry(name=line[7:], size=0, compressed_size=0, is_dir=False))
                    if len(entries) >= limit:
                        break
    return entries


def extract_archive(archive_path: Path, dest_dir: Path) -> Path:
    """Safely extract zip, tar.*, or external 7z/rar archives into dest_dir."""
    src = Path(archive_path)
    dest = Path(dest_dir)
    dest.mkdir(parents=True, exist_ok=True)
    low = src.name.lower()

    if low.endswith(".zip"):
        import zipfile

        with zipfile.ZipFile(src, "r") as zf:
            for info in zf.infolist():
                target = _ensure_within_dest(dest, info.filename)
                if info.is_dir():
                    target.mkdir(parents=True, exist_ok=True)
                else:
                    target.parent.mkdir(parents=True, exist_ok=True)
                    with zf.open(info, "r") as src_fp, target.open("wb") as dst_fp:
                        shutil.copyfileobj(src_fp, dst_fp)
        return dest

    if low.endswith((".tar", ".tar.gz", ".tgz", ".tar.bz2", ".tbz2", ".tar.xz", ".txz")):
        import tarfile

        with tarfile.open(src, "r:*") as tf:
            safe_members = []
            for member in tf.getmembers():
                _ensure_within_dest(dest, member.name)
                if member.issym() or member.islnk():
                    # Reject symlinks pointing outside destination
                    link_target = Path(member.linkname)
                    if link_target.is_absolute():
                        raise ValueError(f"Unsafe absolute link in tar blocked: {member.linkname}")
                    _ensure_within_dest(dest / Path(member.name).parent, member.linkname)
                safe_members.append(member)
            tf.extractall(dest, members=safe_members)
        return dest

    if low.endswith(".7z") and shutil.which("7z"):
        subprocess.run(["7z", "x", "-y", f"-o{dest}", str(src)], check=True)
        return dest

    if low.endswith(".rar") and shutil.which("unrar"):
        subprocess.run(["unrar", "x", "-o+", str(src), str(dest)], check=True)
        return dest

    raise ValueError(f"Unsupported archive format or missing extractor for: {src.name}")


def create_archive(
    sources: Iterable[Path],
    output_path: Path,
    fmt: ArchiveFormat = "zip",
) -> Path:
    """Compress given files and folders into an archive."""
    src_list = [Path(s) for s in sources]
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)

    if fmt == "zip":
        import zipfile

        with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            for src in src_list:
                if src.is_dir() and not src.is_symlink():
                    base_parent = src.parent
                    for root, dirs, files in os.walk(src, followlinks=False):
                        root_p = Path(root)
                        if not dirs and not files:
                            zf.write(root_p, arcname=str(root_p.relative_to(base_parent)))
                        for fname in files:
                            fp = root_p / fname
                            zf.write(fp, arcname=str(fp.relative_to(base_parent)))
                else:
                    zf.write(src, arcname=src.name)
        return out

    import tarfile

    mode_map = {
        "tar": "w",
        "tar.gz": "w:gz",
        "tar.bz2": "w:bz2",
        "tar.xz": "w:xz",
    }
    tar_mode = mode_map.get(fmt, "w:gz")
    with tarfile.open(out, tar_mode) as tf:
        for src in src_list:
            tf.add(src, arcname=src.name)
    return out
