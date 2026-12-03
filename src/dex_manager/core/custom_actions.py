"""Thunar Custom Actions (UCA) engine with %f/%F/%n/%N/%d/%D placeholder expansion."""

from __future__ import annotations

import fnmatch
import json
import shlex
import subprocess
import uuid
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Iterable, Optional

from .config import get_config_dir

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".svg", ".ico", ".tiff"}
ARCHIVE_EXTS = {".zip", ".tar", ".gz", ".bz2", ".xz", ".7z", ".rar", ".tgz"}
TEXT_EXTS = {
    ".txt", ".md", ".py", ".sh", ".json", ".yaml", ".yml", ".toml", ".ini", ".conf",
    ".cfg", ".c", ".cpp", ".h", ".rs", ".go", ".js", ".ts", ".html", ".css", ".xml", ".log",
}


@dataclass(slots=True)
class CustomAction:
    id: str
    name: str
    description: str
    command: str
    patterns: str = "*"
    directories: bool = True
    other_files: bool = True
    text_files: bool = True
    image_files: bool = True
    archive_files: bool = True
    selection_mode: str = "any"  # "any" | "single" | "multiple" | "none"
    enabled: bool = True

    def matches(self, paths: list[Path]) -> bool:
        if not self.enabled:
            return False
        if self.selection_mode == "single" and len(paths) != 1:
            return False
        if self.selection_mode == "multiple" and len(paths) < 2:
            return False
        if self.selection_mode == "none" and paths:
            return False
        if not paths:
            return self.selection_mode in ("any", "none")

        patterns = [p.strip() for p in self.patterns.split(";") if p.strip()] or ["*"]

        for p in paths:
            if not any(fnmatch.fnmatch(p.name, pat) for pat in patterns):
                return False
            is_dir = p.is_dir()
            if is_dir:
                if not self.directories:
                    return False
                continue
            ext = p.suffix.lower()
            if ext in IMAGE_EXTS:
                if not self.image_files:
                    return False
            elif ext in ARCHIVE_EXTS:
                if not self.archive_files:
                    return False
            elif ext in TEXT_EXTS:
                if not self.text_files:
                    return False
            else:
                if not self.other_files:
                    return False
        return True


def expand_command(template: str, paths: Iterable[Path], current_dir: Optional[Path] = None) -> str:
    """Expand Thunar UCA placeholders (%f, %F, %n, %N, %d, %D)."""
    plist = [Path(p) for p in paths]
    first_f = shlex.quote(str(plist[0])) if plist else ""
    all_f = " ".join(shlex.quote(str(p)) for p in plist)
    first_n = shlex.quote(plist[0].name) if plist else ""
    all_n = " ".join(shlex.quote(p.name) for p in plist)
    first_d = shlex.quote(str(plist[0].parent if plist else (current_dir or Path.home())))
    all_d = " ".join(shlex.quote(str(p.parent)) for p in plist)

    out: list[str] = []
    i = 0
    while i < len(template):
        if template[i] == "%" and i + 1 < len(template):
            code = template[i + 1]
            if code == "%":
                out.append("%")
                i += 2
                continue
            mapping = {
                "f": first_f,
                "F": all_f,
                "n": first_n,
                "N": all_n,
                "d": first_d,
                "D": all_d,
            }
            if code in mapping:
                out.append(mapping[code])
                i += 2
                continue
        out.append(template[i])
        i += 1
    return "".join(out)


