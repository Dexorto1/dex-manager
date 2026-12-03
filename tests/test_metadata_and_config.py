"""Tests for AppConfig persistence, per-folder view memory, and MetadataStore."""

from __future__ import annotations

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from dex_manager.core.config import (
    DEFAULT_ICON_SIZE,
    MAX_ICON_SIZE,
    MIN_ICON_SIZE,
    ZOOM_STEP,
    AppConfig,
    FolderViewState,
    compute_detail_icon_size,
)
from dex_manager.core.metadata import MetadataStore


class TestMetadataAndConfig(unittest.TestCase):
    def test_zoom_range_and_detail_scaling(self) -> None:
        self.assertEqual(MIN_ICON_SIZE, 16)
        self.assertEqual(DEFAULT_ICON_SIZE, 32)
        self.assertGreaterEqual(MAX_ICON_SIZE, 256)
        self.assertGreaterEqual(ZOOM_STEP, 16)
        self.assertLessEqual(compute_detail_icon_size(32), 20)
        self.assertGreaterEqual(compute_detail_icon_size(256), 150)

    def test_config_roundtrip_and_folder_views(self) -> None:
        with TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "settings.json"
            cfg = AppConfig()
            cfg.theme_variant = "crisp_white_navy"
            cfg.corner_radius = 14
            cfg.set_folder_view(tmp, FolderViewState(view_mode="icons", show_hidden=True, icon_size=72))
            cfg.save(cfg_path)

            loaded = AppConfig.load(cfg_path)
            self.assertEqual(loaded.theme_variant, "crisp_white_navy")
            self.assertEqual(loaded.corner_radius, 14)
            fv = loaded.get_folder_view(tmp)
            self.assertEqual(fv.view_mode, "icons")
            self.assertTrue(fv.show_hidden)
            self.assertEqual(fv.icon_size, 72)

    def test_metadata_emblems_and_notes(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            store = MetadataStore(root / "meta.json")
            target = root / "doc.pdf"
            target.write_text("pdf", encoding="utf-8")

            embs = store.toggle_emblem(target, "important")
            self.assertEqual(embs, ["important"])
            store.set_note(target, "Review before Friday")

            reloaded = MetadataStore(root / "meta.json")
            self.assertEqual(reloaded.get_emblems(target), ["important"])
            self.assertEqual(reloaded.get_note(target), "Review before Friday")

            reloaded.toggle_emblem(target, "important")
            reloaded.set_note(target, "")
            self.assertEqual(reloaded.get_emblems(target), [])
            self.assertEqual(reloaded.get_note(target), "")

    def test_dynamic_scroll_scaling_by_folder_size(self) -> None:
        from dex_manager.core.config import compute_detail_icon_size, compute_scroll_step_px

        detail_h = compute_detail_icon_size(32) + 8
        small = compute_scroll_step_px(20, detail_h, "details")
        med = compute_scroll_step_px(250, detail_h, "details")
        large = compute_scroll_step_px(2000, detail_h, "details")
        huge = compute_scroll_step_px(15000, detail_h, "details")
        self.assertGreaterEqual(small, 72)
        self.assertLess(small, med)
        self.assertLess(med, large)
        self.assertLess(large, huge)
        self.assertLessEqual(huge, 560)

        icon_small = compute_scroll_step_px(120, 76, "icons")
        icon_zoomed = compute_scroll_step_px(120, 200, "icons")
        self.assertGreater(icon_zoomed, icon_small)
        self.assertGreaterEqual(compute_scroll_step_px(0, 8, "details"), 72)
        self.assertLessEqual(compute_scroll_step_px(10_000_000, 400, "icons"), 560)


if __name__ == "__main__":
    unittest.main()
