"""Thunar-inspired Bulk Renamer engine with live preview and collision detection."""

from __future__ import annotations

import os
import re
import uuid
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Iterable, Literal, Union

RenameScope = Literal["name_only", "ext_only", "both"]


@dataclass(frozen=True, slots=True)
class SearchReplaceRule:
    pattern: str
    replacement: str = ""
    use_regex: bool = False
    case_sensitive: bool = False
    replace_all: bool = True


@dataclass(frozen=True, slots=True)
class InsertOverwriteRule:
    mode: Literal["insert", "overwrite"] = "insert"
    text: str = ""
    position: int = 0
    from_end: bool = False


@dataclass(frozen=True, slots=True)
class RemoveCharsRule:
    start: int = 0
    count: int = 1
    from_end: bool = False


@dataclass(frozen=True, slots=True)
class NumberingRule:
    mode: Literal["prefix", "suffix", "replace"] = "suffix"
    start: int = 1
    step: int = 1
    padding: int = 3
    separator: str = "_"
    base_text: str = ""


@dataclass(frozen=True, slots=True)
class CaseRule:
    case_mode: Literal["lower", "upper", "title", "sentence", "snake", "camel"] = "lower"


@dataclass(frozen=True, slots=True)
class DateTimeRule:
    source: Literal["mtime", "ctime", "now"] = "mtime"
    fmt: str = "%Y-%m-%d"
    position: Literal["prefix", "suffix"] = "prefix"
    separator: str = "_"


RenameRule = Union[
    SearchReplaceRule,
    InsertOverwriteRule,
    RemoveCharsRule,
    NumberingRule,
    CaseRule,
    DateTimeRule,
]


@dataclass(frozen=True, slots=True)
class RenamePreview:
    src: Path
    old_name: str
    new_name: str
    dst: Path
    changed: bool
    conflict: str = ""


def _split_name_ext(path: Path) -> tuple[str, str]:
    """Split filename into (stem, ext_with_dot) respecting directories & dotfiles."""
    name = path.name
    if path.is_dir():
        return name, ""
    if name.startswith(".") and name.count(".") == 1:
        return name, ""
    idx = name.rfind(".")
    if idx <= 0:
        return name, ""
    return name[:idx], name[idx:]


def _apply_case(text: str, mode: str) -> str:
    if mode == "lower":
        return text.lower()
    if mode == "upper":
        return text.upper()
    if mode == "title":
        return text.title()
    if mode == "sentence":
        return text[:1].upper() + text[1:].lower() if text else ""
    if mode == "snake":
        s = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", text)
        s = re.sub(r"[\s\-]+", "_", s)
        s = re.sub(r"_+", "_", s).strip("_")
        return s.lower()
    if mode == "camel":
        words = [w for w in re.split(r"[\s_\-]+", text) if w]
        if not words:
            return ""
        return words[0].lower() + "".join(w[:1].upper() + w[1:].lower() for w in words[1:])
    return text


def _transform_part(text: str, rule: RenameRule, idx: int, src: Path) -> str:
    if isinstance(rule, SearchReplaceRule):
        if not rule.pattern:
            return text
        flags = 0 if rule.case_sensitive else re.IGNORECASE
        if rule.use_regex:
            try:
                count = 0 if rule.replace_all else 1
                return re.sub(rule.pattern, rule.replacement, text, count=count, flags=flags)
            except re.error:
                return text
        escaped = re.escape(rule.pattern)
        count = 0 if rule.replace_all else 1
        return re.sub(escaped, lambda _: rule.replacement, text, count=count, flags=flags)

    if isinstance(rule, InsertOverwriteRule):
        pos = max(0, rule.position)
        insert_at = max(0, len(text) - pos) if rule.from_end else min(len(text), pos)
        if rule.mode == "overwrite":
            end_at = min(len(text), insert_at + len(rule.text))
            return text[:insert_at] + rule.text + text[end_at:]
        return text[:insert_at] + rule.text + text[insert_at:]

    if isinstance(rule, RemoveCharsRule):
        if rule.count <= 0 or not text:
            return text
        start = max(0, rule.start)
        if rule.from_end:
            end_idx = max(0, len(text) - start)
            start_idx = max(0, end_idx - rule.count)
        else:
            start_idx = min(len(text), start)
            end_idx = min(len(text), start_idx + rule.count)
        return text[:start_idx] + text[end_idx:]

    if isinstance(rule, NumberingRule):
        num_val = rule.start + idx * rule.step
        num_str = str(num_val).zfill(max(1, rule.padding))
        if rule.mode == "replace":
            base = rule.base_text
            return f"{base}{rule.separator if base else ''}{num_str}"
        if rule.mode == "prefix":
            return f"{num_str}{rule.separator}{text}" if text else num_str
        return f"{text}{rule.separator}{num_str}" if text else num_str

    if isinstance(rule, CaseRule):
        return _apply_case(text, rule.case_mode)

    if isinstance(rule, DateTimeRule):
        try:
            if rule.source == "now":
                dt = datetime.now()
            elif rule.source == "ctime":
                dt = datetime.fromtimestamp(src.lstat().st_ctime)
            else:
                dt = datetime.fromtimestamp(src.lstat().st_mtime)
            stamp = dt.strftime(rule.fmt)
        except Exception:
            stamp = datetime.now().strftime("%Y-%m-%d")
        if rule.position == "prefix":
            return f"{stamp}{rule.separator}{text}" if text else stamp
        return f"{text}{rule.separator}{stamp}" if text else stamp

    return text


