"""
Serializers for Qikink Fulfillment endpoints (Unified Order Submission).
"""

from rest_framework import serializers


class ShippingAddressInputSerializer(serializers.Serializer):
    first_name = serializers.CharField(max_length=100)
    last_name = serializers.CharField(max_length=100, required=False, allow_blank=True, default="")
    address1 = serializers.CharField(max_length=200)
    address2 = serializers.CharField(max_length=200, required=False, allow_blank=True, default="")
    phone = serializers.CharField(max_length=20)
    email = serializers.EmailField()
    city = serializers.CharField(max_length=100)
    zip = serializers.CharField(max_length=20)
    province = serializers.CharField(max_length=100)
    country_code = serializers.CharField(max_length=5, required=False, default="IN")


class SubmitDesignOrderSerializer(serializers.Serializer):
    session_id = serializers.UUIDField()
    address_id = serializers.IntegerField(required=False, allow_null=True)
    size_id = serializers.IntegerField(required=False, allow_null=True)
    quantity = serializers.IntegerField(min_value=1, max_value=100, default=1)
    gateway = serializers.ChoiceField(choices=["Prepaid", "COD"], default="Prepaid")
    air_shipping = serializers.BooleanField(required=False, default=False)
    idempotency_key = serializers.CharField(max_length=64, required=False, allow_blank=True, default="")
    shipping_address = ShippingAddressInputSerializer(required=False, allow_null=True)

    def validate(self, attrs):
        if not attrs.get("address_id") and not attrs.get("shipping_address"):
            raise serializers.ValidationError("Select a delivery address or provide shipping details.")
        return attrs


class CreateDesignPrepaidPaymentSerializer(SubmitDesignOrderSerializer):
    gateway = serializers.ChoiceField(choices=["Prepaid"], default="Prepaid")


class VerifyDesignPrepaidPaymentSerializer(SubmitDesignOrderSerializer):
    gateway = serializers.ChoiceField(choices=["Prepaid"], default="Prepaid")
    razorpay_order_id = serializers.CharField(max_length=100)
    razorpay_payment_id = serializers.CharField(max_length=100)
    razorpay_signature = serializers.CharField(max_length=255)
