"""Order serializers."""

from decimal import Decimal
from rest_framework import serializers

from .models import Order, OrderItem, Shipment


def _build_customer_price_breakdown(obj):
    """
    Build a strictly customer-safe itemized breakdown (no profit, safety_buffer,
    or internal Qikink vendor fields) whose rows sum strictly to `obj.total`.
    """
    raw = obj.price_breakdown_json or {}
    items = list(obj.items.all())
    qty = int(raw.get("quantity") or sum(i.quantity for i in items) or 1)
    two_dp = Decimal("0.01")

    if raw and ("base_display_price" in raw or "qikink_base_price" in raw):
        base_unit = Decimal(str(raw.get("base_display_price") or "0.00")).quantize(two_dp)
        base_total = (base_unit * qty).quantize(two_dp)
        print_unit = Decimal(str(raw.get("print_total_per_unit") or "0.00")).quantize(two_dp)
        print_total = (print_unit * qty).quantize(two_dp)
        gst_percent = str(raw.get("gst_percent") or "5.00")
        gst_amount = Decimal(str(raw.get("gst_amount") or "0.00")).quantize(two_dp)
        shipping_cost = Decimal(str(raw.get("shipping_cost") or obj.shipping_cost or "0.00")).quantize(two_dp)
        cod_fee = Decimal(str(raw.get("cod_fee") or "0.00")).quantize(two_dp)
        air_shipping = bool(raw.get("air_shipping", False))

        placements = []
        for p in raw.get("placements_breakdown") or []:
            zone_label = str(p.get("zone") or "front").replace("_", " ").title()
            placements.append(
                {
                    "zone": p.get("zone") or "front",
                    "zone_label": zone_label,
                    "width_in": p.get("width_in", 0),
                    "height_in": p.get("height_in", 0),
                    "cost": f"{(Decimal(str(p.get('cost') or '0.00')) * qty).quantize(two_dp):.2f}",
                }
            )
    else:
        # Legacy order fallback — rows strictly add up to obj.total
        base_total = Decimal(str(obj.subtotal or "0.00")).quantize(two_dp)
        base_unit = (base_total / max(1, qty)).quantize(two_dp)
        print_total = Decimal("0.00")
        shipping_cost = Decimal(str(obj.shipping_cost or "0.00")).quantize(two_dp)
        cod_fee = Decimal("0.00")
        gst_percent = "5.00"
        residual = (Decimal(str(obj.total or "0.00")) - base_total - shipping_cost).quantize(two_dp)
        gst_amount = max(Decimal("0.00"), residual)
        air_shipping = False
        placements = []

    return {
        "quantity": qty,
        "base_display_price": f"{base_unit:.2f}",
        "base_garment_total": f"{base_total:.2f}",
        "print_total": f"{print_total:.2f}",
        "placements_breakdown": placements,
        "gst_percent": gst_percent,
        "gst_amount": f"{gst_amount:.2f}",
        "shipping_method": "Express Air" if air_shipping else "Standard Surface",
        "shipping_cost": f"{shipping_cost:.2f}",
        "cod_fee": f"{cod_fee:.2f}",
        "total": f"{Decimal(str(obj.total or '0.00')):.2f}",
    }


class OrderItemSerializer(serializers.ModelSerializer):
    """Snapshot order item — read-only and scrubbed of internal cost/margin fields."""

    line_total = serializers.DecimalField(max_digits=10, decimal_places=2, read_only=True)
    design_snapshot = serializers.SerializerMethodField()

    class Meta:
        model = OrderItem
        fields = [
            "id",
            "product_name",
            "product_slug",
            "product_image_url",
            "price",
            "size",
            "color",
            "quantity",
            "line_total",
            "design_snapshot",
        ]

    def get_design_snapshot(self, obj):
        snap = obj.design_snapshot
        if not isinstance(snap, dict):
            return snap
        return {
            "session_id": snap.get("session_id"),
            "title": snap.get("title"),
            "category_name": snap.get("category_name"),
            "category_slug": snap.get("category_slug"),
            "color_name": snap.get("color_name"),
            "color_hex": snap.get("color_hex"),
            "size_name": snap.get("size_name"),
            "gateway": snap.get("gateway"),
            "air_shipping": snap.get("air_shipping", False),
            "placements": snap.get("placements") or [],
        }


