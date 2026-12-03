#!/usr/bin/env bash
# Build Debian/Ubuntu/Mint .deb package for dex-manager (dpkg-deb or pure ar+tar)
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
DIST_DIR="$ROOT_DIR/dist"
PKG_DIR="$DIST_DIR/deb-build"
VERSION="1.0.0"
DEB_OUT="$DIST_DIR/dex-manager_${VERSION}_all.deb"

rm -rf "$PKG_DIR"
mkdir -p "$PKG_DIR/DEBIAN"
mkdir -p "$PKG_DIR/usr/share/dex-manager/assets"
mkdir -p "$PKG_DIR/usr/bin"
mkdir -p "$PKG_DIR/usr/share/applications"
mkdir -p "$PKG_DIR/usr/share/icons/hicolor/scalable/apps"
mkdir -p "$PKG_DIR/usr/share/icons/hicolor/256x256/apps"

cp -r "$ROOT_DIR/src" "$PKG_DIR/usr/share/dex-manager/"
find "$PKG_DIR" -type d -name "__pycache__" -exec rm -rf {} +
cp "$ROOT_DIR/dex-manager" "$PKG_DIR/usr/share/dex-manager/dex-manager"
chmod 755 "$PKG_DIR/usr/share/dex-manager/dex-manager"
ln -sf "/usr/share/dex-manager/dex-manager" "$PKG_DIR/usr/bin/dex-manager"
cp "$ROOT_DIR/assets/dex-manager.desktop" "$PKG_DIR/usr/share/applications/dex-manager.desktop"
cp "$ROOT_DIR/assets/dex-manager.svg" "$PKG_DIR/usr/share/icons/hicolor/scalable/apps/dex-manager.svg"
cp "$ROOT_DIR/assets/dex-manager.png" "$PKG_DIR/usr/share/icons/hicolor/256x256/apps/dex-manager.png"
cp "$ROOT_DIR/assets/dex-manager.svg" "$PKG_DIR/usr/share/dex-manager/assets/dex-manager.svg"
cp "$ROOT_DIR/assets/dex-manager.png" "$PKG_DIR/usr/share/dex-manager/assets/dex-manager.png"

cat > "$PKG_DIR/DEBIAN/control" <<EOF
Package: dex-manager
Version: $VERSION
Section: utils
Priority: optional
Architecture: all
Depends: python3 (>= 3.10), python3-pyqt5
Recommends: xdg-utils, udisks2, git, p7zip-full
Maintainer: Dexorto1 <250877741+Dexorto1@users.noreply.github.com>
Homepage: https://github.com/Dexorto1/dex-manager
Description: Professional cross-distro Linux file manager
 Dex Manager combines Nemo and Thunar power tools (dual-pane split view,
 multi-tab workspace, Thunar Bulk Renamer, Custom Actions, POSIX Permissions,
 Trash spec, Disk Usage Analyzer, Diff, Archives, Checksums) with a matte
 curved White, Dark Blue, Black, and Dark Red theme matching Thunar fonts.
EOF

mkdir -p "$DIST_DIR"
rm -f "$DEB_OUT"

if command -v dpkg-deb >/dev/null 2>&1; then
    dpkg-deb --build "$PKG_DIR" "$DEB_OUT"
else
    WORK="$DIST_DIR/deb-ar-work"
    rm -rf "$WORK"
    mkdir -p "$WORK"
    printf "2.0\n" > "$WORK/debian-binary"
    (cd "$PKG_DIR/DEBIAN" && tar -czf "$WORK/control.tar.gz" .)
    (cd "$PKG_DIR" && tar --exclude=./DEBIAN -cJf "$WORK/data.tar.xz" .)
    (cd "$WORK" && ar rcs "$DEB_OUT" debian-binary control.tar.gz data.tar.xz)
    rm -rf "$WORK"
fi

rm -rf "$PKG_DIR"
echo "[✓] Built $DEB_OUT"
