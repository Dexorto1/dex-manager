#!/usr/bin/env bash
# ============================================================================
# Dex Manager — Safe Cross-Distro Linux Installer
# Never modifies system defaults or runs sudo in default --user mode.
# Supports Debian/Ubuntu/Mint, Fedora/RHEL, Arch/Manjaro, openSUSE, Void, Alpine, Nix
# ============================================================================
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
MODE="user"
SET_DEFAULT="false"

for arg in "$@"; do
    case "$arg" in
        --system) MODE="system" ;;
        --user) MODE="user" ;;
        --set-default) SET_DEFAULT="true" ;;
        -h|--help)
            echo "Usage: ./install.sh [--user | --system] [--set-default]"
            exit 0
            ;;
        *)
            echo "Unknown option: $arg" >&2
            exit 1
            ;;
    esac
done

echo "[Dex Manager] Installing ($MODE mode)..."

ensure_pyqt5() {
    for py in python3 python3.12 "$HOME/.local/share/dex-manager/venv/bin/python3"; do
        if command -v "$py" >/dev/null 2>&1 && "$py" -c "import PyQt5.QtWidgets" >/dev/null 2>&1; then
            echo "[✓] PyQt5 already available via $py."
            return 0
        fi
    done

    if [ -d "$HOME/snap/antigravity-cli/common/local/lib/python3.12/dist-packages" ]; then
        if PYTHONPATH="$HOME/snap/antigravity-cli/common/local/lib/python3.12/dist-packages" python3 -c "import PyQt5.QtWidgets" >/dev/null 2>&1; then
            echo "[✓] PyQt5 detected in local Python packages."
            return 0
        fi
    fi

    # Only use system package managers in explicit --system mode to prevent disrupting host in user mode
    if [ "$MODE" = "system" ]; then
        echo "[*] PyQt5 not detected in system Python; installing via distro package manager..."
        if command -v apt-get >/dev/null 2>&1; then
            sudo apt-get update && sudo apt-get install -y python3-pyqt5
        elif command -v dnf >/dev/null 2>&1; then
            sudo dnf install -y python3-qt5
        elif command -v pacman >/dev/null 2>&1; then
            sudo pacman -Sy --noconfirm python-pyqt5
        elif command -v zypper >/dev/null 2>&1; then
            sudo zypper install -y python3-qt5
        elif command -v apk >/dev/null 2>&1; then
            sudo apk add py3-qt5
        elif command -v xbps-install >/dev/null 2>&1; then
            sudo xbps-install -Sy python3-PyQt5
        fi
        if python3 -c "import PyQt5.QtWidgets" >/dev/null 2>&1; then
            return 0
        fi
    fi

    echo "[*] Setting up isolated user-local venv for Dex Manager..."
    local venv_dir="$HOME/.local/share/dex-manager/venv"
    mkdir -p "$(dirname "$venv_dir")"
    python3 -m venv "$venv_dir"
    "$venv_dir/bin/pip" install --upgrade pip
    "$venv_dir/bin/pip" install "PyQt5>=5.15.0"
}

if [ "$MODE" = "system" ]; then
    INSTALL_ROOT="/usr/local/share/dex-manager"
    BIN_TARGET="/usr/local/bin/dex-manager"
    DESKTOP_DIR="/usr/local/share/applications"
    ICON_SVG_DIR="/usr/local/share/icons/hicolor/scalable/apps"
    ICON_PNG_DIR="/usr/local/share/icons/hicolor/256x256/apps"

    ensure_pyqt5
    sudo mkdir -p "$INSTALL_ROOT/assets" "$DESKTOP_DIR" "$ICON_SVG_DIR" "$ICON_PNG_DIR"
    sudo cp -r "$SCRIPT_DIR/src" "$INSTALL_ROOT/"
    sudo cp "$SCRIPT_DIR/assets/dex-manager.svg" "$INSTALL_ROOT/assets/dex-manager.svg"
    sudo cp "$SCRIPT_DIR/assets/dex-manager.png" "$INSTALL_ROOT/assets/dex-manager.png"
    sudo cp "$SCRIPT_DIR/dex-manager" "$INSTALL_ROOT/dex-manager"
    sudo chmod +x "$INSTALL_ROOT/dex-manager"
    sudo ln -sf "$INSTALL_ROOT/dex-manager" "$BIN_TARGET"
    sudo cp "$SCRIPT_DIR/assets/dex-manager.desktop" "$DESKTOP_DIR/dex-manager.desktop"
    sudo cp "$SCRIPT_DIR/assets/dex-manager.svg" "$ICON_SVG_DIR/dex-manager.svg"
    sudo cp "$SCRIPT_DIR/assets/dex-manager.png" "$ICON_PNG_DIR/dex-manager.png"
    sudo gtk-update-icon-cache -f -t /usr/local/share/icons/hicolor >/dev/null 2>&1 || true
    sudo update-desktop-database "$DESKTOP_DIR" >/dev/null 2>&1 || true
else
    INSTALL_ROOT="$HOME/.local/share/dex-manager"
    BIN_DIR="$HOME/.local/bin"
    DESKTOP_DIR="$HOME/.local/share/applications"
    ICON_SVG_DIR="$HOME/.local/share/icons/hicolor/scalable/apps"
    ICON_PNG_DIR="$HOME/.local/share/icons/hicolor/256x256/apps"

    ensure_pyqt5
    mkdir -p "$INSTALL_ROOT/assets" "$BIN_DIR" "$DESKTOP_DIR" "$ICON_SVG_DIR" "$ICON_PNG_DIR"
    cp -r "$SCRIPT_DIR/src" "$INSTALL_ROOT/"
    cp "$SCRIPT_DIR/assets/dex-manager.svg" "$INSTALL_ROOT/assets/dex-manager.svg"
    cp "$SCRIPT_DIR/assets/dex-manager.png" "$INSTALL_ROOT/assets/dex-manager.png"
    cp "$SCRIPT_DIR/dex-manager" "$INSTALL_ROOT/dex-manager"
    chmod +x "$INSTALL_ROOT/dex-manager"
    ln -sf "$INSTALL_ROOT/dex-manager" "$BIN_DIR/dex-manager"
    cp "$SCRIPT_DIR/assets/dex-manager.desktop" "$DESKTOP_DIR/dex-manager.desktop"
    sed -i "s|^Exec=dex-manager|Exec=$BIN_DIR/dex-manager|g" "$DESKTOP_DIR/dex-manager.desktop"
    sed -i "s|^Icon=dex-manager|Icon=$ICON_PNG_DIR/dex-manager.png|g" "$DESKTOP_DIR/dex-manager.desktop"
    cp "$SCRIPT_DIR/assets/dex-manager.svg" "$ICON_SVG_DIR/dex-manager.svg"
    cp "$SCRIPT_DIR/assets/dex-manager.png" "$ICON_PNG_DIR/dex-manager.png"
    gtk-update-icon-cache -f -t "$HOME/.local/share/icons/hicolor" >/dev/null 2>&1 || true
    update-desktop-database "$DESKTOP_DIR" >/dev/null 2>&1 || true
fi

if [ "$SET_DEFAULT" = "true" ] && command -v xdg-mime >/dev/null 2>&1; then
    xdg-mime default dex-manager.desktop inode/directory
    echo "[✓] Registered dex-manager.desktop as default directory handler."
else
    echo "[i] Kept your existing default file manager unchanged (pass --set-default to override)."
fi

echo "[✓] Dex Manager installed. Launch with 'dex-manager' or from your application menu."
