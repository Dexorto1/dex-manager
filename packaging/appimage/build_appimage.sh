#!/usr/bin/env bash
# Build portable AppImage for any x86_64 Linux distro
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
APPDIR="$ROOT_DIR/dist/DexManager.AppDir"

if ! command -v appimagetool >/dev/null 2>&1; then
    echo "appimagetool not found. Install appimagetool first." >&2
    exit 1
fi

rm -rf "$APPDIR"
mkdir -p "$APPDIR/usr/share/dex-manager/assets" "$APPDIR/usr/bin"
cp -r "$ROOT_DIR/src" "$APPDIR/usr/share/dex-manager/"
cp "$ROOT_DIR/assets/dex-manager.desktop" "$APPDIR/dex-manager.desktop"
cp "$ROOT_DIR/assets/dex-manager.png" "$APPDIR/dex-manager.png"
cp "$ROOT_DIR/assets/dex-manager.png" "$APPDIR/.DirIcon"
cp "$ROOT_DIR/assets/dex-manager.svg" "$APPDIR/dex-manager.svg"
cp "$ROOT_DIR/assets/dex-manager.png" "$APPDIR/usr/share/dex-manager/assets/dex-manager.png"
cp "$ROOT_DIR/assets/dex-manager.svg" "$APPDIR/usr/share/dex-manager/assets/dex-manager.svg"

cat > "$APPDIR/AppRun" <<'EOF'
#!/usr/bin/env bash
HERE="$(dirname "$(readlink -f "${0}")")"
export PYTHONPATH="$HERE/usr/share/dex-manager/src${PYTHONPATH:+:$PYTHONPATH}"
export PYTHONMALLOC="${PYTHONMALLOC:-malloc}"
export MALLOC_ARENA_MAX="${MALLOC_ARENA_MAX:-2}"
export MALLOC_TRIM_THRESHOLD_="${MALLOC_TRIM_THRESHOLD_:-32768}"
export MALLOC_MMAP_THRESHOLD_="${MALLOC_MMAP_THRESHOLD_:-32768}"
export QT_XCB_GL_INTEGRATION="${QT_XCB_GL_INTEGRATION:-none}"
export QT_QUICK_BACKEND="${QT_QUICK_BACKEND:-software}"
export QT_LINUX_ACCESSIBILITY_ALWAYS_ON="${QT_LINUX_ACCESSIBILITY_ALWAYS_ON:-0}"
exec python3 -OO -m dex_manager "$@"
EOF
chmod +x "$APPDIR/AppRun"

ARCH=x86_64 appimagetool "$APPDIR" "$ROOT_DIR/dist/Dex_Manager-1.0.0-x86_64.AppImage"
echo "[✓] Built $ROOT_DIR/dist/Dex_Manager-1.0.0-x86_64.AppImage"
