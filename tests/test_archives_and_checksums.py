"""Tests for archives (zip/tar + traversal defense) and streaming checksums."""

from __future__ import annotations

import unittest
import zipfile
from pathlib import Path
from tempfile import TemporaryDirectory

from dex_manager.core.archives import create_archive, extract_archive, list_archive
from dex_manager.core.checksums import compute_checksum, verify_checksum


class TestArchivesAndChecksums(unittest.TestCase):
    def test_zip_and_targz_roundtrip_and_slip_protection(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = root / "bundle"
            src.mkdir()
            (src / "data.txt").write_text("dex-manager archive test", encoding="utf-8")

            zpath = create_archive([src], root / "out.zip", fmt="zip")
            self.assertTrue(zpath.is_file())
            listed = list_archive(zpath)
            self.assertTrue(any("data.txt" in e.name for e in listed))

            ext_dir = root / "extracted"
            extract_archive(zpath, ext_dir)
            self.assertEqual((ext_dir / "bundle" / "data.txt").read_text(encoding="utf-8"), "dex-manager archive test")

            tpath = create_archive([src], root / "out.tar.gz", fmt="tar.gz")
            ext_tar = root / "extracted_tar"
            extract_archive(tpath, ext_tar)
            self.assertTrue((ext_tar / "bundle" / "data.txt").is_file())

            # Zip Slip path traversal defense
            evil_zip = root / "evil.zip"
            with zipfile.ZipFile(evil_zip, "w") as zf:
                zf.writestr("../../outside.txt", "evil")
            with self.assertRaises(ValueError):
                extract_archive(evil_zip, root / "safe_dest")

    def test_checksums(self) -> None:
        with TemporaryDirectory() as tmp:
            f = Path(tmp) / "blob.bin"
            f.write_bytes(b"dex-manager-checksum-payload")
            sha = compute_checksum(f, "sha256")
            self.assertEqual(len(sha), 64)
            ok, actual = verify_checksum(f, sha.upper(), "sha256")
            self.assertTrue(ok)
            self.assertEqual(actual, sha)
            bad, _ = verify_checksum(f, "0" * 64, "sha256")
            self.assertFalse(bad)


if __name__ == "__main__":
    unittest.main()
