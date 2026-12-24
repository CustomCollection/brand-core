"""
Admin configuration for Catalog & Provider Mapping.

Includes:
- Two-box filter_horizontal picker for Sizes, Colors, and Printing Methods (matching reference).
- Inlines for Placement Configurations and Provider Product/SKU Mappings.
- Image previews for all 6 placement mockups.
"""

from django.contrib import admin
from django.utils.html import format_html
from unfold.admin import ModelAdmin, StackedInline, TabularInline

from .models import Category, CategoryColorMockup, CategoryPlacementConfig, PrintingMethod, ProviderProductMapping


class CategoryColorMockupInline(StackedInline):
    """Inline for managing the 6 placement mockup images for each available color."""

    model = CategoryColorMockup
    extra = 0
    fields = (
        "color",
        ("front_mockup", "back_mockup"),
        ("left_pocket_mockup", "right_pocket_mockup"),
        ("left_sleeve_mockup", "right_sleeve_mockup"),
    )


class CategoryPlacementConfigInline(TabularInline):
    """Inline for managing the 6 placement boundaries and dimensions."""

    model = CategoryPlacementConfig
    extra = 0
    fields = (
        "placement",
        "is_enabled",
        "max_width_inches",
        "max_height_inches",
        "print_area_top_pct",
        "print_area_left_pct",
        "print_area_width_pct",
        "print_area_height_pct",
        "custom_mockup_url",
    )


class ProviderProductMappingInline(TabularInline):
    """Inline for mapping category color/size variants to provider SKUs."""

    model = ProviderProductMapping
    extra = 0
    fields = ("provider", "color", "size", "provider_sku", "provider_product_id")


@admin.register(PrintingMethod)
class PrintingMethodAdmin(ModelAdmin):
    list_display = (
        "name",
        "code",
        "qikink_print_type_id",
        "rate_per_sq_in",
        "min_charge",
        "pocket_sleeve_fee",
        "is_active",
        "is_default",
        "sort_order",
    )
    list_editable = (
        "rate_per_sq_in",
        "min_charge",
        "pocket_sleeve_fee",
        "is_active",
        "is_default",
    )
    list_filter = ("is_active", "is_default")
    search_fields = ("name", "code")
    prepopulated_fields = {"code": ("name",)}
    ordering = ("sort_order", "name")


@admin.register(Category)
class CategoryAdmin(ModelAdmin):
    list_display = (
        "name",
        "qikink_style_code",
        "qikink_base_price",
        "safety_buffer",
        "profit",
        "gst_percent",
        "display_base_price_col",
        "is_active",
        "main_preview",
    )
    list_editable = (
        "qikink_base_price",
        "safety_buffer",
        "profit",
        "gst_percent",
        "is_active",
    )
    list_filter = ("is_active", "printing_methods", "created_at")
    search_fields = ("name", "slug", "qikink_style_code", "sku_prefix", "description")
    prepopulated_fields = {"slug": ("name",)}
    ordering = ("sort_order", "-created_at")
    readonly_fields = ("display_base_price_col",)

    filter_horizontal = ("sizes", "colors", "printing_methods")
    inlines = [CategoryPlacementConfigInline, CategoryColorMockupInline]

    fieldsets = (
        (
            "General Information",
            {
                "fields": (
                    "name",
                    "slug",
                    "sku_prefix",
                    "qikink_style_code",
                    "main_image",
                    "short_description",
                    "description",
                    "default_color",
                    "is_active",
                    "sort_order",
                ),
            },
        ),
        (
            "Zero-Loss Qikink Pricing & Margin Economics",
            {
                "fields": (
                    "qikink_base_price",
                    "safety_buffer",
                    "profit",
                    "gst_percent",
                    "display_base_price_col",
                ),
                "description": (
                    "Display Base Price = qikink_base_price + safety_buffer + profit. "
                    "Even if profit is set to 0, safety_buffer + Qikink cost + 5% GST + shipping + COD fee protects against loss."
                ),
            },
        ),
        (
            "Available Options (Sizes, Colors & Printing)",
            {
                "fields": ("sizes", "colors", "printing_methods"),
            },
        ),
        (
            "Default Print Dimensions",
            {
                "fields": ("default_print_width_inches", "default_print_height_inches"),
            },
        ),
        (
            "Fallback Placement Mockup Images",
            {
                "fields": (
                    ("front_mockup", "back_mockup"),
                    ("left_pocket_mockup", "right_pocket_mockup"),
                    ("left_sleeve_mockup", "right_sleeve_mockup"),
                ),
                "classes": ("collapse",),
            },
        ),
        (
            "Dynamic Color Tinting Fabric Masks (Optional)",
            {
                "fields": (
                    ("front_mask", "back_mask"),
                    ("left_pocket_mask", "right_pocket_mask"),
                    ("left_sleeve_mask", "right_sleeve_mask"),
                ),
                "classes": ("collapse",),
            },
        ),
    )

    def display_base_price_col(self, obj):
        return format_html(
            '<span style="font-weight: 700; color: #059669;">₹{}</span>',
            f"{obj.display_base_price:.2f}",
        )

    display_base_price_col.short_description = "Display Base Price"

    def main_preview(self, obj):
        if obj.main_image:
            return format_html(
                '<img src="{}" style="max-height: 44px; max-width: 44px; border-radius: 6px; object-fit: contain;" />',
                obj.main_image,
            )
        return "—"

    main_preview.short_description = "Image"

    def save_model(self, request, obj, form, change):
        obj.base_price = obj.display_base_price
        super().save_model(request, obj, form, change)


@admin.register(CategoryPlacementConfig)
class CategoryPlacementConfigAdmin(ModelAdmin):
    list_display = (
        "category",
        "placement",
        "is_enabled",
        "max_width_inches",
        "max_height_inches",
        "print_area_top_pct",
        "print_area_left_pct",
        "print_area_width_pct",
        "print_area_height_pct",
    )
    list_filter = ("placement", "is_enabled", "category")
    list_editable = ("is_enabled", "max_width_inches", "max_height_inches")
    search_fields = ("category__name", "placement")


@admin.register(ProviderProductMapping)
class ProviderProductMappingAdmin(ModelAdmin):
    list_display = ("category", "provider", "color", "size", "provider_sku", "provider_product_id")
    list_filter = ("provider", "category")
    search_fields = ("category__name", "provider_sku", "provider_product_id")
    list_per_page = 50
