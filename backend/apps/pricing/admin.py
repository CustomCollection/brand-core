from django.contrib import admin
from unfold.admin import ModelAdmin

from .models import SitePricingConfig


@admin.register(SitePricingConfig)
class SitePricingConfigAdmin(ModelAdmin):
    """Singleton admin for Qikink shipping rates, COD fee, and default safety buffer."""

    list_display = (
        "surface_shipping_fee",
        "air_shipping_fee",
        "cod_extra_fee",
        "default_safety_buffer",
        "updated_at",
    )
    fieldsets = (
        (
            "Qikink Shipping & COD Cost Floor",
            {
                "fields": (
                    "surface_shipping_fee",
                    "air_shipping_fee",
                    "cod_extra_fee",
                    "default_safety_buffer",
                ),
                "description": (
                    "All fees edited here take effect immediately on the live /api/pricing/calculate/ "
                    "endpoint and server-side checkout verification."
                ),
            },
        ),
    )

    def has_add_permission(self, request):
        return not SitePricingConfig.objects.exists()

    def has_delete_permission(self, request, obj=None):
        return False