def preview_renames(
    paths: Iterable[Path],
    rule: RenameRule,
    scope: RenameScope = "name_only",
) -> list[RenamePreview]:
    """Compute target filenames and validate collisions for a batch rename."""
    src_list = [Path(p) for p in paths]
    raw_results: list[tuple[Path, str, Path]] = []

    for idx, src in enumerate(src_list):
        stem, ext = _split_name_ext(src)
        if scope == "both":
            new_name = _transform_part(src.name, rule, idx, src)
        elif scope == "ext_only":
            ext_body = ext[1:] if ext.startswith(".") else ext
            new_ext_body = _transform_part(ext_body, rule, idx, src)
            new_ext = f".{new_ext_body}" if new_ext_body else ""
            new_name = f"{stem}{new_ext}"
        else:
            new_stem = _transform_part(stem, rule, idx, src)
            new_name = f"{new_stem}{ext}"

        new_name = new_name.replace("/", "_").replace("\0", "")
        if not new_name:
            new_name = src.name
        raw_results.append((src, new_name, src.parent / new_name))

    src_set = {p.resolve() for p in src_list}
    dst_counts: dict[Path, int] = {}
    for _, _, dst in raw_results:
        res_dst = dst.parent.resolve() / dst.name
        dst_counts[res_dst] = dst_counts.get(res_dst, 0) + 1

    previews: list[RenamePreview] = []
    for src, new_name, dst in raw_results:
        changed = new_name != src.name
        conflict = ""
        res_dst = dst.parent.resolve() / dst.name
        if new_name in (".", ".."):
            conflict = "Reserved filename"
        elif dst_counts.get(res_dst, 0) > 1:
            conflict = "Duplicate target name in batch"
        elif changed and (dst.exists() or dst.is_symlink()) and res_dst not in src_set:
            conflict = "Target already exists on disk"

        previews.append(
            RenamePreview(
                src=src,
                old_name=src.name,
                new_name=new_name,
                dst=dst,
                changed=changed,
                conflict=conflict,
            )
        )
    return previews


def execute_renames(previews: Iterable[RenamePreview]) -> list[tuple[Path, Path]]:
    """Execute conflict-free renames atomically via temp stage. Returns [(old, new), ...]."""
    todo = [p for p in previews if p.changed]
    conflicts = [p for p in todo if p.conflict]
    if conflicts:
        raise FileExistsError(f"Cannot rename with conflicts: {conflicts[0].conflict} ({conflicts[0].new_name})")

    staged: list[tuple[Path, Path, Path]] = []
    for item in todo:
        tmp = item.src.parent / f".dex_ren_{uuid.uuid4().hex[:10]}_{item.src.name}"
        os.rename(item.src, tmp)
        staged.append((item.src, tmp, item.dst))

    completed: list[tuple[Path, Path]] = []
    try:
        for orig_src, tmp, dst in staged:
            os.rename(tmp, dst)
            completed.append((orig_src, dst))
    except Exception:
        # Roll back already renamed and still staged items on partial failure
        for orig_src, dst in reversed(completed):
            if dst.exists() or dst.is_symlink():
                os.rename(dst, orig_src)
        for orig_src, tmp, _ in staged:
            if tmp.exists() or tmp.is_symlink():
                os.rename(tmp, orig_src)
        raise

    return completed
