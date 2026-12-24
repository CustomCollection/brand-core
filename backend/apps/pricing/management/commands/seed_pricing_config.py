"""
Seed Qikink pricing parameters on the 5 garment categories, 6 print techniques
(DTF active & default, others inactive for easy future toggle), and SitePricingConfig.

Usage:
    python manage.py seed_pricing_config
"""

from decimal import Decimal
from django.core.management.base import BaseCommand
from django.db import transaction

from apps.catalog.models import Category, PrintingMethod
from apps.pricing.models import SitePricingConfig

CATEGORY_PRICING_MAP = {
    "classic-crew-t-shirt": {
        "qikink_style_code": "UC21",
        "qikink_base_price": Decimal("185.00"),
        "safety_buffer": Decimal("20.00"),
        "profit": Decimal("220.00"),
        "gst_percent": Decimal("5.00"),
    },
    "oversized-classic-t-shirt": {
        "qikink_style_code": "UC22",
        "qikink_base_price": Decimal("270.00"),
        "safety_buffer": Decimal("20.00"),
        "profit": Decimal("280.00"),
        "gst_percent": Decimal("5.00"),
    },
    "mens-sleeveless-t-shirt": {
        "qikink_style_code": "MS36",
        "qikink_base_price": Decimal("210.00"),
        "safety_buffer": Decimal("20.00"),
        "profit": Decimal("220.00"),
        "gst_percent": Decimal("5.00"),
    },
    "mens-full-sleeve-t-shirt": {
        "qikink_style_code": "MF31",
        "qikink_base_price": Decimal("250.00"),
        "safety_buffer": Decimal("20.00"),
        "profit": Decimal("250.00"),
        "gst_percent": Decimal("5.00"),
    },
    "womens-half-sleeve-t-shirt": {
        "qikink_style_code": "Women's Crew",
        "qikink_base_price": Decimal("160.00"),
        "safety_buffer": Decimal("20.00"),
        "profit": Decimal("200.00"),
        "gst_percent": Decimal("5.00"),
    },
}

PRINT_METHODS_SEED = [
    {
        "code": "dtf",
        "name": "DTF",
        "qikink_print_type_id": 17,
        "description": "High-vibrancy Direct-to-Film transfer suitable for all garment colors.",
        "rate_per_sq_in": Decimal("0.75"),
        "min_charge": Decimal("80.00"),
        "pocket_sleeve_fee": Decimal("50.00"),
        "max_width_inches": Decimal("14.00"),
        "max_height_inches": Decimal("18.00"),
        "is_active": True,
        "is_default": True,
        "sort_order": 1,
    },
    {
        "code": "dtg-white",
        "name": "DTG White",
        "qikink_print_type_id": 1,
        "description": "Direct-to-Garment printing on white blanks.",
        "rate_per_sq_in": Decimal("0.70"),
        "min_charge": Decimal("70.00"),
        "pocket_sleeve_fee": Decimal("40.00"),
        "max_width_inches": Decimal("14.00"),
        "max_height_inches": Decimal("18.00"),
        "is_active": False,
        "is_default": False,
        "sort_order": 2,
    },
    {
        "code": "dtg-color",
        "name": "DTG Color",
        "qikink_print_type_id": 1,
        "description": "Direct-to-Garment printing on colored blanks (with white underbase).",
        "rate_per_sq_in": Decimal("0.90"),
        "min_charge": Decimal("100.00"),
        "pocket_sleeve_fee": Decimal("60.00"),
        "max_width_inches": Decimal("14.00"),
        "max_height_inches": Decimal("18.00"),
        "is_active": False,
        "is_default": False,
        "sort_order": 3,
    },
    {
        "code": "embroidery",
        "name": "Embroidery",
        "qikink_print_type_id": 3,
        "description": "Multi-needle stitched embroidery for pockets and compact motifs.",
        "rate_per_sq_in": Decimal("0.00"),
        "min_charge": Decimal("100.00"),
        "pocket_sleeve_fee": Decimal("100.00"),
        "max_width_inches": Decimal("14.00"),
        "max_height_inches": Decimal("18.00"),
        "is_active": False,
        "is_default": False,
        "sort_order": 4,
    },
    {
        "code": "vinyl-reflective",
        "name": "Vinyl Gold/Silver/Reflective",
        "qikink_print_type_id": 4,
        "description": "Metallic Gold/Silver & Reflective heat-transfer vinyl.",
        "rate_per_sq_in": Decimal("1.00"),
        "min_charge": Decimal("80.00"),
        "pocket_sleeve_fee": Decimal("50.00"),
        "max_width_inches": Decimal("14.00"),
        "max_height_inches": Decimal("18.00"),
        "is_active": False,
        "is_default": False,
        "sort_order": 5,
    },
    {
        "code": "vinyl-puff-white",
        "name": "Vinyl Puff White",
        "qikink_print_type_id": 5,
        "description": "3D raised white puff heat-transfer vinyl.",
        "rate_per_sq_in": Decimal("2.00"),
        "min_charge": Decimal("100.00"),
        "pocket_sleeve_fee": Decimal("60.00"),
        "max_width_inches": Decimal("14.00"),
        "max_height_inches": Decimal("18.00"),
        "is_active": False,
        "is_default": False,
        "sort_order": 6,
    },
]


def apply_seed_pricing_config():
    cfg, _ = SitePricingConfig.objects.update_or_create(
        pk=1,
        defaults={
            "surface_shipping_fee": Decimal("50.00"),
            "air_shipping_fee": Decimal("63.70"),
            "cod_extra_fee": Decimal("40.12"),
            "default_safety_buffer": Decimal("20.00"),
        },
    )

    # Clear legacy generic DTG slug if conflicting, or preserve cleanly
    PrintingMethod.objects.filter(code="dtg").update(is_active=False, is_default=False)

    seeded_methods = []
    for entry in PRINT_METHODS_SEED:
        pm, _ = PrintingMethod.objects.update_or_create(
            code=entry["code"],
            defaults={k: v for k, v in entry.items() if k != "code"},
        )
        seeded_methods.append(pm)

    default_pm = next((pm for pm in seeded_methods if pm.is_default), seeded_methods[0])

    updated_cats = 0
    for slug, vals in CATEGORY_PRICING_MAP.items():
        cat = Category.objects.filter(slug=slug).first()
        if not cat:
            continue
        cat.qikink_style_code = vals["qikink_style_code"]
        cat.qikink_base_price = vals["qikink_base_price"]
        cat.safety_buffer = vals["safety_buffer"]
        cat.profit = vals["profit"]
        cat.gst_percent = vals["gst_percent"]
        cat.base_price = cat.display_base_price
        cat.save()
        if not cat.printing_methods.filter(pk=default_pm.pk).exists():
            cat.printing_methods.add(default_pm)
        updated_cats += 1

    return cfg, len(seeded_methods), updated_cats


class Command(BaseCommand):
    help = "Seed Qikink pricing engine config, 6 print methods (DTF active/default), and 5 categories."

    @transaction.atomic
    def handle(self, *args, **options):
        cfg, pm_count, cat_count = apply_seed_pricing_config()
        self.stdout.write(
            self.style.SUCCESS(
                f"Seeded SitePricingConfig ({cfg}), {pm_count} PrintingMethods (DTF active/default), "
                f"and updated pricing on {cat_count} Categories."
            )
        )
