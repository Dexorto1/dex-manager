"""Programmatic crisp curved vector icons and memory-safe downscaled thumbnails.

Draws icons natively with QPainter so Dex Manager never renders broken icons
even on minimal Linux distributions, and uses QImageReader.setScaledSize() to
decode thumbnails directly at icon dimensions without loading full images.
"""

from __future__ import annotations

import math
from functools import lru_cache
from pathlib import Path

from PyQt5.QtCore import QPointF, QRectF, QSize, Qt
from PyQt5.QtGui import QBrush, QColor, QIcon, QImageReader, QPainter, QPainterPath, QPen, QPixmap

from ..core.archives import is_archive_path
from ..core.memory import BoundedCache

_WHITE = QColor("#F7F8FA")
_OFF_WHITE = QColor("#DCE2EE")
_NAVY = QColor("#142952")
_NAVY_LIGHT = QColor("#25488A")
_BLACK = QColor("#0B0D12")
_RED = QColor("#851B29")
_RED_LIGHT = QColor("#A12434")

IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".ico", ".svg"}
VIDEO_SUFFIXES = {".mp4", ".mkv", ".avi", ".mov", ".webm", ".flv", ".wmv"}
AUDIO_SUFFIXES = {".mp3", ".flac", ".wav", ".ogg", ".opus", ".m4a", ".aac"}
CODE_SUFFIXES = {
    ".py", ".js", ".ts", ".tsx", ".jsx", ".rs", ".go", ".c", ".cpp", ".h", ".hpp",
    ".java", ".sh", ".bash", ".zsh", ".json", ".yaml", ".yml", ".toml", ".html", ".css",
    ".xml", ".sql", ".md",
}
DOC_SUFFIXES = {".pdf", ".doc", ".docx", ".odt", ".txt", ".rtf", ".csv", ".xlsx", ".pptx"}

_THUMB_CACHE: BoundedCache[tuple[str, int, int], QIcon] = BoundedCache(max_items=48)


def clear_thumbnail_cache() -> None:
    _THUMB_CACHE.clear()


def _base_canvas(size: int) -> tuple[QPixmap, QPainter]:
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    painter = QPainter(pm)
    painter.setRenderHint(QPainter.Antialiasing, True)
    return pm, painter


@lru_cache(maxsize=128)
def get_vector_icon(kind: str, size: int = 32) -> QIcon:
    """Render a clean, lightweight 4-color vector icon for the given semantic kind."""
    pm, p = _base_canvas(size)
    s = float(size)
    pad = s * 0.12
    stroke_w = max(0.8, min(1.5, s * 0.025))

    if kind in ("folder", "folder-home", "folder-bookmark", "folder-open"):
        tab_path = QPainterPath()
        tab_path.addRoundedRect(QRectF(pad, s * 0.18, s * 0.36, s * 0.18), s * 0.06, s * 0.06)
        p.fillPath(tab_path, _NAVY_LIGHT)

        body = QPainterPath()
        body.addRoundedRect(QRectF(pad, s * 0.25, s - 2 * pad, s * 0.59), s * 0.09, s * 0.09)
        p.fillPath(body, _NAVY)
        p.setPen(QPen(_OFF_WHITE, stroke_w))
        p.drawPath(body)

        if kind == "folder-bookmark":
            dot = QPainterPath()
            dot.addEllipse(QRectF(s * 0.68, s * 0.64, s * 0.14, s * 0.14))
            p.fillPath(dot, _RED)

    elif kind in ("trash", "user-trash", "trash-full"):
        can = QPainterPath()
        can.addRoundedRect(QRectF(s * 0.24, s * 0.28, s * 0.52, s * 0.56), s * 0.09, s * 0.09)
        p.fillPath(can, _RED if kind == "trash-full" else _BLACK)
        p.setPen(QPen(_WHITE, stroke_w))
        p.drawPath(can)
        p.drawRoundedRect(QRectF(s * 0.18, s * 0.20, s * 0.64, s * 0.07), s * 0.03, s * 0.03)
        p.drawRoundedRect(QRectF(s * 0.39, s * 0.13, s * 0.22, s * 0.06), s * 0.03, s * 0.03)
        for x in (0.40, 0.60):
            p.drawLine(QPointF(s * x, s * 0.38), QPointF(s * x, s * 0.72))

    elif kind in ("drive", "drive-harddisk", "usb"):
        rect = QRectF(pad, s * 0.26, s - 2 * pad, s * 0.48)
        path = QPainterPath()
        path.addRoundedRect(rect, s * 0.10, s * 0.10)
        p.fillPath(path, _NAVY_LIGHT if kind == "usb" else _NAVY)
        p.setPen(QPen(_WHITE, stroke_w))
        p.drawPath(path)
        led = QPainterPath()
        led.addEllipse(QRectF(s * 0.70, s * 0.56, s * 0.09, s * 0.09))
        p.fillPath(led, _RED_LIGHT if kind == "usb" else _WHITE)

    elif kind == "star":
        p.setPen(QPen(_WHITE, stroke_w))
        p.setBrush(QBrush(_RED))
        star = QPainterPath()
        cx, cy = s / 2, s / 2
        r_out, r_in = s * 0.36, s * 0.16
        for i in range(10):
            ang = math.radians(-90 + i * 36)
            rad = r_out if i % 2 == 0 else r_in
            pt = QPointF(cx + rad * math.cos(ang), cy + rad * math.sin(ang))
            if i == 0:
                star.moveTo(pt)
            else:
                star.lineTo(pt)
        star.closeSubpath()
        p.drawPath(star)

    elif kind == "recent":
        p.setPen(QPen(_WHITE, stroke_w))
        p.setBrush(QBrush(_NAVY))
        p.drawEllipse(QRectF(pad, pad, s - 2 * pad, s - 2 * pad))
        p.drawLine(QPointF(s * 0.5, s * 0.5), QPointF(s * 0.5, s * 0.28))
        p.setPen(QPen(_RED_LIGHT, stroke_w))
        p.drawLine(QPointF(s * 0.5, s * 0.5), QPointF(s * 0.66, s * 0.55))

    else:
        doc = QPainterPath()
        doc.addRoundedRect(QRectF(s * 0.20, s * 0.12, s * 0.60, s * 0.76), s * 0.09, s * 0.09)
        fill = _BLACK
        badge = _NAVY_LIGHT
        if kind == "archive":
            fill = _NAVY
            badge = _RED
        elif kind == "image":
            fill = _NAVY_LIGHT
            badge = _WHITE
        elif kind == "code":
            fill = _BLACK
            badge = _NAVY_LIGHT
        elif kind == "exec":
            fill = _BLACK
            badge = _RED
        elif kind == "audio":
            fill = _NAVY
            badge = _WHITE
        elif kind == "video":
            fill = _NAVY
            badge = _RED_LIGHT
        elif kind == "symlink":
            fill = _NAVY_LIGHT
            badge = _RED

        p.fillPath(doc, fill)
        p.setPen(QPen(_OFF_WHITE, stroke_w))
        p.drawPath(doc)

        bar = QPainterPath()
        bar.addRoundedRect(QRectF(s * 0.29, s * 0.25, s * 0.42, s * 0.09), s * 0.04, s * 0.04)
        p.fillPath(bar, badge)

        p.setPen(QPen(_OFF_WHITE, stroke_w))
        p.drawLine(QPointF(s * 0.30, s * 0.52), QPointF(s * 0.70, s * 0.52))
        p.drawLine(QPointF(s * 0.30, s * 0.66), QPointF(s * 0.58, s * 0.66))

    p.end()
    return QIcon(pm)


