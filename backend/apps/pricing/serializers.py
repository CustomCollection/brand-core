from rest_framework import serializers


class PlacementPriceInputSerializer(serializers.Serializer):
    zone = serializers.CharField(max_length=32)
    width_in = serializers.FloatField(min_value=0.0, required=False, default=0.0)
    height_in = serializers.FloatField(min_value=0.0, required=False, default=0.0)


class PricingCalculateRequestSerializer(serializers.Serializer):
    category_id = serializers.IntegerField()
    print_method_id = serializers.IntegerField(required=False, allow_null=True)
    placements = PlacementPriceInputSerializer(many=True, required=False, default=list)
    is_cod = serializers.BooleanField(required=False, default=False)
    air_shipping = serializers.BooleanField(required=False, default=False)
    quantity = serializers.IntegerField(min_value=1, max_value=100, required=False, default=1)
