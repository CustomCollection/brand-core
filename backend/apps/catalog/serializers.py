"""
Serializers for Catalog & Provider Mapping.
"""

from rest_framework import serializers

from apps.products.models import Color, Size
from .models import Category, CategoryPlacementConfig, PrintingMethod, ProviderProductMapping


class SizeCatalogSerializer(serializers.ModelSerializer):
    class Meta:
        model = Size
        fields = ("id", "name", "sort_order")


class ColorCatalogSerializer(serializers.ModelSerializer):
    class Meta:
        model = Color
        fields = ("id", "name", "hex_code", "sort_order")


class PrintingMethodSerializer(serializers.ModelSerializer):
    class Meta:
        model = PrintingMethod
        fields = (
            "id",
            "name",
            "code",
            "qikink_print_type_id",
            "description",
            "rate_per_sq_in",
            "min_charge",
            "pocket_sleeve_fee",
            "is_default",
            "max_width_inches",
            "max_height_inches",
            "additional_cost",
        )


class CategoryPlacementConfigSerializer(serializers.ModelSerializer):
    placement_label = serializers.CharField(source="get_placement_display", read_only=True)

    class Meta:
        model = CategoryPlacementConfig
        fields = (
            "placement",
            "placement_label",
            "is_enabled",
            "max_width_inches",
            "max_height_inches",
            "print_area_top_pct",
            "print_area_left_pct",
            "print_area_width_pct",
            "print_area_height_pct",
            "custom_mockup_url",
        )


class CategoryListSerializer(serializers.ModelSerializer):
    """Lightweight serializer for category cards on the design studio hub."""

    colors_count = serializers.IntegerField(source="colors.count", read_only=True)
    sizes_count = serializers.IntegerField(source="sizes.count", read_only=True)
    placements_count = serializers.SerializerMethodField()
    front_layers = serializers.SerializerMethodField()
    printing_methods = PrintingMethodSerializer(many=True, read_only=True)
    display_base_price = serializers.DecimalField(max_digits=10, decimal_places=2, read_only=True)

    class Meta:
        model = Category
        fields = (
            "id",
            "name",
            "slug",
            "sku_prefix",
            "short_description",
            "base_price",
            "display_base_price",
            "gst_percent",
            "main_image",
            "front_mockup",
            "back_mockup",
            "front_layers",
            "colors_count",
            "sizes_count",
            "placements_count",
            "printing_methods",
        )

    def get_placements_count(self, obj):
        enabled = [pc for pc in obj.placement_configs.all() if pc.is_enabled]
        return len(enabled) if enabled else 6

    def get_front_layers(self, obj):
        fr_cfg = next((pc for pc in obj.placement_configs.all() if pc.placement == "fr"), None)
        if not fr_cfg:
            return None
        return {
            "mask": fr_cfg.mask_url,
            "shadow": fr_cfg.shadow_url,
            "highlight": fr_cfg.highlight_url,
            "base": fr_cfg.base_url,
        }


