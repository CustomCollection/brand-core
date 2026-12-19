"""
Tests for PSD-seeded Catalog API endpoints and catalog_config.json.
"""

from pathlib import Path
import json
from django.test import TestCase


class CatalogConfigTests(TestCase):
    def test_catalog_config_json_has_five_categories(self):
        cfg_path = Path(__file__).resolve().parents[1] / "data" / "catalog_config.json"
        self.assertTrue(cfg_path.exists())
        with open(cfg_path, "r", encoding="utf-8") as f:
            cfg = json.load(f)
        self.assertEqual(len(cfg["categories"]), 5)
        prefixes = {c["sku_prefix"] for c in cfg["categories"]}
        self.assertEqual(prefixes, {"MRnHs", "UOsMRnHs", "MRnSl", "MRnFs", "FRnHs"})
        for cat in cfg["categories"]:
            self.assertGreater(len(cat["colors"]), 0)
            self.assertGreater(len(cat["sizes"]), 0)
            self.assertIn("fr", cat["placements"])
            self.assertIn("bk", cat["placements"])
            fr_pa = cat["placements"]["fr"]["printArea"]
            for k in ("x", "y", "w", "h"):
                self.assertGreaterEqual(fr_pa[k], 0.0)
                self.assertLessEqual(fr_pa[k], 1.0)

    def test_all_22_views_aspect_ratio_lock_within_half_percent(self):
        cfg_path = Path(__file__).resolve().parents[1] / "data" / "catalog_config.json"
        with open(cfg_path, "r", encoding="utf-8") as f:
            cfg = json.load(f)

        view_count = 0
        for cat in cfg["categories"]:
            for code, pl in cat["placements"].items():
                if not pl.get("is_enabled", True):
                    continue
                view_count += 1
                pa = pl["printArea"]
                mi = pl["maxInches"]
                self.assertLessEqual(mi["w"], 14.0, f"{cat['sku_prefix']} [{code}] width exceeds 14 in")
                self.assertLessEqual(mi["h"], 18.0, f"{cat['sku_prefix']} [{code}] height exceeds 18 in")
                cs = pl["canvasSize"]
                vis_ar = (pa["w"] * cs["width"]) / (pa["h"] * cs["height"])
                in_ar = mi["w"] / mi["h"]
                rel_err = abs(vis_ar - in_ar) / in_ar
                self.assertLess(
                    rel_err,
                    0.005,
                    f"{cat['sku_prefix']} [{code}] aspect ratio mismatch: {rel_err:.4f}",
                )
        self.assertEqual(view_count, 22)
