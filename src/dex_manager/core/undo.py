"""Command-pattern Undo / Redo manager for reversible file operations."""

from __future__ import annotations

import os
import shutil
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Literal, Optional

from . import trash as trash_mod

UndoKind = Literal["rename", "bulk_rename", "move", "copy", "create", "trash"]


@dataclass(slots=True)
class UndoRecord:
    """Reversible filesystem action record."""

    kind: UndoKind
    description: str
    pairs: list[tuple[Path, Path]] = field(default_factory=list)
    trash_names: list[str] = field(default_factory=list)
    trash_root: Optional[Path] = None
    timestamp: str = field(default_factory=lambda: datetime.now().strftime("%H:%M:%S"))


class UndoManager:
    """Tracks undo/redo stacks for Nemo-style file operation reversal."""

    def __init__(self, max_history: int = 100) -> None:
        self._undo_stack: list[UndoRecord] = []
        self._redo_stack: list[UndoRecord] = []
        self._max_history = max_history

    def push(self, record: UndoRecord) -> None:
        self._undo_stack.append(record)
        self._redo_stack.clear()
        if len(self._undo_stack) > self._max_history:
            self._undo_stack.pop(0)

    def can_undo(self) -> bool:
        return bool(self._undo_stack)

    def can_redo(self) -> bool:
        return bool(self._redo_stack)

    def undo_label(self) -> str:
        return f"Undo {self._undo_stack[-1].description}" if self._undo_stack else "Undo"

    def redo_label(self) -> str:
        return f"Redo {self._redo_stack[-1].description}" if self._redo_stack else "Redo"

    def history(self) -> list[UndoRecord]:
        return list(reversed(self._undo_stack))

    def _safe_batch_rename(self, mapping: list[tuple[Path, Path]]) -> None:
        """Execute multi-file rename safely even if pairs form cycles."""
        staged: list[tuple[Path, Path]] = []
        for src, dst in mapping:
            if src == dst or not (src.exists() or src.is_symlink()):
                continue
            tmp = src.parent / f".dex_undo_{uuid.uuid4().hex[:10]}_{src.name}"
            os.rename(src, tmp)
            staged.append((tmp, dst))
        for tmp, dst in staged:
            os.rename(tmp, dst)

    def undo(self) -> Optional[UndoRecord]:
        if not self._undo_stack:
            return None
        rec = self._undo_stack.pop()

        if rec.kind in ("rename", "bulk_rename"):
            reverse_pairs = [(dst, src) for src, dst in reversed(rec.pairs)]
            self._safe_batch_rename(reverse_pairs)
        elif rec.kind == "move":
            for src, dst in reversed(rec.pairs):
                if dst.exists() or dst.is_symlink():
                    src.parent.mkdir(parents=True, exist_ok=True)
                    shutil.move(str(dst), str(src))
        elif rec.kind in ("copy", "create"):
            new_trash_names: list[str] = []
            for _, created_path in reversed(rec.pairs):
                if created_path.exists() or created_path.is_symlink():
                    item = trash_mod.trash_item(created_path, trash_root=rec.trash_root)
                    new_trash_names.append(item.trash_name)
            rec.trash_names = new_trash_names
        elif rec.kind == "trash":
            restored_pairs: list[tuple[Path, Path]] = []
            for tname in reversed(rec.trash_names):
                restored_to = trash_mod.restore_trash_item(tname, trash_root=rec.trash_root)
                restored_pairs.append((restored_to, restored_to))
            rec.pairs = restored_pairs

        self._redo_stack.append(rec)
        return rec

    def redo(self) -> Optional[UndoRecord]:
        if not self._redo_stack:
            return None
        rec = self._redo_stack.pop()

        if rec.kind in ("rename", "bulk_rename"):
            self._safe_batch_rename(rec.pairs)
        elif rec.kind == "move":
            for src, dst in rec.pairs:
                if src.exists() or src.is_symlink():
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    shutil.move(str(src), str(dst))
        elif rec.kind in ("copy", "create"):
            for tname in reversed(rec.trash_names):
                trash_mod.restore_trash_item(tname, trash_root=rec.trash_root, overwrite=True)
            rec.trash_names = []
        elif rec.kind == "trash":
            new_trash_names: list[str] = []
            for orig_path, _ in rec.pairs:
                if orig_path.exists() or orig_path.is_symlink():
                    item = trash_mod.trash_item(orig_path, trash_root=rec.trash_root)
                    new_trash_names.append(item.trash_name)
            rec.trash_names = new_trash_names

        self._undo_stack.append(rec)
        return rec
