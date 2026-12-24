"""
Admin registration for Qikink Fulfillment models.
"""

from django.contrib import admin
from unfold.admin import ModelAdmin

from .models import FulfillmentOrder, ProviderAuthToken


@admin.register(ProviderAuthToken)
class ProviderAuthTokenAdmin(ModelAdmin):
    list_display = ("provider", "environment", "expires_at", "created_at")
    list_filter = ("provider", "environment")
    readonly_fields = ("access_token", "expires_at", "created_at", "updated_at")


@admin.register(FulfillmentOrder)
class FulfillmentOrderAdmin(ModelAdmin):
    list_display = (
        "qikink_order_number",
        "qikink_order_id",
        "sku",
        "environment",
        "status",
        "created_at",
    )
    list_filter = ("provider", "environment", "status", "created_at")
    search_fields = ("qikink_order_number", "qikink_order_id", "sku")
    readonly_fields = (
        "request_payload",
        "response_payload",
        "error_message",
        "created_at",
        "updated_at",
    )
