"""Tests for core filesystem operations, conflict handling, and permissions."""

from __future__ import annotations

import os
import stat
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from dex_manager.core.fs_ops import (
    apply_permissions,
    compute_recursive_stats,
    copy_items,
    create_directory,
    create_empty_file,
    create_symlink,
    delete_permanently,
    duplicate_items,
    format_permissions,
    format_size,
    move_items,
    natural_sort_key,
    rename_item,
    scan_directory,
)


class TestFsOps(unittest.TestCase):
    def test_format_helpers(self) -> None:
        self.assertEqual(format_size(512), "512 B")
        self.assertEqual(format_size(2048), "2.0 KiB")
        self.assertTrue(format_permissions(0o100755).startswith("-rwxr-xr-x"))

    def test_crud_copy_move_duplicate_symlink(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            src_dir = create_directory(root, "src")
            dst_dir = create_directory(root, "dst")
            f1 = create_empty_file(src_dir, "alpha.txt", "hello")
            create_empty_file(src_dir, ".hidden", "secret")

            visible = scan_directory(src_dir, show_hidden=False)
            self.assertEqual([e.name for e in visible], ["alpha.txt"])
            all_entries = scan_directory(src_dir, show_hidden=True)
            self.assertEqual(len(all_entries), 2)

            # Copy and conflict auto-rename
            c1 = copy_items([f1], dst_dir)
            self.assertEqual(len(c1), 1)
            c2 = copy_items([f1], dst_dir, conflict_resolver=lambda _s, _d: "rename")
            self.assertEqual(c2[0][1].name, "alpha (copy).txt")

            # Duplicate & rename
            dups = duplicate_items([c1[0][1]])
            self.assertTrue(dups[0][1].exists())
            renamed = rename_item(dups[0][1], "beta.txt")
            self.assertEqual(renamed.name, "beta.txt")

            # Symlink
            lnk = create_symlink(renamed, dst_dir / "beta_link")
            self.assertTrue(lnk.is_symlink())
            self.assertEqual(os.readlink(lnk), str(renamed))

            # Move
            moved = move_items([renamed], src_dir)
            self.assertTrue((src_dir / "beta.txt").exists())
            self.assertEqual(moved[0][1], src_dir / "beta.txt")

            # Recursive stats
            sz, files, dirs = compute_recursive_stats([src_dir])
            self.assertEqual(dirs, 1)
            self.assertEqual(files, 3)
            self.assertGreater(sz, 0)

            # Delete permanently
            delete_permanently([lnk])
            self.assertFalse(lnk.exists() or lnk.is_symlink())

    def test_copy_and_move_reject_self_containment(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            parent = create_directory(root, "parent")
            child = create_directory(parent, "child")
            create_empty_file(child, "note.txt", "keep-safe")

            with self.assertRaises(ValueError):
                copy_items([parent], parent)
            with self.assertRaises(ValueError):
                copy_items([parent], child)
            with self.assertRaises(ValueError):
                move_items([parent], child)
            self.assertTrue((child / "note.txt").exists())

    def test_permissions_recursive(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            sub = create_directory(root, "pkg")
            f = create_empty_file(sub, "run.sh", "#!/bin/sh\n")
            count = apply_permissions(sub, 0o750, recursive=True)
            self.assertEqual(count, 2)
            self.assertEqual(stat.S_IMODE(f.stat().st_mode), 0o750)

    def test_natural_sort_key_ordering(self) -> None:
        names = ["item10.txt", "item2.txt", "item02.txt", "item1.txt", "alpha_a", "item1000000000000000000000.txt"]
        sorted_names = sorted(names, key=natural_sort_key)
        self.assertEqual(
            sorted_names[:4],
            ["alpha_a", "item1.txt", "item2.txt", "item02.txt"],
        )
        self.assertEqual(sorted_names[4], "item10.txt")
        self.assertEqual(sorted_names[5], "item1000000000000000000000.txt")
        self.assertEqual(natural_sort_key("File02"), natural_sort_key("file2"))


if __name__ == "__main__":
    unittest.main()
