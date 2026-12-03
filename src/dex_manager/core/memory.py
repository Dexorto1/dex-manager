"""Minimal-RAM memory trimming, glibc allocator tuning, bounded caches, and Linux RSS telemetry."""

from __future__ import annotations

import ctypes
import gc
import linecache
import os
import re
from collections import OrderedDict
from pathlib import Path
from typing import Generic, Optional, TypeVar

_K = TypeVar("_K")
_V = TypeVar("_V")

_LIBC: Optional[ctypes.CDLL] = None
_LIBC_TRIED = False

# glibc mallopt constants (sys/malloc.h)
_M_TRIM_THRESHOLD = -1
_M_TOP_PAD = -2
_M_MMAP_THRESHOLD = -3
_M_ARENA_MAX = -8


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
        if hasattr(libc, "mallopt"):
            libc.mallopt.argtypes = [ctypes.c_int, ctypes.c_int]
            libc.mallopt.restype = ctypes.c_int
        _LIBC = libc
    except OSError:
        _LIBC = None
    return _LIBC


def configure_low_ram_allocator() -> None:
    """Tune Python GC and glibc malloc thresholds to keep process RSS near minimum."""
    gc.set_threshold(250, 5, 5)
    libc = _get_libc()
    if libc is not None and hasattr(libc, "mallopt"):
        try:
            libc.mallopt(_M_ARENA_MAX, 2)
            libc.mallopt(_M_MMAP_THRESHOLD, 32 * 1024)
            libc.mallopt(_M_TRIM_THRESHOLD, 32 * 1024)
            libc.mallopt(_M_TOP_PAD, 16 * 1024)
        except Exception:
            pass


def trim_process_memory() -> bool:
    """Collect Python cyclic garbage across all generations and trim glibc heap arenas."""
    linecache.clearcache()
    re.purge()
    gc.collect(2)
    libc = _get_libc()
    if libc is not None and hasattr(libc, "malloc_trim"):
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
    """Fixed-capacity LRU cache enforcing both item-count and optional byte limits."""

    __slots__ = ("_max_items", "_max_bytes", "_cur_bytes", "_store")

    def __init__(self, max_items: int = 64, max_bytes: Optional[int] = None) -> None:
        self._max_items = max(1, max_items)
        self._max_bytes = max(1, max_bytes) if max_bytes is not None else None
        self._cur_bytes = 0
        self._store: OrderedDict[_K, tuple[_V, int]] = OrderedDict()

    @property
    def current_bytes(self) -> int:
        return self._cur_bytes

    def get(self, key: _K) -> Optional[_V]:
        item = self._store.get(key)
        if item is not None:
            self._store.move_to_end(key)
            return item[0]
        return None

    def put(self, key: _K, value: _V, cost_bytes: int = 0) -> None:
        cost = max(0, cost_bytes)
        if self._max_bytes is not None and cost > self._max_bytes:
            return
        if key in self._store:
            _, prev_cost = self._store.pop(key)
            self._cur_bytes -= prev_cost
        self._store[key] = (value, cost)
        self._cur_bytes += cost
        while len(self._store) > self._max_items or (
            self._max_bytes is not None and self._cur_bytes > self._max_bytes and len(self._store) > 0
        ):
            _, (_, evicted_cost) = self._store.popitem(last=False)
            self._cur_bytes -= evicted_cost

    def clear(self) -> None:
        self._store.clear()
        self._cur_bytes = 0

    def __len__(self) -> int:
        return len(self._store)
