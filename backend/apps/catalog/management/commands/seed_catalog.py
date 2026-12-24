"""
Management command to seed the 5 PSD-extracted garment categories, canonical
Qikink colors, sizes, DTF printing method, placement configs, and Qikink SKUs
from backend/apps/catalog/data/catalog_config.json.

Usage:
    python manage.py seed_catalog [--reset]
"""

import json
from decimal import Decimal
from pathlib import Path

from django.core.management.base import BaseCommand
from django.db import transaction

from apps.catalog.models import (
    Category,
    CategoryPlacementConfig,
    PrintingMethod,
    ProviderProductMapping,
)
from apps.designer.models import DesignSession
from apps.products.models import Color, Size


DEFAULT_CONFIG_PATH = Path(__file__).resolve().parents[2] / "data" / "catalog_config.json"

SIZE_ORDER = ["XS", "S", "M", "L", "XL", "XXL", "3XL"]


class Command(BaseCommand):
    help = "Delete legacy catalog categories and seed the 5 PSD-extracted categories from catalog_config.json"

    def add_arguments(self, parser):
        parser.add_argument(
            "--config",
            type=str,
            default=str(DEFAULT_CONFIG_PATH),
            help="Path to catalog_config.json",
        )
        parser.add_argument(
            "--keep-existing",
            action="store_true",
            help="Skip deleting existing categories not in catalog_config.json",
        )

    @transaction.atomic
    def handle(self, *args, **options):
        config_path = Path(options["config"])
        if not config_path.exists():
            self.stderr.write(self.style.ERROR(f"Config file not found: {config_path}"))
            return

        with open(config_path, "r", encoding="utf-8") as f:
            cfg = json.load(f)

        # 1. Ensure DTF & future PrintMethods exist (preserving admin overrides if already configured)
        from apps.pricing.management.commands.seed_pricing_config import (
            CATEGORY_PRICING_MAP,
            PRINT_METHODS_SEED,
        )
        from apps.pricing.models import SitePricingConfig

        SitePricingConfig.get_config()
        pt_cfg = cfg.get("print_type", {})
        dtf_method, _ = PrintingMethod.objects.update_or_create(
            code="dtf",
            defaults={
                "name": pt_cfg.get("name", "DTF"),
                "qikink_print_type_id": pt_cfg.get("qikink_print_type_id", 17),
                "description": "High-vibrancy Direct-to-Film (DTF) transfer suitable for all cotton colors.",
                "rate_per_sq_in": Decimal("0.75"),
                "min_charge": Decimal("80.00"),
                "pocket_sleeve_fee": Decimal("50.00"),
                "max_width_inches": Decimal(str(pt_cfg.get("max_width_inches", 14.0))),
                "max_height_inches": Decimal(str(pt_cfg.get("max_height_inches", 18.0))),
                "additional_cost": Decimal("0.00"),
                "is_active": True,
                "is_default": True,
                "sort_order": 1,
            },
        )
        for pm_entry in PRINT_METHODS_SEED:
            if pm_entry["code"] != "dtf":
                PrintingMethod.objects.get_or_create(
                    code=pm_entry["code"],
                    defaults={k: v for k, v in pm_entry.items() if k != "code"},
                )

        # 2. Delete old categories (and any draft DesignSessions pointing to them via PROTECT)
        target_slugs = [c["slug"] for c in cfg["categories"]]
        if not options["keep_existing"]:
            old_cats = Category.objects.exclude(slug__in=target_slugs)
            old_count = old_cats.count()
            if old_count:
                DesignSession.objects.filter(category__in=old_cats).delete()
                old_cats.delete()
                self.stdout.write(self.style.WARNING(f"Deleted {old_count} legacy categories."))

        # 3. Ensure canonical Sizes exist in proper order
        size_objs = {}
        for idx, sname in enumerate(SIZE_ORDER, start=1):
            s_obj, _ = Size.objects.update_or_create(
                name=sname,
                defaults={"sort_order": idx},
            )
            size_objs[sname] = s_obj

        # 4. Seed the 5 Categories, Colors, Placements, and ProviderProductMapping SKUs
        for cat_data in cfg["categories"]:
            color_objs = []
            color_overrides = {}
            for idx, c_entry in enumerate(cat_data["colors"], start=1):
                cname = c_entry["name"]
                swatch_hex = c_entry["swatch_hex"]
                # Match case-insensitively to avoid duplicate canonical color rows (e.g. 'Off white')
                c_obj = Color.objects.filter(name__iexact=cname).first()
                if c_obj:
                    c_obj.name = cname
                    c_obj.hex_code = swatch_hex
                    c_obj.sort_order = idx
                    c_obj.save(update_fields=["name", "hex_code", "sort_order"])
                else:
                    c_obj = Color.objects.create(
                        name=cname,
                        hex_code=swatch_hex,
                        sort_order=idx,
                    )
                color_objs.append(c_obj)
                color_overrides[cname] = {
                    "swatch_hex": swatch_hex,
                    "canvas_hex": c_entry.get("canvas_hex", swatch_hex),
                    "qikink_color_code": c_entry["qikink_color_code"],
                }

            default_color_name = cat_data.get("default_color", "White")
            default_color = next((c for c in color_objs if c.name == default_color_name), color_objs[0] if color_objs else None)

            fr_pl = cat_data["placements"].get("fr", {})
            fr_max = fr_pl.get("maxInches", {"w": 14.0, "h": 18.0})

            pricing_defaults = CATEGORY_PRICING_MAP.get(cat_data["slug"], {})
            q_base = pricing_defaults.get("qikink_base_price", Decimal("185.00"))
            s_buf = pricing_defaults.get("safety_buffer", Decimal("20.00"))
            prof = pricing_defaults.get("profit", Decimal("220.00"))
            gst_p = pricing_defaults.get("gst_percent", Decimal("5.00"))
            style_code = pricing_defaults.get("qikink_style_code", "")
            disp_base = q_base + s_buf + prof

            category, _ = Category.objects.update_or_create(
                slug=cat_data["slug"],
                defaults={
                    "name": cat_data["name"],
                    "sku_prefix": cat_data["sku_prefix"],
                    "qikink_style_code": style_code,
                    "qikink_base_price": q_base,
                    "safety_buffer": s_buf,
                    "profit": prof,
                    "gst_percent": gst_p,
                    "has_model": cat_data.get("has_model", False),
                    "short_description": cat_data.get("short_description", ""),
                    "description": cat_data.get("description", ""),
                    "base_price": disp_base,
                    "default_color": default_color,
                    "color_overrides": color_overrides,
                    "is_active": True,
                    "sort_order": cat_data.get("sort_order", 0),
                    "default_print_width_inches": Decimal(str(fr_max["w"])),
                    "default_print_height_inches": Decimal(str(fr_max["h"])),
                    "front_mask": fr_pl.get("layers", {}).get("mask", ""),
                    "back_mask": cat_data["placements"].get("bk", {}).get("layers", {}).get("mask", ""),
                },
            )

            cat_sizes = [size_objs[s] for s in cat_data["sizes"] if s in size_objs]
            category.sizes.set(cat_sizes)
            category.colors.set(color_objs)
            category.printing_methods.set([dtf_method])

            # Sync CategoryPlacementConfig rows
            enabled_codes = list(cat_data["placements"].keys())
            CategoryPlacementConfig.objects.filter(category=category).exclude(placement__in=enabled_codes).delete()

            for code, p_data in cat_data["placements"].items():
                pa = p_data["printArea"]
                max_in = p_data["maxInches"]
                layers = p_data["layers"]
                csize = p_data.get("canvasSize", {"width": 1200, "height": 1200})
                CategoryPlacementConfig.objects.update_or_create(
                    category=category,
                    placement=code,
                    defaults={
                        "is_enabled": p_data.get("is_enabled", True),
                        "max_width_inches": Decimal(str(max_in["w"])),
                        "max_height_inches": Decimal(str(max_in["h"])),
                        "print_area_left_pct": Decimal(str(round(pa["x"] * 100.0, 2))),
                        "print_area_top_pct": Decimal(str(round(pa["y"] * 100.0, 2))),
                        "print_area_width_pct": Decimal(str(round(pa["w"] * 100.0, 2))),
                        "print_area_height_pct": Decimal(str(round(pa["h"] * 100.0, 2))),
                        "mask_url": layers.get("mask", ""),
                        "shadow_url": layers.get("shadow", ""),
                        "highlight_url": layers.get("highlight", ""),
                        "base_url": layers.get("base", ""),
                        "canvas_width": csize.get("width", 1200),
                        "canvas_height": csize.get("height", 1200),
                    },
                )

            # Rebuild Qikink ProviderProductMapping SKUs: <sku_prefix>-<color_code>-<size>
            ProviderProductMapping.objects.filter(category=category, provider="qikink").delete()
            mappings = []
            for c_obj in color_objs:
                c_code = color_overrides[c_obj.name]["qikink_color_code"]
                for s_obj in cat_sizes:
                    sku = f"{cat_data['sku_prefix']}-{c_code}-{s_obj.name}"
                    mappings.append(
                        ProviderProductMapping(
                            category=category,
                            color=c_obj,
                            size=s_obj,
                            provider="qikink",
                            provider_sku=sku,
                        )
                    )
            ProviderProductMapping.objects.bulk_create(mappings)
            self.stdout.write(
                self.style.SUCCESS(
                    f"Seeded {category.name} ({category.sku_prefix}): "
                    f"{len(enabled_codes)} placements, {len(color_objs)} colors, "
                    f"{len(cat_sizes)} sizes, {len(mappings)} Qikink SKUs."
                )
            )
