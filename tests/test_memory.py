"""Tests for minimal-RAM helpers, slotted core dataclasses, bounded caches, and fast MIME/Git paths."""

from __future__ import annotations

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from dex_manager.core.archives import ArchiveEntry
from dex_manager.core.bookmarks import PlaceEntry, RecentEntry
from dex_manager.core.config import AppConfig, FolderViewState
from dex_manager.core.custom_actions import CustomAction
from dex_manager.core.diff_engine import DiffLine, FolderDiffEntry
from dex_manager.core.font_resolver import FontSpec
from dex_manager.core.fs_ops import FileEntry
from dex_manager.core.memory import BoundedCache, format_rss_mib, get_rss_bytes, trim_process_memory
from dex_manager.core.metadata import DesktopApp, detect_git_summary, guess_mime_type
from dex_manager.core.mounts import MountDevice
from dex_manager.core.renamer import RenamePreview
from dex_manager.core.search import SearchQuery, SearchResult
from dex_manager.core.theme import ThemePalette
from dex_manager.core.trash import TrashItem
from dex_manager.core.undo import UndoRecord


class TestMemoryAndFastPaths(unittest.TestCase):
    def test_slotted_core_dataclasses_omit_instance_dict(self) -> None:
        slotted_types = (
            ArchiveEntry,
            PlaceEntry,
            RecentEntry,
            FolderViewState,
            AppConfig,
            CustomAction,
            DiffLine,
            FolderDiffEntry,
            FontSpec,
            FileEntry,
            DesktopApp,
            MountDevice,
            RenamePreview,
            SearchQuery,
            SearchResult,
            ThemePalette,
            TrashItem,
            UndoRecord,
        )
        for cls in slotted_types:
            self.assertTrue(hasattr(cls, "__slots__"), f"{cls.__name__} missing __slots__")

    def test_bounded_cache_eviction(self) -> None:
        cache: BoundedCache[str, int] = BoundedCache(max_items=3)
        cache.put("a", 1)
        cache.put("b", 2)
        cache.put("c", 3)
        self.assertEqual(cache.get("a"), 1)  # touch 'a' so 'b' is oldest
        cache.put("d", 4)
        self.assertEqual(len(cache), 3)
        self.assertIsNone(cache.get("b"))
        self.assertEqual(cache.get("a"), 1)
        cache.clear()
        self.assertEqual(len(cache), 0)

    def test_rss_telemetry_and_trim(self) -> None:
        rss = get_rss_bytes()
        self.assertGreater(rss, 0)
        badge = format_rss_mib()
        self.assertTrue(badge.startswith("RAM: ") and badge.endswith(" MiB"))
        # Calling trim_process_memory must never raise
        trim_process_memory()

    def test_fast_mime_and_zero_spawn_git_summary(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            md = root / "notes.md"
            md.write_text("# test", encoding="utf-8")
            self.assertEqual(guess_mime_type(md, allow_subprocess=False), "text/markdown")

            # Non-git directory returns None without spawning subprocesses
            self.assertIsNone(detect_git_summary(root))

            # Synthetic .git/HEAD returns branch purely in Python
            git_dir = root / ".git"
            git_dir.mkdir()
            (git_dir / "HEAD").write_text("ref: refs/heads/main\n", encoding="utf-8")
            self.assertEqual(detect_git_summary(root, check_dirty=False), "git:main")


if __name__ == "__main__":
    unittest.main()
