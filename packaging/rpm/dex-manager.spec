Name:           dex-manager
Version:        1.0.0
Release:        1%{?dist}
Summary:        Professional cross-distro Linux file manager combining Nemo & Thunar tools
License:        GPL-3.0-or-later
BuildArch:      noarch

Requires:       python3 >= 3.10
Requires:       python3-qt5
Recommends:     xdg-utils udisks2

%description
Dex Manager is a professional Linux file manager featuring Nemo and Thunar
power tools, dual-pane split view, bulk renamer, custom actions, POSIX
permissions matrix, archive extraction/creation, file/folder diff, disk
usage analyzer, and Thunar-matched font typography.

%install
mkdir -p %{buildroot}%{_datadir}/dex-manager/assets
mkdir -p %{buildroot}%{_bindir}
mkdir -p %{buildroot}%{_datadir}/applications
mkdir -p %{buildroot}%{_datadir}/icons/hicolor/scalable/apps
mkdir -p %{buildroot}%{_datadir}/icons/hicolor/256x256/apps
cp -r src %{buildroot}%{_datadir}/dex-manager/
install -m 0755 dex-manager %{buildroot}%{_datadir}/dex-manager/dex-manager
ln -sf %{_datadir}/dex-manager/dex-manager %{buildroot}%{_bindir}/dex-manager
install -m 0644 assets/dex-manager.desktop %{buildroot}%{_datadir}/applications/dex-manager.desktop
install -m 0644 assets/dex-manager.svg %{buildroot}%{_datadir}/icons/hicolor/scalable/apps/dex-manager.svg
install -m 0644 assets/dex-manager.png %{buildroot}%{_datadir}/icons/hicolor/256x256/apps/dex-manager.png
install -m 0644 assets/dex-manager.svg %{buildroot}%{_datadir}/dex-manager/assets/dex-manager.svg
install -m 0644 assets/dex-manager.png %{buildroot}%{_datadir}/dex-manager/assets/dex-manager.png

%files
%{_bindir}/dex-manager
%{_datadir}/dex-manager/
%{_datadir}/applications/dex-manager.desktop
%{_datadir}/icons/hicolor/scalable/apps/dex-manager.svg
%{_datadir}/icons/hicolor/256x256/apps/dex-manager.png
