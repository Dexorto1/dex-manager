"""Transfer rate, ETA, and progress telemetry helpers for file copy/move/upload/download."""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Optional

from .fs_ops import format_size


@dataclass(frozen=True, slots=True)
class TransferProgress:
    done_bytes: int
    total_bytes: int
    current_file: str
    rate_bps: float
    eta_seconds: Optional[float]
    percent: int


def format_rate(bytes_per_sec: float) -> str:
    if bytes_per_sec <= 0:
        return "0 B/s"
    return f"{format_size(int(bytes_per_sec))}/s"


def format_eta(seconds: Optional[float]) -> str:
    if seconds is None or seconds < 0:
        return "Calculating..."
    secs = int(round(seconds))
    if secs < 60:
        return f"{secs}s remaining"
    mins, rem_s = divmod(secs, 60)
    if mins < 60:
        return f"{mins:02d}:{rem_s:02d} remaining"
    hrs, rem_m = divmod(mins, 60)
    return f"{hrs:02d}:{rem_m:02d}:{rem_s:02d} remaining"


class TransferMeter:
    """Computes smoothed transfer rate (bytes/sec) and remaining time (ETA)."""

    __slots__ = ("_start_ts", "_last_ts", "_last_bytes", "_ema_rate")

    def __init__(self, start_time: Optional[float] = None) -> None:
        now = start_time if start_time is not None else time.monotonic()
        self._start_ts = now
        self._last_ts = now
        self._last_bytes = 0
        self._ema_rate = 0.0

    def sample(
        self,
        done_bytes: int,
        total_bytes: int,
        current_file: str,
        *,
        now: Optional[float] = None,
    ) -> TransferProgress:
        t = now if now is not None else time.monotonic()
        dt = t - self._last_ts
        if dt >= 0.15:
            delta_b = max(0, done_bytes - self._last_bytes)
            inst_rate = delta_b / dt
            self._ema_rate = inst_rate if self._ema_rate <= 0 else (0.35 * inst_rate + 0.65 * self._ema_rate)
            self._last_ts = t
            self._last_bytes = done_bytes
        elif self._ema_rate <= 0 and (t - self._start_ts) > 0:
            self._ema_rate = done_bytes / (t - self._start_ts)

        rate = max(0.0, self._ema_rate)
        eta: Optional[float] = None
        if total_bytes > 0 and rate > 1.0:
            remaining = max(0, total_bytes - done_bytes)
            eta = remaining / rate

        pct = int(round((done_bytes / total_bytes) * 100)) if total_bytes > 0 else 0
        pct = max(0, min(100, pct))

        return TransferProgress(
            done_bytes=done_bytes,
            total_bytes=total_bytes,
            current_file=current_file,
            rate_bps=rate,
            eta_seconds=eta,
            percent=pct,
        )