def default_custom_actions() -> list[CustomAction]:
    return [
        CustomAction(
            id="builtin-term",
            name="Open Terminal Here",
            description="Launch system terminal in current directory",
            command="x-terminal-emulator --working-directory %d || konsole --workdir %d || xfce4-terminal --working-directory=%d || kitty --directory %d",
            patterns="*",
            directories=True,
            other_files=True,
            text_files=True,
            image_files=True,
            archive_files=True,
            selection_mode="any",
        ),
        CustomAction(
            id="builtin-exec",
            name="Make Executable (chmod +x)",
            description="Grant executable permission to selected scripts/binaries",
            command="chmod +x %F",
            patterns="*.sh;*.py;*.AppImage;*.bin;*",
            directories=False,
            other_files=True,
            text_files=True,
            image_files=False,
            archive_files=False,
            selection_mode="any",
        ),
        CustomAction(
            id="builtin-git-status",
            name="Git Status Summary",
            description="Inspect git status inside selected directory",
            command="git -C %f status -sb",
            patterns="*",
            directories=True,
            other_files=False,
            text_files=False,
            image_files=False,
            archive_files=False,
            selection_mode="single",
        ),
        CustomAction(
            id="builtin-sha256",
            name="Write .sha256 Checksum File",
            description="Generate a companion .sha256 file beside selection",
            command="sha256sum %f > %f.sha256",
            patterns="*",
            directories=False,
            other_files=True,
            text_files=True,
            image_files=True,
            archive_files=True,
            selection_mode="single",
        ),
    ]


class CustomActionManager:
    """Persistent registry for Thunar-style custom actions."""

    def __init__(self, file_path: Optional[Path] = None) -> None:
        self._path = file_path or (get_config_dir() / "custom_actions.json")
        self._actions: list[CustomAction] = []
        self.load()

    def load(self) -> None:
        if self._path.is_file():
            try:
                raw = json.loads(self._path.read_text(encoding="utf-8"))
                if isinstance(raw, list):
                    self._actions = [CustomAction(**item) for item in raw if isinstance(item, dict)]
                    return
            except Exception:
                pass
        self._actions = default_custom_actions()
        self.save()

    def save(self) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._path.write_text(
            json.dumps([asdict(a) for a in self._actions], indent=2),
            encoding="utf-8",
        )

    def list(self) -> list[CustomAction]:
        return list(self._actions)

    def matching_for(self, paths: list[Path]) -> list[CustomAction]:
        return [a for a in self._actions if a.matches(paths)]

    def add(self, action: CustomAction) -> None:
        if not action.id:
            action.id = uuid.uuid4().hex[:8]
        self._actions.append(action)
        self.save()

    def update(self, action: CustomAction) -> None:
        for i, existing in enumerate(self._actions):
            if existing.id == action.id:
                self._actions[i] = action
                self.save()
                return
        self.add(action)

    def delete(self, action_id: str) -> None:
        self._actions = [a for a in self._actions if a.id != action_id]
        self.save()

    def import_thunar_uca_xml(self, xml_path: Path) -> int:
        """Import actions from Thunar's ~/.config/Thunar/uca.xml."""
        if not xml_path.is_file():
            return 0
        import xml.etree.ElementTree as ET

        tree = ET.parse(xml_path)
        imported = 0
        for el in tree.findall(".//action"):
            name = (el.findtext("name") or "").strip()
            cmd = (el.findtext("command") or "").strip()
            if not name or not cmd:
                continue
            action = CustomAction(
                id=f"uca-{uuid.uuid4().hex[:8]}",
                name=name,
                description=(el.findtext("description") or "").strip(),
                command=cmd,
                patterns=(el.findtext("patterns") or "*").strip(),
                directories=el.find("directories") is not None,
                other_files=el.find("other-files") is not None,
                text_files=el.find("text-files") is not None,
                image_files=el.find("image-files") is not None,
                archive_files=True,
            )
            self._actions.append(action)
            imported += 1
        if imported:
            self.save()
        return imported

    def run_action(
        self,
        action: CustomAction,
        paths: Iterable[Path],
        cwd: Optional[Path] = None,
    ) -> subprocess.Popen[bytes]:
        cmd = expand_command(action.command, paths, current_dir=cwd)
        workdir = str(cwd or (list(paths)[0].parent if paths else Path.home()))
        return subprocess.Popen(cmd, shell=True, cwd=workdir)
