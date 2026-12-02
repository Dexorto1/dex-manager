"""BottomDrawerDivision: Embedded Console, Transfer Operations Queue, and Undo History."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Optional

from PyQt5.QtCore import QProcess, Qt, pyqtSignal
from PyQt5.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from ..core.metadata import launch_external_terminal
from ..core.undo import UndoManager


class BottomDrawerDivision(QFrame):
    """Curved bottom division housing embedded Console, Active Transfers, and Undo History."""

    undoRequested = pyqtSignal()
    redoRequested = pyqtSignal()
    directoryChangedFromTerminal = pyqtSignal(str)
    commandFinishedRefresh = pyqtSignal()

    def __init__(self, undo_manager: UndoManager, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("BottomDrawerDivision")
        self._undo = undo_manager
        self._cwd = Path.home()
        self._process: Optional[QProcess] = None
        self.setMinimumHeight(175)
        self.setMaximumHeight(340)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        header = QFrame(self)
        header.setObjectName("DivisionHeader")
        h_lay = QHBoxLayout(header)
        h_lay.setContentsMargins(8, 5, 8, 5)
        stripe = QFrame(header)
        stripe.setObjectName("RedAccentStripe")
        stripe.setFixedSize(4, 15)
        h_lay.addWidget(stripe)
        h_lay.addWidget(QLabel("WORKBENCH CONSOLE & QUEUE", header))
        h_lay.addStretch(1)

        self._btn_ext_term = QPushButton("Open External Terminal")
        self._btn_ext_term.clicked.connect(lambda: launch_external_terminal(self._cwd))
        h_lay.addWidget(self._btn_ext_term)
        layout.addWidget(header)

        self._tabs = QTabWidget(self)
        layout.addWidget(self._tabs, 1)

        # Tab 0: Integrated Console
        term_tab = QWidget()
        t_lay = QVBoxLayout(term_tab)
        t_lay.setContentsMargins(8, 6, 8, 8)
        t_lay.setSpacing(6)

        self._term_output = QPlainTextEdit()
        self._term_output.setObjectName("MonoPreview")
        self._term_output.setReadOnly(True)
        self._term_output.setPlainText(f"Dex Manager Console — CWD: {self._cwd}\nType Linux commands or 'cd <dir>'.\n")
        t_lay.addWidget(self._term_output, 1)

        cmd_row = QHBoxLayout()
        self._lbl_cwd = QLabel(f"{self._cwd.name or '/'} $")
        self._cmd_input = QLineEdit()
        self._cmd_input.setPlaceholderText("Run shell command in active folder (e.g. ls -la, git status, chmod +x ...)...")
        self._cmd_input.returnPressed.connect(self._run_command)
        btn_run = QPushButton("Run")
        btn_run.clicked.connect(self._run_command)
        btn_clear = QPushButton("Clear")
        btn_clear.clicked.connect(self._term_output.clear)
        cmd_row.addWidget(self._lbl_cwd)
        cmd_row.addWidget(self._cmd_input, 1)
        cmd_row.addWidget(btn_run)
        cmd_row.addWidget(btn_clear)
        t_lay.addLayout(cmd_row)
        self._tabs.addTab(term_tab, "Console")

        # Tab 1: Operations Queue
        ops_tab = QWidget()
        o_lay = QVBoxLayout(ops_tab)
        o_lay.setContentsMargins(8, 6, 8, 8)
        o_lay.setSpacing(6)
        self._ops_status = QLabel("No active background transfer.")
        self._ops_progress = QProgressBar()
        self._ops_progress.setValue(0)
        self._ops_log = QListWidget()
        o_lay.addWidget(self._ops_status)
        o_lay.addWidget(self._ops_progress)
        o_lay.addWidget(self._ops_log, 1)
        self._tabs.addTab(ops_tab, "Operations Queue")

        # Tab 2: Undo / Redo Timeline
        undo_tab = QWidget()
        u_lay = QVBoxLayout(undo_tab)
        u_lay.setContentsMargins(8, 6, 8, 8)
        u_lay.setSpacing(6)
        u_btns = QHBoxLayout()
        self._btn_undo = QPushButton("Undo Last")
        self._btn_redo = QPushButton("Redo")
        self._btn_undo.clicked.connect(self.undoRequested)
        self._btn_redo.clicked.connect(self.redoRequested)
        u_btns.addWidget(self._btn_undo)
        u_btns.addWidget(self._btn_redo)
        u_btns.addStretch(1)
        self._undo_list = QListWidget()
        u_lay.addLayout(u_btns)
        u_lay.addWidget(self._undo_list, 1)
        self._tabs.addTab(undo_tab, "Undo History")

    def set_cwd(self, path: Path) -> None:
        if path.is_dir():
            self._cwd = path
            self._lbl_cwd.setText(f"{path.name or '/'} $")

    def show_tab(self, index: int) -> None:
        self._tabs.setCurrentIndex(index)

    def update_operation(self, label: str, percent: int) -> None:
        self._ops_status.setText(label)
        self._ops_progress.setValue(max(0, min(100, percent)))

    def log_operation(self, message: str) -> None:
        self._ops_log.insertItem(0, QListWidgetItem(message))
        while self._ops_log.count() > 200:
            self._ops_log.takeItem(self._ops_log.count() - 1)

    def refresh_undo_history(self) -> None:
        self._undo_list.clear()
        for rec in self._undo.history():
            self._undo_list.addItem(f"[{rec.timestamp}] {rec.kind.upper()}: {rec.description}")
        self._btn_undo.setEnabled(self._undo.can_undo())
        self._btn_redo.setEnabled(self._undo.can_redo())
        self._btn_undo.setText(self._undo.undo_label())
        self._btn_redo.setText(self._undo.redo_label())

    def _run_command(self) -> None:
        raw = self._cmd_input.text().strip()
        if not raw:
            return
        self._cmd_input.clear()
        self._term_output.appendPlainText(f"\n$ {raw}")

        if raw == "cd" or raw.startswith("cd "):
            target = raw[2:].strip() or str(Path.home())
            expanded = Path(os.path.expanduser(target))
            dest = expanded if expanded.is_absolute() else (self._cwd / expanded)
            dest = dest.resolve()
            if dest.is_dir():
                self.set_cwd(dest)
                self._term_output.appendPlainText(f"-> {dest}")
                self.directoryChangedFromTerminal.emit(str(dest))
            else:
                self._term_output.appendPlainText(f"cd: not a directory: {dest}")
            return

        if self._process and self._process.state() != QProcess.NotRunning:
            self._term_output.appendPlainText("[busy] Previous command still running.")
            return

        proc = QProcess(self)
        proc.setWorkingDirectory(str(self._cwd))
        proc.setProcessChannelMode(QProcess.MergedChannels)
        proc.readyReadStandardOutput.connect(lambda p=proc: self._on_proc_output(p))
        proc.finished.connect(lambda code, _status: self._on_proc_done(code))
        self._process = proc
        proc.start("/bin/bash", ["-lc", raw])

    def _on_proc_output(self, proc: QProcess) -> None:
        data = bytes(proc.readAllStandardOutput()).decode("utf-8", errors="replace")
        if data:
            self._term_output.appendPlainText(data.rstrip("\n"))

    def _on_proc_done(self, code: int) -> None:
        self._term_output.appendPlainText(f"[exit {code}]")
        self.commandFinishedRefresh.emit()
