"""Streaming file checksum computation and verification."""

from __future__ import annotations

import hashlib
import threading
from pathlib import Path
from typing import Callable, Optional

SUPPORTED_ALGORITHMS = ("md5", "sha1", "sha256", "sha512")


def compute_checksum(
    path: Path,
    algorithm: str = "sha256",
    *,
    cancel_event: Optional[threading.Event] = None,
    on_progress: Optional[Callable[[int, int], None]] = None,
) -> str:
    """Compute hexadecimal digest of a file using streaming 1 MiB reads."""
    algo = algorithm.lower()
    if algo not in SUPPORTED_ALGORITHMS:
        raise ValueError(f"Unsupported hash algorithm: {algorithm}")

    target = Path(path)
    total = target.stat().st_size
    hasher = hashlib.new(algo)
    done = 0
    with target.open("rb") as fp:
        while True:
            if cancel_event and cancel_event.is_set():
                raise InterruptedError("Checksum cancelled")
            chunk = fp.read(1024 * 1024)
            if not chunk:
                break
            hasher.update(chunk)
            done += len(chunk)
            if on_progress:
                on_progress(done, total)
    return hasher.hexdigest()


def verify_checksum(path: Path, expected_digest: str, algorithm: str = "sha256") -> tuple[bool, str]:
    actual = compute_checksum(path, algorithm=algorithm)
    cleaned = expected_digest.strip().lower().split()[0] if expected_digest.strip() else ""
    return (actual.lower() == cleaned, actual)
