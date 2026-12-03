"""macOS Finder-inspired matte theme engine using strict White, Dark Blue, Black, and Dark Red.

Features smooth curved Finder-style sidebars, unified top toolbar chrome, rounded
navigation/selection pills, hairline column headers, and capsule breadcrumbs while
strictly avoiding neon hues or glowing borders and preserving exact Thunar typography.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from .font_resolver import FontSpec

ThemeVariant = Literal["obsidian_navy", "crisp_white_navy"]


@dataclass(frozen=True, slots=True)
class ThemePalette:
    """Strict 4-color matte palette (White, Dark Blue, Black, Dark Red)."""

    name: ThemeVariant
    # Surface & shell layers
    bg_canvas: str          # Outer window shell
    bg_chrome: str          # macOS Finder unified toolbar, sidebar, and status chrome
    bg_surface: str         # Primary Finder file view & inspector surface
    bg_elevated: str        # Alternate row / inner card
    bg_hover: str           # Subtle non-neon item hover
    # Dark Blue architectural layers
    bg_navy_dark: str       # Deep header / pressed button chrome
    bg_navy: str            # Primary selection pill, active tab, accent button
    bg_navy_hover: str      # Hovered dark blue control
    bg_navy_soft: str       # Soft blue tint for subtle hover / pills
    # Matte Dark Red accents (zero neon)
    accent_red_dark: str    # Deep burgundy container
    accent_red: str         # Matte crimson divider / delete / root / checkbox
    accent_red_hover: str   # Lifted matte crimson on hover
    # Crisp White & Black typography layers
    text_primary: str
    text_secondary: str
    text_muted: str
    text_on_chrome: str
    text_on_navy: str
    text_on_red: str
    # Clean hairline borders (zero glow)
    border_subtle: str
    border_navy: str
    border_focus: str
    border_red: str
    # Diff colors (non-neon!)
    diff_add_bg: str
    diff_del_bg: str


OBSIDIAN_NAVY_PALETTE = ThemePalette(
    name="obsidian_navy",
    bg_canvas="#080A0F",
    bg_chrome="#0E1524",
    bg_surface="#0D1017",
    bg_elevated="#121722",
    bg_hover="#182236",
    bg_navy_dark="#0C1730",
    bg_navy="#142952",
    bg_navy_hover="#1C3970",
    bg_navy_soft="#102244",
    accent_red_dark="#5C131D",
    accent_red="#851B29",
    accent_red_hover="#9E2232",
    text_primary="#F7F8FA",
    text_secondary="#DCE2EE",
    text_muted="#95A2BA",
    text_on_chrome="#F7F8FA",
    text_on_navy="#FFFFFF",
    text_on_red="#FFFFFF",
    border_subtle="#1B2740",
    border_navy="#274378",
    border_focus="#E8ECF4",
    border_red="#851B29",
    diff_add_bg="#12274A",
    diff_del_bg="#4D121B",
)

CRISP_WHITE_NAVY_PALETTE = ThemePalette(
    name="crisp_white_navy",
    bg_canvas="#EAEFF6",
    bg_chrome="#F4F7FC",
    bg_surface="#FFFFFF",
    bg_elevated="#F7F9FC",
    bg_hover="#E6ECF7",
    bg_navy_dark="#0D1B36",
    bg_navy="#142952",
    bg_navy_hover="#1C3970",
    bg_navy_soft="#DCE5F5",
    accent_red_dark="#5C131D",
    accent_red="#851B29",
    accent_red_hover="#9E2232",
    text_primary="#0B0D12",
    text_secondary="#1C2433",
    text_muted="#556175",
    text_on_chrome="#0B0D12",
    text_on_navy="#FFFFFF",
    text_on_red="#FFFFFF",
    border_subtle="#CED7E6",
    border_navy="#142952",
    border_focus="#0D1B36",
    border_red="#851B29",
    diff_add_bg="#DCE6F7",
    diff_del_bg="#F5DADE",
)


def get_palette(variant: str = "obsidian_navy") -> ThemePalette:
    if variant in ("crisp_white_navy", "macos_light"):
        return CRISP_WHITE_NAVY_PALETTE
    return OBSIDIAN_NAVY_PALETTE


def build_qpalette(palette: ThemePalette) -> object:
    """Build a synchronized Qt Fusion QPalette to eliminate theme-switch flashes."""
    from PyQt5.QtGui import QColor, QPalette

    qp = QPalette()
    qp.setColor(QPalette.Window, QColor(palette.bg_canvas))
    qp.setColor(QPalette.WindowText, QColor(palette.text_primary))
    qp.setColor(QPalette.Base, QColor(palette.bg_surface))
    qp.setColor(QPalette.AlternateBase, QColor(palette.bg_elevated))
    qp.setColor(QPalette.ToolTipBase, QColor(palette.bg_elevated))
    qp.setColor(QPalette.ToolTipText, QColor(palette.text_primary))
    qp.setColor(QPalette.Text, QColor(palette.text_primary))
    qp.setColor(QPalette.Button, QColor(palette.bg_chrome))
    qp.setColor(QPalette.ButtonText, QColor(palette.text_on_chrome))
    qp.setColor(QPalette.BrightText, QColor(palette.text_on_navy))
    qp.setColor(QPalette.Highlight, QColor(palette.bg_navy))
    qp.setColor(QPalette.HighlightedText, QColor(palette.text_on_navy))
    qp.setColor(QPalette.Mid, QColor(palette.border_subtle))
    qp.setColor(QPalette.Dark, QColor(palette.border_navy))
    qp.setColor(QPalette.Disabled, QPalette.Text, QColor(palette.text_muted))
    qp.setColor(QPalette.Disabled, QPalette.WindowText, QColor(palette.text_muted))
    qp.setColor(QPalette.Disabled, QPalette.ButtonText, QColor(palette.text_muted))
    return qp


def _compact_qss(raw_qss: str) -> str:
    """Strip QSS comments, blank lines, and indentation to reduce Qt style tree RAM."""
    lines: list[str] = []
    for raw_ln in raw_qss.splitlines():
        ln = raw_ln.strip()
        if not ln or (ln.startswith("/*") and ln.endswith("*/")):
            continue
        lines.append(ln)
    return "\n".join(lines)


def build_stylesheet(
    palette: ThemePalette,
    ui_font: FontSpec,
    mono_font: FontSpec,
    *,
    radius: int = 10,
) -> str:
    """Compile complete macOS Finder-style Qt stylesheet with exact Thunar fonts."""
    p = palette
    r_panel = max(8, radius)
    r_ctrl = max(6, radius - 2)
    r_item = max(5, radius - 3)
    r_pill = max(10, radius + 4)

    font_family = ui_font.family.replace('"', "")
    mono_family = mono_font.family.replace('"', "")
    font_size = f"{ui_font.size:g}"
    font_small = f"{max(8.0, ui_font.size - 1.2):g}"
    font_head = f"{ui_font.size + 1.5:g}"
    mono_size = f"{mono_font.size:g}"

    checked_bg = p.bg_navy
    checked_fg = p.text_on_navy
    chrome_hover = p.bg_navy_hover if p.name == "obsidian_navy" else p.bg_navy_soft
    chrome_hover_fg = p.text_on_navy if p.name == "obsidian_navy" else p.text_primary

    raw_qss = f"""
