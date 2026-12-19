"""
Views for Auth-Gated Unified Custom Design Order Creation & Fulfillment.
"""

from rest_framework import permissions, status
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.designer.models import DesignSession

from .serializers import SubmitDesignOrderSerializer
from .services import submit_design_session_to_qikink


class SubmitDesignOrderView(APIView):
    """
    Create a unified platform Order + OrderItem (snapshot) + Qikink order
    from an exported DesignSession owned by the authenticated user.
    """

    permission_classes = [permissions.IsAuthenticated]

    def post(self, request):
        serializer = SubmitDesignOrderSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        try:
            session = (
                DesignSession.objects.select_related(
                    "category", "selected_color", "selected_size"
                )
                .prefetch_related("placements")
                .get(id=data["session_id"])
            )
        except DesignSession.DoesNotExist:
            return Response({"error": "Design session not found."}, status=status.HTTP_404_NOT_FOUND)

        if not session.user_id or session.user_id != request.user.id:
            return Response(
                {"error": "You do not have permission to order this design."},
                status=status.HTTP_403_FORBIDDEN,
            )

        fulfillment_order = submit_design_session_to_qikink(
            design_session=session,
            address_id=data.get("address_id"),
            shipping_address=data.get("shipping_address"),
            size_id=data.get("size_id"),
            quantity=data["quantity"],
            gateway=data["gateway"],
            user=request.user,
            idempotency_key=data.get("idempotency_key", ""),
        )

        order = fulfillment_order.order
        return Response(
            {
                "message": "Order placed and submitted to fulfillment successfully.",
                "order_id": order.id if order else None,
                "order_number": order.order_number if order else fulfillment_order.qikink_order_number,
                "qikink_order_id": fulfillment_order.qikink_order_id,
                "qikink_order_number": fulfillment_order.qikink_order_number,
                "sku": fulfillment_order.sku,
                "environment": fulfillment_order.environment,
                "status": order.status if order else "confirmed",
                "total": str(order.total) if order else "0.00",
            },
            status=status.HTTP_201_CREATED,
        )
