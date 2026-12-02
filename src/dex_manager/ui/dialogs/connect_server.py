"""Connect to Server dialog (SFTP / SSH / SMB / FTP) via gio mount & bookmarks."""

from __future__ import annotations

import shutil
import subprocess
from typing import Optional

from PyQt5.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)


class ConnectServerDialog(QDialog):
    """Connect to remote filesystems (SFTP, SMB, FTP) via GVFS/gio or bookmark."""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Connect to Server — Dex Manager")
        self.resize(470, 290)
        self.mounted_uri: Optional[str] = None
        self.save_bookmark: bool = True

        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 14, 14, 14)
        lay.setSpacing(10)

        form = QFormLayout()
        self._proto = QComboBox()
        self._proto.addItems(["ftp", "ftps", "sftp", "smb", "dav", "cloud"])
        self._host = QLineEdit()
        self._host.setPlaceholderText("ftp.example.com, 192.168.1.10, or rclone remote name")
        self._port = QSpinBox()
        self._port.setRange(0, 65535)
        self._port.setValue(21)
        self._user = QLineEdit()
        self._share = QLineEdit("/")
        self._cb_bookmark = QCheckBox("Save connection in Sidebar Bookmarks")
        self._cb_bookmark.setChecked(True)

        self._proto.currentTextChanged.connect(self._update_default_port)

        form.addRow("Protocol:", self._proto)
        form.addRow("Server / Host:", self._host)
        form.addRow("Port (0 = default):", self._port)
        form.addRow("Username:", self._user)
        form.addRow("Folder / Share:", self._share)
        form.addRow("", self._cb_bookmark)
        lay.addLayout(form)

        info = QLabel("FTP/FTPS and rclone cloud:// browse natively in tabs; SFTP/SMB/DAV mount via GVFS.")
        info.setObjectName("MutedLabel")
        info.setWordWrap(True)
        lay.addWidget(info)

        btns = QHBoxLayout()
        btns.addStretch(1)
        btn_cancel = QPushButton("Cancel")
        btn_cancel.clicked.connect(self.reject)
        btn_connect = QPushButton("Connect")
        btn_connect.setObjectName("WhitePillButton")
        btn_connect.clicked.connect(self._connect)
        btns.addWidget(btn_cancel)
        btns.addWidget(btn_connect)
        lay.addLayout(btns)

    def _update_default_port(self, proto: str) -> None:
        defaults = {"ftp": 21, "ftps": 21, "sftp": 22, "smb": 445, "dav": 443, "cloud": 0}
        self._port.setValue(defaults.get(proto, 0))

    def _connect(self) -> None:
        host = self._host.text().strip()
        if not host:
            QMessageBox.warning(self, "Missing Host", "Please enter a server hostname, IP, or cloud remote name.")
            return
        proto = self._proto.currentText()
        user = self._user.text().strip()
        port = self._port.value()
        share = self._share.text().strip() or "/"
        if not share.startswith("/"):
            share = "/" + share

        if proto == "cloud":
            uri = f"cloud://{host}{share}"
            self.mounted_uri = uri
            self.save_bookmark = self._cb_bookmark.isChecked()
            self.accept()
            return

        auth = f"{user}@" if user else ""
        port_part = f":{port}" if port > 0 else ""
        uri = f"{proto}://{auth}{host}{port_part}{share}"

        if proto in ("ftp", "ftps"):
            self.mounted_uri = uri
            self.save_bookmark = self._cb_bookmark.isChecked()
            self.accept()
            return

        if shutil.which("gio"):
            proc = subprocess.run(["gio", "mount", uri], capture_output=True, text=True, check=False)
            if proc.returncode != 0:
                QMessageBox.warning(self, "Mount Notice", proc.stderr.strip() or f"Failed to mount {uri}")
                return
        else:
            QMessageBox.information(
                self,
                "GVFS Note",
                f"'gio' is not installed on this system; saved URI {uri}. Install gvfs to mount remote URIs natively.",
            )

        self.mounted_uri = uri
        self.save_bookmark = self._cb_bookmark.isChecked()
        self.accept()