/* ── Global Base & Thunar Typography ─────────────────────────────── */
QWidget {{
    font-family: "{font_family}", "Outfit", "Cantarell", "Noto Sans", sans-serif;
    font-size: {font_size}pt;
    color: {p.text_primary};
    selection-background-color: {p.bg_navy};
    selection-color: {p.text_on_navy};
    outline: none;
}}

QMainWindow, QDialog {{
    background-color: {p.bg_canvas};
    color: {p.text_primary};
}}

/* ── macOS Unified Menu Bar ──────────────────────────────────────── */
QMenuBar {{
    background-color: {p.bg_chrome};
    color: {p.text_on_chrome};
    border-bottom: 1px solid {p.border_subtle};
    padding: 3px 10px;
    spacing: 4px;
}}

QMenuBar::item {{
    background: transparent;
    color: {p.text_on_chrome};
    padding: 4px 10px;
    border-radius: {r_item}px;
}}

QMenuBar::item:selected {{
    background-color: {p.bg_navy};
    color: {p.text_on_navy};
}}

QMenuBar::item:pressed {{
    background-color: {p.accent_red};
    color: {p.text_on_red};
}}

/* ── macOS Curved Popups & Context Menus ─────────────────────────── */
QMenu {{
    background-color: {p.bg_surface};
    color: {p.text_primary};
    border: 1px solid {p.border_subtle};
    border-radius: {r_panel}px;
    padding: 6px;
}}

