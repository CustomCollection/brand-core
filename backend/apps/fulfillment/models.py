"""
Fulfillment models for Qikink Sandbox & Provider Order Persistence.
"""

import uuid
from django.db import models
from django.utils import timezone

from apps.common.models import TimeStampedModel


class ProviderAuthToken(TimeStampedModel):
    """
    Caches Qikink API AccessToken (valid for 55 minutes; Qikink expires in 3600s).
    """

    provider = models.CharField(max_length=50, default="qikink", db_index=True)
    environment = models.CharField(max_length=20, default="sandbox", db_index=True)
    access_token = models.TextField()
    expires_at = models.DateTimeField(db_index=True)

    class Meta:
        verbose_name = "provider auth token"
        verbose_name_plural = "provider auth tokens"
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.provider} ({self.environment}) expires {self.expires_at}"

    @property
    def is_valid(self):
        return bool(self.access_token) and self.expires_at > timezone.now()


class FulfillmentOrder(TimeStampedModel):
    """
    Persists Qikink order creation request/response payloads and returned Qikink Order ID.
    """

    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        CREATED = "created", "Created"
        FAILED = "failed", "Failed"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    order = models.ForeignKey(
        "orders.Order",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="fulfillment_orders",
    )
    design_session = models.ForeignKey(
        "designer.DesignSession",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="fulfillment_orders",
    )
    provider = models.CharField(max_length=50, default="qikink")
    environment = models.CharField(max_length=20, default="sandbox")

    # <= 15 chars alphanumeric/underscore reference sent to Qikink
    qikink_order_number = models.CharField(max_length=15, unique=True, db_index=True)
    qikink_order_id = models.CharField(max_length=64, blank=True, default="", db_index=True)
    sku = models.CharField(max_length=50, blank=True, default="")
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING)
    idempotency_key = models.CharField(max_length=64, blank=True, default="", db_index=True)

    # Normalized tracking & 15-minute TTL cache fields (Phase 2)
    fulfillment_status = models.CharField(max_length=32, default="pending", db_index=True)
    raw_qikink_status = models.CharField(max_length=64, blank=True, default="")
    awb_number = models.CharField(max_length=100, blank=True, default="")
    courier_name = models.CharField(max_length=100, blank=True, default="")
    tracking_url = models.CharField(max_length=500, blank=True, default="")
    last_synced_at = models.DateTimeField(null=True, blank=True, db_index=True)
    last_tracking_payload = models.JSONField(default=dict, blank=True)

    request_payload = models.JSONField(default=dict, blank=True)
    response_payload = models.JSONField(default=dict, blank=True)
    error_message = models.TextField(blank=True, default="")

    class Meta:
        verbose_name = "fulfillment order"
        verbose_name_plural = "fulfillment orders"
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.qikink_order_number} -> Qikink #{self.qikink_order_id or 'N/A'} ({self.status})"
