"""Tests for CLI parsing, desktop/SVG packaging assets, and static AST/compile validation."""

from __future__ import annotations

import ast
import configparser
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

from dex_manager.app import parse_args

PROJECT_ROOT = Path(__file__).resolve().parents[1]


class TestCliAndStaticIntegrity(unittest.TestCase):
    def test_cli_parse_args(self) -> None:
        ns = parse_args(["--theme", "crisp_white_navy", "--split", "/tmp"])
        self.assertEqual(ns.theme, "crisp_white_navy")
        self.assertTrue(ns.split)
        self.assertEqual(ns.paths, ["/tmp"])

    def test_all_python_files_compile_and_parse_ast(self) -> None:
        py_files = sorted(PROJECT_ROOT.glob("src/**/*.py")) + sorted(PROJECT_ROOT.glob("tests/**/*.py"))
        self.assertGreaterEqual(len(py_files), 25)
        for py in py_files:
            src_text = py.read_text(encoding="utf-8")
            compile(src_text, str(py), "exec")
            ast.parse(src_text, filename=str(py))

    def test_expected_ui_classes_exist_in_ast(self) -> None:
        expected = {
            "src/dex_manager/ui/main_window.py": {"MainWindow"},
            "src/dex_manager/ui/toolbar.py": {"BreadcrumbBar", "HeaderToolbar"},
            "src/dex_manager/ui/sidebar.py": {"SidebarDivision"},
            "src/dex_manager/ui/pane.py": {"FilePane"},
            "src/dex_manager/ui/fs_model.py": {"DirectoryTableModel", "DirectorySortFilterProxy"},
            "src/dex_manager/ui/inspector.py": {"InspectorDivision"},
            "src/dex_manager/ui/bottom_drawer.py": {"BottomDrawerDivision"},
            "src/dex_manager/ui/dialogs/bulk_rename.py": {"BulkRenameDialog"},
            "src/dex_manager/ui/dialogs/properties.py": {"PropertiesDialog"},
            "src/dex_manager/ui/dialogs/custom_actions.py": {"CustomActionsDialog"},
            "src/dex_manager/ui/dialogs/preferences.py": {"PreferencesDialog"},
            "src/dex_manager/ui/dialogs/archive_dialog.py": {"ArchiveCreateDialog"},
            "src/dex_manager/ui/dialogs/diff_dialog.py": {"DiffDialog"},
            "src/dex_manager/ui/dialogs/disk_usage.py": {"DiskUsageDialog"},
            "src/dex_manager/ui/dialogs/connect_server.py": {"ConnectServerDialog"},
            "src/dex_manager/ui/dialogs/conflict.py": {"ConflictDialog"},
            "src/dex_manager/ui/dialogs/transfer_dialog.py": {"TransferProgressDialog"},
        }
        for rel_path, class_names in expected.items():
            tree = ast.parse((PROJECT_ROOT / rel_path).read_text(encoding="utf-8"))
            found = {node.name for node in tree.body if isinstance(node, ast.ClassDef)}
            self.assertTrue(class_names.issubset(found), f"Missing {class_names - found} in {rel_path}")

        tb_src = (PROJECT_ROOT / "src/dex_manager/ui/toolbar.py").read_text(encoding="utf-8")
        for sym in (
            "zoomInClicked",
            "zoomOutClicked",
            "zoomResetClicked",
            "set_zoom_percent",
            "uploadClicked",
            "downloadClicked",
            "deleteClicked",
        ):
            self.assertIn(sym, tb_src)

        model_src = (PROJECT_ROOT / "src/dex_manager/ui/fs_model.py").read_text(encoding="utf-8")
        self.assertIn("def set_icon_zoom(", model_src)
        self.assertIn("QSize(-1, self._row_height_hint)", model_src)
        self.assertIn("html.escape", model_src)

        pane_src = (PROJECT_ROOT / "src/dex_manager/ui/pane.py").read_text(encoding="utf-8")
        self.assertIn("self._config.icon_size = new_sz", pane_src)
        self.assertIn("MAX_ICON_SIZE", pane_src)
        self.assertIn("compute_detail_icon_size", pane_src)
        self.assertIn("doItemsLayout()", pane_src)
        self.assertIn("_hover_tip_timer", pane_src)
        self.assertIn("QEvent.ToolTip", pane_src)
        self.assertNotIn("view.activated.connect", pane_src)

        icons_src = (PROJECT_ROOT / "src/dex_manager/ui/icons.py").read_text(encoding="utf-8")
        self.assertIn("stroke_w", icons_src)
        self.assertIn("s * 0.59", icons_src)

        mw_src = (PROJECT_ROOT / "src/dex_manager/ui/main_window.py").read_text(encoding="utf-8")
        self.assertIn("windowClosed = pyqtSignal(object)", mw_src)
        self.assertIn("setRange(MIN_ICON_SIZE, MAX_ICON_SIZE)", mw_src)
        self.assertIn("build_qpalette", mw_src)
        self.assertIn("QToolTip.setPalette", mw_src)
        self.assertIn("setUpdatesEnabled(False)", mw_src)
        self.assertNotIn("self._conflict_default", mw_src)

        self.assertIn("ToolbarSeparator", tb_src)
        for ui_py in (PROJECT_ROOT / "src/dex_manager/ui").glob("**/*.py"):
            self.assertNotIn("opacity:", ui_py.read_text(encoding="utf-8"), f"Invalid Qt opacity QSS in {ui_py}")

        app_src = (PROJECT_ROOT / "src/dex_manager/app.py").read_text(encoding="utf-8")
        self.assertIn("win.windowClosed.connect(_on_win_closed)", app_src)

        props_src = (PROJECT_ROOT / "src/dex_manager/ui/dialogs/properties.py").read_text(encoding="utf-8")
        self.assertIn("allow_subprocess=True", props_src)
        self.assertIn("Read-Only", props_src)

    def test_desktop_entry_and_svg_icon_valid(self) -> None:
        desktop = PROJECT_ROOT / "assets" / "dex-manager.desktop"
        cp = configparser.ConfigParser(interpolation=None)
        cp.read(desktop, encoding="utf-8")
        self.assertTrue(cp.has_section("Desktop Entry"))
        self.assertEqual(cp["Desktop Entry"]["Name"], "Dex Manager")
        self.assertIn("inode/directory", cp["Desktop Entry"]["MimeType"])

        svg = PROJECT_ROOT / "assets" / "dex-manager.svg"
        tree = ET.parse(svg)
        self.assertTrue(tree.getroot().tag.endswith("svg"))


if __name__ == "__main__":
    unittest.main()