QMenu::item {{
    padding: 6px 26px 6px 12px;
    border-radius: {r_item}px;
    margin: 1px 2px;
}}

QMenu::item:selected {{
    background-color: {p.bg_navy};
    color: {p.text_on_navy};
}}

QMenu::item:disabled {{
    color: {p.text_muted};
}}

QMenu::separator {{
    height: 1px;
    background-color: {p.border_subtle};
    margin: 5px 10px;
}}

/* ── macOS Finder Structural Divisions ───────────────────────────── */
QFrame#SectionCard, QFrame#PaneDivision,
QFrame#InspectorDivision, QFrame#BottomDrawerDivision {{
    background-color: {p.bg_surface};
    border: 1px solid {p.border_subtle};
    border-radius: {r_panel}px;
}}

QFrame#SidebarDivision {{
    background-color: {p.bg_chrome};
    border: 1px solid {p.border_subtle};
    border-radius: {r_panel}px;
}}

QScrollArea, QWidget#ScrollBody {{
    background-color: {p.bg_surface};
    border: none;
}}

QScrollArea#SidebarScroll, QWidget#SidebarScrollBody {{
    background-color: {p.bg_chrome};
    border: none;
}}

QScrollArea#InspectorScroll {{
    background-color: {p.bg_surface};
    border: none;
}}

QAbstractScrollArea::corner {{
    background-color: transparent;
}}

QLabel#SidebarSectionLabel {{
    color: {p.text_muted};
    font-size: {font_small}pt;
    font-weight: 700;
    letter-spacing: 0.6px;
}}

QLabel#MutedLabel {{
    color: {p.text_muted};
    font-size: {font_small}pt;
}}

QLabel#BreadcrumbSep {{
    color: {p.text_muted};
    padding: 0px 3px;
}}

QFrame#ToolbarSeparator {{
    background-color: {p.border_subtle};
    border: none;
}}

QFrame#PaneDivision[activePane="true"] {{
    border: 1px solid {p.border_navy};
}}

QFrame#PaneDivision[activePane="false"] {{
    border: 1px solid {p.border_subtle};
}}

QFrame#SidebarModeBar {{
    background-color: {p.bg_chrome};
    border-bottom: 1px solid {p.border_subtle};
    border-top-left-radius: {r_panel - 1}px;
    border-top-right-radius: {r_panel - 1}px;
}}

QFrame#HeaderDivision {{
    background-color: {p.bg_chrome};
    border: 1px solid {p.border_subtle};
    border-radius: {r_panel}px;
}}

QFrame#RootWarningBanner {{
    background-color: {p.accent_red_dark};
    border: 1px solid {p.accent_red};
    border-radius: {r_ctrl}px;
}}

QFrame#RootWarningBanner QLabel {{
    color: {p.text_on_red};
    font-weight: 600;
}}

QFrame#DivisionHeader {{
    background-color: {p.bg_chrome};
    border-bottom: 1px solid {p.border_subtle};
    border-top-left-radius: {r_panel - 1}px;
    border-top-right-radius: {r_panel - 1}px;
    padding: 5px 10px;
}}

QFrame#DivisionHeader QLabel {{
    color: {p.text_on_chrome};
    font-weight: 600;
}}

QFrame#RedAccentStripe {{
    background-color: {p.accent_red};
    border-radius: 2px;
}}

QFrame#SubCard {{
    background-color: {p.bg_elevated};
    border: 1px solid {p.border_subtle};
    border-radius: {r_ctrl}px;
}}

/* ── Clean Hairline Splitters ────────────────────────────────────── */
QSplitter::handle {{
    background-color: transparent;
}}

QSplitter::handle:horizontal {{
    width: 6px;
}}

QSplitter::handle:vertical {{
    height: 6px;
}}

QSplitter::handle:hover {{
    background-color: {p.bg_navy};
    border-radius: 3px;
}}

