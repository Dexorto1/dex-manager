"""Tests for bookmarks, starred items, mounts parsing, and Thunar Custom Actions."""

from __future__ import annotations

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from dex_manager.core.bookmarks import BookmarkStore, StarredStore
from dex_manager.core.custom_actions import CustomAction, CustomActionManager, expand_command
from dex_manager.core.mounts import list_mounted_devices, parse_udisks_mount_output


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

    def test_unmounted_partitions_usb_pendrives_and_udisks_parser(self) -> None:
        with TemporaryDirectory() as tmp:
            mounts = Path(tmp) / "mounts"
            mounts.write_text("/dev/nvme0n1p2 / ext4 rw 0 0\n", encoding="utf-8")

            lsblk_sample = {
                "blockdevices": [
                    {
                        "name": "nvme0n1",
                        "kname": "nvme0n1",
                        "path": "/dev/nvme0n1",
                        "type": "disk",
                        "rm": False,
                        "hotplug": False,
                        "tran": "nvme",
                        "children": [
                            {
                                "name": "nvme0n1p1",
                                "kname": "nvme0n1p1",
                                "path": "/dev/nvme0n1p1",
                                "type": "part",
                                "fstype": "vfat",
                                "label": "EFI",
                                "partlabel": "EFI System Partition",
                                "size": 536870912,
                                "mountpoint": "/boot/efi",
                            },
                            {
                                "name": "nvme0n1p2",
                                "kname": "nvme0n1p2",
                                "path": "/dev/nvme0n1p2",
                                "type": "part",
                                "fstype": "ext4",
                                "label": "LinuxRoot",
                                "size": 250000000000,
                                "mountpoint": "/",
                            },
                            {
                                "name": "nvme0n1p3",
                                "kname": "nvme0n1p3",
                                "path": "/dev/nvme0n1p3",
                                "type": "part",
                                "fstype": "ntfs",
                                "label": "Windows Data",
                                "size": 500000000000,
                                "mountpoint": None,
                            },
                            {
                                "name": "nvme0n1p4",
                                "kname": "nvme0n1p4",
                                "path": "/dev/nvme0n1p4",
                                "type": "part",
                                "fstype": "swap",
                                "size": 8000000000,
                                "mountpoint": None,
                            },
                        ],
                    },
                    {
                        "name": "sdb",
                        "kname": "sdb",
                        "path": "/dev/sdb",
                        "type": "disk",
                        "rm": "0",
                        "hotplug": "1",
                        "tran": "usb",
                        "children": [
                            {
                                "name": "sdb1",
                                "kname": "sdb1",
                                "path": "/dev/sdb1",
                                "type": "part",
                                "fstype": "exfat",
                                "label": "Pendrive 64G",
                                "size": 64000000000,
                                "rm": "0",
                                "mountpoint": None,
                            }
                        ],
                    },
                    {
                        "name": "sdc",
                        "kname": "sdc",
                        "path": "/dev/sdc",
                        "type": "disk",
                        "rm": True,
                        "hotplug": True,
                        "tran": "usb",
                        "fstype": "vfat",
                        "label": "Superfloppy USB",
                        "size": 16000000000,
                        "mountpoint": None,
                    },
                ]
            }

            devs = list_mounted_devices(proc_mounts_path=mounts, lsblk_data=lsblk_sample)
            by_dev = {d.device: d for d in devs}
            self.assertIn("/dev/nvme0n1p2", by_dev)
            self.assertNotIn("/dev/nvme0n1p1", by_dev)
            self.assertNotIn("/dev/nvme0n1p4", by_dev)

            self.assertIn("/dev/nvme0n1p3", by_dev)
            win = by_dev["/dev/nvme0n1p3"]
            self.assertFalse(win.is_mounted)
            self.assertFalse(win.is_removable)
            self.assertEqual(win.label, "Windows Data")

            self.assertIn("/dev/sdb1", by_dev)
            usb1 = by_dev["/dev/sdb1"]
            self.assertFalse(usb1.is_mounted)
            self.assertTrue(usb1.is_removable)
            self.assertEqual(usb1.label, "Pendrive 64G")

            self.assertIn("/dev/sdc", by_dev)
            usb2 = by_dev["/dev/sdc"]
            self.assertFalse(usb2.is_mounted)
            self.assertTrue(usb2.is_removable)
            self.assertEqual(usb2.label, "Superfloppy USB")

        self.assertEqual(
            parse_udisks_mount_output("Mounted /dev/sdb1 at /media/user/My USB."),
            Path("/media/user/My USB"),
        )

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
