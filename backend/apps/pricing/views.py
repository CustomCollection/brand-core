from rest_framework import permissions, status
from rest_framework.response import Response
from rest_framework.views import APIView

from .serializers import PricingCalculateRequestSerializer
from .services import calculate_qikink_pricing


class PricingCalculateView(APIView):
    """
    Fast stateless pricing endpoint for the design studio & checkout preview.
    Never exposes internal safety_buffer or profit columns.
    """

    permission_classes = [permissions.AllowAny]

    def post(self, request):
        serializer = PricingCalculateRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        computed = calculate_qikink_pricing(
            category=data["category_id"],
            print_method=data.get("print_method_id"),
            placements=data.get("placements", []),
            is_cod=data.get("is_cod", False),
            air_shipping=data.get("air_shipping", False),
            quantity=data.get("quantity", 1),
        )
        return Response(computed["public"], status=status.HTTP_200_OK)