/* ── macOS Toolbar & Action Pills ────────────────────────────────── */
QPushButton, QToolButton {{
    background-color: {p.bg_navy};
    color: {p.text_on_navy};
    border: 1px solid {p.border_navy};
    border-radius: {r_ctrl}px;
    padding: 5px 11px;
    font-weight: 500;
}}

QPushButton:hover, QToolButton:hover {{
    background-color: {p.bg_navy_hover};
    border-color: {p.border_focus};
}}

QPushButton:pressed, QToolButton:pressed {{
    background-color: {p.bg_navy_dark};
    color: {p.text_on_navy};
}}

QPushButton:checked, QToolButton:checked {{
    background-color: {checked_bg};
    color: {checked_fg};
    border-color: {p.border_navy};
    font-weight: 600;
}}

QPushButton:disabled, QToolButton:disabled {{
    background-color: {p.bg_elevated};
    color: {p.text_muted};
    border-color: {p.border_subtle};
}}

QPushButton#DangerButton, QToolButton#DangerButton {{
    background-color: {p.accent_red};
    color: {p.text_on_red};
    border: 1px solid {p.border_red};
}}

QPushButton#DangerButton:hover, QToolButton#DangerButton:hover {{
    background-color: {p.accent_red_hover};
    border-color: {p.text_on_red};
}}

QPushButton#GhostButton, QToolButton#GhostButton {{
    background-color: transparent;
    color: {p.text_on_chrome};
    border: 1px solid transparent;
    border-radius: {r_ctrl}px;
}}

QFrame#HeaderDivision QToolButton {{
    padding: 0px 4px;
    min-height: 24px;
}}

QPushButton#GhostButton:hover, QToolButton#GhostButton:hover {{
    background-color: {chrome_hover};
    color: {chrome_hover_fg};
    border-color: transparent;
}}

QPushButton#GhostButton:checked, QToolButton#GhostButton:checked {{
    background-color: {p.bg_navy};
    color: {p.text_on_navy};
    border: 1px solid {p.border_navy};
    font-weight: 600;
}}

QPushButton#SidebarItem {{
    background-color: transparent;
    color: {p.text_on_chrome};
    border: 1px solid transparent;
    border-radius: {r_item}px;
    text-align: left;
    padding: 4px 8px;
    font-weight: 500;
}}

QPushButton#SidebarItem:hover {{
    background-color: {chrome_hover};
    color: {chrome_hover_fg};
}}

QPushButton#SidebarItem[activePlace="true"] {{
    background-color: {p.bg_navy};
    color: {p.text_on_navy};
    border: 1px solid {p.border_navy};
    font-weight: 600;
}}

QPushButton#WhitePillButton {{
    background-color: #FFFFFF;
    color: #0B0D12;
    border: 1px solid {p.border_navy};
    border-radius: {r_pill}px;
    padding: 5px 14px;
    font-weight: 600;
}}

QPushButton#WhitePillButton:hover {{
    background-color: #E7ECF5;
}}

/* ── macOS Pill Path / Breadcrumb Bar ────────────────────────────── */
QFrame#PathBarFrame {{
    background-color: {p.bg_surface};
    border: 1px solid {p.border_subtle};
    border-radius: {r_pill}px;
}}

QToolButton#BreadcrumbButton {{
    background-color: transparent;
    color: {p.text_primary};
    border: 1px solid transparent;
    border-radius: {r_item}px;
    padding: 4px 8px;
}}

QToolButton#BreadcrumbButton:hover {{
    background-color: {p.bg_navy_soft};
    color: {p.text_primary};
}}

QToolButton#BreadcrumbButton[currentSegment="true"] {{
    background-color: {p.bg_navy};
    color: {p.text_on_navy};
    font-weight: 600;
}}

QToolButton#BreadcrumbChevron {{
    background-color: transparent;
    color: {p.text_muted};
    border: none;
    border-radius: 5px;
    padding: 3px 4px;
}}

QToolButton#BreadcrumbChevron:hover {{
    background-color: {p.accent_red};
    color: {p.text_on_red};
}}

