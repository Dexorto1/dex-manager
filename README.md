# Dex Manager (`dex-manager`)

Lightweight, low-RAM cross-distro Linux file manager application combining **Nemo** and **Thunar** power tools inside a **macOS Finder-inspired** curved matte UI strictly using **White, Dark Blue, Black, and Dark Red** (no neon) with exact **Thunar font parity**.

## Key Features
- **macOS Finder Theme + Thunar Fonts**:
  - **macOS Finder Dark** (`obsidian_navy` / `--theme macos_dark`) and **macOS Finder Light** (`crisp_white_navy` / `--theme macos_light`) with rounded navigation pills, unified toolbar chrome, slender scrollbars, and zero-flicker atomic theme switching.
  - **Thunar Typography**: Automatically detects and applies the exact GTK/XFCE UI font used by Thunar (`xfconf-query`, `xsettings.xml`, `gtk-3.0/settings.ini`, `gtk-4.0/settings.ini`, `.gtkrc-2.0`, `gsettings`, `fc-match`).
- **All Sections & Divisions**:
  - **Unified Header Toolbar**: Navigation (`Back`, `Forward`, `Up`, `Home`, `Reload`), breadcrumb pill bar with chevron subfolder menus + `Ctrl+L` path entry with tab completion, quick actions (`Upload`, `Download`, `Delete`, `Search`), view switchers (`Icons`, `Details`, `Compact`), explicit zoom controls (`-`, `%`, `+`), split/preview/console/theme toggles, and root UID 0 warning banner.
  - **Sidebar Navigation (`Ctrl+B`)**: Switch between **Places** (XDG folders, `Recent`, `Starred`, `Trash` with count, `Bookmarks`, mounted drives with usage bars & unmount/eject, `Connect to Server`, Cloud remotes) and **Directory Tree**.
  - **Multi-Tab & Dual-Pane Workspace (`F3`)**: Horizontal or vertical orthodox dual-pane split view, movable tabs (`Ctrl+T`, `Ctrl+Shift+T`), `F7`/`F8` Copy/Move to other pane, drag-and-drop, Quick Filter (`/` or `Ctrl+S`), and Recursive Name + Content Search (`Ctrl+F`).
  - **Zoom Range (`16px – 256px`)**: Synced toolbar `-`/`%`/`+`, status-bar zoom slider, `Ctrl+=`/`Ctrl+-`/`Ctrl+0`, and `Ctrl+Wheel` across Icon Grid, Details List, and Compact views.
  - **Preview & Inspector (`F4`)**: Image/text/archive/directory preview, Git status summary, Nemo emblems & notes, and MD5/SHA1/SHA256/SHA512 checksum verification.
  - **Workbench Console & Queue (`F9`)**: Embedded bash terminal synced to the active directory, background Operations Queue, and Undo/Redo timeline.
- **Nemo & Thunar Power Tools**:
  - **Thunar Bulk Renamer (`Shift+F2`)**, **Custom Actions (`%f/%F/%n/%N/%d/%D` + `uca.xml` import)**, **FreeDesktop Trash & Undo/Redo (`Ctrl+Z`/`Ctrl+Y`)**, **Properties/Permissions/OpenWith (`Alt+Return`)**, **Archives**, **File/Folder Diff**, **Disk Usage Analyzer**, **Live Transfer Progress Dialog** (size, rate, ETA, pause/resume/cancel), and **VFS (`ftp://`, `ftps://`, `cloud://` via `rclone`, `sftp://`/`smb://` via GVFS)**.

## Installation (All Linux Distros)
```bash
git clone https://github.com/Dexorto1/dex-manager.git
cd dex-manager
chmod +x dex-manager install.sh uninstall.sh
./install.sh --user            # Or: ./install.sh --system
./install.sh --user --set-default
```

Run directly without installing:
```bash
./dex-manager --theme macos_dark
# Or light theme / dual-pane split:
./dex-manager --theme macos_light --split
```

## Testing & Packaging
Run tests:
```bash
PYTHONPATH=src python3 -O -m unittest discover -s tests -v
```

Build standalone zipapp or `.deb` package:
```bash
bash packaging/build_standalone.sh
bash packaging/deb/build_deb.sh
```

Additional distro recipes (`rpm`, Arch `PKGBUILD`, `AppImage`, `Flatpak`) live under `packaging/`.

## License
GNU General Public License v3.0 or later (`GPL-3.0-or-later`).