class CategoryDetailSerializer(serializers.ModelSerializer):
    """Comprehensive serializer loaded by the Fabric.js interactive canvas editor."""

    sizes = SizeCatalogSerializer(many=True, read_only=True)
    colors = serializers.SerializerMethodField()
    default_color = serializers.SerializerMethodField()
    printing_methods = PrintingMethodSerializer(many=True, read_only=True)
    placements = serializers.SerializerMethodField()
    mockups = serializers.SerializerMethodField()
    color_mockups = serializers.SerializerMethodField()
    masks = serializers.SerializerMethodField()
    display_base_price = serializers.DecimalField(max_digits=10, decimal_places=2, read_only=True)

    class Meta:
        model = Category
        fields = (
            "id",
            "name",
            "slug",
            "sku_prefix",
            "has_model",
            "description",
            "short_description",
            "base_price",
            "display_base_price",
            "gst_percent",
            "main_image",
            "sizes",
            "colors",
            "default_color",
            "printing_methods",
            "mockups",
            "color_mockups",
            "masks",
            "placements",
            "default_print_width_inches",
            "default_print_height_inches",
        )

    def _serialize_color(self, obj, color):
        overrides = (obj.color_overrides or {}).get(color.name, {})
        swatch_hex = overrides.get("swatch_hex") or color.hex_code
        canvas_hex = overrides.get("canvas_hex") or swatch_hex
        return {
            "id": color.id,
            "name": color.name,
            "hex_code": swatch_hex,
            "swatch_hex": swatch_hex,
            "canvas_hex": canvas_hex,
            "qikink_color_code": overrides.get("qikink_color_code", ""),
            "sort_order": color.sort_order,
        }

    def get_colors(self, obj):
        return [self._serialize_color(obj, c) for c in obj.colors.all().order_by("sort_order", "name")]

    def get_default_color(self, obj):
        if not obj.default_color:
            return None
        return self._serialize_color(obj, obj.default_color)

    def get_masks(self, obj):
        return {
            "fr": obj.front_mask,
            "bk": obj.back_mask,
            "lp": obj.left_pocket_mask,
            "rp": obj.right_pocket_mask,
            "ls": obj.left_sleeve_mask,
            "rs": obj.right_sleeve_mask,
        }

    def get_color_mockups(self, obj):
        """
        Returns a dictionary keyed by both color ID and color name containing
        the 6 placement mockup image URLs for each configured color.
        """
        result = {}
        for cm in obj.color_mockups.select_related("color").all():
            mockup_dict = {
                "fr": cm.front_mockup or obj.front_mockup,
                "bk": cm.back_mockup or obj.back_mockup,
                "lp": cm.left_pocket_mockup or obj.left_pocket_mockup,
                "rp": cm.right_pocket_mockup or obj.right_pocket_mockup,
                "ls": cm.left_sleeve_mockup or obj.left_sleeve_mockup,
                "rs": cm.right_sleeve_mockup or obj.right_sleeve_mockup,
            }
            entry = {
                "color_id": cm.color.id,
                "color_name": cm.color.name,
                "hex_code": cm.color.hex_code,
                "mockups": mockup_dict,
            }
            result[str(cm.color.id)] = entry
            result[cm.color.name] = entry
        return result

    def get_mockups(self, obj):
        return {
            "fr": obj.front_mockup,
            "bk": obj.back_mockup,
            "lp": obj.left_pocket_mockup,
            "rp": obj.right_pocket_mockup,
            "ls": obj.left_sleeve_mockup,
            "rs": obj.right_sleeve_mockup,
        }

    def get_placements(self, obj):
        """
        Return placement definitions from CategoryPlacementConfig in canonical order
        (fr, bk, lp, rp, ls, rs). Only enabled placements are returned when configs exist.
        """
        existing = {pc.placement: pc for pc in obj.placement_configs.all()}
        order = [
            ("fr", "Front", 14.0, 18.0, 22.0, 28.0, 44.0, 52.0),
            ("bk", "Back", 14.0, 18.0, 20.0, 28.0, 44.0, 52.0),
            ("lp", "Left Pocket", 4.0, 4.0, 26.0, 58.0, 18.0, 18.0),
            ("rp", "Right Pocket", 4.0, 4.0, 26.0, 24.0, 18.0, 18.0),
            ("ls", "Left Sleeve", 4.0, 4.0, 35.0, 35.0, 25.0, 25.0),
            ("rs", "Right Sleeve", 4.0, 4.0, 35.0, 35.0, 25.0, 25.0),
        ]

        result = []
        for code, label, w, h, top, left, width_pct, height_pct in order:
            if existing and code not in existing:
                continue
            if code in existing:
                cfg = existing[code]
                if not cfg.is_enabled:
                    continue
                top_pct = float(cfg.print_area_top_pct)
                left_pct = float(cfg.print_area_left_pct)
                w_pct = float(cfg.print_area_width_pct)
                h_pct = float(cfg.print_area_height_pct)
                max_w = float(cfg.max_width_inches)
                max_h = float(cfg.max_height_inches)
                result.append(
                    {
                        "placement": cfg.placement,
                        "placement_sku": cfg.placement,
                        "placement_label": cfg.get_placement_display(),
                        "is_enabled": cfg.is_enabled,
                        "max_width_inches": max_w,
                        "max_height_inches": max_h,
                        "maxInches": {"w": max_w, "h": max_h},
                        "print_area_top_pct": top_pct,
                        "print_area_left_pct": left_pct,
                        "print_area_width_pct": w_pct,
                        "print_area_height_pct": h_pct,
                        "printArea": {
                            "x": round(left_pct / 100.0, 4),
                            "y": round(top_pct / 100.0, 4),
                            "w": round(w_pct / 100.0, 4),
                            "h": round(h_pct / 100.0, 4),
                        },
                        "canvasSize": {"width": cfg.canvas_width, "height": cfg.canvas_height},
                        "layers": {
                            "mask": cfg.mask_url or obj.get_mask_for_placement(code),
                            "shadow": cfg.shadow_url,
                            "highlight": cfg.highlight_url,
                            "base": cfg.base_url,
                        },
                        "mockup_url": cfg.custom_mockup_url or obj.get_mockup_for_placement(code),
                    }
                )
            else:
                result.append(
                    {
                        "placement": code,
                        "placement_sku": code,
                        "placement_label": label,
                        "is_enabled": True,
                        "max_width_inches": float(w),
                        "max_height_inches": float(h),
                        "maxInches": {"w": float(w), "h": float(h)},
                        "print_area_top_pct": float(top),
                        "print_area_left_pct": float(left),
                        "print_area_width_pct": float(width_pct),
                        "print_area_height_pct": float(height_pct),
                        "printArea": {
                            "x": round(left / 100.0, 4),
                            "y": round(top / 100.0, 4),
                            "w": round(width_pct / 100.0, 4),
                            "h": round(height_pct / 100.0, 4),
                        },
                        "canvasSize": {"width": 1200, "height": 1200},
                        "layers": {
                            "mask": obj.get_mask_for_placement(code),
                            "shadow": "",
                            "highlight": "",
                            "base": "",
                        },
                        "mockup_url": obj.get_mockup_for_placement(code),
                    }
                )
        return result