/* ── Inputs, Search, ComboBoxes ──────────────────────────────────── */
QLineEdit, QPlainTextEdit, QTextEdit, QSpinBox, QComboBox {{
    background-color: {p.bg_surface};
    color: {p.text_primary};
    border: 1px solid {p.border_subtle};
    border-radius: {r_ctrl}px;
    padding: 5px 10px;
}}

QLineEdit:focus, QPlainTextEdit:focus, QTextEdit:focus, QSpinBox:focus, QComboBox:focus {{
    border: 1px solid {p.border_navy};
}}

QComboBox::drop-down {{
    border: none;
    width: 24px;
}}

QComboBox QAbstractItemView {{
    background-color: {p.bg_surface};
    color: {p.text_primary};
    border: 1px solid {p.border_subtle};
    border-radius: {r_ctrl}px;
    selection-background-color: {p.bg_navy};
    selection-color: {p.text_on_navy};
}}

QPlainTextEdit#MonoPreview, QTextEdit#MonoPreview {{
    font-family: "{mono_family}", "JetBrains Mono", "DejaVu Sans Mono", monospace;
    font-size: {mono_size}pt;
    background-color: {p.bg_canvas if p.name == "obsidian_navy" else p.bg_elevated};
    border: 1px solid {p.border_subtle};
    border-radius: {r_ctrl}px;
}}

/* ── macOS Tabs ──────────────────────────────────────────────────── */
QTabWidget::pane {{
    border: none;
    background-color: transparent;
}}

QTabBar {{
    background-color: transparent;
}}

QTabBar::tab {{
    background-color: {p.bg_elevated};
    color: {p.text_muted};
    border: 1px solid {p.border_subtle};
    border-radius: {r_ctrl}px;
    padding: 5px 14px;
    margin-right: 4px;
    margin-top: 2px;
    margin-bottom: 2px;
}}

QTabBar::tab:hover {{
    background-color: {p.bg_hover};
    color: {p.text_primary};
}}

QTabBar::tab:selected {{
    background-color: {p.bg_navy};
    color: {p.text_on_navy};
    border: 1px solid {p.border_navy};
    border-bottom: 2px solid {p.accent_red};
    font-weight: 600;
}}

/* ── Finder File Lists, Column Headers & Sidebar Trees ───────────── */
QTreeView, QListView, QTableView, QListWidget, QTreeWidget, QTableWidget {{
    background-color: {p.bg_surface};
    alternate-background-color: {p.bg_elevated};
    color: {p.text_primary};
    border: none;
    border-radius: {r_ctrl}px;
    gridline-color: {p.border_subtle};
    padding: 4px;
}}

QTreeView#SidebarTree {{
    background-color: {p.bg_chrome};
    alternate-background-color: {p.bg_chrome};
    color: {p.text_on_chrome};
}}

QTreeView::item, QTableView::item {{
    padding: 3px 6px;
    border-radius: 0px;
    border: none;
}}

QListView::item, QListWidget::item, QTreeWidget::item {{
    padding: 3px 6px;
    border-radius: {r_item}px;
    border: 1px solid transparent;
}}

QTreeView::item:hover, QListView::item:hover, QTableView::item:hover,
QListWidget::item:hover, QTreeWidget::item:hover {{
    background-color: {p.bg_hover};
}}

QTreeView::item:selected, QTableView::item:selected {{
    background-color: {p.bg_navy};
    color: {p.text_on_navy};
    border: none;
}}

QListView::item:selected, QListWidget::item:selected, QTreeWidget::item:selected {{
    background-color: {p.bg_navy};
    color: {p.text_on_navy};
    border: 1px solid {p.border_navy};
}}

QHeaderView::section {{
    background-color: {p.bg_surface};
    color: {p.text_secondary};
    border: none;
    border-right: 1px solid {p.border_subtle};
    border-bottom: 1px solid {p.border_subtle};
    padding: 6px 10px;
    font-size: {font_small}pt;
    font-weight: 600;
}}

QHeaderView::section:hover {{
    background-color: {p.bg_elevated};
    color: {p.text_primary};
}}

QHeaderView::section:first {{
    border-top-left-radius: {r_item}px;
}}

QHeaderView::section:last {{
    border-top-right-radius: {r_item}px;
    border-right: none;
}}

