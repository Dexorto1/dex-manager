"""Tests for Thunar-compatible font resolution."""

from __future__ import annotations

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from dex_manager.core.font_resolver import detect_thunar_font, parse_gtk_font_string


class TestFontResolver(unittest.TestCase):
    def test_parse_gtk_comma_and_space_formats(self) -> None:
        f1 = parse_gtk_font_string("Outfit,  10")
        self.assertEqual(f1.family, "Outfit")
        self.assertEqual(f1.size, 10.0)

        f2 = parse_gtk_font_string("Noto Sans Semi-Bold Italic 11.5")
        self.assertEqual(f2.family, "Noto Sans")
        self.assertEqual(f2.size, 11.5)
        self.assertEqual(f2.weight, "semibold")
        self.assertTrue(f2.italic)

        f3 = parse_gtk_font_string("")
        self.assertEqual(f3.family, "Outfit")
        self.assertEqual(f3.size, 10.0)

    def test_priority_xfce_over_gtk3_over_gtk2(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            cfg = root / ".config"
            (cfg / "gtk-3.0").mkdir(parents=True)
            (cfg / "gtk-3.0" / "settings.ini").write_text(
                "[Settings]\ngtk-font-name=Outfit,  10\n",
                encoding="utf-8",
            )
            (root / ".gtkrc-2.0").write_text('gtk-font-name="DejaVu Sans 9"\n', encoding="utf-8")

            f_gtk3 = detect_thunar_font(
                config_dirs=[cfg],
                home_dirs=[root],
                skip_external_commands=True,
            )
            self.assertEqual(f_gtk3.family, "Outfit")
            self.assertEqual(f_gtk3.size, 10.0)
            self.assertTrue(f_gtk3.source.startswith("gtk-3.0"))

            # Adding XFCE xsettings.xml takes precedence (matching Thunar)
            xf_dir = cfg / "xfce4" / "xfconf" / "xfce-perchannel-xml"
            xf_dir.mkdir(parents=True)
            (xf_dir / "xsettings.xml").write_text(
                '<channel name="xsettings" version="1.0"><property name="Gtk" type="empty">'
                '<property name="FontName" type="string" value="Cantarell 11"/></property></channel>',
                encoding="utf-8",
            )
            f_xfce = detect_thunar_font(
                config_dirs=[cfg],
                home_dirs=[root],
                skip_external_commands=True,
            )
            self.assertEqual(f_xfce.family, "Cantarell")
            self.assertEqual(f_xfce.size, 11.0)
            self.assertTrue(f_xfce.source.startswith("xfce-xml"))

    def test_host_gtk3_config_matches_outfit_if_present(self) -> None:
        host_cfg = Path.home() / ".config"
        host_ini = host_cfg / "gtk-3.0" / "settings.ini"
        if host_ini.is_file() and "Outfit" in host_ini.read_text(encoding="utf-8", errors="ignore"):
            detected = detect_thunar_font(
                config_dirs=[host_cfg],
                home_dirs=[Path.home()],
                skip_external_commands=True,
            )
            self.assertEqual(detected.family, "Outfit")
            self.assertEqual(detected.size, 10.0)


if __name__ == "__main__":
    unittest.main()
