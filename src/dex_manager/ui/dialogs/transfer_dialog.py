"""Visual background File Transfer Progress Dialog (transferred size, rate, ETA, pause/cancel)."""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Any, Callable, Optional

from PyQt5.QtCore import Qt, QThread, pyqtSignal
from PyQt5.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ...core.fs_ops import ConflictResolution, format_size
from ...core.transfer import TransferMeter, TransferProgress, format_eta, format_rate
from .conflict import ConflictDialog


class _ConflictBridge:
    """Blocks worker thread safely while asking GUI thread to show ConflictDialog."""

    def __init__(self, worker: "_TransferWorker") -> None:
        self._worker = worker
        self._event = threading.Event()
        self._decision: ConflictResolution = "skip"
        self._default_decision: Optional[ConflictResolution] = None

    def resolve(self, src: Path, dst: Path) -> ConflictResolution:
        if self._default_decision is not None:
            return self._default_decision
        self._event.clear()
        self._worker.conflictRequested.emit(src, dst)
        self._event.wait()
        return self._decision

    def supply(self, decision: ConflictResolution, apply_to_all: bool) -> None:
        self._decision = decision
        if apply_to_all:
            self._default_decision = decision
        self._event.set()


class _TransferWorker(QThread):
    progressUpdated = pyqtSignal(object)     # TransferProgress
    conflictRequested = pyqtSignal(object, object)  # src, dst
    completed = pyqtSignal(object, str)      # result, error_msg

    def __init__(
        self,
        runner: Callable[[Any, Callable[[int, int, str], None], threading.Event, threading.Event], Any],
    ) -> None:
        super().__init__()
        self._runner = runner
        self.pause_event = threading.Event()
        self.cancel_event = threading.Event()
        self.conflict_bridge = _ConflictBridge(self)
        self._meter = TransferMeter()

    def _on_progress(self, done: int, total: int, current_file: str) -> None:
        snap = self._meter.sample(done, total, current_file)
        self.progressUpdated.emit(snap)

    def run(self) -> None:
        try:
            res = self._runner(
                self.conflict_bridge.resolve,
                self._on_progress,
                self.pause_event,
                self.cancel_event,
            )
            self.completed.emit(res, "")
        except InterruptedError:
            self.completed.emit(None, "CANCELLED")
        except Exception as exc:
            self.completed.emit(None, str(exc))


class TransferProgressDialog(QDialog):
    """Non-blocking visual transfer progress indicator with transferred size, rate & ETA."""

    def __init__(
        self,
        title: str,
        subtitle: str,
        runner: Callable[[Any, Callable[[int, int, str], None], threading.Event, threading.Event], Any],
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(f"{title} — Dex Manager")
        self.setModal(False)
        self.resize(480, 210)
        self.result_data: Any = None
        self.error_message: str = ""
        self._paused = False

        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 14, 14, 14)
        lay.setSpacing(8)

        self._lbl_title = QLabel(subtitle)
        self._lbl_title.setObjectName("HeadingLabel")
        self._lbl_file = QLabel("Preparing transfer...")
        self._lbl_file.setWordWrap(True)

        self._bar = QProgressBar()
        self._bar.setRange(0, 100)
        self._bar.setValue(0)

        metrics_row = QHBoxLayout()
        self._lbl_bytes = QLabel("0 B / 0 B")
        self._lbl_rate = QLabel("0 B/s")
        self._lbl_eta = QLabel("Calculating...")
        metrics_row.addWidget(self._lbl_bytes)
        metrics_row.addStretch(1)
        metrics_row.addWidget(self._lbl_rate)
        metrics_row.addStretch(1)
        metrics_row.addWidget(self._lbl_eta)

        btns = QHBoxLayout()
        btns.addStretch(1)
        self._btn_pause = QPushButton("Pause")
        self._btn_pause.clicked.connect(self._toggle_pause)
        self._btn_cancel = QPushButton("Cancel")
        self._btn_cancel.setObjectName("DangerButton")
        self._btn_cancel.clicked.connect(self._cancel)
        btns.addWidget(self._btn_pause)
        btns.addWidget(self._btn_cancel)

        lay.addWidget(self._lbl_title)
        lay.addWidget(self._lbl_file)
        lay.addWidget(self._bar)
        lay.addLayout(metrics_row)
        lay.addLayout(btns)

        self._worker = _TransferWorker(runner)
        self._worker.progressUpdated.connect(self._on_progress)
        self._worker.conflictRequested.connect(self._on_conflict)
        self._worker.completed.connect(self._on_completed)

    def start(self) -> int:
        self._worker.start()
        return self.exec_()

    def _toggle_pause(self) -> None:
        self._paused = not self._paused
        if self._paused:
            self._worker.pause_event.set()
            self._btn_pause.setText("Resume")
            self._lbl_eta.setText("Paused")
        else:
            self._worker.pause_event.clear()
            self._btn_pause.setText("Pause")

    def _cancel(self) -> None:
        self._worker.cancel_event.set()
        self._worker.pause_event.clear()
        self._btn_cancel.setEnabled(False)
        self._lbl_eta.setText("Cancelling...")

    def _on_progress(self, snap: TransferProgress) -> None:
        self._lbl_file.setText(f"Item: {snap.current_file}")
        if snap.total_bytes > 0:
            self._bar.setRange(0, 100)
            self._bar.setValue(snap.percent)
            self._lbl_bytes.setText(f"{format_size(snap.done_bytes)} / {format_size(snap.total_bytes)}")
        else:
            self._bar.setRange(0, 0)
            self._lbl_bytes.setText(f"{format_size(snap.done_bytes)}")
        self._lbl_rate.setText(format_rate(snap.rate_bps))
        if not self._paused:
            self._lbl_eta.setText(format_eta(snap.eta_seconds))

    def _on_conflict(self, src: Path, dst: Path) -> None:
        dlg = ConflictDialog(src, dst, self)
        dlg.exec_()
        self._worker.conflict_bridge.supply(dlg.decision, dlg.apply_to_all)
        dlg.deleteLater()

    def _on_completed(self, result: Any, error_msg: str) -> None:
        self.result_data = result
        self.error_message = error_msg
        if error_msg == "CANCELLED":
            self.reject()
        elif error_msg:
            self.reject()
        else:
            self._bar.setRange(0, 100)
            self._bar.setValue(100)
            self.accept()