def load_scaled_pixmap(path: Path, max_w: int, max_h: int) -> tuple[QPixmap, int, int]:
    """Decode image directly at target size via QImageReader to avoid full-res RAM spikes."""
    reader = QImageReader(str(path))
    reader.setAutoTransform(True)
    orig = reader.size()
    orig_w, orig_h = orig.width(), orig.height()
    if orig.isValid() and (orig_w > max_w or orig_h > max_h):
        scaled_sz = orig.scaled(QSize(max_w, max_h), Qt.KeepAspectRatio)
        reader.setScaledSize(scaled_sz)
    img = reader.read()
    if img.isNull():
        return QPixmap(), 0, 0
    return QPixmap.fromImage(img), max(orig_w, img.width()), max(orig_h, img.height())


def icon_for_path(
    path: Path,
    *,
    is_dir: bool,
    is_symlink: bool = False,
    is_executable: bool = False,
    size: int = 32,
    use_thumbnail: bool = True,
    max_thumb_bytes: int = 8 * 1024 * 1024,
) -> QIcon:
    """Return bounded downscaled thumbnail or clean vector icon for a filesystem entry."""
    if is_dir:
        return get_vector_icon("folder", size)

    suffix = path.suffix.lower()
    if use_thumbnail and size >= 28 and suffix in IMAGE_SUFFIXES and suffix != ".svg":
        try:
            st = path.stat()
            if path.is_file() and st.st_size <= max_thumb_bytes:
                cache_key = (str(path), int(st.st_mtime), size)
                cached = _THUMB_CACHE.get(cache_key)
                if cached is not None:
                    return cached
                pm, _, _ = load_scaled_pixmap(path, size, size)
                if not pm.isNull():
                    ic = QIcon(pm)
                    _THUMB_CACHE.put(cache_key, ic)
                    return ic
        except OSError:
            pass

    if is_symlink:
        return get_vector_icon("symlink", size)
    if is_archive_path(path):
        return get_vector_icon("archive", size)
    if suffix in IMAGE_SUFFIXES:
        return get_vector_icon("image", size)
    if suffix in VIDEO_SUFFIXES:
        return get_vector_icon("video", size)
    if suffix in AUDIO_SUFFIXES:
        return get_vector_icon("audio", size)
    if suffix in CODE_SUFFIXES:
        return get_vector_icon("code", size)
    if is_executable or suffix in (".appimage", ".run", ".bin"):
        return get_vector_icon("exec", size)
    if suffix in DOC_SUFFIXES:
        return get_vector_icon("doc", size)
    return get_vector_icon("file", size)