/* ── Progress Bars & Sliders ─────────────────────────────────────── */
QProgressBar {{
    background-color: {p.bg_elevated};
    color: {p.text_primary};
    border: 1px solid {p.border_subtle};
    border-radius: 6px;
    text-align: center;
    min-height: 12px;
    font-size: {font_small}pt;
}}

QProgressBar::chunk {{
    background-color: {p.bg_navy};
    border-radius: 5px;
}}

QProgressBar[highUsage="true"]::chunk {{
    background-color: {p.accent_red};
}}

QSlider::groove:horizontal {{
    height: 4px;
    background-color: {p.border_subtle};
    border: none;
    border-radius: 2px;
}}

QSlider::handle:horizontal {{
    width: 14px;
    height: 14px;
    margin: -5px 0;
    background-color: #FFFFFF;
    border: 2px solid {p.bg_navy};
    border-radius: 7px;
}}

QSlider::handle:horizontal:hover {{
    background-color: {p.accent_red};
    border-color: #FFFFFF;
}}

/* ── macOS Slender Overlay-Style Pill Scrollbars ─────────────────── */
QScrollBar:vertical {{
    background: transparent;
    width: 9px;
    margin: 4px 2px;
}}

QScrollBar::handle:vertical {{
    background-color: {p.border_navy if p.name == "obsidian_navy" else p.border_subtle};
    border-radius: 3px;
    min-height: 28px;
}}

QScrollBar::handle:vertical:hover {{
    background-color: {p.accent_red};
}}

QScrollBar:horizontal {{
    background: transparent;
    height: 9px;
    margin: 2px 4px;
}}

QScrollBar::handle:horizontal {{
    background-color: {p.border_navy if p.name == "obsidian_navy" else p.border_subtle};
    border-radius: 3px;
    min-width: 28px;
}}

QScrollBar::handle:horizontal:hover {{
    background-color: {p.accent_red};
}}

QScrollBar::add-line, QScrollBar::sub-line, QScrollBar::add-page, QScrollBar::sub-page {{
    background: none;
    border: none;
    height: 0px;
    width: 0px;
}}

/* ── GroupBoxes & Checkboxes ─────────────────────────────────────── */
QGroupBox {{
    background-color: {p.bg_elevated};
    border: 1px solid {p.border_subtle};
    border-radius: {r_panel}px;
    margin-top: 12px;
    padding: 12px 10px 10px 10px;
    font-weight: 600;
}}

QGroupBox::title {{
    subcontrol-origin: margin;
    left: 14px;
    padding: 2px 8px;
    background-color: {p.bg_navy};
    color: {p.text_on_navy};
    border-radius: 6px;
}}

QCheckBox, QRadioButton {{
    spacing: 8px;
    color: {p.text_primary};
}}

QCheckBox::indicator, QRadioButton::indicator {{
    width: 16px;
    height: 16px;
    border: 1px solid {p.border_navy};
    background-color: {p.bg_surface};
}}

QCheckBox::indicator {{
    border-radius: 5px;
}}

QRadioButton::indicator {{
    border-radius: 8px;
}}

QCheckBox::indicator:checked, QRadioButton::indicator:checked {{
    background-color: {p.accent_red};
    border-color: {p.accent_red};
}}

/* ── Unified Toolbar & Finder Status Bar ─────────────────────────── */
QToolBar#MainAppToolbar {{
    background-color: {p.bg_canvas};
    border: none;
    padding: 4px 8px 2px 8px;
    spacing: 4px;
}}

QStatusBar, QStatusBar#StatusBarDivision {{
    background-color: {p.bg_chrome};
    color: {p.text_on_chrome};
    border-top: 1px solid {p.border_subtle};
    padding: 2px 12px;
}}

QStatusBar QLabel {{
    color: {p.text_on_chrome};
    font-size: {font_small}pt;
    padding: 0px 6px;
}}

QStatusBar::item {{
    border: none;
}}

/* ── Section Badges & Headings ───────────────────────────────────── */
QLabel#SectionBadge {{
    background-color: {p.accent_red};
    color: {p.text_on_red};
    border-radius: 6px;
    padding: 2px 8px;
    font-size: {font_small}pt;
    font-weight: 600;
}}

QLabel#HeadingLabel {{
    font-size: {font_head}pt;
    font-weight: 700;
}}
"""
    return _compact_qss(raw_qss)
