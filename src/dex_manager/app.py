"""Application entry bootstrap, single-instance IPC, and CLI argument parser."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Optional

from . import __app_name__, __display_name__, __version__
from .core.ipc import AppIPCClient, AppIPCServer


def parse_args(argv: Optional[list[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog=__app_name__,
        description=f"{__display_name__} — Cross-distro Linux file manager combining Nemo & Thunar tools",
    )
    parser.add_argument(
        "paths",
        nargs="*",
        help="Optional initial directory path(s) or URIs (e.g. ~/Downloads trash://)",
    )
    parser.add_argument("--version", action="version", version=f"{__app_name__} {__version__}")
    parser.add_argument(
        "--theme",
        choices=("obsidian_navy", "crisp_white_navy", "macos_dark", "macos_light"),
        default=None,
        help="Override theme variant on startup",
    )
    parser.add_argument(
        "--split",
        action="store_true",
        help="Start with dual-pane split view enabled",
    )
    parser.add_argument(
        "--new-window",
        action="store_true",
        help="Open a new Dex Manager window even if an instance is already running",
    )
    parser.add_argument(
        "--daemon",
        action="store_true",
        help="Run resident background daemon for instant subsequent window opens (Thunar-style)",
    )
    parser.add_argument(
        "--quit",
        action="store_true",
        help="Terminate a running Dex Manager instance",
    )
    return parser.parse_args(argv)


def _normalize_initial_paths(raw_paths: list[str]) -> list[str]:
    out: list[str] = []
    for raw in raw_paths:
        if raw.startswith(("trash://", "recent://", "starred://", "ftp://", "ftps://", "cloud://")):
            out.append(raw)
        elif raw.startswith("file://"):
            out.append(raw[7:])
        else:
            p = Path(raw).expanduser()
            if p.is_file():
                p = p.parent
            out.append(str(p.resolve() if p.exists() else Path.home()))
    return out


def run_app(argv: Optional[list[str]] = None) -> int:
    args = parse_args(argv)
    norm_paths = _normalize_initial_paths(args.paths)

    client = AppIPCClient()
    if args.quit:
        return 0 if client.send_command("quit") else 1

    # Hand off to existing running application instance to conserve RAM
    if not args.daemon and client.send_command(
        "open",
        paths=norm_paths,
        new_window=args.new_window,
        split=args.split,
    ):
        return 0

    # Enable crisp HiDPI scaling while avoiding heavy OpenGL/GTK3 platform plugins
    import os

    os.environ.setdefault("MALLOC_ARENA_MAX", "2")
    os.environ.setdefault("MALLOC_TRIM_THRESHOLD_", "32768")
    os.environ.setdefault("MALLOC_MMAP_THRESHOLD_", "32768")
    os.environ.setdefault("QT_IMAGEIO_MAXALLOC", "16")
    os.environ.setdefault("QT_XCB_GL_INTEGRATION", "none")
    os.environ.setdefault("QT_QUICK_BACKEND", "software")
    os.environ.setdefault("QT_LINUX_ACCESSIBILITY_ALWAYS_ON", "0")
    if os.environ.get("DEX_MANAGER_KEEP_PLATFORMTHEME") != "1":
        os.environ.pop("QT_QPA_PLATFORMTHEME", None)
        os.environ.pop("QT_STYLE_OVERRIDE", None)

    from PyQt5.QtCore import QObject, QThreadPool, QTimer, Qt, pyqtSignal
    from PyQt5.QtGui import QPixmapCache
    from PyQt5.QtWidgets import QApplication

    QApplication.setAttribute(Qt.AA_EnableHighDpiScaling, True)
    QApplication.setAttribute(Qt.AA_UseHighDpiPixmaps, True)
    # Keep Qt global pixmap cache strictly bounded to 256 KiB for minimal RAM usage
    QPixmapCache.setCacheLimit(256)

    from .core.config import AppConfig
    from .core.memory import configure_low_ram_allocator, trim_process_memory
    from .ui.icons import get_app_icon
    from .ui.main_window import MainWindow

    configure_low_ram_allocator()

    app = QApplication(sys.argv if argv is None else [__app_name__, *argv])
    app.setApplicationName(__app_name__)
    app.setApplicationDisplayName(__display_name__)
    app.setDesktopFileName(__app_name__)
    app.setWindowIcon(get_app_icon())
    app.setStyle("Fusion")
    for eff in (
        Qt.UI_AnimateMenu,
        Qt.UI_FadeMenu,
        Qt.UI_AnimateCombo,
        Qt.UI_AnimateTooltip,
        Qt.UI_FadeTooltip,
        Qt.UI_AnimateToolBox,
    ):
        app.setEffectEnabled(eff, False)
    pool = QThreadPool.globalInstance()
    if pool is not None:
        pool.setMaxThreadCount(1)
        pool.setExpiryTimeout(2000)
    if args.daemon:
        app.setQuitOnLastWindowClosed(False)

    cfg = AppConfig.load()
    if args.theme:
        theme_map = {
            "macos_dark": "obsidian_navy",
            "macos_light": "crisp_white_navy",
        }
        cfg.theme_variant = theme_map.get(args.theme, args.theme)  # type: ignore[assignment]
    if args.split:
        cfg.dual_pane = True

    windows: list[MainWindow] = []

    class _IPCBridge(QObject):
        received = pyqtSignal(dict)

    bridge = _IPCBridge()

    def spawn_window(init_paths: Optional[list[str]] = None, split_override: bool = False) -> MainWindow:
        if split_override:
            cfg.dual_pane = True
        win = MainWindow(initial_paths=init_paths, config=cfg)
        win.newWindowRequested.connect(lambda p: spawn_window([p]))
        win.windowClosed.connect(_on_win_closed)
        windows.append(win)
        win.show()
        win.raise_()
        win.activateWindow()
        QTimer.singleShot(350, trim_process_memory)
        return win

    def _on_win_closed(win: MainWindow) -> None:
        if win in windows:
            windows.remove(win)
        trim_process_memory()

    def _handle_ipc(msg: dict[str, object]) -> None:
        action = msg.get("action")
        if action == "quit":
            app.quit()
            return
        if action == "open":
            req_paths = [str(p) for p in (msg.get("paths") or [])]  # type: ignore[union-attr]
            force_new = bool(msg.get("new_window", False))
            split_flag = bool(msg.get("split", False))
            if not windows or force_new:
                spawn_window(req_paths or None, split_override=split_flag)
            else:
                target = windows[-1]
                if split_flag and not target.toolbar.btn_split.isChecked():
                    target.toolbar.btn_split.setChecked(True)
                for p in req_paths:
                    target.active_pane().add_tab(p)
                target.show()
                target.raise_()
                target.activateWindow()

    bridge.received.connect(_handle_ipc)
    ipc_server = AppIPCServer(handler=lambda m: bridge.received.emit(m))
    ipc_server.start()

    if not args.daemon:
        spawn_window(norm_paths or None)

    try:
        return app.exec_()
    finally:
        ipc_server.stop()