class ShipmentSerializer(serializers.ModelSerializer):
    class Meta:
        model = Shipment
        fields = ["courier", "tracking_number", "shipped_at", "delivered_at"]


class OrderListSerializer(serializers.ModelSerializer):
    """Lightweight serializer for order listing with preview thumbnail and first item summary."""

    item_count = serializers.SerializerMethodField()
    preview_image_url = serializers.SerializerMethodField()
    primary_item = serializers.SerializerMethodField()
    price_breakdown = serializers.SerializerMethodField()

    class Meta:
        model = Order
        fields = [
            "id",
            "order_number",
            "status",
            "total",
            "item_count",
            "preview_image_url",
            "primary_item",
            "price_breakdown",
            "created_at",
        ]

    def get_price_breakdown(self, obj):
        return _build_customer_price_breakdown(obj)

    def get_item_count(self, obj):
        return obj.items.count()

    def get_preview_image_url(self, obj):
        first = obj.items.first()
        return first.product_image_url if first else ""

    def get_primary_item(self, obj):
        first = obj.items.first()
        if not first:
            return None
        return {
            "product_name": first.product_name,
            "color": first.color,
            "size": first.size,
            "quantity": first.quantity,
            "is_custom": bool(first.design_snapshot),
        }


class OrderDetailSerializer(serializers.ModelSerializer):
    """Full order detail with items, shipment, payment, refund, and fulfillment tracking."""

    items = OrderItemSerializer(many=True, read_only=True)
    shipment = ShipmentSerializer(read_only=True)
    payment = serializers.SerializerMethodField()
    refund = serializers.SerializerMethodField()
    fulfillment_tracking = serializers.SerializerMethodField()
    price_breakdown = serializers.SerializerMethodField()

    class Meta:
        model = Order
        fields = [
            "id",
            "order_number",
            "status",
            "shipping_address",
            "subtotal",
            "shipping_cost",
            "total",
            "price_breakdown",
            "items",
            "shipment",
            "payment",
            "refund",
            "fulfillment_tracking",
            "notes",
            "created_at",
            "updated_at",
        ]

    def get_price_breakdown(self, obj):
        return _build_customer_price_breakdown(obj)

    def get_fulfillment_tracking(self, obj):
        if "fulfillment_tracking" in self.context:
            return self.context["fulfillment_tracking"]
        fo = obj.fulfillment_orders.order_by("-created_at").first()
        if not fo:
            return None
        return {
            "fulfillment_reference": fo.qikink_order_id or fo.qikink_order_number,
            "sku": fo.sku,
            "environment": fo.environment,
            "fulfillment_status": fo.fulfillment_status,
            "awb_number": fo.awb_number,
            "courier_name": fo.courier_name,
            "tracking_url": fo.tracking_url,
            "last_synced_at": fo.last_synced_at.isoformat() if fo.last_synced_at else None,
            "from_cache": True,
            "tracking_mode": "sandbox" if fo.environment == "sandbox" else "live",
        }

    def get_payment(self, obj):
        try:
            p = getattr(obj, "payment", None)
            if not p:
                return None
            return {
                "method": p.method,
                "status": p.status,
                "amount": str(p.amount),
                "is_paid": p.status == "paid",
            }
        except Exception:
            return None

    def get_refund(self, obj):
        try:
            r = getattr(obj, "refund", None)
            if not r:
                return None
            return {
                "id": r.id,
                "amount": str(r.amount),
                "upi_id": r.upi_id,
                "status": r.status,
                "status_display": r.get_status_display(),
                "admin_notes": r.admin_notes,
                "processed_at": r.processed_at,
                "created_at": r.created_at,
            }
        except Exception:
            return None


class CheckoutSerializer(serializers.Serializer):
    """Validates checkout request."""

    address_id = serializers.IntegerField()
    payment_method = serializers.ChoiceField(choices=["razorpay", "cod"])
