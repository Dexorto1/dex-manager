"""Single-instance Unix domain socket IPC for Dex Manager desktop app lifecycle.

Allows `dex-manager [paths]` to reuse an already-running process (opening a new
window or tab and raising the application), and supports `--daemon` and `--quit`
semantics matching Thunar and Nemo.
"""

from __future__ import annotations

import json
import os
import socket
import threading
from pathlib import Path
from typing import Callable, Optional


def default_socket_path() -> Path:
    runtime_dir = os.environ.get("XDG_RUNTIME_DIR")
    if runtime_dir and Path(runtime_dir).is_dir():
        return Path(runtime_dir) / "dex-manager.sock"
    return Path(f"/tmp/dex-manager-{os.getuid()}.sock")


class AppIPCClient:
    """Sends commands to a running Dex Manager application instance."""

    def __init__(self, socket_path: Optional[Path] = None) -> None:
        self.socket_path = socket_path or default_socket_path()

    def send_command(
        self,
        action: str,
        *,
        paths: Optional[list[str]] = None,
        new_window: bool = False,
        split: bool = False,
        timeout: float = 1.0,
    ) -> bool:
        if not self.socket_path.exists():
            return False
        payload = json.dumps({
            "action": action,
            "paths": paths or [],
            "new_window": new_window,
            "split": split,
        }).encode("utf-8")
        try:
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
                sock.settimeout(timeout)
                sock.connect(str(self.socket_path))
                sock.sendall(payload + b"\n")
                ack = sock.recv(64)
                return b"OK" in ack
        except OSError:
            return False


class AppIPCServer:
    """Lightweight background Unix socket listener for single-instance dispatch."""

    def __init__(
        self,
        handler: Callable[[dict[str, object]], None],
        socket_path: Optional[Path] = None,
    ) -> None:
        self.socket_path = socket_path or default_socket_path()
        self._handler = handler
        self._sock: Optional[socket.socket] = None
        self._thread: Optional[threading.Thread] = None
        self._stop = threading.Event()

    def start(self) -> bool:
        if self.socket_path.exists():
            # Probe whether an existing instance is alive
            if AppIPCClient(self.socket_path).send_command("ping", timeout=0.3):
                return False
            self.socket_path.unlink(missing_ok=True)

        self.socket_path.parent.mkdir(parents=True, exist_ok=True)
        srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        srv.bind(str(self.socket_path))
        os.chmod(self.socket_path, 0o600)
        srv.listen(8)
        srv.settimeout(0.4)
        self._sock = srv
        self._stop.clear()
        self._thread = threading.Thread(target=self._serve_loop, daemon=True, name="dex-ipc")
        self._thread.start()
        return True

    def _serve_loop(self) -> None:
        assert self._sock is not None
        while not self._stop.is_set():
            try:
                conn, _ = self._sock.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            with conn:
                try:
                    raw = conn.recv(8192).decode("utf-8", errors="replace").strip()
                    if not raw:
                        continue
                    msg = json.loads(raw)
                    if isinstance(msg, dict) and msg.get("action") != "ping":
                        self._handler(msg)
                    conn.sendall(b"OK\n")
                except Exception:
                    try:
                        conn.sendall(b"ERR\n")
                    except OSError:
                        pass

    def stop(self) -> None:
        self._stop.set()
        if self._sock is not None:
            try:
                self._sock.close()
            except OSError:
                pass
            self._sock = None
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=1.0)
        self.socket_path.unlink(missing_ok=True)
