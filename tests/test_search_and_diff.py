"""Tests for recursive file/content search and text/folder diff engine."""

from __future__ import annotations

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from dex_manager.core.diff_engine import compare_directories, compare_text_files
from dex_manager.core.search import SearchQuery, run_search


class TestSearchAndDiff(unittest.TestCase):
    def test_search_glob_content_and_type(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            sub = root / "src"
            sub.mkdir()
            (sub / "app.py").write_text("def hello():\n    return 'dex-manager'\n", encoding="utf-8")
            (sub / "notes.md").write_text("# readme\n", encoding="utf-8")
            (root / ".secret").write_text("dex-manager", encoding="utf-8")

            hits = run_search(SearchQuery(root_dir=root, name_pattern="*.py", content_pattern="dex-manager"))
            self.assertEqual(len(hits), 1)
            self.assertEqual(hits[0].name, "app.py")
            self.assertIn("L2:", hits[0].matched_line)

            dirs_only = run_search(SearchQuery(root_dir=root, item_type="dirs"))
            self.assertEqual([d.name for d in dirs_only], ["src"])

    def test_file_and_folder_diff(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            d1 = root / "left"
            d2 = root / "right"
            d1.mkdir()
            d2.mkdir()
            f1 = d1 / "cfg.txt"
            f2 = d2 / "cfg.txt"
            f1.write_text("line1\nline2\n", encoding="utf-8")
            f2.write_text("line1\nline2_changed\n", encoding="utf-8")
            (d1 / "only_left.txt").write_text("x", encoding="utf-8")
            (d2 / "only_right.txt").write_text("y", encoding="utf-8")

            diff = compare_text_files(f1, f2)
            kinds = {d.kind for d in diff}
            self.assertIn("add", kinds)
            self.assertIn("delete", kinds)

            fdiff = compare_directories(d1, d2)
            statuses = {e.relative_path: e.status for e in fdiff}
            self.assertEqual(statuses["cfg.txt"], "size_diff")
            self.assertEqual(statuses["only_left.txt"], "left_only")
            self.assertEqual(statuses["only_right.txt"], "right_only")


if __name__ == "__main__":
    unittest.main()
