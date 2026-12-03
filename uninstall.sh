#!/usr/bin/env bash
set -euo pipefail

rm -f "$HOME/.local/bin/dex-manager"
rm -f "$HOME/.local/share/applications/dex-manager.desktop"
rm -f "$HOME/.local/share/icons/hicolor/scalable/apps/dex-manager.svg"
rm -f "$HOME/.local/share/icons/hicolor/256x256/apps/dex-manager.png"
rm -rf "$HOME/.local/share/dex-manager"

if [ "${1:-}" = "--system" ]; then
    sudo rm -f /usr/local/bin/dex-manager
    sudo rm -f /usr/local/share/applications/dex-manager.desktop
    sudo rm -f /usr/local/share/icons/hicolor/scalable/apps/dex-manager.svg
    sudo rm -f /usr/local/share/icons/hicolor/256x256/apps/dex-manager.png
    sudo rm -rf /usr/local/share/dex-manager
fi

echo "[✓] Dex Manager uninstalled (existing system defaults untouched)."
