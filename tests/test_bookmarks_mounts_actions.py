"""Tests for bookmarks, starred items, mounts parsing, and Thunar Custom Actions."""

from __future__ import annotations

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from dex_manager.core.bookmarks import BookmarkStore, StarredStore
from dex_manager.core.custom_actions import CustomAction, CustomActionManager, expand_command
from dex_manager.core.mounts import list_mounted_devices


class TestBookmarksMountsActions(unittest.TestCase):
    def test_bookmarks_and_starred(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            bm = BookmarkStore(root / "bookmarks.json")
            target = root / "Projects"
            target.mkdir()
            bm.add(str(target), label="Projects")
            self.assertEqual(len(bm.list()), 1)
            bm.rename(str(target.resolve()), "My Projects")
            self.assertEqual(bm.list()[0].label, "My Projects")
            self.assertTrue(bm.remove(str(target.resolve())))

            st = StarredStore(root / "starred.json")
            self.assertTrue(st.toggle(target))
            self.assertTrue(st.is_starred(target))
            self.assertEqual(st.list_existing(), [target])
            self.assertFalse(st.toggle(target))

    def test_mounts_parser(self) -> None:
        with TemporaryDirectory() as tmp:
            mounts = Path(tmp) / "mounts"
            mounts.write_text(
                "proc /proc proc rw 0 0\n"
                "/dev/nvme0n1p2 / ext4 rw 0 0\n"
                "/dev/sdb1 /media/dex/USB\\040Drive vfat rw 0 0\n"
                "/dev/loop1 /snap/core26/1 squashfs ro 0 0\n",
                encoding="utf-8",
            )
            devs = list_mounted_devices(proc_mounts_path=mounts)
            paths = [str(d.mountpoint) for d in devs]
            self.assertIn("/", paths)
            self.assertIn("/media/dex/USB Drive", paths)
            self.assertNotIn("/proc", paths)
            self.assertNotIn("/snap/core26/1", paths)
            usb = [d for d in devs if str(d.mountpoint) == "/media/dex/USB Drive"][0]
            self.assertTrue(usb.is_removable)

    def test_custom_actions_expansion_and_uca_import(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            f1 = root / "hello world.py"
            f1.write_text("print(1)\n", encoding="utf-8")
            cmd = expand_command("python3 %f && echo %n in %d", [f1])
            self.assertIn(f"'{f1}'", cmd)
            self.assertIn("'hello world.py'", cmd)

            mgr = CustomActionManager(root / "actions.json")
            matched = mgr.matching_for([f1])
            self.assertTrue(any(a.name == "Make Executable (chmod +x)" for a in matched))

            uca = root / "uca.xml"
            uca.write_text(
                "<actions><action><name>Inspect Line Count</name>"
                "<command>wc -l %F</command><patterns>*.py</patterns>"
                "<text-files/></action></actions>",
                encoding="utf-8",
            )
            cnt = mgr.import_thunar_uca_xml(uca)
            self.assertEqual(cnt, 1)
            act = [a for a in mgr.list() if a.name == "Inspect Line Count"][0]
            self.assertTrue(act.matches([f1]))


if __name__ == "__main__":
    unittest.main()
