"""Emblems, color tags, notes, git status, MIME & FreeDesktop .desktop app discovery."""

from __future__ import annotations

import json
import os
import shlex
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from .config import get_data_dir

AVAILABLE_EMBLEMS: dict[str, tuple[str, str]] = {
    "important": ("Important", "#851B29"),
    "favorite": ("Favorite", "#FFFFFF"),
    "verified": ("Verified", "#142952"),
    "urgent": ("Urgent", "#A12434"),
    "work": ("Work", "#1C3970"),
    "draft": ("Draft", "#556175"),
    "locked": ("Locked", "#0B0D12"),
    "archive": ("Archive", "#274378"),
}


@dataclass(frozen=True, slots=True)
class DesktopApp:
    name: str
    exec_cmd: str
    icon: str
    desktop_file: Path
    mime_types: tuple[str, ...]


class MetadataStore:
    """Stores Nemo-style emblems and personal notes per path."""

    def __init__(self, file_path: Optional[Path] = None) -> None:
        self._path = file_path or (get_data_dir() / "metadata.json")
        self._data: dict[str, dict[str, object]] = {}
        self.load()

    def load(self) -> None:
        if self._path.is_file():
            try:
                raw = json.loads(self._path.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    self._data = raw
            except Exception:
                self._data = {}

    def save(self) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._path.write_text(json.dumps(self._data, separators=(",", ":")), encoding="utf-8")

    def get_emblems(self, path: Path | str) -> list[str]:
        rec = self._data.get(str(path), {})
        vals = rec.get("emblems", [])
        return [str(v) for v in vals] if isinstance(vals, list) else []

    def toggle_emblem(self, path: Path | str, emblem: str) -> list[str]:
        key = str(path)
        rec = self._data.setdefault(key, {})
        emblems = list(self.get_emblems(path))
        if emblem in emblems:
            emblems.remove(emblem)
        else:
            emblems.append(emblem)
        rec["emblems"] = emblems
        self._prune_if_empty(key)
        self.save()
        return emblems

    def get_note(self, path: Path | str) -> str:
        rec = self._data.get(str(path), {})
        return str(rec.get("note", ""))

    def set_note(self, path: Path | str, note: str) -> None:
        key = str(path)
        rec = self._data.setdefault(key, {})
        rec["note"] = note.strip()
        self._prune_if_empty(key)
        self.save()

    def _prune_if_empty(self, key: str) -> None:
        rec = self._data.get(key, {})
        if not rec.get("emblems") and not rec.get("note"):
            self._data.pop(key, None)


_FAST_MIME_EXTS: dict[str, str] = {
    ".txt": "text/plain",
    ".md": "text/markdown",
    ".py": "text/x-python",
    ".json": "application/json",
    ".html": "text/html",
    ".htm": "text/html",
    ".css": "text/css",
    ".js": "text/javascript",
    ".sh": "application/x-sh",
    ".csv": "text/csv",
    ".xml": "application/xml",
    ".yaml": "application/yaml",
    ".yml": "application/yaml",
    ".toml": "application/toml",
    ".ini": "text/plain",
    ".conf": "text/plain",
    ".log": "text/plain",
    ".c": "text/x-csrc",
    ".cpp": "text/x-c++src",
    ".h": "text/x-chdr",
    ".hpp": "text/x-c++hdr",
    ".java": "text/x-java",
    ".rs": "text/x-rust",
    ".go": "text/x-go",
    ".ts": "text/typescript",
    ".tsx": "text/typescript",
    ".jsx": "text/javascript",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".svg": "image/svg+xml",
    ".webp": "image/webp",
    ".pdf": "application/pdf",
    ".zip": "application/zip",
    ".tar": "application/x-tar",
    ".gz": "application/gzip",
    ".bz2": "application/x-bzip2",
    ".xz": "application/x-xz",
    ".tgz": "application/gzip",
    ".7z": "application/x-7z-compressed",
    ".rar": "application/vnd.rar",
    ".mp3": "audio/mpeg",
    ".wav": "audio/wav",
    ".flac": "audio/flac",
    ".opus": "audio/opus",
    ".mp4": "video/mp4",
    ".mkv": "video/x-matroska",
    ".avi": "video/x-msvideo",
    ".mov": "video/quicktime",
    ".doc": "application/msword",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    ".odt": "application/vnd.oasis.opendocument.text",
    ".iso": "application/x-iso9660-image",
    ".deb": "application/vnd.debian.binary-package",
    ".rpm": "application/x-rpm",
    ".appimage": "application/x-executable",
}


def guess_mime_type(path: Path, *, allow_subprocess: bool = False) -> str:
    if path.is_dir():
        return "inode/directory"
    ext = path.suffix.lower()
    if ext in _FAST_MIME_EXTS:
        return _FAST_MIME_EXTS[ext]
    import mimetypes

    mime, _ = mimetypes.guess_type(str(path))
    if mime:
        return mime
    if allow_subprocess and shutil.which("xdg-mime"):
        try:
            proc = subprocess.run(
                ["xdg-mime", "query", "filetype", str(path)],
                capture_output=True,
                text=True,
                timeout=1.0,
                check=False,
            )
            if proc.returncode == 0 and proc.stdout.strip():
                return proc.stdout.strip()
        except Exception:
            pass
    return "application/octet-stream"


def _find_git_dir(directory: Path) -> Optional[Path]:
    for cand in (directory, *directory.parents):
        git_entry = cand / ".git"
        if git_entry.is_dir():
            return git_entry
        if git_entry.is_file():
            try:
                line = git_entry.read_text(encoding="utf-8", errors="ignore").strip()
                if line.startswith("gitdir:"):
                    sub = Path(line[7:].strip())
                    return sub if sub.is_absolute() else (cand / sub)
            except OSError:
                return None
    return None


def detect_git_summary(directory: Path, *, check_dirty: bool = False) -> Optional[str]:
    """Return git branch (and optional dirty count) without spawning git on non-repos."""
    if not directory.is_dir():
        return None
    git_dir = _find_git_dir(directory)
    if git_dir is None:
        return None
    branch = ""
    head_file = git_dir / "HEAD"
    try:
        head_txt = head_file.read_text(encoding="utf-8", errors="ignore").strip()
        if head_txt.startswith("ref: refs/heads/"):
            branch = head_txt[16:]
        elif head_txt:
            branch = head_txt[:8]
    except OSError:
        branch = ""

    if not check_dirty or not shutil.which("git"):
        return f"git:{branch}" if branch else None

    try:
        status_proc = subprocess.run(
            ["git", "-C", str(directory), "status", "--porcelain"],
            capture_output=True,
            text=True,
            timeout=1.0,
            check=False,
        )
        dirty = len([ln for ln in status_proc.stdout.splitlines() if ln.strip()]) if status_proc.returncode == 0 else 0
        return f"git:{branch} ({dirty} modified)" if dirty else f"git:{branch} (clean)"
    except Exception:
        return f"git:{branch}" if branch else None


def find_desktop_apps(mime_type: Optional[str] = None, limit: int = 80) -> list[DesktopApp]:
    """Discover installed Linux .desktop applications, optionally filtered by MIME type."""
    app_dirs = [
        Path.home() / ".local" / "share" / "applications",
        Path("/usr/local/share/applications"),
        Path("/usr/share/applications"),
    ]
    apps: list[DesktopApp] = []
    seen_names: set[str] = set()

    for adir in app_dirs:
        if not adir.is_dir():
            continue
        try:
            files = sorted(adir.glob("*.desktop"))
        except OSError:
            continue
        for df in files:
            try:
                in_entry = False
                fields: dict[str, str] = {}
                with df.open("r", encoding="utf-8", errors="ignore") as fp:
                    for raw_line in fp:
                        line = raw_line.strip()
                        if not line or line.startswith("#"):
                            continue
                        if line.startswith("["):
                            if in_entry:
                                break
                            in_entry = line == "[Desktop Entry]"
                            continue
                        if not in_entry or "=" not in line:
                            continue
                        k, v = line.split("=", 1)
                        k = k.strip()
                        if k in ("Type", "Name", "Exec", "Icon", "MimeType", "NoDisplay", "Hidden"):
                            fields[k] = v.strip()

                if not fields:
                    continue
                if fields.get("NoDisplay", "").lower() == "true" or fields.get("Hidden", "").lower() == "true":
                    continue
                if fields.get("Type", "") != "Application":
                    continue
                name = fields.get("Name", "")
                exec_cmd = fields.get("Exec", "")
                if not name or not exec_cmd or name in seen_names:
                    continue
                mimes = tuple(m.strip() for m in fields.get("MimeType", "").split(";") if m.strip())
                if mime_type and mimes and mime_type not in mimes:
                    major = mime_type.split("/")[0] + "/*"
                    if major not in mimes:
                        continue
                seen_names.add(name)
                apps.append(
                    DesktopApp(
                        name=name,
                        exec_cmd=exec_cmd,
                        icon=fields.get("Icon", "application-x-executable"),
                        desktop_file=df,
                        mime_types=mimes,
                    )
                )
                if len(apps) >= limit:
                    return apps
            except Exception:
                continue

    apps.sort(key=lambda a: a.name.lower())
    return apps


def launch_desktop_app(app: DesktopApp, target_paths: list[Path]) -> None:
    """Launch a .desktop application replacing %f/%F/%u/%U placeholders."""
    raw = app.exec_cmd
    tokens = shlex.split(raw)
    expanded: list[str] = []
    replaced = False
    for tok in tokens:
        if tok in ("%f", "%u"):
            if target_paths:
                expanded.append(str(target_paths[0]))
            replaced = True
        elif tok in ("%F", "%U"):
            expanded.extend(str(p) for p in target_paths)
            replaced = True
        elif tok in ("%i", "%c", "%k"):
            continue
        else:
            expanded.append(tok)
    if not replaced and target_paths:
        expanded.extend(str(p) for p in target_paths)
    if expanded:
        subprocess.Popen(expanded, start_new_session=True)


def open_with_system_default(path: Path) -> bool:
    for opener in ("xdg-open", "gio"):
        exe = shutil.which(opener)
        if not exe:
            continue
        cmd = [exe, "open", str(path)] if opener == "gio" else [exe, str(path)]
        subprocess.Popen(cmd, start_new_session=True)
        return True
    return False


def detect_available_terminal(preferred: str = "auto") -> Optional[list[str]]:
    candidates = [
        ("konsole", ["konsole", "--workdir", "{dir}"]),
        ("xfce4-terminal", ["xfce4-terminal", "--working-directory={dir}"]),
        ("gnome-terminal", ["gnome-terminal", "--working-directory={dir}"]),
        ("kitty", ["kitty", "--directory", "{dir}"]),
        ("alacritty", ["alacritty", "--working-directory", "{dir}"]),
        ("wezterm", ["wezterm", "start", "--cwd", "{dir}"]),
        ("tilix", ["tilix", "--working-directory={dir}"]),
        ("mate-terminal", ["mate-terminal", "--working-directory={dir}"]),
        ("lxterminal", ["lxterminal", "--working-directory={dir}"]),
        ("xterm", ["xterm"]),
    ]
    if preferred and preferred != "auto":
        for name, cmd in candidates:
            if name == preferred and shutil.which(name):
                return cmd
    for name, cmd in candidates:
        if shutil.which(name):
            return cmd
    if shutil.which("x-terminal-emulator"):
        return ["x-terminal-emulator"]
    return None


def launch_external_terminal(directory: Path, preferred: str = "auto") -> bool:
    tpl = detect_available_terminal(preferred)
    if not tpl:
        return False
    cmd = [part.replace("{dir}", str(directory)) for part in tpl]
    subprocess.Popen(cmd, cwd=str(directory), start_new_session=True)
    return True
