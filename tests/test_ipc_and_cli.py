"""Tests for single-instance application IPC socket server/client and app CLI flags."""

from __future__ import annotations

import threading
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from dex_manager.app import parse_args
from dex_manager.core.ipc import AppIPCClient, AppIPCServer


class TestAppIPCAndCLI(unittest.TestCase):
    def test_cli_app_lifecycle_flags(self) -> None:
        ns = parse_args(["--new-window", "--split", "/tmp"])
        self.assertTrue(ns.new_window)
        self.assertTrue(ns.split)
        self.assertFalse(ns.daemon)
        self.assertFalse(ns.quit)

        ns_daemon = parse_args(["--daemon"])
        self.assertTrue(ns_daemon.daemon)

        ns_quit = parse_args(["--quit"])
        self.assertTrue(ns_quit)

    def test_ipc_server_and_client_roundtrip(self) -> None:
        with TemporaryDirectory() as tmp:
            sock_path = Path(tmp) / "dex-manager-test.sock"
            received: list[dict[str, object]] = []
            event = threading.Event()

            def on_msg(msg: dict[str, object]) -> None:
                received.append(msg)
                event.set()

            srv = AppIPCServer(on_msg, socket_path=sock_path)
            self.assertTrue(srv.start())
            try:
                client = AppIPCClient(socket_path=sock_path)
                sent = client.send_command("open", paths=["/tmp"], new_window=True, split=True)
                self.assertTrue(sent)
                self.assertTrue(event.wait(timeout=2.0))
                self.assertEqual(received[0]["action"], "open")
                self.assertEqual(received[0]["paths"], ["/tmp"])
                self.assertTrue(received[0]["new_window"])
                self.assertTrue(received[0]["split"])
            finally:
                srv.stop()
            self.assertFalse(sock_path.exists())


if __name__ == "__main__":
    unittest.main()
