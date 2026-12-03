"""Executable entry point for `python -m dex_manager` and standalone zipapp."""

from __future__ import annotations

import os
import sys
from pathlib import Path

# When launched as a standalone executable, ensure host/venv PyQt5 dist-packages are visible
_FALLBACK_PY_PATHS = (
    Path.home() / ".local" / "share" / "dex-manager" / "venv" / "lib",
    Path.home() / "snap" / "antigravity-cli" / "common" / "local" / "lib" / "python3.12" / "dist-packages",
)
for _cand in _FALLBACK_PY_PATHS:
    if _cand.is_dir():
        if _cand.name == "lib":
            for _sp in _cand.glob("python*/site-packages"):
                if str(_sp) not in sys.path:
                    sys.path.append(str(_sp))
        elif str(_cand) not in sys.path:
            sys.path.append(str(_cand))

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

from .app import run_app


def main() -> int:
    return run_app()


if __name__ == "__main__":
    sys.exit(main())
