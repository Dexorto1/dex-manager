"""Tests for Thunar Bulk Renamer rules, scopes, collision detection, and cyclic renames."""

from __future__ import annotations

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from dex_manager.core.renamer import (
    CaseRule,
    DateTimeRule,
    InsertOverwriteRule,
    NumberingRule,
    RemoveCharsRule,
    SearchReplaceRule,
    execute_renames,
    preview_renames,
)


class TestBulkRenamer(unittest.TestCase):
    def test_all_rules_and_scopes(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            p1 = root / "myReport 1.TXT"
            p2 = root / "myReport 2.TXT"
            p1.write_text("1", encoding="utf-8")
            p2.write_text("2", encoding="utf-8")

            # Case ext_only
            prev = preview_renames([p1, p2], CaseRule("lower"), scope="ext_only")
            self.assertEqual([x.new_name for x in prev], ["myReport 1.txt", "myReport 2.txt"])

            # Search & replace regex
            prev2 = preview_renames([p1, p2], SearchReplaceRule(r"\s+", "_", use_regex=True), scope="name_only")
            self.assertEqual([x.new_name for x in prev2], ["myReport_1.TXT", "myReport_2.TXT"])

            # Insert from end
            prev3 = preview_renames([p1], InsertOverwriteRule("insert", "_v2", 0, from_end=True), scope="name_only")
            self.assertEqual(prev3[0].new_name, "myReport 1_v2.TXT")

            # Remove chars
            prev4 = preview_renames([p1], RemoveCharsRule(start=0, count=2, from_end=False), scope="name_only")
            self.assertEqual(prev4[0].new_name, "Report 1.TXT")

            # Numbering replace
            prev5 = preview_renames([p1, p2], NumberingRule("replace", start=10, step=5, padding=3, base_text="Doc"), scope="name_only")
            self.assertEqual([x.new_name for x in prev5], ["Doc_010.TXT", "Doc_015.TXT"])

            # Date/Time prefix
            prev6 = preview_renames([p1], DateTimeRule("mtime", "%Y", "prefix", "-"), scope="name_only")
            self.assertRegex(prev6[0].new_name, r"^\d{4}-myReport 1\.TXT$")

    def test_collision_detection_and_cyclic_swap(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            f1 = root / "a.txt"
            f2 = root / "b.txt"
            f1.write_text("content-a", encoding="utf-8")
            f2.write_text("content-b", encoding="utf-8")

            # Batch collision
            bad = preview_renames([f1, f2], NumberingRule("replace", start=1, padding=1, base_text="same"), scope="name_only")
            # Different numbers -> no conflict; force collision with SearchReplace
            coll = preview_renames([f1, f2], SearchReplaceRule("b", "a"), scope="name_only")
            self.assertTrue(all(c.conflict for c in coll))
            with self.assertRaises(FileExistsError):
                execute_renames(coll)

            # Cyclic rename a.txt <-> b.txt (by regex swap on synthetic case or custom previews)
            p_swap = [
                preview_renames([f1], SearchReplaceRule("a", "b"), scope="name_only")[0],
                preview_renames([f2], SearchReplaceRule("b", "a"), scope="name_only")[0],
            ]
            # Clear disk-check false positive manually since both are in batch
            from dex_manager.core.renamer import RenamePreview
            cyclic = [
                RenamePreview(f1, "a.txt", "b.txt", f2, True, ""),
                RenamePreview(f2, "b.txt", "a.txt", f1, True, ""),
            ]
            execute_renames(cyclic)
            self.assertEqual(f1.read_text(encoding="utf-8"), "content-b")
            self.assertEqual(f2.read_text(encoding="utf-8"), "content-a")


if __name__ == "__main__":
    unittest.main()
