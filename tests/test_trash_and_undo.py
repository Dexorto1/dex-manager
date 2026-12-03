"""Tests for FreeDesktop Trash spec and Undo/Redo command stack."""

from __future__ import annotations

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from dex_manager.core.renamer import SearchReplaceRule, execute_renames, preview_renames
from dex_manager.core.trash import count_trash_items, empty_trash, list_trash, restore_trash_item, trash_item
from dex_manager.core.undo import UndoManager, UndoRecord


class TestTrashAndUndo(unittest.TestCase):
    def test_trash_spec_lifecycle(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            trash_root = root / "Trash"
            self.assertEqual(count_trash_items(trash_root=trash_root), 0)
            work = root / "work"
            work.mkdir()
            f = work / "notes.txt"
            f.write_text("important data", encoding="utf-8")

            titem = trash_item(f, trash_root=trash_root)
            self.assertEqual(count_trash_items(trash_root=trash_root), 1)
            self.assertFalse(f.exists())
            self.assertTrue(titem.files_path.exists())
            self.assertTrue(titem.info_path.is_file())
            info_txt = titem.info_path.read_text(encoding="utf-8")
            self.assertIn("[Trash Info]", info_txt)
            self.assertIn("DeletionDate=", info_txt)

            items = list_trash(trash_root=trash_root)
            self.assertEqual(len(items), 1)
            self.assertEqual(items[0].original_path, f)

            restored = restore_trash_item(titem.trash_name, trash_root=trash_root)
            self.assertEqual(restored, f)
            self.assertEqual(f.read_text(encoding="utf-8"), "important data")
            self.assertEqual(list_trash(trash_root=trash_root), [])
            self.assertEqual(count_trash_items(trash_root=trash_root), 0)

            # Re-trash & empty
            trash_item(f, trash_root=trash_root)
            removed_cnt = empty_trash(trash_root=trash_root)
            self.assertEqual(removed_cnt, 1)
            self.assertEqual(list_trash(trash_root=trash_root), [])
            self.assertEqual(count_trash_items(trash_root=trash_root), 0)

    def test_undo_redo_bulk_rename_and_trash(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            trash_root = root / "Trash"
            a = root / "a.txt"
            b = root / "b.txt"
            a.write_text("A", encoding="utf-8")
            b.write_text("B", encoding="utf-8")

            undo = UndoManager()
            previews = preview_renames([a, b], SearchReplaceRule(pattern="a", replacement="c"), scope="name_only")
            pairs = execute_renames(previews)
            undo.push(UndoRecord("bulk_rename", "Rename a->c", pairs=pairs))
            self.assertTrue((root / "c.txt").exists())
            self.assertFalse(a.exists())

            undo.undo()
            self.assertTrue(a.exists())
            self.assertFalse((root / "c.txt").exists())

            undo.redo()
            self.assertTrue((root / "c.txt").exists())

            # Undo trash
            titem = trash_item(b, trash_root=trash_root)
            undo.push(UndoRecord("trash", "Trash b.txt", pairs=[(b, b)], trash_names=[titem.trash_name], trash_root=trash_root))
            self.assertFalse(b.exists())
            undo.undo()
            self.assertTrue(b.exists())
            undo.redo()
            self.assertFalse(b.exists())


if __name__ == "__main__":
    unittest.main()
