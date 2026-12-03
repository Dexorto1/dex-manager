"""Tests for minimal-RAM helpers, slotted core dataclasses, bounded caches, and fast MIME/Git paths."""

from __future__ import annotations

import gc
import os
import subprocess
import sys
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
from dex_manager.core.memory import (
    BoundedCache,
    configure_low_ram_allocator,
    format_rss_mib,
    get_rss_bytes,
    trim_process_memory,
)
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

        byte_cache: BoundedCache[str, bytes] = BoundedCache(max_items=10, max_bytes=1024)
        byte_cache.put("k1", b"x" * 600, cost_bytes=600)
        byte_cache.put("k2", b"y" * 600, cost_bytes=600)
        self.assertIsNone(byte_cache.get("k1"))
        self.assertIsNotNone(byte_cache.get("k2"))
        self.assertLessEqual(byte_cache.current_bytes, 1024)
        byte_cache.put("too_big", b"z" * 2048, cost_bytes=2048)
        self.assertIsNone(byte_cache.get("too_big"))

    def test_allocator_and_lazy_stdlib_imports(self) -> None:
        configure_low_ram_allocator()
        self.assertEqual(gc.get_threshold()[:2], (250, 5))
        env = dict(os.environ)
        env["PYTHONPATH"] = str(Path(__file__).resolve().parents[1] / "src")
        proc = subprocess.run(
            [
                sys.executable,
                "-B",
                "-OO",
                "-c",
                (
                    "import sys; from pathlib import Path; "
                    "import dex_manager.core.vfs, dex_manager.core.archives, dex_manager.core.metadata, "
                    "dex_manager.core.bookmarks, dex_manager.core.custom_actions, dex_manager.core.font_resolver; "
                    "assert dex_manager.core.metadata.guess_mime_type(Path('demo.py')) == 'text/x-python'; "
                    "assert dex_manager.core.metadata.guess_mime_type(Path('photo.png')) == 'image/png'; "
                    "assert 'ftplib' not in sys.modules; "
                    "assert 'tarfile' not in sys.modules; "
                    "assert 'zipfile' not in sys.modules; "
                    "assert 'configparser' not in sys.modules; "
                    "assert 'mimetypes' not in sys.modules; "
                    "assert 'xml.etree.ElementTree' not in sys.modules"
                ),
            ],
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)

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
