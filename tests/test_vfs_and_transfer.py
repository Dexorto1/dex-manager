"""Tests for TransferMeter (rate, ETA, progress) and VFS URI / HTTP download / FTP list parsing."""

from __future__ import annotations

import functools
import http.server
import threading
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from dex_manager.core.transfer import TransferMeter, TransferProgress, format_eta, format_rate
from dex_manager.core.vfs import (
    _parse_ftp_list_line,
    download_url_to_dir,
    is_vfs_uri,
    join_vfs_uri,
    parent_vfs_uri,
    parse_vfs_uri,
)


class TestVFSAndTransfer(unittest.TestCase):
    def test_transfer_meter_rate_and_eta(self) -> None:
        self.assertTrue(hasattr(TransferProgress, "__slots__"))
        meter = TransferMeter(start_time=100.0)
        snap1 = meter.sample(5 * 1024 * 1024, 20 * 1024 * 1024, "archive.tar.gz", now=101.0)
        self.assertEqual(snap1.percent, 25)
        self.assertGreater(snap1.rate_bps, 4 * 1024 * 1024)
        self.assertIsNotNone(snap1.eta_seconds)
        self.assertIn("remaining", format_eta(snap1.eta_seconds))
        self.assertIn("/s", format_rate(snap1.rate_bps))

        snap2 = meter.sample(20 * 1024 * 1024, 20 * 1024 * 1024, "archive.tar.gz", now=104.0)
        self.assertEqual(snap2.percent, 100)

    def test_vfs_uri_parsing_and_list_line(self) -> None:
        self.assertTrue(is_vfs_uri("ftp://user@files.example.com:2121/pub/iso"))
        self.assertTrue(is_vfs_uri("cloud://gdrive/Work"))
        self.assertFalse(is_vfs_uri("/home/user"))

        parsed = parse_vfs_uri("ftp://dex:pw@example.org:2121/docs/2026")
        self.assertEqual(parsed.scheme, "ftp")
        self.assertEqual(parsed.host, "example.org")
        self.assertEqual(parsed.port, 2121)
        self.assertEqual(parsed.username, "dex")
        self.assertEqual(parsed.remote_path, "/docs/2026")

        joined = join_vfs_uri("ftp://example.org/docs/", "spec.pdf")
        self.assertEqual(joined, "ftp://example.org/docs/spec.pdf")
        self.assertEqual(parent_vfs_uri(joined), "ftp://example.org/docs")

        entry = _parse_ftp_list_line(
            "-rw-r--r-- 1 ftp ftp 4096 Dec 02 06:00 release.tar.gz",
            "ftp://example.org/pub",
        )
        self.assertIsNotNone(entry)
        assert entry is not None
        self.assertEqual(entry.name, "release.tar.gz")
        self.assertEqual(entry.size, 4096)
        self.assertFalse(entry.is_dir)
        self.assertEqual(entry.uri, "ftp://example.org/pub/release.tar.gz")
        self.assertEqual(entry.target_str, "ftp://example.org/pub/release.tar.gz")

        sub_dir = _parse_ftp_list_line(
            "drwxr-xr-x 2 ftp ftp 0 Dec 02 06:00 sub",
            "ftp://example.org/pub",
        )
        self.assertIsNotNone(sub_dir)
        assert sub_dir is not None
        self.assertTrue(sub_dir.is_dir)
        self.assertEqual(sub_dir.uri, "ftp://example.org/pub/sub")
        self.assertEqual(sub_dir.target_str, "ftp://example.org/pub/sub")

    def test_http_download_progress_stream(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            serve_dir = root / "srv"
            dst_dir = root / "dl"
            serve_dir.mkdir()
            payload = b"dex-manager-transfer-payload-" * 5000
            (serve_dir / "package.bin").write_bytes(payload)

            handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(serve_dir))
            # Silence HTTP access log in test output
            handler_cls = type(
                "QuietHandler",
                (http.server.SimpleHTTPRequestHandler,),
                {"log_message": lambda *args: None},
            )
            srv = http.server.ThreadingHTTPServer(
                ("127.0.0.1", 0),
                functools.partial(handler_cls, directory=str(serve_dir)),
            )
            port = srv.server_address[1]
            th = threading.Thread(target=srv.serve_forever, daemon=True)
            th.start()
            try:
                events: list[tuple[int, int, str]] = []
                out = download_url_to_dir(
                    f"http://127.0.0.1:{port}/package.bin",
                    dst_dir,
                    on_progress=lambda d, t, n: events.append((d, t, n)),
                )
                self.assertTrue(out.is_file())
                self.assertEqual(out.read_bytes(), payload)
                self.assertTrue(events)
                self.assertEqual(events[-1][0], len(payload))
            finally:
                srv.shutdown()
                srv.server_close()


if __name__ == "__main__":
    unittest.main()
