"""Minimal-RAM memory trimming, bounded caches, and Linux RSS telemetry."""

from __future__ import annotations

import ctypes
import gc
import os
from collections import OrderedDict
from pathlib import Path
from typing import Generic, Optional, TypeVar

_K = TypeVar("_K")
_V = TypeVar("_V")

_LIBC: Optional[ctypes.CDLL] = None
_LIBC_TRIED = False


def _get_libc() -> Optional[ctypes.CDLL]:
    global _LIBC, _LIBC_TRIED
    if _LIBC_TRIED:
        return _LIBC
    _LIBC_TRIED = True
    try:
        libc = ctypes.CDLL("libc.so.6")
        if hasattr(libc, "malloc_trim"):
            libc.malloc_trim.argtypes = [ctypes.c_size_t]
            libc.malloc_trim.restype = ctypes.c_int
            _LIBC = libc
    except OSError:
        _LIBC = None
    return _LIBC


def trim_process_memory() -> bool:
    """Collect Python cyclic garbage and ask glibc to release free heap arenas to OS."""
    gc.collect()
    libc = _get_libc()
    if libc is not None:
        try:
            return bool(libc.malloc_trim(0))
        except Exception:
            return False
    return False


def get_rss_bytes(statm_path: Optional[Path] = None) -> int:
    """Read current resident set size (RSS) in bytes from /proc/self/statm with zero allocations."""
    target = statm_path or Path("/proc/self/statm")
    try:
        raw = target.read_text(encoding="ascii").split()
        if len(raw) >= 2:
            pages = int(raw[1])
            page_size = os.sysconf("SC_PAGE_SIZE") if hasattr(os, "sysconf") else 4096
            return pages * page_size
    except Exception:
        pass
    return 0


def format_rss_mib(statm_path: Optional[Path] = None) -> str:
    rss = get_rss_bytes(statm_path)
    if rss <= 0:
        return "RAM: —"
    return f"RAM: {rss / (1024 * 1024):.1f} MiB"


class BoundedCache(Generic[_K, _V]):
    """Fixed-capacity LRU cache that strictly caps RAM growth."""

    __slots__ = ("_max_items", "_store")

    def __init__(self, max_items: int = 64) -> None:
        self._max_items = max(1, max_items)
        self._store: OrderedDict[_K, _V] = OrderedDict()

    def get(self, key: _K) -> Optional[_V]:
        val = self._store.get(key)
        if val is not None:
            self._store.move_to_end(key)
        return val

    def put(self, key: _K, value: _V) -> None:
        if key in self._store:
            self._store.move_to_end(key)
        self._store[key] = value
        while len(self._store) > self._max_items:
            self._store.popitem(last=False)

    def clear(self) -> None:
        self._store.clear()

    def __len__(self) -> int:
        return len(self._store)
