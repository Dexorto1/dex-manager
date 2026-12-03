# Dex Manager (`dex-manager`)

Lightweight, low-RAM cross-distro Linux file manager application combining **Nemo** and **Thunar** power tools inside a **macOS Finder-inspired** curved matte UI strictly using **White, Dark Blue, Black, and Dark Red** (no neon) with exact **Thunar font parity**.

## Key Features
- **macOS Finder Theme + Thunar Fonts**:
  - **macOS Finder Dark** (`obsidian_navy` / `--theme macos_dark`) and **macOS Finder Light** (`crisp_white_navy` / `--theme macos_light`) with rounded navigation pills, unified toolbar chrome, slender scrollbars, and flicker-free palette/QSS switching.
  - **Thunar Typography**: Automatically detects and applies the exact GTK/XFCE UI font used by Thunar (`xfconf-query`, `xsettings.xml`, `gtk-3.0/settings.ini`, `gtk-4.0/settings.ini`, `.gtkrc-2.0`, `gsettings`, `fc-match`).
- **All Sections & Divisions**:
  - **Unified Header Toolbar**: Navigation (`Back`, `Forward`, `Up`, `Home`, `Reload`), breadcrumb pill bar with chevron subfolder menus + `Ctrl+L` path entry with lazy completion, quick actions (`Upload`, `Download`, `Delete`, `Search`), view switchers (`Icons`, `Details`, `Compact`), synced zoom (`-`, `%`, `+`), split/preview/console/theme toggles, and root UID 0 warning banner.
  - **Sidebar Navigation (`Ctrl+B`)**: Switch between **Places** (XDG folders, `Recent`, `Starred`, `Trash` with count, `Bookmarks`, mounted partitions & **unmounted USB pendrives / secondary drives with click-to-mount** via `lsblk`/`udisks2`/`gio`, hotplug auto-refresh, safe unmount/eject, `Connect to Server`, `rclone` remotes) and **Directory Tree**.
  - **Multi-Tab & Dual-Pane Workspace (`F3`)**: Horizontal or vertical orthodox dual-pane split view, movable tabs (`Ctrl+T`, `Ctrl+Shift+T`), `F7`/`F8` Copy/Move to other pane, drag-and-drop, lazy Quick Filter (`/` or `Ctrl+S`), and lazy Deep Search (`Ctrl+F`).
  - **Dynamic Folder-Size Scrolling & O(1) Tree Layout**: Uniform row heights in Details view, `ScrollPerPixel` precision, and wheel/trackpad scroll speeds scaled logarithmically by folder item count (`proxy.rowCount()`), view mode, and icon zoom level.
  - **Zoom Range (`16px – 256px`)**: Synced toolbar `-`/`%`/`+`, status-bar zoom slider, `Ctrl+=`/`Ctrl+-`/`Ctrl+0`, and `Ctrl+Wheel` across Icon Grid, Details List, and Compact views.
  - **Preview & Inspector (`F4`, lazy-loaded)**: Image/text/archive/directory preview, Git status summary, Nemo emblems & notes, and MD5/SHA1/SHA256/SHA512 checksum verification.
  - **Workbench Console & Queue (`F9`, lazy-loaded)**: Embedded bash terminal synced to the active directory, background Operations Queue, and Undo/Redo timeline.
- **Nemo & Thunar Power Tools**:
  - **Thunar Bulk Renamer (`Shift+F2`)**, **Custom Actions (`%f/%F/%n/%N/%d/%D` + `uca.xml` import)**, **FreeDesktop Trash & Undo/Redo (`Ctrl+Z`/`Ctrl+Y`)**, **Properties/Permissions/OpenWith (`Alt+Return`)**, **Archives**, **File/Folder Diff**, **Disk Usage Analyzer**, **Live Transfer Progress Dialog** (size, rate, ETA, pause/resume/cancel), and **VFS (`ftp://`, `ftps://`, `cloud://` via `rclone`, `sftp://`/`smb://` via GVFS)**.

## Low-RAM Architecture
- Launches with `PYTHONMALLOC=malloc`, `MALLOC_ARENA_MAX=2`, `32 KiB` malloc trim/mmap thresholds, `-OO` docstring stripping, and periodic `gc.collect(2)` + `libc.malloc_trim(0)` (`Ctrl+Shift+M` triggers manual trim; live RSS shown on the status bar tooltip).
- Skips OpenGL/Mesa DRI (`QT_XCB_GL_INTEGRATION=none`) and heavy desktop platform theme plugins (`QT_QPA_PLATFORMTHEME` unset by default; set `DEX_MANAGER_KEEP_PLATFORMTHEME=1` to preserve them), bounds `QPixmapCache` (`256 KiB`) and image thumbnails (`2 MiB` cap with pixel guard), lazy-loads dialogs/panes/inspector/terminal/stdlib modules, and uses system `python3-pyqt5` when available to avoid duplicate bundled Qt5 libraries.

## Installation (All Linux Distros)
Default `--user` install stays isolated to `~/.local` without `sudo` and never alters existing file manager MIME associations unless `--set-default` is passed:
```bash
git clone https://github.com/Dexorto1/dex-manager.git
cd dex-manager
chmod +x dex-manager install.sh uninstall.sh
./install.sh --user            # Or: ./install.sh --system
./install.sh --user --set-default
```

For lowest memory usage on Debian/Ubuntu/Fedora/Arch, prefer your distro's native Qt5 package (`sudo apt install python3-pyqt5` / `sudo dnf install python3-qt5` / `sudo pacman -S python-pyqt5`).

Run directly without installing:
```bash
./dex-manager --theme macos_dark
# Or light theme / dual-pane split:
./dex-manager --theme macos_light --split
```

## Testing & Packaging
Run unit tests:
```bash
PYTHONMALLOC=malloc PYTHONPATH=src python3 -B -OO -m unittest discover -s tests -v
```

Build standalone zipapp or `.deb` package:
```bash
bash packaging/build_standalone.sh
bash packaging/deb/build_deb.sh
```

Additional distro recipes (`rpm`, Arch `PKGBUILD`, `AppImage`, `Flatpak`) live under [packaging/](packaging/).

## License
GNU General Public License v3.0 or later (`GPL-3.0-or-later`).
