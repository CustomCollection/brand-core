"""
Pricing & Cost Configuration models.

Holds global editable Qikink shipping rates, COD extra fee, and default safety buffer.
"""

from decimal import Decimal
from django.core.validators import MinValueValidator
from django.db import models

from apps.common.models import TimeStampedModel


class SitePricingConfig(TimeStampedModel):
    """
    Singleton configuration editable from Django Admin for Qikink fulfillment pricing.
    Ensures every order stays above the zero-loss Qikink cost floor even when profit = 0.
    """

    surface_shipping_fee = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        default=Decimal("50.00"),
        validators=[MinValueValidator(0)],
        help_text="Qikink Surface shipping charge in INR (default ₹50.00).",
    )
    air_shipping_fee = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        default=Decimal("63.70"),
        validators=[MinValueValidator(0)],
        help_text="Qikink Air express shipping charge in INR (default ₹63.70).",
    )
    cod_extra_fee = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        default=Decimal("40.12"),
        validators=[MinValueValidator(0)],
        help_text="Additional Qikink COD handling fee in INR (default ₹40.12).",
    )
    default_safety_buffer = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        default=Decimal("20.00"),
        validators=[MinValueValidator(0)],
        help_text="Default per-garment safety buffer in INR (~₹15-₹20) protecting against variance.",
    )

    class Meta:
        verbose_name = "site pricing configuration"
        verbose_name_plural = "site pricing configuration"

    def __str__(self):
        return (
            f"Surface ₹{self.surface_shipping_fee} | Air ₹{self.air_shipping_fee} | "
            f"COD +₹{self.cod_extra_fee} | Buffer ₹{self.default_safety_buffer}"
        )

    def save(self, *args, **kwargs):
        self.pk = 1
        super().save(*args, **kwargs)

    @classmethod
    def get_config(cls):
        config, _ = cls.objects.get_or_create(pk=1)
        return config
