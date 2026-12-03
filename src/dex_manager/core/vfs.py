"""Virtual File System (VFS) support for FTP/FTPS, GVFS mounts, and rclone Cloud Storage."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import threading
import urllib.parse
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Optional

from .fs_ops import FileEntry

ProgressFn = Callable[[int, int, str], None]

VFS_SCHEMES = ("ftp://", "ftps://", "cloud://", "sftp://", "smb://", "dav://", "davs://")


def is_vfs_uri(location: str) -> bool:
    return location.startswith(VFS_SCHEMES)


@dataclass(frozen=True, slots=True)
class ParsedVFS:
    scheme: str
    host: str
    port: Optional[int]
    username: str
    password: str
    remote_path: str
    raw_uri: str


def parse_vfs_uri(uri: str) -> ParsedVFS:
    parsed = urllib.parse.urlparse(uri)
    scheme = parsed.scheme.lower()
    host = parsed.hostname or ""
    port = parsed.port
    username = urllib.parse.unquote(parsed.username or "")
    password = urllib.parse.unquote(parsed.password or "")
    remote_path = urllib.parse.unquote(parsed.path or "/")
    if not remote_path.startswith("/"):
        remote_path = "/" + remote_path
    return ParsedVFS(
        scheme=scheme,
        host=host,
        port=port,
        username=username,
        password=password,
        remote_path=remote_path,
        raw_uri=uri,
    )


def join_vfs_uri(base_uri: str, child_name: str) -> str:
    base = base_uri.rstrip("/")
    child = child_name.lstrip("/")
    return f"{base}/{child}"


def parent_vfs_uri(uri: str) -> Optional[str]:
    parsed = urllib.parse.urlparse(uri)
    path = parsed.path.rstrip("/")
    if not path or path == "/":
        return None
    parent_path = str(Path(path).parent)
    if parent_path == ".":
        parent_path = "/"
    rebuilt = parsed._replace(path=parent_path)
    return urllib.parse.urlunparse(rebuilt)


def _open_ftp(info: ParsedVFS, timeout: float = 10.0) -> Any:
    import ftplib

    ftp: Any = ftplib.FTP_TLS(timeout=timeout) if info.scheme == "ftps" else ftplib.FTP(timeout=timeout)
    ftp.connect(info.host, info.port or 21)
    user = info.username or "anonymous"
    passwd = info.password or "anonymous@"
    ftp.login(user=user, passwd=passwd)
    if info.scheme == "ftps" and isinstance(ftp, ftplib.FTP_TLS):
        ftp.prot_p()
    return ftp


_UNIX_LIST_RE = re.compile(
    r"^([dl\-])([rwxstST\-]{9})\s+\d+\s+\S+\s+\S+\s+(\d+)\s+(\w{3}\s+\d+\s+[\d:]+)\s+(.+)$"
)


def _parse_ftp_list_line(line: str, parent_uri: str) -> Optional[FileEntry]:
    m = _UNIX_LIST_RE.match(line.strip())
    if not m:
        return None
    kind, _perms, size_s, _dt_s, name = m.groups()
    if name in (".", ".."):
        return None
    is_dir = kind == "d"
    is_sym = kind == "l"
    if is_sym and " -> " in name:
        name = name.split(" -> ", 1)[0]
    child_uri = join_vfs_uri(parent_uri, name)
    return FileEntry(
        path=Path(child_uri),
        name=name,
        is_dir=is_dir,
        is_symlink=is_sym,
        is_hidden=name.startswith("."),
        is_executable=False,
        size=0 if is_dir else int(size_s),
        mtime=0.0,
        ctime=0.0,
        atime=0.0,
        mode=0o755 if is_dir else 0o644,
        uid=0,
        gid=0,
        uri=child_uri,
    )


def list_ftp_entries(uri: str, *, show_hidden: bool = False) -> list[FileEntry]:
    import ftplib

    info = parse_vfs_uri(uri)
    ftp = _open_ftp(info)
    entries: list[FileEntry] = []
    try:
        try:
            for name, facts in ftp.mlsd(info.remote_path):
                if name in (".", ".."):
                    continue
                if not show_hidden and name.startswith("."):
                    continue
                ftype = str(facts.get("type", "file")).lower()
                is_dir = ftype in ("dir", "cdir", "pdir")
                if ftype in ("cdir", "pdir"):
                    continue
                sz = 0 if is_dir else int(facts.get("size", 0) or 0)
                modify_raw = str(facts.get("modify", ""))
                mtime = 0.0
                if len(modify_raw) >= 14:
                    try:
                        mtime = datetime.strptime(modify_raw[:14], "%Y%m%d%H%M%S").timestamp()
                    except ValueError:
                        mtime = 0.0
                child_uri = join_vfs_uri(uri, name)
                entries.append(
                    FileEntry(
                        path=Path(child_uri),
                        name=name,
                        is_dir=is_dir,
                        is_symlink=(ftype == "os.unix=symlink"),
                        is_hidden=name.startswith("."),
                        is_executable=False,
                        size=sz,
                        mtime=mtime,
                        ctime=mtime,
                        atime=mtime,
                        mode=0o755 if is_dir else 0o644,
                        uid=0,
                        gid=0,
                        uri=child_uri,
                    )
                )
        except ftplib.error_perm:
            lines: list[str] = []
            ftp.cwd(info.remote_path)
            ftp.retrlines("LIST", lines.append)
            for ln in lines:
                parsed_entry = _parse_ftp_list_line(ln, uri)
                if parsed_entry and (show_hidden or not parsed_entry.is_hidden):
                    entries.append(parsed_entry)
    finally:
        try:
            ftp.quit()
        except Exception:
            ftp.close()
    return entries


def ftp_upload_file(
    local_file: Path,
    dest_dir_uri: str,
    *,
    on_progress: Optional[ProgressFn] = None,
    cancel_event: Optional[threading.Event] = None,
) -> str:
    src = Path(local_file)
    total = src.stat().st_size
    target_uri = join_vfs_uri(dest_dir_uri, src.name)
    info = parse_vfs_uri(target_uri)
    ftp = _open_ftp(info)
    sent = 0
    try:
        with src.open("rb") as fp:
            def _cb(buf: bytes) -> None:
                nonlocal sent
                if cancel_event and cancel_event.is_set():
                    raise InterruptedError("Upload cancelled")
                sent += len(buf)
                if on_progress:
                    on_progress(sent, total, src.name)

            ftp.storbinary(f"STOR {info.remote_path}", fp, blocksize=65536, callback=_cb)
    finally:
        try:
            ftp.quit()
        except Exception:
            ftp.close()
    return target_uri


def ftp_download_file(
    remote_file_uri: str,
    dest_dir: Path,
    *,
    on_progress: Optional[ProgressFn] = None,
    cancel_event: Optional[threading.Event] = None,
) -> Path:
    info = parse_vfs_uri(remote_file_uri)
    fname = Path(info.remote_path).name or "download.bin"
    dest_dir.mkdir(parents=True, exist_ok=True)
    out_path = dest_dir / fname
    ftp = _open_ftp(info)
    total = 0
    try:
        try:
            total = ftp.size(info.remote_path) or 0
        except Exception:
            total = 0
        done = 0
        with out_path.open("wb") as fp:
            def _write(chunk: bytes) -> None:
                nonlocal done
                if cancel_event and cancel_event.is_set():
                    raise InterruptedError("Download cancelled")
                fp.write(chunk)
                done += len(chunk)
                if on_progress:
                    on_progress(done, total, fname)

            ftp.retrbinary(f"RETR {info.remote_path}", _write, blocksize=65536)
    except Exception:
        out_path.unlink(missing_ok=True)
        raise
    finally:
        try:
            ftp.quit()
        except Exception:
            ftp.close()
    return out_path


def ftp_mkdir(dir_uri: str) -> None:
    info = parse_vfs_uri(dir_uri)
    ftp = _open_ftp(info)
    try:
        ftp.mkd(info.remote_path)
    finally:
        try:
            ftp.quit()
        except Exception:
            ftp.close()


def ftp_delete(item_uri: str, *, is_dir: bool = False) -> None:
    info = parse_vfs_uri(item_uri)
    ftp = _open_ftp(info)
    try:
        if is_dir:
            ftp.rmd(info.remote_path)
        else:
            ftp.delete(info.remote_path)
    finally:
        try:
            ftp.quit()
        except Exception:
            ftp.close()


def ftp_rename(old_uri: str, new_name: str) -> str:
    info = parse_vfs_uri(old_uri)
    new_remote = str(Path(info.remote_path).parent / new_name)
    ftp = _open_ftp(info)
    try:
        ftp.rename(info.remote_path, new_remote)
    finally:
        try:
            ftp.quit()
        except Exception:
            ftp.close()
    parent = parent_vfs_uri(old_uri) or old_uri.rsplit("/", 1)[0]
    return join_vfs_uri(parent, new_name)


# ── rclone Cloud Storage Provider Integration ───────────────────────────
def list_rclone_remotes() -> list[str]:
    if not shutil.which("rclone"):
        return []
    try:
        proc = subprocess.run(
            ["rclone", "listremotes"],
            capture_output=True,
            text=True,
            timeout=2.0,
            check=False,
        )
        if proc.returncode != 0:
            return []
        return [ln.strip().rstrip(":") for ln in proc.stdout.splitlines() if ln.strip()]
    except Exception:
        return []


def _cloud_uri_to_rclone(uri: str) -> str:
    # cloud://gdrive/Folder/file -> gdrive:Folder/file
    parsed = urllib.parse.urlparse(uri)
    remote = parsed.netloc
    sub = parsed.path.lstrip("/")
    return f"{remote}:{sub}"


def list_cloud_entries(uri: str, *, show_hidden: bool = False) -> list[FileEntry]:
    if not shutil.which("rclone"):
        raise RuntimeError("rclone is not installed. Install rclone to browse cloud:// providers.")
    target = _cloud_uri_to_rclone(uri)
    proc = subprocess.run(
        ["rclone", "lsjson", target],
        capture_output=True,
        text=True,
        timeout=15.0,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr.strip() or f"rclone error listing {target}")
    raw = json.loads(proc.stdout or "[]")
    entries: list[FileEntry] = []
    for item in raw:
        name = str(item.get("Name", ""))
        if not name or (not show_hidden and name.startswith(".")):
            continue
        is_dir = bool(item.get("IsDir", False))
        sz = 0 if is_dir else int(item.get("Size", 0) or 0)
        child_uri = join_vfs_uri(uri, name)
        entries.append(
            FileEntry(
                path=Path(child_uri),
                name=name,
                is_dir=is_dir,
                is_symlink=False,
                is_hidden=name.startswith("."),
                is_executable=False,
                size=sz,
                mtime=0.0,
                ctime=0.0,
                atime=0.0,
                mode=0o755 if is_dir else 0o644,
                uid=0,
                gid=0,
                uri=child_uri,
            )
        )
    return entries


def cloud_upload_file(local_file: Path, dest_dir_uri: str) -> str:
    if not shutil.which("rclone"):
        raise RuntimeError("rclone is not installed.")
    target_uri = join_vfs_uri(dest_dir_uri, local_file.name)
    proc = subprocess.run(
        ["rclone", "copyto", str(local_file), _cloud_uri_to_rclone(target_uri)],
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr.strip() or "Cloud upload failed")
    return target_uri


def cloud_download_file(remote_uri: str, dest_dir: Path) -> Path:
    if not shutil.which("rclone"):
        raise RuntimeError("rclone is not installed.")
    fname = Path(urllib.parse.urlparse(remote_uri).path).name or "download"
    out = dest_dir / fname
    proc = subprocess.run(
        ["rclone", "copyto", _cloud_uri_to_rclone(remote_uri), str(out)],
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr.strip() or "Cloud download failed")
    return out


# ── GVFS Local FUSE Path Resolution & Direct URL Download ───────────────
def resolve_gvfs_mount_path(uri: str) -> Optional[Path]:
    """Return local GVFS FUSE mount path if uri is mounted under /run/user/<uid>/gvfs."""
    uid = os.getuid()
    gvfs_dir = Path(f"/run/user/{uid}/gvfs")
    if not gvfs_dir.is_dir():
        return None
    parsed = urllib.parse.urlparse(uri)
    scheme = parsed.scheme.lower()
    host = parsed.hostname or ""
    try:
        for mount in gvfs_dir.iterdir():
            name = mount.name
            if name.startswith(f"{scheme}:") and (not host or f"host={host}" in name or host in name):
                sub = parsed.path.lstrip("/")
                cand = mount / sub if sub else mount
                if cand.exists():
                    return cand
    except OSError:
        return None
    return None


def download_url_to_dir(
    url: str,
    dest_dir: Path,
    *,
    on_progress: Optional[ProgressFn] = None,
    cancel_event: Optional[threading.Event] = None,
) -> Path:
    """Download http(s):// or ftp:// URL into dest_dir with streaming byte progress."""
    if url.startswith(("ftp://", "ftps://")):
        return ftp_download_file(url, dest_dir, on_progress=on_progress, cancel_event=cancel_event)
    if url.startswith("cloud://"):
        return cloud_download_file(url, dest_dir)

    import urllib.request

    parsed = urllib.parse.urlparse(url)
    fname = Path(urllib.parse.unquote(parsed.path)).name or "downloaded_file"
    dest_dir.mkdir(parents=True, exist_ok=True)
    out_path = dest_dir / fname

    req = urllib.request.Request(url, headers={"User-Agent": "dex-manager/1.0"})
    done = 0
    with urllib.request.urlopen(req, timeout=20.0) as resp, out_path.open("wb") as fp:
        total_hdr = resp.headers.get("Content-Length")
        total = int(total_hdr) if total_hdr and total_hdr.isdigit() else 0
        while True:
            if cancel_event and cancel_event.is_set():
                raise InterruptedError("Download cancelled")
            buf = resp.read(65536)
            if not buf:
                break
            fp.write(buf)
            done += len(buf)
            if on_progress:
                on_progress(done, total, fname)
    return out_path
