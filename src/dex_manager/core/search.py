"""Fast recursive file and content search engine."""

from __future__ import annotations

import fnmatch
import os
import re
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Literal, Optional


@dataclass(frozen=True, slots=True)
class SearchQuery:
    root_dir: Path
    name_pattern: str = ""
    content_pattern: str = ""
    use_regex: bool = False
    case_sensitive: bool = False
    include_hidden: bool = False
    item_type: Literal["all", "files", "dirs", "symlinks"] = "all"
    min_size_bytes: Optional[int] = None
    max_size_bytes: Optional[int] = None
    max_depth: Optional[int] = None
    max_results: int = 1000


@dataclass(frozen=True, slots=True)
class SearchResult:
    path: Path
    name: str
    parent: Path
    is_dir: bool
    is_symlink: bool
    size: int
    mtime: float
    matched_line: str = ""


def _match_name(name: str, query: SearchQuery, name_re: Optional[re.Pattern[str]]) -> bool:
    if not query.name_pattern:
        return True
    if name_re is not None:
        return bool(name_re.search(name))
    pat = query.name_pattern
    if "*" not in pat and "?" not in pat and "[" not in pat:
        pat = f"*{pat}*"
    if query.case_sensitive:
        return fnmatch.fnmatchcase(name, pat)
    return fnmatch.fnmatchcase(name.lower(), pat.lower())


def _match_content(path: Path, query: SearchQuery, content_re: Optional[re.Pattern[str]]) -> Optional[str]:
    if not query.content_pattern:
        return ""
    try:
        if path.stat().st_size > 16 * 1024 * 1024:
            return None
        with path.open("rb") as fp:
            sample = fp.read(4096)
            if b"\x00" in sample:
                return None
            fp.seek(0)
            for idx, raw_line in enumerate(fp, start=1):
                line = raw_line.decode("utf-8", errors="replace").rstrip("\r\n")
                if content_re is not None:
                    if content_re.search(line):
                        return f"L{idx}: {line[:140]}"
                else:
                    hay = line if query.case_sensitive else line.lower()
                    needle = query.content_pattern if query.case_sensitive else query.content_pattern.lower()
                    if needle in hay:
                        return f"L{idx}: {line[:140]}"
    except OSError:
        return None
    return None


def run_search(
    query: SearchQuery,
    *,
    on_result: Optional[Callable[[SearchResult], None]] = None,
    cancel_event: Optional[threading.Event] = None,
) -> list[SearchResult]:
    """Execute recursive search under query.root_dir with optional streaming callback."""
    results: list[SearchResult] = []
    root = Path(query.root_dir)
    if not root.is_dir():
        return results

    flags = 0 if query.case_sensitive else re.IGNORECASE
    name_re: Optional[re.Pattern[str]] = None
    content_re: Optional[re.Pattern[str]] = None
    if query.use_regex and query.name_pattern:
        try:
            name_re = re.compile(query.name_pattern, flags)
        except re.error:
            name_re = None
    if query.use_regex and query.content_pattern:
        try:
            content_re = re.compile(query.content_pattern, flags)
        except re.error:
            content_re = None

    root_depth = len(root.parts)

    for cur_root, dirs, files in os.walk(root, followlinks=False):
        if cancel_event and cancel_event.is_set():
            break

        cur_path = Path(cur_root)
        depth = len(cur_path.parts) - root_depth

        if not query.include_hidden:
            dirs[:] = [d for d in dirs if not d.startswith(".")]
        if query.max_depth is not None and depth >= query.max_depth:
            dirs[:] = []

        candidates: list[tuple[Path, bool]] = [(cur_path / d, True) for d in dirs] + [
            (cur_path / f, False) for f in files
        ]

        for item_path, is_dir in candidates:
            if cancel_event and cancel_event.is_set():
                return results
            if len(results) >= query.max_results:
                return results
            if not query.include_hidden and item_path.name.startswith("."):
                continue

            is_sym = item_path.is_symlink()
            if query.item_type == "files" and is_dir:
                continue
            if query.item_type == "dirs" and not is_dir:
                continue
            if query.item_type == "symlinks" and not is_sym:
                continue

            if not _match_name(item_path.name, query, name_re):
                continue

            try:
                st = item_path.lstat()
            except OSError:
                continue
            size = 0 if is_dir else st.st_size

            if query.min_size_bytes is not None and size < query.min_size_bytes:
                continue
            if query.max_size_bytes is not None and size > query.max_size_bytes:
                continue

            matched_line = ""
            if query.content_pattern:
                if is_dir or is_sym:
                    continue
                hit = _match_content(item_path, query, content_re)
                if hit is None:
                    continue
                matched_line = hit

            res = SearchResult(
                path=item_path,
                name=item_path.name,
                parent=item_path.parent,
                is_dir=is_dir,
                is_symlink=is_sym,
                size=size,
                mtime=st.st_mtime,
                matched_line=matched_line,
            )
            results.append(res)
            if on_result:
                on_result(res)

    return results
