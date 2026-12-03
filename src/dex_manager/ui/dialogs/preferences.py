"""Preferences dialog: Thunar font matching, 4-color theme variant, behavior, and default handler."""

from __future__ import annotations

import subprocess
from typing import Optional

from PyQt5.QtCore import pyqtSignal
from PyQt5.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFontComboBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)
from PyQt5.QtCore import Qt

from ...core.config import AppConfig
from ...core.font_resolver import FontSpec, detect_thunar_font


class PreferencesDialog(QDialog):
    """Comprehensive Dex Manager Preferences dialog."""

    settingsApplied = pyqtSignal()

    def __init__(self, config: AppConfig, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Preferences — Dex Manager")
        self.resize(560, 490)
        self._config = config
        self._detected_font: FontSpec = detect_thunar_font()

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(10)

        tabs = QTabWidget(self)
        layout.addWidget(tabs, 1)

        # Tab 1: Appearance & Thunar Fonts
        t_app = QWidget()
        a_lay = QVBoxLayout(t_app)

        grp_theme = QGroupBox("macOS Finder Theme Palette & Smooth Curves (No Neon)")
        f_theme = QFormLayout(grp_theme)
        self._theme_combo = QComboBox()
        self._theme_combo.addItem("macOS Finder Dark — Black & Dark Blue (Dark Red Accents)", "obsidian_navy")
        self._theme_combo.addItem("macOS Finder Light — White & Dark Blue (Dark Red Accents)", "crisp_white_navy")
        self._theme_combo.setCurrentIndex(0 if config.theme_variant == "obsidian_navy" else 1)

        self._radius_spin = QSpinBox()
        self._radius_spin.setRange(6, 20)
        self._radius_spin.setSuffix(" px")
        self._radius_spin.setValue(config.corner_radius)
        f_theme.addRow("Color Palette:", self._theme_combo)
        f_theme.addRow("Corner Curve Radius:", self._radius_spin)
        a_lay.addWidget(grp_theme)

        grp_font = QGroupBox("Typography (Thunar Font Sync)")
        f_font = QFormLayout(grp_font)
        self._lbl_detected = QLabel(
            f"{self._detected_font.family} {self._detected_font.size:g}pt (from {self._detected_font.source})"
        )
        self._cb_match_thunar = QCheckBox("Use exact same font as Thunar / GTK desktop")
        self._cb_match_thunar.setChecked(config.match_thunar_font)
        self._font_combo = QFontComboBox()
        self._font_combo.setCurrentFont(self._font_combo.font())
        idx_f = self._font_combo.findText(config.custom_font_family)
        if idx_f >= 0:
            self._font_combo.setCurrentIndex(idx_f)
        self._font_size = QDoubleSpinBox()
        self._font_size.setRange(7.0, 24.0)
        self._font_size.setSingleStep(0.5)
        self._font_size.setValue(config.custom_font_size)

        self._cb_match_thunar.toggled.connect(self._toggle_custom_font)
        self._toggle_custom_font(config.match_thunar_font)

        f_font.addRow("Detected Thunar Font:", self._lbl_detected)
        f_font.addRow("", self._cb_match_thunar)
        f_font.addRow("Custom Font Family:", self._font_combo)
        f_font.addRow("Custom Font Size:", self._font_size)
        a_lay.addWidget(grp_font)
        a_lay.addStretch(1)
        tabs.addTab(t_app, "Appearance & Fonts")

        # Tab 2: Behavior & Views
        t_beh = QWidget()
        b_lay = QFormLayout(t_beh)
        self._def_view = QComboBox()
        self._def_view.addItem("Details List View", "details")
        self._def_view.addItem("Icon Grid View", "icons")
        self._def_view.addItem("Compact View", "compact")
        self._def_view.setCurrentIndex(max(0, self._def_view.findData(config.default_view_mode)))

        self._date_fmt = QComboBox()
        self._date_fmt.addItem("ISO (2026-12-02 14:30)", "%Y-%m-%d %H:%M")
        self._date_fmt.addItem("ISO With Seconds", "%Y-%m-%d %H:%M:%S")
        self._date_fmt.addItem("Day-Month-Year", "%d %b %Y %H:%M")
        self._date_fmt.setCurrentIndex(max(0, self._date_fmt.findData(config.date_format)))

        self._cb_folders_first = QCheckBox("Sort folders before files")
        self._cb_folders_first.setChecked(config.folders_first)
        self._cb_single_click = QCheckBox("Single-click to open items")
        self._cb_single_click.setChecked(config.single_click_open)
        self._cb_folder_counts = QCheckBox("Show item counts for directories")
        self._cb_folder_counts.setChecked(config.show_folder_item_count)
        self._cb_thumbs = QCheckBox("Show image thumbnails")
        self._cb_thumbs.setChecked(config.show_thumbnails)
        self._cb_confirm_trash = QCheckBox("Confirm before moving to Trash")
        self._cb_confirm_trash.setChecked(config.confirm_trash)
        self._cb_confirm_perm = QCheckBox("Confirm before permanent deletion")
        self._cb_confirm_perm.setChecked(config.confirm_permanent_delete)
        self._cb_low_ram = QCheckBox("Low-RAM mode (release unused split panes, tree models & heap)")
        self._cb_low_ram.setChecked(config.low_ram_mode)

        b_lay.addRow("Default View Mode:", self._def_view)
        b_lay.addRow("Date Format:", self._date_fmt)
        b_lay.addRow("", self._cb_folders_first)
        b_lay.addRow("", self._cb_single_click)
        b_lay.addRow("", self._cb_folder_counts)
        b_lay.addRow("", self._cb_thumbs)
        b_lay.addRow("", self._cb_confirm_trash)
        b_lay.addRow("", self._cb_confirm_perm)
        b_lay.addRow("", self._cb_low_ram)
        tabs.addTab(t_beh, "Behavior & Display")

        # Tab 3: Linux Integration
        t_sys = QWidget()
        s_lay = QVBoxLayout(t_sys)
        info_lbl = QLabel(
            "By default, Dex Manager never modifies your existing system file manager or MIME defaults.\n"
            "Use the optional button below only if you explicitly want folders (inode/directory) to open with Dex Manager."
        )
        info_lbl.setWordWrap(True)
        s_lay.addWidget(info_lbl)
        self._lbl_cur_handler = QLabel(f"Current system folder handler: {self._query_default_fm()}")
        self._lbl_cur_handler.setObjectName("MutedLabel")
        s_lay.addWidget(self._lbl_cur_handler)
        btn_def_fm = QPushButton("Set Dex Manager as Default File Manager")
        btn_def_fm.clicked.connect(self._set_default_fm)
        s_lay.addWidget(btn_def_fm)
        s_lay.addStretch(1)
        tabs.addTab(t_sys, "System Integration")

        btns = QHBoxLayout()
        btns.addStretch(1)
        btn_cancel = QPushButton("Cancel")
        btn_cancel.clicked.connect(self.reject)
        btn_apply = QPushButton("Apply & Save")
        btn_apply.setObjectName("WhitePillButton")
        btn_apply.clicked.connect(self._save_and_close)
        btns.addWidget(btn_cancel)
        btns.addWidget(btn_apply)
        layout.addLayout(btns)

    def _toggle_custom_font(self, match_thunar: bool) -> None:
        self._font_combo.setEnabled(not match_thunar)
        self._font_size.setEnabled(not match_thunar)

    def _query_default_fm(self) -> str:
        try:
            proc = subprocess.run(
                ["xdg-mime", "query", "default", "inode/directory"],
                capture_output=True,
                text=True,
                timeout=1.0,
                check=False,
            )
            if proc.returncode == 0 and proc.stdout.strip():
                return proc.stdout.strip()
        except Exception:
            pass
        return "(unchanged / system default)"

    def _set_default_fm(self) -> None:
        try:
            subprocess.run(
                ["xdg-mime", "default", "dex-manager.desktop", "inode/directory"],
                check=True,
                capture_output=True,
                text=True,
            )
            self._lbl_cur_handler.setText(f"Current system folder handler: {self._query_default_fm()}")
            QMessageBox.information(
                self,
                "Default Handler Updated",
                "Registered dex-manager.desktop as default inode/directory handler.",
            )
        except Exception as exc:
            QMessageBox.warning(
                self,
                "xdg-mime Notice",
                f"Could not invoke xdg-mime automatically ({exc}). Run ./install.sh --set-default on your Linux host.",
            )

    def _save_and_close(self) -> None:
        self._config.theme_variant = self._theme_combo.currentData()
        self._config.corner_radius = self._radius_spin.value()
        self._config.match_thunar_font = self._cb_match_thunar.isChecked()
        self._config.custom_font_family = self._font_combo.currentFont().family()
        self._config.custom_font_size = self._font_size.value()
        self._config.default_view_mode = str(self._def_view.currentData() or "details")
        self._config.date_format = str(self._date_fmt.currentData() or "%Y-%m-%d %H:%M")
        self._config.folders_first = self._cb_folders_first.isChecked()
        self._config.single_click_open = self._cb_single_click.isChecked()
        self._config.show_folder_item_count = self._cb_folder_counts.isChecked()
        self._config.show_thumbnails = self._cb_thumbs.isChecked()
        self._config.confirm_trash = self._cb_confirm_trash.isChecked()
        self._config.confirm_permanent_delete = self._cb_confirm_perm.isChecked()
        self._config.low_ram_mode = self._cb_low_ram.isChecked()
        self._config.save()
        self.settingsApplied.emit()
        self.accept()
