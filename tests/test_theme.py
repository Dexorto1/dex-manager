"""Tests for strict White, Dark Blue, Black, and Dark Red curved non-neon theme."""

from __future__ import annotations

import re
import unittest
from dataclasses import asdict

from dex_manager.core.font_resolver import FontSpec
from dex_manager.core.theme import build_stylesheet, get_palette


class TestTheme(unittest.TestCase):
    def test_no_neon_colors_in_palettes(self) -> None:
        forbidden_neon = {"#00ffff", "#00ff00", "#ff00ff", "#39ff14", "#00e5ff", "#ff007f"}
        for variant in ("obsidian_navy", "crisp_white_navy"):
            pal = get_palette(variant)  # type: ignore[arg-type]
            self.assertFalse(hasattr(pal, "__dict__"))
            for field_name, val in asdict(pal).items():
                if isinstance(val, str) and val.startswith("#"):
                    low = val.lower()
                    self.assertNotIn(low, forbidden_neon, f"Neon color found in {variant}.{field_name}")
                    # Verify no pure saturated RGB channel explosions except white/black
                    if low not in ("#ffffff", "#000000"):
                        r = int(low[1:3], 16)
                        g = int(low[3:5], 16)
                        b = int(low[5:7], 16)
                        # Dark blue / dark red / obsidian / crisp white checks: no bright green channel dominance
                        self.assertFalse(g > 200 and r < 100 and b < 100, f"Neon green hue in {low}")

    def test_stylesheet_curves_and_thunar_font(self) -> None:
        self.assertEqual(get_palette("macos_dark").name, "obsidian_navy")
        self.assertEqual(get_palette("macos_light").name, "crisp_white_navy")
        ui_font = FontSpec(family="Outfit", size=10.0, source="test")
        mono_font = FontSpec(family="DejaVu Sans Mono", size=10.0, source="test")
        for variant in ("obsidian_navy", "crisp_white_navy"):
            qss = build_stylesheet(get_palette(variant), ui_font, mono_font, radius=12)  # type: ignore[arg-type]
            self.assertIn('"Outfit"', qss)
            self.assertIn("10pt", qss)
            self.assertIn("border-radius: 12px;", qss)
            self.assertIn("border-radius: 9px;", qss)
            self.assertIn("#PaneDivision", qss)
            self.assertIn("#SidebarDivision", qss)
            self.assertIn("#SidebarItem", qss)
            self.assertIn('activePlace="true"', qss)
            self.assertIn("#SidebarTree", qss)
            self.assertIn("#InspectorDivision", qss)
            self.assertIn("#BottomDrawerDivision", qss)
            self.assertNotIn("QToolTip {{", qss)
            self.assertNotIn("QToolTip {", qss)
            self.assertNotIn("box-shadow", qss.lower())
            # Validate every hex color emitted in QSS is matte (non-neon)
            for hex_color in set(re.findall(r"#[0-9a-fA-F]{6}\b", qss)):
                low = hex_color.lower()
                if low in ("#ffffff", "#000000"):
                    continue
                r, g, b = int(low[1:3], 16), int(low[3:5], 16), int(low[5:7], 16)
                # Ensure no electric cyan/lime/magenta neon peaks
                self.assertFalse(r < 40 and g > 200 and b > 200, f"Neon cyan detected: {low}")
                self.assertFalse(g > 210 and r < 80 and b < 80, f"Neon green detected: {low}")
                self.assertFalse(r > 210 and b > 210 and g < 80, f"Neon magenta detected: {low}")


if __name__ == "__main__":
    unittest.main()
