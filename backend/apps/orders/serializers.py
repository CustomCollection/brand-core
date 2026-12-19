"""Order serializers."""

from rest_framework import serializers

from .models import Order, OrderItem, Shipment


class OrderItemSerializer(serializers.ModelSerializer):
    """Snapshot order item — read-only."""

    line_total = serializers.DecimalField(max_digits=10, decimal_places=2, read_only=True)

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


class ShipmentSerializer(serializers.ModelSerializer):
    class Meta:
        model = Shipment
        fields = ["courier", "tracking_number", "shipped_at", "delivered_at"]


class OrderListSerializer(serializers.ModelSerializer):
    """Lightweight serializer for order listing with preview thumbnail and first item summary."""

    item_count = serializers.SerializerMethodField()
    preview_image_url = serializers.SerializerMethodField()
    primary_item = serializers.SerializerMethodField()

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
            "created_at",
        ]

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
    """Full order detail with items, shipment, payment, refund, and Qikink tracking."""

    items = OrderItemSerializer(many=True, read_only=True)
    shipment = ShipmentSerializer(read_only=True)
    payment = serializers.SerializerMethodField()
    refund = serializers.SerializerMethodField()
    fulfillment_tracking = serializers.SerializerMethodField()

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
            "items",
            "shipment",
            "payment",
            "refund",
            "fulfillment_tracking",
            "notes",
            "created_at",
            "updated_at",
        ]

    def get_fulfillment_tracking(self, obj):
        if "fulfillment_tracking" in self.context:
            return self.context["fulfillment_tracking"]
        fo = obj.fulfillment_orders.order_by("-created_at").first()
        if not fo or not fo.qikink_order_id:
            return None
        return {
            "qikink_order_id": fo.qikink_order_id,
            "qikink_order_number": fo.qikink_order_number,
            "sku": fo.sku,
            "environment": fo.environment,
            "fulfillment_status": fo.fulfillment_status,
            "raw_qikink_status": fo.raw_qikink_status,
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
