"""Text file diff and two-folder comparison engine."""

from __future__ import annotations

import difflib
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Literal


@dataclass(frozen=True, slots=True)
class DiffLine:
    kind: Literal["context", "add", "delete", "header"]
    text: str


@dataclass(frozen=True, slots=True)
class FolderDiffEntry:
    relative_path: str
    status: Literal["left_only", "right_only", "size_diff", "newer_left", "newer_right", "identical"]
    left_size: int
    right_size: int


def compare_text_files(left: Path, right: Path, max_bytes: int = 2 * 1024 * 1024) -> list[DiffLine]:
    """Generate structured unified diff lines between two text files."""
    if left.stat().st_size > max_bytes or right.stat().st_size > max_bytes:
        return [DiffLine(kind="header", text="Files exceed 2 MiB inline diff limit.")]

    left_raw = left.read_bytes()
    right_raw = right.read_bytes()
    if b"\x00" in left_raw[:4096] or b"\x00" in right_raw[:4096]:
        same = left_raw == right_raw
        msg = "Binary files are identical." if same else "Binary files differ."
        return [DiffLine(kind="header", text=msg)]

    left_lines = left_raw.decode("utf-8", errors="replace").splitlines()
    right_lines = right_raw.decode("utf-8", errors="replace").splitlines()
    diff_lines: list[DiffLine] = []
    for line in difflib.unified_diff(
        left_lines,
        right_lines,
        fromfile=left.name,
        tofile=right.name,
        lineterm="",
    ):
        if line.startswith(("+++", "---", "@@")):
            diff_lines.append(DiffLine(kind="header", text=line))
        elif line.startswith("+"):
            diff_lines.append(DiffLine(kind="add", text=line))
        elif line.startswith("-"):
            diff_lines.append(DiffLine(kind="delete", text=line))
        else:
            diff_lines.append(DiffLine(kind="context", text=line))

    if not diff_lines:
        diff_lines.append(DiffLine(kind="header", text="Files are identical."))
    return diff_lines


def _collect_rel_files(root: Path) -> dict[str, tuple[int, float]]:
    out: dict[str, tuple[int, float]] = {}
    for cur, _, files in os.walk(root, followlinks=False):
        cur_p = Path(cur)
        for fname in files:
            fp = cur_p / fname
            rel = str(fp.relative_to(root))
            try:
                st = fp.lstat()
                out[rel] = (st.st_size, st.st_mtime)
            except OSError:
                continue
    return out


def compare_directories(left_dir: Path, right_dir: Path, include_identical: bool = False) -> list[FolderDiffEntry]:
    """Compare files across two directories recursively."""
    left_map = _collect_rel_files(left_dir)
    right_map = _collect_rel_files(right_dir)
    all_keys = sorted(set(left_map.keys()) | set(right_map.keys()))

    entries: list[FolderDiffEntry] = []
    for rel in all_keys:
        in_left = rel in left_map
        in_right = rel in right_map
        if in_left and not in_right:
            entries.append(FolderDiffEntry(rel, "left_only", left_map[rel][0], 0))
        elif in_right and not in_left:
            entries.append(FolderDiffEntry(rel, "right_only", 0, right_map[rel][0]))
        else:
            lsize, lmtime = left_map[rel]
            rsize, rmtime = right_map[rel]
            if lsize != rsize:
                status: Literal["size_diff", "newer_left", "newer_right", "identical"] = "size_diff"
            elif abs(lmtime - rmtime) > 1.0:
                status = "newer_left" if lmtime > rmtime else "newer_right"
            else:
                status = "identical"
            if status != "identical" or include_identical:
                entries.append(FolderDiffEntry(rel, status, lsize, rsize))
    return entries
